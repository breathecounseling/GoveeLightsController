"""Scenes: a stack of layers. Each layer is a small rack:

    generator (effect)  ->  FX chain  ->  blend into the layers below

Preset JSON (all fields except "effect" optional; v1 presets still load):
{
  "name": "Comets with trails", "brightness": 1.0, "tags": ["Holiday"], "favorite": false,
  "layers": [
    {"effect": "comet", "params": {"speed": 25},
     "mod": {"speed": {"shape": "sine", "rate": 0.1, "depth": 0.4}},       # LFOs on params
     "palette": "Icy",                                                      # restyles colour params
     "fx": [{"type": "trails", "params": {"length": 0.8}, "mod": {}, "enabled": true}],
     "blend": "add", "opacity": 1.0, "target": "all" | "<run or zone>" | [...], "enabled": true,
     "life": {"start_s": 4, "fade_in_s": 10, "hold_s": 20, "fade_out_s": 3}}   # optional: see below
  ],
  "length_s": 40                                                            # optional: see below
}

Time (all optional; a scene without them plays exactly as before):
  The scene has a timeline that starts when it starts playing (seconds, real time: the
  master speed doesn't stretch it). "length_s" makes it loop: back to 0 every length_s.
  A layer's "life" makes it come and go on that timeline: dark until start_s, then its
  strength rises over fade_in_s, stays for hold_s (missing: for good), then falls over
  fade_out_s. "after": k (another layer's place in "layers") counts start_s from the
  moment layer k arrives: a Path layer reaching the end of its route
  (effects_ext/path.py), any other layer being fully faded in. The envelope scales the
  layer's opacity; a layer that is fully dark is not drawn at all (its motion keeps time).
  "mod" may hold "_opacity": the layer's opacity moves like any setting (an LFO, or the
  music: loudness, bass, beat, kick…).

Blend modes (layer colour c over what is below, b; opacity o):
  normal    b + (c - b) * o          add       b + c * o
  multiply  b * lerp(1, c, o)        screen    1 - (1 - b)(1 - c*o)
  lighten   max(b, c*o)              mask      b * lerp(1, luminance(c), o)

Rendering is stateful (speed is integrated into distance travelled, FX like
trails remember previous frames), but the first frame rendered at time t
matches the pure function at t, so previews and tests stay deterministic.
"""
from __future__ import annotations

import bisect
import colorsys
import copy as _copy
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from . import modulation
from .color import BLACK, Color, hex_to_rgb, luminance
from . import effects_ext  # noqa: F401  (registers plug-in effects)
from .effects import EFFECTS, Effect
from .fx import FX, Ctx
from .layout import Layout
from .palettes import all_palettes

BLENDS = ["normal", "add", "multiply", "screen", "lighten", "mask"]
BLEND_INFO = {
    "normal": "Covers the layers below. Lower the opacity to see through it.",
    "add": "Adds its light to what's below: lit parts get brighter and colours mix (red + green = yellow). Best for sparkles and comets over a base.",
    "lighten": "Each bulb shows whichever layer is brighter, so this layer's dark parts become see-through. Clean overlays without washing out.",
    "screen": "Like add but gentler: brightens without blowing out to white.",
    "multiply": "Darkens: the layer below only shows where this layer is bright, tinted by this layer's colour. Good for moving shadows.",
    "mask": "This layer becomes a stencil: the layers below only show where it's lit. Its colour is ignored. Use a wave or chase to cut moving shapes out of a gradient.",
}


