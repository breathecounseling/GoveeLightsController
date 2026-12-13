"""Browser check of the retired Peak pictures (tests/ui_old_pictures.js) on an iPhone-sized
screen, against a real controller driving fake boxes (tools/fake_govee.py). The owner, Dec
2026: "instead of images, focus on making the lights cool in other ways". The preset grid,
the Featured strip and every filter chip hold no old picture; a collapsed 'Old pictures'
section below the grid holds all of them, and one tapped there plays on the house and opens
in the editor on a long press. In Shows, the show list and the playlist item picker put them
under 'Old pictures'. No JS errors, no horizontal scroll, 44 px touch targets.
Skipped when node or Playwright is missing, or not on Linux (the fakes bind 127.0.0.N).
OLD_PICTURES_SHOTS=<dir> saves the open section."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_r10_ui_playwright import NODE_PATH  # noqa: E402

from goveelights import shows_builtin as SB  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "layouts" / "house.json"


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
@unittest.skipUnless(sys.platform.startswith("linux"), "the fake boxes bind 127.0.0.N")
@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class OldPicturesInTheBrowser(unittest.TestCase):
    def test_old_pictures_are_listed_apart_and_still_play(self):
        from goveelights import controller as C
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        from goveelights.config import Config
        pre = set(threading.enumerate())
        self.addCleanup(lambda: [t.join(6) for t in set(threading.enumerate()) - pre])
        base = 25 + (os.getpid() * 7) % 190                # a range of its own (other runs may be going)
        house = sorted(json.loads(OWNER.read_text())["devices"].items(), key=lambda kv: kv[1].get("order", 0))
        macs = ",".join([m for m, _ in house] + ["AA:BB:CC:DD:EE:FF:00:41"])
        fake = subprocess.Popen([sys.executable, str(ROOT / "tools" / "fake_govee.py"), "--counts", "93,108,60,108",
                                 "--quiet", "--base", str(base), "--macs", macs],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(fake.stdout.close)
        self.addCleanup(fake.wait, 5)
        self.addCleanup(fake.terminate)
        self.assertIn("fake devices", fake.stdout.readline())
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        cfg = Config(tmp / "govee_config.json")
        cfg.import_layout(OWNER, create_missing=True)
        for k, d in enumerate(sorted(cfg.devices.values(), key=lambda d: d.get("order", 0))):
            d["ip"] = f"127.0.0.{base + k}"
            d["sku"] = "H805A"
        cfg.data["schedule"]["enabled"] = False
        cfg.save()
        ctl = C.Controller(cfg, presets=C.PresetStore(ROOT / "presets", user=tmp / "user"))
        self.addCleanup(ctl.shutdown)
        srv = Server(("127.0.0.1", 0), make_handler(ctl, lambda: None, Auth(tmp / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        shots = os.environ.get("OLD_PICTURES_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_old_pictures.js"),
                              f"http://127.0.0.1:{srv.server_address[1]}/", *([shots] if shots else [])],
                             capture_output=True, text=True, timeout=180, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["overflow"], [], out)
        self.assertEqual(out["small"], [], out)
        self.assertEqual(out["steps"], ["lists", "played", "editor", "shows"], out)
        old = set(SB.RETIRED_PICTURES)
        # 1. only under Old pictures, collapsed until opened
        self.assertEqual(set(out["old"]), old)
        self.assertEqual(out["oldCount"], str(len(old)))
        self.assertTrue(out["oldShown"])
        self.assertFalse(out["oldOpen"])
        self.assertTrue(out["oldOpenAfter"])
        # the thumbnails on screen in the opened section draw (they are not blank boxes)
        self.assertGreater(out["oldThumbsOnScreen"], 0, out)
        self.assertEqual(len(out["oldThumbsLit"]), out["oldThumbsOnScreen"], out)
        self.assertFalse(set(out["grid"]) & old, out["grid"])
        self.assertFalse(set(out["featured"]) & old, out["featured"])
        self.assertEqual(len(out["grid"]) + len(out["old"]), len(list((ROOT / "presets").glob("*.json"))))
        self.assertIn("peak-joy", out["grid"])                  # words stay
        self.assertIn("text-merry-christmas", out["grid"])
        self.assertEqual(out["chipLeaks"], [], out)
        # 2, 3. still playable and editable
        self.assertEqual(out["playing"], "peak-wreath")
        self.assertTrue(out["editorTab"], out)
        self.assertEqual(out["editorName"], "Peak picture: wreath")
        # 4. Shows: the retired show and the presets in their own group
        groups = dict((g, v) for g, v in out["showGroups"])
        self.assertEqual(groups.get("Old pictures"), ["Peak pictures"], out["showGroups"])
        self.assertNotIn("Peak pictures", groups.get("Built-in", []))
        pl = dict((g, v) for g, v in out["plGroups"])
        self.assertEqual(set(pl.get("Old pictures", [])), old)
        self.assertFalse(set(out["plMain"]) & old)
        self.assertNotIn(out["plFirst"], old)


if __name__ == "__main__":
    unittest.main()
