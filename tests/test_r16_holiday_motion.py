"""Round 16, holidays in motion: the owner asked for motion instead of pictures on the Peak
("dynamic, coordinated, brilliant shows and effects instead of trying to put pictures on a
screen with the resolution of moldy bread"). Five whole-house effects (meet at the apex,
synchronised salvo, power cut, rising tide, lamplighter) and eight holiday presets, tested
on the owner's house with and without the Tip and on a stranger's house."""
from __future__ import annotations

import json
import math
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from goveelights import addrun  # noqa: E402
from goveelights.effects import EFFECTS  # noqa: E402
from goveelights.effects_ext import holiday_motion as hm  # noqa: E402
from goveelights.effects_ext import showpieces  # noqa: E402
from goveelights.fx import Ctx  # noqa: E402
from goveelights.layout import Layout, Run  # noqa: E402
from goveelights.scene import Scene  # noqa: E402

from preview import house_layout  # noqa: E402

OWNER = ROOT / "layouts" / "house.json"
HAS_OWNER = OWNER.exists()
FPS = 20.0
EFFECT_NAMES = ["meet_at_apex", "salvo", "power_cut", "tide", "lamplighter"]
PRESETS = {
    "christmas-meet-at-the-star": ("meet_at_apex", "Christmas"),
    "valentines-meet-at-the-apex": ("meet_at_apex", "Valentine's"),
    "new-years-salvo": ("salvo", "New Year"),
    "july-4th-salvo": ("salvo", "July 4th"),
    "halloween-power-cut": ("power_cut", "Halloween"),
    "st-patricks-rising-tide": ("tide", "St. Patrick's"),
    "easter-rising-tide": ("tide", "Easter"),
    "thanksgiving-lamplighter": ("lamplighter", "Thanksgiving"),
}


def owner():
    return house_layout(OWNER)


def tipped():
    return addrun.layout_with_tip(owner())


def stranger():
    runs = [Run("a", "Roof", 60, geometry=[[0, 0, 0], [59, 59, 0]]),
            Run("b", "Gable", 40, geometry=[[0, 70, 0], [20, 80, 10], [39, 90, 0]])]
    return Layout(runs, [{"name": "Left half", "parts": [{"run": "Roof", "from": 0, "to": 29}]}])


def run(name, L, times, idx=None, state=None, **params):
    """Frames of one effect at these times (one layer state, like the scene would keep)."""
    eff = EFFECTS[name]
    P = eff.resolve(params)
    st = {} if state is None else state
    idx = list(range(L.n)) if idx is None else idx
    out, last = [], None
    for t in times:
        dt = 0.0 if last is None else max(0.0, t - last)
        out.append(eff.fn(t, Ctx(L, idx, t, dt, 120.0, {}), P, st))
        last = t
    return out


def frames(t0, t1, fps=FPS):
    return [t0 + k / fps for k in range(int(round((t1 - t0) * fps)) + 1)]


def lum(c):
    return max(c)


class Registered(unittest.TestCase):
    def test_effects_and_groups(self):
        for name in EFFECT_NAMES:
            self.assertIn(name, EFFECTS)
            self.assertTrue(EFFECTS[name].frame)
            self.assertTrue(EFFECTS[name].description)
            self.assertIn(name, hm.__doc__)
        for name in ("meet_at_apex", "salvo", "power_cut", "tide"):
            self.assertEqual(EFFECTS[name].group, "Across the house (2D)")
        self.assertEqual(EFFECTS["lamplighter"].group, "Scenes")
        self.assertEqual([EFFECTS[n].label for n in EFFECT_NAMES],
                         ["Meet at the apex", "Synchronised salvo", "Power cut", "Rising tide", "Lamplighter"])

    def test_presets_cover_the_occasions(self):
        for pid, (eff, tag) in PRESETS.items():
            d = json.loads((ROOT / "presets" / f"{pid}.json").read_text(encoding="utf-8"))
            self.assertIn("Holiday", d["tags"], pid)
            self.assertIn(tag, d["tags"], pid)
            self.assertIn(eff, [la["effect"] for la in d["layers"]], pid)
            self.assertTrue(all(la.get("target", "all") == "all" for la in d["layers"]), pid)


@unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
class HouseStructure(unittest.TestCase):
    def test_routes_on_the_owners_house(self):
        for L in (owner(), tipped()):
            idx = list(range(L.n))
            H = hm.house(L, idx)
            px = L.pixels
            self.assertEqual(px[H["top"].order[0]].run, "Eaves")
            self.assertEqual(px[H["low"].order[0]].run, "Accent")
            # the Accent is on the south route (it is reached over the south end), the north
            # wall on the north route
            acc0 = H["low"].order[0] if px[H["low"].order[0]].x > px[H["low"].order[-1]].x else H["low"].order[-1]
            self.assertEqual(H["side"][acc0], -1)
            eaves_n = max(H["top"].order, key=lambda i: px[i].x)
            self.assertEqual(H["side"][eaves_n], 1)
            self.assertGreater(H["d"][acc0], H["d"][eaves_n] * 2)
            # the outline: both slopes of the front gable
            self.assertEqual(sum(1 for s in H["slope"].values() if s == 1) > 8, True)
            self.assertEqual(sum(1 for s in H["slope"].values() if s == -1) > 8, True)


