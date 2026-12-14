"""Party and game day: the whole house as one instrument, in time with the music.

    build_drop     Build and drop (Music). A 32-bar loop shaped like a dance track. Groove
                   (bars 1-8): a soft chase along the top roofline, the lowest run
                   breathing at half light, the gable's zigzag dark under a glowing Tip
                   but for a heartbeat that climbs it on each bar. Build (9-20): the
                   zigzag fills row by row from the bottom up, the chase speeds up twice,
                   the lowest run drains to black and the colour gets stronger (but
                   stays under three-quarter light, so the drop has somewhere to go);
                   the last two beats roll a flicker round the Tip alone. Drop (bar 21):
                   a moment of total darkness, a white flash on every bulb, then full
                   colour: the porch and garage flood, the roofline runs bright with
                   white-hot dashes and the zigzag kicks to white on every beat. Chase
                   speeds are set in bulbs a second and the dashes spaced so none passes
                   a bulb more than 3 times a second (a quarter of the slowest frame
                   rate), so they move rather than shimmer. Release (29-32): the rooflines go
                   back to the groove from their ends inward. Each loop moves on to the
                   next pair of colours and the next of three risers (rows rise; the chase
                   closes in on the gable from both ends; the lowest run drains from its
                   highest point back to its start).
    call_response  Call and response (Music). The roof calls, the porch answers. A
                   16-step rhythm (12 patterns, a new one every 4 bars) is played as stabs:
                   bar 1 the top roofline fires dashes that leave the gable and run outward
                   both ways; bar 2 the lowest run answers with the same rhythm in soft
                   blocks travelling the other way (inward, and up any peak of its own);
                   bar 3 the call again with one step changed (the zigzag's bottom rows
                   glow throughout and echo every stab); bar 4 everyone: both
                   rooflines, the zigzag blooming row by row up to the Tip, the Tip flashing
                   on beat 3, and a white hit on the whole house on the next downbeat. Every
                   16 bars one step of the rhythm changes for good; every 64 bars the
                   colours change key; now and then the bar before the tutti is a full rest.
    stadium_wave   Stadium wave (Across the house, 2D). The crowd wave goes round the
                   house three times, faster each lap and turning round each time: the top
                   roofline rises first, the zigzag stands up column by column (bottom row
                   first), and the porch and garage below glow a moment after the roof
                   passes over them, with glitter in the wake. Then the stands erupt (north
                   half and south half trade the team colours on the beat, with white
                   glitter) and settle to a deep blue with the gable outline in orange.
                   The band of standing crowd is about a fifth of the house wide at every
                   speed, and the stands stay lit between waves.
                   When our team scores (live scores) or "Celebrate now" is switched, the
                   house cheers: six seconds of the team colours trading places with a
                   white frame between, then one white wave across everything.
    tug_of_war     Tug of war (Across the house, 2D). Two colours fight for the house. The
                   front between them is a heavy spring-loaded rope: every second or three
                   (or on every fourth beat with music, harder on a heavy bass) one side
                   shoves, and you see the shove travel from that team's end to the front
                   before the front lurches. The front frays into fingers when it moves
                   fast and sparks along the seam; each side's end zone on the lowest run
                   flashes when its team pushes past the middle. On a score (or "Celebrate
                   now") with a winner set, the winner floods the whole house, a white
                   flash, a pulse of the winner's colour from the gable apex outward, and
                   back to the middle; with no winner it never ends.

Parts of the house are found from the geometry, never from run names: the top roofline is
the highest roofline chain (the Eaves here), the lowest run is the lowest chain (the
Accent along the porch and garage), the zigzag and its Tip rows come from hexcanvas.true,
the gable from dusk_depth.apex_point. On a house with only rooflines the zigzag parts are
simply left out (and with a single roofline, call and response answers on it); a target with
no roofline or zigzag at all (a bulb or two) is treated as one short line; any bulb that
belongs to none of these takes the colour of its nearest neighbour that does.

Timing: all four take their beat from goveelights.audio.pulse with the layer's beat count
(ctx.beats, which the scene glides onto the music's beat grid while the phone listens) and
keep the master tempo otherwise, so previews and tests are exact. Bars are counted from the
beat count (4 beats a bar), never from the wall clock, starting at the bar the layer came on in
(so "Start at bar" opens where it says on the house too). The beat grid only carries the beat's
phase, not where the music's bar starts, so with music the drop lands on a beat of the music but
not necessarily its downbeat. Memory lives in the state dict, all
randomness is seeded, and no whole-house flash ever repeats faster than 3 times a second.
"""
from __future__ import annotations

import math
import random

from .. import livedata
from ..audio import pulse
from ..color import BLACK, hash01
from ..effects import Param, frame_effect
from ..effects import Tone
from . import dusk_depth, hexcanvas as hx, scrolltext, showpieces
from .music import _new_beat

WHITE = (1.0, 1.0, 1.0)
MAX_DT = 0.1
FLASH_HZ = 3.0                         # no whole-house flash repeats faster than this
GAMMA = 2.8                            # output gamma: a decay of the LIGHT with time constant tau
                                       # is a decay of the 0..1 value with tau * GAMMA


# ====================================================================== small helpers
def _mix(a, b, f):
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f)


def _sc(c, v):
    return (c[0] * v, c[1] * v, c[2] * v)


def _mx(a, b):
    return (a[0] if a[0] > b[0] else b[0], a[1] if a[1] > b[1] else b[1], a[2] if a[2] > b[2] else b[2])


