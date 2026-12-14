"""Play -> Colours (the colours sheet) and Shows -> Late-night dimming, server side.

The owner, Dec 2026: "make the night time dimming a slider instead of hard code, and give me
the ability to edit individual colors in your effects ... A few effects are really good but
would look better with a color tweak."

- GET /api/preset/colours: the look, whether it is a built-in, whether you have your own version.
- POST colours/try: the edited look on the house while it shows that preset (no restart, the
  label and schedule untouched); refused quietly (live: false) while it shows anything else.
- Save as my version / Put the original back go through preset/save and preset/delete with the
  same id: the built-in file on disk never changes.
- POST dim/try: the house at a level for a few seconds, then exactly as before, by itself.
- schedule.dim_factor: fade_min 0 means at once."""
import hashlib
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_integration import Rig  # noqa: E402

from goveelights import controller as C  # noqa: E402
from goveelights import schedule as sched  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PID = "warm-white"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


class ColoursRig(unittest.TestCase):
    def make(self):
        r = Rig(self, datetime(2026, 12, 14, 19, 0).astimezone(), {"schedule": {"enabled": False}})
        user = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, user, True)
        r.ctl.presets = C.PresetStore(ROOT / "presets", user=user)
        from goveelights.app_server import make_handler
        H = make_handler(r.ctl, lambda: None, None)
        self.h = object.__new__(H)
        return r

    def frame(self, r):
        r.ctl.engine.tick()
        return list(r.ctl.engine.last_colors)


class ColoursTry(ColoursRig):
    def test_try_changes_the_house_only_while_it_shows_that_look(self):
        r = self.make()
        ctl = r.ctl
        ctl.play_preset(PID, fade=0)
        ctl.set_live(True)
        before = self.frame(r)
        sc = ctl.presets.get(PID)
        edited = json.loads(json.dumps(sc))
        L = edited["layers"][0]
        L.setdefault("params", {})["color"] = "#00d8ff"
        self.assertTrue(self.h._api("colours/try", {"scene": edited, "id": PID})["live"])
        self.assertEqual(ctl.playing["kind"], "preset")          # still reads as that preset
        self.assertEqual(ctl.playing["id"], PID)
        self.assertIsNone(ctl.override_until)                    # the schedule is not paused
        after = self.frame(r)
        self.assertNotEqual(before, after)
        # the original back: exactly the frames from before
        self.assertTrue(self.h._api("colours/try", {"scene": sc, "id": PID})["live"])
        self.assertEqual(self.frame(r), before)
        # another look on the house: nothing changes
        ctl.play_preset("candy-cane", fade=0)
        other = self.frame(r)
        self.assertFalse(self.h._api("colours/try", {"scene": edited, "id": PID})["live"])
        self.assertEqual(ctl.playing["id"], "candy-cane")
        self.assertEqual(self.frame(r), other)
        self.assertFalse(self.h._api("colours/try", {"scene": edited, "id": ""})["live"])
        with self.assertRaises(ValueError):                      # a broken scene never reaches the house
            self.h._api("colours/try", {"scene": {"layers": [{"effect": "nope"}]}, "id": "candy-cane"})

    def edited(self, pid, colour="#00d8ff"):
        d = json.loads(json.dumps(self.r.ctl.presets.get(pid)))
        d["layers"][0].setdefault("params", {})["color"] = colour
        return d

    def test_inside_a_playlist(self):
        # in season the house mostly runs playlists: a colour change reaches the house while the
        # playlist is on that look, the playlist carries on, and the next item plays as usual
        r = self.r = self.make()
        ctl = r.ctl
        ctl.cfg.data.setdefault("playlists", {})["Evening"] = {
            "items": [{"preset": PID, "minutes": 5}, {"preset": "candy-cane", "minutes": 5}], "fade": 0}
        ctl.play_playlist("Evening")
        ctl.set_live(True)
        self.assertEqual((ctl.playing["kind"], ctl.playing["item"]), ("playlist", PID))
        before = self.frame(r)
        self.assertTrue(self.h._api("colours/try", {"scene": self.edited(PID), "id": PID})["live"])
        self.assertNotEqual(self.frame(r), before)
        self.assertEqual((ctl.playing["kind"], ctl.playing["name"], ctl.playing["item"]), ("playlist", "Evening", PID))
        self.assertIsNotNone(ctl.playlist)                       # the playlist goes on
        self.assertTrue(self.h._api("colours/try", {"scene": ctl.presets.get(PID), "id": PID})["live"])
        self.assertEqual(self.frame(r), before)                  # Cancel: exactly as before
        # a look in the playlist that is not on right now: nothing changes
        self.assertFalse(self.h._api("colours/try", {"scene": self.edited("candy-cane"), "id": "candy-cane"})["live"])
        with ctl.lock:
            ctl._advance()
        self.assertEqual(ctl.playing["item"], "candy-cane")
        self.assertFalse(self.h._api("colours/try", {"scene": self.edited(PID), "id": PID})["live"])

    def test_while_evolving(self):
        # an evolving look: the change shows now, and the next variations grow from it
        r = self.r = self.make()
        ctl = r.ctl
        ctl.play_evolve(PID, fade=0)
        ctl.set_live(True)
        before = self.frame(r)
        ed = self.edited(PID)
        self.assertTrue(self.h._api("colours/try", {"scene": ed, "id": PID})["live"])
        self.assertNotEqual(self.frame(r), before)
        self.assertEqual(ctl.playing, {"kind": "evolve", "id": PID, "name": ed.get("name", PID)})
        self.assertEqual(ctl.evolve["base"]["layers"][0]["params"]["color"], "#00d8ff")
        sc = ctl.presets.get(PID)
        self.assertTrue(self.h._api("colours/try", {"scene": sc, "id": PID})["live"])
        self.assertEqual(ctl.evolve["base"], sc)                 # Cancel: the variations grow from the original
        self.assertFalse(self.h._api("colours/try", {"scene": self.edited("candy-cane"), "id": "candy-cane"})["live"])

    def test_not_during_a_show_or_celebration(self):
        r = self.r = self.make()
        ctl = r.ctl
        ctl.play_preset(PID, fade=0)
        ctl.interrupt = {"label": "celebration"}
        self.assertFalse(self.h._api("colours/try", {"scene": self.edited(PID), "id": PID})["live"])