# ---------------------------------------------------------------- meet at the apex
@unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
class MeetAtTheApex(unittest.TestCase):
    P = dict(color_north="#ff0000", color_south="#0000ff", alternate=False, base="#000000",
             collision_color="#00ff00", start_at=0)

    def _arrivals(self, L):
        idx = list(range(L.n))
        H = hm.house(L, idx)
        plan = hm._ma_plan(H, idx, EFFECTS["meet_at_apex"].resolve(self.P))
        S = hm.ma_schedule(plan["D"][1], plan["D"][-1], plan["far"], EFFECTS["meet_at_apex"].resolve(self.P))
        return H, plan, S

    def test_both_heads_reach_the_apex_on_the_same_frame(self):
        for L in (owner(), tipped()):
            H, plan, S = self._arrivals(L)
            a = S["arrivals"][0]
            ts = frames(a - 1.0, a + 0.05)
            fr = run("meet_at_apex", L, ts, **self.P)
            crown = set(H["crown"])
            hit = {}
            for sd, ch in ((1, 0), (-1, 2)):
                chain = [i for i in H["d"] if H["side"].get(i) == sd and i not in crown and i not in H["zset"]]
                dmin = min(H["d"][i] for i in chain)
                for k, f in enumerate(fr):
                    near = [H["d"][i] for i in chain if f[i][ch] >= 0.5]
                    if near and min(near) <= dmin + 1.0:
                        hit[sd] = k
                        break
            self.assertEqual(set(hit), {1, -1})
            self.assertLessEqual(abs(hit[1] - hit[-1]), 1, hit)
            # the far ends launched at different times: the south route (porch, garage) is longer
            self.assertGreater(plan["D"][-1], plan["D"][1] + 20)

    def test_the_apex_goes_white_on_arrival(self):
        for L in (owner(), tipped()):
            H, plan, S = self._arrivals(L)
            a = S["arrivals"][0]
            f = run("meet_at_apex", L, [a - 0.1, a + 0.02], **self.P)[-1]
            for i in H["crown"]:
                self.assertEqual(f[i], (1.0, 1.0, 1.0))
            if L.n > owner().n:
                tip_apex = [i for i in H["crown"] if getattr(L.pixels[i], "ext", False)]
                self.assertEqual(len(tip_apex), 1)

    def test_the_shockwave_runs_back_out(self):
        L = tipped()
        H, plan, S = self._arrivals(L)
        a = S["arrivals"][0]
        fr = run("meet_at_apex", L, frames(a, a + 3.0), **self.P)
        far = max(H["d"], key=lambda i: H["d"][i])
        near = min((i for i in H["d"] if H["d"][i] > 8), key=lambda i: H["d"][i])
        first = {i: next(k for k, f in enumerate(fr) if f[i][1] > 0.5) for i in (far, near)}
        self.assertLess(first[near], first[far])

    def test_launches_come_faster(self):
        L = owner()
        H, plan, S = self._arrivals(L)
        arr = S["arrivals"]
        gaps = [b - a for a, b in zip(arr, arr[1:])]
        build = [g for g in gaps if g > 1.0]
        self.assertGreater(build[0], 5.5)
        self.assertLess(build[-1], 2.0)
        self.assertEqual(build, sorted(build, reverse=True))
        self.assertEqual([round(g, 3) for g in gaps[-5:]], [0.4] * 5)       # the finale: six in two seconds
        # and on the house: the north end's bulb lights at shrinking intervals
        north_end = max(H["top"].order, key=lambda i: L.pixels[i].x)
        fr = run("meet_at_apex", L, frames(0, S["finale"], 10), **self.P)
        on = [k for k in range(1, len(fr)) if fr[k][north_end][0] > 0.5 and fr[k - 1][north_end][0] <= 0.5]
        iv = [b - a for a, b in zip(on, on[1:])]
        self.assertGreater(len(iv), 8)
        self.assertGreater(iv[0], iv[-1] * 2)

    def test_blackout_before_restart(self):
        L = owner()
        H, plan, S = self._arrivals(L)
        P = dict(self.P, base="#402000")
        f = run("meet_at_apex", L, [S["dark_from"] + 1.0], **P)[0]
        self.assertTrue(all(c == (0.0, 0.0, 0.0) for c in f))


# ---------------------------------------------------------------- salvo
def first_lit(fr, i, thr=0.5):
    return next((k for k, f in enumerate(fr) if lum(f[i]) > thr), None)


@unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
class Salvo(unittest.TestCase):
    P = dict(colors=["#ff0000", "#00ff00", "#0000ff"], start_at=0)

    def _one(self, L):
        S = hm.sv_schedule(EFFECTS["salvo"].resolve(self.P), 0, 0)
        t0 = S["events"][0][0]
        return run("salvo", L, frames(t0, t0 + 2.0, 50), **self.P)

    def test_the_parts_fire_in_their_directions(self):
        for L in (owner(), tipped()):
            idx = list(range(L.n))
            H = hm.house(L, idx)
            px = L.pixels
            fr = self._one(L)
            # the zigzag lights outward from the apex, ring by ring
            hc = H["hc"]
            ap = hc.apex_cells
            cells = [c for c in hc.cells if c.i is not None]
            ring = {c.i: min(showpieces._hex_dist(c, a) for a in ap) for c in cells}
            lit = {i: first_lit(fr, i) for i in ring}
            self.assertTrue(all(v is not None for v in lit.values()))
            for i in ring:
                for j in ring:
                    if ring[i] < ring[j]:
                        self.assertLessEqual(lit[i], lit[j])
            self.assertLess(min(lit.values()), max(lit.values()))
            # the top roofline's flat parts chase outward (later further from the apex)
            top = H["top"]
            for sd in (1, -1):
                flat = [i for i in top.order if i not in H["slope"] and (px[i].x > H["ax"]) == (sd == 1)]
                flat.sort(key=lambda i: abs(px[i].x - H["ax"]))
                times = [first_lit(fr, i) for i in flat]
                self.assertEqual(times, sorted(times))
                self.assertLess(times[0], times[-1])
            # the lowest roofline converges from both ends onto its peak, which flashes last
            low = H["low"].order
            peak = max(low, key=lambda i: px[i].y)
            times = {i: first_lit(fr, i) for i in low}
            self.assertEqual(times[peak], max(times.values()))
            k = low.index(peak)
            left, right = [times[i] for i in low[:k + 1]], [times[i] for i in low[k:]]
            self.assertEqual(left, sorted(left))
            self.assertEqual(right, sorted(right, reverse=True))
            self.assertLess(max(times[low[0]], times[low[-1]]), times[peak])

    def test_darkness_between_sets(self):
        L = owner()
        S = hm.sv_schedule(EFFECTS["salvo"].resolve(self.P), hm._sv_plan(L, hm.house(L, list(range(L.n))),
                                                                          list(range(L.n)))["span"], 0)
        ev = [e[0] for e in S["events"]]
        gaps = [(a, b) for a, b in zip(ev, ev[1:]) if b - a > 3.0]
        self.assertGreater(len(gaps), 2)
        a, b = gaps[0]
        f = run("salvo", L, [0, b - 0.15], **self.P)[-1]
        self.assertTrue(all(lum(c) < 0.01 for c in f))
        sizes, run_len = [], 1
        for x, y in zip(ev, ev[1:]):
            if y - x > 1.0:
                sizes.append(run_len)
                run_len = 1
            else:
                run_len += 1
        self.assertEqual(sizes[:3], [1, 2, 3])

    def test_no_bulb_flashes_faster_than_three_hertz(self):
        for L in (owner(), tipped()):
            S = hm.sv_schedule(EFFECTS["salvo"].resolve(self.P), 0, 0)
            fin = [e[0] for e in S["events"]][-8]
            fr = run("salvo", L, frames(fin - 1.0, S["cycle"]), **self.P)
            whole = [sum(lum(c) for c in f) for f in fr]
            self.assertGreater(max(whole), L.n * 0.9)                 # the white-out
            for i in range(L.n):
                rises = [k for k in range(1, len(fr)) if lum(fr[k][i]) - lum(fr[k - 1][i]) > 0.3]
                edges = [k for n, k in enumerate(rises) if n == 0 or k - rises[n - 1] > 1]
                for a, b in zip(edges, edges[1:]):
                    self.assertGreaterEqual((b - a) / FPS, 0.33, (i, edges))

    def test_finale_on_the_clock(self):
        L = owner()
        P = dict(self.P, clock_finale=True, finale_at="00:00")
        midnight = time.mktime((2026, 12, 31, 23, 59, 59, 0, 0, -1)) + 1
        old = hm._now
        try:
            hm._now = lambda: midnight + 0.05
            f = run("salvo", L, [123.0], **P)[0]
            self.assertTrue(all(c == (1.0, 1.0, 1.0) for c in f))
            hm._now = lambda: midnight - 3.0
            f = run("salvo", L, [123.0], **P)[0]
            self.assertFalse(all(c == (1.0, 1.0, 1.0) for c in f))
        finally:
            hm._now = old


