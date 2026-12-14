"""The effect creator's server side, fast and out of the house's way (Track D):

- preview tiles are drawn in a helper process (goveelights/thumbs.py), so 80 picker tiles
  and six whole-look Mix tiles don't make the house's frames late: a frame-gap recorder on
  the output sees 19 fps or more and no gap over 80 ms, and the governor doesn't step down;
  without the helper, the in-app worker keeps to the gaps between the engine's frames;
- tiles from the helper are the same frames the app draws itself (no rendering changes);
- the frame-rate governor counts the render thread's CPU time, not waiting;
- pages and the big replies go gzipped with an ETag and answer 304 when unchanged;
- /api/scene (GET and POST) says how heavy the look is (cost_ms, budget_ms; cost_fresh is
  false while the number is still the last look's), and so does /api/status (scene_cost);
- the live preview stream follows the engine's frames (about 20 a second, not 12);
- tools/bench.py --effects and --scene."""
import gzip
import hashlib
import http.client
import io
import json
import sys
import tempfile
import threading
import time
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from test_rack import house  # noqa: E402

from goveelights import thumbs  # noqa: E402
from goveelights.effects import EFFECTS  # noqa: E402
from goveelights.engine import Engine, FrameGovernor  # noqa: E402
from goveelights.output import Output  # noqa: E402
from goveelights.scene import BLENDS, Scene  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

# six heavy layers, three FX each: what a creator could build at worst
HEAVY = {"name": "Six layers", "layers": [
    {"effect": e, "blend": "normal" if i == 0 else "lighten", "opacity": 0.9,
     "fx": [{"type": f} for f in ("glow", "shimmer", "glitter")]}
    for i, e in enumerate(("aurora", "glitter", "shimmer", "fire", "fizz", "fireflies"))]}
LOOK = {"palette": "", "hue": 0.0}


class GapRecorder(Output):
    """A stand-in for the boxes that notes when each frame went out."""

    def __init__(self):
        self.times = []

    def start(self, force=False):
        pass

    def stop(self):
        pass

    def send_frames(self, frames):
        self.times.append(time.perf_counter())

    def send_frame(self, mac, frame):
        pass

    def pace(self, a, b):
        ts = [t for t in self.times if a <= t <= b]
        gaps = [(y - x) * 1000 for x, y in zip(ts, ts[1:])]
        return (len(ts) - 1) / (ts[-1] - ts[0]), max(gaps)


def running_engine(test, scene: dict):
    out = GapRecorder()
    e = Engine(house(), out, fps=20)
    e.governor = FrameGovernor(down_after=1.0)
    e.set_scene(Scene.from_dict(scene, {}))
    e.start(live=True)
    test.addCleanup(e.stop, False)
    time.sleep(0.6)                      # settle: the first frames warm the caches
    return e, out


def tiles_in(test, e, tiles, specs, threads=2):
    """Draw these tiles, `threads` requests at a time (the phone keeps two in flight)."""
    sig = "test-layout"
    todo = list(enumerate(specs))
    res, lock = {}, threading.Lock()

    def ask():
        while True:
            with lock:
                if not todo:
                    return
                i, spec = todo.pop(0)
            try:
                res[i] = tiles.run("tile", spec, e.layout, sig, {}, key=("t", i))
            except Exception as ex:             # noqa: BLE001 - the test says which
                res[i] = {"error": repr(ex), "frames": []}
    ts = [threading.Thread(target=ask) for _ in range(threads)]
    a = time.perf_counter()
    for t in ts:
        t.start()
    for t in ts:
        t.join(120)
    return a, time.perf_counter(), res


def picker_specs(n=None):
    names = [k for k, v in EFFECTS.items() if v.group != "Utility"][:n]
    return [{"scene": {"layers": [{"effect": k}]}, "look": LOOK, "frames": 12, "fps": 6.0, "warm": True} for k in names]


def blend_specs():
    out = []
    for m in BLENDS:
        sc = json.loads(json.dumps(HEAVY))
        sc["layers"][-1]["blend"] = m
        out.append({"scene": sc, "look": LOOK, "frames": 6, "fps": 6.0, "warm": False})
    return out


