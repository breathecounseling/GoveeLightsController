"""Browser check of Play -> Colours and Shows -> Late-night dimming (tests/ui_colours_sheet.js)
on an iPhone-sized screen (390x844, touch), against a real controller driving fake boxes
(tools/fake_govee.py). The owner, Dec 2026: "make the night time dimming a slider instead of
hard code, and give me the ability to edit individual colors in your effects".
Open Colours on a built-in, change one colour (the house's frames change), Save as my version
(the card says so), Put the original back (the house and the built-in file are as before),
Cancel restores; the dimming sliders save and come back after a reload, Try it now dims and
Stop puts it back. No JS errors, no horizontal scroll, 44 px touch targets.
Skipped when node or Playwright is missing, or not on Linux (the fakes bind 127.0.0.N).
COLOURS_SHOTS=<dir> saves screenshots."""
import hashlib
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

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "layouts" / "house.json"
PID = "warm-white"


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
@unittest.skipUnless(sys.platform.startswith("linux"), "the fake boxes bind 127.0.0.N")
@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class ColoursSheetInTheBrowser(unittest.TestCase):
    def test_change_save_restore_and_dimming(self):
        from goveelights import controller as C
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        from goveelights.config import Config
        pre = set(threading.enumerate())
        self.addCleanup(lambda: [t.join(6) for t in set(threading.enumerate()) - pre])
        base = 25 + (os.getpid() * 11) % 190                # a range of its own (other runs may be going)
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
        builtin = ROOT / "presets" / f"{PID}.json"
        disk = hashlib.sha256(builtin.read_bytes()).hexdigest()
        ctl = C.Controller(cfg, presets=C.PresetStore(ROOT / "presets", user=tmp / "user"))
        self.addCleanup(ctl.shutdown)
        srv = Server(("127.0.0.1", 0), make_handler(ctl, lambda: None, Auth(tmp / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        shots = os.environ.get("COLOURS_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_colours_sheet.js"),
                              f"http://127.0.0.1:{srv.server_address[1]}/", PID, *([shots] if shots else [])],
                             capture_output=True, text=True, timeout=240, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["overflow"], [], out)
        self.assertEqual(out["small"], [], out)
        self.assertEqual(out["steps"], ["open", "changed", "saved and restored", "cancel", "now playing", "dimming"], out)
        # 1. the sheet: the layer in words, its colour, the buttons for a built-in
        self.assertTrue(out["liveBefore"])
        self.assertEqual(out["title"], "Colours · Warm white")
        self.assertEqual(out["layers"], ["Solid colour on the whole house"], out)
        self.assertEqual(out["swatches"], ["Colour"], out)
        self.assertEqual(out["buttons"], ["Save as my version", "Save as new look", "Cancel"])
        self.assertTrue(out["mineDisabled"])                    # nothing changed yet
        # 2. one colour changed: the house changed, one request at a time while dragging
        self.assertTrue(out["changed"], out)
        r, g, b = (int(out["iceBlue"][k:k + 2], 16) for k in (0, 2, 4))
        self.assertGreater(b, r)
        self.assertGreater(out["dragTries"], 1)
        self.assertEqual(out["maxInflight"], 1, out)
        self.assertTrue(out["darkWarn"], out["darkNote"])
        self.assertTrue(out["mineEnabled"])
        # 3. saved, then the original back
        self.assertIn("your version", out["cardTag"])
        self.assertTrue(out["hexSaved"])
        self.assertEqual(out["playingAfterSave"]["id"], PID)
        self.assertEqual(out["buttonsMine"], ["Save as my version", "Save as new look", "Put the original back", "Cancel"])
        self.assertEqual(out["confirmText"], "Tap again to put the original back")
        self.assertTrue(out["restored"], out)
        self.assertNotIn("your version", out["cardTagAfter"])
        self.assertFalse((tmp / "user" / f"{PID}.json").exists())
        self.assertEqual(hashlib.sha256(builtin.read_bytes()).hexdigest(), disk)
        # 4. Cancel
        self.assertTrue(out["cancelChanged"])
        self.assertTrue(out["cancelRestored"])
        self.assertEqual(ctl.scene_dict["layers"][0]["params"], json.loads(builtin.read_text())["layers"][0]["params"])
        # 5. from Now playing
        self.assertEqual(out["nowTitle"], "Colours · Warm white")
        # 6. dimming
        self.assertEqual((out["lvlOut"], out["fadeOut"]), ("40%", "60 min"))
        self.assertIn("60 minutes later", out["dimHelp"])
        self.assertEqual(out["tryStatus"]["level"], 0.4)
        self.assertTrue(out["dimmed"], out)
        self.assertIsNone(out["tryAfter"])
        self.assertTrue(out["undimmed"], out)
        self.assertEqual(out["tryTextAfter"], "Try it now for 10 seconds")
        self.assertEqual(out["reloaded"], [True, 40, 60, "40%", "60 min"])
        self.assertEqual(out["saved"], {"enabled": True, "from": "22:00", "level": 0.4, "fade_min": 60})
        self.assertIsNone(ctl.engine.dim_try)


if __name__ == "__main__":
    unittest.main()
