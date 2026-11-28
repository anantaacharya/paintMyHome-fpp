"""Cloudflare Tunnel: give the visitor page a public https address for free.

* quick mode: ``cloudflared tunnel --url http://127.0.0.1:PORT`` -> a random
  https://<words>.trycloudflare.com address (no account; changes on restart).
* token mode: ``cloudflared tunnel run`` with a tunnel token from the Cloudflare
  dashboard -> your own fixed hostname.

cloudflared only makes outbound connections, so no router ports are opened.
"""

from __future__ import annotations

import logging
import os
import platform
import re
import shutil
import subprocess
import threading
import time
import urllib.request

log = logging.getLogger("pmh.tunnel")

URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
CONNECTED_RE = re.compile(r"Registered tunnel connection|Connection [0-9a-f-]+ registered", re.I)
DOWNLOAD = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-{arch}"
ARCH = {"aarch64": "arm64", "arm64": "arm64", "armv7l": "arm", "armv6l": "arm", "x86_64": "amd64", "amd64": "amd64"}


def parse_quick_url(line: str) -> str | None:
    m = URL_RE.search(line)
    if m and "api.trycloudflare.com" not in m.group(0):
        return m.group(0)
    return None


class TunnelManager:
    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        self.bin_dir = os.path.join(data_dir, "bin")
        self.token_path = os.path.join(data_dir, "tunnel.token")
        self.mode = "off"
        self.port = 8099
        self.state = "stopped"
        self.url = ""
        self.error = ""
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._want = False
        self._backoff = 5.0
        self._gen = 0  # bumped on every intentional restart
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------- binary
    def binary(self) -> str | None:
        local = os.path.join(self.bin_dir, "cloudflared")
        if os.access(local, os.X_OK):
            return local
        return shutil.which("cloudflared")

    def install(self) -> str:
        arch = ARCH.get(platform.machine().lower())
        if not arch:
            raise RuntimeError(f"no cloudflared build for {platform.machine()}")
        os.makedirs(self.bin_dir, exist_ok=True)
        dest = os.path.join(self.bin_dir, "cloudflared")
        tmp = dest + ".download"
        with urllib.request.urlopen(DOWNLOAD.format(arch=arch), timeout=120) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
        os.chmod(tmp, 0o755)
        out = subprocess.run([tmp, "--version"], capture_output=True, text=True, timeout=30)
        if out.returncode != 0 or "cloudflared" not in (out.stdout + out.stderr).lower():
            os.remove(tmp)
            raise RuntimeError("downloaded file is not a working cloudflared")
        os.replace(tmp, dest)
        return (out.stdout or out.stderr).strip().splitlines()[0]

    # -------------------------------------------------------------- token
    def token_set(self) -> bool:
        try:
            return os.path.getsize(self.token_path) > 20
        except OSError:
            return False

    def set_token(self, token: str):
        if token == "":
            try:
                os.remove(self.token_path)
            except FileNotFoundError:
                pass
            return
        if not re.fullmatch(r"[A-Za-z0-9_\-=.]{40,4000}", token):
            raise ValueError("that doesn't look like a Cloudflare tunnel token")
        fd = os.open(self.token_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(token)

    def _token(self) -> str:
        with open(self.token_path) as f:
            return f.read().strip()

    # ---------------------------------------------------------- lifecycle
    def configure(self, mode: str, port: int):
        """Apply settings; (re)starts or stops cloudflared as needed."""
        with self._lock:
            changed = mode != self.mode or port != self.port
            self.mode, self.port = mode, port
            self._want = mode in ("quick", "token")
        if changed:
            self.restart()

    def restart(self):
        with self._lock:
            self._gen += 1
        self._kill()
        with self._lock:
            self._backoff = 5.0
            self.url = ""
            if not self._want:
                self.state, self.error = "stopped", ""
                return
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="tunnel", daemon=True)
                self._thread.start()

    def stop(self):
        with self._lock:
            self._want = False
        self._kill()
        self.state = "stopped"

    def _kill(self):
        p = self._proc
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()

    def _command(self):
        exe = self.binary()
        if not exe:
            raise RuntimeError("Cloudflare connector not installed yet")
        env = dict(os.environ)
        if self.mode == "quick":
            cmd = [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{self.port}"]
        else:
            if not self.token_set():
                raise RuntimeError("enter your tunnel token first")
            env["TUNNEL_TOKEN"] = self._token()  # never on the command line
            cmd = [exe, "tunnel", "--no-autoupdate", "run"]
        return cmd, env

    def _run(self):
        while self._want:
            try:
                cmd, env = self._command()
            except RuntimeError as e:
                self.state, self.error = "error", str(e)
                time.sleep(5)
                continue
            self.state, self.error, self.url = "starting", "", ""
            started = time.monotonic()
            gen = self._gen
            try:
                self._proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                              stderr=subprocess.PIPE, text=True, bufsize=1)
            except OSError as e:
                self.state, self.error = "error", str(e)
                time.sleep(self._backoff)
                continue
            last = ""
            for line in self._proc.stderr:  # type: ignore[union-attr]
                line = line.strip()
                if line:
                    last = line
                if self.mode == "quick" and not self.url:
                    u = parse_quick_url(line)
                    if u:
                        self.url = u
                        log.info("public address: %s", u)
                if CONNECTED_RE.search(line):
                    self.state = "up"
                    self._backoff = 5.0
                if " ERR " in line or line.startswith("ERR"):
                    self.error = line[-200:]
            self._proc.wait()
            if not self._want:
                break
            if gen != self._gen:
                continue  # we were restarted on purpose: start again right away
            self.state = "error"
            self.error = self.error or (last[-200:] if last else f"cloudflared exited ({self._proc.returncode})")
            if time.monotonic() - started > 300:
                self._backoff = 5.0
            log.warning("tunnel stopped: %s; retrying in %ds", self.error, self._backoff)
            time.sleep(self._backoff)
            self._backoff = min(self._backoff * 2, 300)

    def status(self) -> dict:
        return {
            "mode": self.mode,
            "state": self.state if self.mode != "off" else "stopped",
            "url": self.url,
            "error": self.error,
            "binaryInstalled": bool(self.binary()),
            "tokenSet": self.token_set(),
        }
