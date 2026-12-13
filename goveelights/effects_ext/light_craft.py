"""Light craft: architectural looks for every night, and brilliant beam and string shows.

The house has two kinds of light and these effects use both on purpose: the top roofline
(the Eaves) points OUT at the street and reads as one crisp line; the lowest run (the
Accent under the porch and garage eaves) points DOWN and washes the walls below. The
zigzag in the front gable is a field of colour, not a screen: nothing here draws a
picture on it.

    gallery       Gallery evening (Scenes). Static architectural lighting: a warm 2200 K
                  amber wash on the lowest run with every 4th bulb a little brighter
                  (scalloped downlights), 2700 K on any lower peak (the garage peak), a
                  neutral 3500 K line along the top roofline with the gable outline 10%
                  brighter, a deep cobalt zigzag (upper rows a little brighter) and a
                  4000 K jewel at the apex. Every minute or so (seeded, 50-80 s at the
                  default) one pale-gold glint travels the top roofline from its north
                  end, climbs the gable outline, pauses at the apex while the Tip
                  brightens and the zigzag rows light softly from the top down, then
                  carries on down the far slope to the south end. Optional: follow the
                  real sun (warmer wash after sunset, deeper cobalt through the night) and
                  holiday tints for the zigzag and the glint.
    chimes        Hour chimes (Scenes). A quiet warm base; at the top of every local hour
                  the house rings the hour (3 o'clock: 3 strikes, 3.5 s apart). Each strike
                  flashes the apex white, then a ring spreads from the apex through the
                  zigzag (true proportions), down the gable outline and along the eaves,
                  and reaches the porch/garage run last; it hums as it decays from white
                  to gold. Quarter hours: four soft pings at the apex only.
    resonance     Resonance (standing waves) (Along the lights). Every straight run between
                  the building's corners vibrates like a string pinned dark at the corners
                  (gable feet, the apex, wall corners, the garage peak top); each zigzag
                  row is a string too, row k playing harmonic k+1. Positive lobes in one
                  colour, negative in the other, deep dark nodes that stay put on the real
                  architecture. Every 20 s the chord changes (a 3 s crossfade through a
                  fixed sequence of six) with a soft white pluck at the apex and a quick
                  impulse down both gable slopes, which always move as mirror images.
    searchlights  Searchlights (Across the house (2D)). Three to six beams standing on the
                  lawn sweep across the house in mirrored pairs, so they cross over the
                  front gable; where beams cross the light turns gold. The porch run glows
                  warm at each lamp's foot. Every 12 s all beams swing onto the apex: the
                  Tip goes white, then the whole gable flashes white once and they part.

Every effect finds the house's structure from geometry (roofline chains, the zigzag's
rows, the apex, peaks): nothing names a run or a bulb, so presets play on any house and
with or without the Tip. All are deterministic for a given time sequence (the chimes and
the sun-aware gallery read the wall clock through time.time, which the tests freeze).
"""
from __future__ import annotations

import math
import time as _time

from .. import geometry as geo
from .. import livedata
from ..color import BLACK, hash01, hex_to_rgb, lerp
from ..effects import Param, frame_effect
from . import dusk_depth as dd
from . import hexcanvas as hx
from . import night_sky as ns
from . import showpieces as sp

WHITE = (1.0, 1.0, 1.0)
FLOOR = 0.25            # below this a channel reads as black through gamma 2.8 (and dithers)


def _now() -> float:
    """The wall clock (looked up at call time, so tests can freeze time.time)."""
    return _time.time()


