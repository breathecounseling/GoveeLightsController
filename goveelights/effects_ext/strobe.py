"""Strobe: a lighting desk's strobe for the house, with a photosensitivity safety limit.

    strobe_pro  flashes per second (or to the beat, the kicks, the snares, the drops), the
                flash's length (a share of the gap, or milliseconds), its colours and how they
                change, the background between flashes, the peak brightness, a soft attack
                and an afterglow, where it flashes (the whole house, the parts in turn, odd
                and even bulbs, random bulbs, a chase along the lights, sections in turn),
                bursts (N flashes, then a pause) and timing randomness.

Safe strobe (on unless the layer says ``"unsafe_ok": true``): no more than SAFE_RATE flashes
start in any second, counting every safe strobe layer drawn on the house together (two layers,
or two looks crossfading). That is the
common guideline for photosensitive epilepsy (no more than three general flashes a second)
and it also covers saturated-red flashes, which the guideline counts the same way. Slow
changes of brightness (a soft attack, a long afterglow) are not limited. The limit is
enforced here, while the frames are drawn, so it holds whoever sent the scene (Create, the
API, a saved look); the visitor page and the celebrations play looks through make_safe(),
so they never carry the override.

Frame rate: the house shows at most one flash every two frames (a flash and a gap), so the
rate is held to half the live frame rate (10 a second at 20 fps, 6 at 12): anything faster
would alias into a slow, ragged flicker. A flash is never shorter than one frame.

Timing runs on real seconds (``ctx.now``, the scene's time), scaled by the look's speed for
the free-running rate; the safety limit is always real seconds."""
from __future__ import annotations

import copy
import math
import weakref

from ..audio import NO_BEAT
from ..color import hash01, hsv
from ..effects import EFFECTS, Param, frame_effect

SAFE_RATE = 3.0                 # flashes a second with Safe strobe on (the guideline)
SAFE_GAP = 1.0 / SAFE_RATE      # the shortest time between two flashes starting, s
NAME = "strobe_pro"
PER_BEAT = {"1/4": 0.25, "1/2": 0.5, "1": 1.0, "2": 2.0, "4": 4.0}
SYNCS = ["free running", "to the beat", "on kicks", "on snares", "on drops"]
PATTERNS = ["whole house", "parts in turn", "odd and even bulbs", "random bulbs",
            "chase along the lights", "sections in turn"]
COLOUR_MODES = ["one colour", "cycle the list", "random from the list", "rainbow"]
DROP_BURST = 8                  # flashes on a drop when Burst is off
DROP_EVERY = 32                 # without music: a staged drop every so many beats
FRAME0 = 0.05                   # a frame's length before one has been measured (20 fps)
# the last safe flash on each layout (its scene time): shared by every look drawn on it, so a
# crossfade from one strobe look to another, or two strobe layers, still count together
_LAST: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def _check(params: dict) -> None:
    """The override must be a real true/false: text like "false" would read as on."""
    v = params.get("unsafe_ok")
    if v is not None and not isinstance(v, bool):
        raise ValueError(f"Strobe: Allow more than 3 flashes a second (unsafe_ok) must be true or false (it is {v!r})")


