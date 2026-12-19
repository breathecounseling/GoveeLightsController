"""More -> Hologram fans on a phone (tests/ui_holo.js), at 390x844 against the owner's house
on fake boxes: the fan studio's screen (all but its title and ‹ More, which are in app.html so a
failed load still has a way back) (holo.js) is not part of the app's first open; it
arrives once, the first time the screen opens (from More, or straight away when the app
reopens on it), fills in and draws a preview of the fans, and a projector picture when
Display changes. No JS errors, no sideways scroll, 44 px Display buttons. Skipped when node
or Playwright is missing, or not on Linux (the fakes bind 127.0.0.N). HOLO_SHOTS=<dir> saves
the screens."""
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
class FanStudioOnAPhone(unittest.TestCase):
    def test_the_fan_studio_comes_when_opened(self):
        url, _, _ = creator_house.start(self.addCleanup)
        shots = os.environ.get("HOLO_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_holo.js"), url, shots],
                             capture_output=True, text=True, timeout=240, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["steps"], ["offline", "start", "open", "frame", "back", "reload"], out)
        # holo.js could not come: the screen still has its title and its way back
        self.assertEqual(out["offline"], {"on": True, "title": True, "back": "‹ More", "backTo": True}, out)
        self.assertEqual(out["overflow"], [], out)
        self.assertEqual(out["small"], [], out)
        self.assertEqual(out["start"], {"holo": 0, "empty": True}, out)
        o = out["open"]
        self.assertEqual((o["on"], o["holo"], o["css"], o["chosen"]), (True, 1, True, 1), out)
        self.assertGreater(o["scenes"], 3, out)
        self.assertGreaterEqual(o["fans"], 1, out)
        self.assertEqual(o["fanRound"], "50%", out)                    # its styles came with it
        self.assertEqual(o["disp"], ["Hologram fans", "Projector or screen", "LED matrix"], out)
        self.assertEqual(out["frame"]["fans"], 0, out)
        self.assertIn("picture", out["frame"]["note"])
        self.assertEqual(out["back"]["holo"], 1, out)                  # not asked for again
        self.assertEqual(out["reload"], {"on": True, "nav": "more", "holo": 1}, out)


if __name__ == "__main__":
    unittest.main()
