"""Concert lighting: each part of the house plays a different part of the music.

The pros (stadium shows, xLights sequences) don't flash everything on the beat: they give
each fixture its own instrument. The low end goes to the floor, the voice to a soft front
wash, sustained strings and pads to slow fills, hi-hats to small sparkles, snares to short
white snaps, and the drop is staged (a rising build, a moment of black, a hit). These
effects do that with the features in ``ctx.audio`` (goveelights/audio.py: eight bands,
kick / snare / hat hits, vocal, harmonic and percussive levels, chroma and key, energy,
sections and drops), on the owner's house: the Eaves face the street, the Peak is the
honeycomb zigzag on the front gable, the Tip continues it up to the apex and the Accent
faces down (the floor). Runs are found by name (Eaves, Peak, Tip, Accent), else by what
they are (the zigzag, the run that continues it, a porch / accent run); any other run plays
the Eaves' part.

    music_map     the whole house as a band: per part, what it listens to (bass & kick,
                  vocals, strings & pads, hi-hats, snare, brightness, loudness, the
                  spectrum), how it moves (glow, pulse, fill up, sparkle, chase, spectrum
                  bars) and its colours (or the colour of the key); drops flash the house.
                  "my music map": the map saved in the app (Play -> Music map) wins.
    spectrum      the eight bands as bars mirrored from the middle of each run (columns on
                  the zigzag), with peak dots that fall.
    kick_bloom    a floor flash on every kick that blooms out from the middle, its size
                  from the kick's strength, the colour stepping on every bar.
    vocal_glow    a soft ribbon along the run that breathes with the singing, in the colour
                  of the key; it shimmers when the voice is bright (vibrato).
    string_swell  the zigzag's rows fill slowly from the bottom with the strings and pads,
                  in the colour of the chord.
    hat_sparkle   sparkles on each hi-hat, more of them when the hats come fast.
    snare_snap    a short white snap of a whole run on every snare, taking turns.
    drop_hit      the build rises up the gable to the apex, the house goes black, the drop
                  hits white and colour bursts out from the apex.
    chroma_wash   the whole house slowly takes the colour of the chord being played.

Without music they all dance to a made-up song on the master tempo (audio.synthetic: kick
on the beat, snare on 2 and 4, hi-hats, a singer, a pad, chords going round, a drop every
64 beats), so previews and tiles look right; "Without music: still" holds a quiet glow.
Time comes only from the layer's clock and beat count, so frames are reproducible.
"""
from __future__ import annotations

import math
import random

from .. import geometry
from ..audio import HITS, NO_BEAT, ZERO12, env, full, synthetic
from ..color import BLACK, hash01, hex_to_rgb, hsv, lerp, noise2, palette
from ..effects import EFFECTS, Param, Tone, frame_effect

GROUP = "Music"
MAX_DT = 0.25
WHITE = (1.0, 1.0, 1.0)
PARTS = ("Eaves", "Peak", "Tip", "Accent")
LISTEN = ["Bass & kick", "Vocals", "Strings & pads", "Hi-hats", "Snare", "Brightness", "Loudness", "Spectrum"]
MOVES = ["glow", "pulse", "fill up", "sparkle", "chase", "spectrum bars"]
FOLLOW = ["my music map", "these settings"]
IDLE = ["tempo", "still"]
KEYCOL = ["the key", "my colours"]
RAINBOW = ["#ff1030", "#ff7a00", "#ffd400", "#40ff40", "#00e0c0", "#0090ff", "#5a40ff", "#c040ff"]
DEFAULT_MAP = {
    "Eaves": {"listen": "Vocals", "move": "glow", "colors": ["#ffb36b", "#ff5e7a", "#b45cff"], "key": True},
    "Peak": {"listen": "Strings & pads", "move": "fill up", "colors": ["#1f5bff", "#00c8ff", "#9ff3ff"], "key": False},
    "Tip": {"listen": "Hi-hats", "move": "sparkle", "colors": ["#ffffff", "#bfe6ff"], "key": False},
    "Accent": {"listen": "Bass & kick", "move": "pulse", "colors": ["#ff0050", "#ff7a00", "#8a2cff"], "key": False},
    "drops": True,
}
_HOUSE_MAP: dict | None = None        # the map saved in the app (Controller sets it), None: the layer's own


# ====================================================================== the saved map
def default_map() -> dict:
    return {k: (dict(v, colors=list(v["colors"])) if isinstance(v, dict) else v) for k, v in DEFAULT_MAP.items()}


def check_map(m) -> dict:
    """A music map from the app, checked (ValueError in plain words), with any part left
    out taken from the default: {"Eaves": {"listen", "move", "colors": [#hex...], "key":
    bool}, "Peak": ..., "Tip": ..., "Accent": ..., "drops": bool}."""
    if not isinstance(m, dict):
        raise ValueError("the music map must be an object")
    for k in m:
        if k not in PARTS and k != "drops":
            raise ValueError(f"the music map has no part called {k!r} (parts: {', '.join(PARTS)})")
    out = default_map()
    for part in PARTS:
        v = m.get(part)
        if v is None:
            continue
        if not isinstance(v, dict):
            raise ValueError(f"{part}: settings must be an object")
        d = out[part]
        if "listen" in v:
            if v["listen"] not in LISTEN:
                raise ValueError(f"{part}: it can listen to {', '.join(LISTEN)}")
            d["listen"] = v["listen"]
        if "move" in v:
            if v["move"] not in MOVES:
                raise ValueError(f"{part}: it can {', '.join(MOVES)}")
            d["move"] = v["move"]
        if "colors" in v:
            cols = v["colors"]
            if not isinstance(cols, list) or not 1 <= len(cols) <= 8:
                raise ValueError(f"{part}: pick 1 to 8 colours")
            for c in cols:
                ok = isinstance(c, str) and len(c.strip().lstrip("#")) in (3, 6)
                try:
                    ok = ok and hex_to_rgb(c) is not None
                except (ValueError, TypeError):
                    ok = False
                if not ok:
                    raise ValueError(f"{part}: {c!r} is not a #rrggbb colour")
            d["colors"] = [c.strip() if c.strip().startswith("#") else "#" + c.strip() for c in cols]
        if "key" in v:
            if not isinstance(v["key"], bool):
                raise ValueError(f"{part}: 'colour follows the key' must be on or off")
            d["key"] = v["key"]
    if "drops" in m:
        if not isinstance(m["drops"], bool):
            raise ValueError("drops must be on or off")
        out["drops"] = m["drops"]
    return out


