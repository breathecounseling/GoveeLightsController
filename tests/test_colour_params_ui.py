"""Browser check of the "Colours" section in Create -> What it is (tests/ui_colour_params.js) at
390 px against a real app server on fake boxes: the palette, the effect's own colours and its
built-in tones in one place, never twice, and no palette row where a palette changes nothing. Skipped when node or Playwright is missing.
COLOUR_SHOTS=<dir> saves the screenshots."""
import json
import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import test_r10_fourth_run as T  # noqa: E402
from test_r10_ui_playwright import NODE_PATH  # noqa: E402

from goveelights import addrun  # noqa: E402
from goveelights import controller as C  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
class ColoursInTheBrowser(unittest.TestCase):
    def test_colours_group_at_phone_width(self):
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        for p in (mock.patch.object(C.Controller, "CLOUD_THREAD", False), mock.patch.object(addrun, "_spawn")):
            p.start()
            self.addCleanup(p.stop)
        case = T.ControllerFourthRun("test_server_endpoints")
        case.addCleanup = self.addCleanup
        r, ctl = case.make()
        ctl.cloud_api.transport = T.FakeHTTP(T.DEVS)
        srv = Server(("127.0.0.1", 0), make_handler(ctl, lambda: None, Auth(Path(r.tmp) / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_colour_params.js"),
                              f"http://127.0.0.1:{srv.server_address[1]}/", os.environ.get("COLOUR_SHOTS", "")],
                             capture_output=True, text=True, timeout=120, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["overflow"], [])
        rows = out["rows"]

        def colours(fx):
            """The Colours section of What it is: everything after its heading, to the next heading
            (the palette picker shows as "## Palette")."""
            rs = rows[fx]
            k = rs.index("## Colours")
            end = next((j for j in range(k + 1, len(rs)) if rs[j].startswith("# ") or (rs[j].startswith("## ") and rs[j] != "## Palette")), len(rs))
            return rs[k + 1:end]

        tones = ["Rising shell colour", "Burst flash colour", "Gold (willows, embers, launch)", "Crackle colour"]
        self.assertEqual(out["tones"]["fireworks"], tones)
        # every colour is in one place, under What it is: the palette, the effect's own, its built-in tones
        self.assertLess(rows["fireworks"].index("## Colours"), rows["fireworks"].index("# How it looks"))
        self.assertEqual(colours("fireworks"), ["## Palette", "Shell colours", *tones])
        self.assertEqual(colours("fireworkspal"), ["## Palette", *tones])   # a palette leaves the tones, so they stay
        self.assertNotIn("Shell colours", rows["fireworkspal"])     # the palette's own colours hide as before
        for fx in ("fireworks", "fireworkspal", "rainbow", "gallery", "tree"):   # and are not listed twice
            self.assertEqual([r for r in rows[fx] if r.startswith("## Colours")], ["## Colours"], fx)
            after = rows[fx][rows[fx].index("# How it looks"):]
            self.assertFalse(set(after) & set(out["tones"][fx.removesuffix("pal")]), fx)
        self.assertEqual(colours("rainbow"), ["Rainbow colours"])  # no palette row: a palette would change nothing
        self.assertNotIn("## Palette", rows["rainbow"])
        self.assertNotIn("## Palette", rows["gallery"])
        self.assertTrue(out["tones"]["gallery"])
        self.assertTrue(set(out["tones"]["gallery"]) <= set(colours("gallery")))
        self.assertIn("## Palette", rows["tree"])
        self.assertEqual(colours("tree")[0], "## Palette")
        self.assertTrue(out["tones"]["tree"])
        self.assertTrue(set(out["tones"]["tree"]) <= set(colours("tree")))
        self.assertEqual(out["small"], [])
        r = out["reset"]
        self.assertEqual(r["before"], 0)                            # nothing to undo yet
        self.assertEqual(r["tweaked"], "#00ff00")
        self.assertTrue(r["shown"])
        self.assertEqual(r["text"], "Back to original colour")
        self.assertGreaterEqual(min(r["size"]), 44)
        self.assertFalse(r["after"])                                # the setting left the layer
        self.assertEqual(r["value"], "#ffedcc")                     # the effect's own flash colour again
        self.assertEqual(r["left"], 0)
        self.assertEqual(r["listShown"], 1)
        self.assertEqual(r["listText"], "Back to original colours")
        self.assertTrue(r["listAfter"])


if __name__ == "__main__":
    unittest.main()