@frame_effect(NAME, "Strobe", [
    Param("rate", "number", 2.0, "Flashes per second", 0.2, 25, 0.1,
          help="How many flashes each second when it runs by itself. Safe strobe keeps it to 3 or fewer. "
               "The lights can show at most half their frame rate (10 a second at 20 fps): faster would "
               "only blur into a flicker, so it stops there."),
    Param("sync", "choice", "free running", "Timing", options=SYNCS,
          help="Free running: by itself at Flashes per second. To the beat, on kicks, on snares: with the music "
               "this phone hears (without music it keeps time with the tempo). On drops: a burst when the music drops."),
    Param("pattern", "choice", "whole house", "Where it flashes", options=PATTERNS,
          help="The whole house at once, or each flash on a different part: the parts in turn, odd then even bulbs, "
               "random bulbs, a chase along the lights, or equal sections in turn."),
    Param("intensity", "number", 1.0, "Intensity (peak brightness)", 0, 1, 0.01,
          help="How bright each flash gets at its peak."),
    Param("per_beat", "choice", "1", "Flashes per beat", options=list(PER_BEAT),
          help="With Timing on To the beat: 1/4 is one flash a bar, 4 is four flashes on every beat. "
               "Safe strobe drops to fewer per beat when the tempo would take it over 3 a second."),
    Param("length_by", "choice", "share of the gap", "Flash length set as",
          options=["share of the gap", "milliseconds"],
          help="Share of the gap: the flash fills part of the time between flashes. Milliseconds: a fixed length."),
    Param("duty", "number", 0.3, "On time (share of the gap)", 0.05, 0.95, 0.05,
          help="How much of the time between flashes each flash stays on. Never shorter than one frame."),
    Param("length_ms", "number", 60, "Flash length (ms)", 10, 1000, 5,
          help="How long each flash stays on, in thousandths of a second. Never shorter than one frame "
               "(50 ms at 20 fps)."),
    Param("attack", "number", 0, "Attack (ms)", 0, 500, 5,
          help="0 snaps on at once; higher fades each flash in, for a softer flash."),
    Param("decay", "number", 0, "Afterglow (ms)", 0, 2000, 10,
          help="0 snaps off; higher lets each flash fade out slowly, like an old flash bulb."),
    Param("bg_level", "number", 0.0, "Background level", 0, 1, 0.01,
          help="How bright the background colour is between flashes. 0 is dark."),
    Param("color_mode", "choice", "one colour", "Flash colour changes", options=COLOUR_MODES,
          help="One colour: always the first. Cycle the list: the next colour each flash. Random from the list: "
               "any of them. Rainbow: round the colour wheel, a step each flash."),
    Param("burst", "int", 0, "Burst: flashes (0 is off)", 0, 32, 1,
          help="Flashes in a burst, then a pause. 0: no bursts, it keeps flashing. On drops: the flashes each drop gets."),
    Param("pause", "number", 1.0, "Burst: pause (s)", 0.1, 10, 0.1,
          help="How long it stays at the background between bursts."),
    Param("jitter", "number", 0.0, "Randomness (timing)", 0, 1, 0.05,
          help="0 is a steady beat of flashes; higher makes the gaps uneven. Free running only. "
               "Safe strobe still never goes over 3 a second."),
    Param("density", "number", 0.3, "Random bulbs: how many", 0.05, 1, 0.05, role="",
          help="With Where it flashes on Random bulbs: the share of bulbs in each flash."),
    Param("size", "int", 8, "Chase: bulbs per step", 1, 60, 1,
          help="With Chase along the lights: how many bulbs light in each step."),
    Param("sections", "int", 4, "Sections", 2, 12, 1,
          help="With Sections in turn: how many equal pieces the lights are cut into."),
    Param("colors", "colors", ["#ffffff"], "Flash colours",
          help="The flash colour (the first), or the list the flashes take turns with."),
    Param("background", "color", "#000000", help="The colour between flashes, at Background level."),
    Param("seed", "int", 1, "Variation", 0, 9999, 1,
          help="A different random pattern; nothing else changes."),
    Param("unsafe_ok", "bool", False, "Allow more than 3 flashes a second",
          help="Off (safe): never more than 3 flashes a second. On: up to what the lights can show. "
               "Fast flashing can cause seizures in people with photosensitive epilepsy, migraines, "
               "and it distracts passing drivers."),
], "A club strobe with every setting: speed or the music, flash length, colours, patterns, bursts. "
   "Safe strobe keeps it to 3 flashes a second unless you allow more.", group="Sparkle & glitter")
