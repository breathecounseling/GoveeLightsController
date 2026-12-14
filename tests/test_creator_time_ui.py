"""Time and choreography on the Create and Shows screens (tests/ui_creator_time.js), on an
iPhone-sized screen against the owner's house with the Tip, on fake boxes: no JS errors, no
sideways scroll, none of the new controls under 44 px, every new slider and list named; the
When section and the timeline strip load with the layer (timeline.js), not with the app;
"Peak fades in over 10 s" in 6 taps or fewer, and the Peak really comes in on the house; a bar
dragged on the strip moves the layer's start; How strong moves with the beat; Pretend music
moves the 3-bar meter; a Path route tapped on the house, with the Peak layer starting when the
Path arrives (and still after it once the layers are moved); a show cue played on the Peak only,
from that cue. Skipped when node or Playwright is missing, or not on Linux (the fakes bind
127.0.0.N). CREATOR_SHOTS=<dir> saves the screens there."""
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


def bulbs(hexes):
    return [hexes[i:i + 6] for i in range(0, len(hexes), 6)]


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
@unittest.skipUnless(sys.platform.startswith("linux"), "the fake boxes bind 127.0.0.N")
@unittest.skipUnless(creator_house.OWNER.exists(), "the owner's layout is not in this copy")
class TimeOnAPhone(unittest.TestCase):
    def test_time_and_choreography(self):
        url, ctl, _ = creator_house.start(self.addCleanup)
        shots = os.environ.get("CREATOR_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_creator_time.js"), url, shots],
                             capture_output=True, text=True, timeout=600, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out["errors"])
        self.assertEqual(out["steps"], ["when", "peak", "strip", "opacity", "music", "path", "shows"], out["errors"])
        self.assertEqual(out["overflow"], [])
        self.assertEqual(out["small"], [])                    # nothing new under 44 x 44
        self.assertEqual(out["unnamed"], [])
        self.assertTrue(out["lazy"])                          # timeline.js came with the layer
        # Peak fades in over 10 s: + Layer, A part, the Peak on the drawing, 10 s, Watch
        self.assertEqual(out["peakTarget"], "Peak")
        self.assertLessEqual(out["peakTaps"], 6)
        self.assertEqual(out["peak"]["top"]["target"], "Peak")
        self.assertEqual(out["peak"]["top"]["life"], {"fade_in_s": 10})
        # on the house: 1.5 s in the Peak is mostly the layer under it, 10 s later it is the blue
        early, late = bulbs(out["early"]), bulbs(out["late"])
        idx = out["peakIdx"]
        self.assertGreater(len(idx), 100)
        self.assertLess(sum(early[i] == "2050ff" for i in idx), len(idx) // 10)
        self.assertGreater(sum(late[i] == "2050ff" for i in idx), len(idx) * 9 // 10)
        # the strip: a row per layer, the dragged bar starts later
        self.assertEqual(out["strip"], {"shown": True, "rows": 2})
        self.assertGreater(out["dragged"]["start_s"], 0)
        self.assertEqual(out["dragged"]["fade_in_s"], 10)
        # How strong moves with the beat
        self.assertEqual(out["opaTitle"], "Moves by itself: How strong")
        self.assertEqual(out["opa"]["source"], "beat")
        # Pretend music: the meter moves, the beat bar comes and goes; off again after
        self.assertTrue(any(v > 0 for v in out["meter"]), out["meter"])
        self.assertGreater(out["beatSeen"], 2)
        self.assertEqual((out["fakePressed"], out["fakeOff"]), ("true", "false"))
        self.assertFalse(ctl.music_meter()["pretend"])
        # a Path tapped on the house, and the Peak starting when it arrives
        self.assertEqual(out["routeTaps"], 2)
        self.assertEqual(len(out["route"]), 2)
        self.assertEqual(out["afterLife"], {"fade_in_s": 10, "after": 2})
        self.assertIn("When Path arrives", out["afterSay"])
        moved = out["afterMoved"]
        path_at = [e for e, _ in moved].index("path")
        self.assertEqual(moved[-1], ["solid", path_at])     # "after" followed the Path
        final = out["finalDraft"]["layers"]
        self.assertEqual(final[-1]["life"]["after"], path_at)
        self.assertEqual(final[-1]["mod"]["_opacity"]["source"], "beat")
        # Shows: a cue on the Peak only, from that cue
        self.assertEqual(out["showCue"]["only"], "Peak")
        self.assertEqual(out["builtinGo"]["go"], out["builtinGo"]["cues"])
        self.assertGreater(out["builtinGo"]["cues"], 0)
        self.assertEqual(out["playing"], "Time test")
        show = (ctl.interrupt or {}).get("show") or {}
        self.assertEqual(show.get("name"), "Time test")       # the last ▶ From here played
        self.assertEqual(show.get("idx"), 1)
        self.assertEqual(type(ctl.engine.scene).__name__, "OnlyOn")     # the Peak only, over the rest


if __name__ == "__main__":
    unittest.main()
