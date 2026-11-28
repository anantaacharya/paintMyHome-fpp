"""Show plans: which effect each prop runs in each section of a song.

A plan is small JSON, made either by the built-in rule-based planner (free) or
by an AI model from the local audio analysis. Every plan goes through
``validate_plan`` before it is used, whoever wrote it.
"""

from __future__ import annotations

import hashlib
import json
import re

from .effects import EFFECTS

# Song shows never flash (photosensitivity, neighbours): no strobe/police.
SHOW_EFFECTS = ["solid"] + [k for k, v in EFFECTS.items() if not v[2]]
REACTS = ["none", "bass", "energy", "beat", "onset", "beat_step"]
REACT_HELP = {
    "none": "plain effect",
    "bass": "brightness pumps with the bass/kick",
    "energy": "brightness follows the song's loudness",
    "beat": "brief brightness kick on every beat",
    "onset": "white sparkles on drum hits / sharp sounds",
    "beat_step": "effect motion advances on each beat instead of smoothly (chase/wipe/meteor)",
}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_CUES = 6

PALETTES = [
    ("Classic Christmas", ["#ff1a1a", "#13c13b", "#ffffff", "#ffb347"]),
    ("Icy", ["#9fd8ff", "#ffffff", "#2a6bff", "#7a5cff"]),
    ("Candy", ["#ff2a6d", "#ffffff", "#ff9ecd", "#d1f7ff"]),
    ("Warm gold", ["#ffb347", "#ff7b00", "#fff1c1", "#ff3b1f"]),
    ("Party", ["#ff00a8", "#00e5ff", "#ffe600", "#7cff00"]),
]