def strobe_pro(t, ctx, P, st):
    now = getattr(ctx, "now", None)
    dt = max(0.0, float(ctx.dt or 0.0))
    if now is None:                                    # no scene time (a bare test ctx): the layer's own
        rdt = dt
        now = st.get("rt", t - rdt) + rdt
    else:
        prev = st.get("rt")
        rdt = 0.0 if prev is None else min(0.5, max(0.0, now - prev))
        if prev is not None and now < prev - 1.0:      # the scene's clock went back (a new scene): start again
            _restart(st)
            rdt = 0.0
    first = "rt" not in st
    st["rt"] = now
    if first and now > 0 and t > 0:                    # the layer's clock runs at the look's speed
        st["spd"] = max(0.05, min(4.0, t / now))
    if rdt > 0:                                        # the frame length, smoothed
        fd = st.get("fdt")
        st["fdt"] = rdt if fd is None else fd + (rdt - fd) * 0.2
        st["spd"] = max(0.05, min(4.0, dt / rdt)) if dt > 0 else st.get("spd", 1.0)
    fdt = min(0.5, max(1.0 / 60, st.get("fdt", FRAME0)))
    spd = st.get("spd", 1.0)
    safe = not P.get("unsafe_ok", False)
    top = 0.5 / fdt                                    # what the house can show: half the frame rate
    cap = min(top, SAFE_RATE) if safe else top
    gap = max(SAFE_GAP + 1e-6 if safe else 0.0, 1.5 * fdt)   # 1.5 frames: in practice every other frame

    _note(ctx.layout, now)
    period = _fire(t, ctx, P, st, now, first, cap, spd, safe, gap)
    if period is not None:
        st["period"] = period
    return _draw(ctx, P, st, now, fdt)


def _restart(st: dict) -> None:
    for k in list(st):
        del st[k]


def _gate(ctx, st: dict, now: float, safe: bool, gap: float) -> bool:
    """May a flash start now? Not within `gap` of this layer's last one; with Safe strobe also
    not within SAFE_GAP of any safe strobe layer's last flash in this look."""
    last = st.get("last")
    if last is not None and now - last < gap:
        return False
    if safe:
        g = _last(ctx.layout)
        if g is not None and 0 <= now - g < SAFE_GAP + 1e-6:   # (another time base, e.g. a tile: ignored)
            return False
    return True


def _last(layout):
    try:
        rec = _LAST.get(layout)
    except TypeError:                                  # a layout that can't be weakly referenced
        return None
    return rec[0] if rec else None


def _note(layout, now: float) -> None:
    """Every frame: the time drawn on this layout. A clock that jumps back (a different
    scene drawn from its own start, as tests and previews do) forgets the last flash."""
    try:
        rec = _LAST.get(layout)
        if rec is None:
            _LAST[layout] = [None, now]
        else:
            if now < rec[1] - 0.5:
                rec[0] = None
            rec[1] = now
    except TypeError:
        pass


def _start(ctx, P, st: dict, now: float, safe: bool, period: float) -> None:
    k = st.get("k", 0)
    st["k"] = k + 1
    st["last"] = now
    if safe:
        try:
            rec = _LAST.get(ctx.layout)
            if rec is not None:
                rec[0] = now
        except TypeError:
            pass
    ev = st.setdefault("ev", [])
    ev.append((now, k, max(0.0, period)))
    del ev[:-6]


def _beats(t, ctx) -> float:
    b = getattr(ctx, "beats", None)
    return float(b) if b is not None else t * float(getattr(ctx, "bpm", 120.0) or 120.0) / 60.0


def _music(ctx) -> dict | None:
    a = getattr(ctx, "audio", None)
    return a if a and float(a.get("presence", 0.0)) >= 0.5 else None


def _bpm(ctx) -> float:
    a = _music(ctx)
    if a and a.get("bpm"):
        return float(a["bpm"])
    return float(getattr(ctx, "bpm", 120.0) or 120.0)


def _hit(st: dict, key: str, age: float) -> bool:
    """True on the frame a new hit arrives: its age falls back to near 0."""
    prev = st.get(key)
    st[key] = age
    return prev is not None and age < NO_BEAT and age < 0.2 and age < prev - 0.02


