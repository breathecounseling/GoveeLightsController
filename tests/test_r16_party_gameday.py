"""Round 16, party and game day: build and drop, call and response, stadium wave, tug of war
(goveelights/effects_ext/party_gameday.py) and their six presets. The owner (Dec 2026): no
pictures on the gable; dynamic, coordinated, brilliant shows instead."""
from __future__ import annotations

import json
import math
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).parent))

from goveelights import addrun  # noqa: E402
from goveelights import audio as A  # noqa: E402
from goveelights.effects import EFFECTS, GROUP_ORDER  # noqa: E402
from goveelights.effects_ext import party_gameday as pg  # noqa: E402
from goveelights.fx import Ctx  # noqa: E402
from goveelights.layout import Layout, Run  # noqa: E402
from goveelights.scene import Scene  # noqa: E402

from preview import house_layout  # noqa: E402

OWNER = ROOT / "layouts" / "house.json"
PRESETS = ["build-and-drop", "new-years-build-and-drop", "call-and-response", "broncos-call-and-response",
           "broncos-stadium-wave", "broncos-tug-of-war"]
NAMES = {"build_drop": "Music", "call_response": "Music", "stadium_wave": "Across the house (2D)",
         "tug_of_war": "Across the house (2D)"}


def owner():
    return house_layout(OWNER)


def tipped():
    return addrun.layout_with_tip(owner())


def stranger():
    runs = [Run("a", "Roof", 60, geometry=[[0, 0, 0], [59, 59, 0]]),
            Run("b", "Gable", 40, geometry=[[0, 70, 0], [20, 80, 10], [39, 90, 0]])]
    return Layout(runs, [{"name": "Left half", "parts": [{"run": "Roof", "from": 0, "to": 29}]}])


def layouts():
    out = [("stranger", stranger())]
    if OWNER.exists():
        out = [("owner", owner()), ("tip", tipped())] + out
    return out


def scene(effect, **params):
    return Scene.from_dict({"layers": [{"effect": effect, "params": params, "target": "all"}]})


def frames(sc, L, seconds, fps=20, bpm=120, audio=None, t0=0.0):
    out = []
    for k in range(int(round(seconds * fps))):
        t = t0 + k / fps
        out.append((t, sc.render(t, L, {"bpm": bpm}, audio(t) if audio else None)))
    return out


def geom(L):
    return pg._build(L, list(range(L.n)))


def top_set(G):
    return {i for c in G["top"] for i in c["order"]}


def low_set(G):
    return set(G["low"]["order"]) if G["low"] else set()


def mean_level(cols, idx):
    return sum(max(cols[i]) for i in idx) / len(idx)


def flash_times(seq, idx, rise=0.25):
    """Times the whole house brightens sharply (mean level up by `rise` within 2 frames),
    one per burst."""
    lv = [mean_level(c, idx) for _, c in seq]
    out = []
    for k in range(2, len(lv)):
        if lv[k] - min(lv[k - 1], lv[k - 2]) >= rise:
            if not out or seq[k][0] - out[-1] > 0.12:
                out.append(seq[k][0])
    return out


class Registration(unittest.TestCase):
    def test_effects_groups_and_words(self):
        for name, group in NAMES.items():
            e = EFFECTS[name]
            self.assertEqual(e.group, group)
            self.assertIn(group, GROUP_ORDER)
            self.assertTrue(e.frame)
            self.assertGreater(len(e.description), 40)
            for bad in ("artisan", "passionate", "aesthetic"):
                self.assertNotIn(bad, (e.label + e.description).lower())
            self.assertIn(name, pg.__doc__)

    def test_presets_shape(self):
        for pid in PRESETS:
            d = json.loads((ROOT / "presets" / f"{pid}.json").read_text())
            self.assertTrue(d["name"] and d["tags"] and d["layers"], pid)
            for layer in d["layers"]:
                self.assertIn(layer["effect"], EFFECTS)
        self.assertEqual(json.loads((ROOT / "presets" / "broncos-tug-of-war.json").read_text())
                         ["layers"][0]["params"]["winner"], "north")


