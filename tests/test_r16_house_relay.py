"""Round 16, "house-relay": the house as one instrument (fuse, peal, pour). The owner, Dec
2026: no pictures on a screen with the resolution of moldy bread; dynamic, coordinated,
brilliant shows instead. These test what each effect actually does on the owner's house
(with and without the Tip) and that it plays on a stranger's."""
from __future__ import annotations

import datetime as _dt
import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from goveelights import addrun  # noqa: E402
from goveelights.effects import EFFECTS  # noqa: E402
from goveelights.effects_ext import hexcanvas as hx  # noqa: E402
from goveelights.effects_ext import house_relay as hr  # noqa: E402
from goveelights.fx import Ctx  # noqa: E402
from goveelights.layout import Layout, Run  # noqa: E402
from goveelights.scene import Scene  # noqa: E402

from preview import house_layout  # noqa: E402

OWNER = ROOT / "layouts" / "house.json"
PRESETS = ["lit-fuse", "fuse-on-warm-white", "peal-of-bells", "poured-colour", "poured-christmas"]
LIT = 0.02


def owner():
    return house_layout(OWNER)


def tipped():
    return addrun.layout_with_tip(owner())


def stranger():
    """tests/test_r8_opensource.py's stranger: a flat roof and a gable, no zigzag."""
    runs = [Run("a", "Roof", 60, geometry=[[0, 0, 0], [59, 59, 0]]),
            Run("b", "Gable", 40, geometry=[[0, 70, 0], [20, 80, 10], [39, 90, 0]])]
    return Layout(runs, [{"name": "Left half", "parts": [{"run": "Roof", "from": 0, "to": 29}]}])


def preset(pid):
    return json.loads((ROOT / "presets" / f"{pid}.json").read_text(encoding="utf-8"))


def scene(effect, **params):
    return Scene.from_dict({"layers": [{"effect": effect, "params": params, "target": "all"}]})


def run_of(L, name):
    return [p.i for p in L.run(name).pixels]


def with_dead(L, dead: dict):
    runs = addrun.copy_runs(L)
    for r in runs:
        r.dead = set(dead.get(r.name, ()))
    return Layout(runs, L.zone_specs, L.aliases)


def street(c):
    """What the street sees of a linear value: the house's gamma 2.8."""
    return max(c) ** 2.8


def call(name, L, t, target="all", st=None, cache=None, dt=0.05, **params):
    """One frame straight from the effect (state and cache passed in, as the scene does)."""
    P = EFFECTS[name].resolve(params)
    P.update({k: v for k, v in params.items() if k.startswith("_")})
    ctx = Ctx(L, L.indices(target), t, dt, 120.0, {} if cache is None else cache)
    return EFFECTS[name].fn(t, ctx, P, {} if st is None else st)


class Registered(unittest.TestCase):
    def test_three_effects_in_across_the_house(self):
        for name, label in (("fuse", "Lit fuse (whole house)"), ("peal", "Peal of bells"),
                            ("pour", "Poured colour")):
            self.assertIn(name, EFFECTS)
            self.assertEqual(EFFECTS[name].group, "Across the house (2D)")
            self.assertEqual(EFFECTS[name].label, label)
            self.assertTrue(EFFECTS[name].frame)
            self.assertTrue(EFFECTS[name].description)
            self.assertIn(name, hr.__doc__)

    def test_presets_shape(self):
        for pid in PRESETS:
            d = preset(pid)
            self.assertTrue(d["name"] and d["tags"])
            self.assertLessEqual(len(d["layers"]), 2)
            self.assertIn(d["layers"][-1]["effect"], ("fuse", "peal", "pour"))
            self.assertEqual(d["layers"][-1]["target"], "all")


