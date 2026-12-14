"""The Create screen in plain words and big targets (tests/ui_creator_editor.js), on an
iPhone-sized screen against the owner's house with the Tip, on fake boxes: no JS errors, no
sideways scroll, nothing under 44 px, every slider, colour and checkbox named, chips with
aria-pressed; the preview stays >= 110 px and Undo stays on screen; a tap on the Peak picks a
Peak part (and again, more of it); the highlight is what the engine lights; Broncos with a
different Peak in 9 taps (the effect picker tries an effect before Use this keeps it); Sparkle on top shows glints over warm white. Skipped when node or
Playwright is missing, or not on Linux (the fakes bind 127.0.0.N). CREATOR_SHOTS=<dir> saves
the screens there."""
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
class CreateScreenOnAPhone(unittest.TestCase):
    def test_editing_screen(self):
        url, ctl, _ = creator_house.start(self.addCleanup)
        shots = os.environ.get("CREATOR_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_creator_editor.js"), url, shots],
                             capture_output=True, text=True, timeout=300, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["steps"], ["create", "scroll", "quick", "broncos", "big view", "advanced", "fixes", "glints"], out)
        self.assertEqual(out["overflow"], [])
        self.assertEqual(out["small"], [])                    # nothing under 44 x 44
        self.assertEqual(out["unnamed"], [])                  # every slider, colour, checkbox named
        self.assertEqual(out["unpressed"], [])                # chips say whether they're on
        # no engineer's words on the default screens; the axis in plain words
        self.assertEqual(out["jargon"], [])
        self.assertTrue(out["axisWords"])
        # scrolled to the last setting: the preview keeps >= 110 px and Undo is on screen, on top
        s = out["scrolled"]
        self.assertGreater(s["y"], 300, s)
        self.assertLessEqual(s["lastParamBottom"], s["innerH"], s)
        self.assertGreaterEqual(s["pv"], 110, s)
        self.assertTrue(s["undoOnTop"], s)
        self.assertGreaterEqual(s["undoTop"], 0, s)
        self.assertFalse(s["mini"])
        # the highlight is exactly what the engine lights, for every target
        L = ctl.engine.layout
        self.assertEqual(out["highlight"], {n: len(L.layer_indices(n)) for n in ["all", *L.target_names()]})
        self.assertEqual(out["highlight"]["Peak"], 120)        # the Tip that continues it included
        self.assertEqual(out["peakChip"], "Peak (+ Tip)")
        # Quick changes scale by role and undo in one step
        self.assertAlmostEqual(out["calmer"], out["calmerFrom"] * 0.7, places=2)
        self.assertIsNone(out.get("calmerUndone"))
        self.assertEqual(out["dimmer"], 0.8)
        # Broncos with a different Peak: tap the drawing (a Peak part, then the whole Peak)
        self.assertEqual(out["firstTap"], "Zigzag top half")
        self.assertEqual(out["secondTap"], "Peak")
        b = out["broncos"]["layers"]
        self.assertEqual(b[0]["colors"][0], "#fb4f14")         # Broncos orange, navy brightened for bulbs
        self.assertEqual(len(b), 2)
        self.assertEqual((b[1]["effect"], b[1]["target"], b[1]["blend"]), ("twinkle", "Peak", "normal"))
        self.assertLessEqual(out["broncosTaps"], 9)            # 8, plus Use this: the picker tries an effect first
        # the big view: tap to target, zoom on the Peak, paint a bulb
        self.assertEqual(out["bigPick"], "Porch")
        self.assertGreater(out["zoom"], 2)
        self.assertEqual(out["painted"], 1)
        self.assertEqual(sorted(out["blendWords"]), sorted(["Cover", "Add light", "Brighter wins", "Soft add", "Darken", "Stencil"]))
        self.assertEqual(out["modTitle"], "Moves by itself: Density")
        for w in ("Gentle wave", "Pulse", "Flicker", "Steps", "Once every", "How much", "Stop it moving"):
            self.assertIn(w, out["modWords"])
        self.assertNotIn("LFO", out["modWords"])
        # Surprise me with Colours locked keeps the Broncos colours
        self.assertEqual(out["surprise"]["locked"], ["colours"])
        self.assertEqual(out["surprise"]["recent"], 2)
        self.assertEqual(out["surprise"]["cols"][0], "#fb4f14")
        # every Surprise roll with Colours locked keeps the colours (no rainbow, comet's own colour)
        self.assertEqual(out["surpriseRolls"]["want"], "#fb4f14")
        self.assertEqual(out["surpriseRolls"]["bad"], [])
        # the big view on an upright phone: the stage fits the house instead of black bands
        self.assertGreaterEqual(out["stageH"]["house"] / out["stageH"]["stage"], 0.4, out["stageH"])
        # Paint opened and left without painting leaves no empty Paint layer
        self.assertNotIn("paint", out["paintLeft"])
        # lifting a finger after a pinch doesn't pick a part
        self.assertEqual(out["pinchTap"]["before"], out["pinchTap"]["after"])
        # an extra's settings can move by themselves
        self.assertTrue(out["fxMoves"], out)
        self.assertTrue(out["fxModTitle"].startswith("Moves by itself"), out["fxModTitle"])
        self.assertEqual(out["fxModOnOpen"], 0)               # opens Off: just looking changes nothing
        self.assertEqual(out["fxMod"], 1)
        # a part of the house keeps Stencil and Darken; an adding mix becomes Cover
        self.assertEqual(out["blendKept"], {"mask": "mask", "multiply": "multiply", "add": "normal"})
        # This phone while a show plays asks first, in the page, and says the house goes off
        h = out["houseOff"]
        self.assertEqual((h["title"], h["open"]), ("Turn the house off?", True), h)
        self.assertIn("Touchdown!", h["text"])
        self.assertIn("house off", h["label"])
        # the cost chip: the draft's own cost, in words that don't read as a lights button
        self.assertEqual(out["cost"], ["Load: heavy", "Load: light"])
        # text and time boxes are a finger tall
        self.assertTrue(out["textBoxes"])
        self.assertGreaterEqual(min(out["textBoxes"]), 44, out["textBoxes"])
        # warm white + gold glints: Sparkle on top shows glints by default (a few dozen bulbs a frame)
        self.assertGreaterEqual(min(out["glints"]), 15, out["glints"])


if __name__ == "__main__":
    unittest.main()
