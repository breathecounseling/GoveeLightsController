"""Frame FX: processors that take a layer's whole frame (and their own state
from previous frames) and return a new one. Chained after a layer's
generator, like an effects rack.

    process(frame, ctx, P, state) -> frame
frame is a list of float RGB for every pixel of the virtual strip; only the
layer's target pixels (ctx.idx) matter. ctx has layout, idx, clock, dt, bpm, and
audio: the music the phone hears (see goveelights.audio), or None.
"""
from __future__ import annotations

import colorsys
import math
from dataclasses import dataclass, field
from typing import Callable

from .color import BLACK, clamp, luminance, palette as sample
from .effects import Effect, Param, coord

FX: dict[str, Effect] = {}


@dataclass
class Ctx:
    layout: object
    idx: list[int]
    clock: float
    dt: float
    bpm: float = 120.0
    cache: dict = field(default_factory=dict)
    audio: dict | None = None        # music from the phone (audio.AudioState.snapshot), or None
    beats: float | None = None       # the layer's beat count on the tempo grid
    now: float | None = None         # the scene's time this frame (real seconds: no look speed)


def fx(name, label, params, description=""):
    def deco(fn: Callable):
        FX[name] = Effect(name, label, fn, params, description)
        return fn
    return deco


@fx("trails", "Trails", [Param("length", "number", 0.6, "Trail length (s)", 0.05, 5, 0.05)],
    "Moving light leaves a fading trail.")
def trails(frame, ctx, P, st):
    prev = st.get("prev")
    if prev is None or len(prev) != len(frame):
        st["prev"] = list(frame)
        return frame
    k = math.exp(-ctx.dt / P["length"]) if ctx.dt > 0 else 1.0
    out = list(frame)
    for i in ctx.idx:
        a, b = frame[i], prev[i]
        out[i] = (max(a[0], b[0] * k), max(a[1], b[1] * k), max(a[2], b[2] * k))
    st["prev"] = out
    return out


def _neighbours(ctx):
    """Virtual-strip neighbours within the same run."""
    key = ("nb", id(ctx.layout))
    hit = ctx.cache.get(key)
    nb = hit[1] if hit is not None and hit[0] is ctx.layout else None    # ids are reused after a layout is freed
    if nb is None:
        px = ctx.layout.pixels
        nb = []
        for i, p in enumerate(px):
            left = i - 1 if i > 0 and px[i - 1].mac == p.mac else None
            right = i + 1 if i + 1 < len(px) and px[i + 1].mac == p.mac else None
            nb.append((left, right))
        ctx.cache[key] = (ctx.layout, nb)
    return nb


def _blur(frame, ctx, radius):
    nb = _neighbours(ctx)
    cur = frame
    passes = max(1, int(round(radius)))
    for _ in range(passes):
        nxt = list(cur)
        for i in ctx.idx:
            l, r = nb[i]
            a = cur[l] if l is not None else cur[i]
            b = cur[r] if r is not None else cur[i]
            c = cur[i]
            nxt[i] = ((a[0] + 2 * c[0] + b[0]) / 4, (a[1] + 2 * c[1] + b[1]) / 4, (a[2] + 2 * c[2] + b[2]) / 4)
        cur = nxt
    return cur


@fx("blur", "Blur", [Param("radius", "int", 1, "Radius (bulbs)", 1, 8, 1)], "Softens edges along each run.")
def blur(frame, ctx, P, st):
    return _blur(frame, ctx, P["radius"])


@fx("glow", "Glow", [Param("radius", "int", 2, "Radius (bulbs)", 1, 8, 1),
                     Param("amount", "number", 0.8, "Amount", 0, 2, 0.05)], "Adds a halo around lit bulbs.")
def glow(frame, ctx, P, st):
    b = _blur(frame, ctx, P["radius"])
    a = P["amount"]
    out = list(frame)
    for i in ctx.idx:
        c, g = frame[i], b[i]
        out[i] = (c[0] + g[0] * a, c[1] + g[1] * a, c[2] + g[2] * a)
    return out


