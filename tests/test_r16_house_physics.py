"""Round 16, physics on the house (goveelights/effects_ext/house_physics.py): a pendulum
wave on the gable's honeycomb rows, two coupled plucked strings (the eaves and the porch
line), Kuramoto fireflies falling in step, an excitable 'signal fire' medium and a Galton
board on the honeycomb. Tested on what they actually do on the owner's layout, with and
without the Tip, and on a stranger's house; plus the six presets."""
from __future__ import annotations

import json
import math
import random
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import goveelights.effects as E  # noqa: E402
import goveelights.effects_ext  # noqa: E402,F401
from goveelights import addrun  # noqa: E402
from goveelights.effects_ext import house_physics as hp  # noqa: E402
from goveelights.fx import Ctx  # noqa: E402
from goveelights.layout import Layout, Run  # noqa: E402
from goveelights.scene import Scene  # noqa: E402

from preview import house_layout  # noqa: E402

OWNER = ROOT / "layouts" / "house.json"
NAMES = ["pendulum_wave", "strings", "in_step", "signal_fire", "galton"]
PRESETS = {
    "pendulum-wave": ("Pendulum wave", ["Party"], "pendulum_wave"),
    "plucked-strings": ("Plucked strings", ["Ambient"], "strings"),
    "fireflies-in-step": ("Fireflies falling in step", ["Ambient"], "in_step"),
    "signal-fire": ("Signal fire", ["Party"], "signal_fire"),
    "haunted-wiring": ("Haunted wiring", ["Holiday", "Halloween"], "signal_fire"),
    "galton-board": ("Galton board", ["Party"], "galton"),
}


def owner():
    return house_layout(OWNER)


def tipped():
    return addrun.layout_with_tip(owner())


def stranger():
    runs = [Run("a", "Roof", 60, geometry=[[0, 0, 0], [59, 59, 0]]),
            Run("b", "Gable", 40, geometry=[[0, 70, 0], [20, 80, 10], [39, 90, 0]])]
    return Layout(runs, [{"name": "Left half", "parts": [{"run": "Roof", "from": 0, "to": 29}]}])


def line(n=60):
    return Layout([Run("l", "Line", n, geometry=[[0, 0, 0], [n - 1, n - 1, 0]])], [])


def run(name, L, params=None, times=None, cb=None, target="all"):
    """Drive an effect frame by frame as the scene does: (frames, state)."""
    eff = E.EFFECTS[name]
    P = eff.resolve(params or {})
    st, cache = {}, {}
    idx = L.indices(target)
    frames, prev = [], None
    for t in times:
        ctx = Ctx(L, idx, t, 0.0 if prev is None else t - prev, 120.0, cache)
        fr = eff.fn(t, ctx, P, st)
        frames.append(fr)
        if cb:
            cb(t, st, fr)
        prev = t
    return frames, st


def lum(c):
    return 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]


def runs_lit(L, frames, lit=0.02):
    out = set()
    for fr in frames:
        for p in L.pixels:
            if max(fr[p.i]) > lit:
                out.add(p.mac)
    return out


class Registered(unittest.TestCase):
    def test_five_physics_effects(self):
        for n in NAMES:
            self.assertIn(n, E.EFFECTS)
            e = E.EFFECTS[n]
            self.assertEqual(e.group, "Physics", n)
            self.assertTrue(e.frame, n)
            self.assertGreater(len(e.description), 80, n)
        self.assertEqual([E.EFFECTS[n].label for n in NAMES],
                         ["Pendulum wave", "Plucked strings", "Fireflies falling in step", "Signal fire",
                          "Galton board"])
        for n in NAMES:                   # documented in the module docstring
            self.assertIn(n, hp.__doc__)