def set_house_map(m: dict | None):
    """The saved map (already checked), or None for the layers' own settings."""
    global _HOUSE_MAP
    _HOUSE_MAP = None if m is None else {
        k: ({**v, "rgb": [hex_to_rgb(c) for c in v["colors"]]} if isinstance(v, dict) else v) for k, v in m.items()}


def current_map() -> dict:
    """The map the house follows now (the saved or tried one, else the default)."""
    m = _HOUSE_MAP
    if m is None:
        return default_map()
    return {k: ({kk: vv for kk, vv in v.items() if kk != "rgb"} if isinstance(v, dict) else v) for k, v in m.items()}


# ====================================================================== the house's parts
def _role(layout, run) -> str:
    """Which part of the house a run plays: by name first, else by what it is."""
    nm = (run.name or "").strip().lower()
    for p in PARTS:
        if nm == p.lower():
            return p
    from .. import addrun
    host = addrun.zigzag_host(layout)
    if host is not None and run is host:
        return "Peak"
    if run.extends and host is not None and run.extends in (host.mac, host.name):
        return "Tip"
    role = (run.role or "").lower()
    if role in ("porch", "accent"):
        return "Accent"
    if role == "peak":
        return "Tip" if run.extends else "Peak"
    return "Eaves"


def parts_present(layout) -> dict:
    """{part: [run names]} for the parts this house has (the Music map sheet)."""
    out: dict = {}
    for r in getattr(layout, "runs", ()):
        if r.pixels:
            out.setdefault(_role(layout, r), []).append(r.name)
    return {p: out[p] for p in PARTS if p in out}


class _Geo:
    """Per layout and target: the parts and, per bulb, where it sits in its part."""

    def __deepcopy__(self, memo):
        return self

    def __init__(self, L, idx):
        px = L.pixels
        n = len(px)
        # by the box (mac): a run that continues another (the Tip) carries its host's name
        role_of = {r.mac: _role(L, r) for r in getattr(L, "runs", ())}
        self.role = [""] * n
        self.parts: dict = {}
        self.runs: list = []                     # [(run's box, [idx])] in strip order
        by_run: dict = {}
        for i in idx:
            if 0 <= i < n:
                rn = px[i].mac
                by_run.setdefault(rn, []).append(i)
                ro = role_of.get(rn, "Eaves")
                self.role[i] = ro
                self.parts.setdefault(ro, []).append(i)
        self.runs = list(by_run.items())
        self.along = [0.0] * n                   # 0..1 along its run
        self.centre = [0.0] * n                  # 0 in the middle of its run, 1 at the ends
        self.up = [0.0] * n                      # 0..1 how high in its part (fill up)
        self.col = [0.0] * n                     # 0..1 from the centre line sideways (zigzag columns)
        self.rows: dict = {}                     # part -> rows (bottom first) when it is a zigzag
        for rn, ii in self.runs:
            m = len(ii)
            for k, i in enumerate(ii):
                a = k / max(1, m - 1)
                self.along[i] = a
                self.centre[i] = abs(a - 0.5) * 2.0
        from .occasions import field
        gable = self.parts.get("Peak", []) + self.parts.get("Tip", [])
        for part, ii in self.parts.items():
            vertical = part in ("Peak", "Tip")
            if vertical:
                if part == "Peak":
                    F = field(L, ii)
                    if F["n"] > 1:
                        self.rows["Peak"] = F["rows"]
                        for r, row in enumerate(F["rows"]):
                            for i in row:
                                self.up[i] = r / (F["n"] - 1)
                        continue
                ys = [px[i].y for i in ii]
                y0, y1 = min(ys), max(ys)
                for i in ii:
                    self.up[i] = (px[i].y - y0) / (y1 - y0) if y1 > y0 else 0.5
            else:
                for i in ii:
                    self.up[i] = 1.0 - self.centre[i]
        # the gable: columns from its centre line, and height over the Peak and Tip together
        self.gable = gable
        self.gup = [0.0] * n
        if gable:
            xs = [px[i].x for i in gable]
            cx = 0.5 * (min(xs) + max(xs))
            hw = max(1e-6, max(abs(x - cx) for x in xs))
            ys = [px[i].y for i in gable]
            y0, y1 = min(ys), max(ys)
            for i in gable:
                self.col[i] = abs(px[i].x - cx) / hw
                self.gup[i] = (px[i].y - y0) / (y1 - y0) if y1 > y0 else 0.5
        else:
            for i in idx:
                if 0 <= i < n:
                    self.col[i] = self.centre[i]
        # the apex (highest bulb) and every bulb's distance from it, 0..1
        sel = [i for i in idx if 0 <= i < n]
        self.apex = max(sel, key=lambda i: (px[i].y, -abs(px[i].x))) if sel else 0
        ax, ay = (px[self.apex].x, px[self.apex].y) if sel else (0.0, 0.0)
        ds = [math.hypot(px[i].x - ax, (px[i].y - ay) * 1.5) for i in sel]
        far = max(ds, default=1.0) or 1.0
        self.adist = [0.0] * n
        for i, d in zip(sel, ds):
            self.adist[i] = d / far
        # one steady random number per bulb (sparkle positions, shimmer phases)
        self.rnd = [hash01(i, 91) for i in range(n)]


