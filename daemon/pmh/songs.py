"""Songs: fetch (YouTube / upload / FPP music folder), prepare (analyze + plan), play.

Every song is converted to a clean MP3 in FPP's music folder as
``pmh-<id>.mp3`` (so FPP can play it) and gets ``analysis.json`` and
``plan.json`` in ``plugindata/.../songs/<id>/``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

from . import audio
from .ai import BudgetError
from .planner import rule_plan, validate_plan

log = logging.getLogger("pmh.songs")

YT_RE = re.compile(
    r"^https?://(?:www\.|m\.|music\.)?(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})(?:[?&#].*)?$")
ID_RE = re.compile(r"^(yt|up|fl)-[A-Za-z0-9_-]{6,20}$")
YTDLP_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"
MAX_UPLOAD = 25 * 1024 * 1024
YT_AUDIO_MAX_AGE = 24 * 3600  # YouTube audio is temporary: deleted after playing, or after this


class SongError(Exception):
    pass


def youtube_id(url: str) -> str | None:
    if not isinstance(url, str) or len(url) > 300:
        return None
    m = YT_RE.match(url.strip())
    return m.group(1) if m else None


def looks_like_mp3(head: bytes) -> bool:
    return head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)


class SongLibrary:
    def __init__(self, data_dir: str, music_dir: str, settings, planner, layout_fn, log_event):
        self.dir = os.path.join(data_dir, "songs")
        self.bin_dir = os.path.join(data_dir, "bin")
        self.music_dir = music_dir
        self.settings = settings
        self.planner = planner
        self.layout_fn = layout_fn
        self.log_event = log_event
        os.makedirs(self.dir, exist_ok=True)
        self._lock = threading.RLock()
        self._jobs: queue.Queue = queue.Queue()
        self._meta: dict[str, dict] = {}
        for sid in os.listdir(self.dir):
            m = self._read(sid, "meta.json")
            if m and ID_RE.match(sid):
                if m.get("status") not in ("ready", "error", "waiting"):
                    m["status"] = "queued"  # was interrupted by a restart
                    self._jobs.put(sid)
                self._meta[sid] = m
        threading.Thread(target=self._worker, name="songs", daemon=True).start()

    # ---------------------------------------------------------------- files
    def _path(self, sid, name=""):
        if not ID_RE.match(sid):
            raise SongError("bad song id")
        return os.path.join(self.dir, sid, name)

    def _read(self, sid, name):
        try:
            with open(os.path.join(self.dir, sid, name)) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _write(self, sid, name, data):
        os.makedirs(self._path(sid), exist_ok=True)
        p = self._path(sid, name)
        with open(p + ".tmp", "w") as f:
            json.dump(data, f)
        os.replace(p + ".tmp", p)

    def audio_name(self, sid):
        return f"pmh-{sid}.mp3"

    def audio_path(self, sid):
        return os.path.join(self.music_dir, self.audio_name(sid))

    def _save_meta(self, sid):
        self._write(sid, "meta.json", self._meta[sid])

    def _update(self, sid, **kw):
        with self._lock:
            self._meta[sid].update(kw)
            self._save_meta(sid)

    # ----------------------------------------------------------------- tools
    def ytdlp(self) -> str | None:
        p = os.path.join(self.bin_dir, "yt-dlp")
        return p if os.path.isfile(p) else None

    def install_ytdlp(self) -> str:
        os.makedirs(self.bin_dir, exist_ok=True)
        dest = os.path.join(self.bin_dir, "yt-dlp")
        tmp = dest + ".download"
        with urllib.request.urlopen(YTDLP_URL, timeout=120) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
        out = subprocess.run([sys.executable, tmp, "--version"], capture_output=True, text=True, timeout=60)
        if out.returncode != 0:
            os.remove(tmp)
            raise SongError("downloaded yt-dlp doesn't run: " + (out.stderr or "")[-200:])
        os.replace(tmp, dest)
        return out.stdout.strip()

    def tools(self) -> dict:
        try:
            import numpy  # noqa: F401
            np_ok = True
        except ImportError:
            np_ok = False
        return {"ffmpeg": bool(shutil.which("ffmpeg")), "numpy": np_ok, "ytdlp": bool(self.ytdlp())}

    # ----------------------------------------------------------------- list
    def list(self, public_only=False) -> list[dict]:
        with self._lock:
            out = [dict(m, audio=self.has_audio(m["id"])) for m in self._meta.values()
                   if not public_only or (m.get("public") and m.get("status") == "ready")]
        out.sort(key=lambda m: m.get("created", 0), reverse=True)
        if public_only:
            return [{"id": m["id"], "title": m["title"], "duration": m.get("duration")} for m in out]
        return out

    def get(self, sid) -> dict | None:
        with self._lock:
            m = self._meta.get(sid)
            return dict(m) if m else None

    def pending_count(self) -> int:
        with self._lock:
            return sum(1 for m in self._meta.values() if m["status"] not in ("ready", "error"))

    def music_files(self) -> list[str]:
        try:
            return sorted(f for f in os.listdir(self.music_dir)
                          if f.lower().endswith((".mp3", ".m4a", ".ogg", ".wav", ".flac")) and not f.startswith("pmh-"))[:500]
        except OSError:
            return []

    # ------------------------------------------------------------------ add
    def _new(self, sid, title, source, url="", requested_by="", approved=True, public=False) -> dict:
        with self._lock:
            if sid in self._meta:
                m = self._meta[sid]
                if m["status"] == "error":
                    m.update(status="queued", error="")
                    self._save_meta(sid)
                    self._jobs.put(sid)
                return dict(m)
            ready_count = len(self._meta)
            if ready_count >= self.settings["songs_max_library"]:
                self._evict()
            m = {"id": sid, "title": title[:120], "source": source, "url": url, "status": "queued" if approved else "waiting",
                 "error": "", "created": time.time(), "public": public, "requested_by": requested_by[:20],
                 "planner": "", "tokens": 0, "duration": None, "bpm": None}
            self._meta[sid] = m
            self._save_meta(sid)
            if approved:
                self._jobs.put(sid)
            return dict(m)

    def _evict(self):
        """Library full: drop the oldest song that isn't public."""
        cands = sorted((m for m in self._meta.values() if not m.get("public") and m["status"] in ("ready", "error")),
                       key=lambda m: m.get("created", 0))
        if not cands:
            raise SongError("the song library is full; delete some songs first")
        self.delete(cands[0]["id"])

    def add_youtube(self, url: str, requested_by="", approved=True, public=False) -> dict:
        vid = youtube_id(url)
        if not vid:
            raise SongError("that isn't a YouTube video link")
        return self._new("yt-" + vid, f"YouTube {vid}", "youtube", f"https://www.youtube.com/watch?v={vid}",
                         requested_by, approved, public)

    def add_upload(self, data: bytes, filename: str, requested_by="", approved=True, public=False) -> dict:
        if not data or len(data) > MAX_UPLOAD:
            raise SongError("MP3 must be under 25 MB")
        if not looks_like_mp3(data[:4]):
            raise SongError("that file isn't an MP3")
        sid = "up-" + hashlib.sha256(data).hexdigest()[:16]
        os.makedirs(self._path(sid), exist_ok=True)
        with open(self._path(sid, "upload.bin"), "wb") as f:
            f.write(data)
        title = re.sub(r"[^\w .,'()&-]", "", os.path.splitext(os.path.basename(filename or "song"))[0])[:80] or "Uploaded song"
        return self._new(sid, title, "upload", "", requested_by, approved, public)

    def add_music_file(self, name: str, public=True) -> dict:
        if name not in self.music_files():
            raise SongError("no such file in FPP's music folder")
        sid = "fl-" + hashlib.sha256(name.encode()).hexdigest()[:16]
        return self._new(sid, os.path.splitext(name)[0], "file", name, "", True, public)

    # --------------------------------------------------------------- actions
    def approve(self, sid):
        with self._lock:
            m = self._meta.get(sid)
            if not m or m["status"] != "waiting":
                raise SongError("nothing to approve")
            m["status"] = "queued"
            self._save_meta(sid)
        self._jobs.put(sid)

    def retry(self, sid):
        with self._lock:
            m = self._meta.get(sid)
            if not m or m["status"] != "error":
                raise SongError("nothing to retry")
            m.update(status="queued", error="")
            self._save_meta(sid)
        self._jobs.put(sid)

    # ------------------------------------------------- temporary YouTube audio
    def has_audio(self, sid) -> bool:
        return os.path.exists(self.audio_path(sid))

    def refetch(self, sid):
        """Ready song whose temporary audio was deleted: download it again (no AI tokens)."""
        with self._lock:
            m = self._meta.get(sid)
            if not m or m["status"] != "ready" or self.has_audio(sid):
                return
            m.update(status="queued", error="")
            self._save_meta(sid)
        self._jobs.put(sid)

    def drop_temp_audio(self, sid):
        """Delete YouTube audio once it has played: only the light sequence data is kept."""
        m = self.get(sid)
        if m and m["source"] == "youtube":
            try:
                os.remove(self.audio_path(sid))
                log.info("deleted temporary YouTube audio for %s", sid)
            except FileNotFoundError:
                pass

    def sweep(self, keep=()):
        """Delete YouTube audio older than YT_AUDIO_MAX_AGE that isn't playing or queued."""
        now = time.time()
        for m in self.list():
            if m["source"] != "youtube" or m["id"] in keep:
                continue
            p = self.audio_path(m["id"])
            try:
                if now - os.path.getmtime(p) > YT_AUDIO_MAX_AGE:
                    os.remove(p)
                    log.info("deleted expired YouTube audio for %s", m["id"])
            except FileNotFoundError:
                pass

    def set_public(self, sid, public: bool):
        self._update(sid, public=bool(public))

    def replan(self, sid, use_ai: bool):
        m = self.get(sid)
        if not m or m["status"] not in ("ready", "error") or not os.path.exists(self._path(sid, "analysis.json")):
            raise SongError("song isn't analyzed yet")
        self._update(sid, status="queued", error="", force_ai=use_ai, force_rules=not use_ai)
        self._jobs.put(sid)

    def delete(self, sid):
        with self._lock:
            self._meta.pop(sid, None)
            shutil.rmtree(self._path(sid), ignore_errors=True)
            try:
                os.remove(self.audio_path(sid))
            except FileNotFoundError:
                pass

    def load(self, sid):
        """(meta, analysis, plan) for a ready song."""
        m = self.get(sid)
        if not m or m["status"] != "ready":
            raise SongError("song isn't ready")
        a, p = self._read(sid, "analysis.json"), self._read(sid, "plan.json")
        if not a or not p:
            raise SongError("song files are missing")
        return m, a, validate_plan(p, a, self.layout_fn())

    # ---------------------------------------------------------------- worker
    def _worker(self):
        while True:
            sid = self._jobs.get()
            m = self.get(sid)
            if not m or m["status"] != "queued":
                continue
            try:
                self._prepare(sid, m)
            except (SongError, audio.AnalysisError) as e:
                self._update(sid, status="error", error=str(e))
                self.log_event("song", f"'{m['title']}' failed: {e}")
            except Exception as e:  # noqa: BLE001
                log.exception("song prep failed")
                self._update(sid, status="error", error=f"unexpected error: {e}")

    def _prepare(self, sid, m):
        s = self.settings
        dst = self.audio_path(sid)
        if not os.path.exists(dst):
            self._update(sid, status="downloading")
            with tempfile.TemporaryDirectory(dir=self._path(sid)) as tmp:
                if m["source"] == "youtube":
                    src, title = self._download_youtube(m["url"], tmp)
                    self._update(sid, title=title)
                elif m["source"] == "upload":
                    src = self._path(sid, "upload.bin")
                else:
                    src = os.path.join(self.music_dir, m["url"])
                self._to_mp3(src, dst, m["source"] == "upload")
            try:
                os.remove(self._path(sid, "upload.bin"))
            except FileNotFoundError:
                pass
        analysis = self._read(sid, "analysis.json")
        if not analysis:
            self._update(sid, status="analyzing")
            analysis = audio.analyze(dst, s["song_max_seconds"])
            self._write(sid, "analysis.json", analysis)
            self._update(sid, duration=analysis["duration"], bpm=analysis["bpm"])
        m = self.get(sid)
        if self._read(sid, "plan.json") and not m.get("force_ai") and not m.get("force_rules"):
            # audio was re-fetched for a replay: the sequence is already designed
            self._update(sid, status="ready", error="")
            return
        self._update(sid, status="planning")
        layout = self.layout_fn()
        plan, planner, tokens, note = None, "rules", 0, ""
        want_ai = not m.get("force_rules") and self.planner.enabled() and (
            m.get("force_ai") or not m.get("requested_by") or s["ai_for_visitor_songs"])
        if want_ai:
            try:
                raw, tokens = self.planner.plan(m["title"], analysis, layout)
                plan, planner = validate_plan(raw, analysis, layout), "ai"
            except BudgetError as e:
                note = str(e)
            except (RuntimeError, ValueError) as e:
                note = f"AI plan failed ({e}); used automatic plan"
        if plan is None:
            plan = rule_plan(sid, analysis, layout)
        self._write(sid, "plan.json", plan)
        self._update(sid, status="ready", planner=planner, tokens=m.get("tokens", 0) + tokens, note=note,
                     mood=plan.get("mood", ""), force_ai=False, force_rules=False, error="")
        self.log_event("song", f"'{m['title']}' ready ({'AI' if planner == 'ai' else 'automatic'} show"
                       f"{f', {tokens} tokens' if tokens else ''})")

    def _download_youtube(self, url, tmp):
        exe = self.ytdlp()
        if not exe:
            raise SongError("YouTube downloader not installed (owner: Songs → Install YouTube downloader)")
        if not shutil.which("ffmpeg"):
            raise SongError("ffmpeg is missing on the FPP")
        maxs = self.settings["song_max_seconds"]
        cmd = [sys.executable, exe, "--ignore-config", "--no-playlist", "--no-exec", "--no-warnings",
               "--socket-timeout", "30", "--max-filesize", "60M",
               "--match-filter", f"duration <= {maxs} & !is_live",
               "-f", "bestaudio/best", "-o", os.path.join(tmp, "dl.%(ext)s"),
               "--print", "after_move:%(title)s", "--", url]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired as e:
            raise SongError("download took too long") from e
        files = [f for f in os.listdir(tmp) if f.startswith("dl.")]
        if out.returncode != 0 or not files:
            lines = (out.stderr or out.stdout or "").strip().splitlines()
            errs = [ln for ln in lines if ln.startswith("ERROR:")]
            msg = (errs[-1] if errs else lines[-1] if lines else "unknown error")
            msg = re.sub(r";? *please report this issue.*$", "", msg.replace("ERROR: ", "", 1), flags=re.I)[:200]
            if "does not pass filter" in (out.stdout + out.stderr):
                msg = f"video is longer than {maxs // 60} minutes or is a live stream"
            raise SongError("YouTube download failed: " + msg)
        title = (out.stdout.strip().splitlines() or ["YouTube song"])[-1][:120]
        return os.path.join(tmp, files[0]), title

    def _to_mp3(self, src, dst, untrusted: bool):
        """Re-encode to a clean MP3 (also validates the input)."""
        maxs = self.settings["song_max_seconds"]
        tmp = dst + ".part.mp3"
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
        if untrusted:
            cmd += ["-f", "mp3"]  # only the MP3 demuxer may touch uploaded bytes
        cmd += ["-i", src, "-t", str(maxs), "-map_metadata", "-1", "-vn", "-ac", "2", "-ar", "44100",
                "-codec:a", "libmp3lame", "-b:a", "192k", tmp]
        try:
            os.makedirs(self.music_dir, exist_ok=True)
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise SongError(f"could not convert audio: {e}") from e
        if out.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 20000:
            try:
                os.remove(tmp)
            except FileNotFoundError:
                pass
            raise SongError("could not read that audio file")
        os.replace(tmp, dst)


