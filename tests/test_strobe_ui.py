"""The Strobe's safety limit on a phone (tests/ui_strobe.js), at 390x844 against the owner's
house with the Tip on fake boxes: a look's layer is changed to Strobe in Create with the
effect picker; raising Flashes per second over 3 brings the warning sheet; "Keep it safe (3 a
second)" brings it back to 3 with no override, on the house too; "I understand — let it go
faster" sets the override, the house flashes fast and a banner with Make it safe shows in
Create and on Play; the banner's Make it safe takes it off the house and the editor; closing
the sheet by tapping outside keeps it safe. strobe.js comes with the layer, not with the app.
No JS errors, no sideways scroll, 44 px touch targets. Skipped when node or Playwright is
missing, or not on Linux (the fakes bind 127.0.0.N). STROBE_SHOTS=<dir> saves the screens."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_r10_ui_playwright import NODE_PATH  # noqa: E402
import creator_house  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
@unittest.skipUnless(sys.platform.startswith("linux"), "the fake boxes bind 127.0.0.N")
@unittest.skipUnless(creator_house.OWNER.exists(), "the owner's layout is not in this copy")
class StrobeSafetyOnAPhone(unittest.TestCase):
    def test_warning_override_and_make_it_safe(self):
        url, ctl, _ = creator_house.start(self.addCleanup)
        shots = os.environ.get("STROBE_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_strobe.js"), url, shots],
                             capture_output=True, text=True, timeout=240, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["steps"], ["build", "allow", "beat", "warn", "safe", "fast", "badge", "scrim", "moves"], out)
        self.assertEqual(out["overflow"], [], out)
        self.assertEqual(out["small"], [], out)
        # strobe.js: not with the app, not with Create, with the Strobe layer
        self.assertTrue(out["lazyAtStart"], out)
        self.assertTrue(out["lazyInCreate"], out)
        self.assertTrue(out["loadedWithLayer"], out)
        self.assertIn("strobe_pro", out["searchHits"])
        b = out["built"]
        self.assertEqual((b["effect"], b["server"]), ("strobe_pro", "strobe_pro"))
        self.assertIn("Safe strobe: on", b["line"])
        self.assertEqual(out["unsafeCheckbox"], 0)               # the override is the sheet's, not a bare checkbox
        a = out["allow"]                                          # an opt-in at 2 a second, said plainly
        self.assertTrue(a["on"])
        self.assertNotIn("can flash more than 3", a["text"])
        self.assertIn("Allowing more than 3 flashes a second", a["text"])
        self.assertEqual(a["head"], "Keep it safe")
        self.assertEqual(a["after"], {"sheet": False, "unsafe": False, "rate": None, "head": "Done"}, a)
        self.assertEqual(out["beat"], ["1", "1", "1"])           # 1 a beat at 120 bpm is 2 a second: kept
        w = out["warn"]
        self.assertTrue(w["on"])
        self.assertEqual(w["title"], "Fast strobe: a safety check")
        self.assertEqual(w["buttons"], ["Keep it safe (3 a second)", "Let it go faster, Intensity down to 40%",
                                        "I understand — let it go faster"])
        for words in ("seizures", "photosensitive epilepsy", "migraines", "drivers", "Neighbours", "street", "8.0 flashes a second",
                      "Each flash is strong: Intensity 100%"):
            self.assertIn(words, w["text"])
        s = out["safe"]
        self.assertEqual((s["sheet"], s["rate"], s["unsafe"], s["serverRate"], s["serverUnsafe"]), (False, 3, False, 3, False), s)
        self.assertEqual(s["slider"], "3")
        self.assertIn("Safe strobe: on", s["line"])
        f = out["fast"]
        self.assertEqual((f["sheet"], f["rate"], f["unsafe"], f["serverUnsafe"], f["serverRate"]), (False, 10, True, True, 10), f)
        self.assertEqual(f["lineFast"], 1)
        self.assertIn("Make it safe", f["line"])
        self.assertTrue(f["status"])
        self.assertIn("Fast strobe playing", f["banner"])
        self.assertTrue(f["bannerOnPlay"])
        self.assertEqual(out["badge"], {"serverUnsafe": False, "status": False, "draftUnsafe": False}, out)
        sc = out["scrim"]
        # closing it by tapping outside keeps it safe and the slider agrees; raising it warns again
        self.assertEqual((sc["sheet"], sc["unsafe"], sc["serverUnsafe"], sc["rate"], sc["slider"], sc["again"]),
                         (False, False, False, 3, "3", True), sc)
        m = out["moves"]                                          # Intensity moving by itself, set in its own sheet
        self.assertTrue(m["mod"], m)
        self.assertTrue(m["on"], m)
        self.assertEqual(m["title"], "Fast strobe: a safety check")
        self.assertIn("Intensity (peak brightness) moves by itself", m["text"])
        # the house: the strobe on it is held to 3 a second (no override)
        L = ctl.engine.scene.layers[0]
        self.assertEqual((L.effect, "unsafe_ok" in L.params), ("strobe_pro", False))
        self.assertFalse(ctl.status()["strobe_fast"])


if __name__ == "__main__":
    unittest.main()