def _per_beat(P: dict, bpm: float, cap: float) -> float:
    """Flashes per beat: what was asked, or the most that stays within `cap` a second."""
    want = PER_BEAT.get(P["per_beat"], 1.0)
    for f in sorted(PER_BEAT.values(), reverse=True):
        if f <= want and f * bpm / 60.0 <= cap + 1e-9:
            return f
    return min(PER_BEAT.values())


def _fire(t, ctx, P, st, now, first, cap, spd, safe, gap) -> float | None:
    """Start a flash this frame when it is due (and the gate allows). Returns the time
    between flashes (for a flash set as a share of the gap) when one starts."""
    sync = P["sync"]
    if sync == "to the beat":
        bpm = _bpm(ctx)
        f = _per_beat(P, bpm, cap)
        n = math.floor(_beats(t, ctx) * f + 1e-9)
        prev, pf = st.get("bn"), st.get("bf")
        st["bn"], st["bf"] = n, f
        if first or prev is None or pf != f or n == prev or n < prev - 4:
            if first and _gate(ctx, st, now, safe, gap):
                _start(ctx, P, st, now, safe, 60.0 / bpm / f)
                return 60.0 / bpm / f
            return None
        if _gate(ctx, st, now, safe, gap):
            _start(ctx, P, st, now, safe, 60.0 / bpm / f)
            return 60.0 / bpm / f
        return None
    if sync in ("on kicks", "on snares"):
        a = _music(ctx)
        bpm = _bpm(ctx)
        if a is not None:
            new = _hit(st, "kick" if sync == "on kicks" else "snare",
                       float(a.get("kick_age" if sync == "on kicks" else "snare_age", NO_BEAT)))
        else:                                       # no music: the tempo's beats (snares on 2 and 4)
            st.pop("kick", None)
            st.pop("snare", None)
            n = math.floor(_beats(t, ctx) + 1e-9)
            prev = st.get("bn")
            st["bn"] = n
            new = prev is not None and n != prev and n >= prev - 4 and (sync == "on kicks" or n % 2 == 1)
        per = 60.0 / bpm * (1 if sync == "on kicks" else 2)
        if new and _gate(ctx, st, now, safe, gap):
            _start(ctx, P, st, now, safe, per)
            return per
        return None
    # free running and the drops' bursts: a schedule on real time
    rate = max(0.01, min(float(P["rate"]) * spd, cap))
    base = 1.0 / rate
    if sync == "on drops":
        a = _music(ctx)
        if a is not None:
            st.pop("dn", None)
            drop = _hit(st, "drop", float(a.get("drop_age", NO_BEAT)))
        else:
            st.pop("drop", None)
            n = math.floor(_beats(t, ctx) / DROP_EVERY + 1e-9)
            prev = st.get("dn")
            st["dn"] = n
            drop = prev is not None and n > prev
        if drop:
            st["left"] = int(P["burst"]) or DROP_BURST
            st["due"] = now
        if st.get("left", 0) <= 0:
            return None
        if now + 1e-9 >= st.get("due", now) and _gate(ctx, st, now, safe, gap):
            st["left"] -= 1
            st["due"] = now + base
            _start(ctx, P, st, now, safe, base)
            return base
        return None
    due = st.get("due")
    if due is None or first:
        due = now                                     # the first flash at once
    if now + 1e-9 < due:
        return None
    if not _gate(ctx, st, now, safe, gap):
        return None
    k = st.get("k", 0)
    j = float(P["jitter"])
    step = base
    if j > 0:
        u = hash01(int(P["seed"]) * 131 + 7, k)
        step = base * (1.0 + 0.9 * j * (2.0 * u - 1.0))
    burst = int(P["burst"])
    nb = st.get("nb", 0) + 1
    if burst > 0 and nb >= burst:                       # the burst's last flash: then the pause
        step += float(P["pause"])
        nb = 0
    st["nb"] = nb
    nxt = due + step
    if nxt < now:                                       # fell behind (a stall): from now
        nxt = now + step
    st["due"] = nxt
    _start(ctx, P, st, now, safe, base)
    return base


