"""Optional extras for songs, installed only when the owner asks.

They used to be plugin dependencies, but if any one of them couldn't install
(e.g. no prebuilt wheel for the board), FPP refused to install the whole
plugin. Now painting, effects and visitors always work; songs need:

* ffmpeg and numpy (apt) - decoding and analyzing audio
* anthropic (pip)        - only for Claude-designed shows
"""

from __future__ import annotations

import importlib
import os
import platform
import shutil
import subprocess
import threading
import time


def have_numpy() -> bool:
    try:
        importlib.invalidate_caches()
        import numpy  # noqa: F401
        return True
    except ImportError:
        return False


def have_anthropic() -> bool:
    try:
        importlib.invalidate_caches()
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


class ToolInstaller:
    def __init__(self, log_event):
        self.log_event = log_event
        self.running = False
        self.ok: bool | None = None
        self.log: list[str] = []
        self._lock = threading.Lock()

    def status(self) -> dict:
        return {"running": self.running, "ok": self.ok, "log": "\n".join(self.log[-40:]),
                "ffmpeg": bool(shutil.which("ffmpeg")), "numpy": have_numpy(), "anthropic": have_anthropic()}

    def start(self, want_ai: bool):
        with self._lock:
            if self.running:
                raise RuntimeError("already installing")
            self.running, self.ok, self.log = True, None, []
        threading.Thread(target=self._run, args=(want_ai,), name="tools", daemon=True).start()

    def _say(self, line: str):
        self.log.append(line.rstrip()[-300:])
        del self.log[:-400]

    def _cmd(self, args, timeout):
        prefix = [] if os.geteuid() == 0 else ["sudo", "-n"]
        env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
        self._say("$ " + " ".join(args))
        try:
            p = subprocess.Popen(prefix + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        except OSError as e:
            self._say(f"could not run: {e}")
            return 1
        end = time.monotonic() + timeout
        for line in p.stdout:  # type: ignore[union-attr]
            self._say(line)
            if time.monotonic() > end:
                p.kill()
                self._say("timed out")
                break
        return p.wait()

    def _run(self, want_ai: bool):
        ok = True
        try:
            pkgs = []
            if not shutil.which("ffmpeg"):
                pkgs.append("ffmpeg")
            if not have_numpy():
                pkgs.append("python3-numpy")
            if pkgs:
                rc = self._cmd(["apt-get", "install", "-y", "--no-install-recommends"] + pkgs, 1200)
                if rc != 0:
                    self._cmd(["apt-get", "update"], 600)
                    rc = self._cmd(["apt-get", "install", "-y", "--no-install-recommends"] + pkgs, 1200)
                ok &= rc == 0
            else:
                self._say("ffmpeg and numpy are already installed")
            if want_ai and not have_anthropic():
                pip = ["python3", "-m", "pip", "install", "--break-system-packages", "--prefer-binary"]
                start = len(self.log)
                rc = self._cmd(pip + ["--", "anthropic"], 1800)
                if rc != 0 and platform.machine().lower().startswith(("arm", "aarch")):
                    # piwheels has prebuilt ARM wheels (e.g. pydantic-core) that PyPI lacks
                    self._say("Retrying with prebuilt Raspberry Pi packages from piwheels.org…")
                    rc = self._cmd(pip + ["--extra-index-url", "https://www.piwheels.org/simple", "--", "anthropic"], 1800)
                if rc != 0:
                    errs = [ln for ln in self.log[start:] if "error" in ln.lower()][:3]
                    if errs:
                        self._say("pip said: " + " | ".join(e.strip() for e in errs))
                    self._say("The Claude library couldn't be installed on this FPP. That's OK: Claude still works "
                              "through the plugin's built-in connection (same token limits).")
                # the library is optional: Claude works without it via plain HTTPS
            elif want_ai:
                self._say("Claude library already installed")
            st = self.status()
            ok &= st["ffmpeg"] and st["numpy"]
        except Exception as e:  # noqa: BLE001
            self._say(f"error: {e}")
            ok = False
        finally:
            self.ok = bool(ok)
            self.running = False
            self.log_event("owner", "song tools installed" if ok else "song tools install had problems (see Songs tab)")
