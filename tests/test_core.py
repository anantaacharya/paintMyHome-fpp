import base64
import json
import os
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "daemon"))

from pmh import auth  # noqa: E402
from pmh.app import App, JoinError  # noqa: E402
from pmh.canvas import Canvas, OpError  # noqa: E402
from pmh.layout import load_layout, parse_virtualdisplaymap  # noqa: E402
from pmh.overlay import build_frame, model_definition  # noqa: E402
from pmh.settings import Settings  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "virtualdisplaymap")


@pytest.fixture
def layout():
    return load_layout(FIXTURE)


# --------------------------------------------------------------------- layout
def test_layout_parses_models_and_flips_y(layout):
    assert layout.count == 1138
    assert [m.name for m in layout.models][:3] == ["Roof Left", "Roof Right", "Eave"]
    assert (layout.width, layout.height) == (800, 500)
    # first roof pixel is at y=300 from the bottom -> 199 from the top
    assert layout.ys[0] == 500 - 1 - 300
    assert layout.channel_span() == (0, 1138 * 3)


def test_layout_handles_2d_form_unplaced_and_garbage():
    text = "# Model: 'A'\n100,50\n1,2,30,3,RGB\n-2147483648,5,33,3,RGB\nnot,a,line\n5,6,36,1,W\n# Model: 'Empty'\n"
    lay = parse_virtualdisplaymap(text)
    assert lay.count == 2
    assert [m.name for m in lay.models] == ["A"]
    assert lay.chans == [30, 36]
    start, count = lay.channel_span()
    assert start == 30 and count % 3 == 0 and count >= 7


# --------------------------------------------------------------------- canvas
def test_brush_hits_only_nearby_pixels(layout):
    c = Canvas(layout)
    c.apply([{"t": "brush", "pts": [[400, 40]], "r": 20, "c": "#00ff00"}], owner=False)
    rgb, al = c.composite()
    hits = [i for i in range(layout.count) if al[i]]
    assert hits
    for i in hits:
        assert (layout.xs[i] - 400) ** 2 + (layout.ys[i] - 40) ** 2 <= 20 ** 2
        assert tuple(rgb[i * 3:i * 3 + 3]) == (0, 255, 0)


def test_visitor_cannot_use_owner_ops(layout):
    c = Canvas(layout)
    with pytest.raises(OpError):
        c.apply([{"t": "pixels", "rgb": "", "alpha": ""}], owner=False)
    with pytest.raises(OpError):
        c.apply([{"t": "anim", "frames": [], "alphas": [], "delays": []}], owner=False)


def test_visitor_brightness_and_allowed_models(layout):
    c = Canvas(layout)
    c.apply([{"t": "all", "c": "#ffffff"}], owner=False, allowed_models=["Eave"], max_brightness=128)
    rgb, al = c.composite()
    eave = layout.model_index("Eave")
    for i in range(layout.count):
        if layout.model_of[i] == eave:
            assert al[i] and rgb[i * 3] == 128
        else:
            assert not al[i]


def test_validation_rejects_bad_input(layout):
    c = Canvas(layout)
    bad = [
        [{"t": "brush", "pts": [[1, 2]], "r": 3, "c": "red"}],
        [{"t": "brush", "pts": [[1, "x"]], "r": 3, "c": "#ffffff"}],
        [{"t": "brush", "pts": [[1, 1]] * 1000, "r": 3, "c": "#ffffff"}],
        [{"t": "model", "m": 999, "c": "#ffffff"}],
        [{"t": "rm -rf"}],
        [],
        "nope",
        [{"t": "all", "c": "#ffffff"}] * 100,
    ]
    for ops in bad:
        with pytest.raises(OpError):
            c.apply(ops, owner=False)


