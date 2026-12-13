"""Browser check of More -> Map from the street at 390 px (tests/ui_street_map.js): no JS
errors, no horizontal scroll, 44 px touch targets, and the marker walk, marking corners (one
refused out of order), tape, photo taps, Use this map and Undo last against a real app
server. Skipped when node or Playwright is missing. STREET_MAP_SHOTS=<dir> saves screenshots."""
import json
import os
import subprocess
import sys
import threading
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_integration import Rig  # noqa: E402
from test_r10_ui_playwright import NODE_PATH  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
class StreetMapInTheBrowser(unittest.TestCase):
    def test_phone_width_flow(self):
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        r = Rig(self, datetime(2026, 12, 13, 17, 0), {"schedule": {"enabled": False}})
        ctl = r.ctl
        ctl.play_preset("warm-white", fade=0)
        ctl.set_live(True)
        eaves = ctl.engine.layout.run("Eaves")
        before = [(p.x, p.y) for p in eaves.pixels]
        srv = Server(("127.0.0.1", 0), make_handler(ctl, lambda: None, Auth(Path(r.tmp) / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_street_map.js"),
                              f"http://127.0.0.1:{srv.server_address[1]}/", os.environ.get("STREET_MAP_SHOTS", "")],
                             capture_output=True, text=True, timeout=180, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["overflow"], [])
        self.assertEqual(out["small"], [])
        self.assertEqual(out["steps"], ["card", "walk", "marked", "done", "tape", "photo", "applied", "undone"], out)
        self.assertIn("guess 31", out["texts"]["near"])
        self.assertIn("out of order", out["texts"]["refused"])
        self.assertIn("Couldn't read", out["texts"]["unreadable"])
        self.assertIn("2 taps", out["texts"]["photo"], out["texts"])
        self.assertIn("Map from the street has one bulb lit", out["texts"]["banner"])
        self.assertIn("Use this map", out["texts"]["use"])
        self.assertIn("Updated", out["texts"]["applied"])
        self.assertIn("restored", out["texts"]["undo"])
        sm = ctl.cfg.data["street_map"]
        self.assertEqual(sorted(sm["marks"][eaves.mac].values()), [0, 31])
        self.assertEqual(len(sm["photos"]), 1)
        self.assertEqual(len(sm["measures"]), 1)
        self.assertEqual([(p.x, p.y) for p in ctl.engine.layout.run("Eaves").pixels], before)   # undone
        self.assertIsNone(ctl.engine.takeover)                    # the marker gave the house back
        self.assertFalse(ctl.bulbcheck.active)


if __name__ == "__main__":
    unittest.main()
