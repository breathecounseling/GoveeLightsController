"""Time in a scene (scene.py): a layer's life envelope {start_s, fade_in_s, hold_s,
fade_out_s, after}, the scene's length_s (the timeline loops), opacity that moves by itself
(mod "_opacity", any source), and the format staying additive: every built-in preset and a
corpus of looks made in Create serialise exactly as before when no new key is used.

Also the show side of choreography (engine.py, controller.py): a cue that plays only on one
part of the house while the rest keeps the look that was on, and starting a show from any
cue."""
import hashlib
import json
import math
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_rack import house  # noqa: E402

from goveelights import effects_ext  # noqa: E402,F401
from goveelights.engine import Engine, OnlyOn  # noqa: E402
from goveelights.output import Output  # noqa: E402
from goveelights.scene import Scene, life_level  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
WHITE = {"effect": "solid", "params": {"color": "#ffffff"}}

# to_dict(from_dict(file)) of every preset, as the code before time was added wrote it
# (sha256 of json.dumps, first 16 hex). Presets added later are only checked for a stable
# round trip.
ROUNDTRIP = json.loads((Path(__file__).parent / "scene_roundtrip_golden.json").read_text())

# looks as Create writes them (blankLayer / addLayerKind / quick changes / Surprise me), plus
# hand-edited oddities that load today: they must keep loading and keep their bytes
CORPUS = [
    {"name": "New scene", "brightness": 1, "layers": [
        {"effect": "gradient", "params": {}, "blend": "normal", "opacity": 1, "target": "all", "enabled": True,
         "mod": {}, "fx": [], "palette": ""}]},
    {"name": "Warm + glints", "brightness": 0.8, "layers": [
        {"effect": "solid", "params": {"color": "#ffb060"}, "blend": "normal", "opacity": 1, "target": "all",
         "enabled": True, "mod": {}, "fx": [], "palette": "Warm white"},
        {"effect": "glitter", "params": {"level": 0}, "blend": "add", "opacity": 1, "target": "all",
         "enabled": True, "mod": {}, "fx": [], "palette": "Gold"}]},
    {"name": "Broncos, own Peak", "brightness": 1.0, "tags": ["Game day"], "favorite": True, "layers": [
        {"effect": "gradient", "params": {"colors": ["#fb4f14", "#1f4fb0"]}, "blend": "normal", "opacity": 1,
         "target": "all", "enabled": True},
        {"effect": "twinkle", "params": {"colors": ["#fb4f14"], "seed": 4821}, "blend": "normal",
         "opacity": 0.85, "target": ["Peak"], "enabled": False,
         "mod": {"density": {"shape": "sine", "rate": 0.12, "depth": 0.4, "sync": False, "beats": 4, "phase": 0}},
         "fx": [{"type": "glow", "params": {"amount": 0.5}, "mod": {}, "enabled": True}]}]},
    {"name": "Party", "layers": [
        {"effect": "rainbow", "mod": {"speed": {"source": "bass", "depth": 0.6, "idle": True}}},
        {"effect": "comet", "blend": "lighten", "opacity": 0.5, "target": "Eaves",
         "mod": {"tail": {"shape": "step", "sync": True, "beats": 2, "depth": -0.5}}}]},
    {"name": "Hand edited", "brightness": 0.35, "layers": [
        {"effect": "solid", "params": {"color": "#00ff00", "bogus": 3}, "opacity": 0, "extra_key": "ignored"},
        {"effect": "chase", "params": {"speed": "12"}, "target": "", "enabled": 1}]},
]
CORPUS_GOLDEN = "2674eb5c55db3c8d"


def dump(d):
    return json.dumps(Scene.from_dict(d).to_dict(), ensure_ascii=False)


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()[:16]