class TilesLeaveTheHouseAlone(unittest.TestCase):
    def test_helper_process_80_picker_tiles_and_mix_tiles(self):
        e, out = running_engine(self, HEAVY)
        tiles = thumbs.Tiles(lambda: e, process=True)
        self.addCleanup(tiles.close)
        a, b, res = tiles_in(self, e, tiles, picker_specs() + blend_specs())
        self.assertGreaterEqual(len(res), 80 + len(BLENDS) - 10)
        self.assertEqual([r for r in res.values() if not r["frames"]], [])
        self.assertEqual(tiles.child.stats["failed"], 0)
        self.assertGreaterEqual(tiles.child.stats["jobs"], 80)     # drawn in the helper, not here
        fps, gap = out.pace(a, b)
        self.assertGreaterEqual(fps, 19.0, (fps, gap))
        self.assertLessEqual(gap, 80.0, (fps, gap))
        self.assertEqual(e.governor.changes, 0)

    def test_without_the_helper_the_worker_keeps_to_the_gaps(self):
        e, out = running_engine(self, {"layers": [{"effect": "aurora"}, {"effect": "glitter", "blend": "lighten"},
                                                  {"effect": "fire", "blend": "screen", "fx": [{"type": "glow"}]}]})
        tiles = thumbs.Tiles(lambda: e, process=False)
        self.addCleanup(tiles.close)
        a, b, res = tiles_in(self, e, tiles, picker_specs(30))
        self.assertEqual(len(res), 30)
        fps, gap = out.pace(a, b)
        self.assertGreaterEqual(fps, 19.0, (fps, gap))
        self.assertLessEqual(gap, 80.0, (fps, gap))
        self.assertEqual(e.governor.changes, 0)
        self.assertGreater(tiles.worker.stats["frames"], 300)      # drawn here, a frame at a time

    def test_the_helper_draws_the_same_frames(self):
        L = house()
        tiles = thumbs.Tiles(lambda: None, process=True)
        self.addCleanup(tiles.close)
        for spec in (picker_specs(3) + [{"scene": {"layers": [{"effect": "snowfall"}]}, "look": LOOK,
                                         "frames": 8, "fps": 6.0, "warm": True}] + blend_specs()[:1]):
            here = thumbs.drain(thumbs.tile(spec, L, {}))
            there = tiles.run("tile", spec, L, "sig", {})
            self.assertEqual(hashlib.sha1("".join(here["frames"]).encode()).hexdigest(),
                             hashlib.sha1("".join(there["frames"]).encode()).hexdigest(), spec["scene"])
        self.assertEqual(tiles.child.stats["failed"], 0)

    def test_a_bad_scene_and_a_dead_helper(self):
        L = house()
        tiles = thumbs.Tiles(lambda: None, process=True)
        self.addCleanup(tiles.close)
        with self.assertRaises(ValueError):
            tiles.run("tile", {"scene": {"layers": [{"effect": "no-such-effect"}]}, "look": LOOK, "frames": 4,
                               "fps": 6.0}, L, "sig", {})
        spec = picker_specs(1)[0]
        self.assertTrue(tiles.run("tile", spec, L, "sig", {})["frames"])
        tiles.child._p.kill()                          # the helper dies: the next tile is drawn here
        tiles.child._p.wait(5)
        time.sleep(0.2)
        self.assertEqual(len(tiles.run("tile", spec, L, "sig", {})["frames"]), 12)

    def test_after_the_helper_dies_mid_job_the_fallback_keeps_to_the_gaps(self):
        L = house()
        tiles = thumbs.Tiles(lambda: None, process=True)
        self.addCleanup(tiles.close)
        paced = []
        tiles.worker._pace = lambda est: paced.append(est)

        def dies(*a, **k):                             # the helper stops while this job waits on it
            tiles.child._broke("test: the helper process stopped")
            raise thumbs.ChildError("the helper process stopped")
        tiles.child.call = dies
        res = tiles.run("tile", picker_specs(1)[0], L, "sig", {})
        self.assertEqual(len(res["frames"]), 12)
        drawn = tiles.worker.stats["frames"]
        self.assertGreaterEqual(drawn, 12)
        self.assertGreaterEqual(len(paced), drawn)     # every frame drawn here waited for a gap
        self.assertTrue(all(e < 0.5 for e in paced), paced)   # the failed call isn't taken for a frame's cost

    def test_identical_requests_share_one_drawing(self):
        L = house()
        tiles = thumbs.Tiles(lambda: None, process=False)
        self.addCleanup(tiles.close)
        spec = {"scene": {"layers": [{"effect": "fireworks"}]}, "look": LOOK, "frames": 12, "fps": 6.0, "warm": True}
        got = []
        ts = [threading.Thread(target=lambda: got.append(tiles.run("tile", spec, L, "s", {}, key="same"))) for _ in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(30)
        self.assertEqual(len(got), 4)
        self.assertEqual(tiles.worker.stats["jobs"], 1)

    def test_a_newer_timing_replaces_one_still_waiting(self):
        w = thumbs.Worker(lambda: None)
        self.addCleanup(w.close)
        gate = threading.Event()
        ran = []

        def job(name, wait=False):
            def g():
                if wait:
                    gate.wait(5)
                ran.append(name)
                return name
                yield
            return g
        w.submit(job("busy", True), key="busy")
        for k in range(5):
            w.submit(job(f"draft{k}"), key=f"d{k}", slot="cost")
        gate.set()
        deadline = time.monotonic() + 5
        while len(ran) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.1)
        self.assertEqual(ran, ["busy", "draft4"])


