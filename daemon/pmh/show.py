"""Real-time song show: analysis + plan -> pixel colors at song time t."""

from __future__ import annotations

import base64
import bisect
import math

from .effects import EFFECTS, FxContext, _hash
from .layout import Layout


def _hex(c):
    return (int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16))


class ShowRenderer:
    def __init__(self, layout: Layout, ctx: FxContext, analysis: dict, plan: dict, max_brightness: int = 255):
        self.layout, self.ctx = layout, ctx
        self.duration = float(analysis["duration"])
        self.bpm = float(analysis.get("bpm") or 120)
        self.beats = list(analysis.get("beats") or [])
        self.fps = int(analysis.get("env_fps", 20))
        self.env = {k: base64.b64decode(v) for k, v in analysis["env"].items()}
        self.starts = [float(s["start"]) for s in analysis["sections"]]
        self.scale = max(0, min(255, max_brightness)) / 255.0
        n = layout.count
        by_name: dict[str, list[int]] = {}
        for i, mi in enumerate(layout.model_of):
            by_name.setdefault(layout.models[mi].name, []).append(i)
        # per section: list of cue params and a per-pixel cue index
        self.sections = []
        for sec in plan["sections"]:
            cues, assign = [], bytearray(n)
            for k, c in enumerate(sec["cues"][:250]):
                p = {"fx": c["effect"], "c": _hex(c["c"]), "c2": _hex(c["c2"]), "speed": c["speed"],
                     "size": c["size"], "react": c["react"]}
                cues.append(p)
                if c["props"] == ["*"]:
                    assign[:] = bytes([k]) * n
                else:
                    for name in c["props"]:
                        for i in by_name.get(name, ()):
                            assign[i] = k
            self.sections.append((cues, assign))

    def section_at(self, t: float) -> int:
        return max(0, min(len(self.sections) - 1, bisect.bisect_right(self.starts, t) - 1))

    def _env(self, name, t):
        e = self.env.get(name)
        if not e:
            return 0.0
        k = int(t * self.fps)
        return e[max(0, min(len(e) - 1, k))] / 255.0

    def info(self, t: float) -> dict:
        return {"t": round(t, 2), "duration": self.duration, "section": self.section_at(t)}

    def render(self, t: float, rgb: bytearray, al: bytearray):
        """Paint every pixel for song time t."""
        cues, assign = self.sections[self.section_at(t)]
        nb = bisect.bisect_right(self.beats, t)
        last_beat = self.beats[nb - 1] if nb else -10.0
        beat_level = math.exp(-(t - last_beat) / 0.12)
        step_t = nb * 60.0 / self.bpm
        bass, energy, onset = self._env("bass", t), self._env("energy", t), self._env("onset", t)
        frame = int(t * 20)
        mods = []
        for p in cues:
            r = p["react"]
            m = {"bass": 0.3 + 0.7 * bass, "energy": 0.25 + 0.75 * energy,
                 "beat": 0.55 + 0.45 * beat_level}.get(r, 1.0) * self.scale
            fn = None if p["fx"] == "solid" else EFFECTS[p["fx"]][0]
            mods.append((fn, p, m, step_t if r == "beat_step" else t, onset * 0.3 if r == "onset" else 0.0))
        ctx = self.ctx
        for i in range(len(assign)):
            fn, p, m, tt, spark = mods[assign[i]]
            if spark and _hash(i, frame) < spark:
                c = (255, 255, 255)
                m = self.scale
            else:
                c = p["c"] if fn is None else fn(tt, i, ctx, p)
            o = i * 3
            rgb[o] = int(c[0] * m) & 255
            rgb[o + 1] = int(c[1] * m) & 255
            rgb[o + 2] = int(c[2] * m) & 255
            al[i] = 1