class FormatIsAdditive(unittest.TestCase):
    def test_every_preset_round_trips_byte_identical(self):
        files = sorted((ROOT / "presets").glob("*.json"))
        self.assertGreater(len(files), 100)
        for f in files:
            d = json.loads(f.read_text(encoding="utf-8-sig"))
            once = dump(d)
            self.assertEqual(dump(json.loads(once)), once, f.name)          # stable
            if f.name in ROUNDTRIP:
                self.assertEqual(sha(once), ROUNDTRIP[f.name], f"{f.name} serialises differently than before")
            out = json.loads(once)
            self.assertNotIn("length_s", out, f.name)
            self.assertFalse(any("life" in L for L in out["layers"]), f.name)

    def test_looks_made_in_create_round_trip_byte_identical(self):
        outs = [dump(d) for d in CORPUS]
        for o in outs:
            self.assertEqual(dump(json.loads(o)), o)
        self.assertEqual(sha("\n".join(outs)), CORPUS_GOLDEN, outs)

    def test_new_keys_survive_and_old_scenes_have_none(self):
        d = {"name": "x", "length_s": 30, "layers": [
            {**WHITE, "life": {"start_s": 2, "fade_in_s": 10}, "mod": {"_opacity": {"source": "beat"}}}]}
        out = Scene.from_dict(d).to_dict()
        self.assertEqual(out["length_s"], 30.0)
        self.assertEqual(out["layers"][0]["life"], {"start_s": 2, "fade_in_s": 10})
        self.assertEqual(out["layers"][0]["mod"], {"_opacity": {"source": "beat"}})
        self.assertEqual(Scene.from_dict(json.loads(json.dumps(out))).to_dict(), out)

    def test_frames_without_time_are_unchanged(self):
        # a scene with no life anywhere renders exactly what an identical scene renders,
        # whatever moment it started at (no timeline is involved)
        L = house()
        d = {"layers": [{"effect": "comet"}, {"effect": "twinkle", "blend": "add", "opacity": 0.6}]}
        a, b = Scene.from_dict(d), Scene.from_dict(d)
        self.assertFalse(a._timed)
        for k in range(20):
            self.assertEqual(a.render(5 + k * 0.05, L), b.render(5 + k * 0.05, L))