# ====================================================================== fuse
@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class FuseRoute(unittest.TestCase):
    def timetable(self, L, n=0, **params):
        idx = L.indices("all")
        P = EFFECTS["fuse"].resolve(params)
        plan = hr._fuse_plan(L, idx)
        return plan, hr._fuse_cycle(plan, P, n)

    def check_route(self, L):
        plan, cyc = self.timetable(L)
        T = cyc["T"]
        px = L.pixels
        acc = run_of(L, "Accent")
        first = min(T, key=lambda i: T[i])
        # starts on the Accent at its north end (the porch corner; north = larger x)
        self.assertIn(first, acc)
        self.assertEqual(px[first].local, 0)
        self.assertEqual(px[first].x, max(px[i].x for i in acc))
        runs = ["Accent", "Eaves", "Peak"] + (["Tip"] if any(r.name == "Tip" for r in L.runs) else [])
        firsts = [min(T[i] for i in run_of(L, r)) for r in runs]
        lasts = [max(T[i] for i in run_of(L, r)) for r in runs]
        self.assertEqual(firsts, sorted(firsts), runs)
        # each run is reached after the one before it has started burning; the Peak after
        # the whole Accent, the Tip after the whole Peak's bottom
        self.assertGreater(firsts[2], lasts[0])
        # ends on the apex cell
        hc = hx.true(L, L.indices("all"))
        apex = {c.i for c in hc.apex_cells}
        self.assertEqual({i for i in T if T[i] == max(T.values())}, apex)
        self.assertEqual(cyc["t_apex"], max(T.values()))
        # the eaves: entered at the south end, both gable slopes climb together and meet
        eav = run_of(L, "Eaves")
        self.assertLess(T[eav[-1]], T[eav[60]])
        self.assertAlmostEqual(T[eav[30]], T[eav[53]], places=6)       # both feet together
        self.assertAlmostEqual(T[eav[42]], max(T[eav[41]], T[eav[42]]), places=6)
        self.assertLess(abs(T[eav[41]] - T[eav[42]]), 0.1)               # meet at the apex
        self.assertGreater(T[eav[0]], T[eav[30]])                        # the North wall: an echo
        return plan, cyc

    def test_route_on_the_owners_house(self):
        plan, cyc = self.check_route(owner())
        self.assertEqual(len(plan["rows"]), 6)
        self.assertEqual(len(plan["apex_cells"]), 2)

    def test_route_with_the_tip(self):
        L = tipped()
        plan, cyc = self.check_route(L)
        tip = run_of(L, "Tip")
        self.assertEqual(plan["apex_cells"], [i for i in tip if L.pixels[i].local == 11])
        self.assertGreater(min(cyc["T"][i] for i in tip), max(cyc["T"][i] for i in run_of(L, "Peak")) - 0.4)

    def test_zigzag_fills_by_rows(self):
        for L in (owner(), tipped()):
            plan, cyc = self.timetable(L)
            T = cyc["T"]
            hc = hx.true(L, L.indices("all"))
            apex = {c.key for c in hc.apex_cells}
            rows = [[c.i for c in rw.cells if c.i is not None and c.key not in apex] for rw in hc.rows]
            rows = [r for r in rows if r]
            for r in range(len(rows) - 2):
                full = max(T[i] for i in rows[r])
                self.assertGreater(min(T[i] for i in rows[r + 2]), full, r)
                # each row catches from both ends inward
                ends = [rows[r][0], rows[r][-1]]
                self.assertEqual(min(T[i] for i in rows[r]), min(T[i] for i in ends))
            # and in the rendered frames: when row r is fully alight, row r+2 is still dark
            sc = scene("fuse", start_at="the start", ember=0.0)
            full = max(T[i] for i in rows[1])
            frames = [sc.render(k / 20, L) for k in range(int(full * 20) + 2)]
            f = frames[-1]
            self.assertTrue(all(max(f[i]) > 0.3 for i in rows[1]))
            self.assertLessEqual(sum(1 for i in rows[3] if max(f[i]) > LIT), 2)   # a stray spark at most

    def test_finale_flash_after_the_apex_alone(self):
        for L in (owner(), tipped()):
            sc = scene("fuse", start_at="the finale")
            frames = [sc.render(k / 20, L) for k in range(120)]
            n = L.n
            white = [k for k, f in enumerate(frames) if sum(1 for c in f if min(c) >= 0.999) >= 0.95 * n]
            self.assertTrue(white)
            k = white[0]
            self.assertEqual(len([w for w in white if w < k + 10]), 3)           # 150 ms of white
            plan = hr._fuse_plan(L, L.indices("all"))
            apex = set(plan["apex_cells"])
            before = frames[k - 1]
            self.assertTrue(all(max(before[i]) < LIT for i in range(n) if i not in apex))
            self.assertTrue(all(max(before[i]) > 0.5 for i in apex))
            self.assertTrue(all(max(c) < LIT for c in frames[k + 3]))             # then black
            after = frames[k + 6]                                                 # the colour falls
            self.assertTrue(sum(1 for c in after if max(c) > 0.9) > 0.9 * n)

    def test_release_falls_from_the_roof_to_the_porch(self):
        L = owner()
        plan = hr._fuse_plan(L, L.indices("all"))
        acc, pk = run_of(L, "Accent"), run_of(L, "Peak")
        self.assertGreater(min(plan["off"][i] for i in acc), max(plan["off"][i] for i in pk[90:]))
        self.assertEqual(plan["tau"][acc[0]], 1.6)
        self.assertEqual(plan["tau"][pk[0]], 0.6)
        self.assertEqual(plan["tau"][0], 1.0)

    def test_double_fuse_meets_at_the_gable(self):
        L = owner()
        _, cyc = self.timetable(L, n=3, double_every=4)
        _, plain = self.timetable(L, n=2, double_every=4)
        self.assertTrue(cyc["double"])
        self.assertFalse(plain["double"])
        T = cyc["T"]
        eav = run_of(L, "Eaves")
        self.assertLess(T[eav[0]], T[eav[30]])                 # from the north end, toward the gable
        self.assertAlmostEqual(T[eav[30]], T[eav[53]], places=6)
        self.assertGreater(plain["T"][eav[0]], plain["T"][eav[30]])

    def test_stalls_are_seeded_and_never_on_the_outline(self):
        L = owner()
        plan = hr._fuse_plan(L, L.indices("all"))
        P = EFFECTS["fuse"].resolve({})
        seen = 0
        for n in range(30):
            a, b = hr._fuse_cycle(plan, P, n), hr._fuse_cycle(plan, P, n)
            self.assertEqual(a["T"], b["T"])
            if a["stall"]:
                seen += 1
                s0, s1 = a["stall"]
                self.assertTrue(0.25 - 1e-6 <= s1 - s0 <= 1.2 + 1e-6)
                outline = [a["T"][i] for i in range(30, 54)]
                self.assertTrue(s1 <= min(outline) or s0 >= max(outline))
        self.assertTrue(0 < seen < 30)

    def test_cycle_length(self):
        L = tipped()
        idx = L.indices("all")
        plan = hr._fuse_plan(L, idx)
        P = EFFECTS["fuse"].resolve(preset("lit-fuse")["layers"][-1]["params"])
        period, _ = hr._fuse_period(plan, P, hr._fuse_cycle(plan, P, 0))
        self.assertTrue(12 <= period <= 16, period)
        P = EFFECTS["fuse"].resolve(preset("fuse-on-warm-white")["layers"][-1]["params"])
        period, _ = hr._fuse_period(plan, P, hr._fuse_cycle(plan, P, 0))
        self.assertTrue(70 <= period <= 80, period)

    def test_warm_white_goes_truly_dark_for_the_beat(self):
        """Fuse over warm white: the warm white is the fuse's own background, so the beat
        before the flash is black, and the release settles back to warm white."""
        L = owner()
        d = preset("fuse-on-warm-white")
        self.assertEqual(len(d["layers"]), 1)
        params = dict(d["layers"][0]["params"], start_at="the finale")
        sc = scene("fuse", **params)
        frames = [sc.render(k / 20, L) for k in range(200)]
        k = next(k for k, f in enumerate(frames) if sum(1 for c in f if min(c) >= 0.999) >= 0.95 * L.n)
        apex = set(hr._fuse_plan(L, L.indices("all"))["apex_cells"])
        self.assertTrue(all(max(frames[k - 1][i]) < LIT for i in range(L.n) if i not in apex))
        self.assertTrue(all(max(c) < LIT for c in frames[k + 3]))
        warm = EFFECTS["fuse"].resolve(params)["colors"][0]
        settled = frames[-1]
        for c in settled:
            self.assertAlmostEqual(c[0], warm[0] * params["ember"], places=6)

    def test_a_stall_makes_up_its_time(self):
        L = tipped()
        plan = hr._fuse_plan(L, L.indices("all"))
        P = EFFECTS["fuse"].resolve({})
        cycles = [hr._fuse_cycle(plan, P, n) for n in range(12)]
        self.assertTrue(any(c["stall"] for c in cycles) and not all(c["stall"] for c in cycles))
        for c in cycles:
            self.assertAlmostEqual(c["t_apex"], cycles[0]["t_apex"], places=6)
        acc = run_of(L, "Accent")
        for c in cycles:                                   # each stretch still ends on time
            self.assertAlmostEqual(c["T"][acc[-1]], cycles[0]["T"][acc[-1]], places=6)

    def test_the_background_shows_all_cycle(self):
        """Lit fuse on the owner's house, as the street sees it (gamma 2.8): apart from the
        finale's beat of darkness, most bulbs always show some colour."""
        L = tipped()
        sc = Scene.from_dict(preset("lit-fuse"))
        plan = hr._fuse_plan(L, L.indices("all"))
        P = EFFECTS["fuse"].resolve(preset("lit-fuse")["layers"][-1]["params"])
        period, F = hr._fuse_period(plan, P, hr._fuse_cycle(plan, P, 0))
        dark = 0
        for k in range(0, int(2 * period * 20)):
            f = sc.render(k / 20, L)
            lit = sum(1 for c in f if street(c) > 0.02) / L.n
            if lit < 0.6:
                dark += 1
        self.assertLessEqual(dark / 20, 2 * (hr.SUSPENSE + hr.FLASH + hr.GAP) + 0.2)

    def test_clock_finale_flashes_on_the_minute(self):
        L = owner()
        target = time.mktime(_dt.datetime(2026, 12, 31, 23, 59).timetuple()) + 60   # local midnight
        for dt, white in ((0.05, True), (-0.2, False)):
            sc = scene("fuse", clock_finale=True, finale_at="00:00")
            with mock.patch.object(hr, "_now", return_value=target + dt):
                f = sc.render(3.0, L)
            n_white = sum(1 for c in f if min(c) >= 0.999)
            if white:
                self.assertGreater(n_white, 0.95 * L.n)
            else:
                self.assertLess(sum(1 for c in f if max(c) > LIT), 5)        # the apex alone
        sc = scene("fuse")
        with mock.patch.object(hr, "_now", side_effect=AssertionError("wall clock read")):
            sc.render(1.0, L)                                                # off by default


