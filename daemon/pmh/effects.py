"""Prebuilt animated effects (WLED-style), evaluated per pixel per frame.

Each effect is ``fn(t, i, ctx, p) -> (r, g, b)`` where ``t`` is seconds,
``i`` the pixel index, ``ctx`` the per-layout precomputed data and ``p`` the
effect parameters (c, c2 as (r,g,b); speed and size 1..100).
"""

from __future__ import annotations

import colorsys
import math

from .layout import Layout


class FxContext:
    """Per-pixel data that effects need, computed once per layout."""

    def __init__(self, lay: Layout):
        n = lay.count
        w, h = max(lay.width, 1), max(lay.height, 1)
        self.nx = [x / w for x in lay.xs]
        self.ny = [y / h for y in lay.ys]  # 0 = top, 1 = bottom
        self.pos = [0.0] * n  # position along its prop in wiring order, 0..1
        self.idx = [0] * n  # index along its prop in wiring order
        self.ly = [0.5] * n  # height within its own prop, 0 = top, 1 = bottom
        self.seed = [((i * 2654435761) & 0xFFFFFFFF) / 4294967296.0 for i in range(n)]
        by_model: dict[int, list[int]] = {}
        for i, m in enumerate(lay.model_of):
            by_model.setdefault(m, []).append(i)
        for pix in by_model.values():
            pix.sort(key=lambda i: lay.chans[i])
            top = min(lay.ys[i] for i in pix)
            span = max(max(lay.ys[i] for i in pix) - top, 1)
            for i in pix:
                self.ly[i] = (lay.ys[i] - top) / span
            k = max(len(pix) - 1, 1)
            for rank, i in enumerate(pix):
                self.pos[i] = rank / k
                self.idx[i] = rank