class Envelope(unittest.TestCase):
    def test_level_shape(self):
        life = {"start_s": 0, "fade_in_s": 4, "hold_s": 6, "fade_out_s": 2}
        self.assertEqual(life_level(life, -0.01), 0.0)
        self.assertAlmostEqual(life_level(life, 1), 0.25)
        self.assertEqual(life_level(life, 4), 1.0)
        self.assertEqual(life_level(life, 9.9), 1.0)
        self.assertAlmostEqual(life_level(life, 11), 0.5)
        self.assertEqual(life_level(life, 12.01), 0.0)
        self.assertEqual(life_level({"fade_in_s": 3}, 1e6), 1.0)      # no hold: for good
        self.assertEqual(life_level({}, 0), 1.0)                      # no fade: straight on
        self.assertEqual(life_level({"hold_s": 0, "fade_out_s": 0}, 0.001), 0.0)

    def test_black_before_start_full_by_start_plus_fade(self):
        L = house()
        sc = Scene.from_dict({"layers": [{**WHITE, "life": {"start_s": 5, "fade_in_s": 10}}]})
        t0 = 100.0
        for k in range(0, 300):                         # 15 s at 20 fps, then a check each frame
            t = t0 + k * 0.05
            cols = sc.render(t, L)
            tau = t - t0
            if tau < 5 - 1e-9:
                self.assertEqual(max(max(c) for c in cols), 0.0, tau)
            elif tau >= 15:
                self.assertEqual(min(min(c) for c in cols), 1.0, tau)
            else:
                self.assertAlmostEqual(cols[0][0], (tau - 5) / 10, places=6)

    def test_peak_fades_in_over_ten_seconds_over_a_base(self):
        L = house()
        sc = Scene.from_dict({"layers": [{"effect": "solid", "params": {"color": "#ff0000"}},
                                         {"effect": "solid", "params": {"color": "#0000ff"}, "target": "Peak",
                                          "life": {"fade_in_s": 10}}]})
        peak = L.layer_indices("Peak")
        eave = [i for i in range(L.n) if i not in set(peak)][0]
        c0 = sc.render(0.0, L)
        self.assertEqual(c0[peak[0]], (1.0, 0.0, 0.0))
        c5 = sc.render(5.0, L)
        self.assertAlmostEqual(c5[peak[0]][2], 0.5)
        self.assertAlmostEqual(c5[peak[0]][0], 0.5)
        c10 = sc.render(10.0, L)
        self.assertEqual(c10[peak[0]], (0.0, 0.0, 1.0))
        self.assertEqual(c10[eave], (1.0, 0.0, 0.0))

    def test_length_loops_the_timeline(self):
        L = house()
        sc = Scene.from_dict({"length_s": 8, "layers": [{**WHITE, "life": {"start_s": 2, "hold_s": 2}}]})
        on = [sc.render(k * 0.5, L)[0][0] for k in range(0, 40)]      # 20 s
        want = [1.0 if 2 <= (k * 0.5) % 8 < 4 else 0.0 for k in range(0, 40)]
        self.assertEqual(on, want)
        self.assertAlmostEqual(sc.timeline_t(), (39 * 0.5) % 8)

    def test_after_another_layer_arrives(self):
        L = house()
        sc = Scene.from_dict({"layers": [
            {"effect": "solid", "params": {"color": "#0000ff"}, "life": {"start_s": 3, "fade_in_s": 2}},
            {"effect": "solid", "params": {"color": "#ff0000"}, "blend": "add", "target": "Porch",
             "life": {"after": 0, "start_s": 1}},
            {"effect": "path", "params": {"travel_s": 4, "again": False, "colors": ["#000000"], "arrive": "nothing"}, "blend": "add",
             "life": {"start_s": 1}},
            {"effect": "solid", "params": {"color": "#00ff00"}, "blend": "add", "life": {"after": 2}}]})
        self.assertEqual(sc._starts, [3.0, 6.0, 1.0, 5.0])
        porch = L.layer_indices("Porch")[0]
        self.assertEqual(sc.render(0.0, L)[porch], (0.0, 0.0, 0.0))
        self.assertEqual(sc.render(4.99, L)[porch][1], 0.0)            # green waits for the path (5 s)
        self.assertEqual(sc.render(5.5, L)[porch][1], 1.0)
        self.assertEqual(sc.render(5.9, L)[porch], (0.0, 1.0, 1.0))     # red: 1 s after blue is in (6 s)
        self.assertEqual(sc.render(6.1, L)[porch], (1.0, 1.0, 1.0))

    def test_after_refuses_loops_and_missing_layers(self):
        for life in ({"after": 0}, {"after": 5}):
            with self.assertRaises(ValueError):
                Scene.from_dict({"layers": [{**WHITE, "life": life}]})
        with self.assertRaises(ValueError) as cm:
            Scene.from_dict({"layers": [{**WHITE, "life": {"after": 1}}, {**WHITE, "life": {"after": 0}}]})
        self.assertIn("waits for", str(cm.exception))

    def test_live_edit_keeps_the_timeline_and_from_start_restarts_it(self):
        L = house()
        d = {"layers": [{**WHITE, "life": {"start_s": 5}}]}
        a = Scene.from_dict(d)
        for k in range(10):
            a.render(10 + k * 0.7, L)
        b = Scene.from_dict(d)
        b.adopt_state(a)
        self.assertEqual(b.render(16.4, L)[0][0], 1.0)                  # 6.4 s in: on
        c = Scene.from_dict(d)
        c.from_start = True
        c.adopt_state(a)
        self.assertEqual(c.render(16.4, L)[0][0], 0.0)                  # starts again: dark
        self.assertEqual(c.timeline_t(), 0.0)

    def test_dark_layers_cost_nothing_and_keep_time(self):
        L = house()
        sc = Scene.from_dict({"layers": [{"effect": "comet", "params": {"speed": 20},
                                          "life": {"start_s": 2}}]})
        ref = Scene.from_dict({"layers": [{"effect": "comet", "params": {"speed": 20}}]})
        for k in range(60):
            t = k * 0.05
            a, b = sc.render(t, L), ref.render(t, L)
            if t >= 2:
                self.assertEqual(a, b, t)                               # same place as if always on