class _SleepScene:
    """Takes `cost` seconds of wall time a frame without using the CPU (waiting)."""
    def __init__(self, cost):
        self.cost = cost

    def render(self, t, layout, master=None, audio=None):
        time.sleep(self.cost)
        return [(0.1, 0.2, 0.3)] * layout.n

    def adopt_state(self, *a, **k):
        pass


class GovernorCountsCpuTime(unittest.TestCase):
    def test_waiting_is_not_a_heavy_look(self):
        e = Engine(house(), GapRecorder(), fps=20)
        e.governor = FrameGovernor(down_after=0.25, up_after=0.25)
        e.set_scene(_SleepScene(0.047))                 # 47 ms of wall time, nearly no CPU
        e.start(live=False)
        self.addCleanup(e.stop, False)
        time.sleep(1.5)
        self.assertEqual(e.governor.changes, 0, e.governor.state())
        self.assertLess(e.stats["cpu_ms"], 10)
        self.assertGreater(e.stats["render_ms"], 40)

    def test_a_busy_computer_still_steps_down(self):
        # Another program has the CPU (a one-core Pi, the helper process on a small board):
        # this thread waits, so its own CPU time stays low, but every frame goes out late.
        # Lateness that keeps on is a computer that can't keep up, whatever the CPU clock says.
        e = Engine(house(), GapRecorder(), fps=20)
        e.governor = FrameGovernor(down_after=0.25, up_after=30)
        e.set_scene(_SleepScene(0.07))                  # 70 ms a frame of a 50 ms budget, nearly no CPU
        e.start(live=False)
        self.addCleanup(e.stop, False)
        deadline = time.monotonic() + 4
        while e.governor.changes == 0 and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertGreaterEqual(e.governor.changes, 1, e.governor.state())
        self.assertLess(e.stats["cpu_ms"], 10)

    def test_the_engine_says_when_its_next_frame_is(self):
        e = Engine(house(), GapRecorder(), fps=20)
        e.set_scene(Scene.from_dict({"layers": [{"effect": "rainbow"}]}, {}))
        seen = []
        e.start(live=False)
        self.addCleanup(e.stop, False)
        with e.frame_cond:
            for _ in range(3):
                s = e.frame_seq
                e.frame_cond.wait_for(lambda: e.frame_seq != s, timeout=1)
                seen.append((e.frame_seq, e.busy, e.next_wake > time.perf_counter() - 0.06))
        self.assertEqual([x[0] for x in seen], sorted({x[0] for x in seen}))
        self.assertTrue(all(not busy and ahead for _, busy, ahead in seen), seen)


