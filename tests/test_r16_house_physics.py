"""Round 16, physics on the house (goveelights/effects_ext/house_physics.py): a pendulum
wave on the gable's honeycomb rows, two coupled plucked strings (the eaves and the porch
line), Kuramoto fireflies falling in step, an excitable 'signal fire' medium and a Galton
board on the honeycomb. Tested on what they actually do on the owner's layout, with and
without the Tip, and on a stranger's house; plus the six presets."""
from __future__ import annotations

import copy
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

    def test_the_lines_build_up_to_the_realignment(self):
        L = tipped()
        H = hp.House(L, L.indices("all"))
        lines = [i for i in H.lines]

        def mean(ts):
            frames, _ = run("pendulum_wave", L, {"start_at": 0, "cycle": 60}, ts)
            return sum(lum(fr[i]) for fr in frames for i in lines) / (len(frames) * len(lines))
        mid = mean([20 + k / 20 for k in range(60)])             # a third of the way through
        late = mean([56 + k / 20 for k in range(60)])            # the last 4 s before it
        self.assertGreater(late, 1.2 * mid)
        self.assertGreater(mid, 0.03)                            # not dark between the climaxes

    def test_the_release_runs_porch_garage_garage_peak(self):
        L = tipped()
        H = hp.House(L, L.indices("all"))
        low = list(H.low.order)                  # Accent: porch corner first on the owner's house
        self.assertLess(abs(H.px[low[0]].x - H.ax), abs(H.px[low[-1]].x - H.ax))
        (early, late), _ = run("pendulum_wave", L, {"start_at": 0, "cycle": 60}, [60.35, 61.1])
        white = lambda fr, i: min(fr[i]) > 0.6
        self.assertTrue(any(white(early, i) for i in low[:12]))
        self.assertFalse(any(white(early, i) for i in low[-12:]))
        self.assertTrue(any(white(late, i) for i in low[-12:]))
        self.assertFalse(any(white(late, i) for i in low[:12]))

    def test_the_one_bulb_top_row_waits_for_the_realignment(self):
        L = tipped()
        H = hp.House(L, L.indices("all"))
        top = [c.i for c in H.rows[-1][0]]
        self.assertEqual(len(top), 1)
        frames, _ = run("pendulum_wave", L, {"start_at": 0, "cycle": 60}, [k / 4 for k in range(8, 220)])
        self.assertTrue(all(max(fr[top[0]]) < 0.05 for fr in frames))
        (at,), _ = run("pendulum_wave", L, {"start_at": 0, "cycle": 60}, [60.0])
        self.assertGreater(min(at[top[0]]), 0.95)

    def test_seed_turns_the_colours_round_the_rows(self):
        L = owner()
        H = hp.House(L, L.indices("all"))
        cols = ["#ff0000", "#00ff00", "#0000ff"]
        (a,), _ = run("pendulum_wave", L, {"colors": cols, "seed": 1, "start_at": 0}, [10.0])
        (b,), _ = run("pendulum_wave", L, {"colors": cols, "seed": 2, "start_at": 0}, [10.0])
        i = max(H.rows[0][0], key=lambda c: max(a[c.i])).i
        self.assertGreater(a[i][0], 0.5)                       # bottom row red with seed 1
        self.assertGreater(b[i][1], 0.5)                       # green with seed 2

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
    def test_a_packet_is_still_bright_after_it_reflects_on_the_house(self):
        L = owner()
        H = hp.House(L, L.indices("all"))
        eaves = H.top.order
        # one pluck (amber): teal on the eaves can only be a packet that came back off an end
        frames, st = run("strings", L, {"pluck_every": 30}, [k / 20 for k in range(0, 20 * 4)])
        teal = [max((max(fr[i]) for i in eaves if fr[i][2] > fr[i][0]), default=0.0) for fr in frames]
        first = next(k for k, v in enumerate(teal) if v > 0.5)
        self.assertLess(first / 20, 3.2)
        self.assertGreater(max(teal[first:first + 20]), 0.6)

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_the_preset_is_never_dark_from_the_street(self):
        L = tipped()
        sc = Scene.from_dict(json.loads((ROOT / "presets" / "plucked-strings.json").read_text()))
        dark = 0
        for k in range(20 * 60):
            fr = sc.render(k / 20, L)
            dark += not any(max(c) > 0.45 for c in fr)
        self.assertLess(dark, 20 * 60 * 0.05)

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_on_the_peak_alone_the_rows_are_the_strings(self):
        for L in (owner(), tipped()):
            for target in ("Peak", "Whole front gable"):
                frames, st = run("strings", L, {}, [k / 20 for k in range(0, 60)], target=target)
                self.assertTrue(st["strs"], target)
                self.assertTrue(any(max(c) > 0.3 for fr in frames for c in fr), target)

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_strong_beats_pluck_under_the_apex(self):
        L = owner()
        H = hp.House(L, L.indices("all"))
        eff = E.EFFECTS["strings"]
        P = eff.resolve({"pluck_every": 30})
        st, cache = {}, {}
        idx = L.indices("all")
        flashes, peak = 0, 0.0
        prev_on = False
        for k in range(20 * 8):
            t = k / 20
            age = t % 0.5                                   # 120 bpm
            audio = {"presence": 1.0, "beat_age": age, "phase": age / 0.5, "level": 0.8, "bass": 0.9,
                     "bpm": 120.0}
            ctx = Ctx(L, idx, t, 0.0 if k == 0 else 0.05, 120.0, cache, audio=audio)
            fr = eff.fn(t, ctx, P, st)
            on = min(fr[H.apex[0]]) > 0.9
            flashes += on and not prev_on
            prev_on = on
            peak = max(peak, max(abs(u) for s in st["strs"] for u in s.u))
        self.assertGreaterEqual(flashes, 12)                    # about one a beat over 8 s
        self.assertLess(peak, 4.0)                              # and it stays bounded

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

    def test_waves_of_agreement_before_the_whole_house_locks(self):
        L = owner()
        rec = {}

        def cb(t, st, fr):
            km = st["k"]
            top = km.G.top
            loc = sum(math.cos(km.phi[b] - km.phi[a]) for a, b in zip(top, top[1:])) / (len(top) - 1)
            rec[round(t, 2)] = (loc, km.R[0])
        run("in_step", L, {"start_at": 0}, [k / 20 for k in range(0, 20 * 13)], cb)
        loc, R = rec[12.0]
        self.assertGreater(loc, 0.7)                 # neighbours along the eaves agree ...
        self.assertLess(R, 0.5)                      # ... while the house as a whole does not yet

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
        self.assertEqual(st["A"], [G.k_of[i] for i in H.apex])
        far = H.px[G.nodes[st["B"][0]]]
        self.assertGreater(abs(far.x - H.ax), 30)       # a far end of the house
        self.assertLess(abs(st["ex"].fired[st["B"][0]] - 20), 6)    # it fires on its own


    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_every_apex_cell_is_a_pacemaker(self):
        L = owner()                                     # without the Tip the apex is two cells
        H = hp.House(L, L.indices("all"))
        self.assertEqual(len(H.apex), 2)
        _, st = run("signal_fire", L, {}, [0.0, 0.05])
        self.assertEqual(len(st["A"]), 2)

    def test_the_beat_quickens_through_a_build_up(self):
        self.assertEqual(hp.sf_squeeze(0.0, 40, 2.6), 1.0)
        self.assertAlmostEqual(2.6 * hp.sf_squeeze(39.999, 40, 2.6), hp.SF_FASTEST, places=3)
        self.assertEqual(hp.sf_squeeze(17.0, 0, 2.6), 1.0)       # build 0: an even beat
        beats, _ = hp.sf_beats(0.0, 40.0, 0.0, 2.6, lambda t: hp.sf_squeeze(t, 40, 2.6))
        gaps = [b - a for a, b in zip(beats, beats[1:])]
        self.assertGreater(gaps[0], 2.3)
        self.assertLess(gaps[-1], 1.35)
        # the far end ends up beating faster than the apex, but never faster than a bulb rests
        far = 3.1 * hp.sf_squeeze(30.0, 40, 3.1, hp.SF_FASTEST_FAR, 1.0)
        self.assertLess(far, 2.6 * hp.sf_squeeze(30.0, 40, 2.6))
        self.assertGreater(hp.SF_FASTEST_FAR, hp.RECOVER)

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_the_whole_house_flashes_at_the_top_of_the_build(self):
        L = tipped()
        frames, st = run("signal_fire", L, {"build": 40}, [k / 20 for k in range(0, 20 * 30)])
        idx = L.indices("all")
        white = [sum(1 for i in idx if min(fr[i]) > 0.6) / len(idx) for fr in frames]
        k = next(k for k, v in enumerate(white) if v > 0.95)
        self.assertAlmostEqual(k / 20, 28.0, delta=0.06)     # 70% of the first build-up
        self.assertLess(max(white[:k]), 0.5)
        self.assertLess(white[k + 20], 0.05)                   # then dark: everything rests

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_time_jumps_cost_little_and_never_go_wrong(self):
        L = tipped()
        eff = E.EFFECTS["signal_fire"]
        P = eff.resolve({})
        st, cache = {}, {}
        idx = L.indices("all")
        prev = None
        for t in [k / 20 for k in range(100)] + [4.7, 4.75, 600.0, 600.05, 3600.0, 3600.05, 3600.1]:
            ctx = Ctx(L, idx, t, 0.0 if prev is None else t - prev, 120.0, cache)
            a = time.perf_counter()
            fr = eff.fn(t, ctx, P, st)
            took = time.perf_counter() - a
            if t >= 600:
                self.assertLess(took, 0.03, t)          # replays at most a few seconds
                self.assertEqual(st["sim"], t)
            self.assertEqual(len(fr), L.n)
            prev = t
        self.assertTrue(any(max(c) > 0.3 for c in fr))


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

    def test_the_bins_fill_as_a_bell_curve_across_the_whole_roofline(self):
        for L in (owner(), tipped()):
            B = hp.Board(hp.House(L, L.indices("all")))
            self.assertEqual(sorted(B.bins), [-1, 1])
            self.assertEqual(B.nb, hp.MAX_BINS)
            rng = random.Random(11)
            h = {}
            n = 4000
            for _ in range(n):
                d = B.drop(rng, 0.5)
                h[(d["side"], d["j"])] = h.get((d["side"], d["j"]), 0) + 1
            want = B.distribution(0.5)
            self.assertAlmostEqual(sum(want.values()), 1.0, places=9)
            for k, p in want.items():
                self.assertLess(abs(h.get(k, 0) / n - p), 0.02, (k, h.get(k, 0) / n, p))
            for s in (-1, 1):
                share = [want[(s, j)] for j in range(B.nb)]
                self.assertEqual(share, sorted(share, reverse=True))       # peaks at the gable
                self.assertGreater(share[0], 0.1)
                # 3 standard deviations reach the last bins: every one gets balls
                self.assertGreater(share[B.nb - 2], 0.002)
                self.assertGreater(sum(share[B.nb // 2:]), 0.04)

    def test_bins_are_mirrored_and_reach_the_ends_of_the_house(self):
        L = owner()
        H = hp.House(L, L.indices("all"))
        B = hp.Board(H)
        px = H.px
        outline = set(H.outline)
        for s in (-1, 1):
            first = B.bin_bulbs(s, 0)
            self.assertFalse(set(first) & outline)                       # beside the gable feet
            self.assertTrue(all(abs(px[i].y - px[first[0]].y) < 0.4 for i in first))
            for j in range(B.nb):
                self.assertEqual(len(B.bin_bulbs(s, j)), 3)
        # bin j is the same number of bulbs out from the gable on both sides
        self.assertEqual([len(B.bins[s]) >= 3 * B.nb for s in (-1, 1)], [True, True])
        north = B.bin_bulbs(1, B.nb - 1)
        self.assertLess(min(abs(px[i].x - px[H.top.order[0]].x) for i in north), 2.5)   # the north end

    def test_the_porch_line_builds_up_before_the_pour(self):
        L = tipped()
        H = hp.House(L, L.indices("all"))
        porch = H.low.order[:20]
        level = []

        def cb(t, st, fr):
            if st["phase"] == "fill":
                level.append(sum(max(fr[i]) for i in porch) / len(porch))
        run("galton", L, {"fill_time": 20, "prefill": 0.0}, [k / 20 for k in range(0, 20 * 18)], cb)
        self.assertLess(level[0], 0.4)
        self.assertGreater(max(level), 0.6)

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
        halves = hp._outline_halves(H)
        self.assertEqual(len(halves), 2)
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
            self.assertNotEqual(a, c, n)

    def test_a_copy_of_the_memory_is_quick_and_shares_the_house(self):
        """Scene.adopt_state(copy=True) deep-copies each layer's memory during an edit
        crossfade: the house, its graph and the board are shared, not copied."""
        L = tipped() if OWNER.exists() else stranger()
        for n in NAMES:
            _, st = run(n, L, {}, [k / 20 for k in range(0, 40)])
            a = time.perf_counter()
            st2 = copy.deepcopy(st)
            took = time.perf_counter() - a
            self.assertLess(took, 0.006, n)
            for k in ("k", "ex"):
                if k in st:
                    self.assertIs(st2[k].G, st[k].G)
            if isinstance(st.get("B"), hp.Board):
                self.assertIs(st2["B"], st["B"])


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
            ts.sort()
            self.assertLess(sum(ts) / len(ts), 0.003, pid)
            self.assertLess(ts[-2], 0.008, pid)     # one stray slow frame allowed (the machine, not the effect)


if __name__ == "__main__":
    unittest.main()