class OpacityMoves(unittest.TestCase):
    def test_lfo_on_opacity(self):
        L = house()
        sc = Scene.from_dict({"layers": [{**WHITE, "opacity": 0.5,
                                          "mod": {"_opacity": {"shape": "sine", "rate": 0.25, "depth": 1}}}]})
        vals = [sc.render(k * 0.25, L)[0][0] for k in range(17)]
        self.assertAlmostEqual(vals[0], 0.5)
        self.assertAlmostEqual(vals[4], 1.0)                             # a quarter cycle: up
        self.assertAlmostEqual(vals[12], 0.0)                            # three quarters: down
        self.assertAlmostEqual(min(vals), 0.0)

    def test_every_music_source_drives_opacity(self):
        from goveelights import audio
        from goveelights.modulation import SOURCES
        L = house()
        for src in SOURCES:
            if src == "lfo":
                continue
            sc = Scene.from_dict({"layers": [{**WHITE, "opacity": 0,
                                              "mod": {"_opacity": {"source": src, "depth": 1, "decay": 0.3}}}]})
            seen = set()
            for k in range(320):
                t = k * 0.1
                seen.add(round(sc.render(t, L, audio=audio.synthetic(t))[0][0], 2))
            self.assertGreater(len(seen), 3, src)                       # it moves
            self.assertTrue(all(0 <= v <= 1 for v in seen), src)

    def test_without_music_it_stays_at_the_slider(self):
        L = house()
        sc = Scene.from_dict({"layers": [{**WHITE, "opacity": 0.3, "mod": {"_opacity": {"source": "beat"}}}]})
        self.assertAlmostEqual(sc.render(1.0, L)[0][0], 0.3)

    def test_opacity_mod_does_not_reseed_the_others(self):
        L = house()
        mod = {"density": {"shape": "random", "rate": 0.5, "depth": 0.8}}
        a = Scene.from_dict({"layers": [{"effect": "twinkle", "mod": mod}]})
        b = Scene.from_dict({"layers": [{"effect": "twinkle", "mod": {"_opacity": {"shape": "sine", "rate": 0.1,
                                                                                     "depth": 0}, **mod}}]})
        for k in range(30):
            self.assertEqual(a.render(k * 0.1, L), b.render(k * 0.1, L))


class Bench(unittest.TestCase):
    def test_envelopes_cost_within_five_percent(self):
        """A six-layer look with a life on every layer (all holding: the usual state) renders
        within +5% of the same look without (min of interleaved runs, so a busy machine
        doesn't decide it)."""
        L = house()
        base = [{"effect": e, "blend": "normal" if i == 0 else "lighten", "opacity": 0.9}
                for i, e in enumerate(("aurora", "glitter", "shimmer", "comet", "fizz", "gradient"))]
        plain = {"layers": base}
        timed = {"length_s": 600, "layers": [{**x, "life": {"start_s": 0.0, "fade_in_s": 0.0, "hold_s": 500,
                                                             "fade_out_s": 5}} for x in base]}

        def run(d):
            sc = Scene.from_dict(d)
            sc.render(1.0, L)
            t0 = time.perf_counter()
            for k in range(40):
                sc.render(1.05 + k * 0.05, L)
            return time.perf_counter() - t0
        # Up to 3 tries: a busy machine (the full suite, a browser test next door) can put
        # one try ~15% out in either direction; a real slowdown fails every try.
        seen = []
        for attempt in range(3):
            a, b = [], []
            for k in range(15):              # interleaved, each going first in turn
                if k % 2:
                    b.append(run(timed))
                    a.append(run(plain))
                else:
                    a.append(run(plain))
                    b.append(run(timed))
            seen.append((min(a), min(b)))
            if min(b) <= min(a) * 1.05:
                break
        self.assertLessEqual(min(b), min(a) * 1.05, seen)