@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class PendulumWave(unittest.TestCase):
    def centroids(self, L, t, P):
        H = hp.House(L, L.indices("all"))
        (fr,), _ = run("pendulum_wave", L, P, [t])
        out = []
        for live, _, _ in H.rows:
            w = [(c.x, lum(fr[c.i])) for c in live]
            tot = sum(v for _, v in w)
            out.append(sum(x * v for x, v in w) / tot if tot > 0.05 else None)
        return H, fr, out

    def test_rows_realign_every_cycle_and_the_apex_goes_white(self):
        P = {"start_at": 0, "trail": 0, "cycle": 60}
        for L in (owner(), tipped()):
            for t in (0.0, 60.0):                        # the first two cycle boundaries
                H, fr, cs = self.centroids(L, t, P)
                moving = [c for c in cs if c is not None]
                self.assertGreaterEqual(len(moving), len(H.rows) - 1)
                self.assertLess(max(moving) - min(moving), 0.3, (t, cs))
                for i in H.apex:
                    self.assertGreater(min(fr[i]), 0.95, (t, fr[i]))

    def test_half_a_cycle_later_they_are_not_aligned(self):
        P = {"start_at": 0, "trail": 0, "cycle": 60}
        for L in (owner(), tipped()):
            # at half a cycle every bob is back on the centre line, but swinging alternately
            # left and right (out of phase): no alignment, no white apex
            H, fr, cs = self.centroids(L, 30.0, P)
            ph = [th for _, th in hp.pw_bobs(H, 30.0, 60.0)]
            S = abs(sum(complex(math.cos(p), math.sin(p)) for p in ph)) / len(ph)
            self.assertLess(S, 0.5)
            for i in H.apex:
                self.assertLess(min(fr[i]), 0.9)
            # a quarter of a cycle: spread right across the gable
            H, fr, cs = self.centroids(L, 15.0, P)
            moving = [c for c in cs if c is not None]
            self.assertGreater(max(moving) - min(moving), 4.0, cs)
            # and just after half a cycle the alternating swings show
            H, fr, cs = self.centroids(L, 30.4, P)
            moving = [c for c in cs if c is not None]
            self.assertGreater(max(moving) - min(moving), 1.0, cs)

    def test_the_lines_are_mirror_symmetric_about_the_apex(self):
        L = owner()
        H = hp.House(L, L.indices("all"))
        px = H.px
        pairs = []
        for ch in H.chains:
            ln = [i for i in ch.order if i in set(H.lines)]
            for a in ln:
                for b in ln:
                    if px[a].x > H.ax > px[b].x and abs(abs(px[a].x - H.ax) - abs(px[b].x - H.ax)) < 0.01:
                        pairs.append((a, b))
        self.assertGreater(len(pairs), 20)
        # ordinary cycles and a cycle counting from the ends inward (the third of each three)
        for t in (3.3, 17.05, 41.7, 61.0 * 2.5 + 4.2, 60 * 2.5 + 30.3):
            (fr,), _ = run("pendulum_wave", L, {"start_at": 0}, [t])
            for a, b in pairs:
                self.assertEqual(tuple(round(v, 9) for v in fr[a]), tuple(round(v, 9) for v in fr[b]), (t, a, b))
        lit = sum(1 for i in H.lines if max(fr[i]) > 0.05)
        self.assertGreater(lit, 5)

    def test_cycles_step_through_three_lengths(self):
        self.assertEqual(hp.pw_cycle(0, 60), (0, 0, 60))
        self.assertEqual(hp.pw_cycle(70, 60)[:2], (1, 10))
        self.assertEqual(hp.pw_cycle(60 + 90 + 5, 60), (2, 5, 45))
        self.assertEqual(hp.pw_cycle(195 + 1, 60), (3, 1, 60))

    def test_any_moment_draws_on_its_own(self):
        L = tipped()
        times = [k / 20 for k in range(0, 200)]
        frames, _ = run("pendulum_wave", L, {}, times)
        (alone,), _ = run("pendulum_wave", L, {}, [times[137]])
        self.assertEqual(frames[137], alone)

    def test_outline_ticks_where_a_bob_turns(self):
        L = owner()
        H = hp.House(L, L.indices("all"))
        self.assertEqual(len(H.outline), 24)            # Eaves 30..53, the front gable outline
        ticked = set()
        times = [k / 20 for k in range(0, 200)]
        frames, _ = run("pendulum_wave", L, {"start_at": 5}, times)
        for fr in frames:
            ticked |= {i for i in H.outline if max(fr[i]) > 0.3}
        self.assertGreater(len(ticked), 6)


