"""Physics on the house: real simulations whose behaviour (phase, reflection,
synchronisation, travelling fronts, cascades) reads on a few hundred bulbs.

    pendulum_wave  Pendulum wave. Each honeycomb row of the front gable (the Peak, and the
                   Tip's rows above it) is one pendulum: a soft bob of light swings across
                   its row, every row a little faster than the one below. The rows start as
                   a straight column up the centre of the gable, drift into a snake, braids
                   and apparent chaos, and come back into one column every cycle. The gable
                   outline ticks where each row's bob turns round. Every other bulb (the
                   eaves away from the gable, the porch and garage line) is a pendulum keyed
                   by its distance from the gable's centre line, so the long lines show
                   mirror-symmetric bands that keep changing count and direction; they
                   brighten over the last quarter of each cycle, and at the realignment the
                   apex goes white and a white release runs out along the eaves and along
                   the lowest line from end to end (porch, garage, garage peak). Closed
                   form: any moment can be drawn on its own.
    strings        Plucked strings. The top roofline (the eaves end to end, over both
                   gables) and the lowest line (porch, garage, garage peak) are two coupled
                   strings under the wave equation, with fixed ends. A pluck splits into two
                   packets that run along the roofline, reflect inverted off the ends
                   (amber comes back teal) and slowly hand their energy to the other string
                   and back; small ripples stay dark so the packets read as crisp lines. The
                   gable is the soundboard: a level meter whose rows fill from the bottom
                   with the strings' energy (against what they have carried lately), a
                   bright top line over steady rows in whichever colour has more of the top
                   string's energy, and the apex flashes on a hard pluck. With music, strong
                   beats pluck the top string under the apex. On the honeycomb alone (a
                   Peak target) each row is a string.
    in_step        Fireflies falling in step. Every bulb is a firefly flashing at its own
                   rhythm (Kuramoto oscillators), coupled only to its neighbours along the
                   lines and on the honeycomb. The coupling rises, holds and lets go on a
                   cycle: waves of agreement travel along the eaves until the whole house
                   flashes as one (white cores, the apex marking each beat), then they
                   drift apart again. Optionally the porch line is a second population that
                   syncs on its own first and then finds the roof.
    signal_fire    Signal fire. An excitable medium on the same graph: a lit bulb lights its
                   resting neighbours a moment later, then has to rest. Two pacemakers (the
                   gable apex, and the end of a line farthest from it along the lights: on
                   the owner's house the south end of the eaves) send fronts with slightly
                   different periods, so the place where they meet and annihilate walks
                   across the house; on the honeycomb the fronts climb as chevrons. A rare
                   spark on the roofline starts a pair of fronts running apart. The beats
                   quicken through a build-up (the far end's more, so its fronts push the
                   meeting point towards the gable), then every bulb fires at once, the
                   house flashes white and rests, and it starts again slowly. 'misfire'
                   adds flickers and stray fronts (the Halloween variant).
    galton         Galton board. The honeycomb is a real Galton board: every cell sits
                   midway between two cells of the row below. Balls of light drop from the
                   apex, bounce left or right at every row (the peg flashes), roll out along
                   the eaves and pile up in bins of three bulbs from the gable's feet to
                   both ends of the house (sized so the bell curve spans the roofline), so
                   it shows as brightness peaking at the gable. The porch line glows
                   brighter as the bins fill; when one is full they all flash, the pour runs
                   down the gable outline, the bins empty along the porch line as comets,
                   and the board starts again.

All are @frame_effect generators. The geometry is found, never hard-coded: roofline chains
(showpieces._roof_chains), the honeycomb (hexcanvas.true, Tip rows included), the gable's
centre line and apex. A house without a zigzag still plays every one of them on its lines.
Randomness comes from a random.Random seeded by 'seed' and kept in the layer's state, time
only from ctx.clock, so the same frame times give the same frames. The house, its graph and
the Galton board are built once per layout (ctx.cache) and shared by a deep copy of the
state (they define __deepcopy__), so an edit crossfade copies only the arrays. Colours are 0..1 before
the output gamma (2.8): levels under ~0.25 read nearly black and are used for darkness.
"""
from __future__ import annotations

import heapq
import math
import random

from ..audio import pulse
from ..color import BLACK, hash01, lerp, palette
from ..effects import Param, frame_effect
from ..effects import Tone
from . import hexcanvas as hx
from .music import _new_beat
from .showpieces import _roof_chains

TAU = 2 * math.pi
WHITE = (1.0, 1.0, 1.0)
MAX_DT = 0.1
NEVER = -1e9


def _scale(c, f):
    return (c[0] * f, c[1] * f, c[2] * f)


def _put(frame, i, c, f):
    """Lighten: keep the brighter of what is there and c * f, channel by channel."""
    a = frame[i]
    frame[i] = (max(a[0], c[0] * f), max(a[1], c[1] * f), max(a[2], c[2] * f))


def _sig(ctx) -> tuple:
    L, idx = ctx.layout, ctx.idx
    return (id(L), len(L.pixels), len(idx), hash(tuple(idx)))


def _dt(ctx) -> float:
    return min(MAX_DT, max(0.0, ctx.dt or 0.0))