@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class BuildAndDrop(unittest.TestCase):
    def test_blackout_then_white_flash_on_every_bulb(self):
        for name, L in layouts():
            with self.subTest(layout=name):
                idx = list(range(L.n))
                seq = frames(scene("build_drop", start_bar=20), L, 3.0)
                dark = [k for k, (t, c) in enumerate(seq) if all(max(c[i]) < 0.02 for i in idx)]
                self.assertTrue(dark, "no blackout before the drop")
                self.assertAlmostEqual(seq[dark[0]][0], 1.5, delta=0.06)     # the last beat (120 bpm)
                nxt = seq[dark[-1] + 1][1]
                self.assertTrue(all(min(nxt[i]) >= 0.9 for i in idx), "the drop's flash")
                self.assertLessEqual(seq[dark[-1] + 1][0], 2.06)
                after = seq[dark[-1] + 3][1]                             # then colour, not white
                self.assertTrue(any(max(after[i]) - min(after[i]) > 0.5 for i in idx))

    def test_rows_fill_bottom_up_through_the_build(self):
        for name, L in layouts()[:2]:
            with self.subTest(layout=name):
                G = geom(L)
                rows = [r for r in G["rows"] if not set(r) & G["crown_set"]]
                low = low_set(G)
                counts, lowlv = [], []
                for t, c in frames(scene("build_drop", start_bar=9), L, 23.0, fps=10):
                    counts.append(sum(max(max(c[i]) for i in r) > 0.3 for r in rows))
                    lowlv.append(max(max(c[i]) for i in low))
                self.assertEqual(counts[0], 0)
                self.assertEqual(counts[-1], len(rows))
                self.assertEqual(counts, sorted(counts))
                self.assertGreater(lowlv[0], 0.25)                  # the floor glows, then is pulled out
                self.assertLess(lowlv[-1], 0.02)

    def test_tip_glows_in_the_groove_over_a_dark_zigzag_with_a_heartbeat(self):
        L = tipped()
        G = geom(L)
        tip = [p.i for p in L.run("Tip").pixels]
        seq = frames(scene("build_drop", start_bar=1), L, 2.0)
        self.assertTrue(all(max(max(c[i]) for i in tip) > 0.3 for _, c in seq))
        zz = [i for r in G["rows"] for i in r if i not in G["crown_set"]]
        lv = [max(max(c[i]) for i in zz) for _, c in seq]
        self.assertGreater(lv[0], 0.4)                              # a heartbeat on the bar
        self.assertLess(lv[-1], 0.1)                                # dark again before the next
        rows = G["rows"]
        first = [next(t for t, c in seq if max(max(c[i]) for i in r) > 0.2) for r in rows[:5]]
        self.assertEqual(first, sorted(first))                      # climbing from the bottom row

    def test_whole_house_flashes_stay_under_3_hz(self):
        for name, L in layouts()[:2]:
            for pid in ("build-and-drop", "new-years-build-and-drop"):
                with self.subTest(layout=name, preset=pid):
                    sc = Scene.from_dict(json.loads((ROOT / "presets" / f"{pid}.json").read_text()))
                    seq = frames(sc, L, 66.0)
                    ft = flash_times(seq, list(range(L.n)))
                    self.assertTrue(ft)
                    self.assertTrue(all(b - a >= 1 / 3 - 1e-6 for a, b in zip(ft, ft[1:])), ft)
        L = owner()                                          # at 200 bpm the zigzag kicks every other beat
        ft = flash_times(frames(scene("build_drop", start_bar=21), L, 8.0, bpm=200), list(range(L.n)), 0.15)
        self.assertTrue(all(b - a >= 1 / 3 - 1e-6 for a, b in zip(ft, ft[1:])), ft)

    def test_each_loop_moves_on_to_the_next_colours(self):
        L = owner()
        low = low_set(geom(L))
        P = EFFECTS["build_drop"].resolve({"loop_bars": "16", "start_bar": 12})
        got = []
        for loop in range(2):
            B = loop * 64 + 44.5                      # the drop section of a 16-bar loop
            st = {"flash": loop, "b0": 0.0}          # the drop's flash already shown; on since beat 0
            c = EFFECTS["build_drop"].fn(0.0, Ctx(L, list(range(L.n)), 0.0, 0.0, 120.0, {}, None, B - 44), P, st)
            got.append(tuple(round(v, 2) for v in c[min(low)]))
        self.assertNotEqual(got[0], got[1])


