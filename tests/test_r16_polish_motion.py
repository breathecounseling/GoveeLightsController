"""Polish pass on the effects along the lights, physics, weather and texture & time
(Dec 2026): smooth sub-bulb motion, light-correct crossfades, vivid gradients, falling
snowflakes, lightning that lights one stretch of the whole house, and every effect of
those groups behaving with dead bulbs and with the Tip."""
import colorsys
import math
import unittest

from goveelights import color
from goveelights.color import hex_to_rgb, lerp, mix_light, mix_vivid, palette, palette_vivid
from goveelights.effects import EFFECTS
from goveelights.fx import Ctx
from goveelights.layout import Layout, Run

from test_rack import house

GROUPS = ("Along the lights", "Physics", "Weather", "Texture & time")
GAMMA = 2.8


def light(c):
    """Total light a bulb gives for an effect colour (after the boxes' gamma)."""
    return sum(v ** GAMMA for v in c)


def px_fn(name, params=None):
    eff = EFFECTS[name]
    P = eff.resolve(params or {})
    return eff.fn, P


class Helpers(unittest.TestCase):
    def test_hash_memo_gives_the_same_values_and_survives_a_clear(self):
        args = [(1, 2, 3), (7,), (5, -3, 91), (1 << 30, 4, 2, 1)]
        want = [color._hash01(a) for a in args]
        color._HASH_MEMO.clear()
        self.assertEqual([color.hash01(*a) for a in args], want)
        self.assertEqual([color.hash01(*a) for a in args], want)     # from the memo
        old = color._HASH_MEMO_MAX
        try:
            color._HASH_MEMO_MAX = 2
            color._HASH_MEMO.clear()
            self.assertEqual([color.hash01(*a) for a in reversed(args)], want[::-1])
            self.assertLessEqual(len(color._HASH_MEMO), 2)
        finally:
            color._HASH_MEMO_MAX = old

    def test_mix_light_keeps_the_light_of_a_red_green_fade(self):
        red, green = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
        self.assertEqual(mix_light(red, green, 0), red)
        self.assertEqual(mix_light(red, green, 1), green)
        plain = lerp(red, green, 0.5)
        mid = mix_light(red, green, 0.5)
        self.assertAlmostEqual(light(mid), 1.0, places=6)            # as much light as either end
        self.assertLess(light(plain), 0.3)                           # the old dim olive dip
        for f in (0.1, 0.3, 0.7, 0.9):
            self.assertAlmostEqual(light(mix_light(red, green, f)), 1.0, places=6)

    def test_mix_vivid_goes_round_the_wheel_and_stays_rich(self):
        blue, orange = hex_to_rgb("#0040ff"), hex_to_rgb("#ff8000")
        mid = mix_vivid(blue, orange, 0.5)
        h, s, v = colorsys.rgb_to_hsv(*mid)
        self.assertGreater(s, 0.95)
        self.assertGreater(v, 0.95)
        self.assertTrue(0.8 < h < 0.99, h)                           # magenta side, not green
        ph, ps, pv = colorsys.rgb_to_hsv(*lerp(blue, orange, 0.5))
        self.assertLess(ps, 0.6)                                     # the straight mix is greyish
        # a fade to white or black keeps the colour's own hue
        for end in ((1.0, 1.0, 1.0), (0.0, 0.0, 0.0)):
            hh, _, _ = colorsys.rgb_to_hsv(*mix_vivid(hex_to_rgb("#ff2000"), end, 0.5))
            self.assertAlmostEqual(hh, colorsys.rgb_to_hsv(*hex_to_rgb("#ff2000"))[0], places=6)
        cols = [blue, orange, (0.0, 1.0, 0.3)]
        for f in (0.0, 1 / 3, 2 / 3):
            self.assertTrue(all(abs(a - b) < 1e-9 for a, b in zip(palette_vivid(cols, f), palette(cols, f))))