# ------------------------------------------------------------ drawing
def _groups(ctx, kind: str, P: dict) -> list[list[int]]:
    """The layer's bulbs cut into the groups a pattern takes turns with (cached per layout,
    target and setting)."""
    idx = ctx.idx
    n = len(idx)
    key = ("strobe", kind, id(ctx.layout), n, idx[0] if n else -1, idx[-1] if n else -1,
           int(P["size"]) if kind == "chase along the lights" else int(P["sections"]) if kind == "sections in turn" else 0)
    cache = ctx.cache if isinstance(getattr(ctx, "cache", None), dict) else {}
    g = cache.get(key)
    if g is not None:
        return g
    if kind == "parts in turn":
        where = {}
        lay = ctx.layout
        for r in getattr(lay, "runs", ()) or ():
            host = r
            if getattr(r, "extends", None):            # the Tip goes with the Peak it continues
                h = lay.run(r.extends) if hasattr(lay, "run") else None
                host = h or r
            for p in r.pixels:
                where[p.i] = host.mac
        parts: dict = {}
        for i in idx:
            parts.setdefault(where.get(i, ""), []).append(i)
        g = list(parts.values())
    elif kind == "odd and even bulbs":
        g = [idx[0::2], idx[1::2]]
    elif kind == "chase along the lights":
        s = max(1, int(P["size"]))
        g = [idx[k:k + s] for k in range(0, n, s)]
    elif kind == "sections in turn":
        m = max(2, int(P["sections"]))
        g = [idx[(k * n) // m:((k + 1) * n) // m] for k in range(m)]
    else:
        g = [list(idx)]
    g = [x for x in g if x] or [list(idx)]
    cache[key] = g
    return g


def _bulbs(ctx, P: dict, k: int, st: dict) -> list[int]:
    kind = P["pattern"]
    if not ctx.idx:
        return []
    if kind == "random bulbs":
        d, seed = float(P["density"]), int(P["seed"])
        memo = st.setdefault("pick", {})
        key = (k, d, seed, len(ctx.idx), id(ctx.layout))
        pick = memo.get(key)
        if pick is None:
            pick = [i for i in ctx.idx if hash01(seed * 7919 + 3, k, i) < d] or \
                [ctx.idx[int(hash01(seed, k) * len(ctx.idx))]]
            if len(memo) > 12:
                memo.clear()
            memo[key] = pick
        return pick
    g = _groups(ctx, kind, P)
    return g[k % len(g)]


def _colour(P: dict, k: int):
    cols = P["colors"] or [(1.0, 1.0, 1.0)]
    mode = P["color_mode"]
    if mode == "cycle the list":
        c = cols[k % len(cols)]
    elif mode == "random from the list":
        c = cols[int(hash01(int(P["seed"]) * 17 + 5, k) * len(cols)) % len(cols)]
    elif mode == "rainbow":
        c = hsv((k / 7.0 + int(P["seed"]) * 0.137) % 1.0)
    else:
        c = cols[0]
    i = float(P["intensity"])
    return (min(1.0, c[0] * i), min(1.0, c[1] * i), min(1.0, c[2] * i))


def flash_length(P: dict, period: float, fdt: float) -> float:
    """How long a flash stays on, s: a share of the gap or milliseconds, never under a frame."""
    if P["length_by"] == "milliseconds":
        on = float(P["length_ms"]) / 1000.0
    else:
        on = float(P["duty"]) * period
    return max(on, fdt * 0.999)


def level(age: float, on: float, attack: float, decay: float, fdt: float) -> float:
    """A flash's strength `age` s after it started: up over the attack, held until `on`
    (or the attack's end), then down over the afterglow."""
    if age < 0:
        return 0.0
    a = attack if attack >= fdt else 0.0               # an attack under a frame is a snap
    if a > 0 and age < a:
        return age / a
    hold = max(on, a)
    if age < hold - 1e-6:                              # (a frame landing on the end is off)
        return 1.0
    if decay <= 0:
        return 0.0
    x = (age - hold) / decay
    return (1.0 - x) ** 2 if x < 1.0 else 0.0


def _draw(ctx, P: dict, st: dict, now: float, fdt: float) -> list:
    n = len(ctx.layout.pixels) if hasattr(ctx.layout, "pixels") else (max(ctx.idx) + 1 if ctx.idx else 0)
    n = max(n, getattr(ctx.layout, "n", 0) or 0)
    bgl = float(P["bg_level"])
    b = P["background"]
    bg = (b[0] * bgl, b[1] * bgl, b[2] * bgl)
    out = [bg] * n
    attack, decay = float(P["attack"]) / 1000.0, float(P["decay"]) / 1000.0
    keep, lv = [], {}
    for ev in st.get("ev", ()):
        t0, k, period = ev
        on = flash_length(P, period, fdt)
        age = now - t0
        e = level(age, on, attack, decay, fdt)
        if age <= max(on, attack) + decay + fdt:
            keep.append(ev)
        if e <= 0.0:
            continue
        c = _colour(P, k)
        for i in _bulbs(ctx, P, k, st):
            if e >= lv.get(i, 0.0):
                lv[i] = e
                out[i] = (bg[0] + (c[0] - bg[0]) * e, bg[1] + (c[1] - bg[1]) * e, bg[2] + (c[2] - bg[2]) * e)
    if "ev" in st:
        st["ev"] = keep
    return out


EFFECTS[NAME].check = _check
EFFECTS[NAME].lazy = True          # its 22 settings and their help come with the layer, not the app


# ------------------------------------------------------------ the safety limit, for the app
def most_per_second(P: dict, bpm: float = 120.0, moving: bool = False) -> float:
    """The most flashes a second these settings can ask for (before Safe strobe and the frame
    rate). moving: the Flashes-per-second setting moves by itself (it can reach its top)."""
    sync = P.get("sync", "free running")
    rate = 25.0 if moving else float(P.get("rate", 2.0))
    if sync == "to the beat":
        return PER_BEAT.get(P.get("per_beat", "1"), 1.0) * bpm / 60.0
    if sync in ("on kicks", "on snares"):
        return math.inf                               # drums can come faster than 3 a second
    j = float(P.get("jitter", 0.0)) if sync == "free running" else 0.0
    return rate / max(0.1, 1.0 - 0.9 * j)


def risky(P: dict, bpm: float = 120.0, moving: bool = False) -> bool:
    """Could these settings flash more than 3 times a second without Safe strobe?"""
    return most_per_second(P, bpm, moving) > SAFE_RATE + 1e-9


def fast_layers(scene) -> list:
    """The layers of a playing Scene that flash faster than Safe strobe allows: a strobe with
    the override on and settings that can go over 3 a second."""
    out = []
    for L in getattr(scene, "layers", None) or ():
        if getattr(L, "effect", None) != NAME or not L.enabled:
            continue
        P = L.resolved
        if P.get("unsafe_ok") and risky(P, 120.0, "rate" in (L.mod or {})):
            out.append(L)
    return out


def make_safe(d):
    """A copy of a scene's JSON with every strobe's override taken off (the visitor page and
    the celebrations play looks this way). Anything that isn't a scene comes back as it is."""
    if not isinstance(d, dict) or not isinstance(d.get("layers"), list):
        return d
    if not any(isinstance(L, dict) and L.get("effect") == NAME and isinstance(L.get("params"), dict)
               and "unsafe_ok" in L["params"] for L in d["layers"]):
        return d
    d = copy.deepcopy(d)
    for L in d["layers"]:
        if isinstance(L, dict) and L.get("effect") == NAME and isinstance(L.get("params"), dict):
            L["params"].pop("unsafe_ok", None)
    return d


def make_safe_live(scene) -> int:
    """Take the override off every strobe layer of a playing Scene, in place (the next frame
    is safe). Returns how many layers changed."""
    n = 0
    for L in getattr(scene, "layers", None) or ():
        if getattr(L, "effect", None) == NAME and isinstance(L.params, dict) and L.params.get("unsafe_ok"):
            L.params = {k: v for k, v in L.params.items() if k != "unsafe_ok"}
            L.resolved = L.gen.resolve(L.params)
            n += 1
    return n