def test_owner_pixels_and_anim_layer_under_visitor(layout):
    n = layout.count
    c = Canvas(layout)
    rgb = bytes([10, 20, 30]) * n
    al = bytes([1]) * n
    c.apply([{"t": "pixels", "rgb": base64.b64encode(rgb).decode(), "alpha": base64.b64encode(al).decode()}], owner=True)
    c.apply([{"t": "model", "m": 0, "c": "#ff0000"}], owner=False)
    out, a = c.composite()
    assert all(a)
    assert tuple(out[0:3]) == (255, 0, 0)  # visitor on top
    last = n - 1
    assert tuple(out[last * 3:last * 3 + 3]) == (10, 20, 30)

    frames = [base64.b64encode(bytes([k]) * (n * 3)).decode() for k in (50, 60)]
    alphas = [base64.b64encode(bytes([1]) * n).decode()] * 2
    c.apply([{"t": "anim", "frames": frames, "alphas": alphas, "delays": [100, 100]}], owner=True)
    t0 = c.anim.start
    out1, _ = c.composite(now=t0 + 0.05)
    out2, _ = c.composite(now=t0 + 0.15)
    assert out1[last * 3] == 50 and out2[last * 3] == 60


def test_shapes(layout):
    c = Canvas(layout)
    for op in (
        {"t": "line", "a": [0, 0], "b": [800, 500], "r": 5, "c": "#ffffff"},
        {"t": "rect", "a": [200, 290], "b": [320, 390], "fill": False, "r": 4, "c": "#ffffff"},
        {"t": "ellipse", "a": [600, 150], "b": [800, 480], "fill": True, "c": "#ffffff"},
        {"t": "star", "a": [400, 300], "rad": 150, "fill": True, "c": "#ffffff"},
        {"t": "gradient", "a": [0, 0], "b": [800, 0], "c": "#ff0000", "c2": "#0000ff"},
        {"t": "erase", "pts": [[400, 300], [500, 300]], "r": 30},
        {"t": "clear"},
    ):
        c.apply([op], owner=False)
    _, al = c.composite()
    assert not any(al)


# -------------------------------------------------------------------- overlay
def test_build_frame_places_bytes_by_channel():
    lay = parse_virtualdisplaymap("# Model: 'A'\n10,10\n0,0,0,3,3,RGB\n1,0,0,9,3,RGB\n2,0,0,12,1,W\n")
    start, count = lay.channel_span()
    assert start == 3
    rgb = bytes([1, 2, 3, 4, 5, 6, 7, 8, 9])
    frame = build_frame(lay, rgb, bytes([1, 1, 1]), start, count)
    assert list(frame[0:3]) == [1, 2, 3]
    assert list(frame[6:9]) == [4, 5, 6]
    assert frame[9] == 9  # single-channel node gets max(r,g,b)
    d = model_definition("PaintMyHouse", start, count)
    assert d["StartChannel"] == 4 and d["ChannelCount"] == count and d["Type"] == "Channel"


# ----------------------------------------------------------------------- auth
def test_rotating_code_windows():
    s = b"k" * 32
    t = 1_000_000.0
    code = auth.rotating_code(s, 300, t)
    assert len(code) == 6 and code.isdigit()
    assert auth.code_valid(s, 300, code, t)
    assert auth.code_valid(s, 300, code, t + 300)  # previous window still accepted
    assert not auth.code_valid(s, 300, code, t + 600)
    assert not auth.code_valid(b"x" * 32, 300, code, t)
    assert not auth.code_valid(s, 300, "12345", t)


def test_pin_hashing():
    h, salt = auth.hash_pin("2468")
    assert auth.pin_valid("2468", h, salt)
    assert not auth.pin_valid("2469", h, salt)
    assert "2468" not in h


def test_lockout_and_bucket():
    lo = auth.Lockout(max_fail=3, window=60, lock_for=100)
    for _ in range(3):
        lo.fail("1.2.3.4", now=1000)
    assert lo.locked_for("1.2.3.4", now=1001) > 0
    assert lo.locked_for("1.2.3.4", now=1200) == 0
    b = auth.TokenBucket(rate=1, burst=2)
    assert b.allow("a", now=0) and b.allow("a", now=0) and not b.allow("a", now=0)
    assert b.allow("a", now=1.1)


