"""The Path source (effects_ext/path.py): a light that travels through the parts of the
house in the order picked, along each run's own bulbs (the Peak carries on into the Tip),
then does what it was set to do on arrival; other layers can start the moment it arrives
(scene.py life "after")."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_rack import house  # noqa: E402

from goveelights import addrun  # noqa: E402
from goveelights.effects import EFFECTS, ROUTE_MAX  # noqa: E402
from goveelights.effects_ext import path as P  # noqa: E402
from goveelights.scene import Scene  # noqa: E402

RED = "#ff0000"


def path_scene(**params):
    return Scene.from_dict({"layers": [{"effect": "path", "params": {"colors": [RED], "tail": 0, **params}}]})


def lit(cols):
    return [i for i, c in enumerate(cols) if max(c) > 0.001]


class Route(unittest.TestCase):
    def test_order_follows_each_part_in_turn(self):
        L = house()
        o = P.order(L, ["Peak", "Eaves"])
        peak, eaves = L.run("Peak"), L.run("Eaves")
        self.assertEqual(o, [p.i for p in peak.pixels] + [p.i for p in eaves.pixels])
        self.assertEqual(P.order(L, []), list(range(L.n)))             # no route: the whole house

    def test_zones_and_repeats_and_stand_ins(self):
        L = house()
        porch = L.layer_indices("Porch")
        o = P.order(L, ["Porch", "Accent"])
        self.assertEqual(o[:len(porch)], porch)
        self.assertEqual(len(o), len(set(o)))                           # nobody visited twice
        self.assertEqual(set(o), set(porch) | set(L.layer_indices("Accent")))
        # a name this house doesn't have plays on its stand-in, like any layer
        self.assertEqual(P.order(L, ["Gable"]), L.layer_indices("Gable"))
        self.assertTrue(P.order(L, ["Gable"]))

    def test_peak_runs_on_into_the_tip(self):
        L = addrun.layout_with_tip(house())
        o = P.order(L, ["Peak"])
        tip = [p.i for p in L.run("Tip").pixels]
        self.assertEqual(o[-len(tip):], list(L.run("Peak").pixels[0].seq)[-len(tip):])
        self.assertEqual(set(o[-len(tip):]), set(tip))
        self.assertEqual(P.order(L, ["Tip"]), tip)                      # the Tip alone: just its bulbs

    def test_route_values_are_bounded(self):
        fx = EFFECTS["path"]
        self.assertEqual(fx.resolve({"route": "Peak"})["route"], [])
        self.assertEqual(fx.resolve({"route": ["Peak", 3, None, "", "Eaves"]})["route"], ["Peak", "Eaves"])
        self.assertEqual(len(fx.resolve({"route": ["x"] * 99})["route"]), ROUTE_MAX)
        self.assertEqual(fx.params[0].kind, "route")


class Travel(unittest.TestCase):
    def test_head_moves_from_start_to_end_in_travel_time(self):
        L = house()
        sc = path_scene(route=["Eaves", "Peak"], travel_s=10, again=False, arrive="nothing")
        o = P.order(L, ["Eaves", "Peak"])
        self.assertEqual(lit(sc.render(0.0, L)), [o[0]])
        mid = lit(sc.render(5.0, L))
        self.assertEqual(len(mid), 1)
        self.assertAlmostEqual(o.index(mid[0]), (len(o) - 1) / 2, delta=1)
        self.assertEqual(lit(sc.render(10.0, L)), [o[-1]])
        self.assertEqual(lit(sc.render(14.0, L)), [])                   # arrived, nothing to do: dark

    def test_tail_and_left_lit_behind(self):
        L = house()
        sc = path_scene(route=["Eaves"], travel_s=10, tail=10, behind=0.25, again=False, arrive="nothing")
        o = P.order(L, ["Eaves"])
        sc.render(0.0, L)                                                # the timeline starts here
        cols = sc.render(5.0, L)
        h = o.index(max(lit(cols), key=lambda i: cols[i][0]))
        self.assertEqual(cols[o[h]][0], 1.0)
        self.assertAlmostEqual(cols[o[h - 5]][0], 0.5, delta=0.06)       # half way down the tail
        self.assertAlmostEqual(cols[o[0]][0], 0.25)                      # behind it: left lit
        self.assertEqual(cols[o[-1]], (0.0, 0.0, 0.0))                  # ahead: dark

    def test_arrival_flash_and_fill(self):
        L = house()
        o = P.order(L, ["Eaves", "Porch"])
        porch = set(L.layer_indices("Porch")) - set(L.layer_indices("Eaves"))
        f = path_scene(route=["Eaves", "Porch"], travel_s=4, again=False, arrive="flash")
        f.render(0.0, L)
        c = f.render(4.05, L)
        self.assertTrue(all(c[i][1] > 0.7 for i in porch))             # the last part flashes white
        self.assertEqual(c[o[0]], (0.0, 0.0, 0.0))                     # the rest doesn't
        self.assertTrue(all(max(f.render(6.0, L)[i]) < 0.01 for i in porch))   # and dies away
        g = path_scene(route=["Eaves", "Porch"], travel_s=4, again=False, arrive="fill")
        g.render(0.0, L)
        self.assertEqual(sorted(lit(g.render(9.0, L))), sorted(o))      # the whole route lit
        self.assertTrue(all(g.render(9.0, L)[i] == (1.0, 0.0, 0.0) for i in o))

    def test_again_after_a_pause(self):
        L = house()
        sc = path_scene(route=["Eaves"], travel_s=4, pause_s=2, arrive="nothing")
        o = P.order(L, ["Eaves"])
        self.assertEqual(lit(sc.render(0.0, L)), [o[0]])
        self.assertEqual(lit(sc.render(5.0, L)), [])
        self.assertEqual(lit(sc.render(6.0, L)), [o[0]])                 # round again at 4 + 2 s

    def test_only_its_own_target_is_drawn(self):
        L = house()
        sc = Scene.from_dict({"layers": [{"effect": "path", "target": "Peak", "params": {
            "route": ["Eaves", "Peak"], "travel_s": 2, "again": False, "behind": 1, "arrive": "nothing"}}]})
        cols = sc.render(0.0, L)
        cols = sc.render(2.0, L)
        self.assertEqual(set(lit(cols)), set(L.layer_indices("Peak")))

    def test_starts_with_its_life_and_others_start_when_it_arrives(self):
        L = house()
        sc = Scene.from_dict({"layers": [
            {"effect": "path", "params": {"route": ["Eaves"], "travel_s": 6, "again": False, "colors": [RED],
                                          "arrive": "nothing", "tail": 0}, "life": {"start_s": 2}},
            {"effect": "solid", "params": {"color": "#0000ff"}, "blend": "add", "target": "Porch",
             "life": {"after": 0, "fade_in_s": 1}}]})
        o = P.order(L, ["Eaves"])
        self.assertEqual(lit(sc.render(0.0, L)), [])                     # the timeline starts here
        self.assertEqual(lit(sc.render(1.0, L)), [])                     # not started
        self.assertEqual(lit(sc.render(2.0, L)), [o[0]])                 # starts at 2 s
        porch = L.layer_indices("Porch")[0]
        self.assertEqual(sc.render(7.9, L)[porch][2], 0.0)               # arrives at 8 s
        self.assertAlmostEqual(sc.render(8.5, L)[porch][2], 0.5)
        self.assertEqual(sc.arrives(0), 6.0)

    def test_left_on_cover_it_still_shows_whats_under_it(self):
        L = house()
        sc = Scene.from_dict({"layers": [{"effect": "solid", "params": {"color": "#00ff00"}},
                                         {"effect": "path", "params": {"route": ["Eaves"], "colors": [RED],
                                                                      "tail": 0, "travel_s": 4}}]})
        cols = sc.render(0.0, L)
        self.assertEqual(cols[P.order(L, ["Eaves"])[0]], (1.0, 1.0, 0.0))
        self.assertEqual(cols[P.order(L, ["Eaves"])[-1]], (0.0, 1.0, 0.0))


if __name__ == "__main__":
    unittest.main()
