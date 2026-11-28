"""HTTP servers.

* Visitor server: listens on all interfaces (default :8099). Serves the phone UI
  and the visitor API only. Nothing here can reach FPP or the file system.
* Admin server: listens on 127.0.0.1 only (default :8098) and additionally
  requires the admin token that FPP's api.php reads from the plugin data dir.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import threading
import time
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .app import App, JoinError
from .canvas import OpError
from .effects import effect_list

log = logging.getLogger("pmh.http")

MAX_VISITOR_BODY = 64 * 1024
MAX_ADMIN_BODY = 40 * 1024 * 1024
MAX_SONG_UPLOAD = 25 * 1024 * 1024
UPLOAD_SLOTS = threading.BoundedSemaphore(2)  # at most 2 uploads in flight
COOKIE = "pmh_s"
DEVICE_COOKIE = "pmh_d"

STATIC = {
    "/": ("visitor.html", "text/html; charset=utf-8"),
    "/join": ("visitor.html", "text/html; charset=utf-8"),
    "/static/visitor.js": ("visitor.js", "text/javascript; charset=utf-8"),
    "/static/paint.js": ("paint.js", "text/javascript; charset=utf-8"),
    "/static/style.css": ("style.css", "text/css; charset=utf-8"),
}

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class _Base(BaseHTTPRequestHandler):
    app: App = None  # type: ignore[assignment]
    www_dir: str = ""
    protocol_version = "HTTP/1.1"
    server_version = "PaintMyHouse"
    sys_version = ""

    def log_message(self, fmt, *args):  # quiet default stderr logging
        log.debug("%s " + fmt, self.client_address[0], *args)

    def send_json(self, obj, status=200, extra_headers=None):
        body = json.dumps(obj).encode()
        self.send_response(status)
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, msg, status, retry_after=0):
        h = {"Retry-After": str(retry_after)} if retry_after else None
        self.send_json({"ok": False, "error": msg, "retryAfter": retry_after}, status, h)

    def read_json(self, limit):
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = -1
        if n < 0 or n > limit:
            self.close_connection = True
            raise ValueError("request too large")
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip()
        if ctype != "application/json":
            raise ValueError("expected application/json")
        raw = self.rfile.read(n) if n else b"{}"
        try:
            return json.loads(raw)
        except ValueError as e:
            raise ValueError("bad JSON") from e


# =============================================================== visitor server
LOCAL_PEERS = ("127.0.0.1", "::1", "::ffff:127.0.0.1")


class VisitorHandler(_Base):
    def _via_tunnel(self) -> bool:
        """Request arrived through cloudflared running on this box."""
        return (self.client_address[0] in LOCAL_PEERS and self.app.settings["tunnel_mode"] != "off"
                and bool(self.headers.get("CF-Connecting-IP")))

    def _ip(self):
        if self._via_tunnel():
            v = (self.headers.get("CF-Connecting-IP") or "").strip()
            try:
                return str(ipaddress.ip_address(v))
            except ValueError:
                pass
        return self.client_address[0]

    def _cookie_attrs(self):
        return "Path=/; HttpOnly; SameSite=Strict" + ("; Secure" if self._via_tunnel() else "")

    def _cookies(self):
        c = cookies.SimpleCookie()
        try:
            c.load(self.headers.get("Cookie", ""))
        except cookies.CookieError:
            pass
        return c

    def _token(self):
        c = self._cookies().get(COOKIE)
        return c.value if c else None

    def _device(self):
        c = self._cookies().get(DEVICE_COOKIE)
        v = c.value if c else ""
        return v if re.fullmatch(r"[A-Za-z0-9_\-]{16,64}", v) else ""

    def _rate_ok(self, cost=1.0):
        if self.app.req_limiter.allow(self._ip(), cost):
            return True
        self.send_error_json("Too many requests", 429, 5)
        return False

    def _same_origin(self):
        """CSRF guard for state-changing requests."""
        if self.headers.get("X-PMH") != "1":
            return False
        origin = self.headers.get("Origin")
        if origin:
            o = urlsplit(origin).netloc.lower()
            if o == self.headers.get("Host", "").lower():
                return True
            if self._via_tunnel():
                base = self.app.public_join_base()
                return bool(base) and o == urlsplit(base).netloc.lower()
            return False
        return True

    # ---------------------------------------------------------------- GET
    def do_GET(self):
        if not self._rate_ok(0.25):
            return
        path = urlsplit(self.path).path
        if path in STATIC:
            return self._static(*STATIC[path])
        if path == "/api/status":
            ok, why = self.app.visitors_open()
            st = self.app.visitor_status(self._token())
            st.update(open=ok, closedReason=why,
                      needCode=self.app.settings["code_enabled"],
                      pinAllowed=self.app.settings["pin_enabled"],
                      sessionSeconds=self.app.settings["session_seconds"])
            return self.send_json(st)
        sess = self.app.sessions.get(self._token())
        if not sess:
            return self.send_error_json("Please enter the code first.", 401)
        if path == "/api/layout":
            d = self.app.layout.to_json()
            allowed = self.app.settings["allowed_models"]
            d["allowedModels"] = allowed
            d["maxBrightness"] = self.app.settings["visitor_max_brightness"]
            d["effects"] = effect_list(owner=False)
            return self.send_json(d)
        if path == "/api/poll":
            return self._poll(sess.token)
        if path == "/api/songs":
            return self.send_json(self.app.visitor_songs(sess.token, self._device()))
        self.send_error_json("Not found", 404)

    def _poll(self, token):
        """Status plus the frame if it changed since ?v= (works through any proxy)."""
        q = parse_qs(urlsplit(self.path).query)
        try:
            have = int(q.get("v", ["-1"])[0])
        except ValueError:
            have = -1
        out = {"status": self.app.visitor_status(token)}
        fr = self.app.frame_b64()
        if fr["v"] != have:
            out["frame"] = fr
        out["animating"] = self.app.canvas.animating()
        return self.send_json(out)

    def _static(self, name, ctype):
        p = os.path.join(self.www_dir, name)
        try:
            with open(p, "rb") as f:
                body = f.read()
        except OSError:
            return self.send_error_json("Not found", 404)
        self.send_response(200)
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if not self._device():
            dev = secrets.token_urlsafe(18)
            self.send_header("Set-Cookie", f"{DEVICE_COOKIE}={dev}; Max-Age=31536000; {self._cookie_attrs()}")
        self.end_headers()
        self.wfile.write(body)

    # --------------------------------------------------------------- POST
    def do_POST(self):
        if not self._rate_ok():
            return
        if not self._same_origin():
            return self.send_error_json("Forbidden", 403)
        path = urlsplit(self.path).path
        if path == "/api/song/upload":
            return self._song_upload()
        try:
            body = self.read_json(MAX_VISITOR_BODY)
        except ValueError as e:
            return self.send_error_json(str(e), 400)
        if not isinstance(body, dict):
            return self.send_error_json("bad request", 400)
        try:
            if path == "/api/join":
                code = str(body.get("code", ""))[:12].strip()
                pin = str(body.get("pin", ""))[:32].strip()
                nick = str(body.get("nick", ""))[:40]
                sess = self.app.join(self._ip(), self._device(), code, pin, nick)
                ck = f"{COOKIE}={sess.token}; Max-Age=7200; {self._cookie_attrs()}"
                return self.send_json({"ok": True, **self.app.visitor_status(sess.token)},
                                      extra_headers={"Set-Cookie": ck})
            sess = self.app.sessions.get(self._token())
            if not sess:
                return self.send_error_json("Please enter the code first.", 401)
            if path == "/api/paint":
                if not self.app.paint_limiter.allow(sess.token):
                    return self.send_error_json("Painting too fast", 429, 1)
                self.app.visitor_paint(sess.token, body.get("ops"))
                return self.send_json({"ok": True})
            if path == "/api/song":
                kind = body.get("kind")
                if kind not in ("pick", "youtube"):
                    return self.send_error_json("bad request", 400)
                return self.send_json(self.app.visitor_song_request(sess.token, self._device(), kind,
                                                                    str(body.get("value", ""))[:300]))
            if path == "/api/leave":
                self.app.leave(sess.token)
                return self.send_json({"ok": True}, extra_headers={
                    "Set-Cookie": f"{COOKIE}=; Max-Age=0; {self._cookie_attrs()}"})
            return self.send_error_json("Not found", 404)
        except JoinError as e:
            return self.send_error_json(str(e), e.status, e.retry_after)
        except OpError as e:
            return self.send_error_json(str(e), 400)


    def _song_upload(self):
        """Raw MP3 body (Content-Type audio/mpeg), max 25 MB, active painter only."""
        try:
            n = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            n = -1
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip()
        if n <= 0 or n > MAX_SONG_UPLOAD or ctype != "audio/mpeg" or self.headers.get("X-PMH-Rights") != "1":
            self.close_connection = True
            return self.send_error_json("Send an MP3 under 25 MB that you have the right to play.", 400)
        sess = self.app.sessions.get(self._token())
        if not sess:
            self.close_connection = True
            return self.send_error_json("Please enter the code first.", 401)
        if not self.app.req_limiter.allow(self._ip(), 20):
            self.close_connection = True
            return self.send_error_json("Too many requests", 429, 30)
        if not UPLOAD_SLOTS.acquire(blocking=False):
            self.close_connection = True
            return self.send_error_json("Busy — try again in a minute.", 503, 60)
        try:
            data = bytearray()
            while len(data) < n:
                chunk = self.rfile.read(min(65536, n - len(data)))
                if not chunk:
                    break
                data += chunk
            if len(data) != n:
                return self.send_error_json("upload was cut off", 400)
            name = re.sub(r"[^\w .,'()&-]", "", self.headers.get("X-PMH-Filename", ""))[:100]
            try:
                return self.send_json(self.app.visitor_song_request(sess.token, self._device(), "upload", bytes(data), name))
            except JoinError as e:
                return self.send_error_json(str(e), e.status, e.retry_after)
        finally:
            UPLOAD_SLOTS.release()


# ================================================================ admin server
class AdminHandler(_Base):
    def _authorized(self):
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return False
        tok = self.headers.get("X-PMH-Admin", "")
        return hmac.compare_digest(tok.encode(), self.app.admin_token.encode())

    def _route(self, method):
        if not self._authorized():
            return self.send_error_json("Forbidden", 403)
        u = urlsplit(self.path)
        path = u.path
        body = None
        if method in ("POST", "PUT"):
            try:
                body = self.read_json(MAX_ADMIN_BODY)
            except ValueError as e:
                return self.send_error_json(str(e), 400)
        try:
            if method == "GET" and path == "/admin/status":
                return self.send_json(self.app.owner_status())
            if method == "GET" and path == "/admin/layout":
                return self.send_json(self.app.layout.to_json())
            if method == "GET" and path == "/admin/frame":
                return self.send_json(self.app.frame_b64())
            if method == "GET" and path == "/admin/songs":
                return self.send_json(self.app.songs_status())
            if method == "POST" and path == "/admin/song":
                return self.send_json(self.app.owner_song(str(body.get("action", "")), str(body.get("id", "")), body.get("arg")))
            if method == "GET" and path == "/admin/model":
                return self.send_json(self.app.overlay.model_status())
            if method == "PUT" and path == "/admin/settings":
                restart = self.app.update_settings(body)
                return self.send_json({"ok": True, "restartDaemon": restart, "settings": self.app.settings.public()})
            if method == "POST" and path == "/admin/paint":
                self.app.owner_paint(body.get("ops") if isinstance(body, dict) else None)
                return self.send_json({"ok": True})
            if method == "POST" and path == "/admin/action":
                return self.send_json(self.app.owner_action(str(body.get("action", ""))))
            if method == "POST" and path == "/admin/looks/save":
                self.app.save_look(body.get("name"))
                return self.send_json({"ok": True, "looks": self.app.list_looks()})
            if method == "POST" and path == "/admin/looks/load":
                self.app.load_look(body.get("name"))
                return self.send_json({"ok": True})
            if method == "POST" and path == "/admin/looks/delete":
                self.app.delete_look(body.get("name"))
                return self.send_json({"ok": True, "looks": self.app.list_looks()})
            return self.send_error_json("Not found", 404)
        except OpError as e:
            return self.send_error_json(str(e), 400)
        except (ValueError, FileNotFoundError, RuntimeError) as e:
            return self.send_error_json(str(e), 400)
        except Exception as e:  # noqa: BLE001
            log.exception("admin error")
            return self.send_error_json(f"internal error: {e}", 500)

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_PUT(self):
        self._route("PUT")


def make_servers(app: App, www_dir: str, visitor_host=None):
    if visitor_host is None:
        visitor_host = "0.0.0.0" if app.settings["visitor_lan"] else "127.0.0.1"
    VisitorHandler.app = AdminHandler.app = app
    VisitorHandler.www_dir = www_dir
    vs = ThreadingHTTPServer((visitor_host, app.settings["visitor_port"]), VisitorHandler)
    vs.daemon_threads = True
    ad = ThreadingHTTPServer(("127.0.0.1", app.settings["admin_port"]), AdminHandler)
    ad.daemon_threads = True
    return vs, ad
