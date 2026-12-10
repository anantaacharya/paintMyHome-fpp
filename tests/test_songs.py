import json
import os
import subprocess
import sys
import time
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "daemon"))
sys.path.insert(0, HERE)

from pmh import ai as ai_mod  # noqa: E402
from pmh.ai import BudgetError, Planner, TokenLedger  # noqa: E402
from pmh.app import App, JoinError  # noqa: E402
from pmh.audio import analyze  # noqa: E402
from pmh.effects import FxContext  # noqa: E402
from pmh.layout import load_layout  # noqa: E402
from pmh.planner import SHOW_EFFECTS, build_prompt, plan_schema, rule_plan, validate_plan  # noqa: E402
from pmh.settings import Settings  # noqa: E402
from pmh.show import ShowRenderer  # noqa: E402
from pmh.songs import looks_like_mp3, youtube_id  # noqa: E402

import make_song  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "virtualdisplaymap")
needs_ffmpeg = pytest.mark.skipif(subprocess.run(["which", "ffmpeg"], capture_output=True).returncode != 0,
                                  reason="ffmpeg not installed")


@pytest.fixture(scope="module")
def song_mp3(tmp_path_factory):
    d = tmp_path_factory.mktemp("song")
    wav, mp3 = str(d / "s.wav"), str(d / "s.mp3")
    make_song.make(wav, 124)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", wav, "-b:a", "128k", mp3], check=True)
    return mp3


@pytest.fixture(scope="module")
def analysis(song_mp3):
    return analyze(song_mp3)


@pytest.fixture
def layout():
    return load_layout(FIXTURE)


# ------------------------------------------------------------------- analysis
@needs_ffmpeg
def test_analysis_finds_tempo_and_sections(analysis):
    assert abs(analysis["bpm"] - 124) < 4
    assert [s["label"] for s in analysis["sections"]] == ["A", "B", "A", "B"]
    assert [s["level"] for s in analysis["sections"]] == ["low", "high", "low", "high"]
    assert 85 < analysis["duration"] < 95
    assert len(analysis["beats"]) > 150


# -------------------------------------------------------------------- planner
@needs_ffmpeg
def test_rule_plan_is_valid_and_complete(analysis, layout):
    p = validate_plan(rule_plan("yt-abc", analysis, layout), analysis, layout)
    assert len(p["sections"]) == len(analysis["sections"])
    for sec in p["sections"]:
        assert sec["cues"][0]["props"] == ["*"]
        assert all(c["effect"] in SHOW_EFFECTS for c in sec["cues"])
    # same label + level => same look
    assert p["sections"][0]["cues"] == p["sections"][2]["cues"]


@needs_ffmpeg
def test_validate_plan_sanitizes_ai_output(analysis, layout):
    raw = {"mood": "x" * 500, "sections": [
        {"section": 0, "cues": [{"props": ["roof left", "Nope"], "effect": "strobe", "c": "#fff", "c2": "red",
                                 "speed": 999, "size": -5, "react": "explode"},
                                {"props": ["Roof Left"], "effect": "chase", "c": "#FF0000", "c2": "bad",
                                 "speed": 999, "size": -5, "react": "explode"}]},
        {"section": 99, "cues": []},
        "junk",
    ]}
    p = validate_plan(raw, analysis, layout)
    assert len(p["mood"]) <= 80
    s0 = p["sections"][0]["cues"]
    assert s0[0]["props"] == ["*"]  # coverage cue added
    chase = s0[1]
    assert chase["effect"] == "chase" and chase["props"] == ["Roof Left"]
    assert chase["c"] == "#ff0000" and chase["c2"] == "#000000" and chase["speed"] == 100 and chase["size"] == 1
    assert chase["react"] == "none"
    assert all(c["effect"] != "strobe" for sec in p["sections"] for c in sec["cues"])
    assert len(p["sections"]) == len(analysis["sections"])  # missing sections filled
    with pytest.raises(ValueError):
        validate_plan({"sections": [{"cues": [{"effect": "nope"}]}]}, analysis, layout)


@needs_ffmpeg
def test_prompt_is_small_and_schema_has_no_numeric_constraints(analysis, layout):
    prompt = build_prompt("Jingle", analysis, layout)
    assert len(prompt) < 6000 and "Mega Tree" in prompt and "beats" not in prompt
    s = json.dumps(plan_schema())
    assert "minimum" not in s and "maxLength" not in s and '"strobe"' not in s


