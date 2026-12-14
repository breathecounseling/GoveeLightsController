"""Browser check of the "Colours" group in Create -> Source (tests/ui_colour_params.js) at
390 px against a real app server on fake boxes. Skipped when node or Playwright is missing.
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
        tail = ["## Colours", "Rising shell colour", "Burst flash colour", "Gold (willows, embers, launch)", "Crackle colour"]
        self.assertEqual(rows["fireworks"][-5:], tail)
        self.assertEqual(rows["fireworkspal"][-5:], tail)          # a palette leaves them, so they stay
        self.assertNotIn("Shell colours", rows["fireworkspal"])     # the palette's own colours hide as before
        self.assertEqual(rows["rainbow"][-2:], ["## Colours", "Rainbow colours"])
        self.assertNotIn("## Palette", rows["rainbow"])
        self.assertNotIn("## Palette", rows["gallery"])
        self.assertIn("## Palette", rows["tree"])
        self.assertEqual(rows["tree"].index("## Colours"), len(rows["tree"]) - 5)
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
