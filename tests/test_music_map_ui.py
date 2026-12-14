"""Browser check of Play -> 🎛 Music map and ⏱ Lights early / late (tests/ui_music_map.js) on an
iPhone-sized screen (390x844, touch), against a real controller on the owner's house with the
Tip, driving fake boxes (tests/creator_house.py). The owner, Dec 2026: "different parts of the
house react to bass, strings, vocal... However the pros do it."
The sheet shows the house and its four parts with what each listens to and how it moves; a
phone's singing raises the Eaves' meter; a change is tried on the house at once, Save keeps it,
closing without saving puts back the saved map, Reset to default clears it; Tap along sets the
microphone's offset from 8 taps. No JS errors, no horizontal scroll, 44 px touch targets.
MUSIC_SHOTS=<dir> saves screenshots (deviceScaleFactor 3).
Skipped when node or Playwright is missing, or not on Linux (the fakes bind 127.0.0.N)."""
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
class MusicMapInTheBrowser(unittest.TestCase):
    def test_music_map_and_tap_along(self):
        from goveelights.effects_ext import music_pro
        url, ctl, tmp = creator_house.start(self.addCleanup)
        self.addCleanup(music_pro.set_house_map, None)
        shots = os.environ.get("MUSIC_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_music_map.js"), url, *([shots] if shots else [])],
                             capture_output=True, text=True, timeout=240, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        if os.environ.get("MUSIC_DEBUG"):
            print(json.dumps(out, indent=1, ensure_ascii=False))
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["overflow"], [], out)
        self.assertEqual(out["small"], [], out)
        self.assertTrue(out["ticks"] and min(out["ticks"]) >= 24, out["ticks"])    # tick boxes big enough to see and hit
        self.assertEqual(out["steps"], ["open", "meters", "saved", "closed", "reset", "tap along"], out)
        # 1. the sheet
        self.assertEqual(out["rowButtons"], ["🎛 Music map", "⏱ Lights early / late"])
        self.assertEqual(out["title"], "Music map")
        self.assertEqual(out["parts"], ["Eaves", "Peak", "Tip", "Accent"])
        self.assertEqual(out["selected"], "Eaves")
        self.assertEqual(out["eavesOn"], ["Vocals", "Glow"])
        self.assertEqual(out["listen"], music_pro.LISTEN)
        self.assertTrue(out["playHidden"])                    # the music map is on the lights
        self.assertGreaterEqual(out["canvasH"], 140)
        # 2. what each part hears
        self.assertGreater(out["meters"]["Eaves"], 50, out["meters"])
        self.assertLess(out["meters"]["Accent"], 30, out["meters"])
        self.assertIn("Hearing the phone’s microphone", out["hearing"])
        # 3. try, save, close, reset
        self.assertEqual(out["peakOn"], ["Strings & pads", "Fill up"])
        self.assertTrue(out["tried"])
        self.assertEqual(out["afterTry"], {"move": "sparkle", "saved": False})
        self.assertEqual(out["tappedAccent"], "Accent")
        self.assertEqual(out["afterSave"], {"move": "sparkle", "saved": True})
        self.assertEqual(out["triedEaves"], "chase")
        self.assertEqual(out["afterClose"], {"eaves": "glow", "peak": "sparkle", "saved": True})
        self.assertEqual(out["resetArm"], "Tap again to reset")
        self.assertTrue(out["savedAfterOneTap"])
        self.assertEqual(out["afterReset"], {"peak": "fill up", "saved": False})
        self.assertEqual(out["resetOn"], ["Vocals", "Glow"])
        self.assertNotIn("map", json.loads((tmp / "govee_config.json").read_text()).get("music", {}))
        # 4. Lights early / late
        self.assertEqual(out["timingTitle"], "Lights early / late")
        self.assertEqual(out["sliders"], ["Songs played from the app", "The PC’s sound", "The phone’s microphone"])
        self.assertEqual(out["sliderVals"], ["70 ms early"] * 3)
        self.assertIn("Set:", out["tapRes"], out)
        self.assertIn("microphone", out["tapNote"])
        self.assertTrue(15 <= out["micOffset"] <= 65, out)     # 70 - 30 ms, give or take the network
        self.assertEqual(out["micSlider"], out["micOffset"])


if __name__ == "__main__":
    unittest.main()
