"""Speed belongs to each look, not the app: the per-look speed map (in the preset store's
_meta.json, next to the favourites), applying it whenever a look starts (play, playlist
step, show cue, evolve, takeovers and what they put back), crossfades where the outgoing
look keeps its own speed, drafts, validation, the /api/look/speed endpoint and the
upgrade that resets the old app-wide speed."""
import json
import math
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_integration import PRESETS, Rig  # noqa: E402
from test_rack import house  # noqa: E402

from goveelights import controller as C  # noqa: E402
from goveelights import shows  # noqa: E402
from goveelights.engine import Engine  # noqa: E402
from goveelights.output import MemoryOutput  # noqa: E402

EVENING = datetime(2026, 12, 20, 19, 0).astimezone()


def store(test) -> C.PresetStore:
    """The built-in presets with a throwaway folder for your own (and _meta.json)."""
    tmp = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, tmp, True)
    return C.PresetStore(PRESETS, user=Path(tmp))


def rig(test, cfg_extra=None) -> Rig:
    r = Rig(test, EVENING, cfg_extra)
    r.ctl.presets = store(test)
    r.ctl.presets.on_save = r.ctl._look_saved
    return r


# ----------------------------------------------------------------- the speed map
class SpeedMapTests(unittest.TestCase):
    def test_remembered_beside_the_favourites_never_in_a_preset_file(self):
        ps = store(self)
        before = (PRESETS / "comets.json").read_bytes()
        self.assertEqual(ps.speed("comets"), 1.0)
        ps.set_meta("comets", favorite=True)
        self.assertEqual(ps.set_speed("comets", 2.25), 2.25)
        self.assertEqual(ps.speed("comets"), 2.25)
        meta = json.loads((ps.user / C.META).read_text())
        self.assertEqual((meta["comets"]["favorite"], meta["comets"]["speed"]), (True, 2.25))
        self.assertEqual((PRESETS / "comets.json").read_bytes(), before)
        self.assertNotIn("speed", ps.get("comets"))                   # the scene itself is unchanged
        # a fresh store (a restart) reads it back
        again = C.PresetStore(PRESETS, user=ps.user)
        self.assertEqual(again.speed("comets"), 2.25)
        self.assertEqual(again.speeds(), {"comets": 2.25})
        self.assertTrue(next(p for p in again.list() if p["id"] == "comets")["favorite"])

    def test_one_x_forgets_it(self):
        ps = store(self)
        ps.set_speed("comets", 0.5)
        ps.set_speed("comets", 1)
        self.assertEqual(ps.speed("comets"), 1.0)
        self.assertNotIn("comets", json.loads((ps.user / C.META).read_text()))
        self.assertFalse(ps.has_speed("comets"))

    def test_validation(self):
        ps = store(self)
        for bad in (-0.1, 3.01, float("nan"), float("inf"), "fast", None, True, [1]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                ps.set_speed("comets", bad)
        with self.assertRaises(ValueError):
            ps.set_speed("no-such-look", 2)
        with self.assertRaises(ValueError):
            ps.set_speed("../evil", 2)
        self.assertEqual(ps.set_speed("comets", "0"), 0.0)           # 0 is a still look, allowed
        self.assertEqual(ps.set_speed("comets", 3), 3.0)

    def test_a_hand_broken_entry_reads_as_one_x(self):
        ps = store(self)
        (ps.user / C.META).write_text(json.dumps({"comets": {"speed": "NaN"}, "fireworks": {"speed": 9}}))
        self.assertEqual(ps.speed("comets"), 1.0)
        self.assertEqual(ps.speed("fireworks"), 1.0)
        self.assertEqual(ps.speeds(), {})

    def test_deleting_your_own_look_forgets_its_speed(self):
        ps = store(self)
        pid = ps.save({"name": "Mine", "layers": [{"effect": "comet"}]})
        ps.set_speed(pid, 1.75)
        ps.delete(pid)
        self.assertFalse(ps.has_speed(pid))
        # your copy of a built-in goes back to the built-in: its speed stays
        ps.save(ps.get("comets"), "comets")
        ps.set_speed("comets", 2)
        ps.delete("comets")
        self.assertEqual(ps.speed("comets"), 2.0)


# ----------------------------------------------------------------- the engine
class _Rec:
    """A scene stand-in that records the master speed each render saw."""

    def __init__(self):
        self.speeds = []

    def render(self, t, layout, master=None, audio=None):
        self.speeds.append((master or {}).get("speed"))
        return [(0.0, 0.0, 0.0)] * layout.n

    def adopt_state(self, *a, **k):
        pass


class EngineCrossfadeTests(unittest.TestCase):
    def setUp(self):
        self.e = Engine(house(), MemoryOutput())

    def test_outgoing_look_keeps_its_speed_while_it_fades(self):
        e, a, b = self.e, _Rec(), _Rec()
        e.set_scene(a, speed=2.0)
        self.assertEqual(e.master["speed"], 2.0)
        e.render(e.now())
        e.set_scene(b, fade_s=10.0, speed=0.5)
        self.assertEqual(e.master["speed"], 0.5)                     # the incoming look's own
        e.render(e.now())
        self.assertEqual(a.speeds[-1], 2.0)                          # the outgoing one keeps its own
        self.assertEqual(b.speeds[-1], 0.5)
        e._fade_start -= 11                                         # the fade is over
        e.render(e.now())
        n = len(a.speeds)
        e.render(e.now())
        self.assertEqual(len(a.speeds), n)                           # the old look is gone
        self.assertEqual(b.speeds[-1], 0.5)

    def test_without_a_speed_both_share_the_master_as_before(self):
        e, a, b = self.e, _Rec(), _Rec()
        e.master["speed"] = 1.5
        e.set_scene(a)
        e.set_scene(b, fade_s=10.0)
        e.master["speed"] = 0.75
        e.render(e.now())
        self.assertEqual((a.speeds[-1], b.speeds[-1]), (0.75, 0.75))

    def test_a_knob_change_mid_fade_moves_only_the_incoming_look(self):
        e, a, b = self.e, _Rec(), _Rec()
        e.set_scene(a, speed=1.0)
        e.set_scene(b, fade_s=10.0, speed=2.0)
        e.master["speed"] = 2.5
        e.render(e.now())
        self.assertEqual((a.speeds[-1], b.speeds[-1]), (1.0, 2.5))

    def test_motion_never_jumps_when_the_speed_changes(self):
        """The clock integrates the speed: a new speed changes the rate, not the place."""
        from goveelights.scene import Scene
        e = self.e
        sc = Scene.from_dict({"layers": [{"effect": "comet", "params": {"speed": 30}}]})
        e.set_scene(sc, speed=1.0)
        e.render(10.0)
        e.render(10.05)
        c0 = sc.layers[0].clock
        e.set_scene(sc, speed=3.0, continuous=True)
        e.render(10.10)
        self.assertAlmostEqual(sc.layers[0].clock - c0, 0.05 * 3.0, places=6)


# ----------------------------------------------------------------- the controller
class LookSpeedControllerTests(unittest.TestCase):
    def setUp(self):
        self.r = rig(self)
        self.ctl, self.e = self.r.ctl, self.r.ctl.engine

    def speed(self):
        return self.e.master["speed"]

    def test_switching_looks_brings_each_ones_own_speed(self):
        ctl = self.ctl
        ctl.play_preset("comets", fade=0)
        self.assertEqual(ctl.status()["look"], {"key": "preset:comets", "kind": "preset", "id": "comets",
                                                "speed": 1.0, "remembered": True})
        ctl.set_look_speed({"speed": 2.0})
        self.assertEqual(self.speed(), 2.0)
        self.assertEqual(ctl.presets.speed("comets"), 2.0)
        ctl.play_preset("fireworks", fade=1)
        self.assertEqual(self.speed(), 1.0)                          # the next look is not slowed or sped up
        ctl.play_preset("comets", fade=1)
        self.assertEqual(self.speed(), 2.0)
        ctl.set_look_speed({"reset": True})
        self.assertEqual((self.speed(), ctl.presets.has_speed("comets")), (1.0, False))

    def test_validation_and_nothing_playing(self):
        ctl = self.ctl
        with self.assertRaises(ValueError):
            ctl.set_look_speed({"speed": 2})                         # nothing is on
        ctl.play_preset("comets", fade=0)
        for bad in (-1, 3.5, float("nan"), float("inf"), "x", None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                ctl.set_look_speed({"speed": bad})
        self.assertEqual(self.speed(), 1.0)

    def test_the_phone_sends_numbers_not_text(self):
        ctl = self.ctl
        ctl.play_preset("comets", fade=0)
        for bad in ("2", "1.5", [2], {"v": 2}):
            with self.assertRaises(ValueError, msg=repr(bad)):
                ctl.set_look_speed({"speed": bad})
        self.assertEqual(ctl.presets.speeds(), {})
        ctl.set_look_speed({"speed": 2})                             # an int is fine
        self.assertEqual(ctl.presets.speed("comets"), 2.0)

    def test_a_look_deleted_while_it_plays_is_no_longer_remembered(self):
        ctl = self.ctl
        pid = ctl.presets.save({"name": "Mine X", "layers": [{"effect": "comet"}]})
        ctl.play_preset(pid, fade=0)
        ctl.set_look_speed({"speed": 2.0})
        self.assertTrue(ctl.status()["look"]["remembered"])
        ctl.presets.delete(pid)
        self.assertFalse(ctl.status()["look"]["remembered"])
        view = ctl.set_look_speed({"speed": 2.5})
        self.assertEqual((view["speed"], view["remembered"]), (2.5, False))
        self.assertEqual(ctl.presets.speeds(), {})

    def test_a_change_meant_for_the_last_look_never_lands_on_the_new_one(self):
        ctl = self.ctl
        ctl.play_preset("comets", fade=0)
        ctl.play_preset("fireworks", fade=0)
        ctl.set_look_speed({"speed": 2.5, "look": "preset:comets"})  # a late drag from the old look
        self.assertEqual(self.speed(), 1.0)
        self.assertEqual(ctl.presets.speed("comets"), 2.5)
        self.assertEqual(ctl.presets.speed("fireworks"), 1.0)
        # a named preset, playing or not
        ctl.set_look_speed({"id": "fireworks", "speed": 0.5})
        self.assertEqual(self.speed(), 0.5)

    def test_old_master_endpoint_sets_this_looks_speed_and_never_the_config(self):
        ctl = self.ctl
        ctl.play_preset("comets", fade=0)
        ctl.set_master({"speed": 1.5, "hue": 0.1})
        self.assertEqual((self.speed(), ctl.presets.speed("comets")), (1.5, 1.5))
        self.assertEqual(ctl.cfg.data["master"].get("speed", 1.0), 1.0)
        ctl.set_master({"speed": 9})                                 # clamped, as before
        self.assertEqual(self.speed(), 3.0)

    def test_playlist_plays_each_look_at_its_own_speed(self):
        ctl = self.ctl
        ctl.presets.set_speed("comets", 2.0)
        ctl.presets.set_speed("fireworks", 0.5)
        ctl.cfg.data["playlists"] = {"Mix": {"items": [{"preset": "comets", "minutes": 1},
                                                       {"preset": "fireworks", "minutes": 1},
                                                       {"preset": "candy-cane", "minutes": 1}], "fade": 2}}
        ctl.play_playlist("Mix")
        self.assertEqual(self.speed(), 2.0)
        self.assertEqual(ctl.status()["look"]["id"], "comets")
        got = []
        for _ in range(3):
            self.r.tick(61, schedule=False)
            got.append((ctl.look["id"], self.speed()))
        self.assertEqual(got, [("fireworks", 0.5), ("candy-cane", 1.0), ("comets", 2.0)])
        # the knob on a playlist changes the look playing now
        ctl.set_look_speed({"speed": 1.25})
        self.assertEqual(ctl.presets.speed("comets"), 1.25)

    def test_evolve_variations_play_at_the_base_looks_speed(self):
        ctl = self.ctl
        ctl.presets.set_speed("comets", 1.75)
        ctl.play_evolve("comets", minutes=0.25)
        self.assertEqual(self.speed(), 1.75)
        self.r.tick(16, schedule=False)
        self.assertGreaterEqual(ctl.evolve["step"], 1)
        self.assertEqual((ctl.look["id"], self.speed()), ("comets", 1.75))
        ctl.set_look_speed({"speed": 0.5})                           # saved to the base look
        self.assertEqual(ctl.presets.speed("comets"), 0.5)

    def test_show_cues_play_at_their_own_speed_and_then_back(self):
        ctl = self.ctl
        ctl.presets.set_speed("comets", 2.0)
        ctl.presets.set_speed("candy-cane", 0.5)
        ctl.cfg.data["shows"] = {"Mine": {"end": "resume", "cues": [
            {"preset": "candy-cane", "seconds": 5, "fade": 1},
            {"preset": "fireworks", "seconds": 5, "fade": 1}]}}
        ctl.play_preset("comets", fade=0)
        ctl.set_live(True)
        self.assertTrue(ctl.play_show("Mine"))
        self.assertEqual((ctl.look["id"], self.speed()), ("candy-cane", 0.5))
        self.r.tick(6, schedule=False)
        self.assertEqual((ctl.look["id"], self.speed()), ("fireworks", 1.0))
        self.r.tick(6, schedule=False)
        self.assertIsNone(ctl.interrupt)
        self.assertEqual((ctl.look["id"], self.speed()), ("comets", 2.0))   # back at its own speed

    def test_takeovers_play_at_one_x_and_put_the_look_back_at_its_speed(self):
        ctl = self.ctl
        ctl.presets.set_speed("comets", 2.0)
        ctl.play_preset("comets", fade=0)
        ctl.set_live(True)
        self.assertTrue(ctl.start_interrupt(shows.countdown_scene(self.r.clock.t + 10, 10, 10), 10, "Countdown"))
        self.assertEqual(ctl.status()["look"]["kind"], "other")
        self.assertEqual(self.speed(), 1.0)
        ctl.set_look_speed({"speed": 2.5})                           # only for the takeover, not remembered
        self.assertEqual(self.speed(), 2.5)
        self.assertFalse(ctl.status()["look"]["remembered"])
        ctl.presets.set_speed("comets", 1.5)                         # changed elsewhere meanwhile
        ctl.end_interrupt()
        self.assertEqual((ctl.look["id"], self.speed()), ("comets", 1.5))

    def test_a_visitor_pick_plays_at_that_looks_speed(self):
        ctl = self.ctl
        ctl.presets.set_speed("fireworks", 0.5)
        ctl.play_preset("comets", fade=0)
        ctl.set_live(True)
        ctl.cfg.data["visitor"] = {**(ctl.cfg.data.get("visitor") or {}), "enabled": True, "presets": ["fireworks"]}
        ctl.vqueue.append({"id": "fireworks", "client": "a", "expires": self.r.clock.t + 999})
        ctl._visitor_tick()
        self.assertEqual((ctl.look["id"], self.speed()), ("fireworks", 0.5))
        ctl.end_interrupt()
        self.assertEqual((ctl.look["id"], self.speed()), ("comets", 1.0))

    def test_the_camera_pattern_runs_at_one_x_and_puts_the_look_back(self):
        ctl = self.ctl
        ctl.presets.set_speed("comets", 2.0)
        ctl.play_preset("comets", fade=0)
        ctl.map_start()
        self.assertEqual(self.speed(), 1.0)
        ctl.map_stop()
        self.assertEqual((ctl.look["id"], self.speed()), ("comets", 2.0))

    def test_stop_and_status(self):
        ctl = self.ctl
        ctl.play_preset("comets", fade=0)
        ctl.stop()
        self.assertIsNone(ctl.status()["look"])

    def test_a_draft_starts_at_one_x_keeps_its_speed_while_edited_and_carries_it_on_save(self):
        ctl = self.ctl
        ctl.presets.set_speed("comets", 2.0)
        ctl.play_preset("comets", fade=0)
        d = {"name": "New scene", "brightness": 1, "layers": [{"effect": "comet", "params": {"speed": 40}}]}
        ctl.play_scene(d, {"kind": "scene", "name": "New scene", "id": None}, continuous=True)   # Create: New scene
        self.assertEqual(ctl.status()["look"]["kind"], "draft")
        self.assertEqual(self.speed(), 1.0)                          # not the look before it
        ctl.set_look_speed({"speed": 1.5})
        self.assertEqual(ctl.presets.speeds(), {"comets": 2.0})      # nothing remembered for a draft
        d2 = {**d, "layers": [{"effect": "comet", "params": {"speed": 45}}]}
        ctl.play_scene(d2, {"kind": "scene", "name": "New scene", "id": None}, continuous=True)  # an edit
        self.assertEqual(self.speed(), 1.5)
        pid = ctl.presets.save({**d2, "name": "My comet"})           # Save as new
        self.assertEqual(ctl.presets.speed(pid), 1.5)
        ctl.play_scene(d2, {"kind": "scene", "name": "My comet", "id": pid}, continuous=True)   # the editor's next push
        self.assertEqual(ctl.status()["look"], {"key": f"preset:{pid}", "kind": "preset", "id": pid,
                                                "speed": 1.5, "remembered": True})
        # a fresh (not continuous) scene play is a new draft
        ctl.play_scene(d, {"kind": "scene", "name": "Other"})
        self.assertEqual(self.speed(), 1.0)

    def test_saving_something_else_carries_nothing(self):
        ctl = self.ctl
        d = {"name": "Draft", "layers": [{"effect": "comet"}]}
        ctl.play_scene(d, {"kind": "scene", "name": "Draft"})
        ctl.set_look_speed({"speed": 2.0})
        pid = ctl.presets.save({"name": "Words", "layers": [{"effect": "twinkle"}]})
        self.assertFalse(ctl.presets.has_speed(pid))
        self.assertEqual(ctl.look["key"], "draft")

    def test_editing_a_saved_look_in_create_uses_and_sets_that_looks_speed(self):
        ctl = self.ctl
        ctl.presets.set_speed("comets", 0.75)
        d = ctl.presets.get("comets")
        ctl.play_scene(d, {"kind": "scene", "name": d["name"], "id": "comets"}, continuous=True)
        self.assertEqual(self.speed(), 0.75)
        ctl.set_look_speed({"speed": 1.25})
        self.assertEqual(ctl.presets.speed("comets"), 1.25)

    def test_the_schedule_starts_its_look_at_that_looks_speed(self):
        ctl = self.ctl
        ctl.presets.set_speed("warm-white", 0.25)
        ctl.run_program({"preset": "warm-white"})
        self.assertEqual((ctl.look["id"], self.speed()), ("warm-white", 0.25))
        ctl.presets.set_speed("comets", 2.0)
        ctl.run_program({"evolve": "comets", "minutes": 1})
        self.assertEqual((ctl.look["id"], self.speed()), ("comets", 2.0))

    def test_a_rebuilt_engine_keeps_the_looks_speed(self):
        ctl = self.ctl
        ctl.presets.set_speed("comets", 2.0)
        ctl.play_preset("comets", fade=0)
        ctl.build_engine()
        self.assertEqual(ctl.engine.master["speed"], 2.0)


class MigrationTests(unittest.TestCase):
    def test_the_old_app_wide_speed_goes_back_to_one_x(self):
        r = rig(self, {"master": {"speed": 2.5, "hue": 0.2}})
        self.assertEqual(r.ctl.engine.master["speed"], 1.0)
        self.assertEqual(r.ctl.engine.master["hue"], 0.2)           # the rest of the master stays
        saved = json.loads(Path(r.tmp, "cfg.json").read_text())["master"]
        self.assertEqual((saved["speed"], saved["hue"]), (1.0, 0.2))
        self.assertEqual(r.ctl.presets.speeds(), {})                 # not copied to every look
        r.ctl.play_preset("comets", fade=0)
        self.assertEqual(r.ctl.engine.master["speed"], 1.0)


class LookSpeedEndpointTests(unittest.TestCase):
    def setUp(self):
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        self.r = rig(self)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        srv = Server(("127.0.0.1", 0), make_handler(self.r.ctl, lambda: None, Auth(Path(tmp) / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.base = f"http://127.0.0.1:{srv.server_address[1]}/api/"

    def post(self, path, body):
        req = urllib.request.Request(self.base + path, json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "X-Requested-With": "lights"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_set_reset_and_validate(self):
        self.r.ctl.play_preset("comets", fade=0)
        code, j = self.post("look/speed", {"speed": 2})
        self.assertEqual((code, j["look"]["speed"], j["look"]["id"]), (200, 2.0, "comets"))
        with urllib.request.urlopen(self.base + "status", timeout=5) as r:
            self.assertEqual(json.load(r)["look"]["speed"], 2.0)
        for bad in (-1, 4, "fast", "2", None):
            code, j = self.post("look/speed", {"speed": bad})
            self.assertEqual(code, 400, bad)
            self.assertIn("speed", j["error"])
        # JSON has no NaN, but Python's parser accepts it: still refused
        req = urllib.request.Request(self.base + "look/speed", b'{"speed": NaN}', method="POST",
                                     headers={"Content-Type": "application/json", "X-Requested-With": "lights"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(cm.exception.code, 400)
        code, j = self.post("look/speed", {"reset": True})
        self.assertEqual((code, j["look"]["speed"]), (200, 1.0))
        self.assertFalse(math.isnan(self.r.ctl.engine.master["speed"]))


if __name__ == "__main__":
    unittest.main()