class _Null(Output):
    def __init__(self):
        pass

    def start(self, force=False):
        pass

    def stop(self):
        pass

    def send_frame(self, mac, frame):
        pass


class OnlyOnAPart(unittest.TestCase):
    def test_cue_on_part_keeps_the_rest(self):
        L = house()
        e = Engine(L, _Null())
        red = Scene.from_dict({"layers": [{"effect": "solid", "params": {"color": "#ff0000"}}]})
        blue = Scene.from_dict({"layers": [{"effect": "solid", "params": {"color": "#0000ff"}}]})
        green = Scene.from_dict({"layers": [{"effect": "solid", "params": {"color": "#00ff00"}}]})
        e.set_scene(red)
        e.render(1.0)
        e.set_scene(blue, fade_s=0, only="Peak")
        self.assertIsInstance(e.scene, OnlyOn)
        cols = e.render(2.0)
        peak = set(L.layer_indices("Peak"))
        for i, c in enumerate(cols):
            self.assertEqual(c, (0.0, 0.0, 1.0) if i in peak else (1.0, 0.0, 0.0), i)
        # another part on top: both parts kept, the base still under the rest
        e.set_scene(green, fade_s=0, only="Porch")
        cols = e.render(3.0)
        porch = set(L.layer_indices("Porch"))
        for i, c in enumerate(cols):
            want = (0.0, 1.0, 0.0) if i in porch else (0.0, 0.0, 1.0) if i in peak else (1.0, 0.0, 0.0)
            self.assertEqual(c, want, i)
        # the same part again replaces it rather than stacking
        e.set_scene(red, fade_s=0, only="Porch")
        self.assertEqual(len(e.scene.parts), 2)
        # a whole-house cue ends the parts
        e.set_scene(green, fade_s=0)
        self.assertIs(e.scene, green)

    def test_fade_shows_only_on_the_part(self):
        L = house()
        e = Engine(L, _Null())
        red = Scene.from_dict({"layers": [{"effect": "solid", "params": {"color": "#ff0000"}}]})
        blue = Scene.from_dict({"layers": [{"effect": "solid", "params": {"color": "#0000ff"}}]})
        e.set_scene(red)
        t = e.now()
        e.render(t)
        e.set_scene(blue, fade_s=10, only="Peak", transition="crossfade")
        cols = e.render(e.now() + 5.0)
        peak = set(L.layer_indices("Peak"))
        mid = cols[min(peak)]
        self.assertTrue(0.3 < mid[0] < 0.7 and 0.3 < mid[2] < 0.7, mid)
        other = [c for i, c in enumerate(cols) if i not in peak]
        self.assertTrue(all(c == (1.0, 0.0, 0.0) for c in other))


class ShowsFromACue(unittest.TestCase):
    def setUp(self):
        from datetime import datetime
        from test_integration import Rig
        self.r = Rig(self, datetime(2026, 12, 10, 19, 0).astimezone(), {"schedule": {"enabled": False}})
        self.ctl = self.r.ctl
        self.ctl.cfg.data["shows"] = {"Mine": {"end": "resume", "cues": [
            {"preset": "candy-cane", "seconds": 5, "fade": 0},
            {"preset": "comets", "seconds": 5, "fade": 0, "only": "Peak"},
            {"preset": "candy-cane", "seconds": 5, "fade": 0, "only": "Porch"}]}}

    def test_from_a_cue_and_only_on(self):
        ctl = self.ctl
        self.assertTrue(ctl.play_show("Mine", start=1))
        st = ctl.interrupt["show"]
        self.assertEqual(st["idx"], 1)
        self.assertIsInstance(ctl.engine.scene, OnlyOn)
        self.assertEqual(ctl.engine.scene.parts[-1][0], "Peak")
        self.r.tick(6, schedule=False)
        self.assertEqual(st["idx"], 2)
        self.assertEqual([p[0] for p in ctl.engine.scene.parts], ["Peak", "Porch"])
        with self.assertRaises(ValueError):
            ctl.play_show("Mine", start=7)

    def test_show_check_refuses_a_bad_only(self):
        from goveelights.app_server import validate_shows
        validate_shows({"A": {"cues": [{"preset": "x", "only": "Peak"}]}})
        with self.assertRaises(ValueError):
            validate_shows({"A": {"cues": [{"preset": "x", "only": 5}]}})