def blend(mode: str, b: Color, c: Color, o: float) -> Color:
    if mode == "add":
        return (b[0] + c[0] * o, b[1] + c[1] * o, b[2] + c[2] * o)
    if mode == "multiply":
        return (b[0] * (1 - o + c[0] * o), b[1] * (1 - o + c[1] * o), b[2] * (1 - o + c[2] * o))
    if mode == "screen":        # the formula needs inputs in 0..1 (layer frames can exceed 1)
        b0, b1, b2 = (min(1.0, max(0.0, v)) for v in b)
        c0, c1, c2 = (min(1.0, max(0.0, v * o)) for v in c)
        return (1 - (1 - b0) * (1 - c0), 1 - (1 - b1) * (1 - c1), 1 - (1 - b2) * (1 - c2))
    if mode == "lighten":
        return (max(b[0], c[0] * o), max(b[1], c[1] * o), max(b[2], c[2] * o))
    if mode == "mask":
        m = 1 - o + luminance(c) * o
        return (b[0] * m, b[1] * m, b[2] * m)
    if mode == "over":          # overlays only (not offered for layers): brightness is opacity
        a = max(c[0], c[1], c[2], 0.0) * o
        if a <= 0:
            return b
        a = min(1.0, a)
        return (b[0] * (1 - a) + c[0] * o, b[1] * (1 - a) + c[1] * o, b[2] * (1 - a) + c[2] * o)
    return (b[0] + (c[0] - b[0]) * o, b[1] + (c[1] - b[1]) * o, b[2] + (c[2] - b[2]) * o)


PALETTE_KEEP = {"background", "detail"}


def apply_palette(fx: Effect, P: dict, pal: list[Color]):
    """Restyle an effect's colour params from a palette (backgrounds and details, e.g.
    ghost eyes, stay)."""
    singles = [p for p in fx.params if p.kind == "color" and p.name not in PALETTE_KEEP
               and not getattr(p, "keeps_under_palette", False)]
    for p in fx.params:
        if p.kind == "colors" and not getattr(p, "keeps_under_palette", False):
            P[p.name] = pal
    for k, p in enumerate(singles):
        P[p.name] = pal[k % len(pal)]


def resolve_mod(fx: Effect, base: dict, mods: dict, clock: float, bpm: float, seed: int,
                beats: float | None = None, audio: dict | None = None) -> dict:
    if not mods:
        return base
    # the layer's own specials (_opacity) are not the effect's: left out of the count, so
    # adding one never reseeds the other moving settings
    own = [kv for kv in mods.items() if not kv[0].startswith("_")]
    if not own:
        return base
    P = dict(base)
    for k, (name, spec) in enumerate(own):
        prm = next((p for p in fx.params if p.name == name), None)
        if prm and prm.kind in ("number", "int"):
            P[name] = modulation.apply(spec, base[name], prm.min, prm.max, clock, bpm, seed + k,
                                       prm.kind == "int", beats, audio)
    return P


LIFE_KEYS = ("start_s", "fade_in_s", "hold_s", "fade_out_s", "after")
LIFE_MAX_S = 24 * 3600.0                 # nothing on a timeline is longer than a day
MAX_LAYERS = 40