@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class FuseEdits(unittest.TestCase):
    def test_a_new_target_gets_a_new_route(self):
        L = tipped()
        st, cache = {}, {}
        for k in range(100):
            call("fuse", L, k / 20, st=st, cache=cache, start_at="the start")
        for k in range(100, 160):                              # the editor moves it to the Accent
            got = call("fuse", L, k / 20, target="Accent", st=st, cache=cache, start_at="the start")
            want = call("fuse", L, k / 20, target="Accent", start_at="the start")
            self.assertEqual(got, want, k)

    def test_a_new_colour_shows_at_once(self):
        L = owner()
        st, cache = {}, {}
        t = 3.0                                                # burning: the trail fades to the colour
        call("fuse", L, t, st=st, cache=cache, colors=["#ff0000"], start_at="the start")
        got = call("fuse", L, t + 0.05, st=st, cache=cache, colors=["#0000ff"], start_at="the start")
        want = call("fuse", L, t + 0.05, colors=["#0000ff"], start_at="the start")
        self.assertEqual(got, want)

    def test_dead_bulbs_at_the_apex_still_climb(self):
        """Eaves 40-43 dead split the gable outline at its apex: the far slope still climbs
        bulb by bulb at climbing speed and meets the main head at the apex."""
        L = with_dead(owner(), {"Eaves": {40, 41, 42, 43}})
        plan = hr._fuse_plan(L, L.indices("all"))
        cyc = hr._fuse_cycle(plan, EFFECTS["fuse"].resolve({}), 0)
        b, s = plan["fork"]
        ts = [cyc["T"][i] for i in b]
        self.assertEqual(ts, sorted(ts))
        self.assertGreater(ts[-1] - ts[0], 0.8 * s[-1] / hr.CLIMB)
        self.assertGreater(len(set(round(v, 4) for v in ts)), len(b) - 1)


