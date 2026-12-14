"""Browser check of finding, starting and finishing a look (tests/ui_creator_find.js) on an
iPhone-sized screen, against a real controller driving fake boxes (tools/fake_govee.py), with
the built-in presets and an empty folder for the owner's own.

The owner, Dec 2026: "do I have a truly optimized, easy to use, well constructed, and polished
effect creator I can use to build my own?" This checks the parts that get him to a starting
point and back out with a look saved and playing:
  - Create with nothing playing opens on "Make your own look" (Surprise me, Blank, the looks
    with search and chips), and nothing is sent to the house until he picks;
  - "Choose an effect": Solid colour on the first screen, Start here in the planned order, the
    whole list under 5,000 px, every one-line description whole on its tile;
  - a tap previews, closing puts the old effect back (on the phone and the house);
  - "warm" and "candle" find Candlelight on the first screen; Use this keeps it, records it
    under Recently used, and is one undo step;
  - Open…: thumbnails, the Mine chip picked once he has saved a look, the new look first;
  - Play: a Mine chip and a visible ✎ that opens the editor;
  - a look goes into a new playlist in four taps with no browser pop-up, and Shows -> New
    names a playlist in the app too.
No JS errors, no horizontal scroll, 44 px touch targets. Skipped when node or Playwright is
missing, or not on Linux (the fakes bind 127.0.0.N). CREATOR_FIND_SHOTS=<dir> saves screenshots."""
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