def geo(ctx) -> _Geo:
    key = ("music_pro", tuple(ctx.idx))
    c = geometry._cache(ctx.layout)
    g = c.get(key)
    if g is None:
        g = c[key] = _Geo(ctx.layout, ctx.idx)
    return g


# ====================================================================== the music this frame
_STILL = {"level": 0.2, "bass": 0.12, "beat_age": NO_BEAT, "phase": 0.0, "bpm": None, "presence": 0.0,
          "bands": (0.14, 0.14, 0.12, 0.12, 0.1, 0.08, 0.06, 0.05), "kick_age": NO_BEAT, "kick": 0.0,
          "snare_age": NO_BEAT, "snare": 0.0, "hat_age": NO_BEAT, "hat": 0.0, "vocal": 0.18, "harmonic": 0.22,
          "percussive": 0.0, "bright": 0.3, "energy": 0.3, "chroma": ZERO12, "key": None,
          "section_age": NO_BEAT, "drop_age": NO_BEAT, "drop_next": NO_BEAT, "source": "still"}
_MIX = ("level", "bass", "vocal", "harmonic", "percussive", "bright", "energy", "kick", "snare", "hat")


def music(ctx, idle: str = "tempo") -> dict:
    """This frame's music with every key there: the real music when it plays, else the
    made-up song on the layer's beat count (idle "tempo") or a quiet glow ("still"),
    crossfading the levels as the music comes and goes."""
    a = full(getattr(ctx, "audio", None))
    p = a["presence"] if a else 0.0
    if a and p >= 0.999:
        return a
    if idle == "still":
        s = _STILL
    else:
        bpm = max(20.0, float(getattr(ctx, "bpm", 120.0) or 120.0))
        b = ctx.beats if getattr(ctx, "beats", None) is not None else ctx.clock * bpm / 60.0
        s = synthetic(b * 60.0 / bpm, bpm)
    if not a or p <= 0.001:
        return s
    out = dict(a if p >= 0.5 else s)
    q = 1.0 - p
    for k in _MIX:                               # the music's levels are already scaled by p
        out[k] = a[k] + s[k] * q
    out["bands"] = tuple(x + y * q for x, y in zip(a["bands"], s["bands"]))
    return out


def chord_hue(a: dict) -> tuple[float, float] | None:
    """(hue, strength) of the chord / key: the pitch classes placed round the circle of
    fifths (so neighbouring keys get neighbouring colours) and averaged. None: no
    pitch information."""
    ch = a["chroma"]
    x = y = tot = 0.0
    for k, w in enumerate(ch):
        if w > 0:
            ang = 2 * math.pi * ((k * 7) % 12) / 12.0
            x += w * math.cos(ang)
            y += w * math.sin(ang)
            tot += w
    if tot <= 1e-6:
        if a.get("key") is None:
            return None
        return ((a["key"] * 7) % 12) / 12.0, 1.0
    return (math.atan2(y, x) / (2 * math.pi)) % 1.0, min(1.0, math.hypot(x, y) / tot * 2.2)


def _ease(dt: float, tau: float) -> float:
    return 1.0 - math.exp(-dt / max(1e-3, tau)) if dt > 0 else 1.0


def smooth_hue(st: dict, key: str, a: dict, dt: float, tau: float = 1.2) -> float | None:
    """The chord's hue, glided (as a direction, so red to violet goes the short way)."""
    ch = chord_hue(a)
    v = st.get(key)
    if ch is None:
        return None if v is None else (math.atan2(v[1], v[0]) / (2 * math.pi)) % 1.0
    tx, ty = math.cos(2 * math.pi * ch[0]) * ch[1], math.sin(2 * math.pi * ch[0]) * ch[1]
    if v is None:
        v = (tx, ty)
    else:
        f = _ease(dt, tau)
        v = (v[0] + (tx - v[0]) * f, v[1] + (ty - v[1]) * f)
    st[key] = v
    return (math.atan2(v[1], v[0]) / (2 * math.pi)) % 1.0


def _new_hit(st: dict, name: str, age: float) -> bool:
    """True on the frame a new hit arrives (its age falls back)."""
    prev = st.get(name)
    st[name] = age
    return age < NO_BEAT and (prev is None and age < 0.1 or prev is not None and age < prev - 0.02)


def _dt(ctx) -> float:
    return min(MAX_DT, max(0.0, ctx.dt or 0.0))


def _scale(c, f):
    return (c[0] * f, c[1] * f, c[2] * f)


def _over(frame, i, c):
    a = frame[i]
    frame[i] = (max(a[0], c[0]), max(a[1], c[1]), max(a[2], c[2]))


# ====================================================================== listening
def listen(a: dict, what: str, decay: float = 0.2) -> tuple[float, str | None]:
    """(level 0..1, the hit it follows or None) for a part listening to `what`."""
    b = a["bands"]
    if what == "Bass & kick":
        return min(1.0, max(b[0], b[1], env(a["kick_age"], decay) * a["kick"])), "kick"
    if what == "Vocals":
        return a["vocal"], None
    if what == "Strings & pads":
        return a["harmonic"], None
    if what == "Hi-hats":                     # the treble counts as far as it is drums (a pad's shimmer isn't a hat)
        hiss = 0.5 * (b[6] + b[7]) * min(1.0, 0.4 + a["percussive"])
        return min(1.0, max(hiss, env(a["hat_age"], decay * 0.5) * a["hat"])), "hat"
    if what == "Snare":
        return min(1.0, max(0.6 * b[5], env(a["snare_age"], decay * 0.7) * a["snare"])), "snare"
    if what == "Brightness":
        return a["bright"], None
    if what == "Spectrum":
        return sum(b) / 8.0, "kick"
    return a["level"], None