class AlongTheLights(unittest.TestCase):
    def setUp(self):
        self.L = house()
        self.eaves = [p for p in self.L.pixels if p.run == "Eaves"]

    def test_comet_head_glides_onto_the_next_bulb(self):
        fn, P = px_fn("comet", {"speed": 5, "tail": 10, "axis": "run", "color": "#ffffff",
                               "tail_color": "#ffffff"})
        p = self.eaves[40]
        vals = []
        for k in range(21):                 # the head moves from 39 to 40 in 20 steps
            P["_travel"] = 39.0 + k / 20
            vals.append(max(fn(0.0, p, P)))
        self.assertEqual(vals[0], 0.0)
        self.assertEqual(vals[-1], 1.0)
        self.assertTrue(all(b >= a for a, b in zip(vals, vals[1:])), vals)   # brightens, no pop
        self.assertTrue(any(0.2 < v < 0.8 for v in vals))

    def test_fast_comet_head_is_a_streak_not_a_hop(self):
        fn, P = px_fn("comet", {"speed": 50, "tail": 20, "axis": "run", "color": "#ffffff",
                               "tail_color": "#000000"})
        P["_travel"] = 50.0
        full = [max(fn(0.0, q, P)) for q in self.eaves[48:51]]   # 50 bulbs/s = 2.5 bulbs a frame
        self.assertEqual(full, [1.0, 1.0, 1.0])
        self.assertLess(max(fn(0.0, self.eaves[46], P)), 0.9)    # then the tail

    def test_comet_without_room_ahead_is_unchanged(self):
        # a tail as long as the gap between comets: no glow ahead (it would fight the tail)
        fn, P = px_fn("comet", {"speed": 5, "tail": 96, "axis": "run"})
        P["_travel"] = 10.3
        self.assertLess(max(fn(0.0, self.eaves[11], P)), 0.01)    # the faint end of the tail

    def test_scanner_afterglow(self):
        fn, P = px_fn("scanner", {"width": 2, "speed": 10, "axis": "run", "color": "#ff0000"})
        self.assertGreater(P["trail"], 0)
        p = self.eaves[30]
        P["_travel"] = 35.0                        # the eye passed bulb 30 half a second ago
        glow = fn(0.0, p, P)[0]
        self.assertGreater(glow, 0.2)
        P["_travel"] = 45.0                        # 1.5 s ago: fading out
        self.assertLess(fn(0.0, p, P)[0], glow)
        P["_travel"] = 20.0                        # not got there yet: dark
        self.assertEqual(fn(0.0, p, P)[0], 0.0)
        fn, P = px_fn("scanner", {"width": 2, "speed": 10, "axis": "run", "trail": 0})
        P["_travel"] = 35.0
        self.assertEqual(fn(0.0, p, P), P["background"])           # trail 0: the old eye only

    def test_alternate_crossfade_does_not_dip(self):
        fn, P = px_fn("alternate", {"colors": ["#ff0000", "#00ff00"], "period": 2, "fade": 1})
        p = self.eaves[0]
        for t in (1.0, 1.25, 1.5, 1.75, 1.99):
            self.assertGreater(light(fn(t, p, P)), 0.95, t)

    def test_gradient_vivid_and_straight(self):
        fn, P = px_fn("gradient", {"colors": ["#0040ff", "#ff8000"], "length": 20, "speed": 0})
        self.assertEqual(P["mix"], "vivid")
        p = self.eaves[5]                          # a quarter of the way: between the two
        _, s, v = colorsys.rgb_to_hsv(*fn(0.0, p, P))
        self.assertGreater(s, 0.95)
        fn2, P2 = px_fn("gradient", {"colors": ["#0040ff", "#ff8000"], "length": 20, "speed": 0,
                                     "mix": "straight"})
        self.assertEqual(fn2(0.0, p, P2), palette(P2["colors"], 5 / 20))

    def test_breathe_changes_colour_without_a_jump(self):
        fn, P = px_fn("breathe", {"colors": ["#ff0000", "#0000ff"], "period": 4, "min": 0.4})
        p = self.eaves[0]
        a, b = fn(4.0 - 1e-6, p, P), fn(4.0 + 1e-6, p, P)
        self.assertLess(max(abs(x - y) for x, y in zip(a, b)), 1e-3)
        mid = fn(2.0, p, P)                        # the top of a breath is its own colour
        self.assertAlmostEqual(mid[0], 1.0)
        self.assertAlmostEqual(mid[2], 0.0)