@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class CallAndResponse(unittest.TestCase):
    def test_call_then_answer_then_everyone(self):
        for name, L in layouts():
            with self.subTest(layout=name):
                G = geom(L)
                top, low = top_set(G), low_set(G)
                ember = set(G["rows"][0] + G["rows"][1]) if G["rows"] else set()
                tip = set(G["crown"])
                seq = frames(scene("call_response", start_bar=1), L, 8.0)
                lit = {"call": set(), "answer": set()}
                tip_max = 0.0
                for t, c in seq:
                    on = {i for i in range(L.n) if max(c[i]) > 0.1}
                    if 1.15 <= t < 2.0:                                 # bar 1, the stabs of bar 0... only the roof
                        self.assertLessEqual(on - top - ember, set(), t)
                        lit["call"] |= on & top
                    if 3.15 <= t < 4.0:                                 # bar 2: only the lowest run
                        self.assertLessEqual(on - low - ember, set(), t)
                        lit["answer"] |= on & low
                    if 6.0 <= t < 8.0:
                        tip_max = max(tip_max, max(max(c[i]) for i in tip) if tip else 0.0)
                if name != "stranger":
                    self.assertTrue(lit["call"] and lit["answer"])
                    self.assertGreater(tip_max, 0.8)                    # the tutti reaches the Tip

    def test_white_hit_after_the_tutti_at_most_every_4_bars(self):
        L = owner()
        ft = flash_times(frames(scene("call_response", start_bar=1), L, 34.0), list(range(L.n)), 0.4)
        self.assertGreaterEqual(len(ft), 3)
        self.assertTrue(all(b - a >= 8.0 - 0.06 for a, b in zip(ft, ft[1:])), ft)   # 4 bars at 120 bpm

    def test_patterns_change_every_4_bars_and_mutate(self):
        st = {}
        motifs = [pg._cr_motif(st, 1, p, 16) for p in range(24)]
        self.assertTrue(all(a != b for a, b in zip(motifs, motifs[1:])))
        self.assertTrue(all(0 in m for m in motifs[:4]))                    # the downbeat starts the call
        st2 = {}
        self.assertEqual(pg._cr_motif(st2, 1, 23, 16), motifs[23])            # straight from the phrase number
        self.assertGreaterEqual(len(pg.PAT16), 12)
        self.assertGreaterEqual(len(pg.PAT12), 12)
        reel = [pg._cr_motif({}, 2, p, 12) for p in range(4)]
        self.assertTrue(all(max(m) < 12 for m in reel))

    def test_frames_come_from_the_beat_count(self):
        L = owner()
        fx = EFFECTS["call_response"]
        P = fx.resolve({"start_bar": 1})
        idx = list(range(L.n))
        st = {}
        for k in range(200):
            fx.fn(k / 20, Ctx(L, idx, k / 20, 0.05 if k else 0.0, 120.0, {}, None, k / 10), P, st)
        for beats in (21.3, 26.7, 30.05):
            a = fx.fn(0, Ctx(L, idx, 0, 0.05, 120.0, {}, None, beats), P, st)
            b = fx.fn(0, Ctx(L, idx, 0, 0.05, 120.0, {}, None, beats), P, {"b0": 0.0})   # on since beat 0
            self.assertEqual(a, b, beats)

    def test_stabs_land_on_the_beats_with_music(self):
        L = owner()
        top = sorted(top_set(geom(L)))
        seq = frames(scene("call_response", start_bar=1), L, 16.0, bpm=96, audio=lambda t: A.synthetic(t, 120))
        lv = [max(max(c[i]) for i in top) for _, c in seq]
        rises = [seq[k][0] for k in range(1, len(lv)) if lv[k] > 0.8 and lv[k] > lv[k - 1] + 0.3 and seq[k][0] > 6]
        self.assertTrue(rises)
        for t in rises:                                    # within a frame after a 16th of the music
            ph = (t % 0.5) / 0.125
            self.assertLess((ph - math.floor(ph)) * 0.125, 0.051 + 0.02, t)
        on_beat = [t for t in rises if (t % 0.5) < 0.06]
        self.assertTrue(on_beat)

    def test_reel_and_swing_and_key_change(self):
        L = owner()
        for params in ({"meter": "12/8 reel"}, {"swing": 0.25}, {"colors": ["#ff0000", "#00ff00", "#0000ff", "#ffff00"]}):
            with self.subTest(**{k: str(v) for k, v in params.items()}):
                seq = frames(scene("call_response", **params), L, 6.0, fps=10)
                self.assertTrue(any(max(max(c)) > 0.5 for _, c in seq))
        fx = EFFECTS["call_response"]
        P = fx.resolve({"colors": ["#ff0000", "#00ff00", "#0000ff", "#ffff00"], "start_bar": 1})
        idx = list(range(L.n))
        top = sorted(top_set(geom(L)))
        cols = []
        for bars in (0, 64):
            c = fx.fn(0, Ctx(L, idx, 0, 0.05, 120.0, {}, None, bars * 4 + 0.6), P, {"b0": 0.0})
            cols.append(max((c[i] for i in top), key=max))
        self.assertGreater(cols[0][0], cols[0][2])                   # red calls
        self.assertGreater(cols[1][2], cols[1][0])                   # after 64 bars, blue