def _number(v, what: str, lo: float, hi: float) -> float:
    """A finite number in lo..hi (a JSON number, not text or true/false), or ValueError
    in plain words."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{what} must be a number (it is {v!r})")
    f = float(v)
    if not math.isfinite(f) or not lo <= f <= hi:
        raise ValueError(f"{what} must be from {lo:g} to {hi:g} (it is {v!r})")
    return f


def check_life(life, where: str = "") -> None:
    """A layer's "life": ValueError, in plain words, unless it is an object of numbers
    (seconds, 0 up to a day; "hold_s" may be null: for good) and an optional "after"."""
    if life is None:
        return
    if not isinstance(life, dict):
        raise ValueError(f"{where}when it plays (life) must be an object")
    for k in life:
        if k not in LIFE_KEYS:
            raise ValueError(f"{where}when it plays: {k!r} isn't a setting here; use {', '.join(LIFE_KEYS)}")
    for k in ("start_s", "fade_in_s", "hold_s", "fade_out_s"):
        if k in life and not (k == "hold_s" and life[k] is None):
            _number(life[k], f"{where}when it plays: {k}", 0.0, LIFE_MAX_S)
    a = life.get("after")
    if a is not None and (isinstance(a, bool) or not isinstance(a, int) or a < 0):
        raise ValueError(f"{where}when it plays: after must be another layer's number (it is {a!r})")


def life_level(life: dict, since: float) -> float:
    """How strong a layer with this life is, `since` seconds after its start: 0 before,
    rising over fade_in_s, 1 while it holds (hold_s missing or null: for good), falling
    over fade_out_s, then 0."""
    if since < 0:
        return 0.0
    fi = float(life.get("fade_in_s") or 0.0)
    if since < fi:
        return since / fi
    hold = life.get("hold_s")
    if hold is None:
        return 1.0
    since -= fi + float(hold)
    if since < 0:
        return 1.0
    fo = float(life.get("fade_out_s") or 0.0)
    return 1.0 - since / fo if since < fo else 0.0


@dataclass
class FxUnit:
    type: str
    params: dict = field(default_factory=dict)
    mod: dict = field(default_factory=dict)
    enabled: bool = True

    def __post_init__(self):
        if not isinstance(self.type, str) or self.type not in FX:
            raise ValueError(f"unknown fx {self.type!r}; known: {', '.join(sorted(FX))}")
        self.fx = FX[self.type]
        if self.params is None:
            self.params = {}
        if not isinstance(self.params, dict):
            raise ValueError(f"{self.fx.label}: its settings (params) must be an object")
        if self.mod is None:
            self.mod = {}
        if not isinstance(self.enabled, (bool, int)):
            raise ValueError(f"{self.fx.label}: on (enabled) must be true or false")
        modulation.check(self.mod, f"{self.fx.label}: ")
        self.resolved = self.fx.resolve(self.params)
        self.state: dict = {}

    def to_dict(self):
        return {"type": self.type, "params": self.params, "mod": self.mod, "enabled": self.enabled}


@dataclass
class Layer:
    effect: str
    params: dict = field(default_factory=dict)
    blend: str = "normal"
    opacity: float = 1.0
    target: str | list[str] = "all"
    enabled: bool = True
    mod: dict = field(default_factory=dict)
    fx: list = field(default_factory=list)
    palette: str = ""
    life: dict | None = None             # when it plays on the scene's timeline (see the top)

    def __post_init__(self):
        """Everything a frame will read is checked here, once, in plain words (ValueError):
        a scene that would fail while the lights play is refused when it is read or saved,
        instead of failing (and logging) 20 times a second. Out-of-range strength is
        clamped; values already in range are kept exactly as given."""
        if not isinstance(self.effect, str) or self.effect not in EFFECTS:
            raise ValueError(f"unknown effect {self.effect!r}; known: {', '.join(sorted(EFFECTS))}")
        self.gen: Effect = EFFECTS[self.effect]
        where = f"{self.gen.label}: "
        if not isinstance(self.blend, str) or self.blend not in BLENDS:
            raise ValueError(f"unknown blend {self.blend!r}; known: {', '.join(BLENDS)}")
        if self.params is None:
            self.params = {}
        if not isinstance(self.params, dict):
            raise ValueError(f"{where}its settings (params) must be an object")
        o = self.opacity
        if isinstance(o, bool) or not isinstance(o, (int, float)) or not math.isfinite(o):
            raise ValueError(f"{where}How strong (opacity) must be a number from 0 to 1 (it is {o!r})")
        if not 0 <= o <= 1:
            self.opacity = min(1.0, max(0.0, float(o)))
        tg = self.target
        if tg is None:
            self.target = tg = "all"
        if not (isinstance(tg, str) or isinstance(tg, list) and all(isinstance(x, str) for x in tg)):
            raise ValueError(f"{where}Where it plays (target) must be a part's name or a list of names (it is {tg!r})")
        if not isinstance(self.enabled, (bool, int)):
            raise ValueError(f"{where}On or off (enabled) must be true or false (it is {self.enabled!r})")
        if self.mod is None:
            self.mod = {}
        modulation.check(self.mod, where)
        if self.palette is None:
            self.palette = ""
        if not isinstance(self.palette, str):
            raise ValueError(f"{where}the palette must be a palette's name (it is {self.palette!r})")
        check_life(self.life, where)
        fx = self.fx or []
        if not isinstance(fx, list) or not all(isinstance(u, (dict, FxUnit)) for u in fx):
            raise ValueError(f"{where}its extras (fx) must be a list of objects")
        if self.gen.check is not None:
            self.gen.check(self.params)
        self.resolved = self.gen.resolve(self.params)
        self.units = [u if isinstance(u, FxUnit) else FxUnit(**{k: v for k, v in u.items()
                                                               if k in ("type", "params", "mod", "enabled")})
                      for u in fx]
        self.op_mod = (self.mod or {}).get("_opacity")
        self.clock: float | None = None
        self.beats = 0.0                # beats elapsed on the tempo grid (integrated: tempo changes never jump)
        self.travel = 0.0
        self.state: dict = {}           # memory for frame effects (particles, snow…)

    # kept for callers of the v1 API
    @property
    def fx_effect(self) -> Effect:
        return self.gen

    def applies(self, run: str, mac: str) -> bool:
        tg = self.target
        if tg in ("all", "", None):
            return True
        tg = [tg] if isinstance(tg, str) else tg
        return "all" in tg or run in tg or mac in tg

    def to_dict(self) -> dict:
        d = {"effect": self.effect, "params": self.params, "blend": self.blend, "opacity": self.opacity,
             "target": self.target, "enabled": self.enabled}
        if self.mod:
            d["mod"] = self.mod
        if self.units:
            d["fx"] = [u.to_dict() for u in self.units]
        if self.palette:
            d["palette"] = self.palette
        if self.life is not None:
            d["life"] = self.life
        return d


LAYER_KEYS = ("effect", "params", "blend", "opacity", "target", "enabled", "mod", "fx", "palette", "life")


def _touches(idx: list[int], lo: int, hi: int) -> bool:
    """Does a sorted index list hold anything in lo..hi?"""
    k = bisect.bisect_left(idx, lo)
    return k < len(idx) and idx[k] <= hi


def _mirror(out: list, layout, r):
    """A run the scene doesn't light, set to follow another run or zone (opt-in, Add a
    run: "when a preset leaves it dark, copy"), shows that run's colours stretched along
    its own bulbs. The other runs are not changed."""
    src = [i for i in layout.indices(r.follows) if not (r.pixels[0].i <= i <= r.pixels[-1].i)]
    if not src:
        return
    m, k = len(r.pixels), len(src)
    for j, p in enumerate(r.pixels):
        out[p.i] = out[src[round(j * (k - 1) / (m - 1)) if m > 1 else k // 2]]


@dataclass
class Scene:
    layers: list[Layer]
    name: str = "untitled"
    brightness: float = 1.0
    tags: list[str] = field(default_factory=list)
    favorite: bool = False
    palettes: dict = field(default_factory=dict)     # user palettes (name -> hex list), set by the app
    length_s: float | None = None    # the timeline loops every length_s seconds (None: it doesn't)

    def __post_init__(self):
        self._last_t: float | None = None
        self._cache: dict = {}
        self._layout = None             # the layout the caches and layer memory belong to
        self._t0: float | None = None   # when the timeline started (the first frame's t)
        self.from_start = False         # True: a live edit that starts the timeline again
        if self.length_s is not None:
            self.length_s = _number(self.length_s, "the scene's length (length_s)", 0.5, LIFE_MAX_S)
        self._starts = self._timeline()
        # anything on a timeline at all (else render skips the bookkeeping)
        self._timed = any(L.life is not None or L.gen.arrival is not None for L in self.layers)

    def _timeline(self) -> list[float]:
        """Each layer's start on the timeline (seconds), with "after" worked out: ValueError
        for a layer that waits for itself (directly or round a loop) or for one that isn't
        there."""
        n, out, busy = len(self.layers), {}, set()

        def start(i: int) -> float:
            if i in out:
                return out[i]
            L = self.layers[i]
            life = L.life or {}
            a = life.get("after")
            s0 = float(life.get("start_s") or 0.0)
            if a is not None:
                if not 0 <= a < n or a == i:
                    raise ValueError(f"layer {i + 1} ({L.gen.label}) waits for layer {a + 1}, which isn't another layer here")
                if i in busy:
                    raise ValueError(f"layer {i + 1} ({L.gen.label}) waits for a layer that waits for it")
                busy.add(i)
                s0 += start(a) + self.arrives(a, start(a))
                busy.discard(i)
            out[i] = s0
            return s0
        return [start(i) for i in range(n)]

    def arrives(self, i: int, start: float = 0.0) -> float:
        """Seconds from layer i's start until it arrives: a Path at the end of its route,
        any other layer when it has faded in."""
        L = self.layers[i]
        if L.gen.arrival is not None:
            try:
                return max(0.0, float(L.gen.arrival(L.resolved)))
            except (TypeError, ValueError, KeyError):
                return 0.0
        return float((L.life or {}).get("fade_in_s") or 0.0)

    def timeline_t(self, t: float | None = None) -> float | None:
        """Where the timeline is (seconds since it started, within length_s), at frame time t
        (the last frame's when None); None before the first frame."""
        if self._t0 is None:
            return None
        tau = max(0.0, (self._last_t if t is None else t) - self._t0)
        return tau % self.length_s if self.length_s else tau

    @classmethod
    def from_dict(cls, d: dict, palettes: dict | None = None) -> "Scene":
        """A scene from its JSON. ValueError, in plain words, for anything that would fail
        while it plays (see Layer.__post_init__)."""
        if not isinstance(d, dict):
            raise ValueError("a scene must be an object")
        ls = d.get("layers", [])
        if not isinstance(ls, list) or not all(isinstance(L, dict) for L in ls):
            raise ValueError("a scene's layers must be a list of objects")
        if len(ls) > MAX_LAYERS:
            raise ValueError(f"a scene can have at most {MAX_LAYERS} layers (this one has {len(ls)})")
        layers = []
        for k, L in enumerate(ls):
            try:
                layers.append(Layer(**{k: v for k, v in L.items() if k in LAYER_KEYS}))
            except TypeError as e:              # no "effect" at all
                raise ValueError(f"layer {k + 1} needs an effect") from e
        br = d.get("brightness", 1.0)
        if isinstance(br, bool) or not isinstance(br, (int, float)) or not math.isfinite(br):
            raise ValueError(f"the scene's brightness must be a number from 0 to 1 (it is {br!r})")
        br = min(1.0, max(0.0, float(br)))
        tags = d.get("tags", [])
        if not isinstance(tags, list):
            raise ValueError("a scene's tags must be a list")
        length = d.get("length_s")
        return cls(layers, str(d.get("name", "untitled")), br, list(tags), bool(d.get("favorite", False)),
                   palettes or {}, length)

    @classmethod
    def load(cls, path: str | Path, palettes: dict | None = None) -> "Scene":
        with open(path, encoding="utf-8-sig") as f:
            return cls.from_dict(json.load(f), palettes)

    @classmethod
    def single(cls, effect: str, params: dict | None = None) -> "Scene":
        return cls([Layer(effect, params or {})], name=effect)

    def to_dict(self) -> dict:
        d = {"name": self.name, "brightness": self.brightness, "layers": [L.to_dict() for L in self.layers]}
        if self.length_s is not None:
            d["length_s"] = self.length_s
        if self.tags:
            d["tags"] = self.tags
        if self.favorite:
            d["favorite"] = True
        return d

    def adopt_state(self, old: "Scene | None", copy: bool = False):
        """Keep motion continuous when a scene is replaced by an edited copy.
        copy=True: take a deep copy of each layer's effect memory instead of sharing it
        (needed when the old scene keeps rendering during a crossfade, or one dict
        would be stepped twice per frame with two parameter sets)."""
        if not old:
            return
        if getattr(old, "layers", None) is None:
            return                      # not a scene (a show cue on part of the house)
        dup = _copy.deepcopy if copy else (lambda v: v)
        self._last_t = old._last_t
        self._layout = old._layout
        if not self.from_start:
            self._t0 = old._t0          # an edit keeps the timeline where it is
        for a, b in zip(self.layers, old.layers):
            if a.effect == b.effect and b.clock is not None:
                a.clock, a.travel, a.state, a.beats = b.clock, b.travel, dup(b.state), b.beats
                for ua, ub in zip(a.units, b.units):
                    if ua.type == ub.type:
                        ua.state = dup(ub.state)

    def _palette(self, name: str) -> list[Color] | None:
        if not name:
            return None
        key = ("pal", name)
        if key not in self._cache:
            hexes = all_palettes(self.palettes).get(name)
            cols = []
            for h in hexes or ():
                try:
                    cols.append(hex_to_rgb(h))
                except (ValueError, TypeError, AttributeError, IndexError):
                    pass                                # a bad user entry must not stop every frame
            self._cache[key] = cols or None
        return self._cache[key]

    def render(self, t: float, layout: Layout, master: dict | None = None,
               audio: dict | None = None) -> list[Color]:
        """Colour for every visible pixel, in virtual-strip order (floats, clamped).
        master: {"speed": 1, "hue": 0, "palette": "", "bpm": 120}
        audio: the music the phone hears this frame (audio.AudioState.snapshot) or None;
        effects see it as ctx.audio, modulators with a music source follow it, and each
        layer's beat grid (synced LFOs) is pulled onto the music's beat."""
        m = master or {}
        ms = float(m.get("speed", 1.0))
        bpm = float(m.get("bpm", 120))
        master_pal = self._palette(m.get("palette", ""))
        dt = 0.0 if self._last_t is None else min(0.5, max(0.0, t - self._last_t))
        self._last_t = t
        if self._t0 is None:
            self._t0 = t
        timed = self._timed
        if timed:
            tau = t - self._t0
            if self.length_s:
                tau %= self.length_s
        n = layout.n
        out = [BLACK] * n
        px = layout.pixels
        if self._layout is not layout:
            # a rebuilt layout can reuse a freed one's id(), which the geometry caches are
            # keyed on: drop them, and layer memory built on the old geometry
            if self._layout is not None:
                self._cache.pop("ctx", None)
                for L in self.layers:
                    L.state = {}
                    for U in L.units:
                        U.state = {}
            self._layout = layout
        ctx_cache = self._cache.setdefault("ctx", {})
        followers = [r for r in getattr(layout, "runs", ()) if getattr(r, "follows", None) and r.pixels]
        reached = set()
        for li, L in enumerate(self.layers):
            if not L.enabled:
                continue
            idx = layout.layer_indices(L.target) if hasattr(layout, "layer_indices") else layout.indices(L.target)
            if not idx:
                continue
            ldt = dt * ms
            if L.clock is None:               # first frame: start "as if running since t=0"
                L.clock = t * ms
                L.travel = float(L.resolved.get("speed", 0.0)) * L.clock
                L.beats = L.clock * bpm / 60.0
                ldt = 0.0
            else:
                L.clock += ldt
                if audio and audio.get("phase") is not None:
                    # The music runs in real time whatever the master speed: while it plays
                    # the beat grid advances with the unscaled dt and glides onto the
                    # music's beat (wrapped error, ~0.25 s time constant).
                    pr = max(0.0, min(1.0, float(audio.get("presence", 1.0))))
                    L.beats += (ldt + (dt - ldt) * pr) * bpm / 60.0
                    if dt > 0:
                        err = (audio["phase"] - L.beats + 0.5) % 1.0 - 0.5
                        L.beats += err * min(1.0, 4.0 * dt) * pr
                else:
                    L.beats += ldt * bpm / 60.0
            env = 1.0
            if timed:
                since = tau - self._starts[li]
                if L.life is not None:
                    env = life_level(L.life, since)
                    if env <= 0.0:
                        # not on yet, or gone: not drawn, but its motion keeps time (the
                        # distance travelled too), so it comes in where it would be
                        if "speed" in L.resolved and ldt:
                            sp = (resolve_mod(L.gen, L.resolved, L.mod, L.clock, bpm, li * 7, L.beats, audio)
                                  if "speed" in L.mod else L.resolved)["speed"]
                            L.travel += float(sp) * ldt
                        continue
            for r in followers:
                if r.mac not in reached and _touches(idx, r.pixels[0].i, r.pixels[-1].i):
                    reached.add(r.mac)
            P = L.resolved
            pal = master_pal or self._palette(L.palette)
            if pal and L.blend == "mask" and li:
                pal = None                    # a mask's colours are a stencil, not a look
            if pal:
                P = dict(P)
                apply_palette(L.gen, P, pal)
            P = resolve_mod(L.gen, P, L.mod, L.clock, bpm, li * 7, L.beats, audio)
            if "speed" in P:
                L.travel += float(P["speed"]) * ldt
                if P is L.resolved:
                    P = dict(P)
                P["_travel"] = L.travel
            if timed and L.gen.arrival is not None:   # a Path: where it is on its trip
                if P is L.resolved:
                    P = dict(P)
                P["_since"] = since
            fn, clock = L.gen.fn, L.clock
            if L.gen.frame:
                frame = fn(clock, Ctx(layout, idx, clock, ldt, bpm, ctx_cache, audio, L.beats, t), P, L.state)
                if len(frame) != n:
                    frame = (list(frame) + [BLACK] * n)[:n]
            else:
                frame = [BLACK] * n
                for i in idx:
                    frame[i] = fn(clock, px[i], P)
            gd = getattr(L.gen, "guard", None) if (L.units or L.op_mod is not None) else None
            pre = list(frame) if gd is not None else None
            if L.units:
                ctx = Ctx(layout, idx, clock, ldt, bpm, ctx_cache, audio, L.beats, t)
                for ui, U in enumerate(L.units):
                    if U.enabled:
                        UP = U.resolved
                        if pal and any(p.kind == "colors" for p in U.fx.params):
                            UP = dict(UP)
                            apply_palette(U.fx, UP, pal)
                        UP = resolve_mod(U.fx, UP, U.mod, clock, bpm, li * 7 + ui * 3 + 101, L.beats, audio)
                        frame = U.fx.fn(frame, ctx, UP, U.state)
            mode, o = (L.blend if li else "normal"), L.opacity
            if L.op_mod is not None:
                o = modulation.apply(L.op_mod, float(o), 0.0, 1.0, clock, bpm, li * 7 + 97, False, L.beats, audio)
            if gd is not None:                # Safe strobe: extras and a moving How strong can't add flashes
                frame, o = gd(P, L.state, pre, frame, o, idx, t, L.op_mod is not None)
            if env < 1.0:
                o = o * env
            if mode == "normal" and L.gen.normal_blend is not None:
                mode = L.gen.normal_blend(P)
            if mode == "normal" and o == 1.0:
                for i in idx:
                    out[i] = frame[i]
            else:
                for i in idx:
                    out[i] = blend(mode, out[i], frame[i], o)
        for r in followers:
            if r.mac not in reached:
                _mirror(out, layout, r)
        br = self.brightness
        hue = float(m.get("hue", 0.0)) % 1.0
        res = []
        for c in out:
            r, g, b = (min(1.0, max(0.0, c[0] * br)), min(1.0, max(0.0, c[1] * br)), min(1.0, max(0.0, c[2] * br)))
            if hue and (r or g or b):
                h, s, v = colorsys.rgb_to_hsv(r, g, b)
                r, g, b = colorsys.hsv_to_rgb((h + hue) % 1.0, s, v)
            res.append((r, g, b))
        return res
