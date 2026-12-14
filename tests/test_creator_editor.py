"""The Create screen's words and data (Track C): every effect setting has a real label (not
one made from its code name), every FX setting has help, Quick changes roles are tagged, team
colours for the Teams palettes, and /api/layout's per-target bulbs are the engine's."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import goveelights.scene  # noqa: E402,F401  (registers every effect)
from goveelights.effects import EFFECTS, Param, param_role  # noqa: E402
from goveelights.fx import FX  # noqa: E402
from goveelights.team_colours import NFL, team_palettes  # noqa: E402


class Words(unittest.TestCase):
    def test_every_effect_setting_has_a_real_label(self):
        # an empty label would be made from the code name ("Tail color", "Seed") by to_dict()
        self.assertEqual([(e.name, p.name) for e in EFFECTS.values() for p in e.params if not p.label], [])
        self.assertEqual(EFFECTS["comet"].params[[p.name for p in EFFECTS["comet"].params].index("tail_color")].label, "Tail colour")

    def test_every_fx_setting_has_help(self):
        self.assertEqual([(f.name, p.name) for f in FX.values() for p in f.params if not p.help], [])

    def test_colours_spelling_and_common_labels(self):
        labels = {p.label for e in EFFECTS.values() for p in e.params} | {p.label for f in FX.values() for p in f.params}
        self.assertFalse([x for x in labels if "Color" in x], labels)
        self.assertEqual(EFFECTS["gradient"].params[0].to_dict()["label"], "Colours")
        self.assertEqual(FX["colorize"].label, "Recolour")       # the id stays "colorize"

    def test_roles(self):
        self.assertEqual(param_role("speed", "number"), "speed")
        self.assertEqual(param_role("burst_speed", "number"), "speed")
        self.assertEqual(param_role("period", "number"), "period")
        self.assertEqual(param_role("density", "number"), "density")
        self.assertEqual(param_role("rate", "number", "Flashes per second"), "density")
        self.assertEqual(param_role("rate", "number", "Rate"), "")
        self.assertEqual(param_role("level", "number"), "level")
        self.assertEqual(param_role("speed", "choice"), "")
        self.assertEqual(Param("x", "number", 1, role="speed").role, "speed")      # explicit wins
        self.assertEqual(Param("speed", "number", 1, role="").to_dict().get("role"), None)
        tagged = [e.name for e in EFFECTS.values() if any(p.role for p in e.params)]
        self.assertGreaterEqual(len(tagged), 60)
        for n in ("chase", "comet", "twinkle", "glitter", "fire", "gradient", "breathe"):
            self.assertIn(n, tagged)
        self.assertEqual(EFFECTS["chase"].to_dict()["params"][[p.name for p in EFFECTS["chase"].params].index("speed")]["role"], "speed")


class Teams(unittest.TestCase):
    def test_game_day_team_first_then_every_nfl_team(self):
        t = team_palettes({"teams": [{"league": "nfl", "team": "den"}]})
        self.assertEqual(t[0], {"name": "Broncos", "colors": ["#fb4f14", "#002244"], "mine": True})
        self.assertEqual(len(t), len(NFL))
        self.assertEqual([x["name"] for x in t].count("Broncos"), 1)
        self.assertFalse(any(x["mine"] for x in t[1:]))

    def test_tracker_colours_win_and_other_leagues(self):
        seen = {"nba:DEN": {"colors": ["#0E2240", "#FEC524"]}, "nfl:DEN": {"colors": ["#111111", "bad"]}}
        t = team_palettes({"teams": [{"league": "nba", "team": "DEN"}, {"league": "nfl", "team": "DEN"},
                                     {"league": "nhl", "team": "XYZ"}, "junk"]}, seen)
        self.assertEqual(t[0], {"name": "DEN (NBA)", "colors": ["#0e2240", "#fec524"], "mine": True})
        self.assertEqual(t[1]["colors"], ["#fb4f14", "#002244"])      # a broken tracker answer: the table
        self.assertNotIn("XYZ (NHL)", [x["name"] for x in t])               # no colours known: left out
        self.assertEqual(team_palettes(None)[0]["mine"], False)


@unittest.skipUnless((ROOT / "layouts" / "house.json").exists(), "the owner's layout is not in this copy")
class LayoutInfo(unittest.TestCase):
    def test_target_bulbs_are_the_engines(self):
        from unittest import mock
        from goveelights import addrun
        from goveelights.controller import Controller
        from preview import house_layout
        L = addrun.layout_with_tip(house_layout(ROOT / "layouts" / "house.json"))
        fake = mock.Mock(spec=Controller)
        fake.engine = mock.Mock(layout=L)
        info = Controller.layout_info(fake)
        self.assertEqual(set(info["target_idx"]), set(L.target_names()))
        for n, idx in info["target_idx"].items():
            self.assertEqual(idx, L.layer_indices(n), n)
        self.assertEqual(len(info["target_idx"]["Peak"]), 120)
        self.assertEqual(info["extends"], {"Peak": ["Tip"]})


if __name__ == "__main__":
    unittest.main()