class SaveAsMyVersion(ColoursRig):
    def test_override_and_restore_round_trip(self):
        r = self.make()
        st = r.ctl.presets
        builtin = ROOT / "presets" / f"{PID}.json"
        disk = sha(builtin)
        info = st.get(PID)
        self.assertTrue(st.builtin(PID))
        self.assertFalse(st.own_copy(PID))
        mine = json.loads(json.dumps(info))
        mine["layers"][0].setdefault("params", {})["color"] = "#ff4a00"
        self.assertEqual(self.h._api("preset/save", {"scene": mine, "id": PID})["id"], PID)
        self.assertTrue(st.own_copy(PID))
        self.assertEqual(st.get(PID)["layers"][0]["params"]["color"], "#ff4a00")
        row = next(p for p in st.list() if p["id"] == PID)
        self.assertTrue(row["own_copy"])
        self.assertTrue(row["builtin"])                          # still a built-in underneath
        self.assertFalse(next(p for p in st.list() if p["id"] == "candy-cane")["own_copy"])
        self.assertEqual(sha(builtin), disk)                     # the built-in file is untouched
        # Put the original back
        self.h._api("preset/delete", {"id": PID})
        self.assertFalse(st.own_copy(PID))
        self.assertEqual(st.get(PID), info)
        self.assertFalse(next(p for p in st.list() if p["id"] == PID)["own_copy"])
        self.assertEqual(sha(builtin), disk)
        with self.assertRaises(ValueError):                      # a built-in itself can't be deleted
            st.delete(PID)

    def test_own_look_has_no_original(self):
        r = self.make()
        st = r.ctl.presets
        pid = st.save({"name": "Porch gold", "layers": [{"effect": "solid", "params": {"color": "#ffb000"}}]})
        self.assertFalse(st.builtin(pid))
        self.assertFalse(st.own_copy(pid))
        row = next(p for p in st.list() if p["id"] == pid)
        self.assertFalse(row["own_copy"])
        self.assertFalse(row["builtin"])
        self.assertTrue(next(p for p in st.list() if p["id"] == "candy-cane")["builtin"])

    def test_get_endpoint(self):
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        r = self.make()
        srv = Server(("127.0.0.1", 0), make_handler(r.ctl, lambda: None, Auth(Path(r.tmp) / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{srv.server_address[1]}/api/"

        def get(p):
            with urllib.request.urlopen(base + p, timeout=10) as f:
                return json.loads(f.read())
        j = get(f"preset/colours?id={PID}")
        self.assertEqual((j["id"], j["builtin"], j["own_copy"]), (PID, True, False))
        self.assertEqual(j["scene"], r.ctl.presets.get(PID))
        r.ctl.presets.save(j["scene"], PID)
        self.assertTrue(get(f"preset/colours?id={PID}")["own_copy"])
        with self.assertRaises(urllib.error.HTTPError):
            get("preset/colours?id=../govee_config")


class DimTry(ColoursRig):
    def test_try_then_back_exactly(self):
        r = self.make()
        ctl = r.ctl
        ctl.play_preset(PID, fade=0)
        ctl.set_live(True)
        ctl.engine.dim = 0.8                                     # say the schedule has it at 80%
        before = self.frame(r)
        res = self.h._api("dim/try", {"level": 0.25, "seconds": 0.3})
        self.assertEqual(res["dim_try"]["level"], 0.25)
        self.assertEqual(res["dim_try"]["left"], 1.0)            # at least a second
        tried = self.frame(r)
        self.assertLess(max(max(c) for c in tried), max(max(c) for c in before))
        self.assertAlmostEqual(max(max(c) for c in tried) / max(max(c) for c in before), 0.25 / 0.8, places=3)
        self.assertEqual(ctl.status()["dim_try"]["level"], 0.25)
        self.assertEqual(ctl.engine.dim, 0.8)                    # the schedule's own dim is left alone
        ctl.engine.dim_try = (0.25, ctl.engine.dim_clock() - 0.01)     # the time is up (the page may be gone)
        self.assertEqual(self.frame(r), before)
        self.assertIsNone(ctl.engine.dim_try)
        self.assertIsNone(ctl.status()["dim_try"])
        # Stop: at once
        self.h._api("dim/try", {"level": 0.5})
        self.assertIsNotNone(ctl.status()["dim_try"])
        self.h._api("dim/try", {"level": None})
        self.assertEqual(self.frame(r), before)
        # out of range values are clamped, bad ones refused
        self.assertEqual(self.h._api("dim/try", {"level": 0, "seconds": 999})["dim_try"],
                         {"level": 0.05, "left": ctl.TRY_DIM_MAX_S})
        with self.assertRaises(ValueError):
            self.h._api("dim/try", {"level": "nan"})
        self.h._api("dim/try", {"level": None})

    def test_schedule_keeps_level_and_fade(self):
        r = self.make()
        self.h._api("schedule", {"schedule": {"dim": {"enabled": True, "from": "22:00", "level": 0.4, "fade_min": 0}}})
        self.assertEqual(r.ctl.cfg.data["schedule"]["dim"]["fade_min"], 0)
        self.h._api("schedule", {"schedule": {"dim": {"enabled": True, "from": "22:00", "level": 0.4, "fade_min": 90}}})
        self.assertEqual(r.ctl.cfg.data["schedule"]["dim"], {"enabled": True, "from": "22:00", "level": 0.4, "fade_min": 90})


class DimTryRace(ColoursRig):
    """The render thread reads Engine.dim_try while the web thread may set or clear it."""
    def test_stop_between_reads_does_not_break_a_frame(self):
        r = self.make()
        e = r.ctl.engine
        r.ctl.play_preset(PID, fade=0)
        r.ctl.set_live(True)
        e.dim_try = (0.3, 100.0)

        def clock():                                             # Stop lands mid-tick
            e.dim_try = None
            return 0.0
        e.dim_clock = clock
        e.tick()                                                 # no TypeError
        self.assertIsNone(e.dim_try)

    def test_a_fresh_try_is_not_wiped_by_the_old_one_running_out(self):
        r = self.make()
        e = r.ctl.engine
        r.ctl.play_preset(PID, fade=0)
        r.ctl.set_live(True)
        e.dim_try = (0.3, 1.0)                                   # ran out
        fresh = (0.5, 1000.0)

        def clock():                                             # a new try arrives mid-tick
            e.dim_try = fresh
            return 50.0
        e.dim_clock = clock
        e.tick()
        self.assertIs(e.dim_try, fresh)


class FadeAtOnce(unittest.TestCase):
    def test_fade_min_zero(self):
        def at(h, m=0):
            return datetime(2026, 11, 27, h, m).astimezone()
        sch = {"dim": {"enabled": True, "from": "22:00", "level": 0.4, "fade_min": 0}}
        self.assertEqual(sched.dim_factor(at(21, 59), sch), 1.0)
        self.assertAlmostEqual(sched.dim_factor(at(22, 0), sch), 0.4)
        self.assertAlmostEqual(sched.dim_factor(at(23, 30), sch), 0.4)
        sch["dim"]["fade_min"] = 120
        self.assertAlmostEqual(sched.dim_factor(at(23, 0), sch), 0.7)


if __name__ == "__main__":
    unittest.main()