from goveelights.effect_blurbs import START_HERE, WHOLE_HOUSE  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "layouts" / "house.json"


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
@unittest.skipUnless(sys.platform.startswith("linux"), "the fake boxes bind 127.0.0.N")
@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class FindStartFinishInTheBrowser(unittest.TestCase):
    def test_find_start_and_finish_a_look(self):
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
        ctl = C.Controller(cfg, presets=C.PresetStore(ROOT / "presets", user=tmp / "user"))
        self.addCleanup(ctl.shutdown)
        srv = Server(("127.0.0.1", 0), make_handler(ctl, lambda: None, Auth(tmp / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        shots = os.environ.get("CREATOR_FIND_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_creator_find.js"),
                              f"http://127.0.0.1:{srv.server_address[1]}/", *([shots] if shots else [])],
                             capture_output=True, text=True, timeout=240, env={**os.environ, "NODE_PATH": NODE_PATH})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["overflow"], [], out)
        self.assertEqual(out["small"], [], out)
        self.assertEqual(out["dialogs"], [], out)
        self.assertEqual(out["steps"], ["start", "preview", "search", "open", "play", "playlist"], out)
        # 1. the first screen of Create
        self.assertTrue(out["starting"])
        self.assertTrue(out["editorHidden"])
        self.assertEqual(out["startCards"], ["🎲 Surprise me", "Blank"])
        self.assertTrue(out["startSearch"])
        self.assertEqual(out["startChips"][:2], ["all", "★"])     # no Mine chip before he has saved anything
        self.assertNotIn("_mine", out["startChips"])
        self.assertEqual(out["startPosts"], 0)                    # nothing sent to the house yet
        # 2. Choose an effect
        self.assertTrue(out["blankEditor"])
        self.assertEqual(out["pickerTitle"], "Choose an effect")
        self.assertTrue(out["solidOnScreen"])
        self.assertEqual(out["startHere"], START_HERE)
        self.assertEqual(out["groups"][0], "Start here")
        self.assertEqual(out["groups"][-1], "Scenes")
        self.assertLessEqual(out["pickerHeight"], 5200)          # ~85 effects in 2 columns (5040 px with Path)
        self.assertEqual(out["blurbsCut"], [])
        self.assertFalse(out["hasUtility"])
        # 3. preview, then close
        self.assertEqual(out["previewEffect"], "twinkle")
        self.assertEqual(out["previewBar"], "Trying Twinkle")
        self.assertTrue(out["previewSent"])
        self.assertEqual(out["afterClose"], {"same": True, "effect": "gradient", "was": "gradient"})
        self.assertTrue(out["houseBack"])
        # Done keeps what he is trying, as one undo step
        self.assertEqual(out["doneKeeps"], {"effect": "fire", "closed": True, "recent": "fire"})
        self.assertEqual(out["doneUndo"], {"effect": "gradient", "same": True})
        # a declined preview never lands in the undo history, even with a change still settling
        self.assertEqual(out["declined"], {"effect": "gradient", "fireInHistory": False})
        self.assertEqual(out["declinedUndo"], {"effect": "gradient", "same": True})
        # what the layer has now is marked, and first when it isn't in Start here
        self.assertEqual(out["nowTile"]["first"], "On this layer now")
        self.assertEqual(out["nowTile"]["firstTile"], "snowfall")
        self.assertEqual(set(out["nowTile"]["cur"]), {"snowfall"})
        self.assertEqual(out["cropTag"]["lines"], 1, out["cropTag"])
        self.assertLessEqual(len(out["cropTag"]["text"]), 24)
        self.assertEqual(out["cropMisaligned"], [])
        self.assertEqual(sorted(out["crop"]), sorted(WHOLE_HOUSE))  # "whole house: crops on one part", on those only
        # 4. search
        self.assertTrue(out["search"]["warm"]["candleOnScreen"], out["search"])
        self.assertIn("candlelight", out["search"]["warm"]["first"])
        self.assertEqual(out["search"]["candle"]["first"][0], "candlelight")
        self.assertTrue(out["search"]["candle"]["candleOnScreen"])
        self.assertEqual(out["search"]["snow"]["first"][0], "snowfall")
        self.assertIn("Nothing matches", out["noMatch"])
        self.assertIn("Open", out["noMatch"])                      # points to the ready-made looks
        self.assertNotIn("Broncos", out["placeholder"])
        self.assertIn("stadium_wave", out["words"]["broncos"])
        self.assertIn("candy_cane", out["words"]["christmas"])
        self.assertIn("flag", out["words"]["july"])
        for q in ("valentine", "halloween", "game day"):
            self.assertTrue(out["words"][q], q)
        self.assertEqual(out["hiddenDraws"], 0)                    # Play's hidden cards aren't drawn
        self.assertEqual(out["used"], {"effect": "candlelight", "closed": True, "recent": ["candlelight", "fire"], "canUndo": True})
        self.assertTrue(out["recentRow"])
        # 5. Open…
        self.assertEqual(out["savedId"], "porch-warm")
        self.assertEqual(out["open"]["chips"][:3], [["all", False], ["_mine", True], ["★", False]])  # Play's order
        self.assertEqual(out["open"]["first"][0], "porch-warm")
        self.assertTrue(out["open"]["mineBadge"])
        self.assertGreaterEqual(out["openLit"], 4)
        self.assertTrue(out["openSearch"])
        self.assertTrue(all("broncos" in i for i in out["openSearch"]), out["openSearch"])
        self.assertEqual(out["opened"], {"closed": True, "id": "broncos-game-day", "name": "Broncos game day"})
        # 6. Play
        self.assertEqual(out["playChips"][:3], ["all", "_mine", "★"])
        self.assertEqual(out["playMine"], ["porch-warm"])
        self.assertEqual(out["editBtns"], 1)
        self.assertEqual(out["editFromPlay"], {"tab": True, "id": "porch-warm"})
        # 7. playlists
        self.assertLessEqual(out["playlistTaps"], 4)
        self.assertEqual(out["playlists"]["Porch nights"]["items"], [{"preset": "porch-warm", "minutes": 5}])
        self.assertEqual(ctl.cfg.data["playlists"]["Porch nights"]["items"], [{"preset": "porch-warm", "minutes": 5}])
        self.assertEqual(out["showsNew"], "New playlist")
        self.assertIn("Quiet nights", out["showsMade"])
        self.assertEqual(out["again"]["items"], 1)
        self.assertIn("already", out["again"]["toast"])
        self.assertEqual(out["unsavedKept"], {"server": 2, "local": 9, "second": 1})
        self.assertFalse(out["refused"])


if __name__ == "__main__":
    unittest.main()
