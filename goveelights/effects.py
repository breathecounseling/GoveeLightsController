"""Effect library. Each effect is a pure function

    fn(t: float, p: Pixel, P: dict) -> Color (float RGB 0..1)

of time in seconds, one pixel (see layout.Pixel) and resolved params. Being
pure, any frame can be rendered for any time: the live loop, the preview and
tests all call the same function.

Add an effect with the @effect decorator; its param list drives the UI.

Positional effects take `axis`:
  strip - along the whole virtual strip (all runs end to end), in bulbs
  run   - along each run separately, in bulbs
  x     - left/right across the unrolled house, in bulb-spacing units
  y     - bottom to top (fills / rising effects on the peak), same units
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from .color import (BLACK, Color, clamp, fbm2, from_light, hash01, hex_to_rgb, hsv, lerp, light_gamma,
                    mix_light, noise2, palette, palette_vivid, scale)
from .layout import Pixel
from .sparkle import STAR_DECAY, envelope
from . import street
from . import bignum


@dataclass
class Param:
    name: str
    kind: str                 # color | colors | number | int | bool | choice | text | route
    default: Any
    label: str = ""
    min: float | None = None
    max: float | None = None
    step: float | None = None
    options: list[str] | None = None
    help: str = ""
    # what the Create screen's Quick changes (Calmer, Livelier, Brighter, Dimmer, More
    # sparkle) scale: "speed", "density" or "level". None: worked out from the name below;
    # "" for none. UI only: rendering never reads it.
    role: str | None = None

    def __post_init__(self):
        if not self.label:
            self.label = COMMON_LABELS.get(self.name, "")
        if self.role is None:
            self.role = param_role(self.name, self.kind, self.label)

    def to_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if v not in (None, "")}
        d.setdefault("label", self.name.replace("_", " ").capitalize())
        return d


class Tone(Param):
    """A colour an effect used to draw built in (a flash's white, a spark's gold edge, an
    ember's glow) made into a setting. Its default is exactly the colour drawn before: when
    the hex default cannot say it exactly (0.7 is not a whole step of 255) `exact` holds the
    precise value, which resolve() hands the effect while the setting is left at its default,
    so frames stay byte-identical. A palette leaves it alone, as it always did."""
    keeps_under_palette = True        # a class attribute: not in to_dict()

    def __init__(self, name: str, default: Any, label: str, help: str = "", kind: str = "color",
                 exact: Any = None, **kw: Any):
        super().__init__(name, kind, default, label, help=help, **kw)   # **kw: any other Param field
        self._exact = exact
        self._match = None
        if exact is not None:
            self._match = (hex_to_rgb(default) if kind == "color" else [hex_to_rgb(c) for c in default])

    def exactly(self, v: Any) -> Any:
        return self._exact if self._match is not None and v == self._match else v

    def to_dict(self) -> dict:
        d = super().to_dict()
        d.pop("_exact", None)
        d.pop("_match", None)
        d["keeps_palette"] = True       # a palette leaves it alone (scene.apply_palette)
        return d
# Plain names for the params many effects share (an effect's own label wins).
COMMON_LABELS = {
    "color": "Colour", "colors": "Colours", "background": "Background colour", "tail_color": "Tail colour",
    "axis": "Which way it runs", "pixels": "Painted bulbs", "image": "Picture", "part": "Show",
    "seed": "Variation", "idle": "Without music", "tempo_mode": "Tempo", "loop_bars": "Loop length (bars)",
    "meter": "Rhythm", "winner": "Who wins",
}


def param_role(name: str, kind: str, label: str = "") -> str:
    """The Quick changes role a param plays, from its name: "speed" (bigger is faster),
    "period" (bigger is slower: seconds per swap or breath), "density" (how many sparkles,
    flakes or drops) or "level" (how bright); "" for none."""
    if kind not in ("number", "int"):
        return ""
    low = label.lower()
    if name in ("speed", "bpm", "fall") or name.endswith("_speed"):
        return "speed"
    if name in ("period", "pace"):
        return "period"
    if name in ("density", "stars", "sparks", "glints", "drop_rate") or (
            name in ("rate", "amount") and any(w in low for w in ("per second", "per minute", "/s"))):
        return "density"
    if name in ("level", "brightness", "intensity", "base_level"):
        return "level"
    return ""


@dataclass
class Effect:
    name: str
    label: str
    fn: Callable[[float, Pixel, dict], Color]
    params: list[Param] = field(default_factory=list)
    description: str = ""
    group: str = ""            # picker group, e.g. "Scenes", "Physics"
    frame: bool = False        # True: fn(t, ctx, P, state) -> whole frame (effects with memory)
    # the blend a layer left on "normal" really uses, from its params (None: normal). For
    # effects that only make sense added or multiplied over the layers below (house_hit).
    normal_blend: Callable[[dict], str] | None = None
    # seconds from the layer's start until it "arrives" (a Path reaching the end of its
    # route), from its resolved params; another layer can start then (scene.Layer life
    # "after"). None: the layer arrives when it has faded in.
    arrival: Callable[[dict], float] | None = None
    # checks a layer's raw settings when a scene is read: ValueError in plain words (the
    # strobe's safety override must be a real true/false). None: nothing beyond resolve().
    check: Callable[[dict], None] | None = None
    # True: the picker's list (/api/effects) leaves its settings out, so the app's first open
    # stays light; the page asks for them (/api/effect?name=) when a layer shows the effect
    lazy: bool = False

    def resolve(self, params: dict | None) -> dict:
        """Merge with defaults, coerce types, convert colours to floats."""
        out: dict[str, Any] = {}
        params = params or {}
        for prm in self.params:
            v = params.get(prm.name, prm.default)
            try:
                if prm.kind == "color":
                    v = hex_to_rgb(v)
                elif prm.kind == "pixels":
                    v = {int(k): hex_to_rgb(c) for k, c in (v or {}).items()}
                elif prm.kind == "colors":
                    v = [hex_to_rgb(c) for c in (v or prm.default)] or [hex_to_rgb(c) for c in prm.default]
                elif prm.kind == "int":
                    v = int(v)
                elif prm.kind == "number":
                    v = float(v)
                elif prm.kind == "bool":
                    v = bool(v)
                elif prm.kind == "choice" and v not in (prm.options or []):
                    v = prm.default
                elif prm.kind == "text":          # free text: always a plain, bounded string
                    v = ("" if v is None else str(v))[:200]
                elif prm.kind == "route":         # parts of the house in order (names), bounded
                    v = [str(x)[:80] for x in (v if isinstance(v, (list, tuple)) else [])
                         if isinstance(x, str) and x][:ROUTE_MAX]
                if isinstance(prm, Tone):
                    v = prm.exactly(v)
            except (TypeError, ValueError, AttributeError):   # AttributeError: a colour sent as null or numbers
                v = self.resolve({})[prm.name] if params else prm.default
            if prm.kind in ("int", "number"):
                if prm.min is not None:
                    v = max(prm.min, v)
                if prm.max is not None:
                    v = min(prm.max, v)
            out[prm.name] = v
        return out

    def to_dict(self) -> dict:
        return {"name": self.name, "label": self.label, "description": self.description,
                "group": self.group, "frame": self.frame, "params": [p.to_dict() for p in self.params]}


EFFECTS: dict[str, Effect] = {}
ROUTE_MAX = 24                 # parts in a "route" param (effects_ext/path.py)


def effect(name: str, label: str, params: list[Param], description: str = "", group: str = ""):
    """Per-pixel effect: fn(t, pixel, P) -> colour. Pure: any frame for any time."""
    def deco(fn):
        EFFECTS[name] = Effect(name, label, fn, params, description, group)
        return fn
    return deco


def frame_effect(name: str, label: str, params: list[Param], description: str = "", group: str = ""):
    """Whole-frame effect with memory: fn(t, ctx, P, state) -> list of colours for every
    pixel of the virtual strip (only ctx.idx, the layer's target pixels, are used).
    `state` is a dict that persists between frames (particles, accumulated snow…);
    ctx has layout, idx, clock, dt (seconds since last frame, already scaled by master
    speed), bpm and a per-scene cache. The first frame has dt == 0."""
    def deco(fn):
        EFFECTS[name] = Effect(name, label, fn, params, description, group, frame=True)
        return fn
    return deco


# ------------------------------------------------------------ helpers
AXES = ["strip", "run", "x", "y"]


def coord(p: Pixel, axis: str) -> tuple[float, float]:
    """Position along an axis and that axis' span, in bulb units."""
    if axis == "run":
        return float(p.ri), float(p.rn)
    if axis == "x":
        return p.sx, p.spanx + 1.0
    if axis == "y":
        return p.sy, p.spany + 1.0
    return float(p.i), float(p.n)


def travel(t: float, P: dict) -> float:
    """Distance moved so far. The engine integrates speed frame by frame into
    P["_travel"], so changing or modulating speed never makes the pattern jump."""
    return P.get("_travel", P.get("speed", 0.0) * t)


def P_center():
    return [Param("center_x", "number", 0.47, "Centre left/right", 0, 1, 0.01),
            Param("center_y", "number", 1.0, "Centre height", 0, 1, 0.01)]


def dist_from_center(p: Pixel, P: dict) -> tuple[float, float, float]:
    """Offset of a bulb from the effect's centre in the street field (street.py): true
    proportions, so a ring is round on the house, and a run that points down (the Accent)
    sits a little further back, so a ring reaches it a moment later."""
    dx = p.sx - P["center_x"] * p.spanx
    dy = p.sy - P["center_y"] * p.spany
    z = street.depth(p) * street.DEPTH
    return dx, dy, math.sqrt(dx * dx + dy * dy + z * z)


def P_axis(default="strip"):
    return Param("axis", "choice", default, options=AXES, help="direction the effect travels / is laid out along")


def P_speed(default=10.0, lo=-60.0, hi=60.0, label="Speed (bulbs/s)"):
    return Param("speed", "number", default, label, lo, hi, 0.5, help="negative reverses direction")


# ------------------------------------------------------------ effects
@effect("solid", "Solid colour", [Param("color", "color", "#ff6a00")])
def solid(t, p, P):
    return P["color"]


@effect("chase", "Chase", [
    Param("colors", "colors", ["#ffffff"], help="lit dots cycle through these"),
    Param("background", "color", "#000000"),
    Param("spacing", "number", 6, "Spacing (bulbs)", 1, 100, 1),
    Param("width", "number", 1, "Dot width (bulbs)", 0.2, 50, 0.1),
    P_speed(8), P_axis(),
], "Evenly spaced dots marching along.")
def chase(t, p, P):
    s, _ = coord(p, P["axis"])
    x = s - travel(t, P)
    sp, w = P["spacing"], P["width"]
    # the bulb covers [x-0.5, x+0.5]; light it by how much of a dot overlaps it, so dots
    # glide smoothly between bulbs instead of hopping (anti-aliasing)
    best, cov = None, 0.0
    for k in (math.floor((x - 0.5) / sp), math.floor((x + 0.5) / sp)):
        a = k * sp
        o = max(0.0, min(x + 0.5, a + w) - max(x - 0.5, a))
        if o > cov:
            best, cov = k, o
    if best is None or cov <= 0:
        return P["background"]
    cols = P["colors"]
    return lerp(P["background"], cols[best % len(cols)], min(1.0, cov / min(1.0, w)))


@effect("comet", "Comet with tail", [
    Param("color", "color", "#ffffff"),
    Param("tail_color", "color", "#3060ff", help="tail fades from head colour to this"),
    Param("background", "color", "#000000"),
    Param("tail", "number", 15, "Tail length (bulbs)", 1, 200, 1),
    Param("count", "int", 1, "Comets", 1, 20, 1),
    Param("gap", "number", 0, "Gap before repeat (bulbs)", 0, 300, 1),
    P_speed(25), P_axis(),
], "A bright head with a fading tail; several comets are spaced evenly.")
def comet(t, p, P):
    s, span = coord(p, P["axis"])
    period = (span + P["gap"]) / P["count"]
    v = P["speed"]
    head = travel(t, P)
    d = ((head - s) if v >= 0 else (s - head)) % period
    lead = period - d                     # how far the head still is from reaching this bulb
    if lead < 1.0 and period > P["tail"] + 1.0:
        # the bulb the head is about to reach brightens as the head glides onto it (the
        # head sits between two bulbs most of the time), so it never pops on bulb by bulb;
        # it ramps in light, as the eye sees it, not in value (which gamma would squash)
        return lerp(P["background"], P["color"], from_light(1.0 - lead))
    # a fast head covers more than a bulb between two frames (20 fps): it is drawn as a
    # short streak over that distance, so it slides instead of hopping 2-3 bulbs a frame
    hl = min(P["tail"] * 0.3, abs(v) * 0.05)
    if d <= hl:
        return P["color"]
    # the tail is measured from the end of that streak, so a bulb leaving the streak
    # carries on from full colour instead of dropping to the tail's brightness
    f = 1.0 - (d - hl) / P["tail"]
    if f <= 0.0:
        return P["background"]
    c = lerp(P["tail_color"], P["color"], f ** 3)
    return lerp(P["background"], c, f * f)


@effect("wipe", "Colour wipe", [
    Param("colors", "colors", ["#ff0000", "#00ff00", "#0000ff"]),
    Param("hold", "number", 1.0, "Hold (s)", 0, 60, 0.5),
    P_speed(20, 0.5, 200), P_axis(),
], "Fills the lights with each colour in turn.")
def wipe(t, p, P):
    s, span = coord(p, P["axis"])
    cols = P["colors"]
    cycle = span + P["hold"] * P["speed"]          # distance per fill, including the hold
    d = abs(travel(t, P))
    k = int(d // cycle)
    filled = d - k * cycle
    cov = min(1.0, max(0.0, filled - s + 0.5))        # soft, gliding edge
    return lerp(cols[(k - 1) % len(cols)], cols[k % len(cols)], cov)


@effect("wave", "Sine wave", [
    Param("color", "color", "#00a0ff"),
    Param("color2", "color", "#000000", "Trough colour"),
    Param("wavelength", "number", 20, "Wavelength (bulbs)", 2, 500, 1),
    Param("sharpness", "number", 1, "Sharpness", 0.2, 8, 0.1, help=">1 makes narrower crests"),
    P_speed(8), P_axis(),
], "A travelling sine wave between two colours.")
def wave(t, p, P):
    s, _ = coord(p, P["axis"])
    ph = (s - travel(t, P)) / P["wavelength"]
    v = 0.5 + 0.5 * math.sin(2 * math.pi * ph)
    return lerp(P["color2"], P["color"], v ** P["sharpness"])


@effect("twinkle", "Twinkle", [
    Param("colors", "colors", ["#ffffff", "#ffd38a"]),
    Param("background", "color", "#000000"),
    Param("density", "number", 0.25, "Density", 0.01, 1, 0.01, help="share of bulbs lit at once"),
    Param("duration", "number", 1.5, "Twinkle length (s)", 0.1, 20, 0.1),
    Param("seed", "int", 1, "Seed", 0, 9999, 1),
    Tone("highlight", "#ffffff", "Highlight colour", "now and then a twinkle peaks towards this colour"),
], "Bulbs fade in and out at random.")
def twinkle(t, p, P):
    dur = P["duration"]
    ph = hash01(p.i, P["seed"], 7) * dur
    k = math.floor((t + ph) / dur)
    if hash01(p.i, k, P["seed"]) >= P["density"]:
        return P["background"]
    f = (t + ph) / dur - k
    # a quick rise and a long fade, the way a real bulb catches the light; smooth at both ends
    env = math.sin(0.5 * math.pi * f / 0.3) ** 2 if f < 0.3 else math.cos(0.5 * math.pi * (f - 0.3) / 0.7) ** 2
    cols = P["colors"]
    c = cols[int(hash01(p.i, k, P["seed"], 3) * len(cols))]
    if hash01(p.i, k, P["seed"], 61) < 0.08:       # now and then one peaks white-hot
        w = 0.6 * env ** 3
        hi = P["highlight"]
        c = (c[0] + (hi[0] - c[0]) * w, c[1] + (hi[1] - c[1]) * w, c[2] + (hi[2] - c[2]) * w)
    return lerp(P["background"], c, env)


_sparkle_memo = threading.local()   # per-thread: engine and thumbnails don't share


@effect("sparkle", "Sparkle", [
    Param("color", "color", "#ffffff"),
    Param("background", "color", "#000000"),
    Param("rate", "number", 6, "Flashes per second", 0.2, 100, 0.2),
    Param("decay", "number", 0.25, "Decay (s)", 0.02, 3, 0.01),
    Param("seed", "int", 3, "Seed", 0, 9999, 1),
    Tone("highlight", "#ffffff", "Highlight colour", "one flash in ten is pushed most of the way to this colour"),
], "Quick random flashes; good as an 'add' layer over another effect.")
def sparkle(t, p, P):
    # time is cut into slots; each slot flashes a few random pixels
    # the slots are shared by every bulb, so work out once per frame which bulb each
    # recent slot lit (O(look + n) per frame rather than O(look * n))
    slot = 1.0 / P["rate"]
    dec = P["decay"]
    look = max(1, int(dec * STAR_DECAY * 4 / slot) + 1)
    key = (t, P["rate"], dec, P["seed"], p.n)
    m = getattr(_sparkle_memo, "m", None)
    if m is None or m[0] != key:
        lit: dict = {}
        k0 = math.floor(t / slot)
        att = min(0.03, dec * 0.3)                   # a flash snaps on, then fades
        for k in range(k0, k0 - look, -1):
            i = int(hash01(k, P["seed"]) * p.n)
            star = hash01(k, P["seed"], 61) < 0.1    # one flash in ten is a white highlight
            v = envelope(t - k * slot, att, dec * STAR_DECAY if star else dec)
            if v > lit.get(i, (0.0, False))[0]:
                lit[i] = (v, star)
        m = (key, lit)
        _sparkle_memo.m = m
    lit = m[1]
    v, star = lit.get(p.i, (0.0, False))
    seq, ri = p.seq, p.ri
    for d in (-2, -1, 1, 2):                         # the flash blooms into its neighbours
        q = ri + d
        if 0 <= q < p.rn:
            nv, ns = lit.get(seq[q], (0.0, False))
            k = (0.5 if abs(d) == 1 else 0.2) if ns else (0.3 if abs(d) == 1 else 0.0)
            if nv * k > v:
                v, star = nv * k, ns
    if v <= 0.0:
        return P["background"]
    c = P["color"]
    if star:
        hi = P["highlight"]
        c = (c[0] + (hi[0] - c[0]) * 0.65, c[1] + (hi[1] - c[1]) * 0.65, c[2] + (hi[2] - c[2]) * 0.65)
    return lerp(P["background"], c, min(1.0, v))


@effect("candy_cane", "Candy-cane stripes", [
    Param("colors", "colors", ["#ff0000", "#ffffff"]),
    Param("width", "number", 3, "Stripe width (bulbs)", 1, 100, 1),
    Param("blend", "number", 0, "Edge softness", 0, 1, 0.05),
    P_speed(2), P_axis(),
    Param("crisp", "bool", False, "Hard edges",
          help="no one-bulb softening at the stripe edges (no pink in-between bulbs); stripes step bulb by bulb"),
], "Moving stripes of repeating colours.")
def candy_cane(t, p, P):
    s, _ = coord(p, P["axis"])
    x = (s - travel(t, P)) / P["width"]
    cols = P["colors"]
    k = math.floor(x)
    f = x - k
    c = cols[k % len(cols)]
    b = min(0.5, max(P["blend"], 0.5 / P["width"]))    # at least one bulb of edge softening, never past the middle
    if P.get("crisp"):
        b = min(0.5, P["blend"])
        if b <= 0:
            return c
    if f > 1 - b:
        return lerp(c, cols[(k + 1) % len(cols)], (f - (1 - b)) / b * 0.5)
    if f < b:
        return lerp(c, cols[(k - 1) % len(cols)], (b - f) / b * 0.5)
    return c


FIRE = [hex_to_rgb(c) for c in ("#000000", "#3a0000", "#a01000", "#ff4000", "#ff9a10", "#ffe070")]


@effect("fire", "Fire", [
    Param("colors", "colors", ["#3a0000", "#a01000", "#ff4000", "#ff9a10", "#ffe070"], help="cold to hot"),
    Param("intensity", "number", 1.0, "Intensity", 0.2, 2, 0.05),
    Param("scale", "number", 4, "Flame size (bulbs)", 0.5, 40, 0.5),
    Param("speed", "number", 1.5, "Flicker speed", 0.1, 10, 0.1),
    Param("rise", "number", 0.0, "Rise", 0, 1, 0.05,
          help="0 = flicker everywhere; >0 cools toward the top of each run (use with axis y on the peak)"),
    Param("seed", "int", 5, "Seed", 0, 9999, 1),
    P_axis(),
], "Flickering flames from smooth noise.")
def fire(t, p, P):
    s, _ = coord(p, P["axis"])
    sc = P["scale"]
    if P["axis"] == "y":
        # flames move upward: sample noise along x, scroll the y lookup with time
        n = fbm2(p.sx / sc, (p.sy - P["speed"] * 4 * t) / sc, 3, P["seed"])
    else:
        n = fbm2(s / sc, t * P["speed"], 3, P["seed"])
    heat = clamp((n - 0.25) * 1.8 * P["intensity"])
    if P["rise"] > 0:
        heat *= clamp(1.0 - p.rny * P["rise"] * 1.2)
    return palette([BLACK, *P["colors"]], heat, cyclic=False)


@effect("breathe", "Breathing", [
    Param("colors", "colors", ["#ff2020"], help="each breath uses the next colour"),
    Param("period", "number", 4, "Breath length (s)", 0.3, 60, 0.1),
    Param("min", "number", 0.05, "Min brightness", 0, 1, 0.01),
], "Whole run fades up and down.")
def breathe(t, p, P):
    per = P["period"]
    k = int(t // per)
    f = 0.5 - 0.5 * math.cos(2 * math.pi * (t / per))
    cols = P["colors"]
    c = cols[k % len(cols)]
    if len(cols) > 1:
        # the next colour takes over in the dim part of the breath (around the bottom),
        # mixed as light: no sudden colour switch, even with a high minimum brightness
        u = t / per - k
        if u > 0.85:
            c = mix_light(c, cols[(k + 1) % len(cols)], (u - 0.85) / 0.3)
        elif u < 0.15:
            c = mix_light(cols[(k - 1) % len(cols)], c, (u + 0.15) / 0.3)
    return scale(c, P["min"] + (1 - P["min"]) * f)


RAINBOW_HEX = ["#ff0000", "#ffff00", "#00ff00", "#00ffff", "#0000ff", "#ff00ff"]
RAINBOW = [hex_to_rgb(c) for c in RAINBOW_HEX]      # rainbow() draws the hue wheel while it is these


@effect("rainbow", "Rainbow", [
    Param("wavelength", "number", 60, "Length of one rainbow (bulbs)", 2, 2000, 1),
    Param("saturation", "number", 1, "Saturation", 0, 1, 0.01),
    P_speed(10), P_axis(),
    Tone("colors", RAINBOW_HEX, "Rainbow colours",
         "the bands in order, round and back to the first; the default is the full rainbow", "colors", RAINBOW),
], "Scrolling rainbow.")
def rainbow(t, p, P):
    s, _ = coord(p, P["axis"])
    cols = P.get("colors", RAINBOW)
    if cols is RAINBOW:                       # the default: the true colour wheel, exactly as always
        return hsv((s - travel(t, P)) / P["wavelength"], P["saturation"], 1.0)
    c = palette_vivid(cols, (s - travel(t, P)) / P["wavelength"])
    sat = P["saturation"]                     # saturation fades the bands towards white, as hsv() does
    return (1 + (c[0] - 1) * sat, 1 + (c[1] - 1) * sat, 1 + (c[2] - 1) * sat)


@effect("gradient", "Gradient drift", [
    Param("colors", "colors", ["#ff3000", "#ff00a0", "#4000ff"]),
    Param("length", "number", 80, "Gradient length (bulbs)", 2, 2000, 1),
    P_speed(2), P_axis(),
    Param("mix", "choice", "vivid", "Colours in between", options=["vivid", "straight"],
          help="vivid: between two rich colours the blend goes round the colour wheel and stays "
               "as rich and bright as the ends (red to blue passes through bright magenta); whites, "
               "pastels and opposite colours blend as light, so nothing new appears. straight: "
               "an even mix, which dims between distant colours"),
], "Smooth blend through colours, slowly drifting.")
def gradient(t, p, P):
    s, _ = coord(p, P["axis"])
    f = (s - travel(t, P)) / P["length"]
    if P.get("mix", "vivid") == "vivid":
        return palette_vivid(P["colors"], f)
    return palette(P["colors"], f)


@effect("alternate", "Alternating colours", [
    Param("colors", "colors", ["#ff0000", "#00c000"]),
    Param("group", "int", 1, "Bulbs per colour", 1, 50, 1),
    Param("period", "number", 2, "Swap every (s)", 0, 60, 0.1, help="0 = never swap"),
    Param("fade", "number", 0.3, "Crossfade (s)", 0, 30, 0.05),
    P_axis(),
], "Groups of bulbs in alternating colours that step or fade along.")
def alternate(t, p, P):
    s, _ = coord(p, P["axis"])
    cols = P["colors"]
    g = int(s // P["group"])
    per = P["period"]
    if per <= 0:
        return cols[g % len(cols)]
    k = int(t // per)
    a = cols[(g + k) % len(cols)]
    fade = min(P["fade"], per)
    into = t - k * per
    if fade > 0 and into > per - fade:
        # mixed as light, so red -> green passes through a bright warm mix, not a dim olive
        return mix_light(a, cols[(g + k + 1) % len(cols)], (into - (per - fade)) / fade)
    return a


@effect("scanner", "Scanner", [
    Param("color", "color", "#ff0000"),
    Param("background", "color", "#000000"),
    Param("width", "number", 6, "Eye width (bulbs)", 1, 60, 0.5),
    P_speed(30, 1, 200), P_axis("run"),
    Param("trail", "number", 0.45, "Afterglow (s)", 0, 3, 0.05,
          help="the bulbs the eye just passed keep glowing and fade over this long; 0 = no trail"),
], "A light bouncing back and forth.")
def scanner(t, p, P):
    s, span = coord(p, P["axis"])
    span = max(1.0, span - 1)
    D = travel(t, P)
    f = (D / span) % 2.0
    pos = (f if f <= 1 else 2 - f) * span
    v = max(0.0, 1 - abs(s - pos) / P["width"])
    v *= v
    tr = P.get("trail", 0.0)
    if tr > 0 and P["speed"] > 0:
        # distance the eye has travelled since its centre last crossed this bulb (it
        # crosses once on the way out and once on the way back), as seconds of afterglow
        per = 2.0 * span
        sc = min(span, max(0.0, s))
        dd = min((D - sc) % per, (D - (per - sc)) % per)
        if D >= sc:                                     # (not before the eye first got here)
            # the glow's LIGHT fades by e every `trail` seconds (as the eye sees
            # it; fading the value would look gone in a third of the time at gamma 2.8)
            g = 0.75 * math.exp(-dd / (P["speed"] * tr * light_gamma()))
            if g > v:
                v = g
    return lerp(P["background"], P["color"], v)


@effect("ripple", "Ripple", [
    Param("colors", "colors", ["#00a0ff", "#000000", "#ffffff", "#000000"]),
    Param("wavelength", "number", 12, "Ring spacing", 2, 100, 0.5),
    Param("sharpness", "number", 0, "Ring sharpness", 0, 8, 0.1, help="0 = smooth colour rings, higher = thin bright rings"),
    P_speed(8, -60, 60, "Speed (outward)"), *P_center(),
    Tone("crest_color", "#ffffff", "Crest colour", "with ring sharpness above 0, the very crest of each ring runs towards this"),
], "Rings spreading out from a point (default: the front gable apex).")
def ripple(t, p, P):
    _, _, d = dist_from_center(p, P)
    f = (d - travel(t, P)) / P["wavelength"]
    c = palette(P["colors"], f)
    if P["sharpness"] > 0:
        crest = (0.5 + 0.5 * math.cos(2 * math.pi * f)) ** P["sharpness"]
        c = scale(c, crest)
        hot = crest ** 6 * 0.3                       # the very crest of each ring runs white-hot
        w = P["crest_color"]
        c = (c[0] + (w[0] - c[0]) * hot, c[1] + (w[1] - c[1]) * hot, c[2] + (w[2] - c[2]) * hot)
    return c


@effect("sweep", "Sweep", [
    Param("colors", "colors", ["#ffffff", "#000000", "#000000"]),
    Param("arms", "int", 1, "Arms", 1, 12, 1),
    P_speed(20, -240, 240, "Speed (turns/min)"), *P_center(),
], "A beam rotating around a point, like a lighthouse.")
def sweep(t, p, P):
    dx, dy, _ = dist_from_center(p, P)
    a = (math.atan2(dy, dx) / (2 * math.pi)) % 1.0
    return palette(P["colors"], a * P["arms"] - travel(t, P) / 60.0)


@effect("plasma", "Plasma", [
    Param("colors", "colors", ["#ff0080", "#ff8000", "#00c0ff", "#8000ff"]),
    Param("scale", "number", 12, "Blob size (bulbs)", 2, 80, 0.5),
    P_speed(3, -20, 20, "Flow"),
    Param("contrast", "number", 0.5, "Dark seams", 0, 1, 0.05,
          help="0 = colour everywhere; higher draws dark seams between the blobs so each stands out"),
], "Swirling colour blobs across the whole house.")
def plasma(t, p, P):
    sc = P["scale"]
    x, y, tr = p.sx / sc, p.sy / sc, travel(t, P) * 0.1     # true proportions: round blobs
    z = street.depth(p) * street.DEPTH / sc                  # the Accent sits a little behind
    v = (math.sin(x + tr) + math.sin(y * 1.3 - tr * 0.7 + z) + math.sin((x + y) * 0.7 + tr * 0.5)
         + math.sin(math.hypot(x - 3, y - 1) - tr * 1.1 + z))
    # the colours wander through the whole palette over a few minutes
    c = palette(P["colors"], v / 6 + 0.5 + t / 240.0)
    k = P["contrast"]
    if k > 0:
        seam = (0.5 + 0.5 * math.cos(v * 2.4)) ** 4
        c = scale(c, 1 - k * seam)
    return c


_surge_memo = threading.local()


def _surge(t: float) -> float:
    """The aurora's flare-ups: 0 most of the time, up to 1 for a minute or so, a few times
    an hour (one value per frame, shared by every bulb)."""
    m = getattr(_surge_memo, "m", None)
    if m is None or m[0] != t:
        m = _surge_memo.m = (t, clamp((noise2(t / 50.0, 3.3, 29) - 0.55) * 3.0))
    return m[1]


def aurora_colors(cols: list) -> list:
    """The aurora's colours low to high: all of them, except a last one that nearly
    repeats the first (a list written to loop round, like the default) is left out."""
    if len(cols) > 2:
        a, z = cols[0], cols[-1]
        if abs(a[0] - z[0]) + abs(a[1] - z[1]) + abs(a[2] - z[2]) < 0.4:
            return cols[:-1]
    return cols


@effect("aurora", "Aurora", [
    Param("colors", "colors", ["#00ff80", "#00a0ff", "#8000ff", "#00ff40"],
          help="low to high: the first colour along the curtain's lower edge, the later ones above "
               "(a last colour that repeats the first is left out)"),
    Param("scale", "number", 15, "Curtain size (bulbs)", 2, 80, 0.5),
    Param("contrast", "number", 1.5, "Contrast", 0.5, 4, 0.1),
    P_speed(4, -20, 20, "Drift"),
], "Slow drifting curtains of colour.")
def aurora(t, p, P):
    sc = P["scale"]
    tr = travel(t, P) * 0.05
    x = p.sx
    h = p.sy / p.spany if p.spany > 0 else 0.5             # 0 at the porch .. 1 at the apex
    # a few times an hour the sky flares: brighter, sharper, faster rays
    surge = _surge(t)
    # curtains: bright folds drifting along the house, fine vertical rays inside them
    fold = fbm2(x / sc + tr, t * 0.04, 3, 11)
    ray = noise2(x / (sc * 0.16) + tr * 2.5, t * (0.3 + 0.5 * surge), 13)
    n = 0.72 * fold + 0.28 * ray
    v = clamp((n - 0.5) * P["contrast"] * (1 + 0.6 * surge) + 0.5 + 0.12 * surge)
    # each curtain is brightest at its rippling lower edge and fades upward
    u = x / sc - tr * 0.7
    edge = 0.275 + 0.11 * math.sin(u * 0.83 + t * 0.07) + 0.065 * math.sin(u * 2.1 - t * 0.11 + 1.3)
    rise = h - edge
    vert = 0.5 + 0.5 * math.exp(-rise * rise * 4.0) if rise > 0 else 0.65 + 0.35 * math.exp(-rise * rise * 30.0)
    cols = P["colors"]
    w = x / sc - tr * 0.5
    tone = clamp(0.75 * h + 0.2 * math.sin(w * 0.37 + t * 0.013) + 0.12 * math.sin(w * 0.9 - t * 0.021 + 2.0)
                 + 0.15 * surge)
    c = palette(aurora_colors(cols), tone, cyclic=False)
    k = min(1.0, v * 1.3) ** 1.6 * vert
    if street.depth(p):                                     # the Accent washes the porch below
        k = 0.15 + 0.7 * k
    return scale(c, k)


@effect("bursts", "Bursts", [
    Param("colors", "colors", ["#ff2020", "#20ff40", "#4060ff", "#ffd020", "#ffffff"]),
    Param("interval", "number", 1.2, "Time between bursts (s)", 0.1, 10, 0.1),
    Param("life", "number", 1.5, "Burst life (s)", 0.2, 6, 0.1),
    Param("burst_speed", "number", 12, "Burst speed (bulbs/s)", 1, 60, 0.5),
    Param("ring", "number", 2.5, "Ring width", 0.5, 10, 0.5),
    Param("seed", "int", 9, "Seed", 0, 9999, 1),
    Tone("flash_color", "#ffffff", "Flash colour", "each burst is born this colour (white-hot) and cools into its own colour"),
], "Fireworks: rings bursting from random spots.")
def bursts(t, p, P):
    iv, life = P["interval"], P["life"]
    k0 = math.floor(t / iv)
    best = BLACK
    z = street.depth(p) * street.DEPTH
    for k in range(k0, k0 - min(8, int(life / iv) + 2), -1):
        age = t - k * iv
        if age < 0 or age > life:
            continue
        cx = hash01(k, P["seed"], 1) * p.spanx
        cy = (0.35 + 0.65 * hash01(k, P["seed"], 2)) * p.spany     # bursts high, in the sky
        dx, dy = p.sx - cx, p.sy - cy                              # true proportions: round rings
        d = math.sqrt(dx * dx + dy * dy + z * z)
        r = age * P["burst_speed"] * (1.0 - 0.35 * age / life)    # the shell slows as it spreads
        fade = (1 - age / life) ** 1.5
        v = max(0.0, 1 - abs(d - r) / P["ring"]) * fade
        flash = math.exp(-d * d / 6.0) * max(0.0, 1 - age / 0.18) if age < 0.18 else 0.0
        if v <= 0 and flash <= 0:
            continue
        if age > life * 0.55 and v > 0:                  # the dying ring crackles
            v *= 0.25 + 0.75 * (hash01(p.i, k, int(t * 12), P["seed"]) < 0.45)
        cols = P["colors"]
        c = cols[int(hash01(k, P["seed"], 3) * len(cols))]
        w = max(0.0, 1 - age / (life * 0.3)) * 0.8       # born white-hot, cooling into its colour
        fl = P["flash_color"]
        c = (c[0] + (fl[0] - c[0]) * w, c[1] + (fl[1] - c[1]) * w, c[2] + (fl[2] - c[2]) * w)
        c = (min(1.0, c[0] * v + flash * fl[0]), min(1.0, c[1] * v + flash * fl[1]),
             min(1.0, c[2] * v + flash * fl[2]))
        best = (max(best[0], c[0]), max(best[1], c[1]), max(best[2], c[2]))
    return best


# ------------------------------------------------------------ sparkle family
from .sparkle import SWELL_MAX, glint, glint_star, glint_star_bloom, swell, wobble  # noqa: E402


def P_glint(density=0.5, attack=0.03, decay=0.25):
    return [Param("density", "number", density, "Glints per bulb per second", 0.01, 6, 0.01),
            Param("attack", "number", attack, "Flash attack (s)", 0.005, 0.5, 0.005),
            Param("decay", "number", decay, "Flash decay (s)", 0.02, 2, 0.01),
            Param("bloom", "number", 0.35, "Bloom into neighbours", 0, 1, 0.05)]


def glint_color(base: Color, spark: Color, whiteness: float, g: float) -> Color:
    """A glint is hot (sparkle colour) at its peak and cools to the base colour."""
    m = max(base) or 1.0
    full = (base[0] / m, base[1] / m, base[2] / m)          # base hue at full brightness
    hot = lerp(full, spark, whiteness * g)
    return (hot[0] * g, hot[1] * g, hot[2] * g)


@effect("glitter", "Glitter", [
    Param("colors", "colors", ["#ffb030", "#ff6a10", "#ffd890"], help="the fabric under the glitter"),
    Param("sparkle", "color", "#ffffff", "Sparkle colour"),
    Param("whiteness", "number", 0.8, "Hot white core", 0, 1, 0.05),
    Param("level", "number", 0.22, "Base brightness", 0, 1, 0.01),
    Param("shimmer", "number", 0.5, "Base shimmer", 0, 1, 0.05),
    *P_glint(0.6, 0.02, 0.22),
    Param("length", "number", 60, "Colour spread (bulbs)", 2, 500, 1),
    P_speed(2, -30, 30, "Colour drift"),
    Param("seed", "int", 4, "Seed", 0, 9999, 1),
], "Professional glitter: a shimmering base with hot flashes that cool into its colour.")
def glitter(t, p, P):
    s = float(p.i)
    base = palette(P["colors"], (s - travel(t, P)) / P["length"])
    z = street.depth(p)
    sw = swell(p.sx, t, P["seed"])               # slow swells of sparkle drift across the house
    sh = P["shimmer"]
    w = 1 - sh + sh * wobble(p.i, t, 0.7, P["seed"]) if sh else 1.0    # no shimmer: skip the noise
    # bulbs pointing down (the Accent) wash the porch: fewer, softer, longer glints
    g, star = glint_star_bloom(p, t, P["density"] * SWELL_MAX * (1 - 0.3 * z), P["attack"],
                               P["decay"] * (1 + 0.6 * z), P["seed"], P["bloom"], sw / SWELL_MAX)
    b = scale(base, P["level"] * w * (0.8 + 0.2 * sw))
    hot = glint_color(base, highlight(P["sparkle"]) if star else P["sparkle"],
                      1.0 if star else P["whiteness"], g)
    return (b[0] + hot[0], b[1] + hot[1], b[2] + hot[2])


def highlight(spark: Color) -> Color:
    """A highlight's colour: the sparkle colour pushed most of the way to white."""
    return (spark[0] + (1 - spark[0]) * 0.7, spark[1] + (1 - spark[1]) * 0.7, spark[2] + (1 - spark[2]) * 0.7)


@effect("shimmer", "Shimmer", [
    Param("colors", "colors", ["#d8e8ff", "#7fb0ff", "#ffffff"]),
    Param("level", "number", 0.3, "Base brightness", 0, 1, 0.01),
    Param("width", "number", 8, "Sheen width (bulbs)", 1, 60, 0.5),
    Param("spacing", "number", 70, "Sheen spacing (bulbs)", 10, 400, 1),
    Param("flicker", "number", 0.6, "Flicker depth", 0, 1, 0.05),
    Param("flicker_rate", "number", 6, "Flicker speed", 0.5, 30, 0.5),
    Param("density", "number", 3, "Glints inside the sheen /s", 0, 12, 0.1),
    Param("decay", "number", 0.15, "Glint decay (s)", 0.02, 1, 0.01),
    P_speed(18), P_axis(),
    Param("seed", "int", 8, "Seed", 0, 9999, 1),
    Tone("glint", "#ffffff", "Glint colour", "the quick glints inside each sheen"),
], "Bands of light sweep across like light catching sequins, flickering and glinting inside.")
def shimmer(t, p, P):
    s, _ = coord(p, P["axis"])
    sp = P["spacing"]
    xb = (s - travel(t, P)) / sp
    band = math.floor(xb)
    x = xb - band
    u = (x - 0.5) * sp / P["width"]
    # no two passes alike: each sheen has its own strength, and about one in five is a
    # bright, broad pass, so a long shimmer keeps changing
    big = hash01(band, P["seed"], 8) < 0.2
    if big:
        u *= 0.75
    sheen = math.exp(-u * u * 2.5) * (1.0 if big else 0.62 + 0.3 * hash01(band, P["seed"], 7))
    fl = 1 - P["flicker"] + P["flicker"] * wobble(p.i, t, P["flicker_rate"], P["seed"])
    base = palette(P["colors"], p.i / 37.0)
    v = P["level"] + (1 - P["level"]) * sheen * fl
    g = glint_star(p.i, t, P["density"] * sheen, 0.01, P["decay"], P["seed"])[0] if sheen > 0.05 else 0.0
    c = scale(base, v)
    gl = P["glint"]
    return (c[0] + g * gl[0], c[1] + g * gl[1], c[2] + g * gl[2])


@effect("sequins", "Sequins", [
    Param("colors", "colors", ["#ffd000", "#ff0060"], help="the two sides of each sequin"),
    Param("spacing", "number", 90, "Brush stroke spacing (bulbs)", 10, 500, 1),
    Param("ragged", "number", 6, "Ragged edge (bulbs)", 0, 40, 0.5),
    Param("flash", "number", 0.9, "Flip flash", 0, 1, 0.05),
    Param("decay", "number", 0.3, "Flash decay (s)", 0.03, 2, 0.01),
    Param("level", "number", 0.55, "Resting brightness", 0.05, 1, 0.01),
    P_speed(12, -60, 60, "Brush speed"), P_axis(),
    Param("seed", "int", 2, "Seed", 0, 9999, 1),
    Tone("flash_color", "#ffffff", "Flash colour", "each sequin flashes towards this as it flips"),
], "A brush sweeps along flipping sequins between two colours, each catching the light as it turns.")
def sequins(t, p, P):
    s, _ = coord(p, P["axis"])
    s += (hash01(p.i, P["seed"]) - 0.5) * 2 * P["ragged"]
    d = travel(t, P) - s
    n = math.floor(d / P["spacing"])
    cols = P["colors"]
    c = cols[n % len(cols)]
    v = P["speed"]
    age = ((d - n * P["spacing"]) / abs(v)) if v else 99.0
    g = envelope(age, 0.02, P["decay"]) * P["flash"]
    base = scale(c, P["level"])
    hot = glint_color(c, P["flash_color"], 0.7, g)
    return (base[0] + hot[0], base[1] + hot[1], base[2] + hot[2])


@effect("fizz", "Champagne fizz", [
    Param("colors", "colors", ["#ffcf70", "#fff2c8"]),
    Param("level", "number", 0.12, "Glow", 0, 1, 0.01),
    Param("rise", "number", 3.0, "Rise speed (units/s)", 0.3, 20, 0.1),
    Param("columns", "number", 1.2, "Bubble column width", 0.3, 6, 0.1),
    Param("density", "number", 0.8, "Bubbles per column /s", 0.05, 6, 0.05),
    Param("decay", "number", 0.12, "Bubble size (s)", 0.02, 1, 0.01),
    Param("seed", "int", 6, "Seed", 0, 9999, 1),
], "Bubbles rising up the zigzag (and twinkling along flat runs) like champagne.")
def fizz(t, p, P):
    col = int(p.sx / P["columns"])
    tt = t - p.sy / P["rise"]                    # the same bubble reaches higher rows later
    g, key = glint(col * 131 + sum(map(ord, p.run)) % 97, tt, P["density"], 0.02, P["decay"], P["seed"], 1)
    cols = P["colors"]
    c = cols[key % len(cols)] if cols else (1.0, 0.8, 0.4)
    base = scale(cols[0], P["level"] * (0.7 + 0.3 * wobble(p.i, t, 0.5, P["seed"])))
    return (base[0] + c[0] * g, base[1] + c[1] * g, base[2] + c[2] * g)


@effect("fireflies", "Fireflies", [
    Param("colors", "colors", ["#c8ff40", "#ffd040"]),
    Param("density", "number", 0.06, "Fireflies per bulb /s", 0.005, 1, 0.005),
    Param("life", "number", 2.2, "Glow length (s)", 0.3, 8, 0.1),
    Param("drift", "number", 2.0, "Drift (bulbs)", 0, 8, 0.5),
    Param("snap", "number", 0.0, "Snap on", 0, 1, 0.05,
          help="0 = fade in as slowly as out; 1 = flash on almost at once, then fade slowly"),
    Param("seed", "int", 12, "Seed", 0, 9999, 1),
], "Soft glowing points that fade in, drift a little and fade out.")
def fireflies(t, p, P):
    best = BLACK
    reach = int(P["drift"]) + 1
    for q in range(p.ri - reach, p.ri + reach + 1):
        if q < 0 or q > p.rn - 1:
            continue                                     # stay inside this run
        j = p.seq[q]                                     # its bulb (the Tip carries on from the Peak)
        vj = p.i + (q - p.ri)                            # where it sits along the run, in strip units
        L = P["life"] * 1.3
        k = math.floor((t + hash01(j, P["seed"], 1) * L) / L)
        if hash01(j, k, P["seed"]) >= min(1.0, P["density"] * L):
            continue
        age = (t + hash01(j, P["seed"], 1) * L) - k * L
        f = age / P["life"]
        if f > 1:
            continue
        pk = 0.5 - 0.42 * P["snap"]                       # when the glow peaks (0.5: symmetric)
        env = (math.sin(0.5 * math.pi * f / pk) if f < pk
               else math.sin(0.5 * math.pi * (1.0 - f) / (1.0 - pk))) ** 2
        center = vj + (hash01(j, k, P["seed"], 2) - 0.5) * 2 * P["drift"] * f
        v = env * max(0.0, 1 - abs(p.i - center))
        if v > 0:
            cols = P["colors"]
            c = scale(cols[int(hash01(j, k, 3) * len(cols))], v)
            best = (max(best[0], c[0]), max(best[1], c[1]), max(best[2], c[2]))
    return best


@effect("off", "Off (black)", [])
def off(t, p, P):
    return BLACK


# ------------------------------------------------------------ paint, pictures, countdown
import time as _time  # noqa: E402

from .pictures import PICTURE_COLORS, PICTURES, sample as pic_sample, text_bitmap  # noqa: E402


@effect("paint", "Paint", [
    Param("pixels", "pixels", {}, help="painted bulbs: {virtual index: colour}"),
    Param("background", "color", "#000000"),
], "Your own finger painting.")
def paint(t, p, P):
    c = P["pixels"].get(p.i)
    return c if c is not None else P["background"]


def _lubdub(u: float) -> float:
    """A heartbeat over one period (0..1): a strong beat, a softer one just after, rest."""
    a = math.exp(-((u - 0.06) / 0.05) ** 2)
    b = 0.7 * math.exp(-((u - 0.26) / 0.06) ** 2)
    return max(a, b)


@frame_effect("picture", "Picture", [
    Param("image", "choice", "tree", options=list(PICTURES)),
    Param("colors", "colors", [], help="leave empty for the picture's own colours"),
    Param("background", "color", "#000000", help="the bulbs round the picture; dark reads best"),
    Param("width", "number", 1.0, "Width", 0.4, 1.5, 0.05,
          help="off the zigzag only: on the Peak the picture is drawn bulb for bulb"),
    Param("pulse", "number", 0.0, "Pulse", 0, 1, 0.05),
    Param("period", "number", 2.0, "Pulse speed (s)", 0.3, 10, 0.1),
    Param("beat", "number", 0.0, "Heartbeat", 0, 1, 0.05,
          help="the picture beats, lub-dub, once per pulse period: it flares and a glow swells round it"),
], "A small picture (tree, star, heart, pumpkin…) drawn bulb for bulb on the Peak's honeycomb "
   "(rows offset by half a bulb), with the Tip when it is hung. Target the Peak.")
def picture(t, ctx, P, st):
    from .effects_ext import hexcanvas as hx         # lazy: effects_ext imports this module
    from .pictures import HEX_PICTURES
    L, px = ctx.layout, ctx.layout.pixels
    frame = [BLACK] * len(px)
    idx = [i for i in ctx.idx if 0 <= i < len(px)]
    cols = P["colors"] or [hex_to_rgb(h) for h in PICTURE_COLORS.get(P["image"], ["#ffffff"])]
    bg = P["background"]
    pv = 1 - P["pulse"] * (0.5 - 0.5 * math.cos(2 * math.pi * t / P["period"])) if P["pulse"] > 0 else 1.0
    beat = _lubdub((t / P["period"]) % 1.0) * P["beat"] if P["beat"] > 0 else 0.0
    hc = hx.get(L, idx) if idx else None
    if hc is None:                                    # no zigzag: the square bitmap, stretched
        w = P["width"] * (1.0 - 0.3 * P["beat"] + 0.3 * beat)
        for i in idx:
            ch = pic_sample(PICTURES[P["image"]], px[i].rnx, px[i].rny, w)
            frame[i] = bg if ch == "." else scale(cols[(int(ch) - 1) % len(cols)], pv)
        return frame
    key = ("hexpic", P["image"], id(hc))
    sp = st.get(key)
    if sp is None:
        pic = HEX_PICTURES[P["image"]]
        sp = st[key] = hx.Sprite(pic["tip"] if hc.has_tip and "tip" in pic else pic["peak"],
                                 {ch: ch for ch in "1234"})
        st[key + ("cells",)] = hc.sprite_cells(sp, 0, 0.0)
    for i in idx:
        frame[i] = bg
    lit = set()
    v = pv * ((1 - 0.2 * P["beat"]) + 0.2 * beat if P["beat"] > 0 else 1.0)
    for c, ch in st[key + ("cells",)]:
        if ch == "." or c.i is None or c.i not in hc.allowed:
            continue
        lit.add(c.key)
        frame[c.i] = scale(cols[(int(ch) - 1) % len(cols)], v)
    if beat > 0.02:                                   # the glow round it swells on each beat
        c0 = cols[0]
        g = (bg[0] + (c0[0] - bg[0]) * 0.45 * beat, bg[1] + (c0[1] - bg[1]) * 0.45 * beat,
             bg[2] + (c0[2] - bg[2]) * 0.45 * beat)
        for c, ch in st[key + ("cells",)]:
            if c.key in lit:
                for n in hc.neighbours(c):
                    if n.key not in lit and n.i is not None and n.i in hc.allowed:
                        frame[n.i] = g
    return frame


@frame_effect("countdown", "Countdown", [
    Param("target", "number", 0, "Target time (unix seconds; 0 = demo loop)"),
    Param("colors", "colors", ["#ffffff", "#ffd000", "#ff2050"], help="digits, eaves fill, final flash"),
    Param("seconds", "int", 10, "Count the last (s)", 3, 99, 1),
    Param("part", "choice", "digits", options=["digits", "fill"],
          help="digits: big numbers (target the Peak); fill: a bar that fills up (target the eaves)"),
], "Counts down to a moment: big digits on the zigzag while the eaves fill up, then a flash at zero.")
def countdown(t, ctx, P, st):
    L, idx = ctx.layout, ctx.idx
    px = L.pixels
    frame = [BLACK] * len(px)
    tgt = P["target"]
    remaining = (tgt - _time.time()) if tgt else (P["seconds"] - (t % (P["seconds"] + 2)))
    cols = P["colors"] or ["#ffffff"]
    if remaining <= 0:                              # the moment: white flash fading over 2 s
        c = scale(cols[-1], max(0.0, 1 + remaining / 2.0))
        for i in idx:
            frame[i] = c
        return frame
    if P["part"] == "digits":
        n = int(math.ceil(remaining))
        if n > P["seconds"]:
            c = scale(cols[0], 0.08)
            for i in idx:
                frame[i] = c
            return frame
        # each number lands at full brightness and settles a little as its second passes
        frac = remaining - math.floor(remaining) or 1.0
        c = scale(cols[0], 0.8 + 0.2 * frac ** 2)
        for i in bignum.cells(L, idx, str(n)):
            frame[i] = c
        tick = cols[1 % len(cols)]                  # with the Tip: its apex ticks each second
        for i in bignum.crown(L, idx):
            frame[i] = scale(tick, 0.15 + 0.85 * frac ** 3)
        return frame
    fill = 1 - min(1.0, remaining / max(1, P["seconds"]))
    on, off = cols[1 % len(cols)], scale(cols[1 % len(cols)], 0.05)
    for i in idx:
        frame[i] = on if px[i].ru <= fill else off
    return frame


@frame_effect("digits", "Number", [
    Param("value", "int", 24, "Number", 0, 99, 1),
    Param("colors", "colors", ["#ffffff"], help="the number; a second colour for the star on the Tip"),
    Param("pulse", "number", 0.3, "Pulse", 0, 1, 0.05),
], "A number on the zigzag (e.g. days to go). Target the Peak.")
def digits(t, ctx, P, st):
    L, idx = ctx.layout, ctx.idx
    frame = [BLACK] * len(L.pixels)
    cols = P["colors"] or ["#ffffff"]
    v = 1 - P["pulse"] * (0.5 - 0.5 * math.cos(2 * math.pi * t / 1.5))
    c = scale(cols[0], v)
    for i in bignum.cells(L, idx, str(int(P["value"]))):
        frame[i] = c
    for i in bignum.crown(L, idx):                  # with the Tip: a little star on the apex
        frame[i] = scale(cols[1 % len(cols)], 0.55 + 0.45 * v)
    return frame


# ------------------------------------------------------------ weather overlays
SNOW_COL = 0.7          # flake column width (house units): one bulb per zigzag row
SNOW_REACH = 0.55       # a flake lights the bulbs within this height of it (house units)
RAIN_FALL = 9.0         # rain falls this fast (house units/s): 0.45 a frame at 20 fps
RAIN_TAIL = 1.6         # the streak of light above a drop (house units)


@effect("snowfall", "Snowfall", [
    Param("color", "color", "#ffffff"),
    Param("density", "number", 0.6, "Flakes", 0.05, 3, 0.05),
    Param("fall", "number", 1.2, "Fall speed", 0.2, 6, 0.1),
    Param("seed", "int", 14, "Seed", 0, 9999, 1),
], "Snowflakes drifting down the zigzag and settling as twinkles along the eaves.")
def snowfall(t, p, P):
    # each column of the house (as wide as one bulb of the zigzag) has flakes falling down
    # it from above the roof at `fall` units/s; a flake lights the bulbs it is passing,
    # shared between two rows when it is between them (mixed as light, so it glides down
    # the zigzag at an even brightness instead of blinking row by row), and on a flat run
    # it shows as a soft twinkle as it passes
    fall = P["fall"]
    col = math.floor(p.sx / SNOW_COL)
    rate = P["density"] * 0.18 * SNOW_COL / 1.3         # flakes per column per second
    T = min(0.5, 0.9 / rate)                             # slot: at most one flake each
    pk = rate * T
    top = p.spany + 1.0
    tc = t - (top - p.sy) / fall                         # birth time of a flake here now
    w = SNOW_REACH / fall
    seed = P["seed"]
    best = 0.0
    for k in range(math.floor((tc - w) / T), math.floor((tc + w) / T) + 1):
        if hash01(col, k, seed, 977) >= pk:
            continue
        born = (k + hash01(col, k, seed, 13)) * T
        e = 1.0 - abs(t - born - (top - p.sy) / fall) * fall / SNOW_REACH
        if e > best:
            best = e
    if best <= 0.0:
        return BLACK
    return scale(P["color"], from_light(best))


@effect("rain", "Rain", [
    Param("color", "color", "#4080ff"),
    Param("density", "number", 1.5, "Drops", 0.1, 6, 0.1),
    Param("seed", "int", 15, "Seed", 0, 9999, 1),
], "Quick blue drops streaking down, each with a short trail of light.")
def rain(t, p, P):
    # drops fall down one-bulb columns at RAIN_FALL units/s, each a bright head with a
    # short streak fading above it, so the eye reads them as falling, not blinking
    col = math.floor(p.sx / SNOW_COL)
    rate = P["density"] * 0.2                            # drops per column per second
    T = min(0.4, 0.9 / rate)
    pk = rate * T
    top = p.spany + 1.0
    tc = t - (top - p.sy) / RAIN_FALL                    # birth time of a drop whose head is here
    lo = tc - SNOW_REACH / RAIN_FALL
    hi = tc + (SNOW_REACH + RAIN_TAIL) / RAIN_FALL       # a drop already below still trails here
    seed = P["seed"]
    best = 0.0
    for k in range(math.floor(lo / T), math.floor(hi / T) + 1):
        if hash01(col, k, seed, 641) >= pk:
            continue
        born = (k + hash01(col, k, seed, 7)) * T
        below = (t - born) * RAIN_FALL - (top - p.sy)     # how far the head is below this bulb
        if below < 0:
            e = 1.0 + below / SNOW_REACH                     # head arriving
        else:
            e = max(1.0 - below / SNOW_REACH, 0.6 * math.exp(-below / (RAIN_TAIL * 0.45)))
        if e > best:
            best = e
    if best <= 0.0:
        return BLACK
    return scale(P["color"], from_light(min(1.0, best)))


LIGHTNING_LEN = 1.2            # longest strike, flickers and afterglow included (s)
LIGHTNING_HOLD = 0.05          # each flicker holds its peak this long: one 20 fps frame always shows it


def _strike(k: int, seed: int) -> tuple:
    """Strike k: (start offset 0..1 of its slot, centre 0..1 across the house, half-width,
    [(time, light 0..1)] of its flickers). Two to four flickers, the strongest not always first."""
    n = 2 + int(hash01(k, seed, 3) * 3)
    at, flick = 0.0, []
    for j in range(n):
        amp = 0.2 + 0.8 * hash01(k, seed, 10 + j)
        flick.append((at, 1.0 if j == int(hash01(k, seed, 4) * n) else amp))
        at += 0.08 + 0.16 * hash01(k, seed, 20 + j)
    return (hash01(k, seed) * 0.6, hash01(k, seed, 1), 0.12 + 0.22 * hash01(k, seed, 2), flick)


@effect("lightning", "Lightning", [
    Param("color", "color", "#e0e8ff"),
    Param("interval", "number", 8, "Average gap (s)", 1, 60, 0.5),
    Param("seed", "int", 16, "Seed", 0, 9999, 1),
    Tone("bolt_color", "#ffffff", "Bolt colour", "the white-hot bolt itself; the glow round it keeps the colour above"),
], "Rare, sudden multi-flicker flashes across part of the house, like a storm.")
def lightning(t, p, P):
    # one strike per `interval` slot, at a random moment in it; it lights a stretch of the
    # house left to right (the same stretch on every run, as a real flash lights the whole
    # wall at once): brightest along the bolt, a cooler sheet glow fading out either side.
    # Worked out in light (what the eye sees), then turned into the effect's value.
    iv, seed = P["interval"], P["seed"]
    k = math.floor(t / iv)
    v = 0.0
    for kk in (k, k - 1):                     # a strike late in a short slot runs into the next
        off, centre, half, flick = _strike(kk, seed)
        age = t - (kk * iv + off * iv)
        if age < 0 or age > LIGHTNING_LEN:
            continue
        e = 0.0
        for at, amp in flick:
            a = age - at
            if a >= 0:
                # held for a frame, so every flicker shows at its own strength whatever
                # the frame timing, then a quick fade
                e = max(e, amp if a < LIGHTNING_HOLD else amp * math.exp(-(a - LIGHTNING_HOLD) / 0.05))
        e = max(e, 0.02 * math.exp(-age / 0.4))           # the sky stays faintly lit a moment
        dx = (p.nx - centre) / half
        w = math.exp(-dx * dx * 1.6)
        v = max(v, e * (0.004 + 0.996 * w))
    if v <= 1e-5:
        return BLACK
    v = from_light(v)
    c = P["color"]
    # the bolt is white-hot; the sheet glow round it keeps the colour, a little deeper
    return lerp(scale(c, v * 0.8), scale(P.get("bolt_color", (1.0, 1.0, 1.0)), v), min(1.0, v * v))


# ------------------------------------------------------------ camera mapping code
MAP_ON, MAP_OFF, MAP_SLOT, MAP_BITS = 1.0, 1.0, 0.5, 11     # 10-bit id (up to 1024 bulbs) + parity


def map_cycle() -> float:
    return MAP_ON + MAP_OFF + MAP_BITS * 2 * MAP_SLOT + 0.5


@effect("mapcode", "Mapping code", [Param("level", "number", 0.35, "Brightness", 0.05, 1, 0.05)],
        "Each bulb blinks its own binary ID for camera mapping.")
def mapcode(t, p, P):
    """Cycle: all on, all off, then for each bit b: bulbs with bit b set, then the inverse."""
    on = (P["level"],) * 3
    x = t % map_cycle()
    if x < MAP_ON:
        return on
    x -= MAP_ON
    if x < MAP_OFF:
        return BLACK
    x -= MAP_OFF
    slot = int(x // MAP_SLOT)
    if slot >= MAP_BITS * 2:
        return BLACK
    b, inverse = divmod(slot, 2)
    code = p.i | ((bin(p.i).count("1") & 1) << (MAP_BITS - 1))     # id bits + parity bit
    bit = (code >> b) & 1
    return on if bit ^ inverse else BLACK


# ------------------------------------------------------------ what you'll see
# Plain-language descriptions shown in the app's pickers (they override the short
# ones above). Written as "what it looks like on the house".
LOOKS = {
    "solid": "Every bulb the same colour, holding still.",
    "chase": "Evenly spaced dots marching along the lights, like a theatre marquee.",
    "comet": "A bright head racing along with a tail that fades behind it. Several comets space themselves out.",
    "scanner": "A single glowing eye sliding back and forth along each run, like a car's scanner light, leaving a fading afterglow.",
    "wipe": "Colour paints itself along the lights from one end, then the next colour paints over it.",
    "wave": "Soft bands of light and dark rolling along, like ripples on water seen from the side.",
    "candy_cane": "Crisp repeating stripes (red/white by default) sliding slowly along.",
    "alternate": "Bulbs alternate colours in groups; every few seconds the colours swap places, with a fade.",
    "gradient": "A smooth blend through the palette, stretched along the house and drifting slowly; the colours in between stay rich.",
    "rainbow": "The full rainbow laid along the lights and scrolling.",
    "ripple": "Rings spreading outward from a point (the front gable's apex by default), like a stone dropped in a pond. The rings are round on the house and reach the porch a moment after the eaves.",
    "sweep": "A beam rotating around a point like a lighthouse or radar, so its light swings across the gable and eaves.",
    "plasma": "Big soft blobs of colour that swirl and merge, like a lava lamp spread over the house. Dark seams keep each blob distinct; the colours wander through the palette over a few minutes.",
    "aurora": "Curtains of light drifting along the house, brightest at their rippling lower edge, with fine rays inside; the first colour sits low, the later ones high, and now and then the sky flares up.",
    "bursts": "Fireworks: a white flash, then a ring of colour spreads, slows, cools from white into its colour and crackles out.",
    "twinkle": "Random bulbs light up quickly and fade slowly, like stars; now and then one peaks white.",
    "sparkle": "Quick sharp flashes on random bulbs that bloom into their neighbours; one in ten is a white highlight. Best on top of another layer.",
    "fire": "Flickering orange flames. With axis 'y' on the peak, the flames rise up the zigzag.",
    "breathe": "The whole layer slowly fades up and down, like breathing.",
    "glitter": "A dim shimmering base with hot flashes that cool into the colour, like glitter catching light. Most flashes are small; a few blaze white and linger, and swells of sparkle drift across the house.",
    "shimmer": "Bright bands sweep across while bulbs inside them flicker and glint, like light passing over sequins.",
    "sequins": "A brush sweeps along flipping every bulb between two colours, each one flashing as it turns.",
    "fizz": "Tiny bright bubbles rising up the zigzag like champagne, twinkling along the flat eaves.",
    "fireflies": "Soft warm points that glow up, drift a bulb or two, and fade away.",
    "off": "Nothing: a dark layer. Useful as a mask or to blank part of the house.",
    "paint": "Exactly what you painted with your finger in paint mode.",
    "picture": "A little picture (tree, star, snowflake, heart, pumpkin, present, smile) drawn on the zigzag. Set 'Where' to the Peak.",
    "countdown": "Big digits counting down on the zigzag while the eaves fill up, then a bright flash at zero.",
    "digits": "A number shown on the zigzag, gently pulsing (used for 'days to go').",
    "snowfall": "Single white snowflakes gliding down the zigzag row by row, and twinkling along the eaves as they pass.",
    "rain": "Fast blue raindrops streaking down the zigzag, each with a short trail of light above it.",
    "lightning": "Every few seconds a strike: two to four sudden flickers light one stretch of the house, every run at once, white along the bolt and fading to the sides.",
    "mapcode": "Each bulb blinks its own ID code (used by camera mapping).",
}
for _n, _d in LOOKS.items():
    if _n in EFFECTS:
        EFFECTS[_n].description = _d


# ------------------------------------------------------------ picker groups
# The effect picker's order: the calm, everyday looks first, the big whole-house scenes last
# (they are also on Play as ready-made presets). "Utility" is never shown in the picker.
# Every effect's group must be listed here (tests/test_effect_blurbs.py).
GROUP_ORDER = ["Ambient", "Along the lights", "Sparkle & glitter", "Texture & time", "Weather",
               "Across the house (2D)", "Physics", "Music", "Text, pictures & numbers", "Scenes", "Utility"]
_GROUPS = {
    "Sparkle & glitter": ["glitter", "shimmer", "sequins", "fizz", "fireflies", "twinkle", "sparkle"],
    "Along the lights": ["solid", "chase", "comet", "scanner", "wipe", "wave", "candy_cane", "alternate",
                         "gradient", "rainbow"],
    "Across the house (2D)": ["ripple", "sweep", "plasma", "aurora", "bursts"],
    "Text, pictures & numbers": ["picture", "digits", "countdown", "paint"],
    "Weather": ["snowfall", "rain", "lightning"],
    "Texture & time": ["fire", "breathe"],
    "Utility": ["off", "mapcode"],
}
for _g, _names in _GROUPS.items():
    for _n in _names:
        if _n in EFFECTS and not EFFECTS[_n].group:
            EFFECTS[_n].group = _g