def _smooth(x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    return x * x * (3 - 2 * x)


def _clamp01(x):
    return 0.0 if x < 0 else (1.0 if x > 1 else x)


def _dt(ctx):
    d = ctx.dt or 0.0
    if not (d > 0) or d != d:
        return 0.0
    return min(MAX_DT, d)


def _desat(c, s):
    """Colour c at saturation s (0 = white of the same brightness, 1 = as is)."""
    m = max(c)
    return (m + (c[0] - m) * s, m + (c[1] - m) * s, m + (c[2] - m) * s)


def _fade(age):
    """A stab's overall life: full for 0.6 s, gone by 1.1 s (the window looked back on), so
    the call is over before the answer starts."""
    return 1.0 - _smooth((age - 0.6) / 0.5)


def _noise1(seed, x):
    """Smooth 1D value noise in -1..1."""
    xi = math.floor(x)
    f = _smooth(x - xi)
    a, b = hash01(seed, xi, 17), hash01(seed, xi + 1, 17)
    return (a + (b - a) * f) * 2.0 - 1.0


class _NoAudio:
    """A ctx stand-in without the music (the 'master tempo' choice)."""
    def __init__(self, ctx):
        self.clock, self.bpm, self.audio = ctx.clock, ctx.bpm, None


# ====================================================================== geometry
def _chain_info(layout, pth, apex_x):
    """One roofline chain, north end first: bulbs, arc length, its peaks, its goal (the
    point under/at the main gable apex) and each bulb's distance from that goal."""
    px = layout.pixels
    order, s = list(pth.order), list(pth.s)
    if px[order[0]].x < px[order[-1]].x:                       # north (larger x) first
        ln = pth.length
        order, s = order[::-1], [ln - v for v in s[::-1]]
    xs = [px[i].x for i in order]
    ys = [px[i].y for i in order]
    base = min(ys)
    peaks, k, n = [], 0, len(order)
    while k < n:                                               # raised stretches with their tops
        if ys[k] > base + 0.5:
            j = k
            while j + 1 < n and ys[j + 1] > base + 0.5:
                j += 1
            top = max(range(k, j + 1), key=lambda q: ys[q])
            if ys[top] - base >= 1.5:
                peaks.append({"k0": k, "k1": j, "top": top, "s": s[top], "x": xs[top], "y": ys[top]})
            k = j + 1
        else:
            k += 1
    near = min(range(n), key=lambda q: abs(xs[q] - apex_x))
    main = None
    for pk in peaks:
        if abs(pk["x"] - apex_x) < 6.0 and (main is None or abs(pk["x"] - apex_x) < abs(main["x"] - apex_x)):
            main = pk
    goal_k = main["top"] if main else near
    return {"order": order, "s": s, "x": xs, "y": ys, "len": s[-1] if s else 0.0, "peaks": peaks,
            "main": main, "goal": s[goal_k], "near": s[near],
            "raised": set(order[main["k0"]:main["k1"] + 1]) if main else set(),
            "mean_y": sum(ys) / max(1, n)}


class _Line:
    """A stand-in for a geometry path: bulbs in order with their arc length."""
    def __init__(self, order, s):
        self.order, self.s, self.length = order, s, (s[-1] if s else 0.0)


def _line(layout, idx):
    """The target's bulbs as one chain, sorted along x, for targets with no roofline."""
    px = layout.pixels
    order = sorted(idx, key=lambda i: (px[i].x, px[i].y, i))
    s, acc = [0.0], 0.0
    for a, b in zip(order, order[1:]):
        acc += math.hypot(px[b].x - px[a].x, px[b].y - px[a].y)
        s.append(acc)
    return _Line(order, s)


def _regions(ch, own_peaks: bool):
    """Per bulb of a chain: (goal s, distance from it, the farthest distance on its side of
    that goal). With own_peaks, bulbs on a peak of the chain belong to that peak's top."""
    s, n = ch["s"], len(ch["order"])
    reg = [None] * n
    for k in range(n):
        g = ch["goal"]
        rid = -1
        if own_peaks:
            for pi, pk in enumerate(ch["peaks"]):
                if pk["k0"] <= k <= pk["k1"]:
                    g, rid = pk["s"], pi
                    break
        reg[k] = [g, abs(s[k] - g), (rid, s[k] >= g)]
    far = {}
    for r in reg:
        far[r[2]] = max(far.get(r[2], 0.0), r[1])
    return [(g, d, max(1.0, far[key])) for g, d, key in reg]


def _geometry(ctx):
    key = ("party_gameday", showpieces._sig(ctx))
    G = ctx.cache.get(key)
    if G is None:
        G = ctx.cache[key] = _build(ctx.layout, ctx.idx)
    return G


def _build(layout, idx):
    px = layout.pixels
    idx = list(idx)
    sel = set(idx)
    apex_x, apex_y = dusk_depth.apex_point(layout, idx)
    hc = hx.true(layout, idx)
    rows, tip_rows = [], []
    if hc is not None:
        for rw in hc.rows:
            r = [c.i for c in rw.cells if c.i is not None and c.i in sel]
            if r:
                rows.append(r)
                tip_rows.append(bool(rw.tip))
    zig = {i for r in rows for i in r}
    paths = showpieces._roof_chains(layout, [i for i in idx if i not in zig])
    if not paths and not rows and idx:                         # a few bulbs, or all in one spot
        paths = [_line(layout, idx)]
    chains = sorted((_chain_info(layout, p, apex_x) for p in paths), key=lambda c: -c["mean_y"])
    top = chains[:1] + (chains[1:-1] if len(chains) > 2 else [])
    low = chains[-1] if len(chains) >= 2 else None
    for c in top:
        c["reg"] = _regions(c, False)
    if low is not None:
        low["reg"] = _regions(low, True)
    crown = [i for r, t in zip(rows, tip_rows) if t for i in r] or (rows[-1] if rows else [])
    placed = zig | {i for c in chains for i in c["order"]}
    rest = [i for i in idx if i not in placed]
    copy_from = {}
    if placed:
        pl = list(placed)
        for i in rest:
            p = px[i]
            copy_from[i] = min(pl, key=lambda j: (px[j].x - p.x) ** 2 + (px[j].y - p.y) ** 2)
    xs = [px[i].x for i in idx] or [0.0]
    x0, x1 = min(xs), max(xs)
    return {"idx": idx, "apex_x": apex_x, "apex_y": apex_y, "rows": rows, "tip_rows": tip_rows,
            "crown": crown, "crown_set": set(crown), "top": top, "low": low, "rest": rest,
            "copy": copy_from, "xmin": x0, "xmax": x1, "width": max(1.0, x1 - x0)}


def _finish(frame, G):
    """Bulbs outside every role take their nearest placed neighbour's colour; clamp."""
    for i, j in G["copy"].items():
        frame[i] = frame[j]
    for i in G["idx"]:
        r, g, b = frame[i]
        if not (0.0 <= r <= 1.0 and 0.0 <= g <= 1.0 and 0.0 <= b <= 1.0):
            frame[i] = (_clamp01(r), _clamp01(g), _clamp01(b))
    return frame


# ====================================================================== timing
def _beat_clock(ctx, P, st, follow=True, loop_bars=None):
    """(beat count, seconds per beat, pulse dict). With 'follow' the layer's beat count
    (glided onto the music while it plays), else the master tempo alone.

    Bars count from when the layer came on: the engine's clock (and so the layer's first
    beat count) is the time since the engine started, so the first frame stores the bar
    it fell in ('b0') and counts from there, keeping the beat phase. start_bar is then
    where the effect opens, on the house as in a preview; with loop_bars it wraps."""
    bpm = max(20.0, float(ctx.bpm or 120.0))
    sb = int(P.get("start_bar", 1)) - 1
    if loop_bars:
        sb %= loop_bars
    off = sb * 4
    if follow:
        b = ctx.beats if ctx.beats is not None else ctx.clock * bpm / 60.0
        if "b0" not in st:
            st["b0"] = math.floor(b / 4.0) * 4.0
        b -= st["b0"]
        src = ctx
        a = getattr(ctx, "audio", None)
        spb = 60.0 / bpm
        if a and a.get("bpm") and a.get("presence", 0.0) >= 0.5:
            spb = 60.0 / max(20.0, float(a["bpm"]))
    else:
        if "mb" not in st:
            st["mb"] = 0.0
        else:
            st["mb"] += _dt(ctx) * bpm / 60.0
        b = st["mb"]
        src = _NoAudio(ctx)
        spb = 60.0 / bpm
    B = b + off + 1e-7                    # a hair past a whole beat counts as on it
    m = pulse(src, 0.22, True, B)
    return B, spb, m


def _once(st, key, tag) -> bool:
    """True the first time this tag is seen for key (a guaranteed single frame)."""
    if st.get(key) != tag:
        st[key] = tag
        return True
    return False


# ====================================================================== build and drop
PARTY5 = ["#ff00a0", "#00e5ff", "#ffa000", "#8a2cff", "#ff1020"]


def _bd_sections(loop_bars):
    g, b, d, r = (4, 6, 4, 2) if loop_bars <= 16 else (8, 12, 8, 4)
    return 4 * g, 4 * (g + b), 4 * (g + b + d), 4 * (g + b + d + r)


CHASE_BPB = (8.0, 14.0, 22.0, 24.0)     # dash speed in bulbs a beat: groove, build x2, x3, drop
CHASE_MAX = 60.0                        # bulbs a second, whatever the tempo
SLOWEST_FPS = 12.0                      # the frame governor's lowest rate


def _chase_speed(stage, spb):
    """(speed in bulbs/s, spacing between dashes in bulbs) for a chase stage. A dash passes
    each bulb speed/spacing times a second; that is kept to a quarter of the slowest frame
    rate the engine drops to, so a fast chase reads as motion, not shimmer (temporal
    aliasing), at 20, 15 or 12 fps and at any tempo."""
    speed = min(CHASE_MAX, CHASE_BPB[stage] / max(0.1, spb))
    return speed, max(8.0, speed / (0.25 * SLOWEST_FPS))


def _dash(d, pos, spacing, tail, outward=True):
    """Dashes every `spacing` bulbs whose heads are `pos` bulbs along (moving away from the
    goal, or toward it): 1 at a head, fading over `tail` bulbs behind it, with a 0.7-bulb
    soft leading edge. 0..1."""
    b = (pos - d) % spacing if outward else (d + pos) % spacing     # bulbs behind the next head
    if b < tail:
        return (1.0 - b / tail) ** 1.6
    ahead = spacing - b
    return 1.0 - ahead / 0.7 if ahead < 0.7 else 0.0


@frame_effect("build_drop", "Build and drop", [
    Param("colors", "colors", PARTY5, help="each loop takes the next two colours"),
    Param("tempo_mode", "choice", "follow the music", options=["follow the music", "master tempo"],
          help="follow the music the phone hears, or keep the master tempo"),
    Param("loop_bars", "choice", "32", options=["16", "32"], help="bars in one loop (the build and drop halve with 16)"),
    Param("start_bar", "int", 20, "Start at bar", 1, 32, 1,
          help="the bar of the loop it opens on when it comes on (counted round again in a 16-bar loop)"),
    Param("glitter", "number", 0.0, "Glitter in the drop", 0, 1, 0.05, help="white sparks over everything in the drop"),
    Param("seed", "int", 1, "Seed", 0, 9999, 1),
    Tone("flash_color", "#ffffff", "Flash colour", "the flash before the drop, the white-hot dash heads and the glitter"),
], "A dance track's shape on the house: a groove, a build that fills the gable row by row and "
   "speeds up the roofline while the porch drains to black, a beat of darkness, a white flash and a "
   "full-colour drop, then a release back to the groove.", group="Music")
def build_drop(t, ctx, P, st):
    hot = P.get("flash_color", WHITE)
    G = _geometry(ctx)
    frame = [BLACK] * ctx.layout.n
    lb = 16 if P["loop_bars"] == "16" else 32
    B, spb, m = _beat_clock(ctx, P, st, P["tempo_mode"] == "follow the music", lb)
    g_end, drop, d_end, L = _bd_sections(lb)
    loop = math.floor(B / L)
    Bl = B - loop * L
    cols = P["colors"] or [(1.0, 0.0, 0.6), (0.0, 0.9, 1.0)]
    A = cols[(2 * loop) % len(cols)]
    Bc = cols[(2 * loop + 1) % len(cols)]
    riser = loop % 3
    beat = m["beat"]
    blk = 1.0 if spb <= 0.6 else 0.5                     # the silence before the drop (beats)
    secs_in_drop = (Bl - drop) * spb

    # ---- the drop's blackout and flash: every bulb together (only as the drop starts, so
    # coming on or scrubbing into the middle of the drop never flashes)
    if drop - blk <= Bl < drop:
        return frame
    if drop <= Bl < d_end and (secs_in_drop < 0.06 or (secs_in_drop < 0.3 and _once(st, "flash", loop))):
        st["flash"] = loop
        for i in G["idx"]:
            frame[i] = hot
        return frame

    section = "groove" if Bl < g_end else "build" if Bl < drop else "drop" if Bl < d_end else "release"
    p_build = _clamp01((Bl - g_end) / max(1.0, drop - g_end)) if section == "build" else (
        1.0 if section in ("drop", "release") else 0.0)
    sat = 0.55 + 0.45 * p_build ** 1.5
    bright = 0.55 + 0.2 * p_build ** 1.2                 # tops out at 0.75: the drop has headroom
    kick_ok = spb >= 1.0 / FLASH_HZ                      # zigzag kicks on every beat up to 180 bpm
    kick = beat if kick_ok or math.floor(B) % 2 == 0 else 0.0

    # ---- chase stage, speed and where its dashes are
    if section == "groove":
        stage, ph0 = 0, 0.0
    elif section == "build":
        third = (drop - g_end) / 3.0
        k3 = min(2, int((Bl - g_end) // third))
        stage, ph0 = k3, g_end + k3 * third
    elif section == "drop":
        stage, ph0 = 3, drop
    else:
        stage, ph0 = 0, d_end
    speed, spacing = _chase_speed(stage, spb)
    pos = (Bl - ph0) * speed * spb
    tail = min(0.6 * spacing, max(3.0, 0.15 * speed))
    g_speed, g_spacing = _chase_speed(0, spb)
    inward = section == "build" and riser == 1

    groove_top = _desat(A, 0.55)
    rel = _clamp01((Bl - d_end) / max(1.0, L - d_end)) if section == "release" else 0.0

    # ---- top roofline(s)
    for ch in G["top"]:
        for k, i in enumerate(ch["order"]):
            g, d, far = ch["reg"][k]
            if section == "groove":
                v = _dash(d, pos, spacing, tail)
                c = _sc(groove_top, 0.45 + 0.5 * v)
            elif section == "build":
                v = _dash(d, pos, spacing, tail, not inward)
                c = _sc(_desat(A, sat), (0.5 + 0.5 * v) * bright)
            else:
                v = _dash(d, pos if section == "drop" else (Bl - drop) * speed * spb, spacing, tail)
                cd = _sc(_mix(A, hot, 0.8 * v * v), 0.62 + 0.38 * v)          # white-hot heads
                if section == "release":
                    edge = d / far                                   # 1 at the ends
                    back = _smooth((rel * 1.25 - (1.0 - edge)) / 0.25)
                    vg = _dash(d, (Bl - d_end) * g_speed * spb, g_spacing, 3.0)
                    c = _mix(cd, _sc(groove_top, 0.45 + 0.5 * vg), back)
                else:
                    c = cd
            frame[i] = c

    # ---- lowest run
    low = G["low"]
    if low is not None:
        breath = 0.525 + 0.075 * math.cos(2 * math.pi * (Bl % 4) / 4.0)
        gl = _sc(_desat(Bc, 0.75), breath)
        hi_s = max(low["peaks"], key=lambda q: q["y"])["s"] if low["peaks"] else low["s"][-1]
        reach = max(hi_s, low["len"] - hi_s, 1.0)
        for k, i in enumerate(low["order"]):
            if section == "groove":
                c = gl
            elif section == "build":
                drain = _clamp01(p_build / 0.8)
                if riser == 2:                                       # darkness spreads from the top
                    dd = abs(low["s"][k] - hi_s) / reach
                    lvl = 1.0 - _smooth((drain * 1.3 - dd) / 0.3)
                else:
                    lvl = (1.0 - drain) ** 1.5
                c = _sc(gl, lvl)
            else:
                cd = _sc(_mix(Bc, hot, 0.3 * beat), 0.85 + 0.15 * beat)
                if section == "release":
                    g, d, far = low["reg"][k]
                    s = low["s"][k]
                    edge = max(s, low["len"] - s) / max(1.0, low["len"])  # 1 at the ends, 0.5 mid
                    back = _smooth((rel * 1.25 - (1.0 - edge) * 2.0) / 0.25)
                    c = _mix(cd, gl, back)
                else:
                    c = cd
            frame[i] = c

    # ---- the zigzag and its Tip
    rows = G["rows"]
    nr = len(rows)
    if nr:
        crown = G["crown_set"]
        iv = min(4.0, max(1.0, (drop - g_end - 2) / max(1, nr)))
        glow = _sc(A, 0.5)
        bar_age = (Bl % 4.0) * spb                                   # a heartbeat up the gable each bar
        roll = math.floor((Bl - (drop - 2)) * spb * 7.0)              # the Tip's flicker: 7 steps a second
        for r, row in enumerate(rows):
            on_at = drop - 2 - (nr - r) * iv
            fade_top = 0.0
            if section == "release":                                 # rows go out from the top
                fade_top = _smooth((rel * (nr + 2) - (nr - 1 - r)) / 1.5)
            rc = _mix(A, Bc, r / max(1, nr - 1))
            ha = bar_age - 0.07 * r
            rest = _sc(A, 0.6 * (1.0 - 0.5 * r / max(1, nr - 1)) * math.exp(-ha / 0.45)) if ha >= 0 else BLACK
            for i in row:
                if section == "groove":
                    c = glow if i in crown else rest
                elif section == "build":
                    lit = _smooth((Bl - on_at) / 0.5)
                    c = _sc(_desat(rc, sat), lit * bright)
                    if i in crown:
                        if Bl >= drop - 2:                           # the flicker roll, Tip only
                            ci = G["crown"].index(i)
                            c = hot if (roll + ci) % 3 == 0 else _sc(rc, 0.25)
                        elif lit < 1.0:
                            c = _mx(c, glow)
                else:
                    tau = 0.34 - 0.025 * r
                    age = (Bl % 1.0) * spb
                    kv = math.exp(-age / max(0.08, tau)) if kick else 0.0
                    if i in crown:
                        c = _sc(_mix(rc, hot, 0.45 + 0.55 * kv), 0.75 + 0.25 * kv)
                    else:
                        c = _sc(_mix(rc, hot, 0.6 * kv), 0.6 + 0.4 * kv)
                    if fade_top > 0:
                        c = _mix(c, glow if i in crown else rest, fade_top)
                frame[i] = c

    # ---- champagne glitter in the drop
    gl = P["glitter"]
    if gl > 0 and section == "drop":
        slot = math.floor(secs_in_drop / 0.09)
        fr = secs_in_drop / 0.09 - slot
        dens = 0.1 * gl
        sd = P["seed"]
        for i in G["idx"]:
            if hash01(i, slot, sd, 3) < dens:
                frame[i] = _mix(frame[i], hot, 1.0 - fr)
    return _finish(frame, G)


# ====================================================================== call and response
PAT16 = ["X..X..X...X.X...", "X..X..X.X..X....", "X.X..X.X..X.X...", "X...X.X...X.X.X.",
         "X..X...X..X..X..", "X.XX..X...X..X..", "X..X..X..X..X.X.", "XX..X..X.X..X...",
         "X...X..X..X.X...", "X.X.X..X...X..X.", "X..X.X..X..X.X..", "X.....X.X.X..X.."]
PAT12 = ["X..X..X..X..", "X.XX..X.XX..", "X..X.XX..X..", "X.X.X.X..X..",
         "XX.X..X..XX.", "X..XX.X..X.X", "X.XX.X..X...", "X..X..XX.X..",
         "XX..X.X..X..", "X...XXX..X..", "X.X..X.X.X..", "X..X.X..XXX."]


def _cr_motif(st, seed, phrase, steps):
    """The phrase's rhythm as a set of steps: a library pattern (a new one each phrase)
    with the mutations so far (one step flips for good every 4 phrases)."""
    cache = st.setdefault("motif", {})
    if phrase in cache:
        return cache[phrase]
    lib = PAT16 if steps == 16 else PAT12
    base = {k for k, ch in enumerate(lib[(seed * 7 + 5 * phrase) % len(lib)]) if ch == "X"}
    epoch = phrase // 4
    mut = st.get("mut")
    if not mut or mut[0] > epoch:
        mut = (0, frozenset())
    e, mask = mut
    mask = set(mask)
    while e < epoch:
        e += 1
        f = 1 + int(hash01(seed, e, 61) * (steps - 1))
        mask ^= {f}
    st["mut"] = (e, frozenset(mask))
    motif = base ^ mask
    if len(motif) < 3:
        motif = base
    if len(cache) > 6:
        cache.clear()
    cache[phrase] = motif
    return motif


@frame_effect("call_response", "Call and response", [
    Param("color_call", "color", "#ff00a0", "Call (top roofline)"),
    Param("color_answer", "color", "#00e5ff", "Answer (lowest run)"),
    Param("color_tutti", "color", "#ffffff", "Everyone (gable bloom and hits)"),
    Param("colors", "colors", [], help="optional call/answer pairs: every 64 bars the next pair (a key change)"),
    Param("swing", "number", 0.0, "Swing", 0, 0.3, 0.01, help="delays every other 16th"),
    Param("meter", "choice", "4/4", options=["4/4", "12/8 reel"], help="12/8 reel: three steps a beat (jigs and reels)"),
    Param("ember", "number", 0.4, "Gable ember", 0, 0.6, 0.01,
          help="glow of the zigzag's bottom rows between tuttis (they also echo each stab)"),
    Param("tempo_mode", "choice", "follow the music", options=["follow the music", "master tempo"]),
    Param("start_bar", "int", 4, "Start at bar", 1, 64, 1, help="4 starts on the everyone-plays bar"),
    Param("seed", "int", 1, "Seed", 0, 9999, 1),
    Tone("flash_color", "#ffffff", "Flash colour", "the whole-house hit after a tutti, the stabs' bright edge and the crown"),
], "The roof calls and the porch answers: a rhythm fired as dashes out from the gable along the top "
   "roofline, answered by soft blocks on the lowest run, then everyone together with the gable blooming "
   "up to the Tip.", group="Music")
def call_response(t, ctx, P, st):
    hot = P.get("flash_color", WHITE)
    G = _geometry(ctx)
    frame = [BLACK] * ctx.layout.n
    B, spb, m = _beat_clock(ctx, P, st, P["tempo_mode"] == "follow the music")
    reel = P["meter"] == "12/8 reel"
    spbs = 3 if reel else 4                          # steps a beat
    steps = 4 * spbs                                 # steps a bar
    seed = P["seed"]
    bar = math.floor(B / 4)
    role = bar % 4
    phrase = bar // 4
    pairs = P["colors"]
    ca, cb, ct = P["color_call"], P["color_answer"], P["color_tutti"]
    if len(pairs) >= 2:
        k = (bar // 64) % (len(pairs) // 2)
        ca, cb = pairs[2 * k], pairs[2 * k + 1]

    def rest_bar(br):
        return br % 4 == 2 and hash01(seed, br // 4, 71) < 0.10

    if rest_bar(bar):
        return frame
    # ---- the whole-house white hit on the downbeat after a tutti (once a phrase)
    secs_in_bar = (B - bar * 4) * spb
    if role == 0 and bar > 0:
        first = _once(st, "hit", bar) and secs_in_bar < 0.25     # never missed at a low frame rate
        if secs_in_bar < 0.1 or first:
            for i in G["idx"]:
                frame[i] = _mix(ct, hot, 0.5)
            return frame

    # ---- the stabs heard in the last 1.1 s
    window = 1.1 / spb
    k_hi = math.floor(B * spbs)
    k_lo = math.floor((B - window) * spbs)
    sw = P["swing"] if not reel else 0.0
    calls, answers = [], []
    for k in range(max(0, k_lo), k_hi + 1):
        br = k // steps
        stp = k % steps
        tb = k / spbs + (sw / spbs if stp % 2 else 0.0)
        age = (B - tb) * spb
        if age < 0:
            continue
        rl = br % 4
        if rest_bar(br):
            continue
        motif = _cr_motif(st, seed, br // 4, steps)
        if rl == 2:                                  # the call again, one step changed
            v = 1 + int(hash01(seed, br // 4, 67) * (steps - 1))
            motif = motif ^ {v}
        if stp not in motif:
            continue
        acc = 1.0 if stp % spbs == 0 else 0.8
        drift = (0.5 - (stp + steps * (rl // 2)) / (2.0 * steps)) * 8.0   # north -> south over the phrase
        if rl in (0, 2, 3):
            calls.append((age, acc, drift))
        if rl in (1, 3):
            answers.append((age, acc))
    music = 0.75 + 0.25 * max(m["level"], m["beat"]) if m["music"] > 0.5 else 1.0

    # ---- the call: dashes out from the gable both ways along the top roofline
    v_call = 45.0
    for ch in G["top"]:
        for kk, i in enumerate(ch["order"]):
            s = ch["s"][kk]
            best = 0.0
            for age, acc, drift in calls:
                tau = age - abs(s - ch["goal"] - drift) / v_call
                if tau >= 0:
                    e = math.exp(-tau / (0.12 * GAMMA)) * acc * _fade(age)
                    if e > best:
                        best = e
            if best > 0.004:
                frame[i] = _sc(_mix(ca, hot, 0.4 * best * best), best * music)
    # ---- the answer: soft blocks inward along the lowest run (and up its own peaks); on a
    # target with a single roofline the roofline answers itself, travelling inward
    low = G["low"]
    for ach in ([low] if low is not None else G["top"]):
        v_ans = 32.0
        for kk, i in enumerate(ach["order"]):
            g, d, far = ach["reg"][kk]
            dq = math.ceil(d / 3.0) * 3.0
            best = 0.0
            for age, acc in answers:
                tau = age - (far - min(far, dq)) / v_ans
                if tau >= 0:
                    e = math.exp(-tau / (0.3 * GAMMA)) * acc * _fade(age)
                    if e > best:
                        best = e
            if best > 0.004:
                frame[i] = _mx(frame[i], _sc(cb, best * music))
    # ---- the zigzag: an ember in its bottom rows that echoes each stab (the call's colour
    # in a call bar, the answer's in an answer bar), the tutti bloom and the Tip's flash
    rows = G["rows"]
    if rows:
        echo, ec = 0.0, ca
        for age, acc, drift in calls:
            echo = max(echo, math.exp(-age / (0.12 * GAMMA)) * acc)
        for age, acc in answers:
            e = math.exp(-age / (0.3 * GAMMA)) * acc
            if e > echo:
                echo, ec = e, cb
        ember = P["ember"]
        for r, row in enumerate(rows[:2]):
            lv = ember * (1.0 - 0.25 * r)
            c = _mix(_sc(ca, lv), _sc(ec, lv + (0.7 - 0.2 * r - lv) * echo), min(1.0, 2.0 * echo))
            for i in row:
                frame[i] = c
        if role == 3:
            bar_start = bar * 4
            for r, row in enumerate(rows):
                on = bar_start + r / spbs
                age = (B - on) * spb
                if age < 0:
                    continue
                v = math.exp(-age / 0.7)
                c = _sc(_mix(ca, ct, r / max(1, len(rows) - 1)), 0.25 + 0.75 * v)
                for i in row:
                    frame[i] = _mx(frame[i], c)
            age3 = (B - (bar_start + 2)) * spb
            if age3 >= 0:
                v = math.exp(-age3 / 0.22)
                for i in G["crown"]:
                    frame[i] = _mix(frame[i], hot, v)
    return _finish(frame, G)


# ====================================================================== shared: scores
def _score_up(st, P, dt) -> bool:
    """True on the frame our team's score goes up (live scores, as the scrolling text
    reads them), and on every switch of the 'Celebrate now' setting."""
    fired = False
    cel = bool(P.get("celebrate"))
    prev = st.get("cel_param")
    if (prev is None and cel) or (prev is not None and prev != cel):
        fired = True
    st["cel_param"] = cel
    if P.get("use_scores", True):
        game = livedata.current_game(scrolltext._now())
        extra = {}
        if game:
            extra["score_key"] = (game.get("id"), game.get("score"), game.get("opp_score"))
        sub = st.setdefault("score", {})
        before = sub.get("flash", 0.0)
        scrolltext._score_events(sub, extra, {"border_color": (1.0, 1.0, 1.0)}, dt)
        if sub.get("flash", 0.0) > before + 1e-9:
            fired = True
    return fired


# ====================================================================== stadium wave
LAP_SPEEDS = (12.0, 18.0, 26.0)
RISE, HOLD, FALL = 0.15, 0.3, 0.5
BAND = 0.22                            # the standing crowd: this share of the house's width
LAP_GAP = 0.5                          # seconds between one lap leaving and the next arriving
ERUPT, SETTLE = 5.0, 2.0
CHEER, CHEER_HZ = 6.0, 2.5
REST, REST_OUTLINE = 0.42, 0.6         # the stands between waves: lit, not dark


def _wave_env(tau, hold=HOLD):
    if tau < 0:
        return 0.0
    if tau < RISE:
        return tau / RISE
    if tau < RISE + hold:
        return 1.0
    if tau < RISE + hold + FALL:
        return 1.0 - (tau - RISE - hold) / FALL
    return 0.0


def _hold(G, v):
    """How long each bulb stays up so the standing band is about BAND of the house wide."""
    return max(HOLD, BAND * G["width"] / v - RISE - 0.5 * FALL)


def _laps(G, P):
    """[(start, speed, duration, hold)] for each lap, and the time they all take."""
    span = G["width"] + 4.0
    out, t0 = [], 0.0
    for k in range(int(P["laps"])):
        v = (LAP_SPEEDS[k] if k < 3 else LAP_SPEEDS[-1] + 8.0 * (k - 2)) * P["speed"]
        hold = _hold(G, v)
        dur = span / v + 0.35 + RISE + hold + FALL + LAP_GAP
        out.append((t0, v, dur, hold))
        t0 += dur
    return out, t0


@frame_effect("stadium_wave", "Stadium wave", [
    Param("color_a", "color", "#fb4f14", "Wave colour"),
    Param("color_b", "color", "#1040ff", "Second team colour"),
    Param("rest_color", "color", "#1040ff", "Between waves"),
    Param("laps", "int", 3, "Laps", 1, 6, 1, help="waves before the stands erupt; each one faster"),
    Param("speed", "number", 1.0, "Speed", 0.5, 2.0, 0.05),
    Param("start", "number", 0.0, "Start (s into the cycle)", 0, 60, 0.5),
    Param("celebrate", "bool", False, "Celebrate now", help="plays the touchdown cheer now (and each time it's switched)"),
    Param("use_scores", "bool", True, "Cheer on our scores", help="cheer when our team scores (live scores)"),
    Param("seed", "int", 1, "Seed", 0, 9999, 1),
    Tone("flash_color", "#ffffff", "Flash colour", "the crest of each wave, its sparkles and the flashes as the stands erupt"),
], "The crowd wave goes round the house: the roofline rises, the gable stands up column by column and "
   "the porch glows after it; three laps, faster each time, then the stands erupt in the team colours.",
   group="Across the house (2D)")
def stadium_wave(t, ctx, P, st):
    hot = P.get("flash_color", WHITE)
    G = _geometry(ctx)
    frame = [BLACK] * ctx.layout.n
    dt = _dt(ctx)
    B, spb, m = _beat_clock(ctx, {"start_bar": 1}, st, True)
    if "T" not in st:                                        # seconds since it came on (+ start)
        st["T"] = P["start"]
    if _score_up(st, P, dt):
        st["cheer"] = 0.0
        st["cw"] = 0
    ca, cb, rc = P["color_a"], P["color_b"], P["rest_color"]
    seed = P["seed"]
    px = ctx.layout.pixels
    nr = len(G["rows"])
    x0, x1, ax = G["xmin"], G["xmax"], G["apex_x"]

    def rest(i):
        if i in G["outline"]:
            return _sc(ca, REST_OUTLINE + 0.15 * m["beat"])
        return _sc(rc, REST)

    if "outline" not in G:
        G["outline"] = set().union(*[c["raised"] for c in G["top"]]) if G["top"] else set()
    roles = _roles(G)

    if "cheer" in st:                                        # the touchdown cheer
        ch = st["cheer"]
        st["cheer"] = ch + dt
        if ch < CHEER:
            q = math.floor(ch * CHEER_HZ)
            # one white frame as each switch lands, whatever the frame rate (the governor
            # drops to 15 or 12 fps when the engine runs late)
            white = q >= 1 and ch < CHEER - 0.1 and _once(st, "cw", q)
            c = hot if white else (ca if q % 2 == 0 else cb)
            for i in G["idx"]:
                frame[i] = c
            return _finish(frame, G)
        tw = ch - CHEER
        v = 30.0 * P["speed"]
        span = G["width"] + 4.0
        hold = _hold(G, v)
        if tw < span / v + 0.35 + RISE + hold + FALL + 0.2:
            for i, lag, row in roles:
                tau = tw - (x1 + 2.0 - px[i].x) / v - lag
                if row is None:
                    e = _wave_env(tau, hold)
                else:
                    e = _clamp01(_wave_env(tau - row * 0.08, hold) * nr - row)
                frame[i] = _mix(rest(i), hot, e)
            return _finish(frame, G)
        del st["cheer"]
    else:
        st["T"] += dt
    T = st["T"]
    laps, laps_t = _laps(G, P)
    cyc = laps_t + ERUPT + SETTLE
    c_i = math.floor(T / cyc)
    tc = T - c_i * cyc
    first_ns = c_i % 2 == 0                                   # each cycle starts from the other end
    if tc < laps_t:
        k = max(j for j, lp in enumerate(laps) if lp[0] <= tc)
        t0, v, dur, hold = laps[k]
        tl = tc - t0
        ns = first_ns if k % 2 == 0 else not first_ns
        edge = max(0.05, 1.5 / v)
        slot = math.floor(T * 12)
        for i, lag, row in roles:
            x = px[i].x
            tp = (x1 + 2.0 - x) / v if ns else (x - x0 + 2.0) / v
            tau = tl - tp - lag
            if row is None:
                e = _wave_env(tau, hold)
            else:
                e = _clamp01(_wave_env(tau - row * 0.08, hold) * nr - row)
            c = _mix(rest(i), ca, e)
            if 0 <= tau < edge and e > 0:
                c = hot
            elif 0 <= tau < 1.0 and hash01(i, slot, seed, 5) < 0.2 * (1.0 - tau):
                c = _mx(c, _sc(hot, 0.6 + 0.4 * (1.0 - tau)))
            frame[i] = c
        return _finish(frame, G)
    te = tc - laps_t                                          # the eruption, then settle
    per = 1 if spb >= 1.0 / FLASH_HZ * 1.2 else 2
    q = (math.floor(B) // per) % 2
    k = 1.0 if te < ERUPT else 1.0 - _smooth((te - ERUPT) / SETTLE)
    slot = math.floor(T * 10)
    for i in G["idx"]:
        north = px[i].x > ax
        c = ca if (north == (q == 0)) else cb
        if te < ERUPT and hash01(i, slot, seed, 9) < 0.1:
            c = hot
        frame[i] = _mix(rest(i), c, k)
    return _finish(frame, G)


def _roles(G):
    """[(bulb, lag in s, zigzag row or None)] for the wave: rooflines lead, the lowest run
    follows 0.35 s later, the zigzag stands up row by row."""
    if "wave_roles" not in G:
        out = []
        for c in G["top"]:
            out += [(i, 0.0, None) for i in c["order"]]
        if G["low"] is not None:
            out += [(i, 0.35, None) for i in G["low"]["order"]]
        for r, row in enumerate(G["rows"]):
            out += [(i, 0.0, r) for i in row]
        G["wave_roles"] = out
    return G["wave_roles"]


# ====================================================================== tug of war
@frame_effect("tug_of_war", "Tug of war", [
    Param("color_north", "color", "#fb4f14", "North team"),
    Param("color_south", "color", "#1040ff", "South team"),
    Param("push_every", "number", 2.0, "Shove every (s)", 0.5, 6, 0.1, help="on average, without music"),
    Param("fray", "number", 0.6, "Fray", 0, 1, 0.05, help="how ragged the front gets when it moves fast"),
    Param("winner", "choice", "nobody", options=["nobody", "north", "south"],
          help="who takes the house on a score or on Celebrate now; nobody: it never ends"),
    Param("celebrate", "bool", False, "Celebrate now", help="the winner takes the house now (and each time it's switched)"),
    Param("use_scores", "bool", True, "Win on our scores", help="our team scoring wins it for the winner"),
    Param("tempo_mode", "choice", "follow the music", options=["follow the music", "master tempo"]),
    Param("seed", "int", 1, "Seed", 0, 9999, 1),
    Tone("flash_color", "#ffffff", "Spark and flash colour",
         "the sparks along the front, the shoves' bright bands and the flash when a team wins"),
], "Two colours fight for the house: shoves travel from each team's end to the front, which lurches, "
   "frays and sparks; on a score the winner floods the whole house.", group="Across the house (2D)")
def tug_of_war(t, ctx, P, st):
    hot = P.get("flash_color", WHITE)
    G = _geometry(ctx)
    frame = [BLACK] * ctx.layout.n
    dt = _dt(ctx)
    follow = P["tempo_mode"] == "follow the music"
    B, spb, m = _beat_clock(ctx, {"start_bar": 1}, st, follow)
    seed = P["seed"]
    cn, cs = P["color_north"], P["color_south"]
    x0, x1, xm = G["xmin"], G["xmax"], G["apex_x"]
    px = ctx.layout.pixels
    if "X" not in st:
        st.update(X=xm, V=0.0, T=0.0, waves=[], hist=[], rng=random.Random(seed),
                  next=0.4, zone={1: -9.0, -1: -9.0}, side=0)
    rng = st["rng"]
    T = st["T"]
    if _score_up(st, P, dt) and P["winner"] != "nobody":
        st["win"] = (1 if P["winner"] == "north" else -1, 0.0)
        st["waves"] = []
        st["wflash"] = False
    newb = _new_beat(st.setdefault("nb", {}), m)

    # ---- shoves: Poisson without music, every 4th beat with it (harder on a heavy bass)
    win = st.get("win")
    if win is None:
        if follow and m["music"] > 0.5:
            if newb and m["count"] is not None and m["count"] % 4 == 0:
                side = 1 if (m["count"] // 4) % 2 == 0 else -1
                st["waves"].append([side, x1 + 1.0 if side > 0 else x0 - 1.0, 0.6 + 0.8 * m["bass"]])
        elif T >= st["next"]:
            side = 1 if rng.random() < 0.5 else -1
            st["waves"].append([side, x1 + 1.0 if side > 0 else x0 - 1.0, 0.7 + 0.6 * rng.random()])
            st["next"] = T + P["push_every"] * (0.5 + rng.random())
        del st["waves"][:-6]

    # ---- physics, in small steps
    X, V = st["X"], st["V"]
    h = 1.0 / 60.0
    n = int(math.ceil(dt / h - 1e-6)) if dt > 0 else 0       # 0.05 s is 3 steps, not 4 on a float hair
    for _ in range(n):
        step = dt / n
        T += step
        if win is not None:
            side, wt = win
            target = (x0 - 12.0) if side > 0 else (x1 + 12.0)
            if wt >= 3.6:                                    # back to the middle
                target = xm
            acc = 14.0 * (target - X) - 7.5 * V
        else:
            acc = -0.6 * (X - xm) - 1.1 * V
        for w in st["waves"]:
            prevx = w[1]
            w[1] += (-25.0 if w[0] > 0 else 25.0) * step
            if (prevx - X) * (w[1] - X) <= 0:                # arrived at the front: the impulse
                V += -w[0] * 11.0 * w[2]
                w[2] = 0.0
        st["waves"] = [w for w in st["waves"] if w[2] > 0]
        V += acc * step
        X += V * step
        st["hist"].append((T, X))
        if win is not None:
            win = (win[0], win[1] + step)
    st["X"], st["V"], st["T"] = X, V, T
    if win is not None:
        st["win"] = win
        if win[1] > 5.5:
            st.pop("win")
            win = None
    hist = st["hist"]
    while len(hist) > 2 and hist[1][0] < T - 0.6:
        hist.pop(0)
    X_low = X
    for (ta, xa), (tb, xb) in zip(hist, hist[1:]):
        if ta <= T - 0.4 <= tb:
            X_low = xa + (xb - xa) * ((T - 0.4 - ta) / max(1e-6, tb - ta))
            break
    else:
        if hist and hist[0][0] > T - 0.4:
            X_low = hist[0][1]

    # ---- end zones: a team's end of the lowest run flashes when it pushes past the middle
    side_now = 1 if X < xm - 1.0 else (-1 if X > xm + 1.0 else 0)
    if side_now and side_now != st["side"] and win is None:
        st["zone"][side_now] = T
    if side_now:
        st["side"] = side_now

    amp = P["fray"] * (0.6 + min(3.0, abs(V) * 0.25))
    tn = T * 0.8
    spark_slot = math.floor(T / 0.2)
    spark_f = T / 0.2 - spark_slot

    def colour(i, xf, y_key):
        x = px[i].x
        off = amp * _noise1(seed, y_key * 0.45 + tn)
        dx = x - (xf + off)
        f = _smooth(0.5 + dx / 1.6)                          # 1: north team
        c = _mix(cs, cn, f)
        dist = abs(dx)
        v = 1.0 if win is not None else 0.55 + 0.45 * math.exp(-dist / 12.0)   # the winner shines
        c = _sc(c, v)
        if dist < 1.2 and win is None and hash01(i, spark_slot, seed, 13) < 0.45:
            c = _mx(c, _sc(hot, 1.0 - spark_f))
        return c

    for ch in G["top"]:
        for k, i in enumerate(ch["order"]):
            frame[i] = colour(i, X, ch["y"][k] * 1.5)
    low = G["low"]
    if low is not None:
        third = low["len"] / 3.0
        for k, i in enumerate(low["order"]):
            c = colour(i, X_low, low["y"][k] * 1.5 + 7.0)
            s = low["s"][k]
            on_peak = any(pk["k0"] <= k <= pk["k1"] for pk in low["peaks"])
            for side, tz in st["zone"].items():
                age = T - tz
                if 0 <= age < 0.8:
                    north_end = s < third or (on_peak and low["x"][k] > xm)
                    south_end = s > 2 * third or (on_peak and low["x"][k] <= xm)
                    if (side > 0 and north_end) or (side < 0 and south_end):
                        tc = cn if side > 0 else cs
                        c = _mx(c, _mix(tc, hot, 0.5 * math.exp(-age / 0.25)))
            frame[i] = c
    for r, row in enumerate(G["rows"]):
        for i in row:
            frame[i] = colour(i, X, r * 2.2 + 3.0)

    # ---- the shoves on their way: a bright band in the pushing team's colour
    for side, wx, strength in st["waves"]:
        tc = _mix(cn if side > 0 else cs, hot, 0.45)
        for i in G["idx"]:
            d = abs(px[i].x - wx)
            if d < 4.0:
                frame[i] = _mx(frame[i], _sc(tc, _smooth(1.0 - d / 4.0) * min(1.0, 0.4 + strength)))

    # ---- the win: a white flash, then a pulse of the winner's colour from the apex
    if win is not None:
        side, wt = win
        wc = cn if side > 0 else cs
        if 1.8 <= wt < 1.9 or (wt >= 1.8 and not st.get("wflash")):
            st["wflash"] = True
            for i in G["idx"]:
                frame[i] = hot
        elif 1.9 <= wt < 3.6:
            ay = G["apex_y"]
            r = (wt - 1.9) * 40.0
            for i in G["idx"]:
                d = math.hypot(px[i].x - xm, (px[i].y - ay) * 1.5)
                e = math.exp(-((d - r) / 4.0) ** 2)
                frame[i] = _mx(frame[i], _sc(_mix(wc, hot, 0.3), e))
    return _finish(frame, G)