def meters(a: dict | None) -> dict:
    """What each part of the saved (or default) map hears now, 0..1 (the sheet's meters)."""
    m = current_map()
    if not a:
        return {p: 0.0 for p in PARTS}
    a = full(a)
    return {p: round(listen(a, m[p]["listen"])[0], 3) for p in PARTS}


# ====================================================================== the part painters
class _Part:
    """One part of the house playing one instrument, with its own memory in st."""

    @staticmethod
    def draw(frame, G, ii, part, a, cfg, st, dt, clock, floor, keyhue):
        lvl, hit = listen(a, cfg["listen"], cfg.get("decay", 0.22))
        cols = cfg["rgb"]
        if cfg.get("key") and keyhue is not None:
            cols = [hsv(keyhue, 0.85, 1.0), hsv((keyhue + 0.07) % 1.0, 0.9, 1.0), hsv((keyhue - 0.07) % 1.0, 0.75, 1.0)]
        mv = cfg["move"]
        new = hit is not None and _new_hit(st, part + ":hit", a[hit + "_age"])
        if new:
            st[part + ":n"] = st.get(part + ":n", 0) + 1
        cnt = st.get(part + ":n", 0)
        if mv == "glow":
            sm = st.get(part + ":g", lvl)
            sm += (lvl - sm) * _ease(dt, 0.08 if lvl > sm else 0.35)
            st[part + ":g"] = sm
            v = floor + (1.0 - floor) * min(1.0, sm * 1.15)
            drift = clock * 0.03
            for i in ii:
                frame[i] = _scale(palette(cols, G.along[i] * 0.8 + drift), v)
        elif mv == "pulse":
            if hit is not None:
                e = env(a[hit + "_age"], cfg.get("decay", 0.22)) * min(1.0, a[hit])
                v = max(e, 0.2 * lvl)                # between hits a low glow with the level: the hits punch
            else:
                sm = st.get(part + ":g", lvl)
                sm += (lvl - sm) * _ease(dt, 0.03 if lvl > sm else 0.15)
                st[part + ":g"] = sm
                v = sm
            v = floor + (1.0 - floor) * min(1.0, v)
            c = cols[cnt % len(cols)]
            c2 = cols[(cnt + 1) % len(cols)]
            for i in ii:
                frame[i] = _scale(lerp(c, c2, G.centre[i] * 0.5), v)
        elif mv == "fill up":
            h = st.get(part + ":h", 0.0)
            h += (lvl - h) * _ease(dt, 0.05 if lvl > h else 0.45)
            st[part + ":h"] = h
            top = min(1.0, h * 1.1)
            for i in ii:
                u = G.up[i]
                f = max(0.0, min(1.0, (top - u) * 10.0))
                c = palette(cols, u * 0.9, cyclic=False)
                edge = 1.0 if 0.0 < f < 1.0 or abs(top - u) < 0.08 else 0.0
                if edge:
                    c = lerp(c, WHITE, 0.35)
                frame[i] = _scale(c, floor + (1.0 - floor) * f)
        elif mv == "sparkle":
            sp = st.get(part + ":sp")
            if sp is None or len(sp) != len(ii):
                sp = st[part + ":sp"] = [0.0] * len(ii)
            rng = st.get("rng")
            if rng is None:
                rng = st["rng"] = random.Random(7)
            k = math.exp(-dt / 0.16) if dt > 0 else 1.0
            for j in range(len(sp)):
                sp[j] *= k
            m = len(ii)
            spawn = lvl * m * 1.5 * dt
            if new:
                spawn += max(1.0, m * 0.25 * min(1.0, a[hit] + 0.3))
            whole = int(spawn)
            if rng.random() < spawn - whole:
                whole += 1
            for _ in range(min(m, whole)):
                sp[rng.randrange(m)] = 1.0
            for j, i in enumerate(ii):
                v = sp[j]
                c = cols[int(G.rnd[i] * len(cols)) % len(cols)]
                frame[i] = _scale(c, floor + (1.0 - floor) * v)
        elif mv == "chase":
            pos = st.get(part + ":pos", 0.0) + (3.0 + 28.0 * lvl) * dt
            if new:
                pos += 5.0
            st[part + ":pos"] = pos
            bright = 0.35 + 0.65 * min(1.0, lvl * 1.3)
            m = len(ii)
            for j, i in enumerate(ii):
                x = (j - pos) % 8.0
                w = max(0.0, 1.0 - abs(x - 1.0) / 1.6)
                c = cols[(int((j - pos) // 8.0) + cnt) % len(cols)]
                frame[i] = _scale(c, floor + (1.0 - floor) * w * bright)
            del m
        else:                                    # spectrum bars
            b = a["bands"]
            zig = part in ("Peak", "Tip") and G.gable
            for i in ii:
                if zig:
                    k = min(7, int(G.col[i] * 8.0))
                    f = 1.0 if G.gup[i] <= b[k] * 1.05 else 0.0
                else:
                    c8 = G.centre[i] * 8.0
                    k = min(7, int(c8))
                    f = 1.0 if c8 - k <= b[k] * 1.05 else 0.0
                c = palette(cols, k / 7.0, cyclic=False)
                frame[i] = _scale(c, floor + (1.0 - floor) * f)


def _flash(frame, idx, c, e):
    if e <= 0.003:
        return
    for i in idx:
        frame[i] = lerp(frame[i], c, e)


# ====================================================================== music map
def _map_params() -> list:
    ps = [Param("follow", "choice", "my music map", "Follow", options=FOLLOW,
                help="my music map: the map you set on Play → Music map (each part of the house, "
                     "what it listens to and how it moves) · these settings: the ones below")]
    for p in PARTS:
        d = DEFAULT_MAP[p]
        lo = p.lower()
        ps += [Param(f"{lo}_listen", "choice", d["listen"], f"{p}: listens to", options=LISTEN,
                     help=f"which part of the music the {p} follows"),
               Param(f"{lo}_move", "choice", d["move"], f"{p}: moves", options=MOVES,
                     help="glow: breathes with it · pulse: flashes on each hit · fill up: rises with it · "
                          "sparkle · chase: dots that run faster when it's loud · spectrum bars"),
               Param(f"{lo}_colors", "colors", d["colors"], f"{p}: colours"),
               Param(f"{lo}_key", "bool", d["key"], f"{p}: colour follows the key",
                     help="on: the colour changes with the song's chords instead of your colours")]
    ps += [Param("drops", "bool", True, "Drops flash the whole house"),
           Param("floor", "number", 0.06, "Glow between hits", 0, 0.5, 0.01,
                 help="how bright each part stays when its instrument is quiet"),
           Param("decay", "number", 0.22, "Hit flash (s)", 0.05, 1.0, 0.01, help="how long a kick's or snare's flash lasts"),
           Param("idle", "choice", "tempo", options=IDLE,
                 help="without music: dance to a made-up song on the tempo, or hold a quiet glow"),
           Tone("flash_color", "#ffffff", "Drop flash colour", "the whole house's flash on a drop")]
    return ps


@frame_effect("music_map", "Music map (the house as a band)", _map_params(),
              "Each part of the house plays its own part of the music: the Accent pulses with the bass and "
              "kick, the Eaves glow with the vocals in the colour of the key, the Peak's rows fill with the "
              "strings and pads, the Tip sparkles on the hi-hats, and every drop flashes the whole house. "
              "Choose per part what it listens to, how it moves and its colours (Play → Music map).",
              group=GROUP)
def music_map(t, ctx, P, st):
    dt = _dt(ctx)
    G = geo(ctx)
    a = music(ctx, P["idle"])
    hm = _HOUSE_MAP if P["follow"] == "my music map" else None
    floor, decay = P["floor"], P["decay"]
    keyhue = smooth_hue(st, "hue", a, dt)
    frame = [BLACK] * ctx.layout.n
    for part, ii in G.parts.items():
        src = part if part in PARTS else "Eaves"
        if hm is not None:
            cfg = dict(hm[src], decay=decay)
        else:
            lo = src.lower()
            cfg = {"listen": P[f"{lo}_listen"], "move": P[f"{lo}_move"], "rgb": P[f"{lo}_colors"],
                   "key": P[f"{lo}_key"], "decay": decay}
        _Part.draw(frame, G, ii, part, a, cfg, st, dt, ctx.clock, floor, keyhue)
    drops = hm["drops"] if hm is not None else P["drops"]
    if drops and a["drop_age"] < 1.5:
        _flash(frame, ctx.idx, P["flash_color"], env(a["drop_age"], 0.35))
    return frame


# ====================================================================== spectrum
@frame_effect("spectrum", "Spectrum bars", [
    Param("colors", "colors", RAINBOW, help="from the deepest bass (first) to the highest treble (last)"),
    Param("background", "color", "#000000"),
    Param("gain", "number", 1.0, "Sensitivity", 0.3, 2.5, 0.05, help="how high the bars reach"),
    Param("hold", "number", 0.8, "Peak dots fall (s)", 0.1, 3.0, 0.05,
          help="how long the dot at each bar's top takes to fall back down"),
    Param("dots", "bool", True, "Peak dots"),
    Param("idle", "choice", "tempo", options=IDLE,
          help="without music: dance to a made-up song on the tempo, or hold a quiet glow"),
    Tone("dot_color", "#ffffff", "Peak dot colour", "the dot that marks each bar's highest point"),
], "The music as an equaliser: eight bars, bass in the middle to treble at the ends, mirrored out "
   "from the middle of each run (on the zigzag they stand up as columns), with dots at the peaks "
   "that fall slowly.", group=GROUP)
def spectrum(t, ctx, P, st):
    dt = _dt(ctx)
    G = geo(ctx)
    a = music(ctx, P["idle"])
    gain = P["gain"]
    lv = st.get("lv") or [0.0] * 8
    pk = st.get("pk") or [0.0] * 8
    fall = 1.0 / max(0.1, P["hold"])
    for k, v in enumerate(a["bands"]):
        v = min(1.0, v * gain)
        lv[k] += (v - lv[k]) * _ease(dt, 0.03 if v > lv[k] else 0.12)
        pk[k] = max(lv[k], pk[k] - fall * dt)
    st["lv"], st["pk"] = lv, pk
    cols, bg, dc = P["colors"], P["background"], P["dot_color"]
    show = P["dots"]
    band_col = [palette(cols, k / 7.0, cyclic=False) for k in range(8)]
    frame = [BLACK] * ctx.layout.n
    zig = set(G.gable) if G.rows.get("Peak") else set()
    for _rn, ii in G.runs:
        m = len(ii)
        for i in ii:
            if i in zig:
                k = min(7, int(G.col[i] * 8.0))
                u = G.gup[i]
                cell = 1.0 / max(2, len(G.rows["Peak"]))
            else:
                c8 = G.centre[i] * 8.0
                k = min(7, int(c8))
                u = c8 - k
                cell = 8.0 / max(2, m)
            c = bg
            if u <= lv[k] + 1e-6:
                c = band_col[k]
            elif show and abs(u - pk[k]) <= cell * 0.6 and pk[k] > 0.04:
                c = dc
            frame[i] = c
    return frame


# ====================================================================== kick bloom
@frame_effect("kick_bloom", "Kick bloom (floor flash)", [
    Param("colors", "colors", ["#ff0050", "#ff7a00", "#ffd000", "#8a2cff"], help="the colour steps on to the next every bar"),
    Param("decay", "number", 0.3, "Flash (s)", 0.05, 1.5, 0.01, help="how fast each kick's flash dies away"),
    Param("size", "number", 1.0, "Bloom size", 0.2, 1.5, 0.05, help="how far a full-strength kick spreads"),
    Param("floor", "number", 0.04, "Glow between kicks", 0, 0.5, 0.01),
    Param("idle", "choice", "tempo", options=IDLE,
          help="without music: kick on the tempo, or hold a quiet glow"),
    Tone("core_color", "#ffffff", "Centre colour", "the hot centre of each bloom"),
], "On every kick drum a flash blooms out from the middle of the run, bigger for a harder kick, "
   "with a white-hot centre; fast attack, smooth fall, and the colour steps on every bar. Made "
   "for the Accent lights that face down onto the ground.", group=GROUP)
def kick_bloom(t, ctx, P, st):
    G = geo(ctx)
    a = music(ctx, P["idle"])
    age, s = a["kick_age"], min(1.0, a["kick"])
    if _new_hit(st, "kick", age):
        st["n"] = st.get("n", 0) + 1
        st["s"] = s
    s = st.get("s", s)
    cols = P["colors"]
    c = cols[(st.get("n", 0) // 4) % len(cols)]
    e = env(age, P["decay"])
    grow = 1.0 - math.exp(-age / 0.05) if age < NO_BEAT else 1.0
    r = max(0.05, P["size"] * (0.3 + 0.7 * s)) * (0.35 + 0.65 * grow)
    floor, core = P["floor"], P["core_color"]
    frame = [BLACK] * ctx.layout.n
    for i in ctx.idx:
        d = G.centre[i] / r
        f = e * max(0.0, 1.0 - d * d) if d < 1.0 else 0.0
        col = lerp(c, core, max(0.0, 1.0 - d * 3.0) * e * 0.8) if f > 0 else c
        frame[i] = _scale(col, floor + (1.0 - floor) * f)
    return frame


# ====================================================================== vocal glow
@frame_effect("vocal_glow", "Vocal glow", [
    Param("colour", "choice", "the key", "Colour from", options=KEYCOL,
          help="the key: the colour follows the song's chords · my colours: the colours below"),
    Param("colors", "colors", ["#ffb36b", "#ff5e7a", "#b45cff"]),
    Param("width", "number", 0.8, "Ribbon width", 0.1, 1.0, 0.05, help="how much of the run the loudest singing fills"),
    Param("shimmer", "number", 0.5, "Shimmer", 0, 1, 0.05, help="the ribbon shimmers when the voice is bright or wavers"),
    Param("floor", "number", 0.08, "Glow when nobody sings", 0, 0.5, 0.01),
    Param("idle", "choice", "tempo", options=IDLE,
          help="without music: a made-up singer on the tempo, or a quiet glow"),
], "A soft ribbon of light along the run that breathes with the singing: it widens and brightens "
   "with the voice, takes the colour of the song's key and shimmers on a bright or wavering voice. "
   "Made for the Eaves, facing the street.", group=GROUP)
def vocal_glow(t, ctx, P, st):
    dt = _dt(ctx)
    G = geo(ctx)
    a = music(ctx, P["idle"])
    v = st.get("v", a["vocal"])
    v += (a["vocal"] - v) * _ease(dt, 0.1 if a["vocal"] > v else 0.5)
    st["v"] = v
    hue = smooth_hue(st, "hue", a, dt) if P["colour"] == "the key" else None
    if hue is not None:
        cols = [hsv(hue, 0.8, 1.0), hsv((hue + 0.06) % 1.0, 0.9, 1.0)]
    else:
        cols = P["colors"]
    w = 0.12 + 0.88 * min(1.0, v * 1.2) * P["width"]
    sh = P["shimmer"] * a["bright"]
    floor = P["floor"]
    clock = ctx.clock
    frame = [BLACK] * ctx.layout.n
    for i in ctx.idx:
        c = G.centre[i]
        edge = max(0.0, min(1.0, (w - c) / 0.18 + 0.5))
        lv = floor + (1.0 - floor) * min(1.0, v * 1.1) * edge
        if sh > 0.02:
            lv *= 1.0 - sh * 0.45 * noise2(i * 0.45, clock * 7.0, 13)
        frame[i] = _scale(palette(cols, G.along[i] * 0.6 + clock * 0.02), lv)
    return frame


# ====================================================================== string swell
@frame_effect("string_swell", "String swell (rows fill)", [
    Param("colour", "choice", "the key", "Colour from", options=KEYCOL,
          help="the key: the colour follows the song's chords · my colours: the colours below"),
    Param("colors", "colors", ["#1f5bff", "#00c8ff", "#9ff3ff"], help="bottom row to top row"),
    Param("rise", "number", 0.6, "Rise (s)", 0.05, 3, 0.05, help="how slowly the rows climb as the strings swell"),
    Param("fall", "number", 1.5, "Fall (s)", 0.1, 5, 0.05, help="how slowly they sink back"),
    Param("floor", "number", 0.06, "Unlit rows", 0, 0.5, 0.01),
    Param("idle", "choice", "tempo", options=IDLE, help="without music: a made-up pad on the tempo, or a quiet glow"),
], "The zigzag's rows fill slowly from the bottom with the sustained sound (strings, pads, keys, "
   "held notes), smooth as a bow, in the colour of the chord being played. Made for the Peak.",
   group=GROUP)
def string_swell(t, ctx, P, st):
    dt = _dt(ctx)
    G = geo(ctx)
    a = music(ctx, P["idle"])
    h = st.get("h", 0.0)
    lvl = min(1.0, a["harmonic"] * 1.25)
    h += (lvl - h) * _ease(dt, P["rise"] if lvl > h else P["fall"])
    st["h"] = h
    hue = smooth_hue(st, "hue", a, dt, 2.0) if P["colour"] == "the key" else None
    cols = [hsv(hue, 0.85, 1.0), hsv((hue + 0.12) % 1.0, 0.7, 1.0)] if hue is not None else P["colors"]
    floor = P["floor"]
    frame = [BLACK] * ctx.layout.n
    for i in ctx.idx:
        u = G.gup[i] if G.gable and G.role[i] in ("Peak", "Tip") else G.up[i]
        f = max(0.0, min(1.0, (h - u) * 6.0 + 0.5))
        frame[i] = _scale(palette(cols, u, cyclic=False), floor + (1.0 - floor) * f)
    return frame


# ====================================================================== hat sparkle
@frame_effect("hat_sparkle", "Hi-hat sparkle", [
    Param("colors", "colors", ["#ffffff", "#bfe6ff", "#ffe8b0"]),
    Param("density", "number", 1.0, "How many", 0.1, 3, 0.05, help="sparkles per hi-hat; more when the hats come fast"),
    Param("fade", "number", 0.14, "Sparkle (s)", 0.03, 1, 0.01, help="how long each sparkle lasts"),
    Param("floor", "number", 0.03, "Glow between", 0, 0.5, 0.01),
    Param("idle", "choice", "tempo", options=IDLE, help="without music: hi-hats on the tempo, or a quiet glow"),
], "Sparkles on every hi-hat: a few bulbs flick on and die away, more of them when the hats come "
   "fast. Made for the Tip at the top of the gable (and the Peak).", group=GROUP)
def hat_sparkle(t, ctx, P, st):
    dt = _dt(ctx)
    a = music(ctx, P["idle"])
    G = geo(ctx)
    ii = ctx.idx
    m = len(ii)
    sp = st.get("sp")
    if sp is None or len(sp) != m:
        sp = st["sp"] = [0.0] * m
    rng = st.get("rng")
    if rng is None:
        rng = st["rng"] = random.Random(11)
    k = math.exp(-dt / P["fade"]) if dt > 0 else 1.0
    for j in range(m):
        sp[j] *= k
    rate = st.get("rate", 4.0) * (math.exp(-dt / 2.0) if dt > 0 else 1.0)
    if _new_hit(st, "hat", a["hat_age"]):
        rate += 0.5                              # hats a second, averaged over ~2 s
        n = max(1, round(P["density"] * (1.0 + 0.25 * rate) * (0.5 + a["hat"]) * max(1.0, m / 12.0)))
        for _ in range(min(m, n)):
            sp[rng.randrange(m)] = 0.6 + 0.4 * rng.random()
    st["rate"] = rate
    cols, floor = P["colors"], P["floor"]
    frame = [BLACK] * ctx.layout.n
    for j, i in enumerate(ii):
        c = cols[int(G.rnd[i] * 97) % len(cols)]
        frame[i] = _scale(c, floor + (1.0 - floor) * sp[j])
    return frame


# ====================================================================== snare snap
@frame_effect("snare_snap", "Snare snap", [
    Param("which", "choice", "take turns", "Which runs", options=["take turns", "every run"],
          help="take turns: each snare snaps the next run · every run: all at once"),
    Param("fade", "number", 0.12, "Snap (s)", 0.03, 0.6, 0.01, help="how fast the snap dies away"),
    Param("idle", "choice", "tempo", options=IDLE, help="without music: snare on 2 and 4 of the tempo, or nothing"),
    Tone("color", "#ffffff", "Snap colour", "the colour of the snap"),
], "A short, hard white snap of a whole run on every snare, the runs taking turns. Dark between "
   "snaps: put it on top of other layers (it adds its light).", group=GROUP)
def snare_snap(t, ctx, P, st):
    G = geo(ctx)
    a = music(ctx, P["idle"])
    if a["source"] == "still":
        return [BLACK] * ctx.layout.n
    if _new_hit(st, "snare", a["snare_age"]):
        st["n"] = st.get("n", 0) + 1
        st["s"] = a["snare"]
    e = env(a["snare_age"], P["fade"]) * min(1.0, st.get("s", a["snare"]) + 0.15)
    frame = [BLACK] * ctx.layout.n
    if e <= 0.003 or not G.runs:
        return frame
    c = _scale(P["color"], e)
    runs = G.runs if P["which"] == "every run" else [G.runs[st.get("n", 0) % len(G.runs)]]
    for _rn, ii in runs:
        for i in ii:
            frame[i] = c
    return frame


EFFECTS["snare_snap"].normal_blend = lambda P: "add"


# ====================================================================== drop hit
@frame_effect("drop_hit", "Drop hit (build, black, hit)", [
    Param("colors", "colors", ["#ff0060", "#ffb000", "#00e0ff", "#8a2cff"], help="the colour burst after the drop"),
    Param("build", "number", 8, "Build (beats)", 2, 32, 1, help="how long before a known drop the sweep starts climbing"),
    Param("burst", "number", 2.5, "Colour burst (s)", 0.5, 8, 0.1, help="how long the colours keep bursting out"),
    Param("rest", "number", 0.25, "Between drops", 0, 1, 0.05, help="how brightly the house glows with the loudness between drops"),
    Param("idle", "choice", "tempo", options=IDLE, help="without music: a staged drop every 64 beats, or a quiet glow"),
    Tone("flash_color", "#ffffff", "Flash colour", "the whole house's hit on the drop"),
], "The drop, staged like a concert: as the music builds a sweep rises up the gable to the apex, "
   "the house goes black for a moment, the drop hits every run white, then colour bursts out from "
   "the apex across the house. With a song's map the build knows when the drop is coming.",
   group=GROUP)
def drop_hit(t, ctx, P, st):
    dt = _dt(ctx)
    G = geo(ctx)
    a = music(ctx, P["idle"])
    bpm = a["bpm"] or getattr(ctx, "bpm", 120.0) or 120.0
    per = 60.0 / max(20.0, bpm)
    nxt = a["drop_next"]
    lead = P["build"] * per
    # how far into the build: from a known drop ahead, else from energy rising fast
    if nxt < lead:
        build = 1.0 - nxt / lead
    else:
        fast = st.get("ef", a["energy"])
        slow = st.get("es", a["energy"])
        fast += (a["energy"] - fast) * _ease(dt, 0.6)
        slow += (a["energy"] - slow) * _ease(dt, 6.0)
        st["ef"], st["es"] = fast, slow
        build = max(0.0, min(1.0, (fast - slow) * 5.0 - 0.2))
    dark = 1.0 if nxt < per * 0.5 else 0.0
    age = a["drop_age"]
    sm = st.get("lv", a["level"])
    sm += (a["level"] - sm) * _ease(dt, 0.3)
    st["lv"] = sm
    cols = P["colors"]
    frame = [BLACK] * ctx.layout.n
    if dark:
        return frame
    base_v = P["rest"] * (0.3 + 0.7 * sm) * (1.0 - 0.7 * build)
    base_c = cols[0]
    gable = set(G.gable)
    sweep = build * 1.05
    for i in ctx.idx:
        v = base_v
        c = palette(cols, G.along[i] * 0.5 + ctx.clock * 0.02)
        if build > 0:
            u = G.gup[i] if i in gable else -1.0
            if 0.0 <= u <= sweep:
                f = max(0.0, 1.0 - (sweep - u) * 2.5)
                c = lerp(base_c, WHITE, f * build)
                v = max(v, (0.25 + 0.75 * f) * build)
        frame[i] = _scale(c, v)
    if age < P["burst"] + 0.5:
        hit = env(age, 0.25)
        if hit > 0.004:
            _flash(frame, ctx.idx, P["flash_color"], hit)
        span = max(0.5, P["burst"])
        front = age / span * 1.4
        fade = max(0.0, 1.0 - age / span)
        if fade > 0:
            for i in ctx.idx:
                d = G.adist[i]
                x = (front - d) * 5.0
                if x > -1.0:
                    k = max(0.0, 1.0 - abs(x - 0.5) / 1.5) * fade
                    if k > 0:
                        c = cols[int(d * 6.0 + age * 3.0) % len(cols)]
                        _over(frame, i, _scale(c, k))
    return frame


# ====================================================================== chroma wash
@frame_effect("chroma_wash", "Chord colour wash", [
    Param("colors", "colors", ["#ff3060", "#ffa000", "#30c0ff", "#a040ff"],
          help="used when the music gives no chords (and without music)"),
    Param("spread", "number", 0.08, "Colour spread", 0, 0.5, 0.01, help="how far the colours drift apart across the house"),
    Param("glide", "number", 2.0, "Glide (s)", 0.2, 8, 0.1, help="how slowly the house changes colour with the chords"),
    Param("level", "number", 0.85, "Brightness", 0.1, 1, 0.05),
    Param("idle", "choice", "tempo", options=IDLE, help="without music: made-up chords on the tempo, or a quiet glow"),
], "The whole house slowly takes the colour of the chord being played, gliding as the chords "
   "change and drifting a little across the house; it brightens with the song's energy.",
   group=GROUP)
def chroma_wash(t, ctx, P, st):
    dt = _dt(ctx)
    G = geo(ctx)
    a = music(ctx, P["idle"])
    hue = smooth_hue(st, "hue", a, dt, P["glide"])
    en = st.get("en", a["energy"])
    en += (a["energy"] - en) * _ease(dt, 1.5)
    st["en"] = en
    lv = P["level"] * (0.35 + 0.65 * en)
    sp = P["spread"]
    clock = ctx.clock
    frame = [BLACK] * ctx.layout.n
    if hue is None:
        cols = P["colors"]
        for i in ctx.idx:
            frame[i] = _scale(palette(cols, clock * 0.02 + G.along[i] * sp * 4.0), lv)
        return frame
    for i in ctx.idx:
        h = hue + sp * math.sin(2 * math.pi * (G.along[i] + clock * 0.05))
        frame[i] = hsv(h % 1.0, 0.85, lv)
    return frame


__all__ = ["music_map", "spectrum", "kick_bloom", "vocal_glow", "string_swell", "hat_sparkle", "snare_snap",
           "drop_hit", "chroma_wash", "check_map", "set_house_map", "current_map", "default_map", "meters",
           "parts_present", "LISTEN", "MOVES", "PARTS", "HITS"]