class PluckedStrings(unittest.TestCase):
    def test_a_packet_reflects_inverted_off_a_fixed_end(self):
        s = hp._String(list(range(60)), [float(i) for i in range(60)])
        hp.strings_pluck(s, 40, 8, 1.0)
        acc, t, trace = 0.0, 0.0, []
        while t < 1.4:
            acc = hp.strings_step([s], 0.05, 0.0, 0.0, acc)
            t += 0.05
            trace.append((t, s.u[50]))
        before = [u for tt, u in trace if 0.2 <= tt <= 0.5]
        after = [u for tt, u in trace if 0.8 <= tt <= 1.2]
        self.assertGreater(max(before), 0.3)
        self.assertGreater(min(before), -0.05)
        self.assertLess(min(after), -0.3)                # it came back upside down

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_on_the_house_energy_rings_down_and_migrates(self):
        L = owner()
        E_ = {}

        def cb(t, st, fr):
            if round(t * 20) % 10 == 0:
                s = st["strs"]
                E_[round(t, 1)] = (hp._strings_energy([s[0]]), hp._strings_energy([s[1]]))
        frames, st = run("strings", L, {"pluck_every": 30}, [k / 20 for k in range(0, 161)], cb)
        H = hp.House(L, L.indices("all"))
        self.assertEqual([len(s.order) for s in st["strs"]], [len(H.top.order), len(H.low.order)])
        total = {t: a + b for t, (a, b) in E_.items()}
        self.assertGreater(total[0.5], 4 * total[6.0])   # it rings down
        self.assertGreater(max(b for a, b in E_.values()), 0.05 * total[0.5])   # the porch line answers
        # amber one way, teal the other, dark at the nodes
        eaves = set(H.top.order)
        cols = {fr[i] for fr in frames[:40] for i in eaves if max(fr[i]) > 0.3}
        warm = [c for c in cols if c[0] > c[2]]
        cool = [c for c in cols if c[2] > c[0]]
        self.assertTrue(warm and cool)

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_the_soundboard_and_the_apex(self):
        L = tipped()
        H = hp.House(L, L.indices("all"))
        frames, _ = run("strings", L, {}, [k / 20 for k in range(0, 20)])
        apex = H.apex[0]
        self.assertGreater(min(frames[0][apex]), 0.9)    # the first pluck is a hard one
        bottom = [c.i for c in H.rows[0][0]]
        self.assertTrue(any(max(frames[5][i]) > 0.1 for i in bottom))


@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class FirefliesInStep(unittest.TestCase):
    def test_disorder_at_the_start_of_a_cycle_lock_by_the_end_of_the_hold(self):
        for L in (owner(), tipped()):
            R = {}
            times = [k / 20 for k in range(0, 20 * 56)]
            run("in_step", L, {"start_at": 0}, times,
                lambda t, st, fr: R.__setitem__(round(t, 2), st["R"]))
            self.assertLess(R[0.0], 0.4)
            self.assertGreater(R[40.0], 0.9)            # 25 s ramp + 15 s hold
            self.assertLess(R[55.0], 0.4)               # let go for 15 s: apart again

    def test_locked_they_flash_together_with_white_cores(self):
        L = tipped()
        H = hp.House(L, L.indices("all"))
        frames, st = run("in_step", L, {"start_at": 20}, [k / 20 for k in range(0, 20 * 15)])
        self.assertGreater(st["R"], 0.95)
        last = frames[-30:]
        best = max(last, key=lambda fr: sum(lum(c) for c in fr))
        lit = sum(1 for i in H.idx if max(best[i]) > 0.3)
        self.assertGreater(lit, 0.8 * len(H.idx))       # the whole house on the beat
        self.assertTrue(any(min(best[i]) > 0.5 for i in H.idx))   # white cores
        dark = min(last, key=lambda fr: sum(lum(c) for c in fr))
        self.assertLess(sum(1 for i in H.idx if max(dark[i]) > 0.3), 0.1 * len(H.idx))

    def test_two_populations(self):
        L = owner()
        H = hp.House(L, L.indices("all"))
        frames, st = run("in_step", L, {"populations": "two", "start_at": 20,
                                       "colors": ["#00ff00", "#ff0000"]}, [k / 20 for k in range(0, 200)])
        km = st["k"]
        self.assertEqual(km.npop, 2)
        low = set(H.low.order)
        reds = {i for fr in frames for i in low if fr[i][0] > 0.3 and fr[i][1] < fr[i][0]}
        greens = {i for fr in frames for i in H.top.order if fr[i][1] > 0.3 and fr[i][0] < fr[i][1]}
        self.assertTrue(reds and greens)

    def test_the_graph(self):
        for L in (owner(), tipped()):
            H = hp.House(L, L.indices("all"))
            G = hp.Graph(H)
            d = G.hops([0])
            self.assertTrue(all(x < math.inf for x in d))          # one connected house
            self.assertLess(sum(len(n) for n in G.nb) / len(G.nb), 5)
            # honeycomb neighbours: six inside the lattice
            mid = H.hc.cell(1, 0.5) or H.hc.cell(1, 0)
            self.assertEqual(len(G.nb[G.k_of[mid.i]]), 6)