class GzipAndETag(unittest.TestCase):
    """The app's pages and big replies: gzipped, with an ETag, 304 when unchanged."""

    def setUp(self):
        from goveelights import app_server
        from goveelights.auth import Auth
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.layout = {"pixels": [[i, 0] for i in range(400)], "bounds": [0, 0, 400, 1]}
        ctl = types.SimpleNamespace(layout_info=lambda: self.layout, note_remote=lambda h: None,
                                    status=lambda: {"live": False})
        self.srv = app_server.Server(("127.0.0.1", 0), app_server.make_handler(ctl, lambda: None, Auth(Path(tmp.name) / "a.json")))
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def req(self, path, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        c.request("GET", path, None, {"Host": "127.0.0.1", **(headers or {})})
        r = c.getresponse()
        out = r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
        c.close()
        return out

    def test_the_page(self):
        raw = (ROOT / "goveelights" / "web" / "app.html").read_bytes()
        s, h, b = self.req("/", {"Accept-Encoding": "gzip, deflate, br"})
        self.assertEqual((s, h["content-encoding"], h["vary"]), (200, "gzip", "Accept-Encoding"))
        self.assertEqual(gzip.decompress(b), raw)
        self.assertLess(len(b), len(raw) / 2.5)
        self.assertEqual(h["cache-control"], "private, no-cache")
        tag = h["etag"]
        s, h2, b2 = self.req("/", {"Accept-Encoding": "gzip", "If-None-Match": tag})
        self.assertEqual((s, b2, h2["etag"]), (304, b"", tag))
        self.assertEqual(h2["x-frame-options"], "DENY")                 # the security headers still go
        s, h3, b3 = self.req("/", {"If-None-Match": 'W/"something-else"'})
        self.assertEqual((s, b3), (200, raw))                           # no gzip asked: plain
        self.assertNotIn("content-encoding", h3)
        self.assertNotIn("content-encoding", self.req("/", {"Accept-Encoding": "gzip;q=0"})[1])

    def test_a_changed_file_gets_a_new_etag(self):
        from goveelights import app_server
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "page.html"
            p.write_text("one" * 1000)
            a = app_server._page(p)
            self.assertEqual(app_server._page(p), a)                     # unchanged: the same answer
            p.write_text("two" * 1001)
            b = app_server._page(p)
            self.assertNotEqual(a[2], b[2])
            self.assertEqual(gzip.decompress(b[1]), p.read_bytes())

    def test_json_replies(self):
        s, h, b = self.req("/api/layout", {"Accept-Encoding": "gzip"})
        self.assertEqual((s, h["content-encoding"]), (200, "gzip"))
        self.assertEqual(json.loads(gzip.decompress(b)), self.layout)
        s, _, b = self.req("/api/layout", {"If-None-Match": h["etag"]})
        self.assertEqual((s, b), (304, b""))
        self.layout["bounds"] = [0, 0, 401, 1]                          # the layout changed: a new reply
        s, h2, b = self.req("/api/layout", {"If-None-Match": h["etag"]})
        self.assertEqual(s, 200)
        self.assertNotEqual(h2["etag"], h["etag"])
        s, h, b = self.req("/api/status", {"Accept-Encoding": "gzip"})
        self.assertEqual((s, h["cache-control"]), (200, "no-store"))     # live state is never kept
        self.assertNotIn("etag", h)
        self.assertNotIn("content-encoding", h)                         # small: not worth it


class SceneCostAndStream(unittest.TestCase):
    """/api/scene and /api/status say how heavy the look is; the stream follows the engine."""

    def setUp(self):
        from goveelights import controller as C
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        from goveelights.config import Config
        import shutil
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        cfg = Config(tmp / "govee_config.json")
        cfg.import_layout(ROOT / "layouts" / "examples" / "gable-house.json", create_missing=True)
        cfg.data["schedule"]["enabled"] = False
        cfg.save()
        self.ctl = C.Controller(cfg, presets=C.PresetStore(ROOT / "presets", user=tmp / "user"))
        self.addCleanup(self.ctl.shutdown)
        self.srv = Server(("127.0.0.1", 0), make_handler(self.ctl, lambda: None, Auth(tmp / "auth.json")))
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=20)
        c.request(method, path, json.dumps(body) if body is not None else None,
                  {"Host": "127.0.0.1", "X-Requested-With": "lights", "Content-Type": "application/json"})
        r = c.getresponse()
        out = json.loads(r.read())
        c.close()
        return out

    def test_cost_ms_and_budget_ms(self):
        r = self.call("POST", "/api/scene", {"scene": HEAVY})
        self.assertTrue(r["ok"])
        self.assertEqual(r["budget_ms"], 50.0)
        self.assertIn("cost_ms", r)
        self.assertIs(r["cost_fresh"], False)                          # not timed yet
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            g = self.call("GET", "/api/scene")
            if g["cost_fresh"]:
                break
            time.sleep(0.1)
        self.assertGreater(g["cost_ms"], 1.0)
        self.assertEqual(g["budget_ms"], 50.0)
        self.assertEqual(self.call("GET", "/api/status")["scene_cost"],
                         {"cost_ms": g["cost_ms"], "budget_ms": 50.0, "cost_fresh": True})
        heavy = g["cost_ms"]
        r = self.call("POST", "/api/scene", {"scene": {"name": "one", "layers": [{"effect": "solid"}]}})
        if not r["cost_fresh"]:                                        # until it is timed: the last look's number, marked old
            self.assertEqual(r["cost_ms"], heavy)
            self.assertIs(self.call("GET", "/api/status")["scene_cost"]["cost_fresh"], False)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not self.call("GET", "/api/scene")["cost_fresh"]:
            time.sleep(0.1)
        light = self.call("GET", "/api/scene")
        self.assertTrue(light["cost_fresh"])
        self.assertLess(light["cost_ms"], heavy / 4)                   # one solid colour is far lighter

    def test_preview_tiles_through_the_api(self):
        a = self.call("POST", "/api/thumb", {"scene": {"layers": [{"effect": "comet"}]}, "frames": 12, "fps": 6})
        self.assertEqual((len(a["frames"]), a["fps"]), (12, 6.0))
        b = self.call("POST", "/api/thumb", {"scene": HEAVY, "frames": 6, "fps": 6, "warm": False})
        self.assertEqual(len(b["frames"]), 6)
        bad = self.call("POST", "/api/thumb", {"scene": {"layers": [{"effect": "nope"}]}})
        self.assertFalse(bad["ok"])
        again = self.call("POST", "/api/thumb", {"scene": {"layers": [{"effect": "comet"}]}, "frames": 12, "fps": 6})
        self.assertEqual(again, a)                                       # kept: the same tile

    def test_the_stream_follows_the_engine(self):
        self.ctl.play_scene({"layers": [{"effect": "rainbow"}]}, {"kind": "scene", "name": "r"})
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        c.request("GET", "/api/stream", None, {"Host": "127.0.0.1"})
        r = c.getresponse()
        n, start = 0, None
        while True:
            line = r.fp.readline()
            if line.startswith(b"data: "):
                n += 1
                if start is None:
                    start, n = time.perf_counter(), 0
                elif time.perf_counter() - start > 2.0:
                    break
        c.close()
        rate = n / (time.perf_counter() - start)
        self.assertGreaterEqual(rate, 17.0)
        self.assertLessEqual(rate, 21.0)


class BenchEffectsAndScenes(unittest.TestCase):
    def test_effects_and_a_scene_file(self):
        import bench
        items = bench.effects()
        names = [n for n, _ in items]
        self.assertIn("aurora", names)
        self.assertIn("fx:glitter", names)
        self.assertEqual(len(names), len(EFFECTS) + len(__import__("goveelights.fx", fromlist=["FX"]).FX))
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "my-look.json"
            f.write_text(json.dumps(HEAVY))
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(bench.main(["--seconds", "0.1", "--scene", str(f), "--layout",
                                             str(ROOT / "layouts" / "examples" / "gable-house.json")]), 0)
            self.assertIn("Six layers", buf.getvalue())
            self.assertIn("/1 looks hold 20 fps", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
