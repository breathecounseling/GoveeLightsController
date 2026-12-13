"""Colour helpers and deterministic noise. Colours are float RGB in 0..1."""
from __future__ import annotations

import colorsys
import math
import threading
from contextlib import contextmanager

Color = tuple[float, float, float]
BLACK: Color = (0.0, 0.0, 0.0)


def hex_to_rgb(s: str) -> Color:
    s = s.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    return (int(s[0:2], 16) / 255, int(s[2:4], 16) / 255, int(s[4:6], 16) / 255)


def rgb_to_hex(c: Color) -> str:
    return "#" + "".join(f"{round(clamp(v) * 255):02x}" for v in c)


def clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else hi if v > hi else v


def lerp(a: Color, b: Color, f: float) -> Color:
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f)


def scale(c: Color, f: float) -> Color:
    return (c[0] * f, c[1] * f, c[2] * f)


def hsv(h: float, s: float = 1.0, v: float = 1.0) -> Color:
    return colorsys.hsv_to_rgb(h % 1.0, s, v)


def luminance(c: Color) -> float:
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


GAMMA = 2.8
"""The output gamma the effects are tuned for: the house runs the engine's "gamma" at 2.8
(the top of the app's slider). Effects that mix or fade "as light" (mix_light, from_light)
use light_gamma(): the engine renders each frame under its live gamma (output_gamma), so
at gamma 1 (the config default, boxes driven linearly) a light mix is a plain mix and a
red-green fade gets no yellow flash. Previews, tests and hashes render at GAMMA."""

_OUT = threading.local()


def light_gamma() -> float:
    """The gamma the bulbs' light follows for the frame being rendered (see GAMMA)."""
    return getattr(_OUT, "g", GAMMA)


@contextmanager
def output_gamma(g: float):
    """Render under this output gamma (this thread only; the previous one comes back)."""
    prev = getattr(_OUT, "g", None)
    _OUT.g = max(0.5, float(g))
    try:
        yield
    finally:
        if prev is None:
            del _OUT.g
        else:
            _OUT.g = prev


def from_light(x: float) -> float:
    """The effect value (0..1) that makes a bulb give this share of its full light."""
    return x ** (1.0 / light_gamma()) if x > 0 else 0.0


def mix_light(a: Color, b: Color, f: float, gamma: float | None = None) -> Color:
    """Crossfade a -> b as the bulb's LIGHT mixes (in linear light, then back to the values
    effects work in). A plain lerp of red and green at f = 0.5 is (0.5, 0.5, 0) which
    gamma 2.8 shows at 14 % brightness: a dim olive flash mid-fade. Mixed as light it is
    (0.78, 0.78, 0): the fade keeps its brightness. At gamma 1 it is a plain lerp."""
    if f <= 0:
        return a
    if f >= 1:
        return b
    g = light_gamma() if gamma is None else gamma
    ig, h = 1.0 / g, 1.0 - f
    return ((h * a[0] ** g + f * b[0] ** g) ** ig, (h * a[1] ** g + f * b[1] ** g) ** ig,
            (h * a[2] ** g + f * b[2] ** g) ** ig)


_HSV_MEMO: dict = {}


def _hsv_of(c: Color) -> tuple[float, float, float]:
    """colorsys.rgb_to_hsv, remembered (palettes hold a handful of colours)."""
    r = _HSV_MEMO.get(c)
    if r is None:
        if len(_HSV_MEMO) > 4096:
            _HSV_MEMO.clear()
        r = _HSV_MEMO[c] = colorsys.rgb_to_hsv(*c)
    return r


VIVID_SAT = (0.35, 0.6)      # an end less saturated than this mixes as light (eased in between)
VIVID_TURN = (0.34, 0.42)    # hues further apart than this (of the wheel) mix as light


def _ease(x: float, lo: float, hi: float) -> float:
    """0 at or below lo, 1 at or above hi, smooth in between."""
    if x <= lo:
        return 0.0
    if x >= hi:
        return 1.0
    x = (x - lo) / (hi - lo)
    return x * x * (3 - 2 * x)