@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class StadiumWave(unittest.TestCase):
    def first_lit(self, seq, ii):
        for t, c in seq:
            if any(c[i][0] > 0.6 and c[i][2] < 0.6 for i in ii):
                return t
        return None

    def test_columns_stand_up_bottom_first_and_the_porch_lags(self):
        for name, L in layouts()[:2]:
            with self.subTest(layout=name):
                G = geom(L)
                px = L.pixels
                seq = frames(scene("stadium_wave", use_scores=False), L, 7.5)
                xc = G["apex_x"]
                times = []
                for r in G["rows"]:
                    col = [i for i in r if abs(px[i].x - xc) < 0.8]
                    if col:
                        times.append(self.first_lit(seq, col))
                self.assertGreaterEqual(len(times), 5)
                self.assertNotIn(None, times)
                self.assertEqual(times, sorted(times))
                self.assertGreater(times[-1], times[0])
                xs = -55.0                                                  # the garage and the eave above it
                top = [i for i in top_set(G) if abs(px[i].x - xs) < 0.6 and px[i].y < 0.5]
                low = [i for i in low_set(G) if abs(px[i].x - xs) < 0.6]
                lag = self.first_lit(seq, low) - self.first_lit(seq, top)
                self.assertAlmostEqual(lag, 0.35, delta=0.1)

    def test_celebrate_alternates_no_faster_than_3_hz_then_a_white_wave(self):
        for name, L in layouts():
            with self.subTest(layout=name):
                seq = frames(scene("stadium_wave", celebrate=True), L, 11.0)
                kind = []
                for t, c in seq:
                    r = sum(c[i][0] for i in range(L.n))
                    b = sum(c[i][2] for i in range(L.n))
                    g = sum(c[i][1] for i in range(L.n))
                    kind.append((t, "white" if min(r, g, b) > 0.8 * L.n else ("a" if r > b else "b")))
                core = [(t, k) for t, k in kind if t < 6.0 and k != "white"]
                sw = [core[j][0] for j in range(1, len(core)) if core[j][1] != core[j - 1][1]]
                self.assertGreaterEqual(len(sw), 10)
                self.assertTrue(all(b - a >= 1 / 3 for a, b in zip(sw, sw[1:])), sw)
                self.assertTrue(any(k == "white" for t, k in kind if t < 6.0))
                late = [c for t, c in seq if 6.5 < t < 9.5]
                self.assertTrue(any(sum(min(px) > 0.9 for px in c) > 10 for c in late))   # the white wave

    def test_eruption_and_rest(self):
        L = owner()
        G = geom(L)
        fx = EFFECTS["stadium_wave"]
        P = fx.resolve({"use_scores": False})
        laps, t_laps = pg._laps(G, P)
        seq = frames(scene("stadium_wave", use_scores=False, start=t_laps + 1.0), L, 4.0)
        px = L.pixels
        north = [i for i in range(L.n) if px[i].x > G["apex_x"] + 3]
        south = [i for i in range(L.n) if px[i].x < G["apex_x"] - 3]
        diff = 0
        for t, c in seq:
            nr = sum(c[i][0] > c[i][2] for i in north) / len(north)
            sr = sum(c[i][0] > c[i][2] for i in south) / len(south)
            if abs(nr - sr) > 0.6:
                diff += 1
        self.assertGreater(diff, len(seq) * 0.8)                 # the halves wear opposite colours