# ------------------------------------------------------------------- renderer
@needs_ffmpeg
def test_show_renderer_changes_with_music(analysis, layout):
    plan = validate_plan(rule_plan("yt-abc", analysis, layout), analysis, layout)
    r = ShowRenderer(layout, FxContext(layout), analysis, plan, 200)
    n = layout.count
    frames = []
    for t in (5.0, 30.0, 30.3, 60.0):
        rgb, al = bytearray(n * 3), bytearray(n)
        r.render(t, rgb, al)
        assert all(al) and max(rgb) <= 200
        frames.append(bytes(rgb))
    assert frames[1] != frames[2]  # animates
    assert r.section_at(5) == 0 and r.section_at(30) == 1 and r.section_at(60) == 2


# --------------------------------------------------------------------- budget
def test_ledger_reserve_settle_and_night_rollover(tmp_path):
    import datetime as dt
    L = TokenLedger(str(tmp_path / "u.json"))
    t = dt.datetime(2026, 12, 1, 20, 0)
    night = L.reserve(6000, 10000, 12, now=t)
    with pytest.raises(BudgetError):
        L.reserve(5000, 10000, 12, now=t)  # 6000 reserved + 5000 > 10000
    L.settle(night, 6000, 3500, "song", 12)
    st = L.status(10000, 12, now=t)
    assert st["used"] == 3500 and st["reserved"] == 0 and st["remaining"] == 6500
    # 1 am is still the same night; noon the next day is a new night
    assert L.status(10000, 12, now=dt.datetime(2026, 12, 2, 1, 0))["used"] == 3500
    assert L.status(10000, 12, now=dt.datetime(2026, 12, 2, 12, 1))["used"] == 0


class FakeAnthropic:
    """Stands in for the anthropic SDK: records what the planner sends."""
    calls = []

    class APIStatusError(Exception):
        message = "err"
        status_code = 500

    class APIConnectionError(Exception):
        pass

    class RateLimitError(APIStatusError):
        pass

    def __init__(self, **kw):
        outer = self

        class Msgs:
            def count_tokens(self, **k):
                return types.SimpleNamespace(input_tokens=2100)

            def create(self, **k):
                FakeAnthropic.calls.append(k)
                plan = {"mood": "cozy", "sections": [{"section": i, "cues": [
                    {"props": ["*"], "effect": "twinkle", "c": "#ff0000", "c2": "#002200", "speed": 40, "size": 50,
                     "react": "bass"}]} for i in range(4)]}
                return types.SimpleNamespace(
                    stop_reason="end_turn", content=[types.SimpleNamespace(type="text", text=json.dumps(plan))],
                    usage=types.SimpleNamespace(input_tokens=2100, output_tokens=900, cache_creation_input_tokens=0,
                                                cache_read_input_tokens=0))
        self.messages = Msgs()


@pytest.fixture
def fake_anthropic(monkeypatch):
    FakeAnthropic.calls = []
    mod = types.ModuleType("anthropic")
    for k in ("APIStatusError", "APIConnectionError", "RateLimitError"):
        setattr(mod, k, getattr(FakeAnthropic, k))
    mod.Anthropic = FakeAnthropic
    monkeypatch.setitem(sys.modules, "anthropic", mod)
    return FakeAnthropic


@needs_ffmpeg
def test_planner_caps_max_tokens_to_budget(tmp_path, fake_anthropic, analysis, layout):
    s = Settings(str(tmp_path))
    s.update({"ai_provider": "anthropic", "ai_nightly_tokens": 9000, "ai_song_tokens": 6000})
    p = Planner(str(tmp_path), s)
    p.set_key("sk-ant-test-key-123456")
    plan, used = p.plan("Song", analysis, layout)
    call = fake_anthropic.calls[-1]
    assert call["max_tokens"] == 6000 - 2100  # per-song cap minus exact input
    assert call["model"] == "claude-opus-5-5" and "fallbacks" not in call
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert used == 3000
    st = p.status()
    assert st["used"] == 3000 and st["reserved"] == 0
    # second song: 6000 left tonight -> capped at 6000 - 2100 again; third: only 2100 left -> refused, no call
    p.plan("Song 2", analysis, layout)
    assert fake_anthropic.calls[-1]["max_tokens"] == 6000 - 2100
    n = len(fake_anthropic.calls)
    with pytest.raises(BudgetError):
        p.plan("Song 3", analysis, layout)
    assert len(fake_anthropic.calls) == n  # nothing was sent
    assert p.status()["used"] == 6000


