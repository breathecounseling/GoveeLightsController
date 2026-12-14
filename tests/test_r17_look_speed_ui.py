"""Browser check of Play -> Now playing -> "Speed of this look" (tests/ui_look_speed.js) on
an iPhone-sized screen, against a real controller driving fake boxes: set look A's speed,
switch to look B (1x), back to A (its speed), reload the page (still remembered), Reset.
No JS errors, no horizontal scroll, 44 px touch targets. Skipped when node or Playwright is
missing, or not on Linux (the fakes bind 127.0.0.N). SPEED_SHOTS=<dir> saves the card."""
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


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
@unittest.skipUnless(sys.platform.startswith("linux"), "the fake boxes bind 127.0.0.N")
@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class SpeedOfThisLookInTheBrowser(unittest.TestCase):
    def test_each_look_keeps_its_own_speed(self):
        from goveelights import controller as C
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        from goveelights.config import Config
        pre = set(threading.enumerate())
        self.addCleanup(lambda: [t.join(6) for t in set(threading.enumerate()) - pre])
        base = 20 + (os.getpid() * 11) % 200
        house = sorted(json.loads(OWNER.read_text())["devices"].items(), key=lambda kv: kv[1].get("order", 0))
        macs = ",".join(m for m, _ in house)
        fake = subprocess.Popen([sys.executable, str(ROOT / "tools" / "fake_govee.py"), "--counts", "93,108,60",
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
        cfg.data["master"]["speed"] = 0.5                   # an old app-wide speed: reset on upgrade
        cfg.save()
        ctl = C.Controller(cfg, presets=C.PresetStore(ROOT / "presets", user=tmp / "user"))
        self.addCleanup(ctl.shutdown)
        srv = Server(("127.0.0.1", 0), make_handler(ctl, lambda: None, Auth(tmp / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        shots = os.environ.get("SPEED_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_look_speed.js"), f"http://127.0.0.1:{srv.server_address[1]}/",
                              "comets", "fireworks", *([shots] if shots else [])], capture_output=True, text=True,
                             timeout=150, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["overflow"], [], out)
        self.assertEqual(out["small"], [], out)
        self.assertEqual(out["steps"], ["idle", "a set", "b", "a again", "reloaded", "reset",
                                        "reset beats a pending drag", "drag across a look change"], out)
        self.assertTrue(out["idle"]["disabled"], out)                    # nothing playing: nothing to set
        self.assertEqual((out["idle"]["out"], out["idle"]["reset"]), ("–", False), out)   # no "(this look)" with no look
        a0 = out["a0"]
        self.assertEqual(a0["label"], "Speed of this look")
        self.assertEqual((a0["out"], a0["value"], a0["reset"], a0["disabled"]), ("1.00× (this look)", 1, False, False), out)
        self.assertEqual(a0["help"], "Remembered for this look only.")
        self.assertEqual((out["a1"]["out"], out["a1"]["reset"]), ("2.00× (this look)", True), out)
        self.assertEqual((out["a1server"]["id"], out["a1server"]["speed"]), ("comets", 2.0), out)
        self.assertEqual((out["b"]["out"], out["b"]["value"], out["b"]["reset"]), ("1.00× (this look)", 1, False), out)
        self.assertEqual((out["bserver"]["id"], out["bserver"]["speed"]), ("fireworks", 1.0), out)
        self.assertEqual((out["a2"]["out"], out["a2"]["value"], out["a2"]["reset"]), ("2.00× (this look)", 2, True), out)
        self.assertEqual((out["reloaded"]["out"], out["reloaded"]["value"]), ("2.00× (this look)", 2), out)
        self.assertEqual((out["afterReset"]["out"], out["afterReset"]["reset"]), ("1.00× (this look)", False), out)
        self.assertEqual(out["afterReset2"]["value"], 1, out)
        self.assertEqual(out["resetServer"]["speed"], 1.0, out)
        # Reset sent while a drag was still waiting to go: Reset wins
        self.assertEqual((out["raceUi"]["out"], out["raceUi"]["reset"]), ("1.00× (this look)", False), out)
        self.assertEqual((out["raceServer"]["id"], out["raceServer"]["speed"]), ("comets", 1.0), out)
        # a drag begun on comets that carries on after fireworks starts changes comets only
        self.assertEqual((out["acrossServer"]["id"], out["acrossServer"]["speed"]), ("fireworks", 1.0), out)
        self.assertEqual((out["acrossUi"]["out"], out["acrossUi"]["value"]), ("1.00× (this look)", 1), out)
        self.assertEqual(ctl.presets.speeds(), {"comets": 1.5})
        # the Speed track ends where Brightness and Hue end
        self.assertEqual(len(set(out["tracks"])), 1, out["tracks"])
        ctl.presets.set_speed("comets", 1)
        self.assertEqual(out["hueChip"], [False, True, False], out)       # one Reset in sight at hue 0, not two
        self.assertEqual(ctl.cfg.data["master"]["speed"], 1.0)           # the old app-wide speed is gone


if __name__ == "__main__":
    unittest.main()