def _smooth(x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    return x * x * (3 - 2 * x)


def _clamp(frame: list, idx) -> list:
    for i in idx:
        r, g, b = frame[i]
        if not (0.0 <= r <= 1.0 and 0.0 <= g <= 1.0 and 0.0 <= b <= 1.0):
            frame[i] = (min(1.0, max(0.0, r)) if r == r else 0.0,
                        min(1.0, max(0.0, g)) if g == g else 0.0,
                        min(1.0, max(0.0, b)) if b == b else 0.0)
    return frame


def _sc(c, v):
    return (c[0] * v, c[1] * v, c[2] * v)


def _floor(c):
    """Zero any channel the LEDs cannot show steadily (under FLOOR), keep the rest."""
    return tuple(v if v >= FLOOR else 0.0 for v in c)


# ====================================================================== colour temperature
# Black-body white points (the usual sRGB table), stored as PRE-GAMMA values for this
# engine's 2.8 output gamma: (v/255) ** (2.2 / 2.8).
_CCT_SRGB = [(1800, (255, 126, 0)), (2200, (255, 147, 44)), (2700, (255, 169, 87)), (3000, (255, 180, 107)),
             (3500, (255, 196, 137)), (4000, (255, 209, 163)), (5000, (255, 228, 206)), (6500, (255, 249, 253))]
_CCT = [(k, tuple((v / 255.0) ** (2.2 / 2.8) for v in rgb)) for k, rgb in _CCT_SRGB]


def cct(kelvin: float):
    """Pre-gamma RGB (max channel 1) of a white at this colour temperature, 1800-6500 K."""
    if kelvin <= _CCT[0][0]:
        return _CCT[0][1]
    for (k0, c0), (k1, c1) in zip(_CCT, _CCT[1:]):
        if kelvin <= k1:
            return lerp(c0, c1, (kelvin - k0) / (k1 - k0))
    return _CCT[-1][1]


# ====================================================================== the house's parts
def _sig(ctx) -> tuple:
    L, idx = ctx.layout, ctx.idx
    return (id(L), len(L.pixels), len(idx), hash(tuple(idx)))


def _chain_peaks(pth, chain_set, layout) -> list[list[int]]:
    """For a lower chain: the bulbs of each peak on it (geometry.peaks), contiguous runs
    of the chain standing clearly above its base level around the peak bulb."""
    px = layout.pixels
    ys = sorted(pth.y)
    base = ys[len(ys) // 2]
    pos = {i: k for k, i in enumerate(pth.order)}
    out = []
    for o in geo.peaks(layout):
        k = pos.get(o["i"])
        if k is None:
            continue
        lo = hi = k
        while lo > 0 and px[pth.order[lo - 1]].y > base + 0.3:
            lo -= 1
        while hi < len(pth.order) - 1 and px[pth.order[hi + 1]].y > base + 0.3:
            hi += 1
        out.append(pth.order[lo:hi + 1])
    return out


def house(ctx) -> dict:
    """The target's architecture, cached per layout and target:
       chains   roofline chains (geometry.Path), the top one first
       top      the top chain (nearest the apex), or None
       low      the lowest other chain (the Accent: points down, washes the wall), or None
       mid      any other chains
       zig      zigzag rows, bottom first (the Tip's rows on top when it has one)
       hc       the honeycomb canvas in true proportions (None without a zigzag)
       apex     (x, y) of the main apex; apex_cells: the jewel bulbs crowning the zigzag
       tip      bulbs of a run that continues the zigzag (the Tip)
       top_apex index into top.order of the chain bulb at the apex (None if no apex on it)
       outline  top-chain bulbs of the gable around the apex (above the flat level)
       low_peaks   bulbs of each peak on the lower chains (the garage peak)
       rest     target bulbs in none of these"""
    key = ("light_craft.house", _sig(ctx))
    hit = ctx.cache.get(key)
    if hit is not None and hit[0] is ctx.layout:
        return hit[1]
    L, px = ctx.layout, ctx.layout.pixels
    idx = [i for i in ctx.idx if 0 <= i < len(px)]
    iset = set(idx)
    zig = ns._zigzag(L, idx) if idx else []
    zset = {i for r in zig for i in r}
    hc = hx.true(L, idx) if zig else None
    if hc is not None and not hc.live():
        hc = None
    chains = [c for c in sp._roof_chains(L, idx) if not (set(c.order) & zset)] if idx else []
    ax, ay = dd.apex_point(L, idx) if idx else (0.0, 0.0)

    def gap(c):
        return min(math.hypot(x - ax, y - ay) for x, y in zip(c.x, c.y))
    top = min(chains, key=lambda c: (round(gap(c), 3), -max(c.y))) if chains else None
    others = [c for c in chains if c is not top]
    low = min(others, key=lambda c: sum(c.y) / len(c.y)) if others else None
    mid = [c for c in others if c is not low]
    if hc is not None:
        apex_cells = [c.i for c in hc.apex_cells if c.i is not None and c.i in iset]
    elif zig:
        apex_cells = ns._crown(L, idx, zig, 2)
    else:
        apex_cells = []
    tip = [i for i in zset if px[i].ext]
    top_apex, outline = None, []
    if top is not None:
        k = min(range(len(top.order)), key=lambda k: math.hypot(top.x[k] - ax, top.y[k] - ay))
        ys = sorted(top.y)
        flat = ys[len(ys) // 4]
        if top.y[k] > flat + 0.5:
            top_apex = k
            lo = hi = k
            while lo > 0 and top.y[lo - 1] > flat + 0.3:
                lo -= 1
            while hi < len(top.order) - 1 and top.y[hi + 1] > flat + 0.3:
                hi += 1
            outline = top.order[lo:hi + 1]
    low_peaks = []
    for c in others:
        low_peaks += _chain_peaks(c, set(c.order), L)
    used = zset | {i for c in chains for i in c.order}
    H = {"idx": idx, "chains": [c for c in [top] + others if c is not None], "top": top, "low": low,
         "mid": mid, "zig": zig, "zset": zset, "hc": hc, "apex": (ax, ay), "apex_cells": apex_cells,
         "tip": tip, "top_apex": top_apex, "outline": outline, "low_peaks": low_peaks,
         "rest": [i for i in idx if i not in used]}
    ctx.cache[key] = (L, H)
    return H


def _gable(H) -> list[int]:
    """The front gable: the zigzag (with the Tip) and the outline round it."""
    return sorted(H["zset"] | set(H["outline"]) | set(H["apex_cells"]))


# ====================================================================== gallery evening
TINTS = ["none", "Christmas", "Valentine's", "St Patrick's", "Easter", "Thanksgiving", "Halloween"]
# zigzag field (pre-gamma, at the bottom row's level: every channel 0 or >= FLOOR) and glint
_TINT = {
    "none": ((0.0, 0.0, 0.30), (1.0, 0.86, 0.50)),
    "Christmas": ((0.0, 0.32, 0.0), (1.0, 0.45, 0.10)),
    "Valentine's": ((0.40, 0.0, 0.25), (1.0, 0.78, 0.86)),
    "St Patrick's": ((0.0, 0.36, 0.25), (1.0, 0.76, 0.18)),
    "Easter": ((0.30, 0.0, 0.40), (1.0, 0.95, 0.35)),
    "Thanksgiving": ((0.42, 0.25, 0.0), (1.0, 0.70, 0.15)),
    "Halloween": ((0.30, 0.0, 0.42), (1.0, 0.42, 0.0)),
}
GL_SPEED = 6.0          # bulbs per second
GL_HALF = 1.5           # the glint's head: a raised cosine 3 bulbs wide
GL_TAIL = 1.0           # seconds of tail
GL_PAUSE = 0.5          # at the apex
GL_ARRIVE = 2.0         # auto start: the first glint reaches the apex this many seconds in


def _sun(P) -> float | None:
    """The sun's elevation now (degrees), when the gallery follows it; None otherwise."""
    if not P.get("dusk_aware"):
        return None
    lat, lon = livedata.home()
    el, _ = dd.sun_position(_now(), lat, lon)
    return round(el * 2) / 2


def _gallery_static(ctx, H, P, el) -> list:
    key = ("light_craft.gallery", _sig(ctx), P["wash"], P["line"], P["tint"], el)
    hit = ctx.cache.get(key)
    if hit is not None and hit[0] is ctx.layout:
        return hit[1]
    px = ctx.layout.pixels
    frame = [BLACK] * len(px)
    wash, line = P["wash"], P["line"]
    field, _ = _TINT.get(P["tint"], _TINT["none"])
    deep = 0.0
    if el is not None:
        wash *= 1.0 + 0.3 * _smooth((0.5 - el) / 6.0)        # after sunset the porch glows warmer
        deep = _smooth((-6.0 - el) / 12.0)                    # civil dusk -> astronomical night
    warm, garage, neutral = cct(2200), cct(2700), cct(3500)
    for c in H["chains"]:
        if c is H["top"]:
            for i in c.order:
                frame[i] = _floor(_sc(neutral, line))
        elif c is H["low"]:
            for k, i in enumerate(c.order):
                frame[i] = _floor(_sc(warm, min(1.0, wash * (1.15 if k % 4 == 0 else 1.0))))
        else:
            for i in c.order:
                frame[i] = _floor(_sc(neutral, line * 0.9))
    for pk in H["low_peaks"]:
        for i in pk:
            frame[i] = _floor(_sc(garage, 0.45))
    for i in H["outline"]:
        frame[i] = _floor(_sc(neutral, min(1.0, line * 1.1)))
    nz = len(H["zig"])
    for r, row in enumerate(H["zig"]):
        f = r / max(1, nz - 1)
        gain = (1.0 + 0.22 * f) * (1.0 - 0.14 * deep)
        col = _sc(field, gain)
        if deep and P["tint"] == "none":
            col = (0.0, 0.0, max(FLOOR, col[2]))
        for i in row:
            frame[i] = _floor(tuple(max(FLOOR, v) if v > 0 else 0.0 for v in col))
    for i in H["apex_cells"]:
        frame[i] = _floor(_sc(cct(4000), 0.6))
    for i in H["rest"]:
        frame[i] = _floor(_sc(neutral, line))
    ctx.cache[key] = (ctx.layout, frame)
    return frame


def _glint_track(H) -> dict | None:
    """The glint's route along the top chain: from its north end (the end with the larger
    x: the house faces east, so north is on the street's right) over the apex to the other end."""
    top = H["top"]
    if top is None or len(top.order) < 3:
        return None
    fwd = top.x[0] >= top.x[-1]
    n = len(top.order)
    d = [(s if fwd else top.length - s) for s in top.s]       # distance from the north end
    apex_d = d[H["top_apex"]] if H["top_apex"] is not None else None
    return {"order": top.order, "d": d, "length": top.length, "apex_d": apex_d, "n": n}


def _glint_starts(P, tr) -> tuple[float, float]:
    """(first start time, slot length) of the glint schedule."""
    every = P["glint_every"]
    if P["start_at"] >= 0:
        t0 = P["start_at"]
    else:
        reach = tr["apex_d"] if tr["apex_d"] is not None else tr["length"] * 0.5
        t0 = GL_ARRIVE - reach / GL_SPEED
    return t0, every


def _glint_at(t, P, tr):
    """[(age, k)] of glints in progress at time t (normally zero or one)."""
    every = P["glint_every"]
    if every <= 0 or tr is None:
        return []
    t0, slot = _glint_starts(P, tr)
    dur = tr["length"] / GL_SPEED + GL_PAUSE + GL_TAIL + 3.0
    kc = math.floor((t - t0) / slot)
    out = []
    for k in (kc - 2, kc - 1, kc):
        if k < 0:
            continue
        jit = 0.0 if k == 0 else (hash01(P["seed"], k, 77) - 0.5) * 0.24 * slot
        age = t - (t0 + k * slot + jit)
        if 0 <= age < dur:
            out.append((age, k))
    return out


def _glint_paint(frame, H, tr, age, gcol, base) -> None:
    """One glint `age` seconds after it set off from the north end."""
    apex_d = tr["apex_d"]
    t_apex = apex_d / GL_SPEED if apex_d is not None else None
    if t_apex is not None and age > t_apex:
        head = apex_d + GL_SPEED * max(0.0, age - t_apex - GL_PAUSE)
    else:
        head = GL_SPEED * age
    for i, d in zip(tr["order"], tr["d"]):
        dd_ = d - head
        if dd_ > GL_HALF:
            continue
        v = 0.0
        if abs(dd_) < GL_HALF:
            v = 0.5 * (1.0 + math.cos(math.pi * dd_ / GL_HALF))
        if dd_ < 0:                                   # behind the head: how long since it passed
            tp = d / GL_SPEED + (GL_PAUSE if t_apex is not None and d > apex_d else 0.0)
            since = age - tp
            if 0 <= since < GL_TAIL:
                v = max(v, (1.0 - since / GL_TAIL) ** 2 * 0.8)
        if v > 0.004:
            a = frame[i]
            frame[i] = (max(a[0], gcol[0] * v), max(a[1], gcol[1] * v), max(a[2], gcol[2] * v))
    if t_apex is None:
        return
    since = age - t_apex
    if since < 0:
        return
    # the apex: the Tip brightens for the pause and fades after
    env = 1.0 if since < GL_PAUSE else math.exp(-(since - GL_PAUSE) / 0.6)
    if env > 0.01:
        for i in H["tip"]:
            a = frame[i]
            frame[i] = (a[0] + gcol[0] * 0.45 * env, a[1] + gcol[1] * 0.45 * env, a[2] + gcol[2] * 0.45 * env)
        for i in H["apex_cells"]:
            a = frame[i]
            frame[i] = (max(a[0], gcol[0] * env), max(a[1], gcol[1] * env), max(a[2], gcol[2] * env))
    # the zigzag rows brighten softly from the top down
    zig = H["zig"]
    if zig:
        top_r = len(zig) - 1
        r_t = top_r - since * (len(zig) / 1.6)
        if r_t > -3:
            for r, row in enumerate(zig):
                boost = 0.3 * math.exp(-abs(r - r_t))
                if boost < 0.01:
                    continue
                for i in row:
                    b = base[i]
                    m = max(b)
                    if m <= 0:
                        continue
                    k = (m + boost) / m
                    a = frame[i]
                    frame[i] = (max(a[0], b[0] * k), max(a[1], b[1] * k), max(a[2], b[2] * k))


@frame_effect("gallery", "Gallery evening", [
    Param("tint", "choice", "none", "Holiday tint", options=TINTS,
          help="recolours only the zigzag and the glint; the white lines stay architectural"),
    Param("wash", "number", 0.55, "Porch wash", 0.25, 1, 0.05,
          help="the lowest run (pointing down at the walls): warm 2200 K amber"),
    Param("line", "number", 0.5, "Roofline", 0.25, 1, 0.05,
          help="the top roofline: neutral 3500 K, the gable outline 10% brighter"),
    Param("glint_every", "number", 65, "Glint every (s)", 0, 600, 5,
          help="about how often a gold glint crosses the roofline (varies by a quarter either way); 0 = never"),
    Param("start_at", "number", -1, "First glint at (s)", -1, 600, 1,
          help="-1: one is already climbing the gable when the look starts"),
    Param("dusk_aware", "bool", False, "Follow the sun",
          help="warmer porch wash after sunset and a deeper blue zigzag through the night"),
    Param("seed", "int", 11, "Seed", 0, 9999, 1),
], "Architectural lighting for every night: a warm amber wash on the porch and garage walls "
   "(every 4th downlight a touch brighter), a crisp neutral line along the roofline, a deep "
   "cobalt gable and a white jewel at the apex. About once a minute a gold glint travels the "
   "roofline, climbs the gable, rests at the apex while the gable lights from the top down, "
   "then runs on to the far end.", group="Scenes")
def gallery(t, ctx, P, st):
    L = ctx.layout
    n = len(L.pixels)
    if not ctx.idx:
        return [BLACK] * n
    H = house(ctx)
    el = _sun(P)
    base = _gallery_static(ctx, H, P, el)
    tr = _glint_track(H)
    live = _glint_at(t, P, tr)
    if not live:
        return base
    frame = list(base)
    gcol = _TINT.get(P["tint"], _TINT["none"])[1]
    for age, _ in live:
        _glint_paint(frame, H, tr, age, gcol, base)
    return _clamp(frame, H["idx"])


# ====================================================================== hour chimes
CH_SPEED = 12.0         # the ring spreads at this many bulb spacings per second
CH_TAU = 1.8            # a strike's decay
CH_GAP = 3.5            # seconds between strikes
PING_TAU = 0.5
PING_GAP = 1.0
PING_COLS = [(1.0, 0.72, 0.18), (1.0, 1.0, 1.0), (1.0, 0.72, 0.18), (1.0, 0.48, 0.0)]
WARM_WHITE = (1.0, 120 / 255, 30 / 255)
AMBER = (1.0, 0.5, 0.0)
BELL_GOLD = (1.0, 0.72, 0.2)


def _ring_delays(ctx, H) -> list:
    """Seconds for a strike's ring to reach each target bulb from the apex: through the
    zigzag in true proportions, along the roofline chains from their apex bulb, the lowest
    chain last (spreading outward from under the apex)."""
    key = ("light_craft.ring", _sig(ctx))
    hit = ctx.cache.get(key)
    if hit is not None and hit[0] is ctx.layout:
        return hit[1]
    px = ctx.layout.pixels
    ax, ay = H["apex"]
    dist = {}
    hc = H["hc"]
    zmax = 0.0
    if hc is not None:
        top = hc.top
        for c in hc.cells:
            if c.i is None:
                continue
            d = math.hypot(c.x, (top - c.r) * hc.aspect)
            dist[c.i] = d
            zmax = max(zmax, d)
    for i in H["zset"]:
        if i not in dist:                            # a zigzag without a canvas: plain distance
            dist[i] = math.hypot(px[i].x - ax, px[i].y - ay)
            zmax = max(zmax, dist[i])
    top_far = 0.0
    for c in H["chains"]:
        if c is H["low"]:
            continue
        if c is H["top"] and H["top_apex"] is not None:
            s0, off = c.s[H["top_apex"]], 0.0
        else:
            k = min(range(len(c.order)), key=lambda k: math.hypot(c.x[k] - ax, c.y[k] - ay))
            s0, off = c.s[k], math.hypot(c.x[k] - ax, c.y[k] - ay)
        for i, s in zip(c.order, c.s):
            dist[i] = off + abs(s - s0)
        if c is H["top"] and H["outline"]:
            top_far = max(dist[i] for i in H["outline"])
    low = H["low"]
    if low is not None:
        k = min(range(len(low.order)), key=lambda k: abs(low.x[k] - ax))
        d0 = max(zmax, top_far, 6.0) + 1.5
        for i, s in zip(low.order, low.s):
            dist[i] = d0 + abs(s - low.s[k])
    for i in H["idx"]:
        if i not in dist:
            dist[i] = math.hypot(px[i].x - ax, px[i].y - ay)
    delays = [0.0] * len(px)
    for i, d in dist.items():
        delays[i] = d / CH_SPEED
    ctx.cache[key] = (ctx.layout, delays)
    return delays


def _chime_base(ctx, H, P) -> list:
    key = ("light_craft.chimes", _sig(ctx), P["base_level"])
    hit = ctx.cache.get(key)
    if hit is not None and hit[0] is ctx.layout:
        return hit[1]
    px = ctx.layout.pixels
    bl = P["base_level"]
    frame = [BLACK] * len(px)
    for c in H["chains"]:
        col = _sc(AMBER, 0.35 * bl) if c is H["low"] else _sc(WARM_WHITE, 0.45 * bl)
        for i in c.order:
            frame[i] = col
    for r, row in enumerate(H["zig"]):
        col = _sc(WARM_WHITE, (0.25 if r == 0 else 0.1) * bl)
        for i in row:
            frame[i] = col
    for i in H["apex_cells"]:
        frame[i] = _sc(BELL_GOLD, 0.3 * bl)
    for i in H["rest"]:
        frame[i] = _sc(WARM_WHITE, 0.45 * bl)
    ctx.cache[key] = (ctx.layout, frame)
    return frame


def chime_events(wall: float, quarters: bool = True) -> list[tuple[float, str, int]]:
    """[(wall time, "strike" | "ping", n)] of the chimes that may still be sounding at
    `wall` (local time; DST-safe through time.localtime). Strikes: the hour mod 12
    (12 at noon and midnight), 3.5 s apart from the top of the hour; quarters: 4 pings."""
    try:
        lt = _time.localtime(wall)
    except (OverflowError, OSError, ValueError):
        return []
    into = lt.tm_min * 60 + lt.tm_sec + (wall - math.floor(wall))
    h0 = wall - into
    out = []
    if lt.tm_min < 15:
        n = lt.tm_hour % 12 or 12
        out += [(h0 + k * CH_GAP, "strike", k) for k in range(n)]
    elif quarters:
        q = lt.tm_min // 15
        out += [(h0 + q * 900 + k * PING_GAP, "ping", k) for k in range(4)]
    return [e for e in out if 0.0 <= wall - e[0] < 12.0]


@frame_effect("chimes", "Hour chimes", [
    Param("colors", "colors", ["#ffffff", "#ffb030"], "Strike colours",
          help="the strike's flash, and the gold it cools to as it rings out"),
    Param("quarters", "bool", True, "Quarter-hour pings", help="four soft pings at the apex at :15, :30 and :45"),
    Param("preview", "bool", False, "Ring now (preview)",
          help="ring three o'clock every 20 seconds, whatever the time, to see it"),
    Param("base_level", "number", 1.0, "Base brightness", 0.5, 1.5, 0.05),
    Param("seed", "int", 5, "Seed", 0, 9999, 1),
], "The house rings the hours. A quiet warm roofline and porch with a gold bell at the apex; "
   "at the top of each hour the apex flashes white once per hour struck (3 strikes at 3 "
   "o'clock, 3.5 s apart) and each ring spreads from the apex through the gable, down the "
   "roofline and on to the porch, humming as it fades from white to gold. Quarter hours ping "
   "the apex four times.", group="Scenes")
def chimes(t, ctx, P, st):
    L = ctx.layout
    n = len(L.pixels)
    if not ctx.idx:
        return [BLACK] * n
    H = house(ctx)
    base = _chime_base(ctx, H, P)
    clock = ctx.clock if ctx.clock is not None else t
    if P["preview"]:
        c0 = 20.0 * math.floor(clock / 20.0)
        ev = [(c + k * CH_GAP, "strike", k) for c in (c0 - 20.0, c0) for k in range(3)]
    else:
        now = _now()
        if "anchor" not in st or abs((now - clock) - st["anchor"]) > 5.0:
            st["anchor"] = now - clock
        wall = st["anchor"] + clock
        ev = [(w - st["anchor"], kind, k) for w, kind, k in chime_events(wall, P["quarters"])]
    ev = [e for e in ev if 0.0 <= clock - e[0] < 12.0]
    if not ev:
        return base
    frame = list(base)
    cols = P["colors"]
    white = cols[0]
    gold = cols[1] if len(cols) > 1 else BELL_GOLD
    apex = H["apex_cells"] or ([min(H["idx"], key=lambda i: -L.pixels[i].y)] if H["idx"] else [])
    apex_set = set(apex)
    delays = _ring_delays(ctx, H)
    seed = P["seed"]
    idx = H["idx"]
    for te, kind, k in ev:
        age = clock - te
        if kind == "ping":
            v = math.exp(-age / PING_TAU) * min(1.0, age / 0.03 + 0.2)
            pc = PING_COLS[k % 4]
            for i in apex:
                a = frame[i]
                frame[i] = (a[0] + pc[0] * v, a[1] + pc[1] * v, a[2] + pc[2] * v)
            continue
        cut = CH_TAU * 4.6
        tw = 2 * math.pi * 5.3 * clock
        if age < 0.1:                                   # the bell: 2 frames of full white
            for i in apex:
                frame[i] = WHITE
        elif age < cut:                                 # then it rings on in gold
            v = 0.7 * math.exp(-(age - 0.1) / CH_TAU)
            for i in apex:
                a = frame[i]
                frame[i] = (a[0] + gold[0] * v, a[1] + gold[1] * v, a[2] + gold[2] * v)
        for i in idx:
            if i in apex_set:
                continue
            a_ = age - delays[i]
            if a_ < 0 or a_ > cut:
                continue
            b = math.exp(-a_ / CH_TAU) * (1.0 + 0.6 * math.exp(-a_ / 0.12)) * min(1.0, a_ / 0.04 + 0.1)
            b *= 1.0 + 0.15 * math.sin(tw + 6.2832 * hash01(seed, i))
            col = lerp(gold, white, min(1.0, b * b))
            a = frame[i]
            frame[i] = (a[0] + col[0] * b, a[1] + col[1] * b, a[2] + col[2] * b)
    return _clamp(frame, idx)


# ====================================================================== resonance
# Six chords: (modes, amplitudes, base frequency Hz). Voices run at f0 x (1, 1.5, 2).
CHORDS = [
    ((1, 2, 3), (1.0, 0.45, 0.30), 0.17),
    ((2, 3, 4), (1.0, 0.60, 0.30), 0.21),
    ((1, 3, 5), (0.9, 0.70, 0.35), 0.15),
    ((3, 4, 6), (1.0, 0.50, 0.40), 0.24),
    ((2, 4, 5), (1.0, 0.55, 0.40), 0.19),
    ((1, 2, 4), (1.0, 0.70, 0.35), 0.27),
]
RATIOS = (1.0, 1.5, 2.0)
RS_FADE = 3.0
RS_GAIN = 2.0


def _corners(pth) -> list[int]:
    """Positions along a chain where the building turns: a direction change over 25
    degrees, or a local high/low point (gable feet, apex, wall corners, peak tops)."""
    n = len(pth.order)
    xs, ys = pth.x, pth.y
    cand = {}
    for k in range(1, n - 1):
        a, b = max(0, k - 2), min(n - 1, k + 2)
        v1 = (xs[k] - xs[a], ys[k] - ys[a])
        v2 = (xs[b] - xs[k], ys[b] - ys[k])
        n1, n2 = math.hypot(*v1), math.hypot(*v2)
        if n1 < 1e-9 or n2 < 1e-9:
            continue
        cos = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)))
        ang = math.degrees(math.acos(cos))
        lo, hi = max(0, k - 3), min(n, k + 4)
        win = ys[lo:hi]
        if (ys[k] >= max(win) and ys[k] > min(win) + 0.4) or (ys[k] <= min(win) and ys[k] < max(win) - 0.4):
            ang += 180.0                              # a high or low point always wins
        if ang > 25.0:
            cand[k] = ang
    keep = []
    for k in sorted(cand, key=lambda k: (-cand[k], k)):
        if all(abs(k - j) > 2 for j in keep) and 2 <= k <= n - 3:
            keep.append(k)
    return sorted(set([0, n - 1] + keep))


