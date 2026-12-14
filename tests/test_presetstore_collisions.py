"""Saving never silently replaces a preset (the effect creator audit, track A).

"Save as new" with a name you already used used to overwrite your earlier preset: the store
only stepped past built-in ids. Now a new preset never takes an id that is already in use;
replacing one of yours is an explicit save with its id (the app asks "Replace your ...?").
The preset list says which ones are built in and which built-ins you saved your own version
of, so the app can offer "Save as my version" and "Restore the original" instead of a Delete
that fails."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from goveelights.controller import PresetStore

ROOT = Path(__file__).resolve().parent.parent
SOLID = {"name": "My look", "layers": [{"effect": "solid", "params": {"color": "#ff0000"}}]}
TWINKLE = {"name": "My look", "layers": [{"effect": "twinkle"}]}


def _split(test):
    d = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, d, True)
    (d / "presets").mkdir()
    for pid in ("icicles", "candy-cane"):
        shutil.copy(ROOT / "presets" / f"{pid}.json", d / "presets")
    return d, PresetStore(d / "presets", d / "user_presets")


class UserCollision(unittest.TestCase):
    def test_saving_the_same_name_twice_keeps_both(self):
        d, st = _split(self)
        a = st.save(SOLID)
        b = st.save(TWINKLE)
        self.assertEqual((a, b), ("my-look", "my-look-2"))
        self.assertEqual(st.get("my-look")["layers"][0]["effect"], "solid")      # the first is untouched
        self.assertEqual(st.get("my-look-2")["layers"][0]["effect"], "twinkle")
        self.assertEqual(st.save(SOLID), "my-look-3")

    def test_replace_is_an_explicit_save_with_the_id(self):
        d, st = _split(self)
        pid = st.save(SOLID)
        self.assertEqual(st.save(TWINKLE, pid), pid)
        self.assertEqual(st.get(pid)["layers"][0]["effect"], "twinkle")
        self.assertEqual([p["id"] for p in st.list()].count(pid), 1)

    def test_one_folder_store_steps_past_its_own_files_too(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        st = PresetStore(d)
        self.assertEqual((st.save(SOLID), st.save(SOLID)), ("my-look", "my-look-2"))
        self.assertFalse(any(p["builtin"] or p["overridden"] for p in st.list()))


class BuiltinCollision(unittest.TestCase):
    def test_a_new_name_like_a_builtin_never_takes_its_id(self):
        d, st = _split(self)
        before = (d / "presets" / "icicles.json").read_bytes()
        self.assertEqual(st.save({**SOLID, "name": "Icicles"}), "icicles-2")
        self.assertEqual(st.save({**SOLID, "name": "Icicles"}), "icicles-3")
        self.assertEqual((d / "presets" / "icicles.json").read_bytes(), before)

    def test_flags_builtin_and_overridden(self):
        d, st = _split(self)
        st.save(SOLID)
        rows = {p["id"]: p for p in st.list()}
        self.assertEqual((rows["candy-cane"]["builtin"], rows["candy-cane"]["overridden"]), (True, False))
        self.assertEqual((rows["my-look"]["builtin"], rows["my-look"]["overridden"]), (False, False))
        scene = st.get("candy-cane")
        scene["brightness"] = 0.4
        self.assertEqual(st.save(scene, "candy-cane"), "candy-cane")              # "Save as my version"
        rows = {p["id"]: p for p in st.list()}
        self.assertEqual((rows["candy-cane"]["builtin"], rows["candy-cane"]["overridden"]), (True, True))
        self.assertEqual(st.get("candy-cane")["brightness"], 0.4)


class DeleteOverride(unittest.TestCase):
    def test_delete_of_your_version_restores_the_original(self):
        d, st = _split(self)
        original = json.loads((d / "presets" / "candy-cane.json").read_text())
        mine = {**original, "brightness": 0.2}
        st.save(mine, "candy-cane")
        st.delete("candy-cane")                                                   # "Restore the original"
        self.assertEqual(st.get("candy-cane").get("brightness"), original.get("brightness"))
        row = next(p for p in st.list() if p["id"] == "candy-cane")
        self.assertEqual((row["builtin"], row["overridden"]), (True, False))
        self.assertTrue((d / "presets" / "candy-cane.json").exists())
        with self.assertRaises(ValueError):
            st.delete("candy-cane")                                               # the original itself can't go

    def test_deleting_yours_leaves_its_namesakes(self):
        d, st = _split(self)
        st.save(SOLID)
        st.save(TWINKLE)
        st.delete("my-look")
        self.assertEqual([p["id"] for p in st.list() if not p["builtin"]], ["my-look-2"])


if __name__ == "__main__":
    unittest.main()