class FollowsTravel(unittest.TestCase):
    """Every effect places itself by travel (speed integrated by the engine), so a speed
    edit or an LFO on speed moves on smoothly instead of jumping."""

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_the_frame_depends_on_travel_not_time(self):
        L = tipped()
        for name in ("fuse", "peal", "pour"):
            for tr in (2.0, 9.35, 31.7):
                a = call(name, L, tr, speed=1.0, _travel=tr)
                b = call(name, L, tr / 2.5, speed=2.5, _travel=tr)
                self.assertEqual(a, b, (name, tr))

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_a_speed_edit_does_not_jump(self):
        L = owner()
        for name in ("fuse", "peal", "pour"):
            a = Scene.from_dict({"layers": [{"effect": name, "target": "all"}]})
            for k in range(200):
                last = a.render(k / 20, L)
            b = Scene.from_dict({"layers": [{"effect": name, "target": "all", "params": {"speed": 2.0}}]})
            b.adopt_state(a)
            nxt = b.render(200 / 20, L)
            moved = sum(1 for p, q in zip(last, nxt) if max(abs(x - y) for x, y in zip(p, q)) > 0.25)
            self.assertLess(moved, 0.2 * L.n, name)


# ====================================================================== peal
class PlainBob(unittest.TestCase):
    def test_callings_are_true_and_come_round(self):
        for (n, touch), calling in hr.CALLINGS.items():
            rows = hr.plain_bob(n, calling)
            self.assertEqual(rows[-1], tuple(range(n)), (n, touch))
            self.assertEqual(len(rows), 2 * n * len(calling))
            for r in rows:
                self.assertEqual(sorted(r), list(range(n)))
            self.assertEqual(len(set(rows)), len(rows), (n, touch))           # no row twice
            for a, b in zip([tuple(range(n))] + rows, rows):                 # each change: swaps of neighbours
                moved = [k for k in range(n) if a[k] != b[k]]
                self.assertTrue(moved)
                self.assertTrue(all(b[k] == a[k + 1] and b[k + 1] == a[k] for k in moved[::2]))
        self.assertEqual(len(hr.plain_bob(6, hr.CALLINGS[(6, hr.TOUCHES[1])])), 720)   # the extent
        self.assertEqual(hr.TOUCHES, ["Short", "Long"])                     # plain names, no jargon
        self.assertEqual(len(hr.plain_bob(6, hr.CALLINGS[(6, hr.TOUCHES[0])])), 120)

    def test_plain_course_is_the_method(self):
        rows = hr.plain_bob(6, "PPPPP")
        self.assertEqual(rows[-1], tuple(range(6)))
        self.assertEqual(len(set(rows)), 60)
        self.assertEqual(rows[0], (1, 0, 3, 2, 5, 4))                         # x
        self.assertEqual(rows[1], (1, 3, 0, 5, 2, 4))                         # 16
        self.assertEqual(rows[11][0], 0)                                      # the treble leads at the lead end
        self.assertEqual(sum(1 for r in rows if r[0] == 0), 10)               # leads twice a lead