@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class TugOfWar(unittest.TestCase):
    def test_colours_split_at_the_front(self):
        for name, L in layouts():
            with self.subTest(layout=name):
                fx = EFFECTS["tug_of_war"]
                P = fx.resolve({"fray": 0.0})
                G = geom(L)
                px = L.pixels
                idx = list(range(L.n))
                st, xs = {}, []
                for k in range(200):
                    t = k / 20
                    c = fx.fn(t, Ctx(L, idx, t, 0.05 if k else 0.0, 120.0, {}, None, t * 2), P, st)
                    xs.append(st["X"])
                    if k % 10:
                        continue
                    X = st["X"]
                    for i in top_set(G):
                        if abs(px[i].x - X) < 3.0 or any(abs(px[i].x - w[1]) < 4.5 for w in st["waves"]):
                            continue
                        north = c[i][0] > c[i][2]
                        self.assertEqual(north, px[i].x > X, (t, i, X))
                self.assertGreater(max(xs) - min(xs), 4.0)                   # the front moves

    def test_celebrate_north_takes_the_house(self):
        for name, L in layouts():
            with self.subTest(layout=name):
                seq = frames(scene("tug_of_war", celebrate=True, winner="north"), L, 8.0)
                won = [t for t, c in seq if all(c[i][0] > 2 * c[i][2] + 0.05 for i in range(L.n))]
                self.assertTrue(won)
                self.assertLessEqual(won[0], 2.5)
                fl = [t for t, c in seq if all(min(c[i]) > 0.95 for i in range(L.n))]
                self.assertTrue(fl and fl[0] > won[0])                       # then the white flash
                last = seq[-1][1]                                            # and back to a contest
                self.assertTrue(any(c[2] > c[0] for c in last))

    def test_nobody_never_ends(self):
        L = owner()
        seq = frames(scene("tug_of_war", celebrate=True), L, 4.0, fps=10)
        self.assertTrue(all(any(c[2] > c[0] for c in cols) and any(c[0] > c[2] for c in cols) for _, cols in seq))

    def test_music_shoves_on_every_fourth_beat(self):
        L = owner()
        fx = EFFECTS["tug_of_war"]
        P = fx.resolve({})
        idx = list(range(L.n))
        st, launched = {}, []
        for k in range(160):
            t = k / 20
            n0 = len(st.get("waves", []))
            fx.fn(t, Ctx(L, idx, t, 0.05 if k else 0.0, 120.0, {}, A.synthetic(t, 120), t * 2), P, st)
            if len(st["waves"]) > n0:
                launched.append(t)
        self.assertTrue(launched)
        self.assertTrue(all(abs((t * 2) % 4) < 0.15 for t in launched), launched)


