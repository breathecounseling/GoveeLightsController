"""The effect picker's words and order (goveelights/effect_blurbs.py, effects.GROUP_ORDER) and
the "Mine" flag on the preset list.

Every effect has a one-line blurb short enough for its tile; every effect's group is in
GROUP_ORDER (so a new group can't fall to the bottom of the picker unnoticed, the way
Candlelight's "Ambient" did); Start here names real effects; the long text shown on a tap has
the builder's notes taken out; /api/effects carries all of it; and a look the owner saved is
"mine" while a built-in he has not touched is not."""
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from goveelights import app_server  # noqa: E402,F401  (registers every effect)
from goveelights import effect_blurbs as B  # noqa: E402
from goveelights.controller import PresetStore  # noqa: E402
from goveelights.effects import EFFECTS, GROUP_ORDER  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class Blurbs(unittest.TestCase):
    def test_every_effect_has_a_short_blurb(self):
        missing = sorted(set(EFFECTS) - set(B.BLURBS))
        self.assertEqual(missing, [], "effects with no one-line blurb in effect_blurbs.py")
        self.assertEqual(sorted(set(B.BLURBS) - set(EFFECTS)), [], "blurbs for effects that don't exist")
        for name, text in B.BLURBS.items():
            self.assertTrue(text.strip(), name)
            self.assertLessEqual(len(text), B.MAX_LEN, name)
            self.assertLessEqual(len(text), B.TILE_LEN, f"{name}: too long for two lines on a phone tile")
            self.assertNotIn("\n", text, name)
            for word in ("Target", "param", "axis", "LFO", "seed"):
                self.assertNotIn(word, text, f"{name}: builder's word {word!r}")

    def test_blurb_falls_back_to_the_first_sentence(self):
        self.assertEqual(B.blurb("solid"), B.BLURBS["solid"])
        self.assertEqual(B.blurb("not_a_real_one", "Short. Then more."), "Short.")
        long = B.blurb("not_a_real_one", "x" * 200)
        self.assertLessEqual(len(long), B.MAX_LEN)
        self.assertTrue(long.endswith("…"))

    def test_start_here_names_real_plain_effects(self):
        self.assertEqual(B.START_HERE[:2], ["solid", "candlelight"])
        self.assertEqual(len(B.START_HERE), len(set(B.START_HERE)))
        for n in B.START_HERE:
            self.assertIn(n, EFFECTS)
            self.assertNotEqual(EFFECTS[n].group, "Utility")
            self.assertEqual(B.start_rank(n), B.START_HERE.index(n))
        self.assertIsNone(B.start_rank("plasma"))

    def test_whole_house_showpieces_exist(self):
        self.assertEqual(sorted(B.WHOLE_HOUSE - set(EFFECTS)), [])
        self.assertNotIn("solid", B.WHOLE_HOUSE)

    def test_about_drops_the_builders_notes(self):
        for name, e in EFFECTS.items():
            text = B.about(e.description)
            self.assertNotRegex(text, r"(^|\. )Target\b", name)
            self.assertNotIn("Leave the target", text, name)
            if e.description:
                self.assertTrue(text, name)
        self.assertEqual(B.about(EFFECTS["fire"].description), "Flickering orange flames. On the Peak the flames rise up the zigzag.")
        self.assertNotIn("camera mapping", B.about(EFFECTS["mapcode"].description))
        self.assertTrue(B.about(EFFECTS["starry_night"].description).endswith("two come together."))
        # the notes on how to build a preset with it are gone from the text he reads on a tap
        for name in EFFECTS:
            text = B.about(EFFECTS[name].description)
            for phrase in ("Normal blend", "Depth cascade", "Use two layers", "in the target"):
                self.assertNotIn(phrase, text, f"{name}: {phrase!r}")

    def test_search_words_for_occasions_and_teams(self):
        self.assertEqual(sorted(set(B.KEYWORDS) - set(EFFECTS)), [], "search words for effects that don't exist")
        for name, words in B.KEYWORDS.items():
            self.assertEqual(words, words.lower().strip(), name)
            self.assertNotEqual(EFFECTS[name].group, "Utility", name)
        find = lambda w: {n for n in EFFECTS if w in B.keywords(n)}  # noqa: E731
        self.assertTrue({"stadium_wave", "tug_of_war"} <= find("broncos"))
        self.assertTrue({"candy_cane", "tree", "sleigh_tour", "advent"} <= find("christmas"))
        self.assertIn("flag", find("july"))
        for w in ("valentine", "halloween", "easter", "new year", "game day"):
            self.assertTrue(find(w), w)
        self.assertEqual(B.keywords("plasma"), "")