class PretendMusicAndTheTimeline(unittest.TestCase):
    """Create -> Pretend music (a made-up 120 bpm song while nothing real plays), the meter,
    and where the playing scene's timeline is (restarted by Watch from the start)."""
    def setUp(self):
        from datetime import datetime
        from test_integration import Rig
        self.r = Rig(self, datetime(2026, 12, 10, 19, 0).astimezone(), {"schedule": {"enabled": False}})
        self.ctl = self.r.ctl

    def test_pretend_music_moves_the_meter_and_stops(self):
        from goveelights import audio
        ctl, a = self.ctl, self.ctl.engine.audio
        self.assertEqual(ctl.music_meter()["level"], 0)
        m = ctl.music_pretend(True, 120)
        self.assertTrue(m["pretend"])
        self.assertEqual(ctl.engine.master["bpm"], 120)
        now = ctl.engine.wall()
        levels = [a.snapshot(now + k * 0.05) for k in range(40)]
        self.assertTrue(all(x and x["source"] == "pretend" for x in levels))
        self.assertGreater(max(x["level"] for x in levels), 0)
        self.assertTrue(ctl.status()["pretend"])
        self.assertFalse(a.pretending(now + audio.PRETEND_S + 1))      # stops by itself
        self.assertFalse(ctl.music_pretend(False)["pretend"])
        self.assertIsNone(a.snapshot(now))

    def test_timeline_and_watch_from_the_start(self):
        ctl, e = self.ctl, self.ctl.engine
        d = {"layers": [{"effect": "solid", "params": {"color": "#ff0000"}, "life": {"start_s": 5}}], "length_s": 30}

        def frames(t0, secs):
            for k in range(int(secs * 10) + 1):
                e.render(t0 + k / 10)
            return t0 + secs
        ctl.play_scene(d)
        t = frames(100.0, 3)
        tl = ctl.timeline()
        self.assertEqual(tl["length_s"], 30)
        self.assertAlmostEqual(tl["timeline_s"], 3, delta=0.2)
        ctl.play_scene(d, continuous=True)                       # an edit: the timeline goes on
        t = frames(t, 0.5)
        self.assertAlmostEqual(ctl.timeline()["timeline_s"], 3.5, delta=0.3)
        ctl.play_scene(d, continuous=True, from_start=True)      # Watch from the start
        frames(t, 0.5)
        self.assertLess(ctl.timeline()["timeline_s"], 1)
        self.assertEqual(ctl.status()["timeline"], ctl.timeline())

