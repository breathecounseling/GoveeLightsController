"""Create when the effects' long words (/api/effects?part=text) are slow, stalled or fail
(tests/ui_fx_text.js), at 390x844 against the owner's house on fake boxes:
  - with the text missing, a search does not match every effect on the word "undefined";
  - while the text is slow the layer editor says it is loading, then draws without it after
    about 4 s rather than staying empty for as long as the request hangs;
  - the editor panel drawn without the text gets its help (i) and blurb when a later try works.
No JS errors. Skipped when node or Playwright is missing, or not on Linux (the fakes bind
127.0.0.N)."""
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
class EffectTextLateOrMissing(unittest.TestCase):
    def test_create_without_the_long_words(self):
        url, _, _ = creator_house.start(self.addCleanup)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_fx_text.js"), url],
                             capture_output=True, text=True, timeout=240, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["steps"], ["search", "slow", "retry"], out)
        s = out["search"]
        self.assertFalse(s["ok"], out)
        self.assertLess(s["hits"], 10, out)                        # not all of them ("undefined")
        sl = out["slow"]
        self.assertIn("Loading", sl["first"]["status"], out)       # says so, at once
        self.assertFalse(sl["first"]["what"], out)
        self.assertTrue(sl["bare"]["what"], out)                    # drawn without the text after ~4 s
        self.assertEqual(sl["bare"]["info"], 0, out)
        self.assertTrue(sl["after"]["what"], out)                   # and again with it
        self.assertGreaterEqual(sl["after"]["info"], 1, out)
        self.assertTrue(sl["after"]["blurb"], out)
        r = out["retry"]
        self.assertEqual((r["bare"]["info"], r["bare"]["blurb"]), (0, ""), out)
        self.assertGreaterEqual(r["after"]["info"], 1, out)
        self.assertTrue(r["after"]["blurb"], out)
        self.assertGreaterEqual(r["asks"], 2, out)


if __name__ == "__main__":
    unittest.main()