def _strings(ctx, H) -> dict:
    """Every string (a run between corners, or a zigzag row) as (bulbs, u, kind, row):
    u in [0, 1] along it, 0 and 1 the pinned ends. The two gable slopes meeting at the apex
    have u = 0 at the apex, so they move as mirror images."""
    key = ("light_craft.strings", _sig(ctx))
    hit = ctx.cache.get(key)
    if hit is not None and hit[0] is ctx.layout:
        return hit[1]
    px = ctx.layout.pixels
    strings = []
    ax = H["apex"][0]
    for c in H["chains"]:
        cs = _corners(c)
        apex_k = H["top_apex"] if c is H["top"] else None
        if apex_k is not None and all(abs(apex_k - k) > 2 for k in cs):
            cs = sorted(cs + [apex_k])
        elif apex_k is not None:
            apex_k = min(cs, key=lambda k: abs(k - apex_k))
        segs = [(a, b) for a, b in zip(cs, cs[1:]) if b - a >= 1]
        if not segs:
            continue
        # neighbouring spans swing in opposite directions, counted outward from the apex
        # (or from the span under it), so both slopes of the gable always match
        if apex_k is not None:
            def hops(j, a, b):
                return (ja - j) if b <= apex_k else (j - ja - 1)
            ja = max([j for j, (a, b) in enumerate(segs) if b <= apex_k], default=-1)
        else:
            kx = min(range(len(c.order)), key=lambda k: abs(c.x[k] - ax))
            j0 = next((j for j, (a, b) in enumerate(segs) if a <= kx <= b), 0)

            def hops(j, a, b):
                return abs(j - j0)
        for j, (a, b) in enumerate(segs):
            span = c.s[b] - c.s[a] or 1.0
            us = [(c.s[k] - c.s[a]) / span for k in range(a, b + 1)]
            kind = "chain"
            if apex_k is not None and b == apex_k:
                us = [1.0 - u for u in us]            # measured from the apex
                kind = "slope"
            elif apex_k is not None and a == apex_k:
                kind = "slope"
            strings.append((c.order[a:b + 1], us, kind, 0, -1.0 if hops(j, a, b) % 2 else 1.0))
    zig = H["zig"]
    for r, row in enumerate(zig):
        if len(row) < 2:
            continue
        x0, x1 = px[row[0]].x, px[row[-1]].x
        span = (x1 - x0) or 1.0
        strings.append((row, [(px[i].x - x0) / span for i in row], "row", r, -1.0 if r % 2 else 1.0))
    node = set(H["apex_cells"]) if zig and len(zig[-1]) == 1 else set()
    # per bulb, per chord: the three voices' sin(m pi u) * A (precomputed: a frame is
    # multiply-adds only)
    W = {}
    for bulbs, us, kind, r, sgn in strings:
        n = len(bulbs)
        cap = max(1, (n - 1) // 2)
        for i, u in zip(bulbs, us):
            if i in node:
                continue
            per = []
            for modes, amps, _ in CHORDS:
                tot = sum(amps)
                vals = []
                for m, A in zip(modes, amps):
                    mm = m if kind != "row" else min(cap, m + r)
                    vals.append(sgn * math.sin(mm * math.pi * u) * A / tot)
                per.append(tuple(vals))
            slope = math.sin(math.pi * u) if kind == "slope" else 0.0
            if i in W and abs(W[i][1]) >= abs(slope) and kind != "row":
                continue
            W[i] = (per, slope)
    res = {"W": W, "strings": strings, "node": node}
    ctx.cache[key] = (ctx.layout, res)
    return res


def _voices(c: int, t: float, seed: int, speed: float) -> tuple:
    _, _, f0 = CHORDS[c]
    return tuple(math.cos(2 * math.pi * f0 * r * speed * t + 6.2832 * hash01(seed, c, j))
                 for j, r in enumerate(RATIOS))


@frame_effect("resonance", "Resonance (standing waves)", [
    Param("colors", "colors", ["#2040ff", "#a000ff", "#fff0d0"], "Colours",
          help="up-swing, down-swing, and the pluck at the apex when the chord changes"),
    Param("speed", "number", 1.0, "Speed", 0.2, 3, 0.05),
    Param("chord_every", "number", 20, "Chord change every (s)", 6, 120, 1),
    Param("seed", "int", 3, "Seed", 0, 9999, 1),
], "Every straight run of lights vibrates like a plucked string, pinned dark at the "
   "building's corners: the gable feet, the apex, the wall corners and the garage peak. Each "
   "zigzag row is a string too, a harmonic higher than the one below. One colour swings up, "
   "the other down, with deep dark nodes that never move. Every 20 s the chord changes with a "
   "soft white pluck at the apex.", group="Along the lights")
def resonance(t, ctx, P, st):
    L = ctx.layout
    n = len(L.pixels)
    frame = [BLACK] * n
    if not ctx.idx:
        return frame
    H = house(ctx)
    S = _strings(ctx, H)
    cols = P["colors"]
    ca = cols[0]
    cb = cols[1] if len(cols) > 1 else cols[0]
    cp = cols[2] if len(cols) > 2 else WHITE
    every = max(1.0, P["chord_every"])
    k = math.floor(t / every)
    tau = t - k * every
    c = k % len(CHORDS)
    cprev = (k - 1) % len(CHORDS)
    w = _smooth(tau / RS_FADE)
    seed, speed = P["seed"], P["speed"]
    vn = _voices(c, t, seed, speed)
    vp = _voices(cprev, t, seed, speed) if w < 1.0 else (0.0, 0.0, 0.0)
    imp = 0.9 * math.exp(-tau / 0.3) if tau < 2.0 else 0.0
    for i, (per, slope) in S["W"].items():
        sn = per[c]
        a = sn[0] * vn[0] + sn[1] * vn[1] + sn[2] * vn[2]
        if w < 1.0:
            sq = per[cprev]
            a = w * a + (1.0 - w) * (sq[0] * vp[0] + sq[1] * vp[1] + sq[2] * vp[2])
        a = a * RS_GAIN + imp * slope
        m = min(1.0, abs(a))
        if m < 0.02:
            continue
        v = m * math.sqrt(m)
        col = ca if a > 0 else cb
        frame[i] = (col[0] * v, col[1] * v, col[2] * v)
    pl = math.exp(-tau / 0.8) if tau < 4.0 else 0.0
    for i in H["apex_cells"]:
        if i in S["node"] or not S["node"]:
            a = frame[i]
            frame[i] = (max(a[0], cp[0] * pl), max(a[1], cp[1] * pl), max(a[2], cp[2] * pl))
    return _clamp(frame, H["idx"])


# ====================================================================== searchlights
SL_DEPTH = 8.0          # the lamps stand this far below the lowest bulb
SL_WIDTH = 0.9
SL_GROW = 0.035         # beam half-width grows this much per unit of distance (a soft cone)
SL_FOOT = 2.5
SL_HALO = 2.2          # spill out to this many beam half-widths
FOOT_COL = (1.0, 0.55, 0.15)


def _beams_geo(ctx, H, nb: int) -> dict:
    key = ("light_craft.beams", _sig(ctx), nb)
    hit = ctx.cache.get(key)
    if hit is not None and hit[0] is ctx.layout:
        return hit[1]
    px = ctx.layout.pixels
    idx = H["idx"]
    ax, ay = H["apex"]
    oy = min(px[i].y for i in idx) - SL_DEPTH
    half = max(1.0, max(abs(px[i].x - ax) for i in idx))
    xs = []
    pairs = nb // 2
    for p in range(pairs):
        f = 0.2 + (0.55 * p / (pairs - 1) if pairs > 1 else 0.0)
        xs += [ax - f * half, ax + f * half]          # mirrored about the apex
    if nb % 2:
        xs.append(ax)
    beams = []
    for b, ox in enumerate(xs):
        to_apex = math.atan2(ax - ox, ay - oy)        # angle from vertical, + toward +x
        beams.append({"ox": ox, "oy": oy, "apex": to_apex, "pair": b // 2, "sign": 1 if b % 2 == 0 else -1})
    low = H["low"]
    feet = []
    if low is not None:
        for bm in beams:
            k = min(range(len(low.order)), key=lambda k: abs(low.x[k] - bm["ox"]))
            feet.append((low.order, k))
    pos = [(i, px[i].x, px[i].y) for i in idx]
    res = {"beams": beams, "feet": feet, "pos": pos, "gable": _gable(H),
           "tip": sorted(set(H["tip"]) | set(H["apex_cells"]))}
    ctx.cache[key] = (ctx.layout, res)
    return res


def _converge(t: float, every: float) -> tuple[float, float]:
    """(steer weight 0..1, seconds since the beams met at the apex; -1 if not in a meeting)."""
    if every <= 0:
        return 0.0, -1.0
    t0 = 3.0
    k = round((t - t0) / every)
    u = t - (t0 + k * every)
    if k < 0 and u < -1.0:
        return 0.0, -1.0
    if -1.0 <= u < 0.0:
        return _smooth(u + 1.0), -1.0
    if 0.0 <= u < 0.5:
        return 1.0, u
    if 0.5 <= u < 1.5:
        return 1.0 - _smooth(u - 0.5), u
    return 0.0, -1.0


def beam_angles(t: float, G: dict, P: dict) -> list[float]:
    """Each beam's angle from vertical (radians, + leaning toward +x) at time t."""
    seed, speed = P["seed"], P["speed"]
    w, _ = _converge(t, P["converge_every"])
    out = []
    for bm in G["beams"]:
        p = bm["pair"]
        # the pairs take turns (call and response): the same slow swing, each pair half a
        # turn after the last, slightly detuned so the pattern keeps changing
        om = 2 * math.pi / (8.0 + 2.0 * hash01(seed, 1)) * speed * (1.0 + 0.06 * p)
        ph = 6.2832 * hash01(seed, 2) + 2 * math.pi * p / max(1, len(G["beams"]) // 2)
        s = math.sin(om * t + ph)
        if abs(bm["apex"]) > 1e-3:
            # sways from a little outward to past the apex; the mirrored partner moves the
            # opposite way, so each pair crosses on the gable's centre line
            free = bm["apex"] * (0.45 + 0.9 * s)
        else:
            free = 0.45 * s * bm["sign"]
        jit = math.radians(0.5) * 0.5 * (math.sin(0.71 * t + 6.2832 * hash01(seed, p, 3, bm["sign"]))
                                         + math.sin(1.37 * t + 6.2832 * hash01(seed, p, 4, bm["sign"])))
        out.append(free + (bm["apex"] - free) * w + jit * (1.0 - w))
    return out


@frame_effect("searchlights", "Searchlights", [
    Param("beams", "int", 4, "Beams", 2, 6, 1),
    Param("colors", "colors", ["#e8f0ff"], "Beam colours", help="one per beam, repeating"),
    Param("cross_color", "color", "#ffb020", "Where beams cross"),
    Param("base_color", "color", "#000a4a", "Roofline between beams", help="the top roofline only; the rest stays dark"),
    Param("speed", "number", 1.0, "Speed", 0.2, 3, 0.05),
    Param("converge_every", "number", 12, "Meet at the apex every (s)", 0, 120, 1,
          help="all beams swing onto the apex, the gable flashes white, then they part; 0 = never"),
    Param("seed", "int", 8, "Seed", 0, 9999, 1),
], "Searchlights standing on the lawn sweep across the house in mirrored pairs and cross over "
   "the front gable; where two beams cross, the light turns gold. The porch glows warm at the "
   "foot of each lamp. Every 12 s all the beams swing onto the apex: the Tip goes white, the "
   "whole gable flashes once and the beams part again.", group="Across the house (2D)")
def searchlights(t, ctx, P, st):
    L = ctx.layout
    n = len(L.pixels)
    frame = [BLACK] * n
    if not ctx.idx:
        return frame
    H = house(ctx)
    G = _beams_geo(ctx, H, P["beams"])
    base = P["base_color"]
    if H["top"] is not None:
        for i in H["top"].order:
            frame[i] = base
    for order, k in G["feet"]:
        for j in range(max(0, k - 3), min(len(order), k + 4)):
            v = max(0.0, 1.0 - abs(j - k) / SL_FOOT)
            if v > 0:
                i = order[j]
                a = frame[i]
                c = _sc(FOOT_COL, 0.55 * v)
                frame[i] = (max(a[0], c[0]), max(a[1], c[1]), max(a[2], c[2]))
    angs = beam_angles(t, G, P)
    dirs = [(bm["ox"], bm["oy"], math.sin(a), math.cos(a)) for bm, a in zip(G["beams"], angs)]
    cols = P["colors"]
    cross = P["cross_color"]
    for i, x, y in G["pos"]:
        tot = r_ = g_ = b_ = 0.0
        hits = 0
        for b, (ox, oy, dx, dy) in enumerate(dirs):
            vx, vy = x - ox, y - oy
            along = vx * dx + vy * dy
            if along <= 0:
                continue
            perp = abs(vx * dy - vy * dx)
            wd = SL_WIDTH + SL_GROW * along
            if perp >= wd * SL_HALO:
                continue
            if perp < wd:
                f = 1.0 - perp / wd
                v = f * f * (3 - 2 * f)
            else:                                     # the soft spill round the beam
                f = 1.0 - (perp - wd) / (wd * (SL_HALO - 1.0))
                v = 0.4 * f * f
            if v > 0.45:                                # crossing cores (not spill) turn gold
                hits += 1
            tot += v
            bc = cols[b % len(cols)]
            r_, g_, b_ = r_ + bc[0] * v, g_ + bc[1] * v, b_ + bc[2] * v
        if tot <= 0.004:
            continue
        c = _sc(cross, min(1.0, tot)) if hits > 1 else (min(1.0, r_), min(1.0, g_), min(1.0, b_))
        a = frame[i]
        k = 1.0 - min(1.0, max(c))
        frame[i] = (a[0] * k + c[0], a[1] * k + c[1], a[2] * k + c[2])
    _, since = _converge(t, P["converge_every"])
    if since >= 0.0:
        if since < 0.5:
            env = _smooth(since / 0.15)
            for i in G["tip"]:
                a = frame[i]
                frame[i] = (max(a[0], env), max(a[1], env), max(a[2], env))
        elif since < 0.6:                              # two frames of the whole gable white
            for i in G["gable"]:
                frame[i] = WHITE
    return _clamp(frame, H["idx"])
