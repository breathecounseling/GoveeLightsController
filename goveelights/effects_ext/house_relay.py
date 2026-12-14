"""The house as one instrument: light that travels from one part of the house to another,
strikes it section by section, or fills it like a vessel. Nothing here draws a picture;
the content is timing, travel, darkness and brilliant colour across every run at once.

    fuse   "Lit fuse (whole house)". A fuse is lit at one end of the lowest roofline (the
           porch and garage on the owner's house) and burns along it, sputtering sparks;
           it jumps up to the main roofline, runs toward the front gable and, at the
           gable's foot, splits so both slopes of the gable outline climb together and
           meet at the apex. Then the zigzag fills row by row from the bottom (each row
           catching from both ends inward), the Tip rows after it, and the apex cell last.
           The apex burns alone in a moment of darkness, every bulb flashes white, and
           the cycle's colour falls from the roof to the porch and settles as the faint
           background the next fuse burns over. Every few cycles (double_every) a second
           fuse races in from the far end of the main roofline and both meet at the gable,
           and the release glitters white to gold. clock_finale lands a flash on a local
           time of day (e.g. midnight).
    peal   "Peal of bells". Change ringing on the house: six (or eight) sections, from
           treble (the top of the gable) to tenor (the porch and garage), are bells
           struck in a real method, Plain Bob (Minor on 6, Major on 8). Rounds first (a
           cascade from the apex to the porch), then the method, then rounds again and
           "firing": every bell at once, three times, then three seconds of darkness.
           Higher bells ring shorter; each strike starts white and settles into the bell's
           colour (white-gold at the top down to copper at the bottom). At every lead end
           (where the treble leads, about every 30 s) a shimmer runs down the house from
           the apex: a landmark the eye can follow through the method.
    pour   "Poured colour". Colour is poured into the apex and flows DOWN through the
           house: across each zigzag row from its centre, down the gable slopes, out
           along the eaves, dripping onto the lower roofline and rising up its peak as a
           level. Each new pour pushes the older colours down, so they stack as bands
           ordered by height; after a few pours a black pour drains the house top down.

Structure is found from geometry, never from run names: rooflines are the target's
continuous chains of bulbs that are not a zigzag fill (showpieces._roof_chains), the
zigzag is hexcanvas.true() (the Tip rows included when the Tip continues the Peak), the
gable apex is dusk_depth.apex_point(). All three place themselves by travel (speed
integrated over time by the engine, so a speed edit or an LFO never makes them jump); a
frame depends only on that position (scrubbing works) and the seed: no unseeded
randomness, no wall clock except the fuse's opt-in clock_finale. Levels are chosen for
the house's gamma 2.8: a background below about 0.25 reads as dark from the street.
"""
from __future__ import annotations

import bisect
import math
import time as _time
import datetime as _dt

from .. import geometry as geo
from ..color import BLACK, hash01
from ..effects import Param, frame_effect, travel
from ..effects import Tone
from . import dusk_depth
from . import hexcanvas as hx
from . import showpieces

GROUP = "Across the house (2D)"
WHITE = (1.0, 1.0, 1.0)
CORE = (1.0, 0.94, 0.72)
ORANGE = (1.0, 0.36, 0.03)
DEEP_RED = (0.55, 0.02, 0.0)
GOLD = (1.0, 0.68, 0.16)
_now = _time.time        # wall clock for the fuse's clock_finale only (patched by tests)


# ====================================================================== small helpers
def _lerp(a, b, f):
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f)


def _sc(c, v):
    return (c[0] * v, c[1] * v, c[2] * v)


def _max(a, b):
    return (a[0] if a[0] > b[0] else b[0], a[1] if a[1] > b[1] else b[1], a[2] if a[2] > b[2] else b[2])


def _clamp01(frame, idx):
    for i in idx:
        r, g, b = frame[i]
        if r > 1.0 or g > 1.0 or b > 1.0 or r < 0.0 or g < 0.0 or b < 0.0:
            frame[i] = (min(1.0, max(0.0, r)), min(1.0, max(0.0, g)), min(1.0, max(0.0, b)))
    return frame


def _travel(t, P) -> float:
    """How far the effect has moved: speed integrated over time by the engine (P["_travel"]),
    so a speed edit or an LFO on speed never makes the show jump. Rounded so a frame for a
    given position is the same whether reached by rendering in sequence or directly."""
    return round(travel(t, P), 9)


def _sig(ctx) -> tuple:
    L, idx = ctx.layout, ctx.idx
    return (id(L), len(L.pixels), len(idx), hash(tuple(idx)))


def _spread(colors, k: int, n: int):
    """Colour k of n spread evenly over a palette (first to last)."""
    if not colors:
        return WHITE
    if len(colors) == 1 or n <= 1:
        return colors[0]
    f = k / (n - 1) * (len(colors) - 1)
    j = min(len(colors) - 2, int(f))
    return _lerp(colors[j], colors[j + 1], f - j)


def _desc_walk(y: list, a: int, step: int) -> int:
    """From index a, walk the chain in direction step while it keeps going down: the foot
    of the slope on that side."""
    j = a
    while 0 <= j + step < len(y) and y[j + step] < y[j] - 0.02:
        j += step
    return j


# ====================================================================== the house
def house(layout, idx: list[int]) -> dict:
    """The target's shape, cached per layout and target: rooflines, the zigzag, the apex.

    chains    roofline Paths (continuous, not a zigzag fill); with no lines and no zigzag,
              the whole target in strip order as one chain
    lowest    index of the lowest chain (by mean height)
    top       index of the chain that holds the apex (the gable's outline), or None
    a         the apex bulb's position in that chain's order
    feet      (foot toward the chain's start, foot toward its end): where its slopes level
    hc        the zigzag (hexcanvas.true, Tip rows included) or None
    apex      (x, y) the gable apex point
    """
    key = ("house_relay.house", id(layout), len(layout.pixels), tuple(idx))
    c = geo._cache(layout)
    if key in c:
        return c[key]
    px = layout.pixels
    hc = hx.true(layout, idx) if idx else None
    chains = showpieces._roof_chains(layout, idx) if idx else []
    zig = set(hc.allowed) if hc else set()
    if not chains and not hc and idx:
        chains = [geo.path(layout, list(idx))]
    ax, ay = dusk_depth.apex_point(layout, idx) if idx else (0.0, 0.0)
    out = {"chains": chains, "hc": hc, "zig": zig, "apex": (ax, ay), "lowest": None, "top": None,
           "a": 0, "feet": (0, 0)}
    if chains:
        out["lowest"] = min(range(len(chains)), key=lambda k: (sum(chains[k].y) / len(chains[k].y), -chains[k].length))
        best = None
        for k, pth in enumerate(chains):
            for j, i in enumerate(pth.order):
                d = math.hypot(px[i].x - ax, px[i].y - ay)
                if best is None or d < best[0]:
                    best = (d, k, j)
        if best is None or best[0] > 2.5:            # the apex is on no line: the highest bulb is
            best = max(((pth.y[j], k, j) for k, pth in enumerate(chains) for j in range(len(pth.order))),
                       key=lambda e: e[0])
            best = (0.0, best[1], best[2])
        _, k, j = best
        pth = chains[k]
        out["top"], out["a"] = k, j
        out["feet"] = (_desc_walk(pth.y, j, -1), _desc_walk(pth.y, j, +1))
    c[key] = out
    return out