def _hash(a: int, b: int) -> float:
    x = (a * 374761393 + b * 668265263) & 0xFFFFFFFF
    x = ((x ^ (x >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((x ^ (x >> 16)) & 0xFFFF) / 65535.0


def _mix(a, b, f):
    f = 0.0 if f < 0 else 1.0 if f > 1 else f
    return (int(a[0] + (b[0] - a[0]) * f), int(a[1] + (b[1] - a[1]) * f), int(a[2] + (b[2] - a[2]) * f))


def _scale(c, f):
    f = 0.0 if f < 0 else 1.0 if f > 1 else f
    return (int(c[0] * f), int(c[1] * f), int(c[2] * f))


def _hue(h, v=1.0):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, 1.0, v)
    return (int(r * 255), int(g * 255), int(b * 255))


def _sp(p, lo, hi):
    """Map speed 1..100 to lo..hi (exponential)."""
    return lo * (hi / lo) ** ((p["speed"] - 1) / 99)


def _sz(p, lo, hi):
    return lo + (hi - lo) * (p["size"] - 1) / 99


BLACK = (0, 0, 0)
WHITE = (255, 255, 255)


def fx_rainbow(t, i, ctx, p):
    return _hue(t * _sp(p, 0.02, 1.0))


def fx_rainbow_wave(t, i, ctx, p):
    return _hue(ctx.nx[i] * _sz(p, 0.3, 4) - t * _sp(p, 0.05, 1.5))


def fx_breathe(t, i, ctx, p):
    f = 0.5 - 0.5 * math.cos(2 * math.pi * t * _sp(p, 0.05, 1.0))
    return _mix(p["c2"], p["c"], f)


def fx_color_wipe(t, i, ctx, p):
    period = 1.0 / _sp(p, 0.05, 1.0)
    ph = (t % (2 * period)) / period  # 0..2
    if ph < 1:
        return p["c"] if ctx.pos[i] <= ph else p["c2"]
    return p["c2"] if ctx.pos[i] <= ph - 1 else p["c"]


def fx_chase(t, i, ctx, p):
    gap = int(_sz(p, 2, 10))
    step = int(t * _sp(p, 2, 40))
    return p["c"] if (ctx.idx[i] + step) % gap == 0 else p["c2"]


def fx_twinkle(t, i, ctx, p):
    rate = _sp(p, 0.2, 3)
    ph = t * rate + ctx.seed[i] * 7.0
    cyc = int(ph)
    density = _sz(p, 0.1, 0.8)
    if _hash(i, cyc) > density:
        return p["c2"]
    return _mix(p["c2"], p["c"], math.sin(math.pi * (ph - cyc)))


def fx_sparkle(t, i, ctx, p):
    frame = int(t * _sp(p, 5, 40))
    return WHITE if _hash(i, frame) < _sz(p, 0.005, 0.08) else p["c"]


def fx_fire(t, i, ctx, p):
    heat = 0.25 + 0.75 * ctx.ly[i] ** 0.7  # hotter toward the bottom of each prop
    frame = int(t * _sp(p, 6, 30))
    flick = 0.55 + 0.45 * (_hash(i, frame) * 0.6 + _hash(i // 3, frame) * 0.4)
    v = max(0.0, min(1.0, heat * flick * _sz(p, 0.8, 1.6)))
    if v < 0.35:
        return (int(255 * v / 0.35), 0, 0)
    if v < 0.8:
        return (255, int(160 * (v - 0.35) / 0.45), 0)
    return (255, 160 + int(95 * (v - 0.8) / 0.2), int(200 * (v - 0.8) / 0.2))


def fx_candy_cane(t, i, ctx, p):
    w = _sz(p, 0.02, 0.2)
    v = (ctx.nx[i] + ctx.ny[i] + t * _sp(p, 0.02, 0.5)) / w
    return p["c"] if int(math.floor(v)) % 2 == 0 else p["c2"]


def fx_snowfall(t, i, ctx, p):
    cols = 40
    col = int(ctx.nx[i] * cols)
    speed = _sp(p, 0.03, 0.5) * (0.6 + 0.8 * _hash(col, 7))
    head = (t * speed + _hash(col, 3)) % 1.3 - 0.15
    d = ctx.ny[i] - head
    flake = _sz(p, 0.02, 0.12)
    if -flake < d <= 0:
        return _mix(p["c2"], WHITE, 1 + d / flake)
    return p["c2"]


def fx_meteor(t, i, ctx, p):
    head = (t * _sp(p, 0.1, 2.5)) % 1.4 - 0.2
    tail = _sz(p, 0.05, 0.5)
    d = head - ctx.pos[i]
    if 0 <= d < tail:
        return _mix(p["c2"], p["c"], 1 - d / tail)
    return p["c2"]


def fx_color_waves(t, i, ctx, p):
    v = 0.5 + 0.5 * math.sin(2 * math.pi * (ctx.nx[i] * _sz(p, 0.5, 4) - t * _sp(p, 0.05, 1.0)))
    return _mix(p["c"], p["c2"], v)


def fx_strobe(t, i, ctx, p):
    f = t * _sp(p, 2, 15)
    return p["c"] if (f - int(f)) < 0.3 else BLACK


def fx_police(t, i, ctx, p):
    f = int(t * _sp(p, 1, 8)) % 2
    left = ctx.nx[i] < 0.5
    on = (f == 0) == left
    return ((255, 0, 0) if left else (0, 0, 255)) if on else BLACK


EFFECTS = {
    # name: (fn, label, flashing)
    "rainbow": (fx_rainbow, "Rainbow", False),
    "rainbow_wave": (fx_rainbow_wave, "Rainbow wave", False),
    "color_waves": (fx_color_waves, "Color waves", False),
    "breathe": (fx_breathe, "Breathe", False),
    "color_wipe": (fx_color_wipe, "Color wipe", False),
    "chase": (fx_chase, "Chase", False),
    "meteor": (fx_meteor, "Meteor", False),
    "twinkle": (fx_twinkle, "Twinkle", False),
    "sparkle": (fx_sparkle, "Sparkle", False),
    "fire": (fx_fire, "Fire", False),
    "candy_cane": (fx_candy_cane, "Candy cane", False),
    "snowfall": (fx_snowfall, "Snowfall", False),
    "strobe": (fx_strobe, "Strobe", True),
    "police": (fx_police, "Police", True),
}


def effect_list(owner: bool):
    return [{"id": k, "label": v[1], "flashing": v[2]} for k, v in EFFECTS.items() if owner or not v[2]]
