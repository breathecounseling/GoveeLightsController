"""More of time in Create on a phone (tests/ui_creator_time_more.js), against the owner's
house with the Tip, on fake boxes: a finger swiping up over the Timeline strip scrolls the
page and moves no bar; ⋯ Copy this layer on a layer that waits for the Path keeps the wait on
the copy, with no error; a layer that starts when the look repeats says it never shows; strip
rows with the same effect read differently; opening a saved build-up look in Create starts its
timeline at 0. Skipped when node or Playwright is missing, or not on Linux (the fakes bind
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


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
@unittest.skipUnless(sys.platform.startswith("linux"), "the fake boxes bind 127.0.0.N")
@unittest.skipUnless(creator_house.OWNER.exists(), "the owner's layout is not in this copy")
class MoreTimeOnAPhone(unittest.TestCase):
    def test_strip_copy_repeat_and_opening(self):
        url, ctl, _ = creator_house.start(self.addCleanup)
        shots = os.environ.get("CREATOR_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_creator_time_more.js"), url, shots],
                             capture_output=True, text=True, timeout=600, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out["errors"])     # no refused /api/scene, no toast error
        self.assertEqual(out["steps"], ["swipe", "copy", "never", "open"])
        # a swipe up over the strip scrolls the page, and no layer's start moves
        self.assertEqual(out["rows"], 5)
        self.assertGreater(out["swipeScroll"], 100)
        self.assertEqual(out["swipeStarts"], out["starts0"])
        # rows with the same effect read differently; ticks at round seconds
        self.assertEqual(len(set(out["names"])), 5, out["names"])
        self.assertTrue(all(int(t.split()[0]) % 5 == 0 for t in out["ticks"]), out["ticks"])
        # the copy waits for the Path too (and so does the original), on the house as well
        self.assertEqual(out["copyBefore"][1], {"after": 2})
        lives = [life for _, life in out["copyAfter"]]
        path_at = [e for e, _ in out["copyAfter"]].index("path")
        self.assertEqual(lives[1], {"after": path_at})
        self.assertEqual(lives[2], {"after": path_at})
        self.assertIn("When Path arrives", out["copySay"])
        self.assertEqual(out["housePath"], lives)
        # a start at the repeat: it says so, and the bar stays on the strip
        self.assertIn("never shows", out["never"])
        self.assertLessEqual(out["neverBar"], 100.01)
        self.assertIn("never shows fully", out["notFully"])
        self.assertTrue(out["fine"])
        # the build-up opens at its beginning: the Peak (starting at 5 s) is not in yet
        self.assertGreater(out["tlBefore"], 5)
        self.assertLess(out["tlOpened"], 3)
        self.assertLess(out["peakRedOpened"], 10)


if __name__ == "__main__":
    unittest.main()