def _mirror_map(ctx, axis):
    key = ("mirror", axis, id(ctx.layout))
    hit = ctx.cache.get(key)
    if hit is not None and hit[0] is ctx.layout:      # ids are reused after a layout is freed
        return hit[1]
    px = ctx.layout.pixels
    m = list(range(len(px)))
    if axis == "x":
        cx = (ctx.layout.minx + ctx.layout.maxx) / 2
        for i, p in enumerate(px):
            if p.x > cx:       # right half copies the nearest mirrored pixel on the left
                tx = 2 * cx - p.x
                m[i] = min(range(len(px)), key=lambda j: (px[j].x - tx) ** 2 + ((px[j].y - p.y) * 2) ** 2)
    elif axis == "run":
        for i, p in enumerate(px):
            if p.ri >= p.rn / 2:
                m[i] = p.seq[p.rn - 1 - p.ri]
    else:
        n = len(px)
        for i in range(n // 2, n):
            m[i] = n - 1 - i
    ctx.cache[key] = (ctx.layout, m)
    return m


@fx("mirror", "Mirror", [Param("axis", "choice", "run", options=["strip", "run", "x"],
                               help="run: each run mirrored around its middle; x: left/right across the house")],
    "Second half copies the first half, reversed.")
def mirror(frame, ctx, P, st):
    m = _mirror_map(ctx, P["axis"])
    out = list(frame)
    for i in ctx.idx:
        out[i] = frame[m[i]]
    return out


@fx("kaleido", "Kaleidoscope", [Param("segments", "int", 4, "Segments", 2, 16, 1),
                                Param("flip", "bool", True, "Flip every other")],
    "Repeats the first segment of the target along it.")
def kaleido(frame, ctx, P, st):
    idx = ctx.idx
    n = len(idx)
    seg = max(1, n // P["segments"])
    out = list(frame)
    for k, i in enumerate(idx):
        s, r = divmod(k, seg)
        if P["flip"] and s % 2:
            r = seg - 1 - r
        out[i] = frame[idx[min(r, n - 1)]]
    return out


@fx("echo", "Echo", [Param("delay", "number", 0.5, "Delay (s)", 0.05, 3, 0.05),
                     Param("mix", "number", 0.6, "Echo level", 0, 1, 0.05),
                     Param("shift", "int", 0, "Shift (bulbs)", -50, 50, 1, help="echo is offset along the strip")],
    "Adds a delayed copy of the layer.")
def echo(frame, ctx, P, st):
    hist = st.setdefault("hist", [])
    if hist and hist[-1][0] == ctx.clock:     # clock stopped (master speed 0): don't pile up frames
        hist[-1] = (ctx.clock, frame)
    else:
        hist.append((ctx.clock, frame))
    while len(hist) > 2 and hist[1][0] <= ctx.clock - P["delay"]:
        hist.pop(0)
    old = hist[0][1]
    if len(old) != len(frame):
        return frame
    mix, sh, n = P["mix"], P["shift"], len(frame)
    out = list(frame)
    for i in ctx.idx:
        j = min(n - 1, max(0, i - sh))
        o = old[j]
        c = frame[i]
        out[i] = (max(c[0], o[0] * mix), max(c[1], o[1] * mix), max(c[2], o[2] * mix))
    return out


@fx("strobe", "Strobe", [Param("rate", "number", 4, "Flashes / s", 0.2, 25, 0.1),
                         Param("duty", "number", 0.3, "On time", 0.05, 0.95, 0.05)], "Chops the layer on and off.")
def strobe(frame, ctx, P, st):
    if (ctx.clock * P["rate"]) % 1.0 < P["duty"]:
        return frame
    out = list(frame)
    for i in ctx.idx:
        out[i] = BLACK
    return out


def _hue(c, shift, sat=1.0, val=1.0):
    h, s, v = colorsys.rgb_to_hsv(clamp(c[0]), clamp(c[1]), clamp(c[2]))
    return colorsys.hsv_to_rgb((h + shift) % 1.0, clamp(s * sat), v * val)


@fx("hue", "Hue shift", [Param("shift", "number", 0.0, "Shift", 0, 1, 0.01),
                         Param("spin", "number", 0.05, "Spin (turns/s)", -2, 2, 0.01),
                         Param("spread", "number", 0.0, "Spread along strip", 0, 3, 0.05)],
    "Rotates colours around the colour wheel.")
def hue(frame, ctx, P, st):
    base = P["shift"] + P["spin"] * ctx.clock
    sp = P["spread"]
    out = list(frame)
    for k, i in enumerate(ctx.idx):
        out[i] = _hue(frame[i], base + sp * k / max(1, len(ctx.idx)))
    return out


@fx("adjust", "Adjust", [Param("brightness", "number", 1, "Brightness", 0, 2, 0.05),
                         Param("saturation", "number", 1, "Saturation", 0, 2, 0.05),
                         Param("contrast", "number", 1, "Contrast", 0.2, 3, 0.05)], "Brightness, saturation, contrast.")
def adjust(frame, ctx, P, st):
    out = list(frame)
    b, s, ct = P["brightness"], P["saturation"], P["contrast"]
    for i in ctx.idx:
        c = frame[i]
        if s != 1:
            c = _hue(c, 0, s)
        if ct != 1:
            c = tuple(clamp(0.5 + (v - 0.5) * ct) if v > 0 else 0.0 for v in c)
        out[i] = (c[0] * b, c[1] * b, c[2] * b)
    return out


@fx("colorize", "Colorize", [Param("colors", "colors", ["#000000", "#ff2000", "#ffd000", "#ffffff"]),
                             Param("offset", "number", 0, "Offset", 0, 1, 0.01)],
    "Maps brightness onto a palette (dark → first colour, bright → last).")
def colorize(frame, ctx, P, st):
    out = list(frame)
    cols = P["colors"]
    for i in ctx.idx:
        f = clamp(luminance(frame[i]) * 1.3 + P["offset"])
        out[i] = sample(cols, f, cyclic=False)
    return out


@fx("pixelate", "Pixelate", [Param("size", "int", 4, "Block size (bulbs)", 2, 30, 1)], "Groups bulbs into blocks.")
def pixelate(frame, ctx, P, st):
    out = list(frame)
    idx, sz = ctx.idx, P["size"]
    for k in range(0, len(idx), sz):
        blk = idx[k:k + sz]
        c = frame[blk[len(blk) // 2]]
        for i in blk:
            out[i] = c
    return out


@fx("invert", "Invert", [], "Light becomes dark and dark becomes light.")
def invert(frame, ctx, P, st):
    out = list(frame)
    for i in ctx.idx:
        c = frame[i]
        out[i] = (1 - clamp(c[0]), 1 - clamp(c[1]), 1 - clamp(c[2]))
    return out


@fx("gate", "Gate", [Param("threshold", "number", 0.3, "Threshold", 0, 1, 0.01)], "Turns dim bulbs fully off.")
def gate(frame, ctx, P, st):
    out = list(frame)
    for i in ctx.idx:
        if luminance(frame[i]) < P["threshold"]:
            out[i] = BLACK
    return out


# ------------------------------------------------------------ brightness FX
from .color import hash01  # noqa: E402
from .sparkle import SWELL_MAX, glint, glint_star, swell, wobble  # noqa: E402


@fx("glitter", "Glitter", [
    Param("density", "number", 0.6, "Glints per bulb per second", 0.01, 6, 0.01),
    Param("decay", "number", 0.2, "Flash decay (s)", 0.02, 2, 0.01),
    Param("attack", "number", 0.02, "Flash attack (s)", 0.005, 0.5, 0.005),
    Param("whiteness", "number", 0.7, "Hot white core", 0, 1, 0.05),
    Param("sparkle", "color", "#ffffff", "Sparkle colour"),
    Param("base", "number", 0.45, "Base brightness", 0, 1, 0.01, help="how much the layer is dimmed so glints pop"),
    Param("bloom", "number", 0.3, "Bloom into neighbours", 0, 1, 0.05),
    Param("seed", "int", 21, "Seed", 0, 9999, 1),
], "Turns any layer into glitter: dims it, then flashes random bulbs hot white in that bulb's own colour.")
def glitter_fx(frame, ctx, P, st):
    nb = _neighbours(ctx)
    px = ctx.layout.pixels
    out = list(frame)
    sp, wh, base, bl = P["sparkle"], P["whiteness"], P["base"], P["bloom"]
    star_c = (sp[0] + (1 - sp[0]) * 0.7, sp[1] + (1 - sp[1]) * 0.7, sp[2] + (1 - sp[2]) * 0.7)
    clock, seed = ctx.clock, P["seed"]
    rate = P["density"] * SWELL_MAX
    own = {}
    for i in ctx.idx:
        g, key, hot = glint_star(i, clock, rate, P["attack"], P["decay"], seed)
        # slow swells of sparkle drift across the house: each glint stays or goes whole
        if g > 0.0 and hash01(key, i, seed, 63) >= swell(px[i].sx, clock, seed) / SWELL_MAX:
            g, hot = 0.0, False
        own[i] = (g, hot)
    for i in ctx.idx:
        g, hot = own[i]
        l, r = nb[i]
        for j, near in ((l, True), (r, True), (nb[l][0] if l is not None else None, False),
                        (nb[r][1] if r is not None else None, False)):
            if j is None or j not in own:
                continue
            ng, nh = own[j]
            if ng <= 0.0 or (not near and not nh):
                continue
            k = (max(bl, 0.5) if near else 0.22) if nh else bl
            if ng * k > g:
                g, hot = ng * k, nh
        c = frame[i]
        m = max(c) or 0.0
        full = (c[0] / m, c[1] / m, c[2] / m) if m > 0.02 else sp
        spark = star_c if hot else sp
        k = g if hot else wh * g
        hc = (full[0] + (spark[0] - full[0]) * k, full[1] + (spark[1] - full[1]) * k, full[2] + (spark[2] - full[2]) * k)
        out[i] = (c[0] * base + hc[0] * g, c[1] * base + hc[1] * g, c[2] * base + hc[2] * g)
    return out


@fx("shimmer", "Shimmer", [
    Param("depth", "number", 0.5, "Depth", 0, 1, 0.05),
    Param("rate", "number", 3, "Speed", 0.2, 30, 0.1),
    Param("sheen", "number", 0.0, "Travelling sheen", 0, 1, 0.05, help="adds bright bands sweeping along"),
    Param("sheen_speed", "number", 20, "Sheen speed (bulbs/s)", -80, 80, 1),
    Param("sheen_width", "number", 8, "Sheen width (bulbs)", 1, 60, 0.5),
    Param("seed", "int", 5, "Seed", 0, 9999, 1),
], "Every bulb's brightness flickers on its own, like silk or water catching light.")
def shimmer_fx(frame, ctx, P, st):
    out = list(frame)
    d, sh = P["depth"], P["sheen"]
    span = 70.0
    for k, i in enumerate(ctx.idx):
        v = 1 - d + d * wobble(i, ctx.clock, P["rate"], P["seed"]) * 1.25
        if sh > 0:
            x = ((k - P["sheen_speed"] * ctx.clock) / span) % 1.0
            u = (x - 0.5) * span / P["sheen_width"]
            v *= 1 - sh + sh * (0.4 + 1.6 * math.exp(-u * u * 2.5))
        c = frame[i]
        out[i] = (c[0] * v, c[1] * v, c[2] * v)
    return out


__all__ = ["FX", "Ctx", "coord"]


LOOKS = {
    "trails": "Anything that moves leaves a glowing trail that fades behind it. Turns dots into streaks.",
    "blur": "Softens hard edges, so stripes and dots become smooth glowing blobs.",
    "glow": "Adds a halo: lit bulbs bleed soft light into their neighbours, without losing the bright centre.",
    "mirror": "Folds the pattern in half so the second half is a reflection of the first. Things meet in the middle.",
    "kaleido": "Repeats the first stretch of the layer over and over along the run, flipping every other copy, so any pattern becomes symmetric tiles.",
    "echo": "A delayed, dimmer copy follows the original (optionally shifted along the lights), like an echo.",
    "strobe": "Flashes the layer on and off rapidly. Keep it slow and short; it's intense on a house.",
    "hue": "Rotates every colour around the colour wheel: reds become oranges, then yellows… Spin keeps it cycling.",
    "adjust": "Brightness, colour intensity (saturation) and contrast for this layer.",
    "colorize": "Throws away the layer's colours and repaints by brightness: dark parts get the first colour, bright parts the last.",
    "pixelate": "Groups bulbs into chunky blocks of one colour, for a retro look.",
    "invert": "Swaps light and dark (and colours to their opposites). Mostly useful as a mask.",
    "gate": "Turns dim bulbs fully off, leaving only the brightest parts. Cleans up hazy effects.",
    "glitter": "Dims this layer and makes random bulbs flash hot in their own colour, like glitter; a few flashes blaze white, and swells of sparkle drift across the house.",
    "shimmer": "Each bulb's brightness gently flickers on its own, like silk or water catching light. Optional bright sheen bands sweep across.",
}
for _n, _d in LOOKS.items():
    if _n in FX:
        FX[_n].description = _d

# One plain sentence per FX setting, shown under its ⓘ on the Create screen.
HELP = {
    ("trails", "length"): "How long the glow behind anything moving takes to fade out.",
    ("blur", "radius"): "How many bulbs each side get softened together.",
    ("glow", "radius"): "How far the halo spreads from a lit bulb.",
    ("glow", "amount"): "How bright the halo is next to the lit bulb.",
    ("mirror", "axis"): "Each run: every run mirrored around its own middle. Left → right: the whole house folds in the middle.",
    ("kaleido", "segments"): "How many copies of the pattern fit along each run.",
    ("kaleido", "flip"): "On: every other copy runs backwards, so the copies meet edge to edge.",
    ("echo", "delay"): "How far behind the original the copy follows.",
    ("echo", "mix"): "How bright the copy is compared with the original.",
    ("echo", "shift"): "Moves the copy along the lights by this many bulbs.",
    ("strobe", "rate"): "How many flashes each second. Keep it low on a house.",
    ("strobe", "duty"): "How much of each flash the lights stay on.",
    ("hue", "shift"): "Turns every colour this far round the colour wheel.",
    ("hue", "spin"): "Keeps the colours turning round the wheel by themselves.",
    ("hue", "spread"): "Gives bulbs further along a different turn, for a rainbow sweep.",
    ("adjust", "brightness"): "Brighter or dimmer than the layer on its own.",
    ("adjust", "saturation"): "Lower for paler colours, higher for stronger ones.",
    ("adjust", "contrast"): "Higher makes bright parts brighter and dim parts dimmer.",
    ("colorize", "colors"): "The new colours, from the darkest parts of the layer to the brightest.",
    ("colorize", "offset"): "Slides which colour goes with which brightness.",
    ("pixelate", "size"): "How many bulbs share one colour.",
    ("gate", "threshold"): "Bulbs dimmer than this turn off.",
    ("glitter", "density"): "How often each bulb flashes. Higher is busier.",
    ("glitter", "decay"): "How long each flash takes to fade.",
    ("glitter", "attack"): "How quickly each flash lights up.",
    ("glitter", "whiteness"): "How white the middle of a flash gets.",
    ("glitter", "sparkle"): "The colour of the brightest flashes.",
    ("glitter", "bloom"): "How much a flash lights the bulbs next to it.",
    ("glitter", "seed"): "A different random pattern of flashes; nothing else changes.",
    ("shimmer", "depth"): "How much each bulb's brightness moves.",
    ("shimmer", "rate"): "How quickly the bulbs flicker.",
    ("shimmer", "sheen_speed"): "How fast the bright bands move along.",
    ("shimmer", "sheen_width"): "How wide each bright band is.",
    ("shimmer", "seed"): "A different random pattern; nothing else changes.",
}
for (_n, _p), _h in HELP.items():
    for _q in FX[_n].params if _n in FX else ():
        if _q.name == _p:
            _q.help = _h
if "colorize" in FX:
    FX["colorize"].label = "Recolour"            # the id stays "colorize"
