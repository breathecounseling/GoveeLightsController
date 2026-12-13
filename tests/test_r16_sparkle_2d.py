"""Polish pass (Dec 2026): sparkle that glints, 2D effects in the street field, depth.

Sparkle & glitter: glints snap on and fade slowly, most flash below full and about one in
fourteen is a white highlight that lingers; glitter swells drift across the house.
Across the house (2D): ripple, sweep, bursts and plasma use the house's true proportions
(a ring is round) and place the Accent, whose bulbs point down, a little further back.
"""
from __future__ import annotations

import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from goveelights import sparkle, street  # noqa: E402
from goveelights.effects import EFFECTS, dist_from_center  # noqa: E402
from goveelights.fx import FX, Ctx  # noqa: E402
from goveelights.layout import Layout, Run  # noqa: E402
from goveelights.scene import Scene  # noqa: E402


def house():
    from preview import default_layout_file, house_layout
    from goveelights import addrun
    return addrun.layout_with_tip(house_layout(default_layout_file()), visible=12)


def line(n=60, name="Eaves"):
    return Layout([Run(mac="A", name=name, count=n)])


class GlintShape(unittest.TestCase):
    def trace(self, i, seed, rate=0.5, attack=0.03, decay=0.25, T=200.0, dt=0.01):
        return [sparkle.glint_star(i, k * dt, rate, attack, decay, seed) for k in range(int(T / dt))]

    def test_fast_attack_slow_decay(self):
        tr = self.trace(3, 7)
        rises, falls = [], []
        k = 1
        while k < len(tr) - 1:
            if tr[k][0] > 0.3 and tr[k][0] >= tr[k - 1][0] and tr[k][0] >= tr[k + 1][0]:
                pk = tr[k][0]
                a = k
                while a > 0 and tr[a][0] > pk * 0.1 and tr[a][1] == tr[k][1]:
                    a -= 1
                b = k
                while b < len(tr) - 1 and tr[b][0] > pk * 0.1 and tr[b][1] == tr[k][1]:
                    b += 1
                rises.append(k - a)
                falls.append(b - k)
                k = b
            k += 1
        self.assertGreater(len(rises), 20)
        self.assertLess(sum(rises) / len(rises) * 4, sum(falls) / len(falls))

    def test_highlights_are_rare_full_and_linger(self):
        peaks = {}
        for i in range(40):
            for g, key, hot in self.trace(i, 11, T=60.0, dt=0.02):
                if g > peaks.get((i, key), (0, False))[0]:
                    peaks[(i, key)] = (g, hot)
        seen = [(g, h) for g, h in peaks.values() if g > 0.3]      # glints seen whole
        hots = [g for g, h in seen if h]
        plain = [g for g, h in seen if not h]
        share = len(hots) / len(seen)
        self.assertTrue(0.03 < share < 0.13, share)
        self.assertGreater(sorted(hots)[len(hots) // 5], 0.9)      # highlights hit full
        self.assertLess(sum(plain) / len(plain), 0.85)           # ordinary glints vary below full
        self.assertEqual(sparkle.glint_star(5, 12.3, 0.5, 0.03, 0.25, 4), sparkle.glint_star(5, 12.3, 0.5, 0.03, 0.25, 4))

    def test_swell_is_slow_and_bounded(self):
        vals = [sparkle.swell(x, t, 4) for x in range(0, 90, 3) for t in range(0, 600, 7)]
        self.assertGreaterEqual(min(vals), 0.4 - 1e-9)
        self.assertLessEqual(max(vals), sparkle.SWELL_MAX + 1e-9)
        self.assertGreater(max(vals) - min(vals), 0.6)
        self.assertLess(abs(sparkle.swell(10, 30.0, 4) - sparkle.swell(10, 30.1, 4)), 0.02)


class Glitter(unittest.TestCase):
    def frames(self, L, P, ts):
        e = EFFECTS["glitter"]
        R = e.resolve(P)
        return [[e.fn(t, p, R) for p in L.pixels] for t in ts]

    def test_highlights_go_white_even_with_a_gold_sparkle(self):
        L = line(80)
        P = {"colors": ["#ff8000"], "sparkle": "#ffc040", "whiteness": 0.3, "level": 0, "shimmer": 0,
             "density": 1.5}
        whitest = max(min(c) for f in self.frames(L, P, [k / 20 for k in range(400)]) for c in f)
        self.assertGreater(whitest, 0.7)       # blue channel of a highlight: white, not gold

    def test_sparkle_swells_across_the_house(self):
        L = line(90)
        P = {"colors": ["#ffffff"], "level": 0, "shimmer": 0, "density": 0.8, "bloom": 0}
        lit = [0] * 90
        for f in self.frames(L, P, [k / 10 for k in range(600)]):
            for i, c in enumerate(f):
                lit[i] += max(c) > 0.3
        thirds = [sum(lit[k * 30:(k + 1) * 30]) for k in range(3)]
        self.assertGreater(max(thirds), 1.15 * min(thirds))       # some stretches sparkle more

    def test_downward_run_glints_softer(self):
        # the same bulbs hung twice: once on the roof edge, once pointing down at the porch
        geo = [[0, 0, 0], [59, 59, 0]]
        L = Layout([Run(mac="A", name="Eaves", count=60, geometry=geo),
                    Run(mac="B", name="Accent", count=60, geometry=geo)])
        e = EFFECTS["glitter"]
        R = e.resolve({"colors": ["#ffffff"], "level": 0, "shimmer": 0, "density": 0.6, "bloom": 0})
        on = {"Eaves": 0, "Accent": 0}
        lit = {"Eaves": 0, "Accent": 0}
        prev = [0.0] * len(L.pixels)
        for k in range(1200):                                   # 60 s at 20 fps
            for j, p in enumerate(L.pixels):
                v = max(e.fn(k / 20, p, R))
                if v > 0.3:
                    lit[p.run] += 1
                    if prev[j] <= 0.3:
                        on[p.run] += 1
                prev[j] = v
        self.assertLess(on["Accent"], 0.85 * on["Eaves"])               # fewer glints
        self.assertGreater(lit["Accent"] / on["Accent"], 1.2 * lit["Eaves"] / on["Eaves"])  # longer fades

    def test_depth_follows_the_run_role_before_its_name(self):
        self.assertEqual(street.depth(line(5, "Accent").pixels[0]), 1.0)
        self.assertEqual(street.depth(line(5, "Eaves").pixels[0]), 0.0)
        self.assertEqual(street.depth(line(5, "Porch lights").pixels[0]), 1.0)
        # a run added "at the porch" points down whatever it is called
        L = Layout([Run(mac="A", name="Lights 3", count=5, role="porch")])
        self.assertEqual(street.depth(L.pixels[0]), 1.0)
        # a roofline run named after the garage hangs on the roof edge, pointing out
        L = Layout([Run(mac="A", name="Garage roof", count=5, role="roofline")])
        self.assertEqual(street.depth(L.pixels[0]), 0.0)
        # the house's Tip continues the Peak: on the roof edge
        H = house()
        tip = [p for p in H.pixels if p.ext]
        self.assertTrue(tip)
        self.assertTrue(all(street.depth(p) == 0.0 for p in tip))
        self.assertTrue(all(street.depth(p) == 1.0 for p in H.pixels if p.run == "Accent"))

    def test_old_parameters_still_resolve(self):
        for name in ("glitter", "sparkle", "twinkle", "shimmer", "ripple", "sweep", "plasma", "aurora", "bursts"):
            e = EFFECTS[name]
            R = e.resolve({"speed": 3, "scale": 10, "colors": ["#ff0000", "#00ff00"]})
            L = line(10)
            for p in L.pixels:
                c = e.fn(1.0, p, R)
                self.assertEqual(len(c), 3)
        self.assertEqual(EFFECTS["plasma"].resolve({})["contrast"], 0.5)


class GlitterFX(unittest.TestCase):
    def test_fx_highlights_and_bloom(self):
        L = line(60)
        P = FX["glitter"].resolve({"density": 1.0, "sparkle": "#ffb000", "whiteness": 0.2, "base": 0.5})
        frame = [(1.0, 0.0, 0.0)] * 60
        best = 0.0
        for k in range(300):
            ctx = Ctx(L, list(range(60)), k / 20, 0.05)
            out = FX["glitter"].fn(frame, ctx, P, {})
            best = max(best, max(c[2] for c in out))
        self.assertGreater(best, 0.5)          # a highlight adds blue: white, not gold-on-red


class Sparkle(unittest.TestCase):
    def test_flash_blooms_and_rises(self):
        L = line(100)
        e = EFFECTS["sparkle"]
        R = e.resolve({"rate": 3, "decay": 0.4, "seed": 3})
        lit_n = 0
        for k in range(200):
            f = [e.fn(k / 20, p, R) for p in L.pixels]
            for i in range(1, 99):
                if f[i][0] > 0.6 and 0 < f[i - 1][0] < f[i][0] and 0 < f[i + 1][0] < f[i][0]:
                    lit_n += 1
        self.assertGreater(lit_n, 10)


class Twinkle(unittest.TestCase):
    def test_quick_rise_long_fade(self):
        L = line(1)
        p = L.pixels[0]
        e = EFFECTS["twinkle"]
        R = e.resolve({"colors": ["#ff0000"], "density": 1.0, "duration": 2.0, "seed": 1})
        vals = [e.fn(k / 100, p, R)[0] for k in range(1000)]
        # within one twinkle the peak comes before the middle
        ups = sum(1 for a, b in zip(vals, vals[1:]) if b > a + 1e-6)
        downs = sum(1 for a, b in zip(vals, vals[1:]) if b < a - 1e-6)
        self.assertGreater(downs, ups * 1.6)


class StreetField(unittest.TestCase):
    def test_rings_are_round(self):
        L = house()
        P = {"center_x": 0.5, "center_y": 0.5}
        for p in L.pixels:
            dx, dy, d = dist_from_center(p, P)
            if street.depth(p) == 0:
                self.assertAlmostEqual(d, math.hypot(dx, dy))
                self.assertAlmostEqual(dy, p.sy - 0.5 * p.spany)    # no stretching of heights

    def test_a_ring_reaches_the_accent_later(self):
        # the same bulbs hung twice; the Accent copy points down, so it sits further back
        geo = [[0, 0, 0], [39, 39, 0]]
        L = Layout([Run(mac="A", name="Eaves", count=40, geometry=geo),
                    Run(mac="B", name="Accent", count=40, geometry=geo)])
        e = EFFECTS["ripple"]
        R = e.resolve({"colors": ["#ffffff"], "wavelength": 100, "sharpness": 4, "speed": 8,
                       "center_x": 0.5, "center_y": 0.5})
        arrive = {}
        for k in range(1, 400):
            t = k / 50
            for p in L.pixels:
                if (p.run, p.local) not in arrive and max(e.fn(t, p, R)) > 0.97:
                    arrive[(p.run, p.local)] = t
        for j in (5, 15, 20, 25, 35):
            self.assertGreater(arrive[("Accent", j)], arrive[("Eaves", j)] + 0.02, j)

    def test_burst_is_born_white(self):
        L = line(60)
        e = EFFECTS["bursts"]
        R = e.resolve({"colors": ["#ff0000"], "interval": 5, "life": 2, "seed": 1})
        early = max((e.fn(5.05, p, R) for p in L.pixels), key=lambda c: c[0])
        late = max((e.fn(6.0, p, R) for p in L.pixels), key=lambda c: c[0])
        self.assertGreater(early[2], 0.4)       # white-hot: blue in a red burst
        self.assertLess(late[2], late[0] * 0.5)  # cooled into its red

    def test_aurora_curtains_light_every_run(self):
        L = house()
        sc = Scene.from_dict(json.loads((ROOT / "presets" / "northern-lights.json").read_text()))
        runs = {}
        for k in range(0, 600, 20):
            cols = sc.render(k / 10, L)
            for p, c in zip(L.pixels, cols):
                runs[p.run] = max(runs.get(p.run, 0.0), max(c))
        for r in ("Eaves", "Peak", "Accent"):
            self.assertGreater(runs[r], 0.4, r)

    def test_apex_ripples_cross_the_whole_house(self):
        L = house()
        sc = Scene.from_dict(json.loads((ROOT / "presets" / "apex-ripples.json").read_text()))
        cols = sc.render(5.0, L)
        for r in ("Eaves", "Peak", "Accent"):
            self.assertGreater(max(max(c) for p, c in zip(L.pixels, cols) if p.run == r), 0.6, r)
        self.assertTrue(any(max(c) > 0.3 for p, c in zip(L.pixels, cols) if p.ext))      # the Tip too
        # between the rings the house keeps its shape: every bulb glows, as lit at gamma 2.8
        for k in range(0, 100, 7):
            cols = sc.render(k / 10, L)
            self.assertGreater(min(max(c) ** 2.8 for c in cols), 0.07, k)

    def test_sheens_sweep_across_the_house(self):
        L = house()
        eaves = [p for p in L.pixels if p.run == "Eaves"]
        for pid in ("golden-shimmer", "winter-elegance", "sequin-wave"):
            d = json.loads((ROOT / "presets" / f"{pid}.json").read_text())
            lay = next(l for l in d["layers"] if l["effect"] in ("shimmer", "sequins"))
            e = EFFECTS[lay["effect"]]
            P = dict(lay["params"], seed=1)
            if lay["effect"] == "shimmer":
                P.update(density=0, flicker=0)
            else:
                P.update(ragged=0)
            R = e.resolve(P)
            v = R["speed"]
            # where the sheen (or the brush's newest flips) is, frame by frame, across the house
            xs = []
            for k in range(40):
                t = 2.0 + k * 0.25
                vals = [max(e.fn(t, p, R)) for p in eaves]
                xs.append(eaves[max(range(len(eaves)), key=vals.__getitem__)].sx)
            steps = [b - a for a, b in zip(xs, xs[1:])]
            ahead = sum(1 for s in steps if 0 < s * (1 if v > 0 else -1) < abs(v))
            self.assertGreater(ahead, 0.7 * len(steps), (pid, xs))


if __name__ == "__main__":
    unittest.main()


class Findings(unittest.TestCase):
    """Review fixes: the glint store stays small; aurora keeps every colour it is given."""

    def test_glint_store_stays_small_through_a_long_shimmer(self):
        L = house()
        sc = Scene.from_dict(json.loads((ROOT / "presets" / "golden-shimmer.json").read_text()))
        sparkle._events.clear()
        most = 0
        for k in range(600):                                    # 60 s at 10 fps
            sc.render(k / 10, L)
            most = max(most, len(sparkle._events))
        self.assertLess(most, 5 * len(L.pixels))

    @staticmethod
    def _seen(cols_given, frames):
        """For each given colour, how close any bulb's hue came to it over the frames."""
        best = [9.0] * len(cols_given)
        for f in frames:
            for c in f:
                m = max(c)
                if m < 0.2:
                    continue
                n = (c[0] / m, c[1] / m, c[2] / m)
                for j, g in enumerate(cols_given):
                    gm = max(g)
                    d = sum(abs(a - b / gm) for a, b in zip(n, g))
                    if d < best[j]:
                        best[j] = d
        return best

    def test_aurora_shows_every_colour_it_is_given(self):
        from goveelights.color import hex_to_rgb
        L = house()
        d = json.loads((ROOT / "presets" / "northern-lights.json").read_text())
        given = next(l for l in d["layers"] if l["effect"] == "aurora")["params"]["colors"]
        self.assertEqual(len(given), 4)
        sc = Scene.from_dict(d)
        frames = [sc.render(k / 2, L) for k in range(120)]       # 60 s
        best = self._seen([hex_to_rgb(h) for h in given], frames)
        for h, b in zip(given, best):
            self.assertLess(b, 0.35, (h, best))

    def test_aurora_drops_only_a_last_colour_that_repeats_the_first(self):
        e = EFFECTS["aurora"]
        L = house()
        own = ["#ff0000", "#00ff00", "#0000ff", "#ffff00"]
        R = e.resolve({"colors": own})
        frames = [[e.fn(k / 2, p, R) for p in L.pixels] for k in range(120)]
        from goveelights.color import hex_to_rgb
        best = self._seen([hex_to_rgb(h) for h in own], frames)
        self.assertLess(max(best), 0.35, best)
        # the default list closes its loop with a near-repeat of its first colour: left out
        from goveelights.effects import aurora_colors
        self.assertEqual(len(aurora_colors(e.resolve({})["colors"])), 3)
        self.assertEqual(len(aurora_colors(R["colors"])), 4)