def test_key_is_private(tmp_path):
    s = Settings(str(tmp_path))
    p = Planner(str(tmp_path), s)
    p.set_key("sk-ant-secret-abcdef")
    assert oct(os.stat(p.key_path).st_mode & 0o777) == "0o600"
    assert "sk-ant" not in json.dumps(p.status())
    with pytest.raises(ValueError):
        p.set_key("has space")


# ------------------------------------------------------------------ intake
def test_youtube_url_validation():
    ok = ["https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ?t=3",
          "https://m.youtube.com/watch?feature=x&v=dQw4w9WgXcQ", "https://www.youtube.com/shorts/dQw4w9WgXcQ",
          "https://music.youtube.com/watch?v=dQw4w9WgXcQ&list=RD"]
    for u in ok:
        assert youtube_id(u) == "dQw4w9WgXcQ", u
    bad = ["https://evil.com/watch?v=dQw4w9WgXcQ", "https://www.youtube.com.evil.com/watch?v=dQw4w9WgXcQ",
           "file:///etc/passwd", "--exec=rm", "https://www.youtube.com/playlist?list=PL123", "https://youtu.be/short"]
    for u in bad:
        assert youtube_id(u) is None, u


def test_mp3_sniffing():
    assert looks_like_mp3(b"ID3\x04") and looks_like_mp3(b"\xff\xfb\x90\x00")
    assert not looks_like_mp3(b"\x7fELF") and not looks_like_mp3(b"<?ph")


# ------------------------------------------------------------- app + player
@pytest.fixture
def app(tmp_path):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "virtualdisplaymap").write_text(open(FIXTURE).read())
    a = App(str(tmp_path / "data"), str(cfg), "http://127.0.0.1:9", str(tmp_path))
    yield a
    a.player.current = None