# ------------------------------------------------------------------- settings
def test_settings_validate_and_hash_pin(tmp_path):
    s = Settings(str(tmp_path))
    with pytest.raises(ValueError):
        s.update({"session_seconds": 5})
    with pytest.raises(ValueError):
        s.update({"bogus": 1})
    with pytest.raises(ValueError):
        s.update({"public_url": "javascript:alert(1)"})
    s.update({"pin": "abcd12", "pin_enabled": True})
    assert s["pin_hash"] and "abcd12" not in json.dumps(s.public())
    assert Settings(str(tmp_path))["pin_enabled"] is True
    assert oct(os.stat(tmp_path / "secret.key").st_mode & 0o777) == "0o600"


# ------------------------------------------------------------------------ app
@pytest.fixture
def app(tmp_path):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "virtualdisplaymap").write_text(open(FIXTURE).read())
    return App(str(tmp_path / "data"), str(cfg), "http://127.0.0.1:9", str(tmp_path))


def test_visitor_flow(app):
    with pytest.raises(JoinError):
        app.join("10.0.0.5", "dev1", "000000", "", "x")
    s1 = app.join("10.0.0.5", "dev1", app.current_code(), "", "Ann")
    s2 = app.join("10.0.0.6", "dev2", app.current_code(), "", "Bo")
    app.tick()
    assert app.visitor_status(s1.token)["state"] == "active"
    assert app.visitor_status(s2.token)["state"] == "queued"
    with pytest.raises(JoinError):
        app.visitor_paint(s2.token, [{"t": "all", "c": "#ffffff"}])
    app.visitor_paint(s1.token, [{"t": "all", "c": "#ffffff"}])
    assert any(app.canvas.visitor.alpha)
    app.active_until = time.time() - 1  # time up
    app.tick()
    assert app.visitor_status(s1.token)["state"] == "none"
    assert app.visitor_status(s2.token)["state"] == "active"
    assert not any(app.canvas.visitor.alpha)  # cleared at turn end
    with pytest.raises(JoinError):  # cooldown
        app.join("10.0.0.5", "dev1", app.current_code(), "", "Ann")


def test_lockout_after_bad_codes(app):
    for _ in range(5):
        with pytest.raises(JoinError):
            app.join("10.0.0.9", "d", "123456" if app.current_code() != "123456" else "654321", "", "")
    with pytest.raises(JoinError) as e:
        app.join("10.0.0.9", "d", app.current_code(), "", "")
    assert e.value.status == 429


def test_regen_secret_signs_everyone_out(app):
    s = app.join("10.0.0.5", "dev1", app.current_code(), "", "Ann")
    app.tick()
    old_secret = app.settings.secret
    app.owner_action("regen_secret")
    assert app.visitor_status(s.token)["state"] == "none"
    assert app.sessions.get(s.token) is None
    assert app.settings.secret != old_secret


def test_closed_hours_and_disabled(app):
    app.settings.update({"visitor_enabled": False})
    with pytest.raises(JoinError):
        app.join("10.0.0.5", "dev1", app.current_code(), "", "Ann")


def test_looks_roundtrip(app):
    app.owner_paint([{"t": "model", "m": 2, "c": "#123456"}])
    app.save_look("Red Roof")
    app.owner_action("release")
    assert not any(app.canvas.base.alpha)
    app.load_look("Red Roof")
    assert any(app.canvas.base.alpha)
    with pytest.raises(ValueError):
        app.save_look("../../etc/passwd")
    assert app.list_looks() == ["Red Roof"]


def test_overlay_writes_shared_memory(tmp_path):
    from pmh.overlay import OverlayWriter
    lay = load_layout(FIXTURE)
    w = OverlayWriter("http://127.0.0.1:9", "PaintMyHouse", str(tmp_path), shm_dir=str(tmp_path))
    w.configure(lay)
    shm = tmp_path / "FPP-Model-Data-PaintMyHouse"
    shm.write_bytes(bytes(w.count))
    frame = bytearray(w.count)
    frame[0:3] = b"\x01\x02\x03"
    w.write(frame, True, False)  # state PUT fails (no fppd) but data lands in shm
    assert shm.read_bytes()[0:3] == b"\x01\x02\x03"
    assert w.last_error