def plan_schema() -> dict:
    """JSON schema for AI structured output (no numeric constraints: unsupported)."""
    cue = {
        "type": "object",
        "properties": {
            "props": {"type": "array", "items": {"type": "string"},
                      "description": "prop names from the layout, or [\"*\"] for every prop"},
            "effect": {"type": "string", "enum": SHOW_EFFECTS},
            "c": {"type": "string", "description": "main color #rrggbb"},
            "c2": {"type": "string", "description": "second color #rrggbb"},
            "speed": {"type": "integer", "description": "1-100"},
            "size": {"type": "integer", "description": "1-100"},
            "react": {"type": "string", "enum": REACTS},
        },
        "required": ["props", "effect", "c", "c2", "speed", "size", "react"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "mood": {"type": "string", "description": "one short phrase"},
            "sections": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "section": {"type": "integer"},
                        "cues": {"type": "array", "items": cue},
                    },
                    "required": ["section", "cues"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["mood", "sections"],
        "additionalProperties": False,
    }


SYSTEM_PROMPT = (
    "You design synchronized Christmas light shows for a house. You get a song's local audio "
    "analysis (tempo, sections with energy levels and repeat labels) and the house's props. "
    "Return a plan with one entry per section, in order, each with 2-6 cues. Together the cues of a "
    "section must cover every prop (use [\"*\"] for all props, and later cues override earlier ones for "
    "the props they name). Match the music: calm effects and low speed in quiet sections, bold motion "
    "and 'bass'/'beat'/'onset' reactions in loud ones, the same look for sections with the same label, "
    "and a clear change at each section. Use a coherent palette that fits the song. Never design "
    "flashing faster than the beat. Only use prop names exactly as given."
)


def build_prompt(title: str, analysis: dict, layout) -> str:
    props = []
    for m in layout.models:
        xs = [layout.xs[i] for i in range(m.first, m.first + m.count)]
        ys = [layout.ys[i] for i in range(m.first, m.first + m.count)]
        props.append({
            "name": m.name, "pixels": m.count,
            "where": f"x {min(xs) * 100 // max(layout.width, 1)}-{max(xs) * 100 // max(layout.width, 1)}%, "
                     f"y {min(ys) * 100 // max(layout.height, 1)}-{max(ys) * 100 // max(layout.height, 1)}% from top",
        })
    data = {
        "song": title[:120],
        "duration_s": analysis["duration"],
        "bpm": analysis["bpm"],
        "sections": [{"section": i, "start": s["start"], "end": s["end"], "label": s["label"], "level": s["level"]}
                     for i, s in enumerate(analysis["sections"])],
        "props": props[:80],
        "effects": SHOW_EFFECTS,
        "reactions": REACT_HELP,
        "params": "speed and size are 1-100; colors are #rrggbb",
    }
    return json.dumps(data, separators=(",", ":"))


def _clamp_int(v, lo, hi, default):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def validate_plan(plan, analysis: dict, layout) -> dict:
    """Coerce any plan (AI or rules) into a safe, complete plan. Raises ValueError if unusable."""
    if not isinstance(plan, dict) or not isinstance(plan.get("sections"), list):
        raise ValueError("plan has no sections")
    names = {m.name for m in layout.models}
    lower = {m.name.lower(): m.name for m in layout.models}
    n_sec = len(analysis["sections"])
    by_idx = {}
    for k, sec in enumerate(plan["sections"]):
        if not isinstance(sec, dict):
            continue
        idx = sec.get("section", k)
        if not isinstance(idx, int) or not 0 <= idx < n_sec or idx in by_idx:
            idx = k if k < n_sec and k not in by_idx else None
        if idx is None:
            continue
        cues = []
        for c in (sec.get("cues") or [])[:MAX_CUES]:
            if not isinstance(c, dict):
                continue
            eff = c.get("effect")
            if eff not in SHOW_EFFECTS:
                continue
            props = c.get("props") or ["*"]
            if not isinstance(props, list):
                props = ["*"]
            clean = []
            for p in props[:100]:
                if p == "*":
                    clean = ["*"]
                    break
                if isinstance(p, str):
                    if p in names:
                        clean.append(p)
                    elif p.lower() in lower:
                        clean.append(lower[p.lower()])
            if not clean:
                continue
            col = c.get("c") if isinstance(c.get("c"), str) and HEX.match(c.get("c", "")) else "#ffffff"
            col2 = c.get("c2") if isinstance(c.get("c2"), str) and HEX.match(c.get("c2", "")) else "#000000"
            react = c.get("react") if c.get("react") in REACTS else "none"
            cues.append({"props": clean, "effect": eff, "c": col.lower(), "c2": col2.lower(),
                         "speed": _clamp_int(c.get("speed"), 1, 100, 50),
                         "size": _clamp_int(c.get("size"), 1, 100, 50), "react": react})
        if cues:
            by_idx[idx] = cues
    if not by_idx:
        raise ValueError("plan has no usable cues")
    out = []
    last = next(iter(by_idx.values()))
    for i in range(n_sec):
        cues = by_idx.get(i, last)
        if cues[0]["props"] != ["*"]:  # guarantee every prop is lit
            cues = [dict(cues[0], props=["*"])] + cues
        out.append({"section": i, "cues": cues})
        last = cues
    mood = plan.get("mood") if isinstance(plan.get("mood"), str) else ""
    return {"mood": mood[:80], "sections": out}


def rule_plan(song_id: str, analysis: dict, layout) -> dict:
    """Free, deterministic plan from the analysis alone."""
    h = int(hashlib.sha256(song_id.encode()).hexdigest(), 16)
    pal_name, pal = PALETTES[h % len(PALETTES)]
    models = sorted(layout.models, key=lambda m: -m.count)
    big = [m.name for m in models[:2]]
    others = [m.name for m in models[2:]]
    looks = {
        "low": [("color_waves", "energy", 25, 40), ("breathe", "energy", 30, 50), ("twinkle", "none", 30, 30)],
        "mid": [("rainbow_wave", "bass", 45, 40), ("chase", "beat_step", 50, 30), ("candy_cane", "beat", 45, 50)],
        "high": [("sparkle", "onset", 70, 40), ("fire", "bass", 70, 60), ("meteor", "beat_step", 70, 40),
                 ("color_wipe", "beat_step", 60, 50)],
    }
    label_look = {}
    sections = []
    for i, s in enumerate(analysis["sections"]):
        key = (s["label"], s["level"])
        if key not in label_look:
            opts = looks[s["level"]]
            j = (h >> (3 * len(label_look))) % len(opts)
            c1, c2 = pal[len(label_look) % len(pal)], pal[(len(label_look) + 1) % len(pal)]
            label_look[key] = (opts[j], opts[(j + 1) % len(opts)], c1, c2)
        (e1, r1, sp1, sz1), (e2, r2, sp2, sz2), c1, c2 = label_look[key]
        cues = [{"props": ["*"], "effect": e1, "c": c1, "c2": c2, "speed": sp1, "size": sz1, "react": r1}]
        if big:
            cues.append({"props": big, "effect": e2, "c": c2, "c2": c1, "speed": sp2, "size": sz2, "react": r2})
        if others and s["level"] == "high":
            cues.append({"props": others[: len(others) // 2 or 1], "effect": "sparkle", "c": c1, "c2": "#ffffff",
                         "speed": 60, "size": 30, "react": "onset"})
        sections.append({"section": i, "cues": cues})
    return {"mood": f"{pal_name} (automatic)", "sections": sections}
