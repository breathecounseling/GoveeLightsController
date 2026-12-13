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
        color._HASH_NEW.clear()
        color._HASH_OLD.clear()
        self.assertEqual([color.hash01(*a) for a in args], want)
        self.assertEqual([color.hash01(*a) for a in args], want)     # from the memo
        old = color._HASH_MEMO_MAX
        try:
            color._HASH_MEMO_MAX = 2
            color._HASH_NEW.clear()
            color._HASH_OLD.clear()
            for _ in range(3):
                self.assertEqual([color.hash01(*a) for a in reversed(args)], want[::-1])
                self.assertLessEqual(len(color._HASH_NEW) + len(color._HASH_OLD), 4)
            self.assertEqual(color.hash01(*args[0]), want[0])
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
        red, blue = hex_to_rgb("#ff0000"), hex_to_rgb("#0000ff")
        mid = mix_vivid(red, blue, 0.5)
        h, s, v = colorsys.rgb_to_hsv(*mid)
        self.assertGreater(s, 0.95)
        self.assertGreater(v, 0.95)
        self.assertTrue(0.8 < h < 0.9, h)                            # magenta, the short way round
        _, ps, pv = colorsys.rgb_to_hsv(*lerp(red, blue, 0.5))
        self.assertLess(pv, 0.6)                                     # the straight mix is dim
        # a fade to black keeps the colour's own hue; a fade to white stays in its family
        c = hex_to_rgb("#ff2000")
        hh, _, _ = colorsys.rgb_to_hsv(*mix_vivid(c, (0.0, 0.0, 0.0), 0.5))
        self.assertAlmostEqual(hh, colorsys.rgb_to_hsv(*c)[0], places=6)
        w = mix_vivid(c, (1.0, 1.0, 1.0), 0.5)
        self.assertEqual(max(w), w[0])
        cols = [red, blue, (0.0, 1.0, 0.3)]
        for f in (0.0, 1 / 3, 2 / 3):
            self.assertTrue(all(abs(a - b) < 1e-9 for a, b in zip(palette_vivid(cols, f), palette(cols, f))))

    def test_mix_vivid_never_invents_a_colour_from_whites_pastels_or_opposites(self):
        # warm white to ice blue used to pass through pink-magenta, cream to blue through
        # green: a hue too weak to follow, or no clear way round. These mix as light, so
        # every channel stays between the two ends.
        for a, b in (("#ffb070", "#80c0ff"), ("#fff4e0", "#40a0ff"), ("#ffd080", "#2040ff"),
                     ("#ffffff", "#0000ff"), ("#ffffff", "#2080ff"), ("#0040ff", "#ff8000"),
                     ("#000000", "#30ff60"), ("#a08868", "#4060ff")):
            ca, cb = hex_to_rgb(a), hex_to_rgb(b)
            for k in range(1, 20):
                m = mix_vivid(ca, cb, k / 20)
                for ch in range(3):
                    lo, hi = sorted((ca[ch], cb[ch]))
                    self.assertTrue(lo - 1e-6 <= m[ch] <= hi + 1e-6, (a, b, k, m))
        # rich colours a little more than a third of the wheel apart ease towards the light mix
        # (no sudden switch as a colour is nudged)
        g = hex_to_rgb("#00ff00")
        prev = None
        for hue in range(330, 420, 5):
            other = colorsys.hsv_to_rgb((hue / 1000 + 1 / 3) % 1, 1, 1)
            m = mix_vivid(g, other, 0.5)
            if prev is not None:
                self.assertLess(max(abs(x - y) for x, y in zip(m, prev)), 0.12, hue)
            prev = m

    def test_light_mixing_follows_the_output_gamma(self):
        red, green = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
        self.assertEqual(color.light_gamma(), color.GAMMA)
        with color.output_gamma(1.0):
            self.assertEqual(color.light_gamma(), 1.0)
            # boxes driven linearly: the light mix is the plain mix (no bright yellow flash)
            for x, y in zip(mix_light(red, green, 0.5), (0.5, 0.5, 0.0)):
                self.assertAlmostEqual(x, y)
            self.assertAlmostEqual(color.from_light(0.25), 0.25)
            with color.output_gamma(2.2):
                self.assertEqual(color.light_gamma(), 2.2)
            self.assertEqual(color.light_gamma(), 1.0)
        self.assertEqual(color.light_gamma(), color.GAMMA)
        self.assertAlmostEqual(color.from_light(0.25), 0.25 ** (1 / 2.8))

    def test_the_engine_renders_under_its_own_gamma(self):
        from goveelights.engine import Engine
        from goveelights.output import MemoryOutput
        L = house()
        seen = []
        for g in (1.0, 2.2):
            e = Engine(L, MemoryOutput(), gamma=g)
            e.render = lambda t: (seen.append(color.light_gamma()), [(0.0, 0.0, 0.0)] * len(L.pixels))[1]
            e.tick()
        self.assertEqual(seen, [1.0, 2.2])
        self.assertEqual(color.light_gamma(), color.GAMMA)          # put back afterwards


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
            vals.append(light(fn(0.0, p, P)) / 3)
        self.assertEqual(vals[0], 0.0)
        self.assertAlmostEqual(vals[-1], 1.0)
        self.assertTrue(all(b >= a for a, b in zip(vals, vals[1:])), vals)   # brightens, no pop
        self.assertAlmostEqual(vals[10], 0.5, places=2)              # in light: half way, half lit

    def test_comet_head_gives_steady_light_as_it_moves(self):
        # the light round the head (as the bulbs show it) barely changes as the head moves
        # between bulbs, at any speed: it was a 50-60 % pulse at the rate it crossed bulbs
        n = len(self.eaves)
        for speed, tail, count in ((5, 15, 1), (12, 15, 1), (25, 15, 1), (30, 26, 3), (60, 20, 1)):
            fn, P = px_fn("comet", {"speed": speed, "tail": tail, "count": count, "axis": "run",
                                   "color": "#ffffff", "tail_color": "#2080ff"})
            per = n / count
            sums = []
            for k in range(40):
                P["_travel"] = 30 + k / 20
                tot = 0.0
                for q in self.eaves:
                    d = (P["_travel"] - q.ri) % per
                    if d > per / 2:
                        d -= per
                    tot += max(0.0, 1 - abs(d - 1) / 4) * light(fn(0.0, q, P))
                sums.append(tot)
            m = sum(sums) / len(sums)
            self.assertLess((max(sums) - min(sums)) / m, 0.10, (speed, tail, count))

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
        # the label is true on the bulbs: the glow's light falls by e over `trail` seconds
        P["_travel"] = 30.0 + 10 * 0.5
        l1 = light(fn(0.0, p, P))
        P["_travel"] = 30.0 + 10 * (0.5 + P["trail"])
        self.assertAlmostEqual(light(fn(0.0, p, P)) / l1, math.exp(-1), places=3)
        fn, P = px_fn("scanner", {"width": 2, "speed": 10, "axis": "run", "trail": 0})
        P["_travel"] = 35.0
        self.assertEqual(fn(0.0, p, P), P["background"])           # trail 0: the old eye only

    def test_alternate_crossfade_does_not_dip(self):
        fn, P = px_fn("alternate", {"colors": ["#ff0000", "#00ff00"], "period": 2, "fade": 1})
        p = self.eaves[0]
        for t in (1.0, 1.25, 1.5, 1.75, 1.99):
            self.assertGreater(light(fn(t, p, P)), 0.95, t)

    def test_gradient_vivid_and_straight(self):
        fn, P = px_fn("gradient", {"colors": ["#ff0000", "#0000ff"], "length": 20, "speed": 0})
        self.assertEqual(P["mix"], "vivid")
        p = self.eaves[5]                          # a quarter of the way: between the two
        _, s, v = colorsys.rgb_to_hsv(*fn(0.0, p, P))
        self.assertGreater(s, 0.95)
        self.assertGreater(v, 0.95)
        fn2, P2 = px_fn("gradient", {"colors": ["#ff0000", "#0000ff"], "length": 20, "speed": 0,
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

    def test_every_lightning_flicker_shows_whatever_the_frame_timing(self):
        # a flicker used to fade in 0.06 s, so at 20 fps its shown peak was anything from
        # 43 % to 100 % depending on where the frames fell; now each holds for a frame
        from goveelights.effects import _strike
        fn, P = px_fn("lightning", {"interval": 8, "seed": 16, "color": "#ffffff"})
        for k in range(6):
            off, centre, half, flick = _strike(k, 16)
            p = min(self.L.pixels, key=lambda q: abs(q.nx - centre))
            start = k * 8 + off * 8
            for at, amp in flick:
                peak = light(fn(start + at + 0.0499, p, P))    # its strength, held this long
                for phase in (0.0005, 0.013, 0.029, 0.0495):
                    frames = [start + at + phase - 0.05 * j for j in range(2)]
                    shown = max(light(fn(t, p, P)) for t in frames if t >= start + at)
                    self.assertGreater(shown, 0.99 * peak, (k, phase, at))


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