class PickerOrder(unittest.TestCase):
    def test_every_group_is_in_the_order(self):
        groups = {e.group for e in EFFECTS.values()}
        self.assertEqual(sorted(groups - set(GROUP_ORDER)), [], "groups missing from effects.GROUP_ORDER")
        self.assertEqual(len(GROUP_ORDER), len(set(GROUP_ORDER)))

    def test_calm_looks_first_scenes_last(self):
        self.assertEqual(GROUP_ORDER[0], "Ambient")
        self.assertEqual(GROUP_ORDER[-2:], ["Scenes", "Utility"])
        self.assertLess(GROUP_ORDER.index("Along the lights"), GROUP_ORDER.index("Physics"))
        self.assertEqual(EFFECTS["candlelight"].group, "Ambient")


class EffectsEndpoint(unittest.TestCase):
    def test_api_effects_carries_blurb_about_start_and_whole_house(self):
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        srv = Server(("127.0.0.1", 0), make_handler(object(), lambda: None, Auth(tmp / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/effects", timeout=10) as f:
            r = json.loads(f.read())
        by = {e["name"]: e for e in r["effects"]}
        self.assertEqual(by["solid"]["blurb"], B.BLURBS["solid"])
        self.assertEqual(by["solid"]["start"], 0)
        self.assertIsNone(by["plasma"]["start"])
        self.assertTrue(by["fireworks"]["whole_house"])
        self.assertFalse(by["twinkle"]["whole_house"])
        self.assertNotIn("Target", by["starry_night"]["about"])
        self.assertIn("broncos", by["stadium_wave"]["words"])
        self.assertEqual(by["plasma"]["words"], "")
        self.assertEqual(r["group_order"], GROUP_ORDER)
        # the first open's half and Create's half make up the whole list, nothing lost
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/effects?part=core", timeout=10) as f:
            core = json.loads(f.read())
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/effects?part=text", timeout=10) as f:
            text = json.loads(f.read())
        self.assertNotIn("blend_info", core)
        self.assertEqual(text["blend_info"], r["blend_info"])
        self.assertEqual({k: v for k, v in core.items() if k not in ("effects", "fx")},
                         {k: v for k, v in r.items() if k not in ("effects", "fx", "blend_info")})
        for kind in ("effects", "fx"):
            self.assertEqual([d["name"] for d in core[kind]], [d["name"] for d in r[kind]])
            for c, whole in zip(core[kind], r[kind]):
                t = text[kind][c["name"]]
                self.assertFalse({"description", "about", "blurb", "words"} & set(c), c["name"])
                self.assertFalse(any("help" in p for p in c["params"]), c["name"])
                joined = {**c, **{k: v for k, v in t.items() if k != "help"},
                          "params": [{**p, **({"help": t["help"][p["name"]]} if p["name"] in t.get("help", {}) else {})}
                                     for p in c["params"]]}
                self.assertEqual(json.dumps({k: v for k, v in whole.items() if v != ""}, sort_keys=True),
                                 json.dumps({k: v for k, v in joined.items() if v != ""}, sort_keys=True), c["name"])


class MineFlag(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = PresetStore(ROOT / "presets", user=self.tmp / "user")

    def test_built_ins_are_not_mine_until_saved(self):
        by = {p["id"]: p for p in self.store.list()}
        self.assertTrue(by)
        self.assertFalse(any(p["mine"] for p in by.values()))
        pid = self.store.save({"name": "Porch warm", "layers": [{"effect": "solid"}]})
        by = {p["id"]: p for p in self.store.list()}
        self.assertTrue(by[pid]["mine"])
        # my version of a built-in counts as mine
        self.store.save(json.loads((ROOT / "presets" / "candy-cane.json").read_text()), "candy-cane")
        self.assertTrue({p["id"]: p for p in self.store.list()}["candy-cane"]["mine"])
        self.assertFalse({p["id"]: p for p in self.store.list()}["comets"]["mine"])
        # favourites on a built-in are kept beside it, not as a copy: still not mine
        self.store.set_meta("comets", favorite=True)
        self.assertFalse({p["id"]: p for p in self.store.list()}["comets"]["mine"])

    def test_one_folder_store_has_no_mine(self):
        store = PresetStore(self.tmp / "only")
        store.save({"name": "A", "layers": [{"effect": "solid"}]})
        self.assertEqual([p["mine"] for p in store.list()], [False])


if __name__ == "__main__":
    unittest.main()