# ====================================================================== the house
class House:
    """The target's structure: roofline chains (top first), the honeycomb (if any), the
    gable's centre line and apex, the gable outline and the bulb spacing."""

    def __deepcopy__(self, memo):
        """Built once from the layout and never changed afterwards: a copy of an effect's
        memory (Scene.adopt_state(copy=True) during an edit crossfade) shares it."""
        return self

    def __init__(self, L, idx):
        px = L.pixels
        self.L = L
        self.px = px
        self.idx = [i for i in idx if 0 <= i < len(px)]
        self.allowed = set(self.idx)
        hc = hx.true(L, self.idx) if self.idx else None
        if hc is not None and sum(1 for c in hc.cells if c.i is not None and c.i in self.allowed) < 12:
            hc = None
        self.hc = hc
        self.cells = [c for c in hc.cells if c.i is not None and c.i in self.allowed] if hc else []
        self.hset = {c.i for c in self.cells}
        chains = [p for p in _roof_chains(L, self.idx) if not (set(p.order) & self.hset)]
        chains.sort(key=lambda p: (-sum(p.y) / len(p.y), -p.length))
        self.chains = chains
        self.top = chains[0] if chains else None
        self.low = chains[-1] if len(chains) > 1 else None
        covered = self.hset | {i for p in chains for i in p.order}
        # anything else in the target (a run with no shape yet, short bits): strip-order lines
        loose, cur = [], []
        for i in self.idx:
            if i in covered:
                continue
            if cur:
                a, b = px[cur[-1]], px[i]
                if a.run != b.run or math.hypot(b.x - a.x, b.y - a.y) > 3.5:
                    loose.append(cur)
                    cur = []
            cur.append(i)
        if cur:
            loose.append(cur)
        self.loose = loose
        steps = []
        for p in chains:
            steps += [b - a for a, b in zip(p.s, p.s[1:]) if b - a > 1e-6]
        self.sp = sorted(steps)[len(steps) // 2] if steps else 1.0
        # the centre line and the apex
        if hc:
            r0 = hc.rows[0].cells
            self.ax = (r0[0].pos[0] + r0[-1].pos[0]) / 2
            top = [c for c in hc.apex_cells if c.i is not None and c.i in self.allowed]
            if not top:
                rr = max(c.r for c in self.cells)
                m = min(abs(c.d) for c in self.cells if c.r == rr)
                top = [c for c in self.cells if c.r == rr and abs(c.d) == m]
            self.apex = [c.i for c in top]
            self.apex_cells = top
            self.ay = max(c.pos[1] for c in top)
        else:
            pool = list(self.top.order) if self.top else self.idx
            ymax = max(px[i].y for i in pool) if pool else 0.0
            hi = [i for i in pool if px[i].y >= ymax - 1e-6]
            pick = hi[len(hi) // 2] if hi else (pool[0] if pool else None)
            self.apex = [pick] if pick is not None else []
            self.apex_cells = []
            self.ax = px[pick].x if pick is not None else 0.0
            self.ay = ymax
        # the gable outline: the top chain's bulbs over the honeycomb's x span
        self.outline = []
        if hc and self.top:
            xs = [c.pos[0] for c in hc.cells]
            lo, hi_ = min(xs) - 1.05 * self.sp, max(xs) + 1.05 * self.sp
            y0 = min(c.pos[1] for c in hc.cells) - 0.6
            self.outline = [i for i in self.top.order if lo <= px[i].x <= hi_ and px[i].y >= y0]
        oset = set(self.outline)
        self.lines = [i for i in self.idx if i not in self.hset and i not in oset]
        # rows of the honeycomb (bottom first): (live cells, height, swing half-width)
        self.rows = []
        if hc:
            for rw in hc.rows:
                live = [c for c in rw.cells if c.i is not None and c.i in self.allowed]
                if not live:
                    continue
                y = sum(c.pos[1] for c in rw.cells) / len(rw.cells)
                self.rows.append((live, y, max(abs(rw.x0), abs(rw.x1))))


def house(ctx) -> House:
    key = ("house_physics", _sig(ctx))
    h = ctx.cache.get(key)
    if h is None or h.L is not ctx.layout:
        h = ctx.cache[key] = House(ctx.layout, ctx.idx)
    return h


# ====================================================================== the graph
class Graph:
    """Neighbours on the house: consecutive bulbs along each line, honeycomb neighbours,
    and bridges where lines meet (zigzag row ends to the gable outline, line ends near
    another line). nb[k] = [(j, length in bulbs)], nodes in target order."""

    def __deepcopy__(self, memo):
        """Built once from the layout and never changed afterwards: a copy of an effect's
        memory (Scene.adopt_state(copy=True) during an edit crossfade) shares it."""
        return self

    def __init__(self, H: House):
        px = H.px
        self.H = H
        self.nodes = list(H.idx)
        self.k_of = {i: k for k, i in enumerate(self.nodes)}
        nbd = [dict() for _ in self.nodes]
        k_of = self.k_of

        def link(a, b, ln):
            if a == b or a not in k_of or b not in k_of:
                return
            ka, kb = k_of[a], k_of[b]
            ln = max(1.0, ln)
            if kb not in nbd[ka] or nbd[ka][kb] > ln:
                nbd[ka][kb] = ln
                nbd[kb][ka] = ln

        lines = [list(p.order) for p in H.chains] + [list(g) for g in H.loose]
        for ln in lines:
            for a, b in zip(ln, ln[1:]):
                link(a, b, 1.0)
        hc = H.hc
        if hc:
            for c in H.cells:
                for dr, dd in ((0, 2), (1, 1), (1, -1)):
                    o = hc._by_key.get((c.r + dr, c.d + dd))
                    if o is not None and o.i is not None and o.i in H.allowed:
                        link(c.i, o.i, 1.0)
            # each row's ends to the nearest roofline bulb (the gable outline)
            pool = [i for ln in lines for i in ln]
            for live, _, _ in H.rows:
                for c in {live[0].i: live[0], live[-1].i: live[-1]}.values():
                    best = self._nearest(c.pos, pool)
                    if best is not None and best[1] <= 2.5 * H.sp:
                        link(c.i, best[0], best[1] / H.sp)
        # line ends within 8 units of another line (then of the honeycomb)
        for k, ln in enumerate(lines):
            if len(ln) < 2:
                continue
            others = [i for m, o in enumerate(lines) if m != k for i in o]
            for e in (ln[0], ln[-1]):
                p = (px[e].x, px[e].y)
                best = self._nearest(p, others)
                if (best is None or best[1] > 8.0) and H.cells:
                    best = self._nearest(p, [c.i for c in H.cells])
                if best is not None and best[1] <= 8.0:
                    link(e, best[0], best[1] / H.sp)
        self.nb = [sorted(d.items()) for d in nbd]
        self.top = [k_of[i] for i in H.top.order] if H.top else []
        self.low = [k_of[i] for i in H.low.order] if H.low else []

    def hops(self, src) -> list[float]:
        """Distance in bulbs along the graph from the nodes `src` (inf where unreachable)."""
        dist = [math.inf] * len(self.nodes)
        hp = []
        for k in src:
            dist[k] = 0.0
            hp.append((0.0, k))
        heapq.heapify(hp)
        while hp:
            d, k = heapq.heappop(hp)
            if d > dist[k]:
                continue
            for j, ln in self.nb[k]:
                if d + ln < dist[j]:
                    dist[j] = d + ln
                    heapq.heappush(hp, (d + ln, j))
        return dist

    def far_end(self, src) -> list[int]:
        """The end of a line farthest along the graph from `src` (the other pacemaker
        goes there; the lowest line's far end when nothing is connected to src)."""
        ends = []
        for p in self.H.chains:
            ends += [self.k_of[p.order[0]], self.k_of[p.order[-1]]]
        if not ends:
            return []
        dist = self.hops(src) if src else [0.0] * len(self.nodes)
        fin = [k for k in ends if dist[k] < math.inf and k not in src]
        if fin:
            return [max(fin, key=lambda k: (dist[k], -k))]
        low = [k for k in ends if k not in src]
        ax = self.H.ax
        return [max(low, key=lambda k: abs(self.H.px[self.nodes[k]].x - ax))] if low else []

    def _nearest(self, p, pool):
        px = self.H.px
        best = None
        for i in pool:
            d = math.hypot(px[i].x - p[0], px[i].y - p[1])
            if best is None or d < best[1]:
                best = (i, d)
        return best


def graph(ctx) -> Graph:
    key = ("house_physics_graph", _sig(ctx))
    g = ctx.cache.get(key)
    if g is None or g.H.L is not ctx.layout:
        g = ctx.cache[key] = Graph(house(ctx))
    return g


# ====================================================================== pendulum wave
RAINBOW = ["#ff0000", "#ff5a00", "#ffb000", "#00ff30", "#00e0ff", "#0030ff", "#8000ff", "#ff00b0"]
PW_N0 = 20
PW_SIGMA = 0.6
PW_STEPS = (1.0, 1.5, 0.75)
PW_BUILD = 0.25          # of a cycle: the long lines brighten towards the realignment over its last quarter
PW_RELEASE = 0.5         # s each line bulb takes to fade from white after the release reaches it
PW_SPREAD = 0.5          # s for the release to run out from the gable to the ends of the roofline
PW_LOW_START, PW_LOW_RUN = 0.2, 1.0     # s: the release down to the lowest line, and along it


def pw_cycle(te: float, T: float) -> tuple[int, float, float]:
    """(cycle number, seconds into it, its length): cycles of T, 1.5 T, 0.75 T in turn."""
    sup = sum(PW_STEPS) * T
    n = math.floor(te / sup)
    r = te - n * sup
    for j, f in enumerate(PW_STEPS):
        d = f * T
        if r < d or j == len(PW_STEPS) - 1:
            return 3 * n + j, min(r, d), d
        r -= d
    return 3 * n, r, T                                  # pragma: no cover


def pw_bobs(H: House, tau: float, Tm: float) -> list[tuple[float, float]]:
    """(bob column, phase) of each honeycomb row at tau seconds into a cycle of Tm."""
    out = []
    for k, (_, _, A) in enumerate(H.rows):
        th = TAU * tau * (PW_N0 + k) / Tm
        out.append((A * math.sin(th), th))
    return out


def pw_release_delays(H: House) -> dict:
    """When the white release reaches each line bulb, in seconds after the realignment: out
    from the gable along the top roofline (and any other line), and along the lowest line
    from its end nearest the gable to its far end (on the owner's house: porch, garage,
    garage peak)."""
    px = H.px
    out = {}
    pool = list(H.lines) + list(H.outline)
    far = max((abs(px[i].x - H.ax) for i in pool), default=1.0) or 1.0
    for i in pool:
        out[i] = PW_SPREAD * abs(px[i].x - H.ax) / far
    if H.low is not None:
        order = list(H.low.order)
        if abs(px[order[-1]].x - H.ax) < abs(px[order[0]].x - H.ax):
            order.reverse()
        m = max(1, len(order) - 1)
        for k, i in enumerate(order):
            out[i] = PW_LOW_START + PW_LOW_RUN * k / m
    return out


def _pw_line_keys(H: House) -> tuple[dict, dict]:
    """Each line bulb's pendulum number counted from the gable's centre line out, and
    counted from the far end of the house in."""
    px, sp = H.px, max(1e-6, H.sp)
    out = {i: int(round(abs(px[i].x - H.ax) / sp)) for i in H.lines}
    top = max(out.values()) if out else 0
    return out, {i: top - k for i, k in out.items()}


@frame_effect("pendulum_wave", "Pendulum wave", [
    Param("colors", "colors", RAINBOW, "Colours",
          help="one per honeycomb row from the bottom (and per band on the long lines); saturated colours read best"),
    Param("cycle", "number", 60, "Realigns every (s)", 20, 120, 1,
          help="how long the rows take to come back into one column; the next cycles are 1.5x and 0.75x as long"),
    Param("trail", "number", 0.5, "Trail", 0, 1, 0.05, help="a short afterglow behind each swinging bob"),
    Param("frame_level", "number", 0.9, "Rooflines brightness", 0, 1, 0.05,
          help="the eaves and the porch line, so the gable stays the centrepiece"),
    Param("start_at", "number", 8, "Start (s into the cycle)", 0, 120, 0.5,
          help="where in the cycle the scene opens; 0 opens on the aligned column"),
    Param("seed", "int", 1, "Seed", 0, 9999, 1, help="turns which row gets which colour"),
    Tone("flash_color", "#ffffff", "Flash colour",
         "the apex and the flash along the eaves as the column comes back, and the bobs' bright turns"),
], "A kinetic-sculpture pendulum wave on the front gable: each honeycomb row swings a bob of "
   "light, each a little faster than the row below, so the rows go from one column to a snake, "
   "braids and apparent chaos and back into a column. The rooflines brighten as the column "
   "comes back; then the apex goes white and a white flash runs out along the eaves and down "
   "the porch line to the garage peak. The gable outline ticks where the bobs turn; the eaves and porch line pulse in "
   "mirror-image bands around the gable. Target the whole house.", group="Physics")
def pendulum_wave(t, ctx, P, st):
    hot = P.get("flash_color", WHITE)
    H = house(ctx)
    n = len(H.px)
    frame = [BLACK] * n
    if not H.idx:
        return frame
    cols = P["colors"] or [hot]
    nc = len(cols)
    off = (P["seed"] - 1) % nc
    cols = cols[off:] + cols[:off]
    T = max(1.0, P["cycle"])
    te = t + P["start_at"]
    m, tau, Tm = pw_cycle(te, T)
    rows = H.rows
    bobs = pw_bobs(H, tau, Tm)
    two_s = 2 * PW_SIGMA * PW_SIGMA
    trail = P["trail"]
    exp = math.exp
    # the rows: a Gaussian bob gliding between bulbs, with a short afterglow
    for k, (live, _, A) in enumerate(rows):
        if A < 1e-6:                     # a row of one (the apex): it has nowhere to swing; it
            continue                     # stays dark until the realignment turns it white
        col = cols[k % nc]
        x0 = bobs[k][0]
        past = []
        if trail > 0:
            for j in range(1, 6):
                tj = tau - 0.05 * j
                past.append((A * math.sin(TAU * tj * (PW_N0 + k) / Tm), trail * 0.62 ** j))
        for c in live:
            dx = c.x - x0
            w = exp(-dx * dx / two_s)
            for xb, wt in past:
                d2 = c.x - xb
                v = wt * exp(-d2 * d2 / two_s)
                if v > w:
                    w = v
            if w > 0.01:
                cc = lerp(col, hot, 0.3 * (w - 0.85) / 0.15) if w > 0.85 else col
                frame[c.i] = _scale(cc, w)
    # the gable outline: a tick where each row's bob turns round
    if H.outline and rows:
        px = H.px
        for k, (_, y, _) in enumerate(rows):
            s = math.sin(bobs[k][1])
            if abs(s) <= 0.97:
                continue
            side = [i for i in H.outline if (px[i].x - H.ax) * s > 0]
            if not side:
                continue
            b = min(side, key=lambda i: abs(px[i].y - y))
            _put(frame, b, lerp(cols[k % nc], hot, 0.4), (abs(s) - 0.97) / 0.03)
    # the long lines: a pendulum per bulb, keyed by distance from the centre line; they
    # brighten over the last quarter of the cycle, building up to the realignment
    a = max(0.0, 1.0 - (Tm - tau) / (PW_BUILD * Tm))
    lvl = (P["frame_level"] if rows else 1.0) * (0.7 + 0.3 * a * a)
    if lvl > 0 and H.lines:
        key = ("pw_keys", id(H))
        if st.get("kkey") != key:
            st["kkey"], st["keys"] = key, _pw_line_keys(H)
        keys = st["keys"][1 if m % 3 == 2 else 0]
        ckey = ("pw_cols", id(H), tuple(cols))
        if st.get("ckey") != ckey:               # colour bands: the palette across 32 bulbs, from the centre out
            top = max(st["keys"][0].values(), default=0)
            st["ckey"], st["lcol"] = ckey, [palette(cols, (k / 32.0) % 1.0) for k in range(top + 1)]
        lcol = st["lcol"]
        cos = math.cos
        w0 = TAU * tau / Tm
        for i, kl in keys.items():
            v = cos(w0 * (PW_N0 + kl))
            if v > 0.1:
                v = v * v * v * lvl
                if v > 0.004:
                    frame[i] = _scale(lcol[st["keys"][0][i]], v)
    # alignment: the apex goes white, the lines and the outline flash
    if rows:
        sx = sum(math.cos(th) for _, th in bobs) / len(bobs)
        sy = sum(math.sin(th) for _, th in bobs) / len(bobs)
        S = math.hypot(sx, sy)
        a = 0.0
        if S > 0.995:
            a = 1.0
        rem = Tm - tau
        if rem < 0.3:
            a = max(a, 1.0 - rem / 0.3)
        for i in H.apex:
            _put(frame, i, hot, a)
    # the release: white running out from the gable along the roofline, and down the lowest
    # line from end to end, each bulb fading over half a second
    if tau < PW_LOW_START + PW_LOW_RUN + PW_RELEASE:
        if st.get("dkey") != id(H):
            st["dkey"], st["delay"] = id(H), pw_release_delays(H)
        for i, d in st["delay"].items():
            u = tau - d
            if 0 <= u < PW_RELEASE:
                _put(frame, i, hot, 1.0 - u / PW_RELEASE)
        if not rows and tau < PW_RELEASE:
            for i in H.apex:
                _put(frame, i, hot, 1.0 - tau / PW_RELEASE)
    return frame


# ====================================================================== plucked strings
STR_C = 30.0            # wave speed (bulbs/s)
STR_H = 0.9 / STR_C     # one step: the wave moves 0.9 bulb (Courant 0.9: stable with the coupling, barely dispersive)
STR_FLOOR = 0.1         # displacement under which a bulb fades out (the wake and leftover ripples)


class _String:
    __slots__ = ("order", "u", "v", "p", "pair", "x")

    def __init__(self, order, xs):
        self.order = order
        self.p = None
        self.u = [0.0] * len(order)
        self.v = [0.0] * len(order)
        self.pair = []           # [(node, other string, its node)]
        self.x = xs


def _strings_setup(H: House):
    px = H.px
    chains = list(H.chains)
    if len(chains) > 2:          # the top, then the lowest, then the next one down
        chains = [chains[0], chains[-1]] + chains[1:-1][:1]
    strs = [_String(list(p.order), [px[i].x for i in p.order]) for p in chains]
    if not strs and H.rows:      # only the honeycomb (a Peak target): each row is a string
        for live, _, _ in H.rows:
            if len(live) >= 3:
                cs = sorted(live, key=lambda c: px[c.i].x)
                strs.append(_String([c.i for c in cs], [px[c.i].x for c in cs]))
    if not strs and H.loose:
        g = max(H.loose, key=len)
        if len(g) >= 4:
            strs = [_String(list(g), [px[i].x for i in g])]
    for a, sa in enumerate(strs):
        for b, sb in enumerate(strs):
            if a == b:
                continue
            for k in range(1, len(sa.order) - 1):
                x = sa.x[k]
                j = min(range(len(sb.order)), key=lambda j: abs(sb.x[j] - x))
                if abs(sb.x[j] - x) <= 0.75 * max(H.sp, 0.7) and 0 < j < len(sb.order) - 1:
                    sa.pair.append((k, b, j))
    return strs


def _strings_energy(strs) -> float:
    c2 = STR_C * STR_C
    e = 0.0
    for s in strs:
        u, v = s.u, s.v
        e += 0.5 * sum(x * x for x in v)
        e += 0.5 * c2 * sum((b - a) * (b - a) for a, b in zip(u, u[1:]))
    return e


def _pluck_energy(width: float, amp: float) -> float:
    half = width / 2
    return 0.5 * STR_C * STR_C * (2 * half) * (amp / half) ** 2


def strings_pluck(s: _String, at: int, width: float, amp: float):
    """Add a pluck centred on node `at`: a triangle with rounded corners (the ends stay fixed)."""
    half = max(1.0, width / 2)
    n = len(s.u)
    for k in range(max(1, int(at - half)), min(n - 1, int(at + half) + 1)):
        x = abs(k - at) / half
        if x < 1:                      # a triangle with its corners rounded (no ripples)
            s.u[k] += amp * (0.5 * (1 - x) + 0.25 * (1 + math.cos(math.pi * x)))


def strings_step(strs, dt: float, gamma: float, kappa: float, acc: float = 0.0) -> float:
    """Advance the strings by dt in fixed leapfrog steps of 0.9 bulb at the wave speed
    (near Courant number 1, so a pulse keeps its shape without numerical ripples); returns the
    time left over (less than a step), so the caller can draw between the last two states
    (see strings_u)."""
    if not strs:
        return 0.0
    acc += max(0.0, dt)
    h = STR_H
    c2 = STR_C * STR_C
    while acc >= h - 1e-12:
        acc -= h
        accs = []
        for s in strs:
            u, v = s.u, s.v
            s.p = u[:]
            m = len(u)
            a = [0.0] * m
            for k in range(1, m - 1):
                a[k] = c2 * (u[k - 1] - 2 * u[k] + u[k + 1]) - gamma * v[k]
            accs.append(a)
        if kappa > 0:
            for si, s in enumerate(strs):
                a, u = accs[si], s.u
                for k, b, j in s.pair:
                    a[k] += kappa * (strs[b].u[j] - u[k])
        for si, s in enumerate(strs):
            a, u, v = accs[si], s.u, s.v
            for k in range(1, len(u) - 1):
                v[k] += h * a[k]
                u[k] += h * v[k]
    return max(0.0, acc)


def strings_u(s, f: float) -> list[float]:
    """The string's displacement f (0..1) of the way from its previous step to its last."""
    if f <= 0 or s.p is None:
        return s.p if s.p is not None else s.u
    return [a + (b - a) * f for a, b in zip(s.p, s.u)]


@frame_effect("strings", "Plucked strings", [
    Param("pos_color", "color", "#ffa000", "Up colour", help="the string displaced one way"),
    Param("neg_color", "color", "#00c8c8", "Down colour",
          help="the other way: a packet comes back off the end of a line in this colour"),
    Param("pluck_every", "number", 3, "Pluck about every (s)", 1, 30, 0.5),
    Param("ring", "number", 7, "Ring time (s)", 1, 30, 0.5,
          help="how long a pluck keeps ringing before it has faded to about a third"),
    Param("coupling", "number", 0.1, "How much the porch line answers", 0, 1, 0.05,
          help="how strongly a vibration hands itself from one line to the other and back"),
    Param("seed", "int", 1, "Seed", 0, 9999, 1),
    Tone("flash_color", "#ffffff", "Apex flash colour", "the apex flashes this colour on a hard pluck"),
], "The top roofline and the porch line are two coupled strings: plucks run along them as "
   "packets of light, reflect inverted off the ends (amber comes back teal) and hand their energy "
   "from one line to the other and back. The front gable is the soundboard: it fills with the "
   "strings' energy and the apex flashes on a hard pluck. Strong beats of music pluck under the "
   "apex. Target the whole house.", group="Physics")
def strings(t, ctx, P, st):
    H = house(ctx)
    n = len(H.px)
    frame = [BLACK] * n
    if not H.idx:
        return frame
    clock = ctx.clock
    key = (id(H), P["seed"])
    if st.get("key") != key or clock < st.get("last", clock) - 0.5:
        st.clear()
        st["key"] = key
        st["strs"] = _strings_setup(H)
        st["rows_are_strings"] = bool(st["strs"]) and not H.chains and bool(H.rows)
        st["rng"] = random.Random(P["seed"] * 7349 + 11)
        st["next"] = clock
        st["E"] = 0.0
        st["flash"] = NEVER
        st["beat"] = {}
        st["first"] = True
    st["last"] = clock
    strs, rng = st["strs"], st["rng"]
    if not strs:
        return frame
    every = max(1.0, P["pluck_every"])
    gamma = 2.0 / max(0.5, P["ring"])
    kappa = 120.0 * max(0.0, P["coupling"])
    ref = _pluck_energy(8.0, 1.6)

    def pluck(si, at, amp, hard):
        s = strs[si]
        strings_pluck(s, at, 6 + 4 * rng.random(), amp)
        if hard:
            st["flash"] = clock

    if clock >= st["next"]:
        first = st.pop("first", False)
        si = 0 if (first or len(strs) == 1 or rng.random() < 0.7) else 1 + rng.randrange(len(strs) - 1)
        m = len(strs[si].u)
        at = 4 + rng.random() * max(1.0, m - 9) if m >= 14 else (m - 1) / 2
        amp = (1.3 if first else 0.9 + 0.5 * rng.random()) * 1.6
        pluck(si, at, amp, amp > 1.15 * 1.6 or first)
        st["next"] = max(clock + 0.5, st["next"] + every * (0.8 + 0.4 * rng.random()))
        if st["next"] < clock:
            st["next"] = clock + every
    m = pulse(ctx, 0.2, False, ctx.beats)
    if _new_beat(st["beat"], m) and m["music"] > 0.5 and max(m["bass"], m["level"]) > 0.45:
        s = strs[0]
        at = min(range(1, max(2, len(s.x) - 1)), key=lambda k: abs(s.x[k] - H.ax))
        pluck(0, at, 1.6, True)
    st["acc"] = strings_step(strs, _dt(ctx), gamma, kappa, st.get("acc", 0.0))
    frac = st["acc"] / STR_H
    us = [strings_u(s, frac) for s in strs]
    pos, neg = P["pos_color"], P["neg_color"]
    for s, uu in zip(strs, us):
        for k, i in enumerate(s.order):
            u = uu[k]
            a = abs(u)
            if a > STR_FLOOR:           # small ripples stay dark, so the packets read as lines
                k = min(1.0, (a - STR_FLOOR) / STR_FLOOR)
                frame[i] = _scale(pos if u > 0 else neg, min(1.0, 1.5 * a ** 0.6) * k * k)
    # the soundboard: the honeycomb fills from the bottom with the strings' energy, a bright top
    # line over steady rows in the colour that has more of the top string's energy
    E = _strings_energy(strs)
    dt = _dt(ctx)
    st["E"] = E if E > st["E"] else st["E"] + (E - st["E"]) * (1 - math.exp(-dt / 0.3))
    if H.rows and not st.get("rows_are_strings"):
        up = down = 0.0
        for u in us[0]:
            if u > 0:
                up += u * u
            else:
                down += u * u
        share = up / (up + down) if up + down > 1e-9 else 0.5
        dom = st.get("dom", 0.5)
        dom += (share - dom) * (1 - math.exp(-dt / 0.4))
        st["dom"] = dom
        side = st.get("side", 1)
        if side > 0 and dom < 0.4:
            side = -1
        elif side < 0 and dom > 0.6:
            side = 1
        st["side"] = side
        col = pos if side > 0 else neg
        cap = lerp(col, WHITE, 0.35)
        # measured against the energy the strings have carried lately, so the meter swings with
        # each pluck and the ring-down whatever the settings (half full at the usual energy)
        avg = max(0.5 * ref, st.get("Eavg", st["E"]))
        avg += (st["E"] - avg) * (1 - math.exp(-dt / 12.0))
        st["Eavg"] = avg
        frac = min(1.0, max(0.0, 0.5 + 0.9 * (math.sqrt(st["E"] / avg) - 1.0)))
        level = frac * len(H.rows)
        for r, (live, _, _) in enumerate(H.rows):
            f = min(1.0, level - r)
            if f <= 0:
                break
            c = _scale(cap, 0.9 * max(0.35, f)) if level - r <= 1.0 else _scale(col, 0.42)
            for cell in live:
                frame[cell.i] = c
    age = clock - st["flash"]
    if 0 <= age < 0.6:
        for i in H.apex:
            _put(frame, i, P.get("flash_color", WHITE), 1.0 - age / 0.6)
    return frame


# ====================================================================== fireflies in step
def _kuramoto_K(te: float, C: float, kmax: float) -> float:
    ramp, hold = C * 25 / 55, C * 15 / 55
    u = te % C
    if u < ramp:
        return kmax * u / ramp
    if u < ramp + hold:
        return kmax
    return 0.0


class Kuramoto:
    """Phase oscillators on the house graph (see in_step)."""

    def __init__(self, G: Graph, seed: int, spread_hz: float, two: bool):
        rng = random.Random(seed * 9173 + 5)
        n = len(G.nodes)
        self.G = G
        self.phi = [rng.random() * TAU for _ in range(n)]
        self.w = [TAU * (0.9 + rng.gauss(0.0, 1.0) * spread_hz) for _ in range(n)]
        low = set(G.low) if two else set()
        self.pop = [1 if k in low else 0 for k in range(n)]
        self.npop = 2 if low else 1
        nbw = []
        for k in range(n):
            row = []
            for j, _ in G.nb[k]:
                row.append((j, 1.0 if self.pop[j] == self.pop[k] else 0.15))
            tot = sum(w for _, w in row) or 1.0
            nbw.append([(j, w / tot) for j, w in row])
        self.nbw = nbw
        self.R = [0.0, 0.0]
        self.psi = [0.0, 0.0]
        self.order()

    def order(self):
        for p in range(self.npop):
            c = s = 0.0
            m = 0
            for k, ph in enumerate(self.phi):
                if self.pop[k] == p:
                    c += math.cos(ph)
                    s += math.sin(ph)
                    m += 1
            if m:
                self.R[p] = math.hypot(c, s) / m
                self.psi[p] = math.atan2(s, c)

    def step(self, dt: float, K: float):
        if dt <= 0:
            return
        phi, w, nbw = self.phi, self.w, self.nbw
        sin = math.sin
        # a light pull to each population's own mean beat as well as the neighbours'
        # (the field the neighbours carry from further away), so a whole line can lock
        mf = 0.35 * K
        Rp, Pp, pop = self.R, self.psi, self.pop
        new = phi[:]
        for k in range(len(phi)):
            ph = phi[k]
            acc = 0.0
            for j, wt in nbw[k]:
                acc += wt * sin(phi[j] - ph)
            p = pop[k]
            new[k] = (ph + dt * (w[k] + K * acc + mf * Rp[p] * sin(Pp[p] - ph))) % TAU
        self.phi = new
        self.order()


@frame_effect("in_step", "Fireflies falling in step", [
    Param("colors", "colors", ["#c8ff20", "#ffb000"], "Colours",
          help="the roof and gable; with two populations the porch line takes the second"),
    Param("sync_cycle", "number", 55, "Cycle (s)", 20, 240, 1,
          help="the pull to agree rises for about half of it, holds, then lets go so they drift apart"),
    Param("spread", "number", 0.06, "How different their rhythms are", 0, 0.3, 0.01,
          help="the spread of each firefly's own rhythm, in flashes a second, around 0.9 a second"),
    Param("populations", "choice", "one", "Groups", options=["one", "two"],
          help="two: the porch line syncs among itself first, then finds the roof"),
    Param("start_at", "number", 30, "Start (s into the cycle)", 0, 240, 1,
          help="where in the cycle the scene opens; 0 opens with every firefly on its own"),
    Param("seed", "int", 1, "Seed", 0, 9999, 1),
    Tone("flash_color", "#ffffff", "Flash colour", "the bright cores once they flash as one, and the apex marking each beat"),
], "Every bulb is a firefly flashing at its own rhythm, listening only to its neighbours along the "
   "lines and on the gable's honeycomb. As the pull to agree rises, waves of agreement travel along "
   "the eaves until the whole house flashes as one, with white cores and the apex marking each beat; "
   "then they let go and drift apart again. Target the whole house.", group="Physics")
def in_step(t, ctx, P, st):
    H = house(ctx)
    n = len(H.px)
    frame = [BLACK] * n
    if not H.idx:
        return frame
    clock = ctx.clock
    two = P["populations"] == "two"
    key = (id(H), P["seed"], round(P["spread"], 4), two)
    if st.get("key") != key or clock < st.get("last", clock) - 0.5:
        st.clear()
        st["key"] = key
        st["k"] = Kuramoto(graph(ctx), P["seed"], P["spread"], two)
    st["last"] = clock
    km = st["k"]
    C = max(5.0, P["sync_cycle"])
    K = _kuramoto_K(clock + P["start_at"], C, 2.5)
    km.step(_dt(ctx), K)
    st["K"] = K
    st["R"] = km.R[0] if km.npop == 1 else (km.R[0] + km.R[1]) / 2
    cols = P["colors"] or [(0.8, 1.0, 0.1)]
    ca, cb = cols[0], cols[1 % len(cols)] if two else cols[0]
    pale = [lerp(ca, WHITE, 0.55), lerp(cb, WHITE, 0.55)]
    sat = [0.25 + 0.75 * km.R[0], 0.25 + 0.75 * km.R[1]]
    base = [lerp(pale[0], ca, sat[0]), lerp(pale[1], cb, sat[1])]
    core = [min(1.0, max(0.0, (km.R[p] - 0.95) / 0.03)) for p in (0, 1)]
    cos = math.cos
    flash = P.get("flash_color", WHITE)
    nodes, phi, pop = km.G.nodes, km.phi, km.pop
    for k, i in enumerate(nodes):
        c = cos(phi[k])
        if c <= 0.2:
            continue
        b = c ** 6
        p = pop[k]
        col = base[p]
        if core[p] > 0 and b > 0.5:
            col = lerp(col, flash, 0.75 * core[p] * (b - 0.5) / 0.5)
        frame[i] = _scale(col, b)
    if km.R[0] > 0.95 and H.apex:
        f = (km.R[0] - 0.95) / 0.05 * max(0.0, cos(km.psi[0])) ** 12
        for i in H.apex:
            _put(frame, i, flash, f)
    return frame


# ====================================================================== signal fire
EXCITED = 0.12           # s white-hot
REFRACTORY = 0.9         # s resting after that
RECOVER = EXCITED + REFRACTORY


class Excitable:
    """Greenberg-Hastings in continuous time on the house graph, event driven: a heap of
    (time, node) ignitions. A node fires only from rest; when it fires it schedules each
    resting neighbour after (edge length / speed). Fronts meeting head on annihilate: each
    side's bulbs are refractory when the other's ignitions arrive."""

    def __init__(self, G: Graph, speed: float):
        self.G = G
        self.c = max(1.0, speed)
        self.fired = [NEVER] * len(G.nodes)
        self.heap: list[tuple[float, int]] = []
        self.log = None          # a list to record (time, node) of every firing (tests)

    def resting(self, k: int, t: float) -> bool:
        return t >= self.fired[k] + RECOVER

    def ignite(self, k: int, t: float) -> bool:
        if not self.resting(k, t):
            return False
        self.fired[k] = t
        if self.log is not None:
            self.log.append((t, k))
        c, fired = self.c, self.fired
        for j, ln in self.G.nb[k]:
            ta = t + ln / c
            if ta >= fired[j] + RECOVER:
                heapq.heappush(self.heap, (ta, j))
        return True

    def advance(self, until: float, sources=()):
        """Process every ignition up to `until`; sources: callables (t0, t1) -> [(t, node)]
        of spontaneous firings (pacemakers, sparks), merged in time order."""
        heap = self.heap
        ext = []
        for src in sources:
            ext.extend(src)
        ext.sort()
        e = 0
        while True:
            th = heap[0][0] if heap else None
            te = ext[e][0] if e < len(ext) else None
            if te is not None and te <= until and (th is None or te <= th):
                self.ignite(ext[e][1], te)
                e += 1
            elif th is not None and th <= until:
                tt, k = heapq.heappop(heap)
                self.ignite(k, tt)
            else:
                break

    def excited(self, t: float) -> list[int]:
        return [k for k, f in enumerate(self.fired) if 0 <= t - f < EXCITED]


SF_FASTEST = 1.2         # s: the apex's beat at the top of a build-up
SF_FASTEST_FAR = 1.05    # s: the far end's: quicker (but still longer than a bulb's rest), and it
                         # speeds up sooner, so over the second half its fronts win ground
SF_CATCH_UP = 8.0        # s: after a longer gap the medium starts afresh instead of replaying it
SF_PRIME = 6.0           # s simulated before the first frame, so fronts are already in flight


def sf_squeeze(te: float, build: float, period: float, fastest: float = SF_FASTEST,
               curve: float = 1.5) -> float:
    """How much a beat is shortened te seconds into the build-up cycle: 1 at the start
    of a cycle, falling to fastest / period at its end (along u ** curve)."""
    if build <= 0 or period <= fastest:
        return 1.0
    u = (te % build) / build
    return 1.0 - (1.0 - fastest / period) * u ** curve


def sf_beats(t0: float, t1: float, phase: float, period: float, squeeze) -> tuple[list, float]:
    """Pacemaker firings in (t0, t1]: a phase that runs at 1 / (period * squeeze(t)), firing
    each time it reaches 1. Returns (times, phase at t1)."""
    out = []
    if period <= 0:
        return out, phase
    t = t0
    while t < t1 - 1e-12:
        h = min(0.05, t1 - t)
        rate = 1.0 / (period * squeeze(t + h / 2))
        need = (1.0 - phase) / rate
        if need <= h:
            t += max(0.0, need)
            out.append(t)
            phase = 0.0
        else:
            phase += h * rate
            t += h
    return out, phase


@frame_effect("signal_fire", "Signal fire", [
    Param("color", "color", "#2a6cff", "Front colour", help="just behind the white-hot leading edge"),
    Param("tail_color", "color", "#3000a0", "Tail colour", help="the fast-fading wake while a bulb rests"),
    Param("speed", "number", 18, "Speed (bulbs/s)", 4, 60, 1),
    Param("period_top", "number", 2.6, "Apex beats every (s)", 0, 20, 0.1, help="0 = off"),
    Param("period_bottom", "number", 3.1, "Far end beats every (s)", 0, 20, 0.1,
          help="0 = off; a little different from the apex so where the fronts meet keeps moving"),
    Param("build", "number", 40, "Builds to a flash every (s)", 0, 240, 1,
          help="the beats quicken until the apex fires every 1.2 s, then the whole house flashes and "
               "it starts again slowly; 0 = an even beat"),
    Param("misfire", "number", 0.0, "Misfires", 0, 1, 0.05,
          help="random single-bulb flickers and the odd stray front (spooky)"),
    Param("glow", "number", 0.0, "Resting glow", 0, 0.45, 0.01, help="the front colour, faintly, everywhere at rest"),
    Param("seed", "int", 1, "Seed", 0, 9999, 1),
    Tone("edge_color", "#ffffff", "Leading edge colour",
         "the white-hot leading edge of every front, the sparks and the whole-house flash"),
], "An excitable medium on the whole house: a lit bulb lights its resting neighbours a moment "
   "later and then must rest, so fronts of light run along the lines and climb the gable's "
   "honeycomb as chevrons. The apex and the far end of the house beat at slightly different "
   "rates, so the place where their fronts meet and annihilate walks across the house; now and "
   "then a spark on the roofline sends a pair of fronts running apart. The beats quicken, the "
   "far end's fastest, so its fronts push the meeting point towards the gable, then the whole "
   "house flashes and it starts again slowly. Target the "
   "whole house.", group="Physics")
def signal_fire(t, ctx, P, st):
    hot = P.get("edge_color", WHITE)
    H = house(ctx)
    n = len(H.px)
    frame = [BLACK] * n
    if not H.idx:
        return frame
    clock = ctx.clock
    key = (id(H), P["seed"], P["speed"])
    build = max(0.0, P["build"])
    lead = 0.3 * build                               # the first flash comes 70% of a build-up in
    pt, pb = P["period_top"], P["period_bottom"]

    def squeeze(tt):
        return sf_squeeze(tt + lead, build, pt)

    def squeeze_far(tt):
        return sf_squeeze(tt + lead, build, pb, SF_FASTEST_FAR, 1.0)

    def prime(at):
        st["ex"] = Excitable(st["ex"].G, P["speed"])
        st["sim"] = at - SF_PRIME
        st["spark"] = st["sim"] + 1.0 + st["rng"].expovariate(1 / 8.0)
        st["stray"] = st["sim"] + 0.5
        st["ph"] = [0.88, 0.65]
        st["rel"] = NEVER

    if st.get("key") != key or clock < st.get("last", clock) - 0.5:
        st.clear()
        G = graph(ctx)
        st["key"] = key
        st["ex"] = Excitable(G, P["speed"])
        st["rng"] = random.Random(P["seed"] * 6151 + 29)
        k_of = G.k_of
        st["A"] = [k_of[i] for i in H.apex]          # every apex cell: mirror-symmetric fronts
        st["B"] = G.far_end(st["A"])
        prime(clock)
    elif clock - st["sim"] > SF_CATCH_UP:             # a long gap: start afresh, don't replay it
        prime(clock)
    st["last"] = clock
    ex, rng = st["ex"], st["rng"]
    G = ex.G
    t0, t1 = st["sim"], clock
    while t1 > t0:
        # stop at the next release (the top of a build-up) when it falls in this step
        tb = (math.floor((t0 + lead) / build) + 1) * build - lead if build > 0 else math.inf
        tend = min(t1, tb)
        src = []
        ta, st["ph"][0] = sf_beats(t0, tend, st["ph"][0], pt, squeeze)
        tf, st["ph"][1] = sf_beats(t0, tend, st["ph"][1], pb, squeeze_far)
        src += [(tt, k) for tt in ta for k in st["A"]]
        src += [(tt, k) for tt in tf for k in st["B"]]
        while st["spark"] <= tend:
            if st["spark"] > t0 and G.top:
                src.append((st["spark"], G.top[rng.randrange(len(G.top))]))
            st["spark"] += 4.0 + rng.expovariate(1 / 8.0)
        mis = P["misfire"]
        while st["stray"] <= tend:
            if mis > 0 and st["stray"] > t0 and rng.random() < mis * 0.35:
                src.append((st["stray"], rng.randrange(len(G.nodes))))
            st["stray"] += 1.0
        ex.advance(tend, [src])
        if tend == tb:                                # the release: every bulb at once, then rest
            ex.heap.clear()
            ex.fired = [tb] * len(G.nodes)
            st["rel"] = tb
            st["ph"] = [1.0 - (RECOVER + 0.2) / pt if pt > 0 else 0.0, 0.3]
        t0 = tend
    st["sim"] = t1
    col, tail = P["color"], P["tail_color"]
    glow = P["glow"]
    base = _scale(col, glow) if glow > 0 else None
    mis = P["misfire"]
    slot = math.floor(clock * 10)
    seed = P["seed"]
    exp = math.exp
    ra = clock - st["rel"]
    if 0 <= ra < 1.5:                                 # after a release: white, then the front colour fading
        rc = lerp(hot, col, ra / 0.2) if ra < 0.2 else _scale(col, exp(-(ra - 0.2) / 0.3))
        base = rc if base is None else (max(rc[0], base[0]), max(rc[1], base[1]), max(rc[2], base[2]))
    for k, i in enumerate(G.nodes):
        age = clock - ex.fired[k]
        if 0 <= age < EXCITED:
            c = lerp(hot, col, age / EXCITED)
        elif EXCITED <= age < RECOVER:
            c = _scale(tail, exp(-(age - EXCITED) / 0.25))
            if base is not None:
                c = (max(c[0], base[0]), max(c[1], base[1]), max(c[2], base[2]))
        else:
            c = base
        if mis > 0 and hash01(k, slot, seed) < mis * 0.012:
            c2 = _scale(lerp(col, hot, 0.3), 0.45 + 0.5 * hash01(k, slot, seed + 1))
            c = c2 if c is None else (max(c[0], c2[0]), max(c[1], c2[1]), max(c[2], c2[2]))
        if c is not None:
            frame[i] = c
    return frame


# ====================================================================== galton board
GALTON_ROW_T = 0.19      # s per row: sqrt(2 * row gap / g) for the Peak's ~0.66 row gap
ROLL_V = 25.0            # bulbs/s when a ball lands on the eaves; friction stops it at its bin
POUR_V = 26.0            # bulbs/s for the pouring comets
VIRTUAL_ROWS = 8         # a board drawn on the lines when there is no honeycomb
MAX_BINS = 10            # per side
SPAN_SIGMAS = 3.0        # the bins reach out to 3 standard deviations of where balls land
MAX_BALLS = 14           # in the air or rolling at once
OUTLINE_POUR = 0.6       # s for the pour to run down the gable outline before the bins empty


class Board:
    """The Galton board on this house: the honeycomb's pegs (each cell's two children in
    the row below), the apex the balls drop from, and the bins (three bulbs each) along
    the top roofline from the feet of the gable out towards both ends of the house,
    mirrored about its centre line. Where a ball comes to rest is its last cell's column
    plus a roll of -1..1 cells (triangular: the sum of two even spreads, so the bell curve
    has no steps), and the bins are sized so 3 standard deviations of that reach the
    outermost one: the bell curve covers the whole roofline."""

    def __deepcopy__(self, memo):
        """Built once from the layout and never changed afterwards: a copy of an effect's
        memory (Scene.adopt_state(copy=True) during an edit crossfade) shares it."""
        return self

    def __init__(self, H: House, bias: float = 0.5):
        self.H = H
        self.children = {}
        self.cell = {}
        self.start = []
        self.bottom = []
        if H.hc:
            live = {c.key: c for c in H.cells}
            self.cell = live
            for key, c in live.items():
                kids = [live[k] for k in ((c.r - 1, c.d - 1), (c.r - 1, c.d + 1)) if k in live]
                self.children[key] = [k.key for k in kids]
            self.start = [c.key for c in H.apex_cells if c.key in live]
            self.bottom = sorted((c for c in H.cells if c.r == min(cc.r for cc in H.cells)), key=lambda c: c.d)
        # the bins
        self.bins, self.chain = {}, None
        for ch in ([H.top] if H.top else []) + ([H.low] if H.low else []):
            b = self._bins_on(ch)
            if b:
                self.bins, self.chain = b, ch
                break
        self.nb = min(len(v) for v in self.bins.values()) // 3 if self.bins else 0
        self.nb = min(self.nb, MAX_BINS)
        self.sides = sorted(self.bins)
        # bin width (in cells) from the spread of where balls leave the board
        ends = self._ends(bias)
        m2 = sum(p * x * x for (x, _), p in ends.items())
        self.sigma = math.sqrt(m2 + 1.0 / 6.0)
        self.width = SPAN_SIGMAS * self.sigma / max(1, self.nb)

    def _bins_on(self, ch):
        """From each foot of the gable outward to the end of the chain (the gable outline
        itself is skipped): the bulbs the bins sit on, nearest the gable first."""
        ax = self.H.ax
        outline = set(self.H.outline)
        ymin = min(ch.y)
        flat = [abs(y - ymin) < 0.35 for y in ch.y]
        n = len(ch.order)
        out = {}
        for s in (-1, 1):
            ks = [k for k in range(n) if (ch.x[k] - ax) * s > 0.3]
            if not ks:
                continue
            k0 = min(ks, key=lambda k: abs(ch.x[k] - ax))
            if k0 + 1 < n:
                step = 1 if (ch.x[k0 + 1] - ch.x[k0]) * s > 0 else -1
            else:
                step = -1 if k0 > 0 and (ch.x[k0 - 1] - ch.x[k0]) * s > 0 else 1
            k = k0
            while 0 <= k < n and (not flat[k] or ch.order[k] in outline):
                k += step
            got = []
            while 0 <= k < n and (ch.x[k] - ax) * s > 0:
                got.append(ch.order[k])
                k += step
            if len(got) >= 3:
                out[s] = got
        return out

    def bin_bulbs(self, s, j) -> list[int]:
        return self.bins[s][3 * j:3 * j + 3]

    def _ends(self, bias: float) -> dict:
        """{(exit column, last step): probability} over every way down the board (or the
        virtual rows when there is no honeycomb)."""
        ends = {}
        if self.start:
            layer = {}
            for k in self.start:
                layer[(k, 0)] = layer.get((k, 0), 0.0) + 1.0 / len(self.start)
            while layer:
                nxt = {}
                for (key, last), p in layer.items():
                    kids = self.children.get(key)
                    if not kids:
                        e = (self.cell[key].x, last)
                        ends[e] = ends.get(e, 0.0) + p
                        continue
                    opts = [(kids[0], p)] if len(kids) == 1 else [(kids[0], p * (1 - bias)), (kids[1], p * bias)]
                    for kk, q in opts:
                        s = (kk, 1 if kk[1] > key[1] else -1)
                        nxt[s] = nxt.get(s, 0.0) + q
                layer = nxt
        else:
            for m in range(VIRTUAL_ROWS + 1):          # m steps right of VIRTUAL_ROWS
                p = math.comb(VIRTUAL_ROWS, m) * bias ** m * (1 - bias) ** (VIRTUAL_ROWS - m)
                x = 0.5 * (2 * m - VIRTUAL_ROWS)
                for last, w in ((1, m / VIRTUAL_ROWS), (-1, 1 - m / VIRTUAL_ROWS)):
                    if w > 0:
                        ends[(x, last)] = ends.get((x, last), 0.0) + p * w
        return ends

    def drop(self, rng, bias: float) -> dict:
        """One ball: {"path": [cell keys, one row down per step], "x": exit column, "e": where
        it comes to rest (spread over its last cell), "side", "j" (its bin)}."""
        if self.start:
            key = self.start[rng.randrange(len(self.start))]
            path = [key]
            while self.children.get(key):
                kids = self.children[key]
                if len(kids) == 1:
                    key = kids[0]
                else:
                    key = kids[1] if rng.random() < bias else kids[0]
                path.append(key)
            x = self.cell[key].x
        else:
            path = []
            x = 0.0
            for _ in range(VIRTUAL_ROWS):
                x += 0.5 if rng.random() < bias else -0.5
        e = x + rng.random() - rng.random()
        side, j = self.bin_of(e)
        return {"path": path, "x": x, "e": e, "side": side, "j": j}

    def bin_of(self, e: float) -> tuple[int, int]:
        side = 1 if e >= 0 else -1
        if self.sides and side not in self.bins:
            side = self.sides[0]
        j = min(max(0, self.nb - 1), int(abs(e) / self.width)) if self.width > 0 else 0
        return side, j

    def distribution(self, bias: float) -> dict:
        """Expected share of the balls in each bin {(side, j): share}, exactly: every way
        down the board, each with its triangular roll."""
        def F(u):                                    # the roll's cumulative distribution
            if u <= -1:
                return 0.0
            if u >= 1:
                return 1.0
            return (u + 1) ** 2 / 2 if u < 0 else 1 - (1 - u) ** 2 / 2

        out = {}
        nb, w = max(1, self.nb), self.width
        for (x, _), p in self._ends(bias).items():
            for s in (-1, 1):
                for j in range(nb):
                    a, b = j * w, (j + 1) * w if j < nb - 1 else math.inf
                    if s < 0:
                        a, b = -b, -a
                    ov = F(b - x) - F(a - x)
                    if ov > 0:
                        side = s if (not self.sides or s in self.bins) else self.sides[0]
                        out[(side, j)] = out.get((side, j), 0.0) + p * ov
        return out

    def roll_path(self, d: dict) -> list[int]:
        """The bulbs a ball rolls over after it leaves the board, to its bin's middle."""
        H = self.H
        s, j = d["side"], d["j"]
        out = []
        if d["path"]:
            ex = self.cell[d["path"][-1]]
            out.append(ex.i)
            for c in (self.bottom if s > 0 else list(reversed(self.bottom))):
                if (c.d - ex.d) * s > 0:
                    out.append(c.i)
        elif H.top:
            ch = H.top
            k0 = ch.order.index(H.apex[0]) if H.apex and H.apex[0] in ch.order else 0
            step = 1 if (k0 + 1 < len(ch.order) and (ch.x[k0 + 1] - H.ax) * s > 0) else -1
            k = k0
            binset = set(self.bins.get(s, []))
            while 0 <= k < len(ch.order) and ch.order[k] not in binset:
                out.append(ch.order[k])
                k += step
        foot = self.bins.get(s, [])
        out += foot[:3 * j + 2]
        if not out and H.apex:
            out = list(H.apex)
        return out


def _outline_halves(H: House) -> list[list[int]]:
    """The gable outline as two runs from the apex down to each foot."""
    if not H.outline:
        return []
    px = H.px
    top = max(range(len(H.outline)), key=lambda k: (px[H.outline[k]].y, -abs(px[H.outline[k]].x - H.ax)))
    return [H.outline[top::-1], H.outline[top:]]


@frame_effect("galton", "Galton board", [
    Param("colors", "colors", ["#ffd890", "#ffa000", "#ffffff"], "Ball, bin low, bin high",
          help="the falling balls, then the bins from nearly empty to full"),
    Param("bias", "number", 0.5, "Lean", 0.2, 0.8, 0.01, help="0.5: fair pegs; higher leans the balls north"),
    Param("drop_rate", "number", 3, "Balls per second", 0.3, 5, 0.1),
    Param("fill_time", "number", 60, "Fill time (s)", 15, 300, 5,
          help="about how long the bins take to fill before they pour out and start again"),
    Param("prefill", "number", 0.4, "Bins already filled at the start", 0, 0.95, 0.05,
          help="so the bell curve is there from the first moment"),
    Param("seed", "int", 1, "Seed", 0, 9999, 1),
    Tone("highlight", "#ffffff", "Highlight colour",
         "each peg's flash, the balls' bright cores, and the flash when the bins are full"),
], "The front gable's honeycomb as a real Galton board: balls of light drop from the apex and "
   "bounce left or right at every row (each peg flashes), roll out along the eaves and pile up in "
   "bins all the way to both ends of the house, so the bell curve shows as brightness peaking at "
   "the gable. The porch line glows brighter as the bins fill; when one is full they all flash, "
   "the pour runs down the gable outline and the bins empty along the porch line as comets, and "
   "it starts again. Target the whole house.", group="Physics")
def galton(t, ctx, P, st):
    hot = P.get("highlight", WHITE)
    H = house(ctx)
    n = len(H.px)
    frame = [BLACK] * n
    if not H.idx:
        return frame
    clock = ctx.clock
    cols = list(P["colors"] or []) + [(1.0, 0.85, 0.55), (1.0, 0.63, 0.0), hot][len(P["colors"] or []):]
    cball, clo, chi = cols[0], cols[1], cols[2]
    bias = P["bias"]
    rate = max(0.1, P["drop_rate"])
    key = (id(H), P["seed"], round(bias, 3), rate, P["fill_time"])
    if st.get("key") != key or clock < st.get("last", clock) - 0.5:
        st.clear()
        bkey = ("galton_board", _sig(ctx), round(bias, 3))
        B = ctx.cache.get(bkey)
        if B is None or B.H is not H:
            B = ctx.cache[bkey] = Board(H, bias)
        st["key"] = key
        st["B"] = B
        st["rng"] = random.Random(P["seed"] * 3571 + 7)
        dist = B.distribution(bias)
        st["nfill"] = nfill = P["fill_time"] * rate
        st["H"] = max(3, round(max(dist.values(), default=0.2) * nfill))
        st["h"] = {k: int(round(P["prefill"] * nfill * v)) for k, v in dist.items()}
        st["land"] = {}
        st["balls"] = []
        st["next"] = clock
        st["phase"], st["pt"] = "fill", clock
        st["poured"] = 0
        st["pours"] = []
        low = H.low or H.top
        st["low"] = low
        st["peak"] = []
        if low is not None:
            from .. import geometry as geo
            lset = set(low.order)
            pk = [o for o in geo.peaks(H.L) if o["i"] in lset]
            if pk:
                p0 = H.px[pk[0]["i"]]
                st["peak"] = [i for i in low.order if math.hypot(H.px[i].x - p0.x, H.px[i].y - p0.y) < 2.2]
    st["last"] = clock
    B, rng = st["B"], st["rng"]
    h, Hmax = st["h"], st["H"]
    # drop balls while filling
    if st["phase"] == "fill":
        while clock >= st["next"]:
            if len(st["balls"]) < MAX_BALLS:
                d = B.drop(rng, bias)
                d["t0"] = st["next"]
                d["roll"] = B.roll_path(d)
                D = max(0, len(d["roll"]) - 1)
                d["Tr"] = max(0.25, 2.0 * D / ROLL_V)
                d["Tf"] = GALTON_ROW_T * max(0, len(d["path"]) - 1)
                st["balls"].append(d)
            st["next"] += (0.6 + 0.8 * rng.random()) / rate
        if max(h.values(), default=0) >= Hmax:
            st["phase"], st["pt"] = "full", clock
    # move the balls
    keep = []
    for d in st["balls"]:
        tau = clock - d["t0"]
        if tau < 0:
            keep.append(d)
            continue
        if tau < d["Tf"]:
            k = int(tau / GALTON_ROW_T)
            f = tau / GALTON_ROW_T - k
            f = f * f                                     # falling: faster towards the next peg
            a, b = B.cell[d["path"][k]], B.cell[d["path"][k + 1]]
            _put(frame, a.i, hot, 1.0 - f)
            _put(frame, b.i, hot, f)
            for m in range(k + 1):                        # each peg it struck: a tick
                age = tau - m * GALTON_ROW_T
                if age < 0.12:
                    _put(frame, B.cell[d["path"][m]].i, cball, 1.0 - age / 0.12)
            if k >= 1:
                _put(frame, B.cell[d["path"][k - 1]].i, cball, 0.35 * (1 - f))
            keep.append(d)
            continue
        u = (tau - d["Tf"]) / d["Tr"]
        if u < 1:
            roll = d["roll"]
            D = len(roll) - 1
            s = D * (1 - (1 - u) * (1 - u))
            k = min(D, int(s))
            f = s - k
            col = lerp(cball, hot, 0.35)
            _put(frame, roll[k], col, 1.0 - f if k < D else 1.0)
            if k < D:
                _put(frame, roll[k + 1], col, f)
            if k >= 1:
                _put(frame, roll[k - 1], cball, 0.3 * (1 - f))
            keep.append(d)
            continue
        kk = (d["side"], d["j"])                          # landed
        h[kk] = h.get(kk, 0) + 1
        st["land"][kk] = clock
    st["balls"] = keep
    if st["phase"] == "full" and not keep:
        st["phase"], st["pt"] = "flash", clock
    if st["phase"] == "flash" and clock - st["pt"] >= 0.5:
        st["phase"], st["pt"] = "pour", clock
        t0 = clock + OUTLINE_POUR
        st["pours"] = [(kk, v, t0 + 0.3 * kk[1]) for kk, v in sorted(h.items()) if v > 0]
        st["poured"] += sum(h.values())
        st["full"] = dict(h)
        for kk in h:
            h[kk] = 0
    # the bins
    phase = st["phase"]
    for (s, j), v in h.items():
        if s not in B.bins or j >= B.nb:
            continue
        bulbs = B.bin_bulbs(s, j)
        if phase == "flash":
            for i in bulbs:
                _put(frame, i, hot, 1.0)
            continue
        if v <= 0:
            continue
        fr = min(1.0, v / Hmax)
        col = lerp(clo, chi, fr * fr)
        lvl = max(0.25, math.sqrt(fr))                   # the tails of the bell still show
        la = clock - st["land"].get((s, j), NEVER)
        for q, i in enumerate(bulbs):
            b = lvl
            if 0 <= la < 0.35:
                b = max(b, 1.0 - la / 0.35 * (1.0 - lvl))
                if q == 1:
                    _put(frame, i, hot, 1.0 - la / 0.35)
            _put(frame, i, col, b)
    # the lowest line glows brighter as the fullest bin nears the top (it knows the pour is
    # coming); the garage peak above it a little brighter still
    low = st["low"]
    if low is not None and low is not B.chain:
        if phase == "fill" or phase == "full":
            full = min(1.0, max(h.values(), default=0) / Hmax)
        elif phase == "flash":
            full = 1.0
        else:
            full = max(0.0, 1.0 - (clock - st["pt"] - OUTLINE_POUR) / 1.5)
        g = 0.35 + 0.4 * full ** 1.5
        for i in low.order:
            _put(frame, i, clo, g)
        gc = lerp(clo, chi, 0.25)
        for i in st["peak"]:
            _put(frame, i, gc, max(0.5, min(1.0, g + 0.15)))
    # the pour: down the gable outline from the apex to its feet, then comets along the low line
    if phase == "pour":
        alive = False
        tt0 = clock - st["pt"]
        if tt0 < OUTLINE_POUR + 0.3:
            alive = True
            halves = _outline_halves(H)
            for half in halves:
                head = tt0 / OUTLINE_POUR * len(half)
                for m in range(6):
                    pos = int(head) - m
                    if 0 <= pos < len(half):
                        _put(frame, half[pos], hot if m == 0 else chi, 1.0 - m / 6)
            if tt0 < 0.25:
                for i in H.apex:
                    _put(frame, i, hot, 1.0)
        if low is not None:
            order = low.order
            kmid = min(range(len(order)), key=lambda k: abs(low.x[k] - H.ax))
            for (s, j), v, t0 in st["pours"]:
                fr = min(1.0, v / Hmax)
                tt = clock - t0
                if tt < 0:
                    alive = True
                    if s in B.bins and j < B.nb:          # still full until it pours
                        for i in B.bin_bulbs(s, j):
                            _put(frame, i, lerp(clo, chi, fr * fr), max(0.25, math.sqrt(fr)))
                    continue
                if tt < 0.3:                          # in the air: the bin empties
                    if s in B.bins and j < B.nb:
                        for i in B.bin_bulbs(s, j):
                            _put(frame, i, lerp(clo, chi, fr), 1.0 - tt / 0.3)
                    alive = True
                    continue
                head = (tt - 0.3) * POUR_V
                step = 1 if (kmid + 1 < len(order) and (low.x[kmid + 1] - H.ax) * s > 0) else -1
                span = (len(order) - 1 - kmid) if step > 0 else kmid
                if head - 6 > span:
                    continue
                alive = True
                for m in range(7):
                    pos = head - m
                    if 0 <= pos <= span:
                        i = order[kmid + step * int(pos)]
                        c = hot if m == 0 else lerp(clo, chi, fr)
                        _put(frame, i, c, (0.4 + 0.6 * fr) * (1 - m / 7))
        if not alive:
            st["phase"], st["pt"] = "fill", clock
            st["next"] = clock + 0.4
    # the apex: a little flash as each ball is released
    for d in st["balls"]:
        tau = clock - d["t0"]
        if 0 <= tau < 0.12:
            for i in H.apex:
                _put(frame, i, lerp(cball, hot, 0.6), 1.0 - tau / 0.12)
    return frame