class Player:
    """Plays a ready song through FPP and keeps the show clock."""

    def __init__(self, fpp_api: str, library: SongLibrary, settings, log_event):
        self.api = fpp_api.rstrip("/")
        self.lib = library
        self.settings = settings
        self.log_event = log_event
        self.lock = threading.RLock()
        self.current: dict | None = None  # {id, title, start, duration, renderer, paused_show}
        self.queue: list[str] = []  # song ids waiting to play
        self.error = ""

    def _cmd(self, name, args):
        req = urllib.request.Request(f"{self.api}/api/command/{urllib.request.quote(name)}",
                                     data=json.dumps(args).encode(), method="POST")
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read().decode(errors="replace")

    def _status(self) -> dict:
        with urllib.request.urlopen(f"{self.api}/api/fppd/status", timeout=5) as r:
            return json.loads(r.read())

    def enqueue(self, sid):
        with self.lock:
            if sid not in self.queue and (not self.current or self.current["id"] != sid):
                self.queue.append(sid)

    def play_next(self, sid):
        with self.lock:
            if sid in self.queue:
                self.queue.remove(sid)
            self.queue.insert(0, sid)

    def remove(self, sid):
        with self.lock:
            if sid in self.queue:
                self.queue.remove(sid)

    def start(self, sid, make_renderer) -> dict:
        m, analysis, plan = self.lib.load(sid)
        renderer = make_renderer(analysis, plan)
        paused = False
        try:
            if self.settings["song_pause_show"]:
                st = self._status()
                if st.get("status_name") == "playing":
                    self._cmd("Pause Playlist", [])
                    paused = True
            res = self._cmd("Play Media", [self.lib.audio_name(sid), "1", "0", "1"])
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise SongError(f"FPP couldn't play the song: {e}") from e
        if "rror" in res or "Could not" in res:
            raise SongError(f"FPP couldn't play the song: {res[:200]}")
        lat = self.settings["audio_latency_ms"] / 1000.0
        with self.lock:
            self.current = {"id": sid, "title": m["title"], "start": time.monotonic() + lat,
                            "duration": analysis["duration"], "renderer": renderer, "paused_show": paused}
        self.log_event("song", f"playing '{m['title']}'")
        return m

    def stop(self, why="stopped"):
        with self.lock:
            cur, self.current = self.current, None
        if not cur:
            return
        try:
            self._cmd("Stop Media", [self.lib.audio_name(cur["id"])])
        except (urllib.error.URLError, OSError):
            pass
        if cur["paused_show"]:
            try:
                self._cmd("Resume Playlist", [])
            except (urllib.error.URLError, OSError):
                pass
        self.lib.drop_temp_audio(cur["id"])
        self.log_event("song", f"'{cur['title']}' {why}")

    def position(self):
        """(renderer, t) for the song playing now, else (None, 0)."""
        with self.lock:
            cur = self.current
            if not cur:
                return None, 0.0
            t = time.monotonic() - cur["start"]
            if t <= cur["duration"] + 0.5:
                return cur["renderer"], max(0.0, t)
        self.stop("finished")
        return None, 0.0

    def tick(self, make_renderer):
        """Start the next queued song when nothing plays."""
        with self.lock:
            if self.current or not self.queue:
                return
            sid = self.queue[0]
            m = self.lib.get(sid)
            if not m:
                self.queue.pop(0)
                return
            if m["status"] == "error":
                self.queue.pop(0)
                return
            if m["status"] != "ready":
                return  # still preparing: wait
            if not self.lib.has_audio(sid):
                self.lib.refetch(sid)  # temporary YouTube audio was deleted: fetch it again
                return
            self.queue.pop(0)
        try:
            self.start(sid, make_renderer)
            self.error = ""
        except SongError as e:
            self.error = str(e)
            self.log_event("song", str(e))

    def status(self) -> dict:
        with self.lock:
            cur = self.current
            out = {"queue": list(self.queue), "error": self.error, "playing": None}
            if cur:
                t = max(0.0, time.monotonic() - cur["start"])
                out["playing"] = {"id": cur["id"], "title": cur["title"], "t": round(t, 1),
                                  "duration": cur["duration"]}
            return out