class PartCuesKeepTheirPlace(unittest.TestCase):
    """Part-only show cues (OnlyOn): the rest of the house keeps its own look and speed, a
    second cue on the same part fades from the first, and a show a celebration paused comes
    back over its own base, not over the celebration."""
    S = staticmethod(lambda c: Scene.from_dict({"layers": [{"effect": "solid", "params": {"color": c}}]}))

    def test_base_keeps_its_speed_under_a_part_cue(self):
        L = house()
        e = Engine(L, _Null())
        base = Scene.from_dict({"layers": [{"effect": "rainbow"}]})
        e.set_scene(base, speed=0.25)
        t = 100.0
        for k in range(11):
            e.render(t + k * 0.1)
        c0 = base.layers[0].clock
        e.set_scene(self.S("#0000ff"), fade_s=0, only="Peak", speed=3.0)
        for k in range(11, 21):
            e.render(t + k * 0.1)
        self.assertAlmostEqual(base.layers[0].clock - c0, 0.25, delta=0.01)   # not 3x
        self.assertEqual(e.master["speed"], 3.0)          # the cue's look has its own
        # a second part: the first part keeps the speed it had, the newest follows the slider
        first = e.scene.parts[-1][1]
        e.set_scene(self.S("#00ff00"), fade_s=0, only="Porch", speed=0.5)
        self.assertEqual(e.scene.parts[0][2], 3.0)
        self.assertIsNone(e.scene.parts[1][2])
        self.assertIs(e.scene.parts[0][1], first)

    def test_second_cue_on_the_same_part_fades_from_the_first(self):
        L = house()
        e = Engine(L, _Null())
        e.set_scene(self.S("#ff0000"))
        e.render(e.now())
        e.set_scene(self.S("#0000ff"), fade_s=0, only="Peak")
        i = L.layer_indices("Peak")[0]
        self.assertEqual(e.render(e.now() + 0.1)[i], (0.0, 0.0, 1.0))
        e.set_scene(self.S("#00ff00"), fade_s=10, only="Peak", transition="crossfade")
        start = e.render(e.now() + 0.01)[i]
        self.assertLess(start[0], 0.05)                   # never the red base
        self.assertGreater(start[2], 0.9)                 # still the blue cue
        mid = e.render(e.now() + 5)[i]
        self.assertLess(mid[0], 0.05)
        self.assertTrue(0.3 < mid[1] < 0.7 and 0.3 < mid[2] < 0.7, mid)
        end = e.render(e.now() + 11)[i]
        self.assertEqual(end, (0.0, 1.0, 0.0))
        self.assertEqual(e.scene.leaving, [])             # nothing kept once the fade is done

    def test_show_resumes_over_its_own_base_after_a_celebration(self):
        from datetime import datetime
        from test_integration import Rig
        r = Rig(self, datetime(2026, 12, 10, 19, 0).astimezone(), {"schedule": {"enabled": False}})
        ctl = r.ctl
        ctl.cfg.data["shows"] = {"Mine": {"end": "resume", "cues": [
            {"preset": "candy-cane", "seconds": 60, "fade": 0},
            {"preset": "comets", "seconds": 60, "fade": 0, "only": "Peak"}]}}
        ctl.play_show("Mine")
        r.tick(61, schedule=False)
        base = ctl.engine.scene.base
        L = ctl.engine.layout
        peak = set(L.layer_indices("Peak"))
        t = ctl.engine.now() + 3
        want = [c for i, c in enumerate(ctl.engine.scene.base.render(t, L, ctl.engine.master)) if i not in peak][:20]
        cel = {"name": "Celebration", "layers": [{"effect": "solid", "params": {"color": "#00ff00"}}]}
        self.assertTrue(ctl.start_interrupt(cel, 5, "Celebration", resume_show=True))
        ctl.end_interrupt()
        sc = ctl.engine.scene
        self.assertIsInstance(sc, OnlyOn)
        self.assertIs(sc.base, base)
        self.assertEqual(ctl.interrupt["show"]["idx"], 1)
        cols = ctl.engine.render(ctl.engine.now() + 3)          # after the 1.5 s crossfade back
        rest = [c for i, c in enumerate(cols) if i not in peak][:20]
        self.assertNotIn((0.0, 1.0, 0.0), rest)
        self.assertEqual(len(rest), len(want))