def wait_status(app, sid, want, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        m = app.songs.get(sid)
        if m and m["status"] in want:
            return m
        time.sleep(0.2)
    raise AssertionError(f"song stuck in {app.songs.get(sid)}")


@needs_ffmpeg
def test_visitor_upload_needs_approval_then_plays(app, song_mp3):
    data = open(song_mp3, "rb").read()
    s = app.join("10.0.0.5", "dev1", app.current_code(), "", "Ann")
    s2 = app.join("10.0.0.6", "dev2", app.current_code(), "", "Bo")
    app.tick()
    with pytest.raises(JoinError):  # not their turn
        app.visitor_song_request(s2.token, "dev2", "youtube", "https://youtu.be/dQw4w9WgXcQ")
    with pytest.raises(JoinError):
        app.visitor_song_request(s.token, "dev1", "upload", b"not an mp3 at all", "x.mp3")
    r = app.visitor_song_request(s.token, "dev1", "upload", data, "My Song.mp3")
    assert r["status"] == "waiting"
    with pytest.raises(JoinError):  # one request per phone per cooldown
        app.visitor_song_request(s.token, "dev1", "youtube", "https://youtu.be/dQw4w9WgXcQ")
    sid = app.song_requests["dev1"]["sid"]
    assert app.visitor_songs(s.token, "dev1")["mine"]["status"] == "waiting"
    app.owner_song("approve", sid)
    m = wait_status(app, sid, ("ready", "error"))
    assert m["status"] == "ready", m
    assert m["planner"] == "rules" and abs(m["bpm"] - 124) < 4
    assert os.path.exists(app.songs.audio_path(sid))
    assert not os.path.exists(app.songs._path(sid, "upload.bin"))  # raw upload removed
    # player tries FPP (unreachable here) -> error reported, nothing crashes
    app.player.tick(app.make_renderer)
    assert "couldn't play" in app.player.error


@needs_ffmpeg
def test_show_layer_drives_canvas(app, song_mp3, monkeypatch):
    sid = app.songs.add_upload(open(song_mp3, "rb").read(), "x.mp3", public=True)["id"]
    wait_status(app, sid, ("ready",))
    monkeypatch.setattr(app.player, "_cmd", lambda name, args: "Playing")
    monkeypatch.setattr(app.player, "_status", lambda: {"status_name": "idle"})
    app.owner_song("play", sid)
    app.player.tick(app.make_renderer)
    assert app.player.current and app.canvas.animating()
    rgb, al = app.canvas.composite()
    assert all(al)
    # visitors still paint on top of the song show
    app.canvas.apply([{"t": "model", "m": 0, "c": "#00ff00"}], owner=False)
    rgb, al = app.canvas.composite()
    assert tuple(rgb[0:3]) == (0, 255, 0)
    # visitors can pick public songs; the list never exposes private ones
    lst = app.visitor_songs(None, "x")["library"]
    assert [x["id"] for x in lst] == [sid] and set(lst[0]) == {"id", "title", "duration"}
    app.player.current["start"] -= 1000  # song over
    assert app.player.position() == (None, 0.0) and app.player.current is None


@needs_ffmpeg
def test_youtube_audio_is_temporary(app, song_mp3, monkeypatch):
    # stand-in yt-dlp: "downloads" the test song and prints a title
    os.makedirs(app.songs.bin_dir, exist_ok=True)
    count = os.path.join(app.songs.bin_dir, "count")
    with open(os.path.join(app.songs.bin_dir, "yt-dlp"), "w") as f:
        f.write(f"""import sys, shutil, os
out = sys.argv[sys.argv.index("-o") + 1].replace("%(ext)s", "m4a")
shutil.copy({song_mp3!r}, out)
open({count!r}, "a").write("x")
print("Fake Carol")
""")
    m = app.songs.add_youtube("https://youtu.be/dQw4w9WgXcQ", public=True)
    sid = m["id"]
    m = wait_status(app, sid, ("ready", "error"))
    assert m["status"] == "ready" and m["title"] == "Fake Carol", m
    assert app.songs.has_audio(sid) and open(count).read() == "x"
    plan_before = app.songs._read(sid, "plan.json")

    monkeypatch.setattr(app.player, "_cmd", lambda name, args: "Playing")
    monkeypatch.setattr(app.player, "_status", lambda: {"status_name": "idle"})
    app.player.enqueue(sid)
    app.player.tick(app.make_renderer)
    assert app.player.current
    app.player.stop("finished")
    # audio gone right after playing; the light sequence is kept
    assert not app.songs.has_audio(sid)
    assert app.songs.get(sid)["status"] == "ready" and app.songs._read(sid, "analysis.json")
    assert app.songs.list()[0]["audio"] is False

    # replay: audio is fetched again, plan is reused (no planning / AI tokens)
    app.player.enqueue(sid)
    app.player.tick(app.make_renderer)  # triggers re-download, doesn't play yet
    assert app.player.current is None
    wait_status(app, sid, ("ready",))
    for _ in range(50):
        if app.songs.has_audio(sid):
            break
        time.sleep(0.1)
    assert open(count).read() == "xx"
    assert app.songs._read(sid, "plan.json") == plan_before
    app.player.tick(app.make_renderer)
    assert app.player.current and app.player.current["id"] == sid
    app.player.current = None  # pretend it was cut off: the sweep still deletes it after 24 h

    old = time.time() - 25 * 3600
    os.utime(app.songs.audio_path(sid), (old, old))
    app.songs.sweep(keep={sid})
    assert app.songs.has_audio(sid)  # queued/playing songs are left alone
    app.songs.sweep()
    assert not app.songs.has_audio(sid)


def test_works_without_optional_tools(tmp_path):
    """Painting/visitors must work on an FPP with no numpy, ffmpeg or anthropic."""
    code = f"""
import sys, importlib.abc
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name.split('.')[0] in ('numpy', 'anthropic'):
            raise ImportError('blocked: ' + name)
sys.meta_path.insert(0, Block())
sys.path.insert(0, {os.path.join(os.path.dirname(HERE), 'daemon')!r})
import os, shutil, time
shutil.which = lambda n: None  # no ffmpeg either
from pmh.app import App
os.makedirs({str(tmp_path / 'config')!r}, exist_ok=True)
shutil.copy({FIXTURE!r}, {str(tmp_path / 'config' / 'virtualdisplaymap')!r})
a = App({str(tmp_path / 'data')!r}, {str(tmp_path / 'config')!r}, 'http://127.0.0.1:9', {str(tmp_path)!r})
a.owner_paint([{{"t": "effect", "fx": "rainbow", "m": -1}}])
assert a.canvas.animating()
st = a.songs_status()["tools"]
assert not st["numpy"] and not st["anthropic"] and not st["ffmpeg"], st
m = a.songs.add_upload(b"ID3" + b"x" * 5000, "a.mp3")
for _ in range(50):
    m = a.songs.get(m["id"])
    if m["status"] == "error":
        break
    time.sleep(0.1)
assert "Install song tools" in m["error"], m
print("OK")
"""
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip().endswith("OK"), out.stderr[-2000:]


def test_tool_installer_reports_progress_and_failure(monkeypatch):
    from pmh import tools
    events = []
    inst = tools.ToolInstaller(lambda k, m: events.append(m))
    ran = []

    def fake_cmd(args, timeout):
        ran.append(args)
        inst._say("$ " + " ".join(args))
        return 1 if "pip" in args else 0
    monkeypatch.setattr(inst, "_cmd", fake_cmd)
    monkeypatch.setattr(tools.shutil, "which", lambda n: None)
    monkeypatch.setattr(tools, "have_numpy", lambda: False)
    monkeypatch.setattr(tools, "have_anthropic", lambda: False)
    inst.start(want_ai=True)
    for _ in range(50):
        if not inst.running:
            break
        time.sleep(0.05)
    assert ran[0][:2] == ["apt-get", "install"] and "ffmpeg" in ran[0] and "python3-numpy" in ran[0]
    assert any("--break-system-packages" in a for a in ran)
    st = inst.status()
    # apt "worked" but the stubbed checks still say ffmpeg/numpy are missing -> problems
    assert st["ok"] is False and "built-in connection" in st["log"]
    assert "problems" in events[-1]


def test_pip_failure_on_arm_retries_with_piwheels_and_is_not_fatal(monkeypatch):
    from pmh import tools
    inst = tools.ToolInstaller(lambda k, m: None)
    ran = []

    def fake_cmd(args, timeout):
        ran.append(args)
        if "pip" in args:
            inst._say("error: subprocess-exited-with-error (building pydantic-core needs Rust)")
            return 1
        return 0
    monkeypatch.setattr(inst, "_cmd", fake_cmd)
    monkeypatch.setattr(tools.platform, "machine", lambda: "armv7l")
    monkeypatch.setattr(tools.shutil, "which", lambda n: "/usr/bin/ffmpeg")
    monkeypatch.setattr(tools, "have_numpy", lambda: True)
    monkeypatch.setattr(tools, "have_anthropic", lambda: False)
    inst.start(want_ai=True)
    for _ in range(50):
        if not inst.running:
            break
        time.sleep(0.05)
    pips = [a for a in ran if "pip" in a]
    assert len(pips) == 2 and "https://www.piwheels.org/simple" in pips[1]
    st = inst.status()
    assert st["ok"] is True  # Claude still works without the library
    assert "pydantic-core" in st["log"] and "built-in connection" in st["log"]


@needs_ffmpeg
def test_claude_without_sdk_uses_builtin_https(tmp_path, monkeypatch, analysis, layout):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, dict(self.headers), body))
            if self.path == "/v1/messages/count_tokens":
                out = {"input_tokens": 2000}
            else:
                plan = {"mood": "glow", "sections": [{"section": i, "cues": [
                    {"props": ["*"], "effect": "breathe", "c": "#ff0000", "c2": "#000000", "speed": 30, "size": 50,
                     "react": "energy"}]} for i in range(4)]}
                out = {"stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps(plan)}],
                       "usage": {"input_tokens": 2000, "output_tokens": 700}}
            b = json.dumps(out).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(ai_mod._HttpClaude, "API", f"http://127.0.0.1:{srv.server_address[1]}")
    monkeypatch.setitem(sys.modules, "anthropic", None)  # SDK not installed

    s = Settings(str(tmp_path))
    s.update({"ai_provider": "anthropic", "ai_song_tokens": 7000, "ai_nightly_tokens": 60000})
    p = Planner(str(tmp_path), s)
    p.set_key("sk-ant-test-key-abcdef")
    assert isinstance(ai_mod._claude_client("k"), ai_mod._HttpClaude)
    plan, used = p.plan("Song", analysis, layout)
    srv.shutdown()
    assert plan["mood"] == "glow" and used == 2700
    (cpath, ch, cbody), (mpath, mh, mbody) = seen
    assert cpath == "/v1/messages/count_tokens" and mpath == "/v1/messages"
    hdr = {k.lower(): v for k, v in mh.items()}
    assert hdr["x-api-key"] == "sk-ant-test-key-abcdef" and hdr["anthropic-version"] == "2026-10-21"
    assert mbody["max_tokens"] == 7000 - 2000 and mbody["model"] == "claude-opus-5-5"
    assert mbody["output_config"]["format"]["type"] == "json_schema"
    assert not {"temperature", "top_p", "top_k", "fallbacks"} & set(mbody)
    assert p.status()["used"] == 2700