# ---------------------------------------------------------------- power cut
@unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
class PowerCut(unittest.TestCase):
    P = dict(presence=False, start_at=0)

    def setup(self, L):
        idx = list(range(L.n))
        H = hm.house(L, idx)
        zones = hm._pc_zones(L, H, idx)
        return H, zones, hm.pc_timeline(len(zones), 45.0)

    def test_blackout_and_heartbeat(self):
        for L in (owner(), tipped()):
            H, zones, TL = self.setup(L)
            fr = run("power_cut", L, frames(TL["dark"] + 0.05, TL["beat"] - 0.05), **self.P)
            for f in fr:
                self.assertTrue(all(c == (0.0, 0.0, 0.0) for c in f))
            f = run("power_cut", L, [TL["beat"] + 0.12], **self.P)[0]
            for i in H["crown"]:
                self.assertGreater(f[i][0], 0.9)
                self.assertLess(f[i][1], 0.1)

    def test_the_house_fails_from_the_bottom_up(self):
        for L in (owner(), tipped()):
            H, zones, TL = self.setup(L)
            fr = run("power_cut", L, frames(TL["fail"] - 0.5, TL["dark"]), **self.P)
            ts = frames(TL["fail"] - 0.5, TL["dark"])

            def death(i):
                k = max(k for k, f in enumerate(fr) if lum(f[i]) > 0.0)
                return ts[k]
            low = sum(death(i) for i in H["low"].order) / len(H["low"].order)
            top = sum(death(i) for i in H["top"].order) / len(H["top"].order)
            zig = [i for i in H["zset"] if i not in H["tip"]]
            zg = sum(death(i) for i in zig) / len(zig)
            self.assertLess(low, top)
            self.assertLess(top, zg)
            if H["tip"]:
                self.assertLess(zg, min(death(i) for i in H["tip"]))
            # within the lowest roofline: from its north-east end
            px = L.pixels
            ne = max((H["low"].order[0], H["low"].order[-1]), key=lambda i: px[i].x)
            sw = min((H["low"].order[0], H["low"].order[-1]), key=lambda i: px[i].x)
            self.assertLess(death(ne), death(sw))
            # the zigzag row by row from the bottom
            rows = [r for r in H["rows"] if not set(r) & H["tip"]]
            dr = [min(death(i) for i in r) for r in rows]
            self.assertEqual(dr, sorted(dr))

    def test_relight_restores_the_colours(self):
        for L in (owner(), tipped()):
            H, zones, TL = self.setup(L)
            ts = [3.0, TL["done"] + 0.5]
            a, b = run("power_cut", L, ts, **self.P)
            for i in H["low"].order:
                self.assertEqual(a[i], b[i])
            for i in H["tip"]:
                self.assertEqual(a[i], b[i])
            for i in H["top"].order:
                self.assertAlmostEqual(a[i][2] / a[i][1], b[i][2] / b[i][1], 6)
                self.assertGreater(b[i][1], 0.8)
            # on the way back each zone flashes warm white first (the inrush)
            fr = run("power_cut", L, frames(TL["relight"], TL["done"]), **self.P)
            warm = (1.0, 0.85, 0.62)
            self.assertTrue(any(f[i] == warm for f in fr for i in H["low"].order))

    def test_the_presence_kills_what_it_passes(self):
        L = owner()
        fr = run("power_cut", L, frames(1, 15, 4), presence=True, start_at=0)
        dead = [sum(1 for i in range(L.n) if lum(f[i]) < 0.05) for f in fr]
        self.assertTrue(all(x > 0 for x in dead))
        self.assertLess(max(dead), L.n // 4)


# ---------------------------------------------------------------- rising tide
@unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
class Tide(unittest.TestCase):
    P = dict(color_below="#00ff00", foam_color="#ffff00", color_above="#0000ff", sky=0.5,
             color_below_2="#00ff00", foam_color_2="#ffff00", slosh=0.0)

    def test_below_and_above_the_surface(self):
        for L in (owner(), tipped()):
            idx = list(range(L.n))
            st = {}
            t = 95.0
            f = run("tide", L, [t], state=st, start_at=0, **self.P)[0]
            P = EFFECTS["tide"].resolve(dict(self.P, start_at=0))
            C = hm._td_cycle(P, st["y_lo"], st["y_hi"], 0)
            lvl, tilt = hm._td_level(C, P, st["y_lo"], st["y_hi"], t)
            self.assertEqual(tilt, 0.0)
            below = above = 0
            for i in idx:
                y = st["ys"][i]
                if y < lvl - hm.TD_FOAM:
                    below += 1
                    self.assertEqual((f[i][0], f[i][2]), (0.0, 0.0))
                    self.assertGreater(f[i][1], 0.3)
                elif y > lvl + hm.TD_FOAM:
                    above += 1
                    self.assertEqual(f[i], (0.0, 0.0, 0.5))
            self.assertGreater(below, 20)
            self.assertGreater(above, 20)

    def test_the_flat_eaves_flip_together(self):
        for L in (owner(), tipped()):
            H = hm.house(L, list(range(L.n)))
            flat = [i for i in H["top"].order if abs(L.pixels[i].y) < 1e-6]
            self.assertGreater(len(flat), 40)
            P = dict(self.P, sky=0.0)
            fr = run("tide", L, frames(0, 8), **P)
            on = []
            for i in flat:
                k = next((k for k, f in enumerate(fr) if lum(f[i]) > 0.05), None)
                self.assertIsNotNone(k)
                on.append(k)
            self.assertLessEqual(max(on) - min(on), 1)
            # the default start shows the surface reaching them within the first seconds
            self.assertLess(max(on) / FPS, 4.0)

    def test_the_level_rises_to_cover_the_apex_and_drains(self):
        L = tipped()
        st = {}
        run("tide", L, [0], state=st, start_at=0, **self.P)
        P = EFFECTS["tide"].resolve(dict(self.P, start_at=0))
        C = hm._td_cycle(P, st["y_lo"], st["y_hi"], 0)
        top = max(st["ys"].values())
        bottom = min(st["ys"].values())
        self.assertLess(hm._td_level(C, P, st["y_lo"], st["y_hi"], 0.5)[0], bottom)
        self.assertGreater(hm._td_level(C, P, st["y_lo"], st["y_hi"], C["rise_end"] + 10)[0], top - hm.TD_FOAM)
        self.assertLess(hm._td_level(C, P, st["y_lo"], st["y_hi"], C["length"] - 1)[0], bottom)


# ---------------------------------------------------------------- lamplighter
@unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
class Lamplighter(unittest.TestCase):
    def test_route_order_on_the_owners_house(self):
        L = tipped()
        idx = list(range(L.n))
        H = hm.house(L, idx)
        steps = hm._ll_route(L, H, idx)
        flat = [i for s in steps for i in s]
        self.assertEqual(sorted(flat), idx)
        runs = [L.pixels[s[0]].run for s in steps]
        self.assertEqual(runs[0], "Accent")
        self.assertEqual(runs[-1], "Peak")
        self.assertTrue(getattr(L.pixels[steps[-1][0]], "ext", False))    # the Tip's apex last
        first_eaves = next(s[0] for s in steps if L.pixels[s[0]].run == "Eaves")
        self.assertLess(L.pixels[first_eaves].x, -80)                     # over from the south end

    def test_lit_stretch_is_behind_the_head(self):
        for L in (owner(), tipped()):
            idx = list(range(L.n))
            st = {}
            P = EFFECTS["lamplighter"].resolve({})
            for t in (0.0, 40.0, 95.0, 333.0):
                f = run("lamplighter", L, [t], state=st)[0]
                S = hm.ll_state(len(st["steps"]), P)
                T = t + S["offset"]
                head = (T % S["lap"]) / P["pace"]
                n = len(st["steps"])
                for k, s in enumerate(st["steps"]):
                    behind = (head - k) % (S["lap"] / P["pace"])
                    lit = any(lum(f[i]) > 0.05 for i in s)
                    if 0.5 < behind < (S["life"] * 0.8 - hm.LL_GUTTER) / P["pace"]:
                        self.assertTrue(lit, (t, k, behind))
                    elif S["life"] * 1.2 / P["pace"] + 2 < behind < S["lap"] / P["pace"] - 1.5:
                        self.assertFalse(lit, (t, k, behind))      # (the step just ahead: the lantern)
                frac = sum(1 for i in idx if lum(f[i]) > 0.05) / len(idx)
                if t > 0:
                    self.assertTrue(0.35 < frac < 0.85, (t, frac))
                self.assertLess(n, len(idx) + 1)

    def test_closed_form(self):
        L = tipped()
        seq = run("lamplighter", L, frames(0, 30, 10))
        for t in (7.3, 18.0, 30.0):
            fresh = run("lamplighter", L, [t])[0]
            self.assertEqual(fresh, seq[int(round(t * 10))])

    def test_first_lap_starts_dark(self):
        L = owner()
        f0, f1 = run("lamplighter", L, [0.0, 10.0], first_lap=True)
        self.assertLessEqual(sum(1 for c in f0 if lum(c) > 0.31), 1)     # only the first bulb, catching
        self.assertGreater(sum(1 for c in f1 if lum(c) > 0.2), 10)


# ---------------------------------------------------------------- every effect
class AllEffects(unittest.TestCase):
    def layouts(self):
        out = [("stranger", stranger())]
        if HAS_OWNER:
            out += [("owner", owner()), ("tip", tipped())]
        return out

    def test_deterministic_and_closed_form(self):
        for name in EFFECT_NAMES:
            for nm, L in self.layouts():
                ts = frames(30, 34, 10)
                a = run(name, L, ts)
                b = run(name, L, ts)
                self.assertEqual(a, b, (name, nm))
                self.assertEqual(run(name, L, [ts[-1]])[0], a[-1], (name, nm))

    def test_any_target_any_house(self):
        for name in EFFECT_NAMES:
            for nm, L in self.layouts():
                for idx in (list(range(L.n)), list(range(0, L.n, 3)), list(range(min(5, L.n))), []):
                    fr = run(name, L, frames(0, 2, 5), idx=idx)
                    sel = set(idx)
                    for f in fr:
                        self.assertEqual(len(f), L.n)
                        for i, c in enumerate(f):
                            self.assertTrue(all(0.0 <= v <= 1.0 for v in c), (name, nm))
                            if i not in sel:
                                self.assertEqual(c, (0.0, 0.0, 0.0))

    def test_the_peak_alone(self):
        if not HAS_OWNER:
            self.skipTest("the owner's layout is not in this copy")
        L = tipped()
        idx = L.indices("Peak")
        for name in EFFECT_NAMES:
            fr = run(name, L, frames(0, 12, 2), idx=idx, **({"start_at": 0} if name == "salvo" else {}))
            self.assertTrue(any(lum(f[i]) > 0.05 for f in fr for i in idx), name)


# ---------------------------------------------------------------- the presets
def scene_frames(pid, L, ts):
    sc = Scene.from_dict(json.loads((ROOT / "presets" / f"{pid}.json").read_text(encoding="utf-8")))
    return [sc.render(t, L) for t in ts]


class Presets(unittest.TestCase):
    def test_light_something_quickly_on_a_stranger_house(self):
        L = stranger()
        for pid in PRESETS:
            fr = scene_frames(pid, L, [k / 10 for k in range(8)])
            self.assertTrue(any(max(c) > 0.02 for f in fr for c in f), pid)

    @unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
    def test_every_run_lights_and_the_tip_within_twelve_seconds(self):
        L = tipped()
        runs = {}
        for p in L.pixels:
            runs.setdefault("Tip" if getattr(p, "ext", False) else p.run, []).append(p.i)
        for pid in PRESETS:
            fr = scene_frames(pid, L, [k * 0.4 for k in range(30)])
            for name, ii in runs.items():
                self.assertTrue(any(max(f[i]) > 0.02 for f in fr for i in ii), (pid, name))

    @unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
    def test_first_four_seconds_show_motion(self):
        L = owner()
        for pid in PRESETS:
            fr = scene_frames(pid, L, [k / 10 for k in range(40)])
            self.assertTrue(any(max(c) > 0.3 for f in fr for c in f), pid)
            self.assertGreater(len({tuple(tuple(round(v, 3) for v in c) for c in f) for f in fr}), 3, pid)

    @unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
    def test_render_cost(self):
        L = tipped()
        for pid in PRESETS:
            sc = Scene.from_dict(json.loads((ROOT / "presets" / f"{pid}.json").read_text(encoding="utf-8")))
            sc.render(0.0, L)
            ts = []
            for k in range(1, 161):
                t0 = time.perf_counter()
                sc.render(k / 20, L)
                ts.append(time.perf_counter() - t0)
            ts.sort()
            self.assertLess(sum(ts) / len(ts), 0.003, pid)
            self.assertLess(ts[int(len(ts) * 0.95)], 0.008, pid)



# ---------------------------------------------------------------- review fixes
G = 2.8


def out(c):
    """What the bulb actually puts out (gamma 2.8)."""
    return max(c) ** G


def run_ids(L):
    runs = {}
    for p in L.pixels:
        runs.setdefault("Tip" if getattr(p, "ext", False) else p.run, []).append(p.i)
    return runs


def preset_params(pid):
    d = json.loads((ROOT / "presets" / f"{pid}.json").read_text(encoding="utf-8"))
    return d["layers"][0]["effect"], d["layers"][0]["params"]


class TimeAndEdits(unittest.TestCase):
    """Any order of times (a seek, a scrub, the wall clock stepping back) and live edits of
    the parameters give exactly the frames a fresh render would."""

    def layouts(self):
        out_ = [stranger()]
        if HAS_OWNER:
            out_.append(tipped())
        return out_

    def test_time_running_backwards(self):
        for name in EFFECT_NAMES:
            for L in self.layouts():
                ts = [0.35 * k for k in range(371, -1, -9)]
                st = {}
                back = run(name, L, ts, state=st)
                for t, f in list(zip(ts, back))[::5]:
                    self.assertEqual(f, run(name, L, [t])[0], (name, t))

    def test_live_edits_take_effect(self):
        edits = {"meet_at_apex": [({"seed": 7}, {"seed": 8}), ({"speed": 1.0}, {"speed": 1.4})],
                 "salvo": [({"cycle": 40}, {"cycle": 20}), ({"seed": 3}, {"seed": 99})],
                 "power_cut": [({"seed": 13}, {"seed": 77}), ({"cycle": 45}, {"cycle": 60})],
                 "tide": [({"seed": 5}, {"seed": 6})],
                 "lamplighter": [({"seed": 11}, {"seed": 5}), ({"pace": 0.7}, {"pace": 0.4})]}
        for L in self.layouts():
            for name, pairs in edits.items():
                for a, b in pairs:
                    st = {}
                    run(name, L, [5.0], state=st, **a)
                    ts = [5.05 + k / 4 for k in range(60)]
                    warm = run(name, L, ts, state=st, **b)
                    for t, f in zip(ts, warm):
                        self.assertEqual(f, run(name, L, [t], **b)[0], (name, a, b, t))


@unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
class TideFixes(unittest.TestCase):
    def cycle(self, pid):
        L = tipped()
        eff, prm = preset_params(pid)
        prm = dict(prm, start_at=0)
        st = {}
        run(eff, L, [0.0], state=st, **prm)
        P = EFFECTS[eff].resolve(prm)
        C = hm._td_cycle(P, st["y_lo"], st["y_hi"], 0)
        ts = [k * 0.5 for k in range(int(C["length"] * 2))]
        return L, st, C, ts, run(eff, L, ts, state=st, **prm)

    def test_the_main_roofline_is_lit_most_of_the_cycle(self):
        for pid in ("st-patricks-rising-tide", "easter-rising-tide"):
            L, st, C, ts, fr = self.cycle(pid)
            ee = run_ids(L)["Eaves"]
            lit = sum(1 for f in fr if sum(1 for i in ee if out(f[i]) > 0.05) >= len(ee) // 4)
            self.assertGreaterEqual(lit / len(fr), 0.6, pid)
            # and never the whole house dark for more than a few seconds
            dark = [all(out(c) < 0.01 for c in f) for f in fr]
            longest = cur = 0
            for d in dark:
                cur = cur + 1 if d else 0
                longest = max(longest, cur)
            self.assertLessEqual(longest * 0.5, 8.0, pid)

    def test_the_full_tank_is_the_brightest(self):
        for pid in ("st-patricks-rising-tide", "easter-rising-tide"):
            L, st, C, ts, fr = self.cycle(pid)
            H = hm.house(L, list(range(L.n)))
            flat = [i for i in H["top"].order if abs(L.pixels[i].y) < 1e-6]
            k_flip = next(k for k, f in enumerate(fr) if all(out(f[i]) > 0.05 for i in flat))
            mean = [sum(out(c) for c in f) / len(f) for f in fr]
            hold = [mean[k] for k, t in enumerate(ts) if C["covered"] + 0.5 <= t <= C["rise_end"] + hm.TD_HOLD]
            self.assertTrue(hold, pid)
            self.assertGreaterEqual(min(hold), mean[k_flip], pid)
            # the Accent (the porch wash) is not near-dark under water
            acc = run_ids(L)["Accent"]
            under = [sum(out(fr[k][i]) for i in acc) / len(acc) for k, t in enumerate(ts)
                     if C["covered"] + 0.5 <= t <= C["rise_end"] + hm.TD_HOLD]
            self.assertGreater(min(under), 0.18, pid)

    def test_covering_the_apex_flashes_the_house(self):
        L, st, C, ts, fr = self.cycle("st-patricks-rising-tide")
        eff, prm = preset_params("st-patricks-rising-tide")
        ff = run(eff, L, [C["covered"] + k / 12 for k in range(3)], **dict(prm, start_at=0))
        self.assertTrue(any(sum(1 for c in f if out(c) > 0.6) > L.n * 0.8 for f in ff))


@unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
class SalvoFixes(unittest.TestCase):
    P = dict(colors=["#ff0010", "#ffffff", "#0830ff"], start_at=0)

    def test_glitter_sparkles_rather_than_pulses(self):
        L = tipped()
        S = hm.sv_schedule(EFFECTS["salvo"].resolve(self.P), 0, 0)
        ts = frames(S["glitter"], S["dark"] - 0.05)
        fr = run("salvo", L, ts, **self.P)
        peak = max(out(c) for f in fr for c in f)
        self.assertGreater(peak, 0.8)
        late = [f for t, f in zip(ts, fr) if t > S["glitter"] + 1.0]
        self.assertTrue(any(out(c) > 0.5 for f in late for c in f))
        for a, b in zip(fr, fr[1:]):
            rising = sum(1 for x, y in zip(a, b) if out(y) - out(x) > 0.2)
            self.assertLess(rising, L.n * 0.2)
        # the white-out holds at least a tenth of a second (seen at 12 fps)
        self.assertGreaterEqual(S["glitter"] - S["white"], 0.1)

    def test_clock_finale_before_midnight_with_an_odd_cycle(self):
        L = owner()
        P = dict(self.P, clock_finale=True, finale_at="00:00", cycle=70)
        midnight = time.mktime((2026, 12, 31, 23, 59, 59, 0, 0, -1)) + 1
        old = hm._now
        try:
            whites = []
            for k in range(-150, 3):
                hm._now = lambda k=k: midnight + k * 0.5 + 0.01
                f = run("salvo", L, [1.0], **P)[0]
                whites.append(all(c == (1.0, 1.0, 1.0) for c in f))
            first = [k for k in range(1, len(whites)) if whites[k] and not whites[k - 1]]
            self.assertEqual([(k - 150) * 0.5 for k in first], [-70.0, 0.0])
        finally:
            hm._now = old

    def test_lowest_roofline_comets_move_at_one_speed(self):
        L = owner()
        idx = list(range(L.n))
        H = hm.house(L, idx)
        plan = hm._sv_plan(L, H, idx)
        p = H["low"]
        rates = []
        for k in range(len(p.order) - 1):
            ds = p.s[k + 1] - p.s[k]
            dt = abs(plan["arr"][p.order[k + 1]] - plan["arr"][p.order[k]])
            if ds > 0 and dt > 0:
                rates.append(ds / dt)
        self.assertLess(max(rates) / min(rates), 1.05)


@unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
class ShortEventsAtLowFrameRates(unittest.TestCase):
    """The frame governor can drop to 12 fps: one-off flashes last at least a tenth of a second."""

    def test_inrush_and_apex_burst_are_seen_at_twelve_fps(self):
        L = owner()
        idx = list(range(L.n))
        H = hm.house(L, idx)
        zones = hm._pc_zones(L, H, idx)
        TL = hm.pc_timeline(len(zones), 45.0)
        warm = (1.0, 0.85, 0.62)
        for ph in (0.0, 0.021, 0.047, 0.07):
            fr = run("power_cut", L, frames(TL["relight"] + ph, TL["done"], 12), presence=False, start_at=0)
            for z in zones:
                self.assertTrue(any(f[z[0]] == warm for f in fr), ph)
        P = dict(color_north="#ff0000", color_south="#0000ff", base="#000000", start_at=0)
        plan = hm._ma_plan(H, idx, EFFECTS["meet_at_apex"].resolve(P))
        S = hm.ma_schedule(plan["D"][1], plan["D"][-1], plan["far"], EFFECTS["meet_at_apex"].resolve(P))
        a = S["arrivals"][0]
        for ph in (0.0, 0.03, 0.06, 0.08):
            fr = run("meet_at_apex", L, frames(a - 0.3 + ph, a + 0.3, 12), **P)
            self.assertTrue(any(f[H["crown"][0]] == (1.0, 1.0, 1.0) for f in fr), ph)


@unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
class LooksOnTheHouse(unittest.TestCase):
    def test_two_sides_two_colours_after_gamma(self):
        for pid in ("valentines-meet-at-the-apex", "christmas-meet-at-the-star"):
            eff, prm = preset_params(pid)
            P = EFFECTS[eff].resolve(prm)
            a = [v ** G for v in P["color_north"]]
            b = [v ** G for v in P["color_south"]]
            self.assertGreater(max(abs(x - y) for x, y in zip(a, b)), 0.4, pid)
            self.assertFalse(P["alternate"], pid)

    def test_violet_reads_violet(self):
        for pid, key in (("halloween-power-cut", None), ("easter-rising-tide", "color_below")):
            eff, prm = preset_params(pid)
            P = EFFECTS[eff].resolve(prm)
            c = P["colors"][1] if key is None else P[key]
            self.assertGreater(c[0] ** G, 0.2, pid)

    def test_power_cut_gable_and_tip_read(self):
        L = tipped()
        runs = run_ids(L)
        f = run("power_cut", L, [3.0], presence=False, start_at=0)[0]
        peak = [i for i in runs["Peak"]]
        self.assertGreater(sum(out(f[i]) for i in peak) / len(peak), 0.2)
        self.assertGreater(min(out(f[i]) for i in runs["Tip"]), 0.15)

    def test_meet_keeps_the_porch_glowing(self):
        L = tipped()
        eff, prm = preset_params("christmas-meet-at-the-star")
        fr = run(eff, L, [k * 0.5 for k in range(200)], **prm)
        acc = run_ids(L)["Accent"]
        lit = sum(1 for f in fr if sum(out(f[i]) for i in acc) / len(acc) > 0.04)
        self.assertGreater(lit / len(fr), 0.8)

    def test_lamplighter_is_bright(self):
        L = tipped()
        f = run("lamplighter", L, [60.0])[0]
        lit = [out(c) for c in f if out(c) > 0.05]
        lit.sort()
        self.assertGreater(lit[len(lit) // 2], 0.45)
        # the catch: a full white-gold flash as a bulb takes
        f0 = run("lamplighter", L, [0.05], first_lap=True)[0]
        self.assertGreater(max(min(c) for c in f0), 0.55)

    def test_names_match_the_tags(self):
        d = json.loads((ROOT / "presets" / "st-patricks-rising-tide.json").read_text(encoding="utf-8"))
        self.assertTrue(d["name"].startswith("St. Patrick's"))


if __name__ == "__main__":
    unittest.main()
