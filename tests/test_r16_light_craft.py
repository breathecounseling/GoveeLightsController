"""Round 16, light craft: "instead of images, focus on making the lights cool in other ways".
Gallery evening (architectural lighting with a rare glint), Hour chimes (the house rings the
hours), Resonance (standing waves pinned at the building's corners) and Searchlights (beams
sweeping across the house, crossing over the gable). Each is checked for what it does on the
owner's house with and without the Tip, and on a stranger's house."""
from __future__ import annotations

import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from goveelights import addrun, livedata  # noqa: E402
from goveelights.color import hex_to_rgb  # noqa: E402
from goveelights.effects import EFFECTS  # noqa: E402
import goveelights.effects_ext  # noqa: E402,F401
from goveelights.effects_ext import light_craft as lc  # noqa: E402
from goveelights.fx import Ctx  # noqa: E402
from goveelights.layout import Layout, Run  # noqa: E402
from goveelights.scene import Scene  # noqa: E402

from preview import house_layout  # noqa: E402

OWNER = ROOT / "layouts" / "house.json"
HAS_OWNER = OWNER.exists()
PRESETS = ["gallery-evening", "gallery-after-dusk", "hour-chimes", "resonance", "searchlights",
           "searchlight-party"]
LIT = 0.02


def light(f, ids):
    """Light output of these bulbs as the street sees it: mean of the brightest channel
    through the device's gamma 2.8 (0..1)."""
    return sum(max(f[i]) ** 2.8 for i in ids) / len(ids)


def run_ids(L, name):
    return [p.i for p in L.run(name).pixels]


def owner():
    return house_layout(OWNER)


def tipped():
    return addrun.layout_with_tip(owner())


def stranger():
    runs = [Run("a", "Roof", 60, geometry=[[0, 0, 0], [59, 59, 0]]),
            Run("b", "Gable", 40, geometry=[[0, 70, 0], [20, 80, 10], [39, 90, 0]])]
    return Layout(runs, [{"name": "Left half", "parts": [{"run": "Roof", "from": 0, "to": 29}]}])


def scene(effect, **params):
    return Scene.from_dict({"name": "t", "layers": [{"effect": effect, "params": params, "target": "all"}]})


def frames(sc, L, times):
    return [sc.render(t, L) for t in times]


def ctx_for(L):
    return Ctx(L, list(range(L.n)), 0.0, 0.0, 120.0, {})


def local_ts(h, m, s=0):
    """A wall-clock time today-ish at local h:m:s (TZ as the process has it)."""
    return time.mktime((2026, 12, 10, h, m, s, 0, 0, -1))


class Wall:
    """A wall clock that runs with the layer clock (what the live engine sees)."""

    def __init__(self, start):
        self.start, self.clock = start, 0.0

    def __call__(self):
        return self.start + self.clock


def run_chimes(L, start, seconds, fps=20, **params):
    sc = scene("chimes", **params)
    w = Wall(start)
    out = []
    with mock.patch.object(lc, "_now", w):
        for k in range(int(seconds * fps)):
            w.clock = k / fps
            out.append(sc.render(k / fps, L))
    return out


# ====================================================================== registration
class Registered(unittest.TestCase):
    def test_names_groups_and_labels(self):
        want = {"gallery": ("Gallery evening", "Scenes"), "chimes": ("Hour chimes", "Scenes"),
                "resonance": ("Resonance (standing waves)", "Along the lights"),
                "searchlights": ("Searchlights", "Across the house (2D)")}
        for name, (label, group) in want.items():
            e = EFFECTS[name]
            self.assertEqual((e.label, e.group), (label, group), name)
            self.assertTrue(e.frame)
            self.assertGreater(len(e.description), 80)
            for prm in e.params:
                self.assertTrue(prm.to_dict()["label"])
        self.assertIn("sweep", EFFECTS)                       # the old one is untouched
        for name in want:
            self.assertIn(name, lc.__doc__)

    def test_presets_shape(self):
        tags = {"gallery-evening": ["Ambient"], "gallery-after-dusk": ["Ambient"], "hour-chimes": ["Ambient"],
                "resonance": ["Ambient"], "searchlights": ["Holiday", "New Year"], "searchlight-party": ["Party"]}
        for pid in PRESETS:
            d = json.loads((ROOT / "presets" / f"{pid}.json").read_text())
            self.assertEqual(d["tags"], tags[pid])
            self.assertTrue(d["name"])
            Scene.from_dict(d)
        d = json.loads((ROOT / "presets" / "gallery-after-dusk.json").read_text())
        self.assertTrue(d["layers"][0]["params"]["dusk_aware"])
        d = json.loads((ROOT / "presets" / "hour-chimes.json").read_text())
        self.assertFalse(d["layers"][0]["params"].get("preview", False))


# ====================================================================== colour temperature
class ColourTemperature(unittest.TestCase):
    def test_warmer_is_redder(self):
        a, b, c = lc.cct(1800), lc.cct(3500), lc.cct(6500)
        self.assertEqual(max(a), 1.0)
        self.assertLess(a[2], b[2])
        self.assertLess(b[2], c[2])
        self.assertGreater(c[2], 0.95)
        self.assertEqual(lc.cct(1000), a)
        self.assertEqual(lc.cct(9000), c)