@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class Presets(unittest.TestCase):
    def test_all_four_runs_and_the_stranger(self):
        L = tipped()
        for pid in PRESETS:
            with self.subTest(preset=pid):
                d = json.loads((ROOT / "presets" / f"{pid}.json").read_text())
                sc = Scene.from_dict(d)
                lit = set()
                for k in range(240):
                    c = sc.render(k / 20, L)
                    for r in L.runs:
                        if r.name not in lit and max(max(c[p.i]) for p in r.pixels) > 0.05:
                            lit.add(r.name)
                self.assertEqual(lit, {"Eaves", "Peak", "Accent", "Tip"})
                S = stranger()
                sc = Scene.from_dict(d)
                self.assertTrue(any(max(max(c) for c in sc.render(k / 10, S)) > 0.02 for k in range(8)))

    def test_deterministic(self):
        for name, L in layouts():
            for pid in PRESETS:
                with self.subTest(layout=name, preset=pid):
                    d = json.loads((ROOT / "presets" / f"{pid}.json").read_text())
                    a, b = Scene.from_dict(d), Scene.from_dict(d)
                    for k in range(60):
                        self.assertEqual(a.render(k / 10, L), b.render(k / 10, L))

    def test_render_cost(self):
        L = tipped()
        for pid in PRESETS:
            with self.subTest(preset=pid):
                sc = Scene.from_dict(json.loads((ROOT / "presets" / f"{pid}.json").read_text()))
                sc.render(0.0, L)
                ts = []
                for k in range(1, 201):
                    t0 = time.perf_counter()
                    sc.render(k / 20, L)
                    ts.append(time.perf_counter() - t0)
                self.assertLess(sum(ts) / len(ts), 0.006)                     # 3 ms target; slack for busy CI
                self.assertLess(sorted(ts)[-3], 0.016)


# ---------------------------------------------------------------------- review fixes
def lum(c):
    """Light as it leaves the bulb (output gamma 2.8), 0..1."""
    return (c[0] ** 2.8 + c[1] ** 2.8 + c[2] ** 2.8) / 3.0


def run_light(seq, L, lo, hi):
    """Average light per run over lo <= t < hi."""
    out = {}
    for r in L.runs:
        ii = [p.i for p in r.pixels]
        vals = [sum(lum(c[i]) for i in ii) / len(ii) for t, c in seq if lo <= t < hi]
        out[r.name] = sum(vals) / max(1, len(vals))
    return out


def flat():
    return Layout([Run("a", "Roof", 50, geometry=[[0, 0, 0], [49, 49, 0]])], [])