def _sub(pth, j0: int, j1: int) -> tuple[list[int], list[float]]:
    """Bulbs j0..j1 of a chain (either direction, inclusive) and how many bulbs along from j0
    each is (speeds are in bulbs per second)."""
    step = 1 if j1 >= j0 else -1
    js = list(range(j0, j1 + step, step))
    return [pth.order[j] for j in js], [float(abs(j - j0)) for j in js]


# ====================================================================== 1. the fuse
SMOULDER, FLAT, CLIMB = 13.0, 18.0, 26.0       # bulbs per second by section
HOLD = 0.25                                   # hand-off between lines
SUSPENSE, FLASH, GAP = 0.4, 0.15, 0.10        # the finale: dark beat, white flash, black
LUT_STEP = 0.025
LUT_LEN = 160                                 # 4 s of ember
GAMMA = 2.8                                   # the house's output gamma: dim levels read darker
REL_FADE = 0.5                                # the release's last moments ease into the background
START_AT = ["the start", "half way", "the finale"]


def _fuse_plan(layout, idx) -> dict:
    """The route over the house (geometry only; timings per cycle come from _fuse_cycle).
    legs: the main head's stretches [(bulbs, arc, v0, can_stall, hold_before)];
    fork: the second head up the far slope; echo: the rest of the top line beyond it;
    dbl: the double fuse's head from the top line's far end to the apex."""
    H = house(layout, idx)
    px = layout.pixels
    chains, top, low = H["chains"], H["top"], H["lowest"]
    legs = []
    plan = {"legs": legs, "fork": None, "echo": None, "dbl": None, "rows": [], "apex_cells": []}
    if chains:
        rest = [k for k in range(len(chains)) if k not in (low, top)]
        seq = [low]
        # hop to each next line at its end nearest where the last one finished; the top line last
        tail = [] if top == low else [top]
        # the first line runs toward whichever line comes next, from its far end
        first = chains[low]
        nxt_pool = rest + tail

        def ends(k):
            p = chains[k]
            return [(p.x[0], p.y[0]), (p.x[-1], p.y[-1])]
        if nxt_pool:
            def dmin(pt):
                return min(math.hypot(pt[0] - e[0], pt[1] - e[1]) for k in nxt_pool for e in ends(k))
            fwd = dmin((first.x[-1], first.y[-1])) <= dmin((first.x[0], first.y[0]))
        else:                                       # one line: start at the end farther from the apex
            ax = H["apex"][0]
            fwd = abs(first.x[0] - ax) >= abs(first.x[-1] - ax)
        cur_end = (first.x[-1], first.y[-1]) if fwd else (first.x[0], first.y[0])
        order_k = [(low, fwd)]
        while rest:
            k = min(rest, key=lambda k: min(math.hypot(cur_end[0] - e[0], cur_end[1] - e[1]) for e in ends(k)))
            rest.remove(k)
            e0, e1 = ends(k)
            f = math.hypot(cur_end[0] - e0[0], cur_end[1] - e0[1]) <= math.hypot(cur_end[0] - e1[0], cur_end[1] - e1[1])
            order_k.append((k, f))
            cur_end = e1 if f else e0
        if tail:
            e0, e1 = ends(top)
            f = math.hypot(cur_end[0] - e0[0], cur_end[1] - e0[1]) <= math.hypot(cur_end[0] - e1[0], cur_end[1] - e1[1])
            order_k.append((top, f))
        seq = order_k
        for n, (k, f) in enumerate(seq):
            pth = chains[k]
            last = len(pth.order) - 1
            hold = HOLD if n else 0.0
            v_line = SMOULDER if k == low and len(chains) > 1 else FLAT
            if k != top:
                b, s = _sub(pth, 0, last) if f else _sub(pth, last, 0)
                legs.append((b, s, v_line, True, hold))
                continue
            a = H["a"]
            fa, fb = H["feet"]
            E, O = (0, last) if f else (last, 0)
            fE, fO = (fa, fb) if f else (fb, fa)
            if fE != E:
                b, s = _sub(pth, E, fE)
                legs.append((b, s, v_line, True, hold))
                hold = 0.0
            if fE != a:
                b, s = _sub(pth, fE, a)
                legs.append((b, s, CLIMB, False, hold))
            elif not legs or hold:
                legs.append(([pth.order[a]], [0.0], CLIMB, False, hold))
            if fO != a:
                plan["fork"] = _sub(pth, fO, a)
            if fO != O:
                plan["echo"] = _sub(pth, fO, O)
            if O != a:
                plan["dbl"] = (_sub(pth, O, fO) if O != fO else None, _sub(pth, fO, a) if fO != a else None)
            plan["apex_bulbs"] = [pth.order[a]]
    hc = H["hc"]
    if hc:
        apex = [c for c in hc.apex_cells if c.i is not None and c.i in hc.allowed]
        plan["apex_cells"] = [c.i for c in apex]
        keys = {c.key for c in hc.apex_cells}
        for rw in hc.rows:
            cells = [c for c in rw.cells if c.key not in keys]
            n = len(cells)
            if not n:
                continue
            half = max(1.0, (n - 1) / 2)
            live = [(c.i, min(j, n - 1 - j) / half) for j, c in enumerate(cells) if c.i is not None and c.i in hc.allowed]
            if live:
                left = [c.i for c in cells[: (n + 1) // 2] if c.i is not None and c.i in hc.allowed]
                right = [c.i for c in reversed(cells[n // 2:]) if c.i is not None and c.i in hc.allowed]
                plan["rows"].append((live, left, right))
    elif chains:
        plan["apex_cells"] = plan.get("apex_bulbs", [])
    # bulbs the route misses take the time of the nearest routed bulb
    routed = set()
    for b, *_ in legs:
        routed.update(b)
    for part in (plan["fork"], plan["echo"]):
        if part:
            routed.update(part[0])
    for live, _, _ in plan["rows"]:
        routed.update(i for i, _ in live)
    routed.update(plan["apex_cells"])
    plan["left"] = {}
    rl = sorted(routed)
    if rl:
        for i in idx:
            if i not in routed:
                plan["left"][i] = min(rl, key=lambda j: (px[j].x - px[i].x) ** 2 + (px[j].y - px[i].y) ** 2)
    # release: light falls from the apex to the lowest bulb; time constant by line
    ys = [px[i].y for i in idx] or [0.0]
    ya = max([px[i].y for i in plan["apex_cells"]] or [max(ys)])
    span = max(1e-6, ya - min(ys))
    tau = {}
    low_set = set(chains[low].order) if chains and len(chains) > 1 else set()
    for i in idx:
        tau[i] = 0.6 if i in H["zig"] else (1.6 if i in low_set else 1.0)
    plan["off"] = {i: max(0.0, (ya - px[i].y) / span) for i in idx}
    plan["tau"] = tau
    # the release lasts until the slowest line has visibly settled: after gamma 2.8 a decay
    # with time constant tau reads like one of tau / 2.8
    plan["rel_len"] = 1.0 + 3.0 * max(tau.values() or [1.0]) / GAMMA
    return plan


def _noise(u: float, ph: tuple) -> float:
    return 0.6 * math.sin(u * 0.21 + ph[0]) + 0.4 * math.sin(u * 0.53 + ph[1])


def _timed(bulbs, arc, v0, t0, spd, ph, u0, stall=None):
    """Times the head reaches each bulb of a stretch: speed v0 with arc-length noise (the
    stretch's total time kept at its nominal), plus an optional stall (s, seconds) during
    which it crawls; the rest of the stretch then burns faster to make up the time, so a
    stall never changes when the stretch ends."""
    raw = [0.0]
    for k in range(1, len(arc)):
        ds = arc[k] - arc[k - 1]
        v = v0 * (1 + 0.5 * _noise(u0 + (arc[k] + arc[k - 1]) / 2, ph))
        raw.append(raw[-1] + ds / max(0.2 * v0, v))
    nom = arc[-1] / v0
    f = nom / raw[-1] if raw[-1] > 1e-9 else 0.0
    T = [t0 + r * f / spd for r in raw]
    if stall:
        ss, dur = stall
        crawl = 0.1 * v0 * dur
        k0 = bisect.bisect_left(arc, ss)
        if 0 < k0 < len(arc):
            ts = T[k0 - 1] + (T[k0] - T[k0 - 1]) * (ss - arc[k0 - 1]) / max(1e-9, arc[k0] - arc[k0 - 1])
            # where the head would have been after crawling, at normal pace
            k1 = bisect.bisect_left(arc, ss + crawl)
            if k1 >= len(arc):
                k1 = len(arc) - 1
            te = T[k1 - 1] + (T[k1] - T[k1 - 1]) * (ss + crawl - arc[k1 - 1]) / max(1e-9, arc[k1] - arc[k1 - 1]) \
                if k1 > 0 else T[0]
            end = T[-1]
            back = ts + dur / spd                     # the crawl ends here
            f = (end - back) / (end - te) if end - te > 1e-9 and end > back else 1.0
            nom = list(T)
            for k in range(k0, len(arc)):
                if arc[k] <= ss + crawl:
                    T[k] = ts + (arc[k] - ss) / (0.1 * v0) / spd
                else:
                    T[k] = back + (nom[k] - te) * f
    return T


def _fuse_cycle(plan, P, n: int) -> dict:
    """One cycle's timetable at speed 1 (the effect places itself in it by travel, speed
    integrated over time): per-bulb ignition times, the heads (for drawing and sparks),
    and when the apex lights. Seeded by (seed, cycle). A stall never changes when the apex
    lights, so every cycle is the same length."""
    spd = 1.0
    seed = P["seed"]
    ph = (hash01(seed, n, 1) * 6.283, hash01(seed, n, 2) * 6.283)
    T: dict[int, float] = {}
    heads = []                                   # (bulbs, times, kind)
    legs = plan["legs"]
    stall = None
    cand = [k for k, lg in enumerate(legs) if lg[3] and lg[1][-1] > 4]
    if cand and hash01(seed, n, 3) < 0.6:
        k = cand[int(hash01(seed, n, 4) * len(cand)) % len(cand)]
        ln, v0 = legs[k][1][-1], legs[k][2]
        ss = ln * (0.15 + 0.4 * hash01(seed, n, 5))
        # at most half the time left in the stretch, so the rest burns at most twice as fast
        stall = (k, ss, min(0.5 + 0.7 * hash01(seed, n, 6), 0.5 * (ln - ss) / v0))
    t, u = 0.0, 0.0
    climb_start = climb_dur = None
    stall_win = None
    handoffs = []
    for k, (b, s, v0, _, hold) in enumerate(legs):
        if hold:
            handoffs.append((b[0], t))
            t += hold / spd
        st = (stall[1], stall[2]) if stall and stall[0] == k else None
        ts = _timed(b, s, v0, t, spd, ph, u, st)
        if st:
            j = bisect.bisect_left(s, st[0])
            j = min(max(1, j), len(ts) - 1)
            stall_win = (ts[j - 1], ts[j - 1] + st[1] / spd)
        if v0 == CLIMB:
            climb_start, climb_dur = ts[0], ts[-1] - ts[0]
        for i, tt in zip(b, ts):
            if i not in T or tt < T[i]:
                T[i] = tt
        heads.append((b, ts, "line"))
        t = ts[-1]
        u += s[-1]
    t_meet = t
    double = P["double_every"] > 0 and n % P["double_every"] == P["double_every"] - 1 and plan["dbl"]
    if climb_start is None:
        climb_start, climb_dur = t_meet, 0.0

    def slope_times(s):
        # up a slope so it reaches the apex as the main head does; when the main head had
        # no climb of its own (dead bulbs split the line at the apex) at climbing speed
        if climb_dur > 1e-6:
            return [climb_start + climb_dur * (x / s[-1] if s[-1] else 1.0) for x in s]
        return [t_meet - (s[-1] - x) / (CLIMB * spd) for x in s]
    if double:
        flat, slope = plan["dbl"]
        t_foot = climb_start
        if flat:
            b, s = flat
            dur = s[-1] / (FLAT * spd)
            start = t_foot - dur
            if start < 0:                         # the main route is short: this one runs faster
                start, dur = 0.0, t_foot
            ts = [start + dur * (x / s[-1] if s[-1] else 1.0) for x in s]
            heads.append((b, ts, "line"))
            for i, tt in zip(b, ts):
                T[i] = min(T.get(i, tt), tt)
        if slope:
            b, s = slope
            ts = slope_times(s)
            heads.append((b, ts, "line"))
            for i, tt in zip(b, ts):
                T[i] = min(T.get(i, tt), tt)
    else:
        if plan["fork"]:
            b, s = plan["fork"]
            ts = slope_times(s)
            heads.append((b, ts, "line"))
            for i, tt in zip(b, ts):
                T[i] = min(T.get(i, tt), tt)
    # the zigzag: row by row from the bottom, each row from both ends inward
    t = t_meet + (0.1 / spd if legs else 0.0)
    R = len(plan["rows"])
    for r, (live, left, right) in enumerate(plan["rows"]):
        d = (0.25 - 0.13 * r / max(1, R - 1)) / spd
        for i, f in live:
            T[i] = t + d * f
        for side in (left, right):
            if side:
                heads.append((side, [t + d * (k / max(1, len(side) - 1)) for k in range(len(side))], "row"))
        t += 0.75 * d if r < R - 1 else d
    if plan["rows"]:
        t += 0.25 / spd
    if plan["echo"] and not double:
        # the rest of the top line beyond the far foot burns as an echo; it finishes before
        # the apex lights, so the apex is always last
        b, s = plan["echo"]
        dur = s[-1] / (FLAT * spd)
        room = t - climb_start - 0.15
        if room > 0.3:
            dur = min(dur, room)
        ts = [climb_start + dur * (x / s[-1] if s[-1] else 1.0) for x in s]
        heads.append((b, ts, "line"))
        for i, tt in zip(b, ts):
            T[i] = min(T.get(i, tt), tt)
    t = max([t] + [v + 0.1 for v in T.values()])
    t_apex = t
    for i in plan["apex_cells"]:
        T[i] = t_apex
    for i, j in plan["left"].items():
        T[i] = T.get(j, t_apex)
    return {"T": T, "heads": heads, "t_apex": t_apex, "stall": stall_win, "double": bool(double),
            "handoffs": handoffs, "t_hop": handoffs[0][1] if handoffs else 0.0}


def _ember_lut(fuse_col, resid, core=CORE, orange=ORANGE):
    out = []
    for k in range(LUT_LEN):
        a = k * LUT_STEP
        if a < 0.06:
            col = _lerp(core, fuse_col, a / 0.06)
        else:
            h = min(1.0, (a - 0.06) / 1.0)
            col = _lerp(fuse_col, orange, h / 0.35) if h < 0.35 else _lerp(orange, DEEP_RED, (h - 0.35) / 0.65)
        out.append(_lerp(resid, col, math.exp(-a / 0.8)))
    return out


def _head_at(b, ts, u):
    """(segment j, fraction f) of a head at time u, or None when it is not moving then."""
    if u < ts[0] or u > ts[-1] + 0.05 or len(b) < 1:
        return None
    if len(b) == 1:
        return 0, 0.0
    j = bisect.bisect_right(ts, u) - 1
    j = max(0, min(len(b) - 2, j))
    dt = ts[j + 1] - ts[j]
    return j, (min(1.0, max(0.0, (u - ts[j]) / dt)) if dt > 1e-9 else 1.0)


def _fuse_period(plan, P, cyc0) -> tuple[float, float]:
    """(cycle length, the fuse's length) at speed 1: the fuse, the finale, the release and
    the rest. Stalls make up their time within their stretch, so need no room of their own."""
    F = cyc0["t_apex"]
    return F + SUSPENSE + FLASH + GAP + plan["rel_len"] + P["rest"], F


def _parse_hhmm(s: str) -> tuple[int, int]:
    try:
        h, m = (int(v) for v in str(s).strip().split(":")[:2])
        if 0 <= h < 24 and 0 <= m < 60:
            return h, m
    except (TypeError, ValueError):
        pass
    return 0, 0


@frame_effect("fuse", "Lit fuse (whole house)", [
    Param("colors", "colors", ["#ff00a0", "#00e0ff", "#ffb000", "#8a20ff", "#ff1010", "#10ff40"],
          help="the colour each finale releases, in turn; it stays as the faint background the next fuse burns over"),
    Param("fuse_color", "color", "#ffd060", "Fuse", help="the burning head and the trail just behind it"),
    Param("speed", "number", 1.0, "Speed", 0.3, 3, 0.05,
          help="how fast the whole cycle plays: the fuse, the finale and the pause"),
    Param("ember", "number", 0.38, "Background", 0, 0.6, 0.01,
          help="how much of the last release colour stays lit between finales (0 = dark; "
               "below about 0.25 reads as dark on the house)"),
    Param("rest", "number", 0.5, "Pause after (s)", 0, 120, 0.5,
          help="time on the background colour before the next fuse (at speed 1)"),
    Param("double_every", "int", 4, "Double fuse every", 0, 8, 1,
          help="every Nth fuse a second one races in from the far end; 0 = never"),
    Param("start_at", "choice", "half way", "Start at", options=START_AT,
          help="where the first fuse is when the look starts"),
    Param("clock_finale", "bool", False, "Finale on the clock",
          help="time the fuses so a finale flash lands exactly at the time below (local time)"),
    Param("finale_at", "text", "00:00", "Finale at (HH:MM)"),
    Param("seed", "int", 7, "Seed", 0, 9999, 1),
    Tone("core_color", "#fff0b8", "Spark colour",
         "the white-hot core of the burning head, its sputter sparks and the apex in the beat before the flash",
         exact=CORE),
    Tone("ember_color", "#ff5c08", "Ember colour", "the orange fringe ahead of the head and the trail as it cools",
         exact=ORANGE),
    Tone("flash_color", "#ffffff", "Finale flash colour", "the whole-house flash before the colour falls"),
    Tone("gold_color", "#ffad29", "Glitter gold", "a double fuse's release glitters from the flash colour to this",
         exact=GOLD),
], "A fuse burns along the whole house: along the porch and garage, up to the eaves, splits "
   "up both slopes of the gable, fills the zigzag row by row to the apex. A beat of darkness, "
   "a white flash, and the colour falls from the roof to the porch. Target the whole house.",
    group=GROUP)
def fuse(t, ctx, P, st):
    L, px = ctx.layout, ctx.layout.pixels
    idx = [i for i in ctx.idx if 0 <= i < len(px)]
    frame = [BLACK] * len(px)
    if not idx:
        return frame
    key = ("fuse", _sig(ctx))
    plan = ctx.cache.get(key)
    if plan is None:
        plan = ctx.cache[key] = _fuse_plan(L, idx)
    # the timetables depend on the route (the target), not on speed (placed by travel)
    pk = (key, P["seed"], P["double_every"], tuple(map(tuple, P["colors"] or ())))
    if st.get("pk") != pk:
        st.clear()
        st["pk"] = pk
        st["cyc"] = {}
    cache = st["cyc"]

    def cycle(n):
        c = cache.get(n)
        if c is None:
            if len(cache) > 4:
                cache.clear()
            c = cache[n] = _fuse_cycle(plan, P, n)
        return c
    c0 = cycle(0)
    period, F = _fuse_period(plan, P, c0)
    if P["clock_finale"]:
        h, m = _parse_hhmm(P["finale_at"])
        now = _now()
        try:
            here = _dt.datetime.fromtimestamp(now)
            nxt = here.replace(hour=h, minute=m, second=0, microsecond=0)
            if nxt.timestamp() <= now:
                nxt += _dt.timedelta(days=1)
            last = nxt - _dt.timedelta(days=1)
            ref = last.timestamp() if (now - last.timestamp()) * P["speed"] < period else nxt.timestamp()
        except (OverflowError, OSError, ValueError):
            ref = now
        flash_at = c0["t_apex"] + SUSPENSE           # the cycle numbered 0 flashes at the reference
        x = (now - ref) * P["speed"] + flash_at
        n = math.floor(x / period)
        u = x - n * period
    else:
        off = {"the start": 0.0, "half way": 0.5 * F,
               "the finale": max(0.0, c0["t_apex"] - 2.5)}.get(P["start_at"], 0.0)
        x = _travel(t, P) + off
        n = math.floor(x / period)
        u = x - n * period
    cyc = cycle(n)
    core, orange = P.get("core_color", CORE), P.get("ember_color", ORANGE)
    white = P.get("flash_color", WHITE)
    cols = P["colors"] or [white]
    C = cols[n % len(cols)]
    Cp = cols[(n - 1) % len(cols)]
    ember = P["ember"]
    resid, bgp = _sc(C, ember), _sc(Cp, ember)
    T, ta = cyc["T"], cyc["t_apex"]
    if u < ta:
        lk = ("lut", tuple(C), ember, tuple(P["fuse_color"]), core, orange)
        lut = st.get(lk)
        if lut is None:
            for k in [k for k in st if isinstance(k, tuple) and k and k[0] == "lut"]:
                del st[k]
            lut = st[lk] = _ember_lut(P["fuse_color"], resid, core, orange)
        for i in idx:
            a = u - T.get(i, ta)
            if a < 0:
                frame[i] = bgp
            else:
                k = int(a / LUT_STEP)
                frame[i] = lut[k] if k < LUT_LEN else resid
        _fuse_heads(frame, L, idx, cyc, u, P, n)
    elif (w := round(u - ta, 6)) < SUSPENSE:          # the beat of suspense: the apex alone
        # (w rounded: the finale's frames fall the same way however travel was summed)
        v = 0.75 + 0.25 * w / SUSPENSE
        for i in plan["apex_cells"] or [max(idx, key=lambda i: px[i].y)]:
            frame[i] = _sc(core, v)
    elif w < SUSPENSE + FLASH:
        for i in idx:
            frame[i] = white
    elif w < SUSPENSE + FLASH + GAP:
        pass
    else:
        tr = u - (ta + SUSPENSE + FLASH + GAP)
        if tr >= plan["rel_len"]:
            for i in idx:
                frame[i] = resid
        else:
            off, tau = plan["off"], plan["tau"]
            d0 = (C[0] - resid[0], C[1] - resid[1], C[2] - resid[2])
            fade = min(1.0, (plan["rel_len"] - tr) / REL_FADE)
            for i in idx:
                d = tr - off[i]
                if d <= 0:
                    frame[i] = C
                else:
                    e = math.exp(-d / tau[i]) * fade
                    frame[i] = (resid[0] + d0[0] * e, resid[1] + d0[1] * e, resid[2] + d0[2] * e)
            if cyc["double"] and tr < 1.5:          # the double fuse's release glitters white to gold
                g = _lerp(white, P.get("gold_color", GOLD), tr / 1.5)
                tick = int(tr * 12)
                fade = 1.0 - 0.5 * tr / 1.5
                for i in idx:
                    hsh = hash01(i, tick, P["seed"], n)
                    if hsh > 0.78:
                        frame[i] = _max(frame[i], _sc(g, fade * (0.6 + 0.4 * (hsh - 0.78) / 0.22)))
    return _clamp01(frame, idx)


SPARK_RATE = 24.0
SPARK_LIFE = 0.3


def _fuse_heads(frame, L, idx, cyc, u, P, n):
    """The burning heads (a two-bulb core, an orange fringe ahead), the hand-off sparks,
    and the sputter sparks thrown up and falling back."""
    px = L.pixels
    seed = P["seed"]
    core, orange = P.get("core_color", CORE), P.get("ember_color", ORANGE)
    stall = cyc["stall"]
    flare = bool(stall and stall[0] <= u <= stall[1])
    sel = None
    for hk, (b, ts, kind) in enumerate(cyc["heads"]):
        pos = _head_at(b, ts, u)
        if pos is None:
            continue
        j, f = pos
        if kind == "line":
            frame[b[j]] = _max(frame[b[j]], core)
            if j + 1 < len(b):
                frame[b[j + 1]] = _max(frame[b[j + 1]], _sc(core, f))
            fr = 2 if flare and hk == 0 else 1
            for q in range(1, fr + 1):
                if j + 1 + q < len(b):
                    frame[b[j + 1 + q]] = _max(frame[b[j + 1 + q]], _sc(orange, (0.45 + 0.45 * f) / q))
        # sputter sparks, spawned along the head's past positions (closed form in u)
        rate = SPARK_RATE * (2 if flare and hk == 0 else 1)
        k0 = math.floor((u - SPARK_LIFE) * rate) + 1
        k1 = math.floor(u * rate)
        if kind == "row" and hash01(hk, seed) > 0.5:
            continue
        for k in range(k0, k1 + 1):
            tk = k / rate
            hp = _head_at(b, ts, tk)
            if hp is None:
                continue
            jj, ff = hp
            a = u - tk
            life = 0.15 + 0.15 * hash01(seed, n, hk, k, 1)
            if a < 0 or a > life:
                continue
            p0, p1 = px[b[jj]], px[b[min(len(b) - 1, jj + 1)]]
            x0, y0 = p0.x + (p1.x - p0.x) * ff, p0.y + (p1.y - p0.y) * ff
            vx = (hash01(seed, n, hk, k, 2) - 0.5) * 9.0
            vy = 1.5 + 4.5 * hash01(seed, n, hk, k, 3)
            x, y = x0 + vx * a, y0 + vy * a - 14.0 * a * a
            i = geo.nearest(L, x, y, 1.0)
            if i is None:
                continue
            if sel is None:
                sel = set(idx)
            if i not in sel:
                continue
            w = 1.0 - a / life
            frame[i] = _max(frame[i], _sc(_lerp(core, orange, a / life), w))
    white = P.get("flash_color", WHITE)
    for i, th in cyc["handoffs"]:                      # the receiving bulb sparks once
        a = u - th
        if 0 <= a < 0.25:
            frame[i] = _max(frame[i], _sc(white, 1.0 - a / 0.25))


# ====================================================================== 2. the peal
TOUCHES = ["Short", "Long"]
ATTACK, SETTLE = 0.03, 0.12                   # a strike: white, then white to the bell's colour
# Callings found by search and checked by the tests (true: no row twice, back to rounds).
# P plain lead end (12), B bob (14), S single (1234); one letter per lead.
CALLINGS = {
    (6, TOUCHES[0]): "BBPPPBBPPP",                     # 120 Plain Bob Minor
    (6, TOUCHES[1]): "PPPPBPPPPBPPPPSPPPPBPPPPBPPPBPPPPBPPSPPPSSPPPPSPPSPPPPSSSPBS",   # the 720 extent
    (8, TOUCHES[0]): "BPBPBBPBPB",                     # 160 Plain Bob Major
    (8, TOUCHES[1]): "BBPPBBPPBBPPPBBBPBBBBPBPPPPPPBPBBBPBPPPPPPBBPBPBPBBPPBBPPBPBPBBPPPPBPPBPBBPPBPPP",  # 1280
}


def _swaps(n: int, holds: set) -> list[tuple[int, int]]:
    out, k = [], 0
    while k < n:
        if k in holds:
            k += 1
            continue
        out.append((k, k + 1))
        k += 2
    return out


def _change(row: tuple, sw) -> tuple:
    r = list(row)
    for a, b in sw:
        r[a], r[b] = r[b], r[a]
    return tuple(r)


def plain_bob(n: int, calling: str) -> list[tuple]:
    """The rows of Plain Bob on n bells (6 Minor, 8 Major) for a calling, one letter per
    lead: 'x' (all pairs swap) alternating with 1n (the ends hold) for 2n - 1 changes,
    then the lead end: P = 12 (plain), B = 14 (bob), S = 1234 (single). Bell 0 is the
    treble. The rows after rounds; the last is rounds again when the calling comes round."""
    X, H = _swaps(n, set()), _swaps(n, {0, n - 1})
    LE = {"P": _swaps(n, {0, 1}), "B": _swaps(n, {0, 3}), "S": _swaps(n, {0, 1, 2, 3})}
    row, out = tuple(range(n)), []
    for call in calling:
        for k in range(2 * n - 1):
            row = _change(row, X if k % 2 == 0 else H)
            out.append(row)
        row = _change(row, LE.get(call, LE["P"]))
        out.append(row)
    return out


def _bells_of(layout, idx, nb: int) -> list[list[int]]:
    """The house as nb bells, treble (high) to tenor (low), from its shape."""
    key = ("house_relay.bells", id(layout), len(layout.pixels), tuple(idx), nb)
    c = geo._cache(layout)
    if key in c:
        return c[key]
    px = layout.pixels
    H = house(layout, idx)
    hc, chains, top, low = H["hc"], H["chains"], H["top"], H["lowest"]
    used = set()
    zig_levels = []
    if hc:
        tip_rows = [rw for rw in hc.rows if rw.tip]
        own = [rw for rw in hc.rows if not rw.tip]
        pr = len(own)

        def cells(rows):
            return [c.i for rw in rows for c in rw.cells if c.i is not None and c.i in hc.allowed]
        if nb >= 8:
            th = [own[(2 * pr) // 3:], own[pr // 3:(2 * pr) // 3], own[:pr // 3]]
            zig_levels = ([cells(tip_rows)] if tip_rows else []) + [cells(r) for r in th]
        elif tip_rows:
            zig_levels = [cells(tip_rows), cells(own[pr // 2:]), cells(own[:pr // 2])]
        else:
            k = max(1, pr // 5)
            zig_levels = [cells(own[pr - k:]), cells(own[pr // 2:pr - k]), cells(own[:pr // 2])]
    outline, side_a, side_b, second, lowest = [], [], [], [], []
    ax = H["apex"][0]
    for k, pth in enumerate(chains):
        if k == top:
            fa, fb = H["feet"]
            base = min(pth.y)
            for j, i in enumerate(pth.order):
                if fa <= j <= fb and px[i].y > base + 0.5:
                    outline.append(i)
                elif px[i].x >= ax:
                    side_a.append(i)
                else:
                    side_b.append(i)
            continue
        base = min(pth.y)
        mine = set(pth.order)
        peak_bulbs = set()
        for o in geo.peaks(layout):
            if o["i"] in mine and o["i"] in set(idx):
                j = pth.order.index(o["i"])
                a, b = _desc_walk(pth.y, j, -1), _desc_walk(pth.y, j, +1)
                peak_bulbs.update(i for i in pth.order[a:b + 1] if px[i].y > base + 0.5)
        second += [i for i in pth.order if i in peak_bulbs]
        rest = [i for i in pth.order if i not in peak_bulbs]
        if k == low:
            lowest += rest
        elif sum(px[i].x for i in rest) / max(1, len(rest)) >= ax:
            side_a += rest
        else:
            side_b += rest
    if nb >= 8:
        groups = zig_levels + [outline, side_a, side_b, second, lowest]
    else:
        z = (zig_levels + [[], [], []])[:3]
        groups = [z[0], z[1], z[2] + outline, side_a, side_b + second, lowest]
    for g in groups:
        used.update(g)
    groups = [g for g in groups if g]
    rest = [i for i in idx if i not in used]
    if rest and groups:
        means = [sum(px[i].y for i in g) / len(g) for g in groups]
        for i in rest:
            k = min(range(len(groups)), key=lambda k: abs(means[k] - px[i].y))
            groups[k].append(i)
    elif rest:
        groups = [sorted(rest, key=lambda i: -px[i].y)]
    while len(groups) > 1 and min(len(g) for g in groups) < 4:   # no bell of a bulb or two
        k = min(range(len(groups)), key=lambda k: len(groups[k]))
        nbr = [j for j in (k - 1, k + 1) if 0 <= j < len(groups)]
        j = min(nbr, key=lambda j: len(groups[j]))
        a, b = min(j, k), max(j, k)
        groups[a:b + 1] = [groups[a] + groups[b]]
    while len(groups) > nb:                          # merge the smallest neighbouring pair
        k = min(range(len(groups) - 1), key=lambda k: len(groups[k]) + len(groups[k + 1]))
        groups[k:k + 2] = [groups[k] + groups[k + 1]]
    guard = 0
    while 0 < len(groups) < nb and guard < 32:       # split the biggest: by height, else in half
        guard += 1
        k = max(range(len(groups)), key=lambda k: len(groups[k]))
        g = groups[k]
        if len(g) < 2:
            break
        ys = [px[i].y for i in g]
        if max(ys) - min(ys) > 0.5:
            srt = sorted(g, key=lambda i: -px[i].y)
        else:
            srt = list(g)
        h = len(srt) // 2
        groups[k:k + 1] = [srt[:h], srt[h:]]
    if not hc and not chains:                        # treble to tenor: highest first
        groups.sort(key=lambda g: -sum(px[i].y for i in g) / len(g))
    c[key] = groups
    return groups


def _peal_plan(P, nb: int) -> dict:
    """The whole performance in strike slots: rounds, the touch, rounds, then the firing."""
    touch = P["touch"] if P["touch"] in TOUCHES else TOUCHES[0]
    rows = [tuple(range(nb))] * 4 + plain_bob(nb, CALLINGS[(nb, touch)]) + [tuple(range(nb))] * 2
    # the lead ends: where the treble leads, every 2n rows of the method (rounds included at
    # the end); each one is marked with a shimmer down the house, a landmark the eye returns to
    lead_ends = list(range(4 + 2 * nb - 1, len(rows) - 2, 2 * nb))
    return {"rows": rows, "lead_ends": lead_ends}


def _row_start(r: int, nb: int) -> int:
    return r * nb + r // 2                           # an open handstroke gap every second row


def _strike(col, dt: float, tau: float, white=WHITE):
    """A bell's colour dt seconds after its strike: white, then easing into the colour over
    SETTLE (long enough that a frame shows white at any frame rate down to 12 fps), decaying
    with time constant tau."""
    e = math.exp(-dt / tau)
    if dt < ATTACK:
        return white
    return _sc(_lerp(white, col, min(1.0, (dt - ATTACK) / SETTLE)), e)


SHIMMER, SHIMMER_STEP = 0.5, 0.09             # the lead-end shimmer: per bell, and bell to bell


@frame_effect("peal", "Peal of bells", [
    Param("colors", "colors", ["#fff0c0", "#ffc040", "#ff9020", "#ff6a10", "#ff4a00", "#ff3000"],
          help="the bells from the top of the house (treble) to the bottom (tenor)"),
    Param("speed", "number", 1.0, "Speed", 0.3, 3, 0.05, help="1 = 2.5 strikes a second"),
    Param("glow", "number", 0.06, "Glow between strikes", 0, 0.6, 0.01,
          help="below about 0.25 reads dark on the house; 0.4 is a warm glow"),
    Param("bells", "choice", "6", "Bells", options=["6", "8"]),
    Param("touch", "choice", TOUCHES[0], "Length", options=TOUCHES,
          help="Short: about 5 minutes on 6 bells, 9 on 8. Long: about 30 minutes on 6 bells "
               "(every possible order, 720 changes), 75 on 8"),
    Param("seed", "int", 3, "Seed", 0, 9999, 1),
    Tone("strike_color", "#ffffff", "Strike colour", "each bell flashes this colour as it is struck, then eases into its own"),
    Tone("gold_color", "#ffad29", "Sparkle gold",
         "the sparkles in a struck section and the shimmer down the house at each lead end (mixed with the strike colour)",
         exact=GOLD),
], "Change ringing on the house: six sections from the top of the gable to the porch are bells, "
   "struck in the order of Plain Bob, a real ringing method. Rounds, the method, rounds, then all "
   "together three times. Target the whole house.", group=GROUP)
def peal(t, ctx, P, st):
    L, px = ctx.layout, ctx.layout.pixels
    idx = [i for i in ctx.idx if 0 <= i < len(px)]
    frame = [BLACK] * len(px)
    if not idx:
        return frame
    nb = 8 if P["bells"] == "8" else 6
    groups = _bells_of(L, idx, nb)
    if not groups:
        return frame
    nb_live = len(groups)
    pk = ("peal", nb, P["touch"])
    plan = st.get(pk)
    if plan is None:
        st.clear()
        plan = st[pk] = _peal_plan(P, nb)
    rows = plan["rows"]
    h = 0.4                                          # at speed 1; placed by travel
    nrows = len(rows)
    end_slot = _row_start(nrows, nb) + 1
    fire0 = end_slot * h
    cycle = fire0 + 1.2 + 1.2 + 3.0
    x = _travel(t, P)
    u = x % cycle
    k = math.floor(x / cycle)
    white, sgold = P.get("strike_color", WHITE), P.get("gold_color", GOLD)
    cols = P["colors"] or [white]
    seed = P["seed"]
    gold = cols[min(1, len(cols) - 1)]
    if u >= fire0:                                   # firing: every bell together, three times
        f = u - fire0
        if f >= 2.4:
            return frame                             # three seconds of darkness
        s = min(2, int(f / 0.6))
        a = f - s * 0.6
        c = _strike(gold, a, 0.35, white)
        for i in idx:
            frame[i] = c
        return _clamp01(frame, idx)
    slot = (u + 1e-9) / h
    r = min(nrows - 1, max(0, int(slot / (nb + 0.5))))
    while r + 1 < nrows and _row_start(r + 1, nb) <= slot:
        r += 1
    while r > 0 and _row_start(r, nb) > slot:
        r -= 1
    last = {}                                         # bell -> (strike time, slot id)
    for rr in (r, r - 1):
        if rr < 0:
            continue
        s0 = _row_start(rr, nb)
        for p, bell in enumerate(rows[rr]):
            ts = (s0 + p) * h
            if ts <= u + 1e-9 and bell not in last:       # (travel is rounded to 1e-9)
                last[bell] = (ts, s0 + p)
    for b in range(nb_live):
        g = groups[b]
        col = _spread(cols, b, nb_live)
        tau = 0.4 + (1.3 - 0.4) * b / max(1, nb_live - 1)       # the treble too long enough to see
        hum = 2.2 - 1.5 * b / max(1, nb_live - 1)
        base = _sc(col, P["glow"])
        bell = b if b < nb else nb - 1
        if bell in last:
            ts, sid = last[bell]
            dt = max(0.0, u - ts)
            c = _sc(_strike(col, dt, tau, white), 1 + 0.08 * math.sin(2 * math.pi * hum * u))
            c = _max(base, c)
        else:
            c = base
            dt, sid = 9.0, 0
        for i in g:
            frame[i] = c
        if dt < 0.3:                                  # a few sparkles inside the struck section
            m = 3 + int(hash01(seed, k, sid, 0) * 3)
            w = 1.0 - dt / 0.3
            for q in range(m):
                i = g[int(hash01(seed, k, sid, q + 1) * len(g)) % len(g)]
                frame[i] = _max(frame[i], _sc(_lerp(white, sgold, 0.4), w))
    # the lead end: a gold-white shimmer runs down the house from the treble to the tenor
    for le in plan["lead_ends"]:
        a = u - _row_start(le, nb) * h
        if a < 0:
            break
        if a > SHIMMER + SHIMMER_STEP * nb_live:
            continue
        tick = int(a * 20)
        for b in range(nb_live):
            ab = a - SHIMMER_STEP * b
            if not 0 <= ab < SHIMMER:
                continue
            w = 1.0 - ab / SHIMMER
            for i in groups[b]:
                hsh = hash01(i, tick, seed, le)
                if hsh > 0.6:
                    frame[i] = _max(frame[i], _sc(_lerp(white, sgold, 0.3), w * (0.5 + 1.25 * (hsh - 0.6))))
    return _clamp01(frame, idx)


# ====================================================================== 3. pour
LINE_V, LOW_V, ZIG_ROW, ZIG_SIDE = 10.0, 6.0, 0.30, 0.08
DRIP = 0.4
POUR_START = ["the start", "part filled"]


def _pour_plan(layout, idx) -> dict:
    """Flow time (s at speed 1) from the apex to every bulb: Dijkstra over the zigzag's
    honeycomb (sideways fast, a row down slower: top rows first, each from its centre out),
    the lines bulb to bulb (10 a second, slower uphill: a level rising), and drips from an
    upper line onto a lower one at its ends and the feet of its peaks."""
    import heapq
    H = house(layout, idx)
    px = layout.pixels
    hc, chains, top = H["hc"], H["chains"], H["top"]
    adj: dict[int, list[tuple[int, float]]] = {i: [] for i in idx}
    src = []
    if hc:
        for c in hc.cells:
            if c.i is None or c.i not in hc.allowed:
                continue
            for nbr in hc.neighbours(c):
                if nbr.i is None or nbr.i not in hc.allowed:
                    continue
                if nbr.r == c.r:
                    adj[c.i].append((nbr.i, ZIG_SIDE))
                elif nbr.r < c.r:                      # flows down only
                    adj[c.i].append((nbr.i, ZIG_ROW))
        src += [c.i for c in hc.apex_cells if c.i is not None and c.i in hc.allowed]
        # the bottom row's ends spill onto the line beside them at the same height
        bottom = [c for c in hc.rows[0].cells if c.i is not None and c.i in hc.allowed]
        for c in (bottom[:1] + bottom[-1:]):
            p = px[c.i]
            best = None
            for pth in chains:
                for i in pth.order:
                    d = math.hypot(px[i].x - p.x, px[i].y - p.y)
                    if abs(px[i].y - p.y) < 0.8 and d < 3.0 and (best is None or d < best[0]):
                        best = (d, i)
            if best:
                adj[c.i].append((best[1], 0.2))
    low = H["lowest"] if len(chains) > 1 else None
    for k, pth in enumerate(chains):
        v = LOW_V if k == low else LINE_V           # it pools slower on the lowest line
        for a, b, sa, sb in zip(pth.order, pth.order[1:], pth.s, pth.s[1:]):
            ds = max(0.3, sb - sa) / v
            dy = px[b].y - px[a].y
            up = max(0.0, dy) / max(0.3, sb - sa)
            dn = max(0.0, -dy) / max(0.3, sb - sa)
            adj[a].append((b, ds * (1 + 2.0 * up)))
            adj[b].append((a, ds * (1 + 2.0 * dn)))
    if chains and top is not None:
        src.append(chains[top].order[H["a"]])
    elif not src and idx:
        src.append(max(idx, key=lambda i: px[i].y))
    # drips: each lower line's ends and the feet of its peaks hang under a higher line
    for k, pth in enumerate(chains):
        if k == top:
            continue
        lows = {0, len(pth.order) - 1}
        mine = set(pth.order)
        for o in geo.peaks(layout):
            if o["i"] in mine:
                j = pth.order.index(o["i"])
                lows.add(_desc_walk(pth.y, j, -1))
                lows.add(_desc_walk(pth.y, j, +1))
        for j in sorted(lows):
            i = pth.order[j]
            p = px[i]
            best = None
            for kk, q in enumerate(chains):
                if kk == k:
                    continue
                for ii in q.order:
                    pp = px[ii]
                    if pp.y > p.y + 0.5:
                        d = abs(pp.x - p.x)
                        if d < 2.0 and (best is None or (d, pp.y) < best[:2]):
                            best = (d, pp.y, ii)
            if best:
                adj[best[2]].append((i, DRIP + (best[1] - p.y) / 15.0))
                continue
            # nothing hangs right above it: the nearest bulb of another line feeds it
            near = None
            for kk, q in enumerate(chains):
                if kk == k:
                    continue
                for ii in q.order:
                    d = math.hypot(px[ii].x - p.x, px[ii].y - p.y)
                    if near is None or d < near[0]:
                        near = (d, ii)
            if near:
                adj[near[1]].append((i, DRIP + near[0] / 15.0))
    D = {i: math.inf for i in idx}
    parent: dict[int, int] = {}
    heap = []
    for i in src:
        if i in D:
            D[i] = 0.0
            heap.append((0.0, i))
    heapq.heapify(heap)
    while heap:
        d, i = heapq.heappop(heap)
        if d > D[i]:
            continue
        for j, w in adj.get(i, ()):
            if j in D and d + w < D[j]:
                D[j] = d + w
                parent[j] = i
                heapq.heappush(heap, (D[j], j))
    reached = [v for v in D.values() if v < math.inf]
    dmax = max(reached) if reached else 0.0
    ytop = max(px[i].y for i in idx)
    for i in idx:                                    # anything the flow can't reach: by height
        if D[i] == math.inf:
            D[i] = dmax + 0.5 + (ytop - px[i].y) * 0.15
    return {"D": D, "dmax": max(D.values()) if D else 0.0, "parent": parent, "sources": src}


def pour_bands(plan, P, t) -> tuple:
    """Where the poured colours are at time t: (u, bands, edges, newest). bands newest first
    as [amount, colour (None for the black drain), pour number, inflow rate]; edges[k] is
    (flow distance of band k's bottom, how fast that edge moves). A bulb at flow distance D
    shows the first band whose bottom edge is below it (D < bottom); none: dark.
    Placed by travel (speed integrated over time), so a speed edit never jumps; the
    timings below are at speed 1."""
    dmax = max(0.5, plan["dmax"])
    spd = 1.0
    iv = P["interval"]
    ppc = P["pours_per_cycle"]
    cols = P["colors"] or [WHITE]
    vol = dmax / (ppc if ppc > 0 else 4) * 1.02
    tau = min(iv / 4.0, vol / spd)                   # each pour gushes, then trickles to its volume
    x = _travel(t, P) + (2 * iv if P["start_at"] == POUR_START[1] else 0.0)
    bands = []

    def amount(age):
        e = math.exp(-age / tau)
        return vol * (1 - e), vol / tau * e
    if ppc > 0:
        drain = ppc * iv
        cyc = drain + (dmax + 0.3) / spd + 1.0
        n = math.floor(x / cyc)
        u = x - n * cyc
        if u >= drain:                                # the drain: black pushes everything out
            bands.append([(u - drain) * spd, None, -1, spd])
        j = min(ppc - 1, math.floor(u / iv))
        for q in range(j, -1, -1):
            a, r = amount(u - q * iv)
            bands.append([a, cols[(n * ppc + q) % len(cols)], n * ppc + q, r])
    else:
        u = x
        j = math.floor(u / iv)
        for q in range(j, max(-1, j - 7), -1):
            a, r = amount(u - q * iv)
            bands.append([a, cols[q % len(cols)], q, r])
    edges, acc, rate = [], 0.0, 0.0                  # everything above an edge pushes it down
    for a, col, num, r in bands:
        acc += a
        rate += r
        edges.append((acc, rate))
    newest = next((b[2] for b in bands if b[1] is not None), 0)
    return u, bands, edges, newest


@frame_effect("pour", "Poured colour", [
    Param("colors", "colors", ["#ff0090", "#ffa000", "#00d8ff", "#8a20ff"], help="poured in this order"),
    Param("speed", "number", 1.0, "Speed", 0.3, 3, 0.05,
          help="how fast the colour flows and how often it is poured"),
    Param("interval", "number", 8.0, "New pour every (s)", 2, 60, 0.5, help="at speed 1"),
    Param("pours_per_cycle", "int", 4, "Pours before it drains", 0, 12, 1,
          help="the house is full after this many; then a black pour drains it from the top. "
               "0 = never drain (the oldest colour runs off the bottom)"),
    Param("glint", "number", 0.8, "Glint at the front", 0, 1, 0.05,
          help="how white the moving edge of the colour flashes"),
    Param("start_at", "choice", POUR_START[1], "Start at", options=POUR_START,
          help="part filled: two colours are already in the house when the look starts"),
    Param("seed", "int", 5, "Seed", 0, 9999, 1),
    Tone("glint_color", "#ffffff", "Glint colour", "the flash on the moving front edge of each pour"),
], "Colour poured into the apex flows down through the house: across the zigzag rows, down the "
   "gable, out along the eaves, dripping onto the porch roof and rising up the garage peak. Each "
   "pour pushes the older colours down, so they stack as bands by height; then a black pour "
   "drains the house from the top. Target the whole house.", group=GROUP)
def pour(t, ctx, P, st):
    L, px = ctx.layout, ctx.layout.pixels
    idx = [i for i in ctx.idx if 0 <= i < len(px)]
    frame = [BLACK] * len(px)
    if not idx:
        return frame
    key = ("pour", _sig(ctx))
    plan = ctx.cache.get(key)
    if plan is None:
        plan = ctx.cache[key] = _pour_plan(L, idx)
    D = plan["D"]
    u, bands, edges, newest = pour_bands(plan, P, t)
    gl = P["glint"]
    seed = P["seed"]
    glc = P.get("glint_color", WHITE)
    wob = 1.7 * u
    nb = len(bands)
    for i in idx:
        di = D[i]
        for k in range(nb):
            bot, mv = edges[k]
            if di >= bot:
                continue
            col, num = bands[k][1], bands[k][2]
            gap = bot - di                             # how far above this band's moving bottom edge
            if col is None:
                c = BLACK
            else:
                v = 1.0 if num == newest else max(0.6, 1.0 - 0.14 * (newest - num))
                v *= 0.9 + 0.1 * math.sin(wob + 6.283 * hash01(i, seed))
                c = _sc(col, v)
            if gl > 0 and mv > 0.05 and gap < 0.12 and (k == nb - 1 or col is not None):
                w = gl * min(1.0, mv / 0.6) * (1 - gap / 0.12)
                c = _lerp(c, glc, w if col is not None else 0.3 * w)
            frame[i] = c
            break
    return _clamp01(frame, idx)