class ModulationLimits(unittest.TestCase):
    """Numbers that would overflow on every frame are refused when the scene is read (and so
    when it is saved), not logged 20 times a second."""

    def scene(self, spec, where="_opacity"):
        return Scene.from_dict({"layers": [{"effect": "solid", "params": {"color": "#ffffff"},
                                            "mod": {where: spec}}]})

    def test_huge_numbers_are_refused(self):
        for spec in ({"shape": "sine", "rate": 1e308}, {"shape": "random", "rate": 1e308},
                     {"shape": "step", "phase": 1.7e308}, {"sync": True, "beats": 1e300},
                     {"source": "beat", "decay": 1e300}, {"depth": 1e308}, {"rate": -1e9}):
            with self.assertRaises(ValueError, msg=spec):
                self.scene(spec)

    def test_ordinary_numbers_still_play(self):
        L = house()
        for spec in ({"shape": "step", "rate": 100, "phase": -1e6, "depth": -1},
                     {"sync": True, "beats": 0}, {"source": "kick", "decay": 0, "depth": 0.5}):
            sc = self.scene(spec)
            for t in (0.0, 1e6, 3e7):
                sc.render(t, L, {"speed": 1.0, "bpm": 120.0}, None)


class PretendMusicEnds(unittest.TestCase):
    def setUp(self):
        from datetime import datetime
        from test_integration import Rig
        self.r = Rig(self, datetime(2026, 12, 10, 19, 0).astimezone(), {"schedule": {"enabled": False}})
        self.ctl = self.r.ctl

    def test_a_phone_listening_ends_it_for_good(self):
        from goveelights.audio import AudioState
        a, t = AudioState(), 1000.0
        a.pretend(True, 120, now=t)
        a.update({"level": 0.5, "bass": 0.5, "bpm": 128, "phase": 0.0}, now=t + 5, client="phone")
        self.assertEqual(a.snapshot(t + 5.1)["source"], "mic")
        self.assertFalse(a.pretending(t + 5.1))
        self.assertIsNone(a.snapshot(t + 60))              # no made-up song afterwards

    def test_the_tempo_comes_back(self):
        ctl, e = self.ctl, self.ctl.engine
        ctl.set_master({"bpm": 90})
        ctl.music_pretend(True, 120)
        self.assertEqual(e.master["bpm"], 120)
        ctl.music_pretend(True, 120)                       # pressed again: still 90 to go back to
        ctl.music_pretend(False)
        self.assertEqual(e.master["bpm"], 90)
        # ten minutes up: the tick puts it back
        ctl.music_pretend(True, 120)
        e.audio.pretend_at -= 11 * 60
        self.r.tick(1, schedule=False)
        self.assertEqual(e.master["bpm"], 90)
        # a tempo set meanwhile (tap tempo, a phone) is kept
        ctl.music_pretend(True, 120)
        ctl.set_master({"bpm": 100})
        ctl.music_pretend(False)
        self.assertEqual(e.master["bpm"], 100)


class PathArrival(unittest.TestCase):
    def path(self, **p):
        return Scene.from_dict({"layers": [{"effect": "path", "params": {
            "travel_s": 2, "tail": 0, "again": False, "arrive": "flash", "colors": ["#000000"], **p}}]})

    def test_flash_lights_the_part_the_route_ends_on(self):
        L = house()
        for route in (["Eaves", "North wall"], ["Eaves"], ["Front eave", "Eaves"]):
            sc = self.path(route=route)
            sc.render(0.0, L)
            cols = sc.render(2.05, L)
            lit = {i for i, c in enumerate(cols) if max(c) > 0.05}
            self.assertEqual(lit, set(L.layer_indices(route[-1])), route)

    def test_again_with_no_pause_still_arrives(self):
        L = house()
        for arrive in ("flash", "fill"):
            sc = self.path(route=["Eaves"], again=True, pause_s=0, arrive=arrive,
                           colors=["#000000"] if arrive == "flash" else ["#ffffff"], tail=0)
            seen = 0.0
            for k in range(200):
                c = sc.render(k * 0.025, L)
                seen = max(seen, sum(1 for x in c if max(x) > 0.5))
            self.assertGreater(seen, len(L.layer_indices("Eaves")) // 2, arrive)


if __name__ == "__main__":
    unittest.main()