# -------------------------------------------------------------------- effects
from pmh.effects import EFFECTS, FxContext, effect_list  # noqa: E402
from pmh.tunnel import TunnelManager, parse_quick_url  # noqa: E402


def test_every_effect_returns_valid_rgb(layout):
    ctx = FxContext(layout)
    p = {"c": (255, 0, 0), "c2": (0, 0, 40), "speed": 50, "size": 50, "scale": 1.0}
    for name, (fn, _label, _fl) in EFFECTS.items():
        for sp in (1, 50, 100):
            p2 = dict(p, speed=sp, size=sp)
            for t in (0, 0.37, 5.1, 1234.5):
                for i in (0, 77, layout.count - 1):
                    c = fn(t, i, ctx, p2)
                    assert len(c) == 3 and all(isinstance(v, int) and 0 <= v <= 255 for v in c), (name, c)
                    assert c == fn(t, i, ctx, p2)  # deterministic


def test_effect_op_animates_and_respects_visitor_rules(layout):
    c = Canvas(layout)
    tree = layout.model_index("Mega Tree")
    for bad in ("strobe", "police"):
        with pytest.raises(OpError):
            c.apply([{"t": "effect", "fx": bad, "m": -1}], owner=False)
    with pytest.raises(OpError):
        c.apply([{"t": "effect", "fx": "nope", "m": -1}], owner=True)
    c.apply([{"t": "effect", "fx": "rainbow", "m": tree, "speed": 100}], owner=False,
            allowed_models=["Mega Tree"], max_brightness=100)
    assert c.animating()
    a, al = c.composite(now=1.0)
    b, _ = c.composite(now=1.6)
    tree_px = [i for i in range(layout.count) if layout.model_of[i] == tree]
    assert all(al[i] for i in tree_px)
    assert any(a[i * 3:i * 3 + 3] != b[i * 3:i * 3 + 3] for i in tree_px)
    assert max(a[i * 3 + k] for i in tree_px for k in range(3)) <= 100  # brightness cap
    # effect limited to allowed props
    c.apply([{"t": "effect", "fx": "fire", "m": -1}], owner=False, allowed_models=["Mega Tree"])
    assert not any(al[i] for i in range(layout.count) if layout.model_of[i] != tree)
    # painting over an effect pixel replaces it
    c.apply([{"t": "model", "m": tree, "c": "#00ff00"}], owner=False)
    assert not c.visitor.has_fx() and not c.animating()
    assert "strobe" not in [e["id"] for e in effect_list(owner=False)]
    assert "strobe" in [e["id"] for e in effect_list(owner=True)]


def test_effects_survive_looks(app):
    app.owner_paint([{"t": "effect", "fx": "twinkle", "m": 0, "c": "#ffffff", "c2": "#000020"}])
    app.save_look("Twinkle Roof")
    app.owner_action("release")
    assert not app.canvas.animating()
    app.load_look("Twinkle Roof")
    assert app.canvas.animating()
    assert list(app.canvas.base.fx.values())[0]["fx"] == "twinkle"


def test_too_many_effects_is_an_error(layout):
    from pmh.canvas import MAX_EFFECTS
    c = Canvas(layout)
    for slot in range(1, MAX_EFFECTS + 1):  # every slot in use by some pixel
        c.base.fx[slot] = {"fx": "rainbow"}
        c.base.fxmap[slot] = slot
    with pytest.raises(OpError):
        c.base.add_fx({"fx": "rainbow"})
    c.base.fxmap[1] = 0  # free one slot -> it gets reused
    assert c.base.add_fx({"fx": "rainbow"}) == 1


# --------------------------------------------------------------------- tunnel
def test_parse_quick_url():
    line = "2026-11-28T10:00:00Z INF |  https://brave-lights-tree-cat.trycloudflare.com                 |"
    assert parse_quick_url(line) == "https://brave-lights-tree-cat.trycloudflare.com"
    assert parse_quick_url("INF Requesting new quick Tunnel on https://api.trycloudflare.com...") is None
    assert parse_quick_url("nothing here") is None


