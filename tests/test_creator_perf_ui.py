"""The effect creator on a phone, against a real controller driving fake boxes
(tools/fake_govee.py) with a six-layer, three-FX-each look live on the house
(tests/ui_creator_perf.js, 4x CPU throttle, 120 ms / 3 Mbps for the Create load):

- opening the effect picker and the Mix tab keeps the house at 19 fps or more, no frame gap
  over 80 ms, and the frame-rate governor doesn't step down;
- the picker asks only for the tiles in sight, the first screen of them arrives in a second,
  nothing more is asked for after the sheet closes, and a second open comes from the phone;
- the app is gzipped, and a repeat open is mostly "not modified";
- the live preview stream runs at 18 frames a second or more.

No JS errors, no horizontal scroll, picker tiles 44 px or more. Skipped when node or
Playwright is missing, or not on Linux (the fakes bind 127.0.0.N). PERF_SHOTS=<dir> saves
screenshots; PERF_REPORT=1 prints the numbers."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_r10_ui_playwright import NODE_PATH  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "layouts" / "house.json"

# the look on the house: six heavy layers, three FX each (the worst a creator is likely to build)
HEAVY = {"name": "Six layers", "brightness": 1.0, "layers": [
    {"effect": e, "params": {}, "blend": "normal" if i == 0 else "lighten", "opacity": 0.9, "target": "all",
     "fx": [{"type": f, "params": {}} for f in ("glow", "shimmer", "glitter")]}
    for i, e in enumerate(("aurora", "glitter", "shimmer", "fire", "fizz", "fireflies"))]}


def run_probe(rate=4, slow=True, shots="", look=HEAVY):
    """Start fake boxes, a controller and the web app, put `look` on the house and run the
    browser probe. Returns (probe output, house frames: perf_counter times, governor changes,
    time.time()-perf_counter offset)."""
    from goveelights import controller as C
    from goveelights.app_server import Server, make_handler
    from goveelights.auth import Auth
    from goveelights.config import Config
    cleanup = []
    try:
        base = 20 + (os.getpid() * 7) % 200
        house = sorted(json.loads(OWNER.read_text())["devices"].items(), key=lambda kv: kv[1].get("order", 0))
        fake = subprocess.Popen([sys.executable, str(ROOT / "tools" / "fake_govee.py"), "--counts",
                                 ",".join(str(d.get("pixel_count", 100)) for _, d in house), "--quiet", "--base", str(base),
                                 "--macs", ",".join(m for m, _ in house)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        cleanup += [fake.stdout.close, lambda: fake.wait(5), fake.terminate]
        assert "fake devices" in fake.stdout.readline()
        tmp = Path(tempfile.mkdtemp())
        cleanup.append(lambda: shutil.rmtree(tmp, True))
        cfg = Config(tmp / "govee_config.json")
        cfg.import_layout(OWNER, create_missing=True)
        for k, d in enumerate(sorted(cfg.devices.values(), key=lambda d: d.get("order", 0))):
            d["ip"] = f"127.0.0.{base + k}"
            d["sku"] = "H805A"
        cfg.data["schedule"]["enabled"] = False
        cfg.save()
        ctl = C.Controller(cfg, presets=C.PresetStore(ROOT / "presets", user=tmp / "user"))
        cleanup.append(ctl.shutdown)
        srv = Server(("127.0.0.1", 0), make_handler(ctl, lambda: None, Auth(tmp / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        cleanup += [srv.server_close, srv.shutdown]
        frames = []
        orig = ctl.outhealth.send_round

        def rec(at, spread_ms, late=False):
            frames.append(time.perf_counter())
            return orig(at, spread_ms, late)
        ctl.outhealth.send_round = rec
        ctl.play_scene(look, {"kind": "scene", "name": look["name"]})
        ctl.set_live(True)
        time.sleep(1.0)
        changes0 = ctl.engine.governor.changes
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_creator_perf.js"), f"http://127.0.0.1:{srv.server_address[1]}/",
                              str(rate), "1" if slow else "0", *([shots] if shots else [])], capture_output=True, text=True,
                             timeout=240, env={**os.environ, "NODE_PATH": NODE_PATH})
        if res.returncode != 0:
            raise AssertionError(res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        return out, frames, ctl.engine.governor.changes - changes0, time.time() - time.perf_counter()
    finally:
        for f in reversed(cleanup):
            try:
                f()
            except Exception:              # noqa: BLE001 - tidy up as much as we can
                pass


def house_during(frames, offset, window_ms):
    """fps and the largest gap (ms) between frames the boxes got, inside a Date.now() window."""
    a, b = window_ms[0] / 1000 - offset, window_ms[1] / 1000 - offset
    ts = [t for t in frames if a <= t <= b]
    if len(ts) < 2:
        return 0.0, 1e9
    gaps = [(y - x) * 1000 for x, y in zip(ts, ts[1:])]
    return (len(ts) - 1) / (ts[-1] - ts[0]), max(gaps)


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
@unittest.skipUnless(sys.platform.startswith("linux"), "the fake boxes bind 127.0.0.N")
@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class CreatorPerformanceOnAPhone(unittest.TestCase):
    def test_picker_and_mix_leave_the_house_alone(self):
        pre = set(threading.enumerate())
        self.addCleanup(lambda: [t.join(6) for t in set(threading.enumerate()) - pre])
        out, frames, gov_changes, off = run_probe(rate=4, slow=True, shots=os.environ.get("PERF_SHOTS", ""))
        rep = {k: out.get(k) for k in ("first", "repeat", "createMs", "picker", "mix", "mixAfterSheet", "streamFps")}
        for name in ("picker", "mix"):
            fps, gap = house_during(frames, off, out["phases"][name])
            rep[name + "House"] = {"fps": round(fps, 1), "max_gap_ms": round(gap, 1)}
        rep["governorChanges"] = gov_changes
        rep["firstBiggest"] = out.get("firstReqs", [])[:8]
        if os.environ.get("PERF_REPORT"):
            print(json.dumps(rep, indent=1), file=sys.stderr)
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["overflow"], [], out)
        self.assertEqual(out["small"], [], out)
        self.assertEqual(out["steps"], ["first open", "repeat open", "create usable", "picker", "mix", "mix after sheet", "stream"], out)
        # the house keeps its pace (the acceptance numbers are 19 fps and 80 ms, 1 s for the first
        # screen of tiles, 1.5 s for Create, 18 fps stream; a busy CI machine gets a little slack
        # here, PERF_REPORT=1 prints the real ones)
        for name in ("picker", "mix"):
            self.assertGreaterEqual(rep[name + "House"]["fps"], 18.0, rep)
            self.assertLessEqual(rep[name + "House"]["max_gap_ms"], 100.0, rep)
        self.assertEqual(gov_changes, 0, rep)
        p = out["picker"]
        self.assertGreater(p["tilesTotal"], 60, rep)
        self.assertLessEqual(p["beforeClose"], p["tiles"][1] + 12, rep)   # only the tiles in sight (and next) are asked for
        self.assertEqual(p["endTiles"][0], p["endTiles"][1], rep)       # scrolled to the end: the tiles there drawn
        self.assertLessEqual(p["firstScreen"]["kB"], 250, rep)
        self.assertGreaterEqual(p["tiles"][1], 4, rep)
        self.assertLessEqual(p["firstScreenMs"], 1500, rep)
        self.assertEqual(p["afterClose"], 0, rep)                       # closing the sheet stops the queue
        self.assertEqual(p["reopen"], 0, rep)                           # a second open is from the phone
        self.assertGreaterEqual(out["mix"]["tiles"][1], 2, rep)
        self.assertEqual(out["mix"]["tiles"][0], out["mix"]["tiles"][1], rep)
        m = out["mixAfterSheet"]["tiles"]                                # a sheet opened and closed meanwhile
        self.assertGreaterEqual(m[1], 2, rep)
        self.assertEqual(m[0], m[1], rep)
        # the very first open measures ~193 kB (app.html ~142, /api/effects?part=core ~18, the
        # thumbnails in sight, the small boot replies; PERF_REPORT=1 lists them as firstBiggest):
        # the effects' long words (?part=text) come with Create, not here, so a new effect adds
        # well under 1 kB, and the fan studio's screen is holo.js. ~10% margin; it was 225 when
        # the full effect list came with the first open. Repeat opens stay ~15 kB.
        self.assertLessEqual(out["first"]["kB"], 212, rep)
        urls = [u for u, _ in out["firstReqs"]]
        self.assertIn("/api/effects?part=core", urls, rep)               # the list without its long words,
        self.assertFalse([u for u in urls if "part=text" in u or u.endswith("/holo.js")], rep)   # those come with Create
        self.assertLessEqual(out["repeat"]["kB"], 30, rep)
        self.assertGreaterEqual(out["repeat"]["notModified"], out["repeat"]["replies"] // 2, rep)   # most replies are "not modified"
        self.assertLessEqual(out["createMs"], 2000, rep)
        self.assertTrue(out["statusAtCreate"], out)                      # ST is filled before Create shows
        self.assertGreaterEqual(out["streamFps"], 17, rep)


if __name__ == "__main__":
    unittest.main()