class Weather(unittest.TestCase):
    def setUp(self):
        self.L = house()

    def test_snowflakes_fall_down_the_zigzag(self):
        fn, P = px_fn("snowfall", {"density": 1.5, "fall": 1.0})
        peak = [p for p in self.L.pixels if p.run == "Peak"]
        # find a lit bulb, then follow its column down: the flake is lower a moment later
        seen = 0
        for t10 in range(100, 400):
            t = t10 / 10
            lit = [p for p in peak if fn(t, p, P)[0] > 0.9]
            for p in lit:
                below = [q for q in peak if math.floor(q.sx / 0.7) == math.floor(p.sx / 0.7)
                         and p.sy - 1.2 < q.sy < p.sy - 0.3]
                if below:
                    dt = (p.sy - below[0].sy) / P["fall"]
                    self.assertGreater(fn(t + dt, below[0], P)[0], 0.9)
                    seen += 1
            if seen > 5:
                break
        self.assertGreater(seen, 5)

    def test_raindrops_fall_with_a_streak_above(self):
        fn, P = px_fn("rain", {"density": 2.0})
        peak = [p for p in self.L.pixels if p.run == "Peak"]
        found = 0
        for t20 in range(100, 400):
            t = t20 / 20
            for p in peak:
                if fn(t, p, P)[2] < 0.95:
                    continue
                col = [q for q in peak if math.floor(q.sx / 0.7) == math.floor(p.sx / 0.7)]
                above = [q for q in col if 0.4 < q.sy - p.sy < 1.0]
                below = [q for q in col if 0.4 < p.sy - q.sy < 1.0]
                if above and below:
                    # the streak glows above the head; the head reaches the row below soon
                    self.assertGreater(fn(t, above[0], P)[2], 0.3)
                    self.assertGreater(fn(t + (p.sy - below[0].sy) / 9.0, below[0], P)[2], 0.95)
                    found += 1
            if found > 3:
                break
        self.assertGreater(found, 3)

    def test_snowflakes_are_distinct(self):
        fn, P = px_fn("snowfall", {"density": 1.2, "fall": 1.0})
        peak = [p for p in self.L.pixels if p.run == "Peak"]
        lit = [sum(1 for p in peak if max(fn(t / 4, p, P)) > 0.1) for t in range(40, 120)]
        self.assertLess(sum(lit) / len(lit), 0.25 * len(peak))     # flakes, not a grey haze
        self.assertGreater(max(lit), 2)

    def test_lightning_lights_the_same_stretch_on_every_run(self):
        from goveelights.effects import _strike
        fn, P = px_fn("lightning", {"interval": 8, "seed": 16})
        off, centre, half, flick = _strike(0, 16)
        self.assertTrue(2 <= len(flick) <= 4)
        t = off * 8 + flick[0][0] + 0.01
        by_run = {}
        for p in self.L.pixels:
            if abs(p.nx - centre) < 0.03:
                by_run.setdefault(p.run, []).append(max(fn(t, p, P)))
        self.assertGreaterEqual(len(by_run), 2)
        tops = [max(v) for v in by_run.values()]
        self.assertGreater(min(tops), 0.5)
        self.assertLess(max(tops) - min(tops), 0.1)
        far = [max(fn(t, p, P)) for p in self.L.pixels if abs(p.nx - centre) > half * 2.5]
        if far:
            self.assertLess(max(far), 0.15)
        # between strikes: dark
        quiet = off * 8 + 2.0
        if quiet < 8:
            self.assertEqual(max(max(fn(quiet, p, P)) for p in self.L.pixels), 0.0)


def broken_house_with_tip():
    """The house with a few bulbs marked dead in every run and the Tip on the Peak."""
    from goveelights import addrun
    L = house()
    runs = [Run(mac=r.mac, name=r.name, count=r.count, reverse=r.reverse, hidden=set(r.hidden),
                geometry=r.geometry, dead={5, 6, 40, 41, 77} - set(r.hidden)) for r in L.runs]
    return addrun.layout_with_tip(Layout(runs, L.zone_specs))


class EveryEffectOfTheseGroups(unittest.TestCase):
    """Each effect of the four groups runs 6 s on the house with dead bulbs and the Tip,
    and on the plain house, lighting only its target, with values in range."""

    def run_effect(self, name, L, target):
        eff = EFFECTS[name]
        P = eff.resolve({})
        idx = L.indices(target)
        st, frame = {}, None
        lit = set()
        for k in range(120):
            t = k / 20
            if eff.frame:
                frame = eff.fn(t, Ctx(L, idx, t, 0.0 if k == 0 else 0.05, 120.0, {}), P, st)
                vals = [frame[i] for i in idx]
            else:
                vals = [eff.fn(t, L.pixels[i], P) for i in idx]
            for i, c in zip(idx, vals):
                self.assertEqual(len(c), 3)
                self.assertTrue(all(v == v and -1e-9 <= v <= 1.0 + 1e-6 for v in c), (name, c))
                if max(c) > 0.02:
                    lit.add(i)
        return lit

    def test_all_effects(self):
        names = [n for n, e in EFFECTS.items() if e.group in GROUPS]
        self.assertGreaterEqual(len(names), 20)
        for L in (house(), broken_house_with_tip()):
            tip = {p.i for p in L.pixels if p.mac == "TIP"}
            for name in names:
                with self.subTest(effect=name, tip=bool(tip)):
                    lit = self.run_effect(name, L, "all")
                    if name not in ("lightning",):          # lightning may not strike in 6 s
                        self.assertTrue(lit, name)


if __name__ == "__main__":
    unittest.main()