@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class PealBells(unittest.TestCase):
    def test_bells_follow_the_houses_height(self):
        for L in (owner(), tipped()):
            idx = L.indices("all")
            for nb in (6, 8):
                groups = hr._bells_of(L, idx, nb)
                self.assertEqual(len(groups), nb)
                self.assertEqual(sorted(i for g in groups for i in g), sorted(idx))  # every bulb, once
            g6 = hr._bells_of(L, idx, 6)
            px = L.pixels
            if any(r.name == "Tip" for r in L.runs):
                self.assertEqual(sorted(g6[0]), sorted(run_of(L, "Tip")))
            self.assertEqual(sorted(g6[5]), sorted(i for i in run_of(L, "Accent") if i not in g6[4]))
            self.assertTrue(set(L.indices("Garage peak")) - set(g6[4]) <= {242, 243, 258, 259})
            means = [sum(px[i].y for i in g) / len(g) for g in g6]
            self.assertTrue(means[0] > means[1] > means[2] > means[5])
            self.assertTrue(set(range(0, 30)) <= set(g6[3]))               # the North wall: bell 4

    def test_rounds_cascade_from_the_apex_to_the_porch(self):
        L = tipped()
        groups = hr._bells_of(L, L.indices("all"), 6)
        sc = scene("peal")
        frames = [sc.render(k / 100, L) for k in range(260)]
        firsts = []
        for g in groups:
            k = next(k for k, f in enumerate(frames) if min(f[i][0] for i in g) > 0.9)
            firsts.append(k)
        self.assertEqual(firsts, sorted(firsts))
        self.assertEqual(firsts[0], 0)
        self.assertAlmostEqual(firsts[1] - firsts[0], 40, delta=1)          # a strike every 0.4 s

    def test_firing_and_darkness_then_again(self):
        L = owner()
        P = EFFECTS["peal"].resolve({})
        rows = hr._peal_plan(P, 6)["rows"]
        fire0 = hr._row_start(len(rows), 6) * 0.4 + 0.4
        f = scene("peal").render(fire0 + 0.01, L)
        self.assertTrue(all(min(c) > 0.99 for c in f))                      # all together, white first
        f = scene("peal").render(fire0 + 0.3, L)
        self.assertTrue(all(max(c) > 0.3 for c in f))                       # then gold
        for dt in (0.61, 1.21):                                             # three times
            self.assertTrue(all(min(c) > 0.99 for c in scene("peal").render(fire0 + dt, L)))
        for dt in (2.5, 3.5, 5.3):
            f = scene("peal").render(fire0 + dt, L)
            self.assertTrue(all(max(c) == 0 for c in f))                    # three seconds dark
        a = scene("peal").render(fire0 + 5.4 + 0.21, L)                     # and round again
        b = scene("peal").render(0.21, L)
        self.assertEqual([tuple(round(v, 6) for v in c) for c in a], [tuple(round(v, 6) for v in c) for c in b])

    def test_scrubs(self):
        L = owner()
        a = scene("peal", touch="Long")
        seq = [a.render(100 + k / 20, L) for k in range(40)]
        for k in (0, 13, 39):
            self.assertEqual(scene("peal", touch="Long").render(100 + k / 20, L), seq[k])

    def test_every_strike_shows_white_at_any_frame_rate(self):
        """The first frame after a strike shows it white-ish however the frames fall, down
        to the governor's 12 fps; the treble rings long enough to see."""
        L = tipped()
        groups = hr._bells_of(L, L.indices("all"), 6)
        P = preset("peal-of-bells")["layers"][-1]["params"]
        for b in range(6):                                  # rounds: bell b strikes at 0.4 b
            for late in (0.0, 0.03, 0.05, 1 / 12 - 1e-3):
                f = call("peal", L, 0.4 * b + late, **P)
                self.assertTrue(all(min(f[i]) > 0.4 for i in groups[b]), (b, late))
        f = call("peal", L, 0.2, **P)                       # the treble 0.2 s on, after gamma
        self.assertGreater(min(street(f[i]) for i in groups[0]), 0.15)
        f = call("peal", L, 5.0, **P)                       # the glow between strikes shows
        self.assertTrue(all(street(f[i]) > 0.04 for g in groups for i in g))

    def test_lead_ends_shimmer_down_the_house(self):
        L = owner()
        groups = hr._bells_of(L, L.indices("all"), 6)
        P = EFFECTS["peal"].resolve({})
        plan = hr._peal_plan(P, 6)
        self.assertEqual(plan["lead_ends"][:2], [4 + 11, 4 + 23])
        self.assertEqual(plan["rows"][plan["lead_ends"][0]][0], 0)        # the treble leads there
        t0 = hr._row_start(plan["lead_ends"][0], 6) * 0.4
        quiet = call("peal", L, t0 - 0.01, glow=0.0)
        shim = call("peal", L, t0 + 0.05, glow=0.0)
        top = sum(1 for i in groups[0] if min(shim[i]) > 0.3 and min(quiet[i]) < 0.3)
        low = sum(1 for i in groups[5] if min(shim[i]) > 0.3 and min(quiet[i]) < 0.3)
        self.assertGreater(top, 0)
        self.assertEqual(low, 0)                                         # not down there yet
        later = call("peal", L, t0 + 0.05 + 5 * hr.SHIMMER_STEP, glow=0.0)
        self.assertGreater(sum(1 for i in groups[5] if min(later[i]) > 0.3), 0)