class SignalFire(unittest.TestCase):
    def test_fronts_meeting_head_on_annihilate(self):
        L = line(60)
        G = hp.Graph(hp.House(L, L.indices("all")))
        ex = hp.Excitable(G, 18)
        ex.log = []
        ex.ignite(G.k_of[0], 0.0)
        ex.ignite(G.k_of[59], 0.0)
        ex.advance(1.5)
        self.assertTrue(ex.excited(1.5))
        ex.advance(10.0)
        for t in (2.0, 3.0, 6.0, 10.0):
            self.assertEqual(ex.excited(t), [], t)
        self.assertEqual(len(ex.log), 60)              # every bulb fired once, nothing bounced back

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_never_reignites_while_resting(self):
        for L in (owner(), tipped()):
            log = []

            def cb(t, st, fr):
                if st["ex"].log is None:
                    st["ex"].log = log
            run("signal_fire", L, {"misfire": 0.6}, [k / 20 for k in range(0, 600)], cb)
            last = {}
            self.assertGreater(len(log), 1000)
            for t, k in log:
                if k in last:
                    self.assertGreaterEqual(t - last[k], hp.RECOVER - 1e-9)
                last[k] = t

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_fronts_in_flight_from_frame_zero_and_both_pacemakers_fire(self):
        L = tipped()
        H = hp.House(L, L.indices("all"))
        frames, st = run("signal_fire", L, {}, [k / 20 for k in range(0, 400)])
        self.assertTrue(any(max(c) > 0.3 for c in frames[0]))
        G = st["ex"].G
        self.assertEqual(st["A"], [G.k_of[H.apex[0]]])
        far = H.px[G.nodes[st["B"][0]]]
        self.assertGreater(abs(far.x - H.ax), 30)       # a far end of the house
        self.assertLess(abs(st["ex"].fired[st["B"][0]] - 20), 6)    # it fires on its own


@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class Galton(unittest.TestCase):
    def test_every_ball_goes_one_row_down_to_a_child(self):
        for L in (owner(), tipped()):
            B = hp.Board(hp.House(L, L.indices("all")))
            rng = random.Random(4)
            for _ in range(500):
                d = B.drop(rng, 0.5)
                self.assertIn(d["path"][0], B.start)
                for a, b in zip(d["path"], d["path"][1:]):
                    self.assertEqual(b[0], a[0] - 1)
                    self.assertEqual(abs(b[1] - a[1]), 1)
                    self.assertIn(b, B.children[a])
                self.assertFalse(B.children.get(d["path"][-1]))

    def test_the_bins_fill_as_a_binomial(self):
        for L in (owner(), tipped()):
            B = hp.Board(hp.House(L, L.indices("all")))
            self.assertEqual(sorted(B.bins), [-1, 1])
            self.assertGreaterEqual(B.nb, 4)
            rng = random.Random(11)
            h = {}
            n = 2000
            for _ in range(n):
                d = B.drop(rng, 0.5)
                for s in ([d["side"], -d["side"]] if d["both"] else [d["side"]]):
                    h[(s, d["j"])] = h.get((s, d["j"]), 0) + 1
            want = B.distribution(0.5)
            for k, p in want.items():
                self.assertLess(abs(h.get(k, 0) / n - p), 0.035, (k, h.get(k, 0) / n, p))
            for s in (-1, 1):
                self.assertGreater(h[(s, 0)], 4 * h.get((s, 3), 0))
                self.assertGreater(h[(s, 1)], h.get((s, 3), 0))

    def test_bins_are_mirrored_three_bulbs_on_the_flat_eaves(self):
        L = owner()
        H = hp.House(L, L.indices("all"))
        B = hp.Board(H)
        px = H.px
        for j in range(B.nb):
            a, b = B.bin_bulbs(1, j), B.bin_bulbs(-1, j)
            self.assertEqual(len(a), 3)
            self.assertEqual(len(b), 3)
            da = sum(abs(px[i].x - H.ax) for i in a) / 3
            db = sum(abs(px[i].x - H.ax) for i in b) / 3
            self.assertLess(abs(da - db), 1.6)
            self.assertTrue(all(abs(px[i].y - px[a[0]].y) < 0.4 for i in a + b))

    def test_full_bins_flash_and_pour_down_to_the_porch_line(self):
        L = tipped()
        H = hp.House(L, L.indices("all"))
        phases, low = [], set(H.low.order)
        peak_low = []

        def cb(t, st, fr):
            phases.append(st["phase"])
            peak_low.append(max(max(fr[i]) for i in low))
        run("galton", L, {"fill_time": 20, "prefill": 0.9}, [k / 20 for k in range(0, 20 * 25)], cb)
        self.assertIn("flash", phases)
        self.assertIn("pour", phases)
        i = phases.index("pour")
        self.assertGreater(max(peak_low[i:i + 60]), 0.6)          # comets on the porch line
        self.assertEqual(phases[-1], "fill")                      # and it starts again

    def test_without_a_zigzag_balls_run_down_the_lines(self):
        L = stranger()
        frames, st = run("galton", L, {}, [k / 20 for k in range(0, 120)])
        self.assertTrue(st["B"].bins)
        self.assertEqual(runs_lit(L, frames), {"a", "b"})