@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class Brilliance(unittest.TestCase):
    def test_the_drop_is_brighter_than_the_end_of_the_build_on_every_run(self):
        L = tipped()
        for pid in ("build-and-drop", "new-years-build-and-drop"):
            with self.subTest(preset=pid):
                d = json.loads((ROOT / "presets" / f"{pid}.json").read_text())
                d["layers"][0]["params"]["start_bar"] = 17          # the build's last third
                seq = frames(Scene.from_dict(d), L, 24.0)
                build = run_light(seq, L, 6.0, 7.5)                 # the last beats before the silence
                drop = run_light(seq, L, 8.4, 24.0)
                for run in ("Eaves", "Peak", "Accent", "Tip"):
                    self.assertGreater(drop[run], build[run] * 1.15, (run, build, drop))
                self.assertGreater(drop["Eaves"], 0.15, drop)
                self.assertGreater(drop["Peak"], 0.2, drop)

    def test_the_groove_is_lit_so_the_build_can_pull_the_floor_out(self):
        L = tipped()
        seq = frames(scene("build_drop", colors=pg.PARTY5, start_bar=1), L, 16.0, fps=10)
        g = run_light(seq, L, 0.0, 16.0)
        self.assertGreater(g["Eaves"], 0.08, g)
        self.assertGreater(g["Accent"], 0.05, g)
        self.assertGreater(g["Tip"], 0.05, g)
        self.assertGreater(g["Peak"], 0.003, g)                    # the zigzag's bottom row breathes
        seq = frames(scene("build_drop", start_bar=17), L, 7.0, fps=10)
        self.assertLess(run_light(seq, L, 6.0, 7.0)["Accent"], 0.002)   # drained to black

    def test_chases_never_alias_at_any_frame_rate_the_governor_uses(self):
        for bpm in (80, 120, 150, 180, 220):
            for stage in range(4):
                speed, spacing = pg._chase_speed(stage, 60.0 / bpm)
                self.assertLessEqual(speed / spacing, 0.25 * 12 + 1e-9, (bpm, stage))
                self.assertGreater(speed, 0)
        speeds = [pg._chase_speed(k, 0.5)[0] for k in range(3)]
        self.assertEqual(speeds, sorted(speeds))                    # the build speeds up

    def test_the_tip_flicker_steps_at_most_8_times_a_second(self):
        L = tipped()
        G = geom(L)
        for bpm in (120, 180):
            seq = frames(scene("build_drop", start_bar=20), L, 2.0, fps=20, bpm=bpm)
            spb = 60.0 / bpm
            pats = [tuple(round(max(c[i]), 2) for i in G["crown"]) for t, c in seq if 2 * spb <= t < 4 * spb - 0.5 * spb]
            changes = sum(a != b for a, b in zip(pats, pats[1:]))
            secs = len(pats) / 20.0
            self.assertGreater(changes, 0)
            self.assertLessEqual(changes / secs, 8.5, (bpm, changes, secs))

    def test_call_and_response_keeps_the_peak_alive_between_tuttis(self):
        L = tipped()
        peak = [p.i for p in L.run("Peak").pixels]
        seq = frames(scene("call_response", start_bar=1), L, 6.0)
        lv = [max(lum(c[i]) for i in peak) for t, c in seq]
        self.assertGreater(min(lv), 0.03)                           # never dark
        self.assertGreater(max(lv), 0.15)                           # and the stabs echo in it

    def test_stadium_wave_house_is_lit_through_the_laps(self):
        L = tipped()
        G = geom(L)
        fx = EFFECTS["stadium_wave"]
        P = fx.resolve({"use_scores": False})
        laps, t_laps = pg._laps(G, P)
        seq = frames(scene("stadium_wave", use_scores=False), L, t_laps, fps=10)
        g = run_light(seq, L, 0.0, t_laps)
        for run in ("Eaves", "Peak", "Accent"):
            self.assertGreater(g[run], 0.08, g)
        top = sorted(top_set(G))
        gaps, run_ = [], 0
        for t, c in seq:
            band = sum(c[i][0] > 0.6 and c[i][2] < 0.5 for i in top)
            run_ = run_ + 1 if band == 0 else 0
            gaps.append(run_)
        self.assertLessEqual(max(gaps) / 10.0, 1.0)                  # waves follow each other closely
        widest = max(sum(c[i][0] > 0.6 and c[i][2] < 0.5 for i in top) for t, c in seq)
        self.assertGreaterEqual(widest, len(top) / 5)               # the band is a good part of the house