# ====================================================================== gallery
@unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
class Gallery(unittest.TestCase):
    def layouts(self):
        return [("owner", owner()), ("tip", tipped())]

    def test_accent_is_warmer_than_the_zigzag(self):
        for name, L in self.layouts():
            f = scene("gallery", glint_every=0).render(1.0, L)
            ratio = lambda i: (f[i][0] + 1e-3) / (f[i][2] + 1e-3)  # noqa: E731
            acc = [p.i for p in L.run("Accent").pixels]
            pk = [p.i for p in L.run("Peak").pixels]
            self.assertGreater(min(ratio(i) for i in acc), 10 * max(ratio(i) for i in pk), name)
            self.assertTrue(all(max(f[i]) >= 0.25 for i in acc + pk), name)
            # scalloped downlights: every 4th Accent bulb a little brighter
            vals = sorted({round(f[i][0], 4) for i in acc})
            self.assertGreaterEqual(len(vals), 2)

    def test_no_dim_channel_outside_the_glint(self):
        for name, L in self.layouts() + [("stranger", stranger())]:
            for tint in lc.TINTS:
                for dusk in (False, True):
                    for when in (local_ts(12, 0), local_ts(16, 50), local_ts(17, 30), local_ts(22, 0)):
                        with mock.patch.object(lc, "_now", lambda w=when: w):
                            f = scene("gallery", glint_every=0, tint=tint, dusk_aware=dusk).render(2.0, L)
                        bad = [(i, c) for i, c in enumerate(f) if any(0 < v < 0.25 for v in c)]
                        self.assertEqual(bad, [], (name, tint, dusk, when))
                        self.assertTrue(all(max(c) > 0 for c in f), (name, tint))

    def test_dusk_aware_warms_the_wash_after_sunset(self):
        L = owner()
        acc = L.run("Accent").pixels[1].i
        pk = L.run("Peak").pixels[50].i
        home = livedata.LIVE.get("home")
        self.addCleanup(livedata.LIVE.__setitem__, "home", home)
        livedata.set_home((39.7, -105.0))
        got = {}
        for label, when in (("day", local_ts(12, 0)), ("night", local_ts(23, 0))):
            with mock.patch.object(lc, "_now", lambda w=when: w):
                got[label] = scene("gallery", glint_every=0, dusk_aware=True).render(1.0, L)
        self.assertGreater(got["night"][acc][0], got["day"][acc][0] * 1.2)
        self.assertLessEqual(max(got["night"][pk]), max(got["day"][pk]))

    def test_tints_recolour_only_the_zigzag(self):
        L = tipped()
        a = scene("gallery", glint_every=0).render(1.0, L)
        b = scene("gallery", glint_every=0, tint="Christmas").render(1.0, L)
        zig = {p.i for p in L.run("Peak").pixels} | {p.i for p in L.run("Tip").pixels}
        apex = set(lc.house(ctx_for(L))["apex_cells"])
        for i in range(L.n):
            if i in zig and i not in apex:
                self.assertNotEqual(a[i], b[i])
                self.assertGreater(b[i][1], b[i][2])           # green field
            else:
                self.assertEqual(a[i], b[i])

    def test_glint_climbs_to_the_apex_then_descends(self):
        for name, L in self.layouts():
            H = lc.house(ctx_for(L))
            top = H["top"]
            sc_base = scene("gallery", glint_every=0)
            sc = scene("gallery", glint_every=60, start_at=0)
            base = sc_base.render(0.0, L)
            fps = 20
            heads = []
            tip_peak = 0.0
            apex_t = None
            for k in range(int(18 * fps)):
                t = k / fps
                f = sc.render(t, L)
                over = [(sum(f[i]) - sum(base[i]), j) for j, i in enumerate(top.order)]
                best = max(over)
                heads.append((t, best[1] if best[0] > 0.5 else None))
                if t > 1 and H["tip"]:
                    tip_peak = max(tip_peak, max(sum(f[i]) - sum(base[i]) for i in H["tip"]))
                if apex_t is None and best[0] > 0.5 and best[1] == H["top_apex"]:
                    apex_t = t
            seen = [j for _, j in heads if j is not None]
            self.assertTrue(seen, name)
            fwd = top.x[0] >= top.x[-1]
            dist = [(top.s[j] if fwd else top.length - top.s[j]) for j in seen]
            self.assertEqual(dist, sorted(dist), name)                     # one way, north to south
            self.assertLess(dist[0], 3)                                    # from the north end
            self.assertGreater(dist[-1], top.length - 6)                   # to the far end
            self.assertIsNotNone(apex_t, name)
            after = [j for t, j in heads if j is not None and t > apex_t + 1.0]
            ys = [top.y[j] for j in after[:20]]
            self.assertLess(ys[-1], top.y[H["top_apex"]] - 1.0, name)      # down the far slope
            if H["tip"]:
                self.assertGreater(tip_peak, 0.5, name)                    # the Tip brightens at the pause

    def test_the_gable_carries_the_composition(self):
        for name, L in self.layouts():
            f = scene("gallery", glint_every=0).render(1.0, L)
            pk, ea = light(f, run_ids(L, "Peak")), light(f, run_ids(L, "Eaves"))
            self.assertGreater(pk, 0.08, name)                        # not a dark hole
            self.assertGreater(pk, 0.5 * ea, name)
            H = lc.house(ctx_for(L))
            out = [max(f[i]) for i in H["outline"]]
            flat = [max(f[i]) for i in H["top"].order if i not in set(H["outline"])]
            self.assertGreater(min(out), 1.2 * max(flat), name)         # the outline reads

    def test_the_gable_breathes_slowly_and_the_lines_hold(self):
        L = tipped()
        sc = scene("gallery", glint_every=0)
        H = lc.house(ctx_for(L))
        z = H["zig"][0][3]
        acc, top = run_ids(L, "Accent"), H["top"].order
        fr = [sc.render(k * 0.5, L) for k in range(0, 120)]
        lev = [max(f[z]) for f in fr]
        self.assertGreater(max(lev) / min(lev), 1.12)                    # +-8%
        self.assertLess(max(lev) / min(lev), 1.25)
        steps = [abs(a - b) for a, b in zip(lev, lev[1:])]
        self.assertLess(max(steps), 0.01)                                # 45 s: never a flicker
        for f in fr[1:]:
            self.assertEqual([f[i] for i in acc + top], [fr[0][i] for i in acc + top])

    def test_glint_swells_the_porch_after_the_gable(self):
        for name, L in self.layouts():
            H = lc.house(ctx_for(L))
            low = H["low"]
            base = scene("gallery", glint_every=0)
            sc = scene("gallery", glint_every=60, start_at=0)
            fps = 10
            first = {}
            apex_t = None
            for k in range(0, 30 * fps):
                t = k / fps
                f = sc.render(t, L)
                b = base.render(t, L)
                if apex_t is None and H["tip"] and sum(f[H["tip"][0]]) > sum(b[H["tip"][0]]) + 0.3:
                    apex_t = t
                for j, i in enumerate(low.order):
                    if j not in first and max(f[i]) > max(b[i]) * 1.1:
                        first[j] = t
                    if max(b[i]) > 0:
                        self.assertLessEqual(max(f[i]), max(b[i]) * 1.31 + 1e-9, (name, t))
            self.assertGreater(len(first), len(low.order) // 2, name)
            t0 = min(first.values())
            self.assertGreater(t0, apex_t or 0.0, name)                    # after the gable
            # it lands under the near (north) gable foot and runs on toward the garage peak
            near = H["outline"][0] if L.pixels[H["outline"][0]].x > L.pixels[H["outline"][-1]].x else H["outline"][-1]
            j0 = min(first, key=lambda j: (first[j], j))
            self.assertLess(abs(low.x[j0] - L.pixels[near].x), 3.0, name)
            self.assertLess(j0, 23, name)                                  # on the porch
            pk = [low.order.index(i) for i in H["low_peaks"][0]]
            self.assertTrue(all(j in first for j in pk), name)
            self.assertGreater(min(first[j] for j in pk), t0, name)
            north = [j for j in first if (low.x[j] - low.x[j0]) * (low.x[-1] - low.x[0]) < -3 * abs(low.x[1] - low.x[0])]
            self.assertLess(len(north), 6, name)                           # not back toward the north
            self.assertEqual(sc.render(40.0, L), base.render(40.0, L))

    def test_a_short_glint_every_never_cuts_a_glint(self):
        L = owner()
        tr = lc._glint_track(lc.house(ctx_for(L)))
        for every in (5, 10, 15, 25):
            P = EFFECTS["gallery"].resolve({"glint_every": every, "start_at": 0})
            dur = lc._glint_dur(tr)
            for k in range(0, int(dur * 10) - 1):
                ids = [g for _, g in lc._glint_at(k / 10, P, tr)]
                self.assertIn(0, ids, (every, k / 10))

    def test_after_dusk_differs_from_evening_from_the_start(self):
        L = tipped()
        a, b = (Scene.from_dict(json.loads((ROOT / "presets" / f"{p}.json").read_text()))
                for p in ("gallery-evening", "gallery-after-dusk"))
        with mock.patch("time.time", return_value=1796940000.0):
            self.assertNotEqual([a.render(k / 2, L) for k in range(8)], [b.render(k / 2, L) for k in range(8)])

    def test_glints_are_rare_and_seeded(self):
        L = owner()
        H = lc.house(ctx_for(L))
        tr = lc._glint_track(H)
        P = EFFECTS["gallery"].resolve({"glint_every": 65, "start_at": 0})
        starts = []
        last = None
        for k in range(0, 4000):
            live = lc._glint_at(k / 2, P, tr)
            ids = [g for _, g in live]
            for g in ids:
                if g != last and g not in [s[1] for s in starts]:
                    starts.append((k / 2, g))
            last = ids[-1] if ids else last
        gaps = [b[0] - a[0] for a, b in zip(starts, starts[1:])]
        self.assertTrue(gaps)
        self.assertTrue(all(45 <= g <= 85 for g in gaps), gaps)
        self.assertEqual(lc._glint_at(10.0, EFFECTS["gallery"].resolve({"glint_every": 0}), tr), [])

    def test_auto_start_shows_a_glint_at_the_start(self):
        L = tipped()
        a = scene("gallery").render(0.5, L)
        b = scene("gallery", glint_every=0).render(0.5, L)
        self.assertNotEqual(a, b)


# ====================================================================== chimes
@unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
class Chimes(unittest.TestCase):
    def setUp(self):
        if time.strftime("%Z") not in ("MST", "MDT"):
            self.skipTest("run with TZ=America/Denver")

    def apex_flashes(self, fr, apex):
        on = [all(fr_[i] == (1.0, 1.0, 1.0) for i in apex) for fr_ in fr]
        return [k for k, v in enumerate(on) if v and (k == 0 or not on[k - 1])]

    def test_three_oclock_strikes_three_times(self):
        for L in (owner(), tipped()):
            apex = lc.house(ctx_for(L))["apex_cells"]
            fr = run_chimes(L, local_ts(15, 0, 0), 12)
            self.assertEqual(len(self.apex_flashes(fr, apex)), 3)
            onsets = [k / 20 for k in self.apex_flashes(fr, apex)]
            self.assertAlmostEqual(onsets[1] - onsets[0], 3.5, delta=0.06)

    def test_events_by_the_clock(self):
        def strikes(start):
            return {e[0] for k in range(0, 90) for e in lc.chime_events(start + k / 2) if e[1] == "strike"}
        self.assertEqual(len(strikes(local_ts(15, 0, 0))), 3)
        self.assertEqual(len(strikes(local_ts(16, 0, 0))), 4)
        self.assertEqual(len([e for e in lc.chime_events(local_ts(0, 0, 0) + 11.9) if e[1] == "strike"]), 4)
        hits = set()
        for k in range(0, 45 * 2):
            for e in lc.chime_events(local_ts(0, 0, 0) + k / 2):
                hits.add(e[0])
        self.assertEqual(len(hits), 12)                                    # midnight: 12
        hits = set()
        for k in range(0, 45 * 2):
            for e in lc.chime_events(local_ts(12, 0, 0) + k / 2):
                hits.add(e[0])
        self.assertEqual(len(hits), 12)                                    # noon: 12
        self.assertEqual(lc.chime_events(local_ts(15, 7, 0)), [])
        q = lc.chime_events(local_ts(15, 30, 0) + 3.5)
        self.assertEqual([e[1] for e in q], ["ping"] * 4)
        self.assertEqual(lc.chime_events(local_ts(15, 30, 0) + 3.5, quarters=False), [])

    def test_quarter_hour_pings_ring_the_gable_only(self):
        for L in (owner(), tipped()):
            H = lc.house(ctx_for(L))
            apex = set(H["apex_cells"])
            gable = set(lc._gable(H))
            quiet = run_chimes(L, local_ts(15, 20, 30), 1)[0]
            fr = run_chimes(L, local_ts(15, 15, 0), 7)
            for f in fr:
                for i in range(L.n):
                    if i not in gable:
                        self.assertEqual(f[i], quiet[i])
            # each ping sends a quick ring through the zigzag and the outline
            for ids in (run_ids(L, "Peak"), H["outline"]):
                lev = [light(f, ids) for f in fr]
                self.assertGreater(max(lev), light(quiet, ids) * 2, ids[:3])
                self.assertLess(lev[-1], max(lev) * 0.3)                # short rings: over soon after
            a = sorted(apex)[0]
            lev = [max(f[a]) for f in fr]
            peaks = [k for k in range(1, len(lev) - 1) if lev[k] > lev[k - 1] and lev[k] >= lev[k + 1]
                     and lev[k] > max(quiet[a]) + 0.3]
            self.assertEqual(len(peaks), 4, lev)
            fr = run_chimes(L, local_ts(15, 15, 0), 3, quarters=False)
            self.assertTrue(all(f == quiet for f in fr))

    def test_minute_tick_at_the_top_of_the_gable(self):
        for L in (owner(), tipped()):
            H = lc.house(ctx_for(L))
            quiet = run_chimes(L, local_ts(15, 7, 30), 1)[0]
            fr = run_chimes(L, local_ts(15, 7, 0), 3)
            top = [i for row in H["zig"][-2:] for i in row]
            self.assertGreater(max(light(f, top) for f in fr), light(quiet, top) * 2)
            low = H["zig"][0] + run_ids(L, "Accent") + run_ids(L, "Eaves")
            self.assertTrue(all([f[i] for i in low] == [quiet[i] for i in low] for f in fr))
            self.assertEqual(fr[-1], quiet)                                 # over within 3 s
            self.assertTrue(all(f == quiet for f in run_chimes(L, local_ts(15, 7, 0), 2, ticks=False)))

    def test_the_gable_is_lit_between_the_chimes(self):
        for L in (owner(), tipped()):
            f = run_chimes(L, local_ts(15, 7, 30), 1)[0]
            self.assertGreater(light(f, run_ids(L, "Peak")), 0.02)          # not a black hole
            self.assertLess(light(f, run_ids(L, "Peak")), light(f, run_ids(L, "Eaves")))

    def test_steady_strikes_at_double_speed(self):
        """Master speed 2: the layer clock runs twice as fast as the wall. The strikes must
        not jump, repeat or skip when the clock is re-anchored to the wall."""
        L = owner()
        apex = lc.house(ctx_for(L))["apex_cells"]
        sc = scene("chimes")
        w = Wall(local_ts(15, 0, 0))
        fr = []
        with mock.patch.object(lc, "_now", lambda: w.start + w.clock / 2):
            for k in range(int(40 * 20)):
                w.clock = k / 20
                fr.append(sc.render(k / 20, L))
        on = self.apex_flashes(fr, apex)
        self.assertEqual(len(on), 3, [k / 20 for k in on])
        gaps = [(b - a) / 20 for a, b in zip(on, on[1:])]
        self.assertTrue(all(abs(g - 3.5) < 0.11 for g in gaps), gaps)

    def test_the_ring_reaches_the_porch_after_the_gable(self):
        for L in (owner(), tipped()):
            fr = run_chimes(L, local_ts(15, 0, 0), 3)
            quiet = run_chimes(L, local_ts(15, 20, 30), 1)[0]

            def first(ids):
                for k, f in enumerate(fr):
                    if any(sum(f[i]) - sum(quiet[i]) > 0.3 for i in ids):
                        return k
                return None
            pk = [p.i for p in L.run("Peak").pixels]
            acc = [p.i for p in L.run("Accent").pixels]
            flat = [p.i for p in L.run("Eaves").pixels if p.local < 8]     # the far north wall
            tp, ta, tf = first(pk), first(acc), first(flat)
            self.assertIsNotNone(ta)
            self.assertLess(tp, ta)
            delays = lc._ring_delays(ctx_for(L), lc.house(ctx_for(L)))
            self.assertGreater(min(delays[i] for i in acc), max(delays[i] for i in pk))
            self.assertLess(max(delays[i] for i in pk), 1.4)
            self.assertGreater(tf, tp)

    def test_preview_rings_three_every_20_seconds(self):
        L = tipped()
        apex = lc.house(ctx_for(L))["apex_cells"]
        sc = scene("chimes", preview=True)
        fr = [sc.render(k / 20, L) for k in range(int(45 * 20))]
        on = self.apex_flashes(fr, apex)
        self.assertEqual([round(k / 20, 1) for k in on], [0.0, 3.5, 7.0, 20.0, 23.5, 27.0, 40.0, 43.5])

    def test_never_runs_away_from_the_wall_clock(self):
        L = owner()
        fn, P, st = EFFECTS["chimes"].fn, EFFECTS["chimes"].resolve({}), {}

        def at(clock):
            return fn(clock, Ctx(L, list(range(L.n)), clock, 0.05, 120.0, {}), P, st)
        with mock.patch.object(lc, "_now", lambda: local_ts(15, 7, 0)):
            at(0.0)
            a = st["anchor"]
            at(3.0)
            self.assertEqual(st["anchor"], a)
            at(30.0)                                      # 30 s of show in 0 s of wall time: re-anchor
            self.assertNotEqual(st["anchor"], a)
            self.assertAlmostEqual(st["anchor"] + 30.0, local_ts(15, 7, 0))


# ====================================================================== resonance
def _sym_house():
    """A symmetric gable on one run (bulbs 10..30, apex at 20) and a porch run below."""
    runs = [Run("a", "Roof", 41, geometry=[[0, 0, 0], [10, 10, 0], [20, 20, 6], [30, 30, 0], [40, 40, 0]]),
            Run("b", "Porch", 30, geometry=[[0, 5.5, -4], [29, 34.5, -4]])]
    return Layout(runs)


class Resonance(unittest.TestCase):
    def layouts(self):
        out = [("stranger", stranger()), ("sym", _sym_house())]
        if HAS_OWNER:
            out += [("owner", owner()), ("tip", tipped())]
        return out

    def test_corners_stay_dark(self):
        for name, L in self.layouts():
            ctx = ctx_for(L)
            H = lc.house(ctx)
            S = lc._strings(ctx, H)
            ends = set()
            for bulbs, us, kind, r, sgn, lag in S["strings"]:
                if kind in ("chain", "slope"):
                    ends |= {bulbs[0], bulbs[-1]}
            ends -= set(H["apex_cells"])
            self.assertTrue(ends)
            sc = scene("resonance")
            for k in range(0, 600, 7):
                f = sc.render(k / 10, L)
                worst = max(max(f[i]) for i in ends)
                self.assertLess(worst, 0.05, (name, k))

    @unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
    def test_corners_are_the_buildings(self):
        L = owner()
        H = lc.house(ctx_for(L))
        cs = lc._corners(H["top"])
        locs = [L.pixels[H["top"].order[k]].local for k in cs]
        for want in (30, 42, 53, 71, 81):                 # gable feet, apex, wall corner, south gable top
            self.assertTrue(any(abs(x - want) <= 1 for x in locs), (want, locs))
        cs = lc._corners(H["low"])
        locs = [L.pixels[H["low"].order[k]].local for k in cs]
        self.assertTrue(any(abs(x - 49) <= 1 for x in locs), locs)          # the garage peak top
        self.assertTrue(any(abs(x - 41) <= 1 for x in locs), locs)

    def test_mirrored_slopes_are_equal(self):
        L = _sym_house()
        sc = scene("resonance")
        for k in range(0, 400, 3):
            f = sc.render(k / 10, L)
            for d in range(1, 10):
                a, b = f[20 - d], f[20 + d]
                for x, y in zip(a, b):
                    self.assertAlmostEqual(x, y, places=9)

    @unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
    def test_owner_gable_slopes_mirror(self):
        for L in (owner(), tipped()):
            ctx = ctx_for(L)
            H = lc.house(ctx)
            S = lc._strings(ctx, H)
            slopes = [s for s in S["strings"] if s[2] == "slope"]
            self.assertEqual(len(slopes), 2)
            self.assertEqual(slopes[0][4], slopes[1][4])                   # same swing
            apex = H["top"].order[H["top_apex"]]
            for bulbs, us, *_ in slopes:
                self.assertEqual(us[bulbs.index(apex)], 0.0)              # both measured from the apex
            sc = scene("resonance")

            def signed(f, i):
                v = max(f[i])
                return v if f[i][2] > 0 and f[i][0] < f[i][2] * 0.5 else -v   # blue +, violet -
            for k in range(0, 300, 13):
                f = sc.render(k / 10, L)
                prof = []
                for bulbs, us, *_ in slopes:
                    pts = sorted(zip(us, [signed(f, i) for i in bulbs]))
                    prof.append(pts)
                for u in (0.2, 0.35, 0.5, 0.65, 0.8):
                    vals = []
                    for pts in prof:
                        for (u0, v0), (u1, v1) in zip(pts, pts[1:]):
                            if u0 <= u <= u1:
                                vals.append(v0 + (v1 - v0) * (u - u0) / ((u1 - u0) or 1))
                                break
                    self.assertAlmostEqual(vals[0], vals[1], delta=0.2)

    def test_rows_swing_in_vertical_bands(self):
        if not HAS_OWNER:
            self.skipTest("no owner layout")
        L = tipped()
        ctx = ctx_for(L)
        S = lc._strings(ctx, lc.house(ctx))
        rows = [s for s in S["strings"] if s[2] == "row"]
        self.assertEqual(len(rows), 8)                                  # 9 rows; the apex cell is a node
        self.assertTrue(all(s[4] == 1.0 for s in rows))                 # one sign: no checkerboard
        lags = [s[5] for s in rows]
        self.assertEqual(lags, sorted(lags, reverse=True))              # each row a beat behind the one above
        # bulbs in the same column of different rows share their mode shape
        px = L.pixels
        W = S["W"]
        pairs = 0
        for a, b in ((a, b) for r0 in rows for r1 in rows if r1[3] > r0[3] for a in r0[0] for b in r1[0]):
            if abs(px[a].x - px[b].x) < 0.3:
                pairs += 1
                for c in range(len(lc.CHORDS)):
                    for x, y in zip(W[a][0][c], W[b][0][c]):
                        self.assertAlmostEqual(x, y, delta=0.08)
        self.assertGreater(pairs, 5)
        self.assertEqual(S["node"], set(lc.house(ctx)["apex_cells"]))
        # the apex node is dark except for the pluck at each chord change
        apex = sorted(S["node"])[0]
        sc = scene("resonance", chord_every=20)
        lev = [max(sc.render(k / 10, L)[apex]) for k in range(0, 400)]
        self.assertGreater(lev[0], 0.9)
        self.assertLess(lev[100], 0.01)
        self.assertGreater(lev[200], 0.9)

    @unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
    def test_never_a_whole_house_blackout(self):
        L = tipped()
        sc = Scene.from_dict(json.loads((ROOT / "presets" / "resonance.json").read_text()))
        allids = list(range(L.n))
        runs = [run_ids(L, r.name) for r in L.runs]
        whole, best = [], []
        for k in range(0, 80 * 4):
            f = sc.render(k / 4, L)
            whole.append(light(f, allids))
            best.append(max(light(f, ids) for ids in runs))
        self.assertGreater(min(whole), 0.08)
        self.assertGreater(min(best), 0.10)                             # some part always swinging
        self.assertGreater(max(whole), 2.5 * min(whole))                # and it still moves

    @unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
    def test_the_motion_rolls_outward_from_the_apex(self):
        L = tipped()
        S = lc._strings(ctx_for(L), lc.house(ctx_for(L)))
        lag = {}
        for bulbs, us, kind, r, sgn, lg in S["strings"]:
            for i in bulbs:
                lag[i] = min(lag.get(i, 99), lg)
        gable = max(lag[i] for i in run_ids(L, "Peak"))
        self.assertLess(gable, min(lag[i] for i in run_ids(L, "Accent")))
        north = [p.i for p in L.run("Eaves").pixels if p.local < 6]
        self.assertGreater(min(lag[i] for i in north), gable)

    def test_preset_colours_tell_apart_from_the_street(self):
        d = json.loads((ROOT / "presets" / "resonance.json").read_text())
        a, b = (hex_to_rgb(c) for c in d["layers"][0]["params"]["colors"][:2])
        self.assertGreater(sum(abs(x - y) for x, y in zip(a, b)), 1.5)
        self.assertNotEqual(a.index(max(a)), b.index(max(b)))           # different dominant channel

    def test_bulbs_off_the_roofline_still_play(self):
        runs = [Run("a", "Roof", 60, geometry=[[0, 0, 0], [59, 59, 0]]),
                Run("b", "Gable", 40, geometry=[[0, 70, 0], [20, 80, 10], [39, 90, 0]]),
                Run("c", "Post", 4, geometry=[[0, 30, -6], [3, 30, -3]])]
        L = Layout(runs)
        sc = scene("resonance")
        post = run_ids(L, "Post")
        seen = set()
        for k in range(0, 300, 3):
            f = sc.render(k / 10, L)
            seen |= {i for i in post if max(f[i]) > LIT}
        self.assertEqual(seen, set(post))

    def test_chords_cross_fade(self):
        L = stranger()
        ctx = ctx_for(L)
        H = lc.house(ctx)
        pluck = {i for s in lc._strings(ctx, H)["strings"] if s[2] == "slope" for i in s[0]} | set(H["apex_cells"])
        keep = [i for i in range(L.n) if i not in pluck]
        self.assertGreater(len(keep), 50)
        sc = scene("resonance", chord_every=10)
        f = [sc.render(k / 20, L) for k in range(0, 20 * 25)]
        steps = [max(abs(a - b) for i in keep for a, b in zip(f[k][i], f[k + 1][i])) for k in range(len(f) - 1)]
        self.assertLess(max(steps), 0.25)                              # smooth, no jumps at the change


# ====================================================================== searchlights
class Searchlights(unittest.TestCase):
    def layouts(self):
        out = [("stranger", stranger())]
        if HAS_OWNER:
            out += [("owner", owner()), ("tip", tipped())]
        return out

    def test_convergence_lights_the_tip_then_the_gable(self):
        for name, L in self.layouts():
            H = lc.house(ctx_for(L))
            sc = scene("searchlights")
            fr = {round(k / 20, 2): sc.render(k / 20, L) for k in range(0, 100)}
            apex = H["apex_cells"] or [max(H["idx"], key=lambda i: L.pixels[i].y)]
            if H["apex_cells"]:
                self.assertTrue(all(fr[3.25][i] == (1.0, 1.0, 1.0) for i in apex), name)
            gable = lc._gable(H)
            if gable:
                self.assertTrue(all(fr[3.5][i] == (1.0, 1.0, 1.0) for i in gable), name)
                self.assertFalse(all(fr[3.65][i] == (1.0, 1.0, 1.0) for i in gable), name)
            G = lc._beams_geo(ctx_for(L), H, 4)
            P = EFFECTS["searchlights"].resolve({})
            angs = lc.beam_angles(3.25, G, P)
            for a, bm in zip(angs, G["beams"]):
                self.assertAlmostEqual(a, bm["apex"], places=9)

    def test_beams_are_mirrored_about_the_apex(self):
        for name, L in self.layouts():
            H = lc.house(ctx_for(L))
            G = lc._beams_geo(ctx_for(L), H, 4)
            ax = H["apex"][0]
            xs = sorted(round(bm["ox"] - ax, 6) for bm in G["beams"])
            self.assertEqual(xs, sorted(-x for x in xs))
            P = EFFECTS["searchlights"].resolve({"converge_every": 0})
            for t in (1.0, 5.5, 9.2):
                angs = lc.beam_angles(t, G, P)
                for k in range(0, 4, 2):
                    self.assertAlmostEqual(angs[k], -angs[k + 1], delta=0.02)   # 0.5 degree jitter

    @unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
    def test_a_beam_lights_a_contiguous_band_on_each_row(self):
        for L in (owner(), tipped()):
            H = lc.house(ctx_for(L))
            sc = scene("searchlights", beams=2, colors=["#ff0000", "#00ff00"], cross_color="#0000ff",
                       converge_every=0, base_color="#000000")
            seen = 0
            for k in range(0, 300, 5):
                f = sc.render(k / 10, L)
                for row in H["zig"]:
                    for ch in (0, 1):
                        lit = [j for j, i in enumerate(row) if f[i][ch] > 0.5 or f[i][2] > 0.5]
                        if lit:
                            seen += 1
                            self.assertEqual(lit, list(range(lit[0], lit[-1] + 1)), (k, row))
            self.assertGreater(seen, 20)

    @unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
    def test_base_and_lamp_feet(self):
        L = tipped()
        H = lc.house(ctx_for(L))
        f = scene("searchlights", converge_every=0).render(0.0, L)
        acc = [p.i for p in L.run("Accent").pixels]
        lit = [i for i in acc if max(f[i]) > 0.3]
        self.assertGreaterEqual(len(lit), 4)
        self.assertTrue(any(f[i][0] > f[i][2] for i in lit))                   # warm lamp feet
        top = H["top"].order
        self.assertTrue(all(max(f[i]) > 0.2 for i in top))                     # midnight blue line
        self.assertGreater(sum(1 for i in acc if max(f[i]) < 0.05), len(acc) // 3)  # the rest dark

    @unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
    def test_the_apex_is_never_a_hole(self):
        L = tipped()
        sc = scene("searchlights")
        tip = run_ids(L, "Tip")
        for k in range(0, 600, 7):
            f = sc.render(k / 20, L)
            self.assertTrue(all(max(f[i]) >= 0.25 for i in tip), k / 20)

    @unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
    def test_beams_land_on_the_level_runs_and_rake_the_porch(self):
        for L in (owner(), tipped()):
            sc = scene("searchlights", converge_every=0, base_color="#000000")
            acc = run_ids(L, "Accent")
            flat = [p.i for p in L.run("Eaves").pixels if p.local < 28]
            streak, landing = 0, 0
            for k in range(0, 400):
                f = sc.render(k / 10, L)
                lit = sum(1 for i in acc if max(f[i]) > 0.5)
                streak = max(streak, lit)
                # a beam on the level north wall lights a stretch, not a dot
                run = best = 0
                for i in flat:
                    run = run + 1 if max(f[i]) > 0.5 else 0
                    best = max(best, run)
                landing = max(landing, best)
            self.assertGreaterEqual(streak, 15)                          # the outer pair rakes the porch
            self.assertGreaterEqual(landing, 4)

    def test_crossings_turn_gold(self):
        L = stranger()
        sc = scene("searchlights", beams=2, cross_color="#ffb020", colors=["#e8f0ff"], converge_every=0)
        golds = 0
        for k in range(0, 600, 3):
            f = sc.render(k / 10, L)
            golds += sum(1 for c in f if c[0] > 0.5 and c[2] < 0.2)
        self.assertGreater(golds, 0)


# ====================================================================== every preset
class Presets(unittest.TestCase):
    def test_deterministic(self):
        L = tipped() if HAS_OWNER else stranger()
        with mock.patch("time.time", return_value=1796940000.0):
            for pid in PRESETS:
                d = json.loads((ROOT / "presets" / f"{pid}.json").read_text())
                sa, sb = Scene.from_dict(d), Scene.from_dict(d)
                a = [sa.render(k / 10, L) for k in range(60)]
                b = [sb.render(k / 10, L) for k in range(60)]
                self.assertEqual(a, b, pid)

    def test_stranger_house(self):
        L = stranger()
        for pid in PRESETS:
            sc = Scene.from_dict(json.loads((ROOT / "presets" / f"{pid}.json").read_text()))
            fr = [sc.render(k / 10, L) for k in range(8)]
            self.assertTrue(any(max(c) > LIT for c in fr[0]), pid)
            for r in L.runs:
                self.assertTrue(any(max(f[p.i]) > LIT for f in fr for p in r.pixels), (pid, r.name))

    @unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
    def test_all_four_runs_light(self):
        for L in (owner(), tipped()):
            for pid in PRESETS:
                sc = Scene.from_dict(json.loads((ROOT / "presets" / f"{pid}.json").read_text()))
                best = {r.name: 0.0 for r in L.runs}
                for k in range(30):
                    f = sc.render(k * 0.4, L)
                    for r in L.runs:
                        best[r.name] = max(best[r.name], max(max(f[p.i]) for p in r.pixels))
                self.assertTrue(all(v > LIT for v in best.values()), (pid, best))
                f0 = sc.render(12.0, L)
                self.assertTrue(any(max(c) > LIT for c in f0))

    @unittest.skipUnless(HAS_OWNER, "the owner's layout is not in this copy")
    def test_fast_enough(self):
        L = tipped()
        for pid in PRESETS:
            sc = Scene.from_dict(json.loads((ROOT / "presets" / f"{pid}.json").read_text()))
            sc.render(0.0, L)
            times = []
            for k in range(1, 121):
                t0 = time.perf_counter()
                sc.render(k / 20, L)
                times.append(time.perf_counter() - t0)
            times.sort()
            self.assertLess(sum(times) / len(times), 0.003 * 3, pid)        # 3 ms target, slack for slow CI
            self.assertLess(times[int(len(times) * 0.95)], 0.008 * 3, pid)


if __name__ == "__main__":
    unittest.main()