def mix_vivid(a: Color, b: Color, f: float) -> Color:
    """Blend a -> b along the colour wheel (the shorter way round) with saturation and
    brightness eased in between, so the colours between two rich ones stay rich: red ->
    blue passes through bright magenta instead of a dim purple. Only for rich colours less
    than a third of the wheel apart: whites, pastels, greys and black (a hue too weak to
    follow) and near-opposite colours (no clear way round) mix as light (mix_light), so
    warm white -> ice blue never passes through pink or green."""
    if f <= 0:
        return a
    if f >= 1:
        return b
    ha, sa, va = _hsv_of(a)
    hb, sb, vb = _hsv_of(b)
    dh = (hb - ha + 0.5) % 1.0 - 0.5
    w = _ease(min(sa, sb, va * 2.0, vb * 2.0), *VIVID_SAT) * (1.0 - _ease(abs(dh), *VIVID_TURN))
    if w <= 0.0:
        return mix_light(a, b, f)
    c = colorsys.hsv_to_rgb((ha + dh * f) % 1.0, sa + (sb - sa) * f, va + (vb - va) * f)
    if w >= 1.0:
        return c
    return lerp(mix_light(a, b, f), c, w)


def palette_vivid(colors: list[Color], f: float, cyclic: bool = True) -> Color:
    """palette() with mix_vivid between neighbouring colours."""
    n = len(colors)
    if n == 1:
        return colors[0]
    if cyclic:
        x = (f % 1.0) * n
        i = int(x) % n
        return mix_vivid(colors[i], colors[(i + 1) % n], x - int(x))
    x = clamp(f) * (n - 1)
    i = min(int(x), n - 2)
    return mix_vivid(colors[i], colors[i + 1], x - i)


def palette(colors: list[Color], f: float, cyclic: bool = True) -> Color:
    """Smoothly sample a list of colours at f (0..1)."""
    n = len(colors)
    if n == 1:
        return colors[0]
    if cyclic:
        x = (f % 1.0) * n
        i = int(x) % n
        return lerp(colors[i], colors[(i + 1) % n], x - int(x))
    x = clamp(f) * (n - 1)
    i = min(int(x), n - 2)
    return lerp(colors[i], colors[i + 1], x - i)


# ---------------------------------------------------------------- noise
_HASH_NEW: dict = {}           # the same lattice points / bulb seeds come up every frame
_HASH_OLD: dict = {}
_HASH_MEMO_MAX = 30_000        # per generation: about 13 MB at most for both


def hash01(*ints: int) -> float:
    """Deterministic hash of integers to [0, 1). Memoised: noise and glints ask for the
    same few thousand values frame after frame (the value never depends on the memo). Two
    generations: when the newer is full it becomes the older and the old one goes, so
    values in use carry over and there is no big clear-out (a frame's hitch) or cold start."""
    global _HASH_NEW, _HASH_OLD
    r = _HASH_NEW.get(ints)
    if r is not None:
        return r
    r = _HASH_OLD.get(ints)
    if r is None:
        r = _hash01(ints)
    if len(_HASH_NEW) >= _HASH_MEMO_MAX:
        _HASH_OLD, _HASH_NEW = _HASH_NEW, {}
    _HASH_NEW[ints] = r
    return r


def _hash01(ints) -> float:
    h = 0x9E3779B9
    for v in ints:
        h ^= (int(v) * 0x85EBCA6B) & 0xFFFFFFFF
        h = ((h << 13) | (h >> 19)) & 0xFFFFFFFF
        h = (h * 5 + 0xE6546B64) & 0xFFFFFFFF
    h ^= h >> 16
    h = (h * 0x85EBCA6B) & 0xFFFFFFFF
    h ^= h >> 13
    h = (h * 0xC2B2AE35) & 0xFFFFFFFF
    h ^= h >> 16
    return h / 4294967296.0


def _smooth(f: float) -> float:
    return f * f * (3 - 2 * f)


def noise2(x: float, y: float, seed: int = 0) -> float:
    """Smooth value noise in [0, 1)."""
    xi, yi = math.floor(x), math.floor(y)
    fx, fy = _smooth(x - xi), _smooth(y - yi)
    a = hash01(xi, yi, seed)
    b = hash01(xi + 1, yi, seed)
    c = hash01(xi, yi + 1, seed)
    d = hash01(xi + 1, yi + 1, seed)
    top = a + (b - a) * fx
    bot = c + (d - c) * fx
    return top + (bot - top) * fy


def fbm2(x: float, y: float, octaves: int = 3, seed: int = 0) -> float:
    total, amp, norm = 0.0, 1.0, 0.0
    for o in range(octaves):
        total += amp * noise2(x, y, seed + o * 101)
        norm += amp
        amp *= 0.5
        x *= 2.0
        y *= 2.0
    return total / norm
