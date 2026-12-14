"""Holidays in motion: whole-house shows that use what the lights are good at (long lines,
timing, darkness, saturated colour and white flashes) instead of pictures on the gable.

    meet_at_apex  Meet at the apex. Pairs of pulses leave the two far ends of the house
                  together, race in along the rooflines, climb both sides of the gable
                  (the outline and the ends of the zigzag's rows) and collide at the apex:
                  a white burst, then a shockwave runs back down every route to both ends
                  with a sparkling wake (the lowest roofline keeps its afterglow, and can
                  hold a steady glow to wash the porch). The longer route launches
                  earlier, so both pulses always arrive on the same frame. Launches come
                  faster and faster (every 6 s easing to every 1.5 s), then six pairs in
                  two seconds, then four seconds of darkness and it starts again.
    salvo         Synchronised salvo. A choreographed pyro front, not simulated shells:
                  each salvo flashes the zigzag outward from the apex in hexagonal rings,
                  fires the gable outline down from the apex and chases the top roofline
                  outward to both ends, while the lowest roofline fires INWARD from both
                  ends and its highest point (the garage peak) flashes last. Salvos come
                  in sets (1, then 2, then 3...) with true darkness between, then the
                  finale: eight salvos a quarter second apart (alternating parts, so no
                  bulb flashes faster than 3 Hz), a white-out, glitter cooling to gold
                  (every bulb on its own phase, so it sparkles instead of pulsing), and
                  two seconds of dark. Optionally the white-out lands on a set local
                  time (midnight).
    power_cut     Power cut. Halloween colours (acid green roofline, violet below, embers
                  on the gable, a red Tip) while something unseen wanders the house: the
                  bulbs it passes go dead and brown out at its edges. Then the power fails
                  zone by zone from the bottom of the house up, two seconds of total
                  darkness, one red heartbeat at the apex, and the lights come back in
                  reverse with an inrush flash and relay clicks.
    tide          Rising tide. The whole house is one tank: a level rises over about
                  three minutes in pours (each pour sloshes the surface and churns the
                  lowest roofline white) until the apex goes under with a whole-house
                  flash, holds shimmering, drains, and starts again in the next colours.
                  Bulbs below the surface show the water colour (a little darker deeper,
                  evenly bright once the tank is full), a foam line rides the surface, and
                  above it is dark. The level climbs through bulb heights, not wall: bare
                  bands between rooflines are closed up, so the main roofline is lit for
                  most of each tide. The flat eaves flip all at once; the gable and the
                  garage peak read as gauges.
    lamplighter   Lamplighter (Scenes). An unhurried lamplighter walks the house lighting
                  each bulb to bright candlelight with a white-gold catch, along the
                  lower roofline, up the house, both sides of the gable, the north wall,
                  then the zigzag row by row and the apex last. Every bulb burns for a
                  while, gutters (three dips) and goes out, so a lit stretch travels round
                  the house behind the lamplighter. Rendered in closed form: any frame for
                  any time, whether played from the start or jumped to.

Structure is found from geometry, never from run names or bulb numbers: the roofline
chains (showpieces._roof_chains), the zigzag rows (night_sky._zigzag, the Tip's rows
included), the apex (dusk_depth.apex_point) and the honeycomb (hexcanvas.true). The top
chain is the highest roofline, the lowest chain the lowest; route distances come from a
shortest-path walk over the chains with their ends bridged. A target with no chains or
no zigzag (a stranger's house, a single run) still plays: the missing parts are skipped
and leftovers are reached by straight-line distance.

All five are @frame_effect generators but pure functions of the layer clock (no state
needed beyond caches), so any frame can be rendered for any time and the same times give
the same frames, whatever order the times come in (a seek, a scrub, the clock stepping
back); the caches are keyed by the parameters they depend on, so a live edit takes effect
at once. Colours are pre-gamma (output gamma 2.8): darkness is used on purpose, standing
colours sit at 0.6 or more so they read after gamma, flashes are saturated colour or pure
white, and one-off flashes last at least 0.1 s so they survive the governor's 12 fps.
"""
from __future__ import annotations

import bisect
import heapq
import math
import random
import time as _time

from .. import geometry as geo
from ..color import BLACK, hash01, lerp
from ..effects import Param, frame_effect
from ..effects import Tone
from . import dusk_depth, hexcanvas as hx, night_sky, showpieces

GROUP = "Across the house (2D)"
WHITE = (1.0, 1.0, 1.0)
TAU = 2 * math.pi
BRIDGE = 8.0                  # chain ends this close are joined
_now = _time.time             # wall clock for the salvo's optional clock finale (patched by tests)


# ====================================================================== small helpers
def _sc(c, v):
    return (c[0] * v, c[1] * v, c[2] * v)


def _addc(a, c, w):
    return (a[0] + c[0] * w, a[1] + c[1] * w, a[2] + c[2] * w)


def _mx(a, c, w=1.0):
    return (max(a[0], c[0] * w), max(a[1], c[1] * w), max(a[2], c[2] * w))