def test_tunnel_token_is_secret(app, tmp_path):
    tok = "eyJ" + "a" * 120
    app.update_settings({"tunnel_token": tok, "tunnel_mode": "token", "tunnel_hostname": "paint.example.com"})
    st = json.dumps(app.owner_status())
    assert tok not in st and app.tunnel.status()["tokenSet"]
    assert oct(os.stat(app.tunnel.token_path).st_mode & 0o777) == "0o600"
    assert app.public_join_base() == "https://paint.example.com"
    with pytest.raises(ValueError):
        app.update_settings({"tunnel_token": "short; rm -rf /"})
    app.update_settings({"tunnel_mode": "off"})
    app.stop()


def test_global_wrong_code_brake(app):
    good = app.current_code()
    bad = "000000" if good != "000000" else "111111"
    for k in range(31):
        with pytest.raises(JoinError):
            app.join(f"203.0.113.{k}", f"d{k}", bad, "", "")
    with pytest.raises(JoinError) as e:
        app.join("198.51.100.7", "fresh", good, "", "")
    assert e.value.status == 429


# ------------------------------------------------------------------ HTTP layer
def _serve(app):
    import threading
    from pmh.server import make_servers
    app.settings.values["visitor_port"] = 0
    app.settings.values["admin_port"] = 0
    vs, ad = make_servers(app, os.path.join(os.path.dirname(HERE), "www"), "127.0.0.1")
    threading.Thread(target=vs.serve_forever, daemon=True).start()
    return vs


def _req(port, method, path, body=None, headers=None, jar=None):
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    h = {"X-PMH": "1", "Content-Type": "application/json", **(headers or {})}
    if jar:
        h["Cookie"] = "; ".join(f"{k}={v}" for k, v in jar.items())
    c.request(method, path, json.dumps(body) if body is not None else None, h)
    r = c.getresponse()
    data = r.read()
    if jar is not None:
        for v in r.headers.get_all("Set-Cookie") or []:
            k, _, rest = v.partition("=")
            jar[k] = rest.split(";")[0]
    return r.status, (json.loads(data) if data and data[:1] in b"{[" else data), r.headers


def test_cf_ip_trusted_only_with_tunnel_and_poll(app):
    vs = _serve(app)
    port = vs.server_address[1]
    try:
        # tunnel off: CF-Connecting-IP is ignored, so spoofing it can't dodge the lockout
        for k in range(5):
            _req(port, "POST", "/api/join", {"code": "x"}, {"CF-Connecting-IP": f"9.9.9.{k}"})
        st, body, _ = _req(port, "POST", "/api/join", {"code": app.current_code()}, {"CF-Connecting-IP": "8.8.8.8"})
        assert st == 429
        app.lockout.clear()
        # tunnel on: header is the visitor's real address and cookies are Secure
        app.settings.values["tunnel_mode"] = "quick"
        jar = {}
        st, body, h = _req(port, "POST", "/api/join", {"code": app.current_code(), "nick": "Remote"},
                           {"CF-Connecting-IP": "203.0.113.50"}, jar)
        assert st == 200 and "Secure" in h.get("Set-Cookie")
        assert app.sessions.get(jar["pmh_s"]).ip == "203.0.113.50"
        app.tick()
        st, poll, _ = _req(port, "GET", "/api/poll?v=-1", jar=jar)
        assert st == 200 and poll["status"]["state"] == "active" and "frame" in poll
        v = poll["frame"]["v"]
        st, poll2, _ = _req(port, "GET", f"/api/poll?v={v}", jar=jar)
        assert "frame" not in poll2  # unchanged, nothing animating
        _req(port, "POST", "/api/paint", {"ops": [{"t": "effect", "fx": "chase", "m": 0}]}, jar=jar)
        app._cache_frame(*app.canvas.composite())
        st, poll3, _ = _req(port, "GET", f"/api/poll?v={v}", jar=jar)
        assert poll3["animating"] and "frame" in poll3
        st, lay, _ = _req(port, "GET", "/api/layout", jar=jar)
        assert "strobe" not in [e["id"] for e in lay["effects"]]
    finally:
        vs.shutdown()
        app.settings.values["tunnel_mode"] = "off"