# ====================================================================== pour
@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class Pour(unittest.TestCase):
    def test_flow_from_the_apex_down(self):
        for L in (owner(), tipped()):
            plan = hr._pour_plan(L, L.indices("all"))
            D = plan["D"]
            hc = hx.true(L, L.indices("all"))
            for c in hc.apex_cells:
                self.assertEqual(D[c.i], 0.0)
            self.assertEqual(D[42], 0.0)                                    # the gable outline's apex
            for r in range(len(hc.rows) - 1):                               # top rows first
                lo = [D[c.i] for c in hc.rows[r].cells if c.i is not None]
                hi = [D[c.i] for c in hc.rows[r + 1].cells if c.i is not None]
                self.assertLess(min(hi), min(lo))
            mid = hc.rows[0].cells                                          # a row from its centre out
            ds = [D[c.i] for c in mid]
            self.assertLess(ds[len(ds) // 2], ds[0])
            self.assertLess(ds[len(ds) // 2], ds[-1])
            gp = L.indices("Garage peak")                                   # the garage peak fills from its feet up
            top = max(gp, key=lambda i: L.pixels[i].y)
            last = max(gp, key=lambda i: D[i])
            self.assertLessEqual(abs(last - top), 3)
            self.assertGreater(D[last], max(D[gp[0]], D[gp[-1]]) + 1.0)
            self.assertLess(D[30], D[0])                                    # down the slope, out along the eaves
            self.assertTrue(all(D[i] < float("inf") for i in L.indices("all")))

    def test_bands_ordered_by_height(self):
        for L in (owner(), tipped()):
            idx = L.indices("all")
            plan = hr._pour_plan(L, idx)
            D, parent = plan["D"], plan["parent"]
            P = EFFECTS["pour"].resolve({"colors": ["#ff0000", "#00ff00", "#0000ff", "#ffffff"]})
            sc = scene("pour", colors=["#ff0000", "#00ff00", "#0000ff", "#ffffff"])
            seen_bands = 0
            for k in range(0, 800, 7):
                t = k / 20
                u, bands, edges, newest = hr.pour_bands(plan, P, t)

                def band(i):
                    return next((b for b in range(len(bands)) if D[i] < edges[b][0]), len(bands))
                for i, p in parent.items():
                    self.assertGreaterEqual(band(i), band(p))                # never newer than above it
                seen_bands = max(seen_bands, len({band(i) for i in idx}))
            self.assertGreaterEqual(seen_bands, 4)
            # the rendered colour is the band's colour (away from the moving edges)
            t = 3.0
            f = sc.render(t, L)
            u, bands, edges, newest = hr.pour_bands(plan, P, t)
            for i in idx:
                b = next((b for b in range(len(bands)) if D[i] < edges[b][0]), None)
                if b is None or bands[b][1] is None or edges[b][0] - D[i] < 0.15:
                    continue
                want = bands[b][1]
                got = f[i]
                self.assertEqual(max(range(3), key=lambda c: (want[c], -c)), max(range(3), key=lambda c: (got[c], -c)))

    def test_drain_empties_the_house(self):
        L = tipped()
        P = EFFECTS["pour"].resolve({})
        plan = hr._pour_plan(L, L.indices("all"))
        cyc = 4 * 8 + (plan["dmax"] + 0.3) + 1.0
        t_dark = cyc - 16 - 0.5                                             # 'part filled' starts 16 s in
        f = scene("pour").render(t_dark, L)
        self.assertTrue(all(max(c) == 0 for c in f))
        f = scene("pour").render(t_dark - 3.0, L)                           # draining from the top down
        D = plan["D"]
        lit = [i for i in range(L.n) if max(f[i]) > 0.3]
        dark = [i for i in range(L.n) if max(f[i]) < LIT]
        self.assertTrue(lit and dark)
        self.assertGreater(min(D[i] for i in lit), max(D[i] for i in dark) - 0.15)
        self.assertTrue(all(i in dark for i in run_of(L, "Tip")))


class PouredChristmas(unittest.TestCase):
    def test_next_pours_differ_on_the_house(self):
        """Neighbouring pours must not read the same after gamma (warm white beside gold
        both read amber). The last and the first never touch: the drain comes between."""
        P = EFFECTS["pour"].resolve(preset("poured-christmas")["layers"][-1]["params"])
        self.assertEqual(P["pours_per_cycle"], len(P["colors"]))
        cols = [tuple(v ** 2.8 for v in c) for c in P["colors"]]
        for a, b in zip(cols, cols[1:]):
            na, nb = (tuple(v / max(c) for v in c) for c in (a, b))
            self.assertGreater(max(abs(x - y) for x, y in zip(na, nb)), 0.4, (a, b))


# ====================================================================== everyone
class EveryHouse(unittest.TestCase):
    def test_lights_something_on_a_stranger_house(self):
        L = stranger()
        for pid in PRESETS:
            sc = Scene.from_dict(preset(pid))
            frames = [sc.render(k / 10, L) for k in range(8)]
            self.assertTrue(any(max(c) > LIT for f in frames for c in f), pid)

    def test_effects_on_a_stranger_house(self):
        L = stranger()
        idx = L.indices("all")
        plan = hr._fuse_plan(L, idx)
        cyc = hr._fuse_cycle(plan, EFFECTS["fuse"].resolve({}), 0)
        T = cyc["T"]
        self.assertEqual(set(T), set(idx))
        apex = max(L.indices("Gable"), key=lambda i: L.pixels[i].y)
        self.assertEqual(max(T, key=lambda i: T[i]), apex)                  # the gable's top, last
        self.assertLess(max(T[i] for i in L.indices("Roof")), min(T[i] for i in L.indices("Gable")))
        groups = hr._bells_of(L, idx, 6)
        self.assertEqual(len(groups), 6)
        self.assertTrue(all(len(g) >= 4 for g in groups))
        D = hr._pour_plan(L, idx)["D"]
        self.assertEqual(D[apex], 0.0)
        roof = L.indices("Roof")
        self.assertGreater(len({round(D[i], 3) for i in roof}), 30)        # the roof fills along its length
        for eff in ("fuse", "peal", "pour"):
            for tgt in ("all", "Roof", "Gable"):
                sc = Scene.from_dict({"layers": [{"effect": eff, "target": tgt}]})
                frames = [sc.render(k / 2, L) for k in range(50)]
                self.assertTrue(any(max(c) > 0.5 for f in frames for c in f), (eff, tgt))

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_presets_light_all_four_runs(self):
        L = tipped()
        for pid in PRESETS:
            sc = Scene.from_dict(preset(pid))
            lit = {r.name: 0.0 for r in L.runs}
            for k in range(30):
                f = sc.render(k * 0.4, L)
                for r in L.runs:
                    lit[r.name] = max(lit[r.name], max(max(f[p.i]) for p in r.pixels))
            self.assertTrue(all(v > 0.3 for v in lit.values()), (pid, lit))

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_deterministic(self):
        for L in (owner(), tipped()):
            for pid in PRESETS:
                a, b = Scene.from_dict(preset(pid)), Scene.from_dict(preset(pid))
                for k in range(60):
                    self.assertEqual(a.render(k / 20, L), b.render(k / 20, L), pid)

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_no_effect_reads_the_wall_clock(self):
        L = tipped()
        with mock.patch.object(hr, "_now", side_effect=AssertionError("wall clock read")), \
                mock.patch("time.time", side_effect=AssertionError("wall clock read")):
            for pid in PRESETS:
                sc = Scene.from_dict(preset(pid))
                for k in range(10):
                    sc.render(k / 20, L)

    @unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
    def test_fast_enough(self):
        L = tipped()
        for pid in PRESETS:
            sc = Scene.from_dict(preset(pid))
            sc.render(0.0, L)
            t0 = time.perf_counter()
            for k in range(1, 201):
                sc.render(k / 20, L)
            avg = (time.perf_counter() - t0) / 200 * 1000
            self.assertLess(avg, 8.0, pid)


if __name__ == "__main__":
    unittest.main()
