"""Colour helpers and deterministic noise. Colours are float RGB in 0..1."""
from __future__ import annotations

import colorsys
import math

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


GAMMA = 2.8                    # what the boxes apply (config "gamma"); used to mix light


def mix_light(a: Color, b: Color, f: float, gamma: float = GAMMA) -> Color:
    """Crossfade a -> b as the bulb's LIGHT mixes (in linear light, then back to the values
    effects work in). A plain lerp of red and green at f = 0.5 is (0.5, 0.5, 0) which the
    boxes' gamma 2.8 shows at 14 % brightness: a dim olive flash mid-fade. Mixed as light
    it is (0.78, 0.78, 0): the fade keeps its brightness."""
    if f <= 0:
        return a
    if f >= 1:
        return b
    g, ig, h = gamma, 1.0 / gamma, 1.0 - f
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


def mix_vivid(a: Color, b: Color, f: float) -> Color:
    """Blend a -> b along the colour wheel (the shorter way round) with saturation and
    brightness eased in between, so the colours between two vivid ones stay vivid:
    blue -> orange passes through magenta and red instead of a dull grey-purple.
    A grey (or white or black) end takes the other end's hue, so a colour fading to
    white or black keeps its own hue on the way."""
    if f <= 0:
        return a
    if f >= 1:
        return b
    ha, sa, va = _hsv_of(a)
    hb, sb, vb = _hsv_of(b)
    if sa < 1e-3 or va < 1e-3:
        ha = hb
    if sb < 1e-3 or vb < 1e-3:
        hb = ha
    dh = (hb - ha + 0.5) % 1.0 - 0.5
    return colorsys.hsv_to_rgb((ha + dh * f) % 1.0, sa + (sb - sa) * f, va + (vb - va) * f)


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
_HASH_MEMO: dict = {}          # the same lattice points / bulb seeds come up every frame
_HASH_MEMO_MAX = 60_000        # about 13 MB at most; cleared (not evicted) when full


def hash01(*ints: int) -> float:
    """Deterministic hash of integers to [0, 1). Memoised: noise and glints ask for the
    same few thousand values frame after frame (the value never depends on the memo)."""
    r = _HASH_MEMO.get(ints)
    if r is not None:
        return r
    r = _hash01(ints)
    if len(_HASH_MEMO) >= _HASH_MEMO_MAX:
        _HASH_MEMO.clear()
    _HASH_MEMO[ints] = r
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