def _smooth(x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    return x * x * (3 - 2 * x)


def _finish(frame, idx):
    for i in idx:
        r, g, b = frame[i]
        if not (0.0 <= r <= 1.0 and 0.0 <= g <= 1.0 and 0.0 <= b <= 1.0):
            frame[i] = (min(1.0, max(0.0, r)), min(1.0, max(0.0, g)), min(1.0, max(0.0, b)))
    return frame


def _idx(ctx):
    n = len(ctx.layout.pixels)
    return n, [i for i in ctx.idx if 0 <= i < n]


def _rng(*ints) -> random.Random:
    h = 1469598103
    for v in ints:
        h = (h * 1000003 + int(v) * 7919 + 17) % (1 << 61)
    return random.Random(h)


# ====================================================================== house structure
def house(layout, idx) -> dict:
    """The target's structure, cached per layout and target:
    ax, ay       the apex (dusk_depth.apex_point)
    chains       roofline Paths, highest first; top / low (None if only one chain)
    rows         zigzag rows bottom first, each left to right (the Tip's rows on top)
    zy           per zigzag bulb its height with the rows evenly spaced (as hung)
    tip          zigzag bulbs on a run that continues it (the Tip)
    slope        top-chain bulbs on the gable outline: {i: +1 north / -1 south}
    k0           index in top.order of the outline's apex bulb (None without an outline)
    feet         (north foot k, south foot k) along top.order
    d, side      route distance to the apex and the side (+1 north, -1 south, 0 apex)
    crown        the bulbs at the very apex (bursts, heartbeats)
    hc           the honeycomb in true proportions (None without a zigzag)"""
    key = ("holiday-motion", tuple(idx))
    c = geo._cache(layout)
    if key in c:
        return c[key]
    px = layout.pixels
    ax, ay = dusk_depth.apex_point(layout, idx)
    rows = night_sky._zigzag(layout, idx)
    zset = {i for r in rows for i in r}
    chains = [p for p in showpieces._roof_chains(layout, idx) if not (set(p.order) & zset)]
    chains.sort(key=lambda p: -sum(p.y) / len(p.y))
    top = chains[0] if chains else None
    low = chains[-1] if len(chains) >= 2 else None
    # the zigzag's rows evenly spaced between its bottom and top rows (as hung)
    zy = {}
    if rows:
        ys = [sum(px[i].y for i in r) / len(r) for r in rows]
        gap = (ys[-1] - ys[0]) / (len(rows) - 1) if len(rows) > 1 else 0.0
        for k, r in enumerate(rows):
            for i in r:
                zy[i] = ys[0] + k * gap
    tip = {i for i in zset if getattr(px[i], "ext", False)}
    # the gable outline on the top chain: downhill both ways from its bulb nearest the apex
    slope, k0, feet = {}, None, (None, None)
    if top is not None:
        k0 = min(range(len(top.order)), key=lambda k: math.hypot(top.x[k] - ax, top.y[k] - ay))
        if math.hypot(top.x[k0] - ax, top.y[k0] - ay) > 3.0:
            k0 = None
    if k0 is not None:
        ends = []
        for step in (1, -1):
            k = k0
            while 0 <= k + step < len(top.order) and top.y[k + step] < top.y[k] - 1e-6:
                k += step
            ends.append(k)
        fwd_north = top.x[min(len(top.order) - 1, k0 + 1)] > top.x[max(0, k0 - 1)]
        north_k, south_k = (ends[0], ends[1]) if fwd_north else (ends[1], ends[0])
        feet = (north_k, south_k)
        for k in range(min(ends), max(ends) + 1):
            if k == k0:
                slope[top.order[k]] = 0
            else:
                north = (k > k0) == fwd_north
                slope[top.order[k]] = 1 if north else -1
    d, side = _route_distances(layout, chains, top, k0, ax, ay)
    # zigzag cells: the distance at their height on their side's outline
    prof = {1: [], -1: []}
    for i, s in slope.items():
        for sd in ((1, -1) if s == 0 else (s,)):
            prof[sd].append((px[i].y, d.get(i, 0.0)))
    for s in prof:
        prof[s].sort()

    def at_height(s, y, x):
        pts = prof[s]
        if len(pts) < 2:
            return math.hypot(x - ax, (y - ay) * 1.5)
        if y <= pts[0][0]:
            return pts[0][1] + (pts[0][0] - y) * 1.5
        if y >= pts[-1][0]:
            return max(0.0, pts[-1][1] - (y - pts[-1][0]) * 1.5)
        k = bisect.bisect_left(pts, (y, -1e9))
        (y0, d0), (y1, d1) = pts[k - 1], pts[k]
        f = (y - y0) / max(1e-9, y1 - y0)
        return d0 + (d1 - d0) * f
    zd = {}                                     # per zigzag bulb: (distance north, distance south)
    for r in rows:
        for i in r:
            zd[i] = (at_height(1, zy[i], px[i].x), at_height(-1, zy[i], px[i].x))
            d[i] = min(zd[i])
            side[i] = 0
    # anything else (short runs, stray bulbs): its nearest routed bulb plus the gap
    routed = [i for i in d]
    for i in idx:
        if i in d:
            continue
        if routed:
            j = min(routed, key=lambda j: math.hypot(px[j].x - px[i].x, px[j].y - px[i].y))
            d[i] = d[j] + math.hypot(px[j].x - px[i].x, px[j].y - px[i].y)
            side[i] = side.get(j, 0) or (1 if px[i].x > ax else -1)
        else:
            d[i] = math.hypot(px[i].x - ax, px[i].y - ay)
            side[i] = 1 if px[i].x > ax else -1
    # the crown: the zigzag's top-row centre cells and the outline's apex bulbs
    hc = hx.true(layout, idx) if rows else None
    crown = []
    if hc is not None:
        crown += [cl.i for cl in hc.apex_cells if cl.i is not None and cl.i in hc.allowed]
    if top is not None and k0 is not None:
        crown += [top.order[k] for k in range(len(top.order))
                  if math.hypot(top.x[k] - ax, top.y[k] - ay) <= math.hypot(top.x[k0] - ax, top.y[k0] - ay) + 0.15]
    if not crown and idx:
        crown = sorted(idx, key=lambda i: math.hypot(px[i].x - ax, px[i].y - ay))[:2]
    out = {"ax": ax, "ay": ay, "chains": chains, "top": top, "low": low, "rows": rows, "zy": zy,
           "zset": zset, "tip": tip, "slope": slope, "k0": k0, "feet": feet, "d": d, "side": side,
           "zd": zd, "crown": list(dict.fromkeys(crown)), "hc": hc}
    c[key] = out
    return out


def _route_distances(layout, chains, top, k0, ax, ay):
    """Shortest route distance from the apex along the roofline chains, with chain ends
    bridged (ends within BRIDGE units, then the nearest ends between whatever is still
    apart). The side is the slope a bulb's route arrives on (+1 north, -1 south)."""
    px = layout.pixels
    if not chains:
        return {}, {}
    adj: dict[int, list] = {}

    def edge(a, b, w):
        adj.setdefault(a, []).append((b, w))
        adj.setdefault(b, []).append((a, w))
    for p in chains:
        for k in range(len(p.order) - 1):
            edge(p.order[k], p.order[k + 1], p.s[k + 1] - p.s[k])
        adj.setdefault(p.order[0], [])
    ends = [(ci, p.order[0]) for ci, p in enumerate(chains)] + [(ci, p.order[-1]) for ci, p in enumerate(chains)]
    comp = list(range(len(chains)))

    def find(a):
        while comp[a] != a:
            comp[a] = comp[comp[a]]
            a = comp[a]
        return a

    def dist(a, b):
        return math.hypot(px[a].x - px[b].x, px[a].y - px[b].y)
    for x in range(len(ends)):
        for y in range(x + 1, len(ends)):
            (ca, a), (cb, b) = ends[x], ends[y]
            if a != b and dist(a, b) <= BRIDGE and not (ca == cb and len(chains[ca].order) < 3):
                edge(a, b, dist(a, b))
                comp[find(ca)] = find(cb)
    while len({find(ci) for ci in range(len(chains))}) > 1:
        best = None
        for (ca, a) in ends:
            for (cb, b) in ends:
                if find(ca) != find(cb) and (best is None or dist(a, b) < best[0]):
                    best = (dist(a, b), ca, a, cb, b)
        _, ca, a, cb, b = best
        edge(a, b, dist(a, b))
        comp[find(ca)] = find(cb)
    if top is not None and k0 is not None:
        src = top.order[k0]
    else:
        src = min(adj, key=lambda i: math.hypot(px[i].x - ax, px[i].y - ay))
    d = {src: math.hypot(px[src].x - ax, px[src].y - ay)}
    side = {src: 0}
    heap = [(d[src], src)]
    while heap:
        du, u = heapq.heappop(heap)
        if du > d.get(u, 1e18):
            continue
        for v, w in adj.get(u, ()):
            nd = du + w
            if nd < d.get(v, 1e18) - 1e-9:
                d[v] = nd
                side[v] = side[u] if u != src else (1 if px[v].x > px[src].x else -1)
                heapq.heappush(heap, (nd, v))
    return d, side


# ====================================================================== meet at the apex
MA_TAIL = 9.0
MA_GLOW = 40.0               # the route keeps a fading afterglow of the pulse this far back
MA_ROWS = 11.0               # the collision pours down the zigzag at this many rows a second
MA_BURST = 0.1               # the white burst at the apex (a frame even at 12 fps)
MA_LOW_AFTER = 2.0           # seconds the lowest roofline glows after the shockwave passes


def _ma_plan(H, idx, P) -> dict:
    """Per side the pulse's bulbs sorted by route distance, and every bulb sorted by its
    shockwave distance."""
    px_side = {1: [], -1: []}
    d, side, zd = H["d"], H["side"], H["zd"]
    for i in idx:
        if i in zd:
            continue
        s = side.get(i, 0)
        for sd in ((1, -1) if s == 0 else (s,)):
            px_side[sd].append((d[i], i, 1.0))
    # on the zigzag the pulses climb the ends of the rows on their own side
    for r in H["rows"]:
        live = [i for i in r if i in zd]
        if not live:
            continue
        if len(live) == 1:
            i = live[0]
            px_side[1].append((zd[i][0], i, 1.0))
            px_side[-1].append((zd[i][1], i, 1.0))
            continue
        north, south = live[-1], live[0]
        px_side[1].append((zd[north][0], north, 1.0))
        px_side[-1].append((zd[south][1], south, 1.0))
        if len(live) >= 4:
            px_side[1].append((zd[live[-2]][0], live[-2], 0.45))
            px_side[-1].append((zd[live[1]][1], live[1], 0.45))
    for s in px_side:
        px_side[s].sort()
    D = {s: (px_side[s][-1][0] if px_side[s] else 0.0) for s in px_side}
    zs = H["zset"]
    shock = sorted((d[i], i) for i in idx if i not in zs)
    # on the zigzag the shockwave pours down row by row from the top
    nrow = len(H["rows"])
    zshock = sorted((float(nrow - 1 - r), i) for r, row in enumerate(H["rows"]) for i in row if i in set(idx))
    lowset = set(H["low"].order) if H["low"] is not None else set()
    lowshock = [e for e in shock if e[1] in lowset]
    return {"side": px_side, "sd": {s: [e[0] for e in px_side[s]] for s in px_side}, "D": D,
            "shock": shock, "shock_d": [e[0] for e in shock], "zshock": zshock,
            "low": [i for i in idx if i in lowset], "lowshock": lowshock,
            "lowshock_d": [e[0] for e in lowshock],
            "far": max([d[i] for i in idx] or [1.0])}


def ma_schedule(D_north: float, D_south: float, far: float, P) -> dict:
    """The cycle: arrival times at the apex (the build with launches easing from every 6 s to
    every 1.5 s over `build` seconds, then six pairs in two seconds), and its length (the
    last shockwave home, then four seconds of darkness)."""
    v = 22.0 * P["speed"]
    vs = 40.0 * P["speed"]
    lead = max(D_north, D_south) / v + 0.3
    arr = [lead]
    build = P["build"]
    while True:
        f = _smooth((arr[-1] - lead) / max(1e-6, build))
        nxt = arr[-1] + 6.0 - 4.5 * f
        if nxt - lead > build:
            break
        arr.append(nxt)
    fin = arr[-1] + 1.5
    arr += [fin + k * 0.4 for k in range(6)]
    end_light = arr[-1] + far / vs + 1.2
    return {"arrivals": arr, "finale": fin, "dark_from": end_light, "cycle": end_light + 4.0,
            "v": v, "vs": vs, "launch": {1: [a - D_north / v for a in arr], -1: [a - D_south / v for a in arr]}}


@frame_effect("meet_at_apex", "Meet at the apex", [
    Param("color_north", "color", "#ff1020", "North colour", help="the pulses that come in from the north end"),
    Param("color_south", "color", "#10ff30", "South colour", help="the pulses that come in from the south end"),
    Param("alternate", "bool", False, "Swap sides every other pair",
          help="every other pair the two colours trade sides (off: each colour keeps its end)"),
    Param("collision_color", "color", "#000000", "Collision colour",
          help="the shockwave sent back from the apex; black = the two colours mixed and brightened toward white"),
    Param("base", "color", "#0c0204", "Background", help="what the house shows between pulses (dark reads best)"),
    Param("low_glow", "color", "#000000", "Lowest roofline glow",
          help="a steady glow on the lowest roofline (it washes the porch below); black = the background"),
    Param("speed", "number", 1.0, "Speed", 0.3, 3.0, 0.05, help="1 = about 22 bulbs a second"),
    Param("build", "number", 90, "Build-up (s)", 10, 600, 5,
          help="how long the launches take to speed up from every 6 s to every 1.5 s before the finale"),
    Param("start_at", "number", 40, "Start at (s)", 0, 600, 1,
          help="where in the cycle a fresh start begins (40 s shows waves already overlapping)"),
    Param("seed", "int", 7, "Seed", 0, 9999, 1),
    Tone("burst_color", "#ffffff", "Apex burst colour",
         "the burst as the pulses collide and the sparkles in the shockwave's wake"),
], "Pairs of pulses leave the two far ends of the house together, race in along the rooflines, "
   "climb both sides of the gable and collide at the apex: a white burst, then a shockwave runs "
   "back down to both ends with a sparkling wake. The longer route launches first so both always "
   "arrive together. Launches speed up from every 6 s to every 1.5 s, finish with six pairs in two "
   "seconds, then four seconds of darkness.", group=GROUP)
def meet_at_apex(t, ctx, P, st):
    L = ctx.layout
    n, idx = _idx(ctx)
    frame = [BLACK] * n
    if not idx:
        return frame
    H = house(L, idx)
    key = (showpieces._sig(ctx), P["speed"], P["build"])
    if st.get("key") != key:
        st["key"] = key
        st["plan"] = plan = _ma_plan(H, idx, P)
        st["sched"] = ma_schedule(plan["D"][1], plan["D"][-1], plan["far"], P)
    plan, S = st["plan"], st["sched"]
    cyc = S["cycle"]
    tau = (ctx.clock + P["start_at"]) % cyc
    cn, cs = P["color_north"], P["color_south"]
    coll = P["collision_color"]
    burst = P.get("burst_color", WHITE)
    if max(coll) <= 0.0:
        coll = lerp(lerp(cn, cs, 0.5), burst, 0.35)
        m = max(coll) or 1.0
        coll = _sc(coll, 1.0 / m)
    lit = tau < S["dark_from"]
    base = P["base"] if lit else BLACK
    for i in idx:
        frame[i] = base
    if lit and max(P["low_glow"]) > 0:
        for i in plan["low"]:
            frame[i] = _mx(frame[i], P["low_glow"])
    v, vs = S["v"], S["vs"]
    seed = P["seed"]
    crown = H["crown"]
    for k, a in enumerate(S["arrivals"]):
        swap = P["alternate"] and k % 2 == 1
        # the two pulses on their way in (their tails drain into the apex after arrival)
        for sd in (1, -1):
            h = v * (a - tau)                        # head: distance still to go
            if h > plan["D"][sd] + 1.0 or h < -MA_GLOW:
                continue
            col = (cn if sd == 1 else cs) if not swap else (cs if sd == 1 else cn)
            ds_list, ent = plan["sd"][sd], plan["side"][sd]
            lo = bisect.bisect_left(ds_list, h - 1.0)
            hi = bisect.bisect_right(ds_list, h + MA_GLOW)
            for e in range(lo, hi):
                dd, i, wgt = ent[e]
                x = dd - h
                w = (1.0 + x) if x < 0 else max(math.exp(-x / 2.6), 0.4 * math.exp(-x / 13.0))
                if w > 0.01:
                    frame[i] = _mx(frame[i], col, w * wgt)
        age = tau - a
        if age < 0 or age > plan["far"] / vs + 1.2:
            continue
        # the collision fills the zigzag from the top down and lingers
        ry = age * MA_ROWS
        for e in range(bisect.bisect_right(plan["zshock"], (ry + 1.5, 1 << 30))):
            rr, i = plan["zshock"][e]
            x = rr - ry
            w = math.exp(-(x / 0.7) ** 2) if x > 0 else math.exp(x / 6.0)
            if w > 0.01:
                if x < 0 and hash01(i, k, int(age * 12), seed) > 0.85:
                    frame[i] = _mx(frame[i], burst, w)
                else:
                    frame[i] = _mx(frame[i], coll, w)
        # the collision: a white burst at the apex, then the shockwave back out
        if age < MA_BURST:
            for i in crown:
                frame[i] = burst
        r = vs * age - 1.0
        sdl, sh = plan["shock_d"], plan["shock"]
        lo = bisect.bisect_left(sdl, r - 9.0)
        hi = bisect.bisect_right(sdl, r + 2.0)
        slot = int(age * 14)
        for e in range(lo, hi):
            dd, i = sh[e]
            x = dd - r
            if x > 0:
                w = math.exp(-(x / 0.8) ** 2)
            else:
                w = math.exp(x / 1.5)
                if hash01(i, k, slot, seed) > 0.78:
                    w = max(w, 0.9 * math.exp(x / 8.0))
                    if w > 0.05:
                        frame[i] = _mx(frame[i], burst, w)
                        continue
            if w > 0.01:
                frame[i] = _mx(frame[i], coll, w)
        # the lowest roofline keeps an afterglow of the shockwave for a second or two
        ldl, ls = plan["lowshock_d"], plan["lowshock"]
        for e in range(bisect.bisect_left(ldl, r - vs * MA_LOW_AFTER), bisect.bisect_left(ldl, r - 2.0)):
            dd, i = ls[e]
            w = 0.6 * math.exp(-((r - dd) / vs) / 0.8)
            if w > 0.01:
                frame[i] = _mx(frame[i], coll, w)
    return _finish(frame, idx)


# ====================================================================== salvo
SV_DECAY = 0.35
SV_CORE = 0.1                # each bulb's white core (seen even at 12 fps)
SV_RINGS = 25.0              # zigzag rings per second
SV_TOP = 40.0                # top roofline: bulbs per second outward
SV_LOW_T = 1.0               # lowest roofline: both ends to its peak in this time
SV_FIN_GAP = 0.25
SV_GLINT = 0.4               # glitter slot: one glint per bulb per slot at most (2.5 Hz)
SV_GLINT_DECAY = 0.13
SV_HOLD = 0.3                # the white-to-gold glow holds this long before it fades


def _sv_plan(L, H, idx) -> dict:
    """Per bulb: (part, arrival s after the salvo fires). Parts: 0 zigzag, 1 top roofline
    (and any other roofline or bulb), 2 lowest roofline."""
    px = L.pixels
    part, arr = {}, {}
    hc = H["hc"]
    if hc is not None and H["rows"]:
        ap = [cl for cl in hc.apex_cells] or [hc.cells[-1]]
        for cl in hc.cells:
            if cl.i is None or cl.i not in hc.allowed:
                continue
            ring = min(showpieces._hex_dist(cl, a) for a in ap)
            part[cl.i], arr[cl.i] = 0, ring / SV_RINGS
    top, low, k0 = H["top"], H["low"], H["k0"]
    for p in H["chains"]:
        if p is low:
            ks = max(range(len(p.order)), key=lambda k: (p.y[k], -abs(p.s[k] - p.length / 2)))
            if ks in (0, len(p.order) - 1) or p.y[ks] - min(p.y) < 0.5:
                ks = min(range(len(p.order)), key=lambda k: abs(p.s[k] - p.length / 2))
            sh = p.s[ks]
            # one speed for both comets: the end nearer the peak fires later, both arrive together
            v = max(sh, p.length - sh, 1e-6) / SV_LOW_T
            for k, i in enumerate(p.order):
                part[i], arr[i] = 2, SV_LOW_T - abs(sh - p.s[k]) / v
            continue
        if p is top and k0 is not None:
            s0 = p.s[k0]
        else:
            k = min(range(len(p.order)), key=lambda k: math.hypot(p.x[k] - H["ax"], p.y[k] - H["ay"]))
            s0 = p.s[k]
        for k, i in enumerate(p.order):
            part[i], arr[i] = 1, abs(p.s[k] - s0) / SV_TOP
    for i in idx:
        if i not in part:
            part[i], arr[i] = 1, math.hypot(px[i].x - H["ax"], px[i].y - H["ay"]) / SV_TOP
    span = max(arr.values()) if arr else 0.0
    return {"part": part, "arr": arr, "span": span,
            "order": sorted(idx, key=lambda i: arr[i]), "arr_sorted": sorted(arr[i] for i in idx)}


def sv_schedule(P, span: float, cycle_no: int) -> dict:
    """One cycle: [(t0, salvo number, parts fired)] and the finale's times."""
    cyc = P["cycle"]
    rng = _rng(P["seed"], cycle_no, 41)
    fin_len = 7 * SV_FIN_GAP + span + 0.4
    white = cyc - 4.4 - 0.15                     # 3 frames of white, 2 s glitter, 2 s dark
    fin0 = white - fin_len
    events, t, size, m = [], 0.2, 1, 0
    while True:
        need = (size - 1) * 0.7 + span + 1.2
        if t + need > fin0:
            break
        for j in range(size):
            events.append((t, m, (0, 1, 2)))
            m += 1
            t += rng.uniform(0.45, 0.7) if j < size - 1 else 0.0
        t += span * 0.6 + rng.uniform(2.0, 3.5)
        size = size % 3 + 1
    for j in range(8):
        events.append((fin0 + j * SV_FIN_GAP, m, (0, 2) if j % 2 == 0 else (1,)))
        m += 1
    return {"events": events, "white": white, "glitter": white + 0.15, "dark": white + 2.15, "cycle": cyc}


@frame_effect("salvo", "Synchronised salvo", [
    Param("colors", "colors", ["#ffb020", "#f0f4ff", "#ffd890"], "Colours",
          help="each salvo gives the zigzag, the top roofline and the lowest roofline one each, rotating"),
    Param("cycle", "number", 40, "Cycle (s)", 16, 300, 1, help="sets of salvos, then the finale, then it repeats"),
    Param("intensity", "number", 1.0, "Brightness", 0.2, 1.0, 0.05),
    Param("start_at", "number", 0, "Start at (s)", 0, 300, 0.5, help="where in the cycle a fresh start begins"),
    Param("clock_finale", "bool", False, "Finale on the clock",
          help="time the finale's white-out to land on the local time below (e.g. midnight)"),
    Param("finale_at", "text", "00:00", "Finale at (HH:MM)"),
    Param("seed", "int", 3, "Seed", 0, 9999, 1),
    Tone("flash_color", "#ffffff", "Flash colour", "the hot core of every salvo and the finale's white-out"),
    Tone("gold_color", "#ff9e29", "Finale gold", "the finale's glitter cools from the flash colour to this",
         exact=(1.0, 0.62, 0.16)),
], "A choreographed pyro front across the whole house: each salvo flashes the zigzag outward "
   "from the apex in rings, fires the gable outline down and chases the top roofline out to both "
   "ends, while the lowest roofline fires inward from both ends to its peak, which flashes last. "
   "Salvos come in sets of one, two, three with darkness between; the finale is eight salvos a "
   "quarter second apart, a white-out, glitter cooling to gold, and two seconds of dark.",
   group=GROUP)
def salvo(t, ctx, P, st):
    L = ctx.layout
    n, idx = _idx(ctx)
    frame = [BLACK] * n
    if not idx:
        return frame
    H = house(L, idx)
    cyc = max(16.0, P["cycle"])
    key = (showpieces._sig(ctx), cyc, P["seed"])
    if st.get("key") != key:
        if st.get("sig") != key[0]:
            st["plan"] = _sv_plan(L, H, idx)
        st["key"], st["sig"] = key, key[0]
        st["sched"] = {}
    plan = st["plan"]
    clock = ctx.clock + P["start_at"]
    if P["clock_finale"]:
        try:
            hh, mm = (int(v) for v in str(P["finale_at"]).split(":")[:2])
        except ValueError:
            hh, mm = 0, 0
        lt = _time.localtime(_now())
        sod = lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec + (_now() % 1.0)
        diff = (sod - (hh * 3600 + mm * 60) + 43200.0) % 86400.0 - 43200.0   # nearest occurrence
        clock = diff + (cyc - 4.55)
    cn = int(clock // cyc)
    tau = clock - cn * cyc
    sched = st["sched"]
    for c in (cn, cn - 1):
        if c not in sched:
            if len(sched) > 6:
                sched.clear()
            sched[c] = sv_schedule(P, plan["span"], c)
    S, S_prev = sched[cn], sched[cn - 1]
    white = P.get("flash_color", WHITE)
    cols = P["colors"] or [white]
    K = len(cols)
    gain = P["intensity"]
    part, arr = plan["part"], plan["arr"]
    span = plan["span"]
    if tau >= S["white"]:
        if tau < S["glitter"]:
            for i in idx:
                frame[i] = _sc(white, gain)
            return frame
        if tau < S["dark"]:
            # glitter cooling from white to gold: a held glow that fades, and full-brightness
            # glints, each bulb on its own phase (no more than one per bulb per SV_GLINT)
            age = tau - S["glitter"]
            cool = age / 2.0
            gold = P.get("gold_color", (1.0, 0.62, 0.16))
            basec = lerp(white, gold, min(1.0, cool * 1.6))
            fade = 0.7 if age < SV_HOLD else 0.7 * math.exp(-(age - SV_HOLD) / 0.5)
            glint = lerp(white, gold, min(1.0, cool * 1.3))
            pg = 0.25 - 0.13 * cool
            seed = P["seed"]
            gl = age - SV_HOLD
            c0 = _sc(basec, fade * gain)
            for i in idx:
                c = c0
                if gl >= 0:
                    u = gl - hash01(i, cn, seed, 77) * SV_GLINT
                    if u >= 0:
                        slot = int(u / SV_GLINT)
                        in_slot = u - slot * SV_GLINT
                        if in_slot < 0.3 and hash01(i, slot, cn, seed) < pg:
                            c = _mx(c, glint, math.exp(-in_slot / SV_GLINT_DECAY) * gain)
                frame[i] = c
            return frame
        return frame
    for (pcn, ss) in ((cn, S), (cn - 1, S_prev)):
        off = 0.0 if pcn == cn else cyc
        for (t0, m, parts) in ss["events"]:
            age0 = tau + off - t0
            if age0 < 0 or age0 > span + 2.2:
                continue
            ca = (cols[m % K], cols[(m + 1) % K], cols[(m + 2) % K])
            for i in idx:
                pi = part[i]
                if pi not in parts:
                    continue
                age = age0 - arr[i]
                if age < 0 or age > 2.0:
                    continue
                w = math.exp(-age / SV_DECAY)
                c = ca[pi]
                if age < SV_CORE:
                    c = lerp(white, c, age / SV_CORE)
                frame[i] = _addc(frame[i], c, w * gain)
    return _finish(frame, idx)


# ====================================================================== power cut
PC_FAIL = 9.0                # seconds for every zone to die
PC_DARK = 2.0
PC_BEAT = 0.9
PC_RELIGHT = 4.5
PC_UNIT = 0.7                # one zone's death: dip, stutters, off
PC_INRUSH = 0.1              # the warm-white inrush as a zone relights (a frame even at 12 fps)
PC_CLICK = 0.1


def pc_timeline(nz: int, cyc: float) -> dict:
    """When things happen in one cycle (seconds from its start): the first zone fails at
    `fail` and the next every `step`; all dark from `dark`; the heartbeat at `beat`; zones
    relight from `relight` every `rstep` (the last zone to fail first); all back by `done`."""
    fail0 = max(3.0, cyc - 26.0)
    step = min(0.8, PC_FAIL / max(1, nz))
    dark0 = fail0 + (nz - 1) * step + PC_UNIT
    beat0 = dark0 + PC_DARK
    rel0 = beat0 + PC_BEAT + 0.3
    rstep = min(0.4, PC_RELIGHT / max(1, nz))
    return {"fail": fail0, "step": step, "dark": dark0, "beat": beat0, "relight": rel0, "rstep": rstep,
            "done": rel0 + (nz - 1) * rstep + 0.4}


def _pc_zones(L, H, idx) -> list[list[int]]:
    """Zones in the order they die: the lowest roofline in thirds from its north-east end,
    the top roofline's south part, front part, north part, the gable outline, the zigzag
    row by row from the bottom, then the Tip. Anything else joins the zone of its nearest
    bulb; with no structure at all, six groups by height then left to right."""
    px = L.pixels
    zones: list[list[int]] = []
    low, top, k0 = H["low"], H["top"], H["k0"]
    if low is not None:
        order = list(low.order)
        if px[order[-1]].x > px[order[0]].x:
            order.reverse()
        n3 = len(order)
        zones += [order[k * n3 // 3:(k + 1) * n3 // 3] for k in range(3)]
    for p in H["chains"]:
        if p is low or p is top:
            continue
        zones.append(list(p.order))
    if top is not None:
        order = list(top.order)
        if k0 is not None and H["slope"]:
            nk, sk = H["feet"]
            lo_k, hi_k = min(nk, sk), max(nk, sk)
            outline = order[lo_k:hi_k + 1]
            north_first = nk < sk
            north = order[:lo_k] if north_first else order[hi_k + 1:]
            south = order[hi_k + 1:] if north_first else order[:lo_k]
            if not north_first:
                south = south[::-1]
            # south: from the outline's foot outward; its nearer half is the front
            half = len(south) // 2
            front, far = south[:half], south[half:]
            zones += [z for z in (far, front, north, outline) if z]
        else:
            zones.append(order)
    rows = H["rows"]
    tip = H["tip"]
    tz = []
    for r in rows:
        own = [i for i in r if i not in tip]
        if own:
            zones.append(own)
        tz += [i for i in r if i in tip]
    if tz:
        zones.append(tz)
    zones = [z for z in zones if z]
    have = {i for z in zones for i in z}
    rest = [i for i in idx if i not in have]
    if not zones:
        rest.sort(key=lambda i: (px[i].y, px[i].x))
        k = max(1, min(6, len(rest)))
        return [rest[j * len(rest) // k:(j + 1) * len(rest) // k] for j in range(k)]
    if rest:
        where = {i: zi for zi, z in enumerate(zones) for i in z}
        assigned = list(where)
        for i in rest:
            j = min(assigned, key=lambda j: math.hypot(px[j].x - px[i].x, px[j].y - px[i].y))
            zones[where[j]].append(i)
    return zones


def _pc_route(L, H, idx) -> list[int]:
    """The presence's route: the lowest roofline, the top roofline, then the zigzag rows."""
    out = []
    for p in ([H["low"]] if H["low"] is not None else []) + [c for c in H["chains"] if c is not H["low"]]:
        out += list(p.order)
    for r in H["rows"]:
        out += list(r)
    have = set(out)
    out += [i for i in idx if i not in have]
    return out


def _pc_walk(n_route: int, seg_ends: list[int], seed: int, cycle_no: int, length: float) -> list:
    """Knots (t, position, velocity) of the presence's walk for one cycle: a random walk with
    momentum, 0.5-3 bulbs/s, sometimes stopping, now and then jumping to another chain."""
    rng = _rng(seed, cycle_no, 97)
    pos = rng.uniform(0, n_route - 1)
    vel = rng.choice((-1, 1)) * rng.uniform(0.5, 3.0)
    knots, t = [], 0.0
    while t <= length + 4.0:
        knots.append((t, pos, vel))
        dt = 1.5
        if rng.random() < 0.18:
            nv = 0.0
        else:
            target = rng.choice((-1, 1)) * rng.uniform(0.5, 3.0)
            nv = 0.6 * vel + 0.4 * target
            if 0 < abs(nv) < 0.5:
                nv = math.copysign(0.5, nv)
        pos += (vel + nv) / 2 * dt
        if pos < 0 or pos > n_route - 1:
            pos = min(n_route - 1.0, max(0.0, pos))
            nv = -nv
        if int((t + dt) // 10) != int(t // 10) and rng.random() < 0.1 and len(seg_ends) > 1:
            seg = rng.randrange(len(seg_ends))
            a = seg_ends[seg - 1] if seg else 0
            pos = rng.uniform(a, max(a, seg_ends[seg] - 1))
        vel = nv
        t += dt
    return knots


def _pc_pos(knots, t):
    k = min(len(knots) - 2, max(0, int(t // 1.5)))
    t0, p0, v0 = knots[k]
    t1, _, v1 = knots[k + 1]
    u = t - t0
    acc = (v1 - v0) / max(1e-6, t1 - t0)
    return p0 + v0 * u + 0.5 * acc * u * u


def _pc_zone_level(z_t: float, rng_list, relight_t: float | None, tau: float) -> float:
    """A zone's brightness multiplier: 1 until it fails at z_t; the brownout dip, the
    fluorescent stutters, then off; back on at relight_t with relay-click flicker."""
    if relight_t is not None and tau >= relight_t:
        a = tau - relight_t
        if a < PC_INRUSH:
            return -1.0                               # the inrush frame: warm white
        for c0, c1 in rng_list[1]:
            if c0 <= a < c1:
                return 0.0
        return 1.0
    if tau < z_t:
        return 1.0
    a = tau - z_t
    if a < 0.1:
        return 0.4
    if a < PC_UNIT:
        for s0, s1, lv in rng_list[0]:
            if s0 <= a < s1:
                return lv
        return 0.0
    return 0.0


@frame_effect("power_cut", "Power cut", [
    Param("colors", "colors", ["#00ff29", "#a000ff", "#40ff10", "#ff0010"], "Colours",
          help="roofline, lower roofline and gable, embers, the very top"),
    Param("cycle", "number", 45, "Cycle (s)", 30, 300, 1, help="normal, the failure, darkness, the heartbeat, power back"),
    Param("presence", "bool", True, "Something in the house",
          help="an unseen presence wanders the house, killing the bulbs it passes"),
    Param("start_at", "number", 18, "Start at (s)", 0, 300, 0.5,
          help="where in the cycle a fresh start begins (18 s: just before the power fails)"),
    Param("seed", "int", 13, "Seed", 0, 9999, 1),
    Tone("inrush_color", "#ffd99e", "Inrush flash colour", "the warm flash as each zone's power comes back",
         exact=(1.0, 0.85, 0.62)),
], "Halloween colours (acid green roofline, deep violet below, embers on the gable, a red top) "
   "while something unseen wanders the house: bulbs go dead where it is and brown out at its "
   "edges. Then the power fails zone by zone from the bottom of the house up, every bulb goes "
   "out for two seconds, one red heartbeat beats at the apex, and the lights come back in "
   "reverse with an inrush flash and relay clicks.", group=GROUP)
def power_cut(t, ctx, P, st):
    L = ctx.layout
    n, idx = _idx(ctx)
    frame = [BLACK] * n
    if not idx:
        return frame
    px = L.pixels
    H = house(L, idx)
    sig = showpieces._sig(ctx)
    cols = list(P["colors"]) + [(0.0, 1.0, 0.16), (0.63, 0.0, 1.0), (0.25, 1.0, 0.06), (1.0, 0.0, 0.06)][len(P["colors"]):]
    green, violet, ember, red = cols[:4]
    pkey = (sig, P["seed"], P["cycle"])
    if st.get("key") != pkey:
        st["key"] = pkey
        zones = _pc_zones(L, H, idx)
        zone_of = {i: zi for zi, z in enumerate(zones) for i in z}
        route = _pc_route(L, H, idx)
        seg_ends, acc = [], 0
        for p in ([H["low"]] if H["low"] is not None else []) + [c for c in H["chains"] if c is not H["low"]]:
            acc += len(p.order)
            seg_ends.append(acc)
        zrows = {}
        for r_i, r in enumerate(H["rows"]):
            for i in r:
                zrows[i] = r_i
        if H["rows"]:
            seg_ends.append(len(route))
        low = set(H["low"].order) if H["low"] is not None else set()
        role = {}
        for i in idx:
            if i in H["tip"]:
                role[i] = 3
            elif i in H["zset"]:
                role[i] = 2
            elif i in low:
                role[i] = 1
            else:
                role[i] = 0
        st.update(zones=zones, zone_of=zone_of, route=route, seg_ends=seg_ends,
                  upos={i: k for k, i in enumerate(route)}, zrows=zrows, role=role,
                  crown=H["crown"] or idx[:1], walks={}, flick={})
    zones, zone_of, role = st["zones"], st["zone_of"], st["role"]
    cyc = max(30.0, P["cycle"])
    clock = ctx.clock + P["start_at"]
    cn = int(clock // cyc)
    tau = clock - cn * cyc
    nz = len(zones)
    TL = pc_timeline(nz, cyc)
    fail0, step, dark0, beat0, rel0, rstep = (TL[k] for k in ("fail", "step", "dark", "beat", "relight", "rstep"))
    seed = P["seed"]
    fl = st["flick"]
    if fl.get("cn") != cn:
        fl.clear()
        fl["cn"] = cn
        for zi in range(nz):
            rng = _rng(seed, zi, cn)
            k = rng.randint(3, 6)
            cuts = sorted(rng.uniform(0.1, PC_UNIT) for _ in range(2 * k))
            stut = [(cuts[2 * j], cuts[2 * j + 1], rng.uniform(0.45, 1.0)) for j in range(k)]
            clicks = []
            for _ in range(rng.randint(1, 2)):
                c0 = rng.uniform(0.15, 0.35)
                clicks.append((c0, c0 + PC_CLICK))
            fl[zi] = (stut, clicks)
    # the normal look
    shimmer_t = clock * 2.3
    presence_on = P["presence"] and tau < fail0 and tau > 0.5
    pm = {}
    if presence_on:
        route, upos = st["route"], st["upos"]
        walks = st["walks"]
        if cn not in walks:
            if len(walks) > 3:
                walks.clear()
            walks[cn] = _pc_walk(len(route), st["seg_ends"], seed, cn, fail0)
        kn = walks[cn]
        zrows = st["zrows"]
        for lag, keep in ((0.0, 1.0), (1.0, 0.66), (2.0, 0.33)):
            tt = tau - lag
            if tt < 0:
                continue
            p = _pc_pos(kn, tt)
            pr = None
            if zrows:
                pr = zrows.get(route[min(len(route) - 1, max(0, int(round(p))))])
            lo, hi = int(p - 9), int(p + 10)
            for u in range(max(0, lo), min(len(route), hi)):
                i = route[u]
                if i in zrows:
                    continue
                m = 1 - math.exp(-((u - p) / 6.0) ** 2)
                m = 1 - keep * (1 - m)
                pm[i] = min(pm.get(i, 1.0), m)
            if pr is not None:
                for i, r in zrows.items():
                    if r >= pr:
                        m = 0.04
                    else:
                        m = 1 - math.exp(-((pr - r) / 1.3) ** 2)
                    m = 1 - keep * (1 - m)
                    pm[i] = min(pm.get(i, 1.0), m)
        slot = int(clock * 20)
        for i, m in list(pm.items()):
            if 0.12 < m < 0.9 and hash01(i, slot, seed, 5) < 0.3:
                pm[i] = m * 0.3
    zl = {}
    for zi in range(nz):
        z_t = fail0 + zi * step
        rel_t = rel0 + (nz - 1 - zi) * rstep
        zl[zi] = _pc_zone_level(z_t, fl[zi], rel_t if tau >= beat0 else None, tau)
    inrush = P.get("inrush_color", (1.0, 0.85, 0.62))
    for i in idx:
        rl = role[i]
        if rl == 0:
            sh = 0.9 + 0.1 * math.sin(shimmer_t + (i * 2.399) % TAU)
            c = _sc(green, sh)
        elif rl == 1:
            c = violet
        elif rl == 2:
            e = hash01(i, seed, 17)
            if e < 0.1:
                c = _sc(ember, 0.7 + 0.3 * math.sin(clock * (0.9 + e * 4) + i))
            else:
                c = _sc(violet, 0.6)
        else:
            c = _sc(red, 0.6)
        lv = zl[zone_of.get(i, 0)]
        if lv < 0:
            frame[i] = inrush
            continue
        m = lv * pm.get(i, 1.0)
        frame[i] = _sc(c, m) if m < 1.0 else c
    # the heartbeat at the apex in the dark
    if beat0 <= tau < beat0 + PC_BEAT:
        a = tau - beat0
        lub = math.exp(-((a - 0.12) / 0.07) ** 2)
        dub = 0.8 * math.exp(-((a - 0.42) / 0.08) ** 2)
        beat = max(lub, dub)
        dist = H["d"]
        for i in idx:
            if dist.get(i, 99.0) < 2.4:
                frame[i] = _sc(red, 0.45 * beat)
        for i in st["crown"]:
            frame[i] = _sc(red, beat)
    return _finish(frame, idx)


# ====================================================================== rising tide
TD_HOLD = 20.0
TD_DRAIN = 35.0
TD_REST = 3.0
TD_FOAM = 0.35
TD_LOW = 0.6                 # the lowest roofline's heights count this much
TD_GAP = 0.5                 # empty bands of the house (no bulbs) are closed up to this height
TD_SHADE = 1.5               # depth over which the water darkens...
TD_FLOOR = 0.7               # ...to this (then no darker)
TD_FLASH = 0.15              # the house flashes as the apex goes under


def _td_heights(ys: dict, low_top: float | None = None) -> dict:
    """The heights the level climbs through: real heights with every empty band (a gap
    between neighbouring bulb heights wider than TD_GAP) closed up to TD_GAP, so the level
    spends its time where there are bulbs, not crossing the bare wall between the porch and
    the eaves. Up to low_top (the top of the lowest roofline) heights count TD_LOW of their
    size: the lower roofline is a short gauge, and the main roofline is what the street reads."""
    hs = sorted(set(ys.values()))
    mapped, acc = {}, 0.0
    for k, h in enumerate(hs):
        if k:
            g = min(TD_GAP, h - hs[k - 1])
            if low_top is not None and h <= low_top + 1e-9:
                g *= TD_LOW
            acc += g
        mapped[h] = hs[0] + acc
    return {i: mapped[y] for i, y in ys.items()}


def _td_cycle(P, y_lo: float, y_hi: float, m: int) -> dict:
    rise = max(30.0, P["tide_minutes"] * 60.0)
    rng = _rng(P["seed"], m, 211)
    pours, t = [], rng.uniform(2.0, 6.0)
    while t < rise - 10.0:
        pours.append([t, rng.uniform(0.6, 1.4), rng.choice((-1, 1)) * rng.uniform(0.6, 1.0)])
        t += rng.uniform(10.0, 25.0) * (rise / 180.0)
    if not pours:
        pours.append([2.0, 1.0, 1.0])
    rise_end = rise
    drain = 0.12 * (y_hi - y_lo) / rise
    W = sum(p[1] for p in pours)
    tot = (y_hi - y_lo) + drain * rise_end
    for p in pours:
        p[1] = tot * p[1] / W
    C = {"pours": pours, "rise_end": rise_end, "drain": drain,
         "length": rise_end + TD_HOLD + TD_DRAIN + TD_REST}
    # the moment the apex goes under: the level first reaches full (it cannot before the last
    # pour); at the latest the end of the rise
    C["covered"] = _td_first(lambda tt: _td_level(C, P, y_lo, y_hi, tt)[0] >= y_hi - 0.05,
                             pours[-1][0], rise_end) if pours else rise_end
    return C


def _td_first(ok, t0: float, t1: float) -> float:
    """The first time in [t0, t1] (to 0.05 s) when ok(t) holds; t1 if it never does. A coarse
    half-second scan, then the last half second walked forward."""
    t = t0
    while t < t1:
        if ok(t):
            u = max(t0, t - 0.5)
            while u < t and not ok(u):
                u += 0.05
            return min(u, t)
        t += 0.5
    return t1


def _td_level(C, P, y_lo, y_hi, tt: float) -> tuple[float, float]:
    """(level, tan of the tilt) at time tt into one tide."""
    sl = P["slosh"]
    zeta = 0.3 + 0.6 * (1 - sl)
    w = 1.6
    wd = w * math.sqrt(1 - zeta * zeta)
    k2 = zeta / math.sqrt(1 - zeta * zeta)
    re = C["rise_end"]
    tl = min(tt, re)
    lvl = y_lo - C["drain"] * tl
    tilt = 0.0
    for (tk, dk, kick) in C["pours"]:
        a = tt - tk
        if a <= 0:
            continue
        e = math.exp(-zeta * w * a)
        lvl += dk * (1 - e * (math.cos(wd * a) + k2 * math.sin(wd * a)))
        if sl > 0 and a < 25:
            tilt += kick * sl * 0.022 * math.exp(-0.14 * a) * math.sin(1.1 * a)
    hold_end = re + TD_HOLD
    if tt > hold_end:
        f = _smooth((tt - hold_end) / TD_DRAIN)
        lvl = lvl + (y_lo - lvl) * f
    return lvl, tilt


@frame_effect("tide", "Rising tide", [
    Param("color_below", "color", "#00c040", "Water colour"),
    Param("foam_color", "color", "#ffc000", "Surface colour", help="the foam line riding the surface"),
    Param("color_above", "color", "#002060", "Above the water"),
    Param("color_below_2", "color", "#00c040", "Next tide: water", help="every other tide uses these two"),
    Param("foam_color_2", "color", "#ffc000", "Next tide: surface"),
    Param("sky", "number", 0.05, "Above-water glow", 0, 0.5, 0.01, help="0 = dark above the surface"),
    Param("tide_minutes", "number", 3.0, "Rise time (min)", 0.5, 20, 0.5,
          help="how long the level takes to climb from below the lowest bulb to over the apex"),
    Param("slosh", "number", 0.6, "Slosh", 0, 1, 0.05, help="how much each pour rocks the surface"),
    Param("start_at", "number", -1, "Start at (s)", -1, 3600, 1,
          help="where in the cycle a fresh start begins; -1 = as the surface reaches the long flat eaves"),
    Param("seed", "int", 5, "Seed", 0, 9999, 1),
    Tone("spray_color", "#ffffff", "Spray colour",
         "the churn as each pour lands, the sparkle in the foam and the flash as the apex goes under"),
], "The whole house is one tank of liquid. The level rises over about three minutes in pours "
   "(each one sloshes the surface and churns the lowest roofline white) until the apex goes "
   "under with a flash, holds shimmering, drains, and rises again in the next colours. Below "
   "the surface: the water colour, a little darker deeper; on it: a foam line with white glints; "
   "above it: dark. The flat eaves flip all at once and the gable reads like a gauge.", group=GROUP)
def tide(t, ctx, P, st):
    L = ctx.layout
    n, idx = _idx(ctx)
    frame = [BLACK] * n
    if not idx:
        return frame
    px = L.pixels
    H = house(L, idx)
    key = (showpieces._sig(ctx), P["tide_minutes"], P["seed"], P["slosh"], P["start_at"])
    if st.get("key") != key:
        raw = {i: H["zy"].get(i, px[i].y) for i in idx}
        low_top = max((raw[i] for i in H["low"].order if i in raw), default=None) if H["low"] is not None else None
        ys = _td_heights(raw, low_top)
        y_lo, y_hi = min(ys.values()) - 0.6, max(ys.values()) + 0.2
        top = H["top"]
        if top is not None:
            cnt = {}
            for i in top.order:
                if i in ys:
                    y = round(ys[i], 2)
                    cnt[y] = cnt.get(y, 0) + 1
            eaves = max(cnt, key=lambda y: (cnt[y], -y)) if cnt else (y_lo + y_hi) / 2
        else:
            eaves = (y_lo + y_hi) / 2
        st.update(key=key, ys=ys, y_lo=y_lo, y_hi=y_hi, cyc={},
                  low=set(H["low"].order) if H["low"] is not None else set())
        start = P["start_at"]
        if start < 0:
            C = _td_cycle(P, y_lo, y_hi, 0)
            tt = _td_first(lambda u: _td_level(C, P, y_lo, y_hi, u)[0] >= eaves - TD_FOAM, 0.0, C["rise_end"])
            start = max(0.0, tt - 0.2) if tt < C["rise_end"] else 0.0
        st["start"] = start
    ys, y_lo, y_hi = st["ys"], st["y_lo"], st["y_hi"]
    cycs = st["cyc"]
    T = ctx.clock + st["start"]
    length = max(30.0, P["tide_minutes"] * 60.0) + TD_HOLD + TD_DRAIN + TD_REST
    m = int(T // length)
    if m not in cycs:
        if len(cycs) > 8:
            cycs.clear()
        cycs[m] = _td_cycle(P, y_lo, y_hi, m)
    C = cycs[m]
    tt = T - m * length
    lvl, tilt = _td_level(C, P, y_lo, y_hi, tt)
    A = P["color_below"] if m % 2 == 0 else P["color_below_2"]
    F = P["foam_color"] if m % 2 == 0 else P["foam_color_2"]
    B = _sc(P["color_above"], P["sky"])
    ax = H["ax"]
    seed = P["seed"]
    spray = P.get("spray_color", WHITE)
    slot = int(T / 0.12)
    churn = 0.0
    for (tk, _, _) in C["pours"]:
        if 0 <= tt - tk < 1.0:
            churn = max(churn, 1 - (tt - tk))
    low = st["low"]
    # the fuller the tank, the brighter the water: the climax is the brightest moment
    fill = min(1.0, max(0.0, (lvl - y_lo) / max(1e-6, y_hi - y_lo)))
    gain = 0.85 + 0.15 * fill
    floor = TD_FLOOR + (1.0 - TD_FLOOR) * fill ** 3      # and evenly lit when full
    cov = C["covered"]
    flash = 0.0 <= tt - cov < TD_FLASH
    shimmer = cov + TD_FLASH <= tt < C["rise_end"] + TD_HOLD
    y_top = y_hi - 0.2
    for i in idx:
        y = ys[i]
        ysurf = lvl + tilt * (px[i].x - ax)
        dy = y - ysurf
        if dy < -TD_FOAM:
            depth = -(dy + TD_FOAM)
            c = _sc(A, gain * (1.0 - (1.0 - floor) * min(1.0, depth / TD_SHADE)))
            if churn > 0 and i in low and hash01(i, slot, seed, 3) < 0.45 * churn:
                c = _mx(c, spray, churn)
            elif shimmer and y_top - y < TD_SHADE and hash01(i, slot, seed, 21) > 0.9:
                c = F
        elif dy <= TD_FOAM:
            c = F
            if hash01(i, slot, seed, 9) > 0.86:
                c = spray
        else:
            c = B
        frame[i] = c
    if flash:
        # the apex goes under: the whole house foams white for a moment
        w = 1.0 - (tt - cov) / TD_FLASH
        fc = lerp(F, spray, 0.6)
        for i in idx:
            frame[i] = lerp(fc, spray, w)
    return frame


# ====================================================================== lamplighter
LL_REST = 2.0
LL_GUTTER = 8.0
LL_FLARE = 0.6
LL_CATCH = 0.1               # the catch: full white-gold for a frame or two


def _ll_route(L, H, idx) -> list[list[int]]:
    """The lamplighter's round as steps (bulbs lit together): the lowest roofline from its
    north-east end, over to the top roofline's nearer end and along it to the gable, both
    sides of the gable outline from their feet, the rest of the top roofline, any other
    roofline, the zigzag rows from the bottom (each from both ends inward), the top last."""
    px = L.pixels
    steps: list[list[int]] = []
    last = None
    low, top = H["low"], H["top"]

    def from_end(p, near):
        o = list(p.order)
        if near is None:
            return o if px[o[0]].x >= px[o[-1]].x else o[::-1]
        d0 = math.hypot(px[o[0]].x - near[0], px[o[0]].y - near[1])
        d1 = math.hypot(px[o[-1]].x - near[0], px[o[-1]].y - near[1])
        return o if d0 <= d1 else o[::-1]
    if low is not None:
        o = from_end(low, None)
        steps += [[i] for i in o]
        last = (px[o[-1]].x, px[o[-1]].y)
    if top is not None:
        o = from_end(top, last)
        slope = H["slope"]
        if slope:
            first = [i for i in o]
            k = 0
            while k < len(first) and first[k] not in slope:
                k += 1
            steps += [[i] for i in first[:k]]
            # the outline: both slopes from their feet, climbing together
            sides = {1: [], -1: []}
            apex = [i for i, s in slope.items() if s == 0]
            for i, s in slope.items():
                if s:
                    sides[s].append(i)
            for s in sides:
                sides[s].sort(key=lambda i: px[i].y)
            ns = max(len(sides[1]), len(sides[-1]), 1)
            seen = set()
            for j in range(ns):
                stp = []
                for s in (1, -1):
                    lst = sides[s]
                    if lst:
                        i = lst[min(len(lst) - 1, round(j * (len(lst) - 1) / max(1, ns - 1)))]
                        if i not in seen:
                            stp.append(i)
                            seen.add(i)
                if stp:
                    steps.append(stp)
            if apex:
                steps.append(apex)
            rest = [i for i in first[k:] if i not in slope]
            # the remaining stretch, outward from the far foot
            steps += [[i] for i in rest]
            last = (px[rest[-1]].x, px[rest[-1]].y) if rest else last
        else:
            steps += [[i] for i in o]
            last = (px[o[-1]].x, px[o[-1]].y)
    for p in H["chains"]:
        if p is low or p is top:
            continue
        o = from_end(p, last)
        steps += [[i] for i in o]
        last = (px[o[-1]].x, px[o[-1]].y)
    for r in H["rows"]:
        a, b = 0, len(r) - 1
        while a <= b:
            steps.append([r[a]] if a == b else [r[a], r[b]])
            a += 1
            b -= 1
    have = {i for s in steps for i in s}
    rest = [i for i in idx if i not in have]
    if rest:
        rest.sort(key=lambda i: -math.hypot(px[i].x - H["ax"], px[i].y - H["ay"]))
        steps += [[i] for i in rest]
    return steps


def ll_state(steps_n: int, P) -> dict:
    lap = steps_n * P["pace"] + LL_REST
    life = P["lifetime_min"] * 60.0 if P["lifetime_min"] > 0 else 0.6 * lap
    return {"lap": lap, "life": life, "offset": 0.0 if P["first_lap"] else 1.35 * lap}


@frame_effect("lamplighter", "Lamplighter", [
    Param("color", "color", "#ff9a3a", "Candle colour", help="a warm white made from red, some green, a little blue"),
    Param("accent_color", "color", "#ff9a3a", "Every fifth bulb", help="a second candle colour for every fifth bulb"),
    Param("pace", "number", 0.7, "Seconds per bulb", 0.1, 5, 0.05, help="how long the lamplighter takes per bulb"),
    Param("lifetime_min", "number", 0, "Burn time (min)", 0, 60, 0.5,
          help="how long a bulb burns before it gutters out; 0 = about 60% of a round, so a lit "
               "stretch travels round the house"),
    Param("first_lap", "bool", False, "Start in the dark",
          help="start with every bulb out (off: start part way round, the house already 60% lit)"),
    Param("seed", "int", 11, "Seed", 0, 9999, 1),
    Tone("flicker_color", "#ff6b0f", "Flicker colour", "the deeper orange each flame flickers towards",
         exact=(1.0, 0.42, 0.06)),
    Tone("catch_color", "#ffe6a8", "Catch colour",
         "the white-gold flare as each bulb takes, and the lantern's glow on the next bulb", exact=(1.0, 0.9, 0.66)),
], "An unhurried lamplighter walks the house lighting each bulb to bright candlelight, with a "
   "white-gold catch as it takes: along the lower roofline, up both sides of the gable, round "
   "the top roofline, then the zigzag row by row and the apex last, and round again. Every bulb "
   "burns for a while, gutters with three dips and goes out, so the lit stretch slowly travels "
   "round the house.", group="Scenes")
def lamplighter(t, ctx, P, st):
    L = ctx.layout
    n, idx = _idx(ctx)
    frame = [BLACK] * n
    if not idx:
        return frame
    H = house(L, idx)
    sig = (showpieces._sig(ctx), P["seed"])
    if st.get("key") != sig:
        steps = _ll_route(L, H, idx)
        step_of, ordn = {}, {}
        k = 0
        for si, s in enumerate(steps):
            for i in s:
                step_of[i] = si
                ordn[i] = k
                k += 1
        seed = P["seed"]
        fl = {i: (0.7 + 1.1 * hash01(i, seed, 1), 2.1 + 2.9 * hash01(i, seed, 2),
                  TAU * hash01(i, seed, 3), TAU * hash01(i, seed, 4)) for i in idx}
        st.update(key=sig, steps=steps, step_of=step_of, ordn=ordn, fl=fl)
    S = ll_state(len(st["steps"]), P)
    lap, life0, pace = S["lap"], S["life"], P["pace"]
    T = ctx.clock + S["offset"]
    seed = P["seed"]
    c1, c2 = P["color"], P["accent_color"]
    deep = P.get("flicker_color", (1.0, 0.42, 0.06))
    flare = P.get("catch_color", (1.0, 0.9, 0.66))
    step_of, ordn, fl = st["step_of"], st["ordn"], st["fl"]
    head = ((T % lap) / pace) if T >= 0 else -1.0
    head_lap = math.floor(T / lap)
    for i in idx:
        k = step_of[i]
        m = math.floor((T - k * pace) / lap)
        if m < 0:
            continue
        age = T - (m * lap + k * pace)
        life = life0 * (0.8 + 0.4 * hash01(i, m, seed, 7))
        if age >= life:
            continue
        a1, a2, p1, p2 = fl[i]
        w = 0.5 + 0.3 * math.sin(T * a1 + p1) + 0.2 * math.sin(T * a2 + p2)
        base = c2 if ordn[i] % 5 == 4 else c1
        c = _sc(lerp(base, deep, 0.3 * w), 0.97 * (1 - 0.16 * w))
        if age < LL_CATCH:
            c = flare
        elif age < LL_FLARE:
            c = lerp(c, flare, 1 - (age - LL_CATCH) / (LL_FLARE - LL_CATCH))
        rem = life - age
        if rem < LL_GUTTER:
            g = rem / LL_GUTTER
            dip = max(0.0, 1 - abs(g - 0.78) / 0.06, 1 - abs(g - 0.52) / 0.06, 1 - abs(g - 0.28) / 0.06)
            c = _sc(c, (g ** 0.6) * (1 - 0.75 * dip))
        frame[i] = c
    # the lamplighter's lantern: a faint glow on the next bulbs as it reaches them
    if head >= 0 and head_lap >= 0:
        nxt = int(head) + 1
        f = head - int(head)
        if nxt < len(st["steps"]):
            for i in st["steps"][nxt]:
                frame[i] = _mx(frame[i], flare, 0.6 * f)
    return _finish(frame, idx)