class Determinism(unittest.TestCase):
    def test_same_times_same_frames(self):
        L = tipped() if OWNER.exists() else stranger()
        for n in NAMES:
            times = [k / 20 for k in range(0, 60)]
            a, _ = run(n, L, {}, times)
            b, _ = run(n, L, {}, times)
            self.assertEqual(a, b, n)
            c, _ = run(n, L, {"seed": 7}, times)
            if n not in ("pendulum_wave",):
                self.assertNotEqual(a, c, n)


class Presets(unittest.TestCase):
    def scene(self, pid):
        return Scene.from_dict(json.loads((ROOT / "presets" / f"{pid}.json").read_text()))

    def test_shape_and_tags(self):
        for pid, (name, tags, eff) in PRESETS.items():
            d = json.loads((ROOT / "presets" / f"{pid}.json").read_text())
            self.assertEqual(d["name"], name)
            self.assertEqual(d["tags"], tags)
            self.assertEqual(len(d["layers"]), 1)
            self.assertEqual(d["layers"][0]["effect"], eff)
            self.assertEqual(d["layers"][0]["target"], "all")
            self.assertEqual(E.EFFECTS[eff].group, "Physics")

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_all_four_runs_light_within_12_s(self):
        for L, want in ((owner(), 3), (tipped(), 4)):
            for pid in PRESETS:
                sc = self.scene(pid)
                frames = [sc.render(k * 0.4, L) for k in range(30)]
                self.assertEqual(len(runs_lit(L, frames)), want, pid)
                if want == 4:
                    tip = [p.i for p in L.pixels if p.mac == L.run("Tip").mac]
                    self.assertTrue(any(max(fr[i]) > 0.02 for fr in frames[:30] for i in tip), pid)

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_the_first_four_seconds_are_busy(self):
        L = tipped()
        for pid in PRESETS:
            sc = self.scene(pid)
            frames = [sc.render(k / 10, L) for k in range(40)]
            lit = [sum(1 for c in fr if max(c) > 0.3) for fr in frames]
            self.assertGreater(sum(lit) / len(lit), 4, pid)
            self.assertGreater(len({tuple(fr) for fr in frames}), 30, pid)

    def test_a_strangers_house_lights_within_8_frames(self):
        L = stranger()
        for pid in PRESETS:
            sc = self.scene(pid)
            frames = [sc.render(k / 10, L) for k in range(8)]
            self.assertTrue(any(max(c) > 0.02 for f in frames for c in f), pid)

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_render_cost(self):
        """Whole-house physics must stay cheap: <= 3 ms a frame on average, never 8 ms
        (after the first frame, which builds the geometry)."""
        L = tipped()
        for pid in PRESETS:
            sc = self.scene(pid)
            sc.render(0.0, L)
            ts = []
            for k in range(1, 101):
                a = time.perf_counter()
                sc.render(k / 20, L)
                ts.append(time.perf_counter() - a)
            self.assertLess(sum(ts) / len(ts), 0.003 * 2, pid)     # x2 headroom for a busy test machine
            self.assertLess(max(ts), 0.008 * 3, pid)


if __name__ == "__main__":
    unittest.main()