@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class OnTheHouse(unittest.TestCase):
    """The engine's clock is time since it started, not since the preset came on."""

    def test_presets_open_where_they_say_whenever_they_come_on(self):
        L = owner()
        for pid in ("build-and-drop", "call-and-response", "broncos-stadium-wave", "broncos-tug-of-war"):
            with self.subTest(preset=pid):
                d = json.loads((ROOT / "presets" / f"{pid}.json").read_text())
                a = frames(Scene.from_dict(d), L, 3.0, t0=0.0)
                b = frames(Scene.from_dict(d), L, 3.0, t0=1000.0)

                off = sum(max(abs(u - v) for u, v in zip(p, q)) > 0.02
                          for (_, x), (_, y) in zip(a, b) for p, q in zip(x, y))
                self.assertLess(off / (len(a) * L.n), 0.01)   # the same show (a spark on a float edge aside)
                c2 = frames(Scene.from_dict(d), L, 3.0, t0=1001.25)   # off the bar: keep the beat phase
                self.assertTrue(any(max(max(x) for x in c) > 0.3 for _, c in c2))

    def test_no_white_flash_when_it_comes_on_mid_drop(self):
        L = owner()
        seq = frames(scene("build_drop", start_bar=24), L, 1.5)
        self.assertFalse(any(all(min(c[i]) > 0.95 for i in range(L.n)) for _, c in seq))

    def test_start_bar_counts_within_the_loop(self):
        L = owner()
        a = frames(scene("build_drop", loop_bars="16", start_bar=20), L, 2.0, fps=10)
        b = frames(scene("build_drop", loop_bars="16", start_bar=4), L, 2.0, fps=10)
        self.assertTrue(all(x == y for (_, x), (_, y) in zip(a, b)))

    def test_cheer_keeps_its_white_frames_at_every_frame_rate(self):
        L = owner()
        for fps in (20, 15, 12):
            with self.subTest(fps=fps):
                seq = frames(scene("stadium_wave", celebrate=True, use_scores=False), L, 6.0, fps=fps)
                whites = sum(all(min(c[i]) > 0.95 for i in range(L.n)) for t, c in seq)
                self.assertGreaterEqual(whites, 13)
                self.assertLessEqual(whites, 15)


class AnyTarget(unittest.TestCase):
    def test_single_chain_targets_never_go_dark_for_a_bar(self):
        cases = [("flat", flat(), None)]
        if OWNER.exists():
            cases += [("eaves", owner(), "Eaves"), ("porch", owner(), "Porch")]
        for name, L, target in cases:
            with self.subTest(target=name):
                sc = Scene.from_dict({"layers": [{"effect": "call_response", "params": {"start_bar": 1},
                                                  "target": target or "all"}]})
                seq = frames(sc, L, 8.0)
                for bar in range(4):
                    lv = max(max(max(x) for x in c) for t, c in seq if bar * 2 + 1.15 <= t < bar * 2 + 2)
                    self.assertGreater(lv, 0.3, (bar, lv))

    def test_tiny_targets_light(self):
        L = owner() if OWNER.exists() else flat()
        for name in NAMES:
            for idx in ([5], [5, 6]):
                with self.subTest(effect=name, bulbs=len(idx)):
                    fx = EFFECTS[name]
                    P = fx.resolve({"use_scores": False} if "use_scores" in [p.name for p in fx.params] else {})
                    st, cache, lit = {}, {}, 0
                    for k in range(160):
                        t = k / 20
                        c = fx.fn(t, Ctx(L, idx, t, 0.05 if k else 0.0, 120.0, cache, None, t * 2), P, st)
                        lit += any(max(c[i]) > 0.05 for i in idx)
                        self.assertFalse(any(max(c[i]) > 0 for i in range(L.n) if i not in idx))
                    self.assertGreater(lit, 40, lit)

    def test_odd_clocks(self):
        Ls = [("flat", flat())] + ([("tip", tipped())] if OWNER.exists() else [])
        for lname, L in Ls:
            for name in NAMES:
                for tname, ts in (("backwards", [5 - k / 20 for k in range(100)]),
                                  ("big steps", [k * 3.7 for k in range(40)]), ("stalled", [1.0] * 20)):
                    with self.subTest(layout=lname, effect=name, clock=tname):
                        fx = EFFECTS[name]
                        P = fx.resolve({})
                        st, cache, prev = {}, {}, None
                        idx = list(range(L.n))
                        for t in ts:
                            dt = 0.0 if prev is None else t - prev
                            prev = t
                            c = fx.fn(t, Ctx(L, idx, t, dt, 120.0, cache, None, t * 2), P, st)
                            for px in c:
                                for v in px:
                                    self.assertTrue(0.0 <= v <= 1.0, (t, px))


if __name__ == "__main__":
    unittest.main()
