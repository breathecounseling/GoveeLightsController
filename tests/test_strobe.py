"""The Strobe effect (goveelights/effects_ext/strobe.py) and its safety limit.

Render timing at a given frame rate, flash length (share of the gap, milliseconds, never under
a frame), attack and afterglow, every pattern, bursts, each sync source against the made-up
song (audio.synthetic), the frame-rate clamp (no more than half the frame rate), and Safe
strobe: never more than 3 flashes starting in any second unless the layer says
"unsafe_ok": true, enforced while drawing, so a scene POSTed to /api/scene or saved and
played is held too; the override is honoured; a visitor's pick and a celebration never carry
it; "Make it safe" and the status flag; and validation of the override."""
import http.client
import json
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from goveelights import audio  # noqa: E402
from goveelights.effects import EFFECTS  # noqa: E402
from goveelights.effects_ext import strobe as S  # noqa: E402
from goveelights.fx import Ctx  # noqa: E402
from goveelights.scene import Scene  # noqa: E402
from test_rack import house  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def play(params, secs=6.0, fps=20.0, layout=None, song=None, layers=None, target="all"):
    """Render a one-strobe scene: (layout, the frames' times, each frame, the times flashes started)."""
    L = layout or house()
    sc = Scene.from_dict({"layers": layers or [{"effect": "strobe_pro", "params": params, "target": target}]})
    times, frames, starts = [], [], []
    last = None
    for k in range(int(round(secs * fps))):
        t = 10.0 + k / fps                      # a scene time that isn't 0
        frames.append(sc.render(t, L, {"bpm": 120}, song(t) if song else None))
        times.append(t)
        for lay in sc.layers:
            v = lay.state.get("last")
            if v is not None and v != last and v == t:
                starts.append(t)
        last = sc.layers[0].state.get("last")
    return L, times, frames, starts


def most_in_a_second(starts):
    """The most flash starts in any one-second window [t, t + 1], ends included."""
    return max((sum(1 for u in starts if t <= u <= t + 1.0) for t in starts), default=0)


def lit(frame, idx=None, th=0.5):
    return {i for i, c in enumerate(frame) if max(c) > th and (idx is None or i in idx)}


class Timing(unittest.TestCase):
    def test_free_running_rate_at_20_fps(self):
        _, ts, fr, st = play({"rate": 2})
        self.assertEqual(len(st), 12)                       # 2 a second for 6 s
        gaps = {round(b - a, 3) for a, b in zip(st, st[1:])}
        self.assertEqual(gaps, {0.5})
        self.assertTrue(lit(fr[0]))                         # the first flash at once

    def test_the_override_lets_it_go_faster_up_to_half_the_frame_rate(self):
        for fps, rate, want in ((20, 8, 8.0), (20, 25, 10.0), (12, 25, 6.0), (15, 25, 7.5)):
            with self.subTest(fps=fps, rate=rate):
                _, ts, fr, st = play({"rate": rate, "unsafe_ok": True}, secs=6, fps=fps)
                self.assertAlmostEqual(len(st) / 6.0, want, delta=0.5)
                frame = 1.0 / fps
                self.assertGreaterEqual(min(b - a for a, b in zip(st, st[1:])), 2 * frame - 1e-6)   # a gap between flashes
                # every flash is seen: no frame without a flash between two flashes is skipped
                on = [bool(lit(f)) for f in fr]
                self.assertEqual(sum(1 for a, b in zip([False] + on, on) if b and not a), len(st))

    def test_safe_strobe_never_goes_over_3_a_second(self):
        for fps in (12, 20, 30, 60):
            for p in ({"rate": 25}, {"rate": 3.0}, {"rate": 10, "jitter": 1.0}, {"rate": 2.9, "jitter": 0.8},
                      {"rate": 25, "burst": 4, "pause": 0.2}, {"rate": 25, "pattern": "random bulbs"}):
                with self.subTest(fps=fps, **p):
                    _, ts, fr, st = play(p, secs=5, fps=fps)
                    self.assertLessEqual(most_in_a_second(st), 3, st[:12])
                    self.assertGreater(len(st), 5)

    def test_safe_strobe_counts_every_strobe_layer_together(self):
        two = [{"effect": "strobe_pro", "params": {"rate": 3}, "target": "all"},
               {"effect": "strobe_pro", "params": {"rate": 3, "pattern": "odd and even bulbs"}, "blend": "add"}]
        L = house()
        sc = Scene.from_dict({"layers": two})
        starts = []
        for k in range(100):
            t = 5 + k / 20
            sc.render(t, L)
            starts += [t for lay in sc.layers if lay.state.get("last") == t]
        self.assertLessEqual(most_in_a_second(starts), 3)
        both = [{**two[0], "params": {"rate": 3, "unsafe_ok": True}}, {**two[1], "params": {"rate": 3, "unsafe_ok": True}}]
        sc = Scene.from_dict({"layers": both})
        starts = []
        for k in range(100):
            t = 5 + k / 20
            sc.render(t, L)
            starts += [t for lay in sc.layers if lay.state.get("last") == t]
        self.assertGreater(most_in_a_second(starts), 3)       # allowed: each layer at its own 3

    def test_two_looks_crossfading_count_together(self):
        L = house()
        a = Scene.from_dict({"layers": [{"effect": "strobe_pro", "params": {"rate": 3}}]})
        b = Scene.from_dict({"layers": [{"effect": "strobe_pro", "params": {"rate": 3, "color_mode": "rainbow"}}]})
        starts = []
        for k in range(80):
            t = 5 + k / 20
            a.render(t, L)
            if k >= 3:                                        # the second look starts a little later
                b.render(t, L)
            starts += [t for sc in (a, b) if sc.layers[0].state.get("last") == t]
        self.assertLessEqual(most_in_a_second(starts), 3)

    def test_the_look_speed_scales_the_free_running_rate(self):
        L = house()
        sc = Scene.from_dict({"layers": [{"effect": "strobe_pro", "params": {"rate": 1}}]})
        n = 0
        for k in range(120):
            sc.render(10 + k / 20, L, {"speed": 2.0})
            n += sc.layers[0].state.get("last") == 10 + k / 20
        self.assertEqual(n, 12)                             # 1 a second at 2x for 6 s
        sc = Scene.from_dict({"layers": [{"effect": "strobe_pro", "params": {"rate": 3}}]})
        st = []
        for k in range(120):
            sc.render(10 + k / 20, L, {"speed": 3.0})
            st += [10 + k / 20] if sc.layers[0].state.get("last") == 10 + k / 20 else []
        self.assertLessEqual(most_in_a_second(st), 3)        # the limit is real seconds

    def test_jitter_makes_uneven_gaps(self):
        _, _, _, st = play({"rate": 2, "jitter": 0.8})
        gaps = [round(b - a, 2) for a, b in zip(st, st[1:])]
        self.assertGreater(len(set(gaps)), 2)


class FlashShape(unittest.TestCase):
    def on_frames(self, params, fps=20):
        _, ts, fr, st = play({"rate": 1, **params}, secs=1.0, fps=fps)
        return sum(1 for f in fr if lit(f, th=0.01))

    def test_length_as_a_share_of_the_gap_and_in_ms(self):
        self.assertEqual(self.on_frames({"duty": 0.3}), 6)           # 0.3 s at 20 fps
        self.assertEqual(self.on_frames({"duty": 0.05}), 1)
        self.assertEqual(self.on_frames({"length_by": "milliseconds", "length_ms": 200}), 4)
        self.assertEqual(self.on_frames({"length_by": "milliseconds", "length_ms": 10}), 1)   # never under a frame
        self.assertEqual(self.on_frames({"length_by": "milliseconds", "length_ms": 10}, fps=12), 1)

    def test_attack_and_afterglow(self):
        _, ts, fr, st = play({"rate": 1, "duty": 0.1, "attack": 200, "decay": 400, "colors": ["#ffffff"]}, secs=1.0)
        v = [max(c[0] for c in f) for f in fr]
        self.assertAlmostEqual(v[0], 0.0)                    # fades in
        self.assertTrue(0 < v[2] < 1, v[:6])
        self.assertAlmostEqual(v[4], 1.0)                    # the peak at the attack's end
        self.assertTrue(0 < v[6] < 1, v[:16])                # then an afterglow
        self.assertGreater(v[6], v[8])
        self.assertEqual(v[14], 0.0)
        self.assertEqual(S.level(0.0, 0.05, 0.0, 0.0, 0.05), 1.0)
        self.assertEqual(S.level(0.05, 0.05, 0.0, 0.0, 0.05), 0.0)

    def test_colours_intensity_and_background(self):
        _, ts, fr, st = play({"rate": 1, "duty": 0.2, "colors": ["#ff0000", "#00ff00"], "color_mode": "cycle the list",
                              "intensity": 0.5, "background": "#0000ff", "bg_level": 0.4}, secs=2.0)
        self.assertAlmostEqual(fr[0][0][0], 0.5)
        self.assertAlmostEqual(fr[0][0][2], 0.0)
        self.assertAlmostEqual(fr[20][0][1], 0.5)            # the next flash: the next colour
        self.assertAlmostEqual(fr[10][0][2], 0.4)            # between flashes: the background at its level
        self.assertTrue(all(max(c) <= 1.0 and min(c) >= 0.0 for f in fr for c in f))
        _, _, fr, _ = play({"rate": 1, "duty": 0.2, "color_mode": "rainbow"}, secs=3.0)
        self.assertEqual(len({tuple(round(v, 2) for v in fr[k][0]) for k in (0, 20, 40)}), 3)
        _, _, fr, _ = play({"rate": 1, "duty": 0.2, "colors": ["#ff0000", "#00ff00", "#0000ff"],
                            "color_mode": "random from the list", "seed": 4}, secs=6.0)
        self.assertGreater(len({tuple(fr[k][0]) for k in range(0, 120, 20)}), 1)


class Patterns(unittest.TestCase):
    def flashes(self, params, n=6):
        L, ts, fr, st = play({"rate": 1, "duty": 0.2, **params}, secs=n)
        return L, [lit(fr[k * 20]) for k in range(n)]

    def test_whole_house(self):
        L, f = self.flashes({})
        self.assertTrue(all(x == set(range(L.n)) for x in f))

    def test_parts_in_turn(self):
        L, f = self.flashes({"pattern": "parts in turn"})
        runs = {r.mac: {p.i for p in r.pixels} for r in L.runs}
        for x in f:
            self.assertIn(x, list(runs.values()))
        self.assertEqual(len({frozenset(x) for x in f}), len(runs))
        self.assertNotEqual(f[0], f[1])

    def test_odd_and_even(self):
        L, f = self.flashes({"pattern": "odd and even bulbs"})
        self.assertEqual(f[0], set(range(0, L.n, 2)))
        self.assertEqual(f[1], set(range(1, L.n, 2)))
        self.assertEqual(f[2], f[0])

    def test_random_bulbs(self):
        L, f = self.flashes({"pattern": "random bulbs", "density": 0.3})
        for x in f:
            self.assertAlmostEqual(len(x) / L.n, 0.3, delta=0.08)
        self.assertNotEqual(f[0], f[1])

    def test_chase_and_sections(self):
        L, f = self.flashes({"pattern": "chase along the lights", "size": 10})
        self.assertEqual(f[0], set(range(10)))
        self.assertEqual(f[1], set(range(10, 20)))
        L, f = self.flashes({"pattern": "sections in turn", "sections": 3}, n=4)
        third = L.n // 3
        self.assertEqual(f[0], set(range(third)))
        self.assertEqual(f[3], f[0])
        self.assertEqual(len(f[1]), third)

    def test_only_its_target(self):
        L = house()
        run = L.runs[0]
        _, _, fr, _ = play({"rate": 1}, secs=1, layout=L, target=run.mac)
        self.assertEqual(lit(fr[0]), {p.i for p in run.pixels})


class Bursts(unittest.TestCase):
    def test_n_flashes_then_a_pause(self):
        _, _, _, st = play({"rate": 3, "burst": 3, "pause": 1.0}, secs=9)
        gaps = [round(b - a, 2) for a, b in zip(st, st[1:])]
        long_ = [g for g in gaps if g > 0.9]
        self.assertGreaterEqual(len(long_), 3)
        # every third gap is the long one
        self.assertTrue(all(g > 0.9 for g in gaps[2::3]), gaps)
        self.assertTrue(all(g < 0.9 for k, g in enumerate(gaps) if k % 3 != 2), gaps)


class Sync(unittest.TestCase):
    song = staticmethod(lambda t: audio.synthetic(t, 120.0))

    def test_to_the_beat(self):
        _, _, _, st = play({"sync": "to the beat", "per_beat": "1"}, secs=6, song=self.song)
        self.assertAlmostEqual(len(st) / 6, 2.0, delta=0.4)
        _, _, _, st = play({"sync": "to the beat", "per_beat": "1/2"}, secs=6, song=self.song)
        self.assertAlmostEqual(len(st) / 6, 1.0, delta=0.4)

    def test_safe_strobe_drops_to_fewer_flashes_a_beat(self):
        _, _, _, st = play({"sync": "to the beat", "per_beat": "4"}, secs=6, song=self.song)
        self.assertLessEqual(most_in_a_second(st), 3)
        self.assertAlmostEqual(len(st) / 6, 2.0, delta=0.4)          # one a beat at 120: on the beat, not ragged
        self.assertEqual(S._per_beat({"per_beat": "4"}, 120.0, 3.0), 1.0)
        self.assertEqual(S._per_beat({"per_beat": "4"}, 80.0, 3.0), 2.0)
        _, _, _, st = play({"sync": "to the beat", "per_beat": "4", "unsafe_ok": True}, secs=6, song=self.song)
        self.assertAlmostEqual(len(st) / 6, 8.0, delta=0.6)

    def test_kicks_and_snares(self):
        _, _, _, st = play({"sync": "on kicks"}, secs=6, song=self.song)
        self.assertAlmostEqual(len(st) / 6, 2.0, delta=0.4)
        _, _, _, st = play({"sync": "on snares"}, secs=6, song=self.song)
        self.assertAlmostEqual(len(st) / 6, 1.0, delta=0.4)
        # without music they keep time with the tempo
        _, _, _, st = play({"sync": "on kicks"}, secs=6)
        self.assertAlmostEqual(len(st) / 6, 2.0, delta=0.4)
        _, _, _, st = play({"sync": "on snares"}, secs=6)
        self.assertAlmostEqual(len(st) / 6, 1.0, delta=0.4)

    def test_fast_kicks_are_held_to_3_a_second(self):
        def fast(t):                                          # a kick every 0.1 s
            a = audio.synthetic(t, 120.0)
            a["kick_age"] = t % 0.1
            return a
        _, _, _, st = play({"sync": "on kicks"}, secs=4, song=fast)
        self.assertLessEqual(most_in_a_second(st), 3)
        _, _, _, st = play({"sync": "on kicks", "unsafe_ok": True}, secs=4, song=fast)
        self.assertGreater(most_in_a_second(st), 6)

    def test_on_drops(self):
        per = 60 / 120.0
        drop_at = audio.SYN_PHRASE * per                     # the made-up song's first drop
        L = house()
        sc = Scene.from_dict({"layers": [{"effect": "strobe_pro", "params": {"sync": "on drops", "burst": 5, "rate": 3}}]})
        st = []
        for k in range(int((drop_at + 4) * 20)):
            t = k / 20
            sc.render(t, L, {"bpm": 120}, audio.synthetic(t, 120.0))
            if sc.layers[0].state.get("last") == t:
                st.append(t)
        self.assertEqual(len(st), 5)                         # one burst, at the drop
        self.assertGreaterEqual(st[0], drop_at - 0.1)
        self.assertLessEqual(most_in_a_second(st), 3)


class Validation(unittest.TestCase):
    def test_the_override_must_be_true_or_false(self):
        for bad in ("false", "yes", 1, 0, [], {}):
            with self.assertRaises(ValueError, msg=repr(bad)):
                Scene.from_dict({"layers": [{"effect": "strobe_pro", "params": {"unsafe_ok": bad}}]})
        for ok in (True, False):
            Scene.from_dict({"layers": [{"effect": "strobe_pro", "params": {"unsafe_ok": ok}}]})

    def test_out_of_range_settings_are_held_in_range(self):
        P = EFFECTS["strobe_pro"].resolve({"rate": 999, "duty": -1, "length_ms": 1, "pattern": "nope", "sync": 7})
        self.assertEqual((P["rate"], P["duty"], P["length_ms"]), (25, 0.05, 10))
        self.assertEqual((P["pattern"], P["sync"]), ("whole house", "free running"))
        self.assertFalse(P["unsafe_ok"])

    def test_every_setting_has_help_and_a_plain_label(self):
        for p in EFFECTS["strobe_pro"].params:
            self.assertTrue(p.help, p.name)
            self.assertTrue(p.label, p.name)

    def test_bare_ctx_and_odd_layouts(self):
        L = house()
        P = EFFECTS["strobe_pro"].resolve({"pattern": "parts in turn"})
        st = {}
        for k in range(40):
            f = S.strobe_pro(k / 20, Ctx(L, list(range(L.n)), k / 20, 0.0 if k == 0 else 0.05, 120.0, {}), P, st)
            self.assertEqual(len(f), L.n)
        P = EFFECTS["strobe_pro"].resolve({})
        f = S.strobe_pro(0.0, Ctx(L, [], 0.0, 0.0, 120.0, {}), P, {})
        self.assertEqual(len(f), L.n)

    def test_risk(self):
        self.assertFalse(S.risky({"rate": 3}))
        self.assertTrue(S.risky({"rate": 3.1}))
        self.assertTrue(S.risky({"rate": 3, "jitter": 0.5}))
        self.assertTrue(S.risky({"rate": 1}, moving=True))
        self.assertFalse(S.risky({"sync": "to the beat", "per_beat": "1"}, 120))
        self.assertTrue(S.risky({"sync": "to the beat", "per_beat": "2"}, 120))
        self.assertTrue(S.risky({"sync": "on kicks"}))
        self.assertTrue(S.risky({"sync": "on snares"}))
        self.assertTrue(S.risky({"sync": "on drops", "rate": 5}))

    def test_make_safe(self):
        d = {"layers": [{"effect": "strobe_pro", "params": {"rate": 9, "unsafe_ok": True}}, {"effect": "solid"}]}
        s = S.make_safe(d)
        self.assertNotIn("unsafe_ok", s["layers"][0]["params"])
        self.assertTrue(d["layers"][0]["params"]["unsafe_ok"])        # a copy: the saved look is untouched
        plain = {"layers": [{"effect": "solid"}]}
        self.assertIs(S.make_safe(plain), plain)
        self.assertEqual(S.make_safe(None), None)


# ---------------------------------------------------------------- the server
from test_integration import Rig  # noqa: E402
from test_visitor import EVENING  # noqa: E402

FAST = {"name": "Fast strobe", "layers": [{"effect": "strobe_pro", "params": {"rate": 12, "unsafe_ok": True}}]}
SAFE = {"name": "Asked fast", "layers": [{"effect": "strobe_pro", "params": {"rate": 12}}]}


def starts_on_the_house(ctl, secs=4.0, fps=20.0):
    """Render the engine's scene as the house would get it: the flash start times."""
    sc, L = ctl.engine.scene, ctl.engine.layout
    st = []
    for k in range(int(secs * fps)):
        t = 100.0 + k / fps
        sc.render(t, L)
        st += [t for lay in sc.layers if lay.effect == "strobe_pro" and lay.state.get("last") == t]
    return st


class Server(unittest.TestCase):
    def setUp(self):
        from goveelights.app_server import Server as HTTP, make_handler
        from goveelights.auth import Auth
        self.r = Rig(self, EVENING, {"events": [], "visitor": {"enabled": True, "token": "tok-123",
                                                               "presets": ["fast-one"], "cooldown": 0}})
        self.ctl = self.r.ctl
        from goveelights.controller import PresetStore                  # saves go to a temporary folder
        self.ctl.presets = PresetStore(ROOT / "presets", user=Path(self.r.tmp) / "user")
        self.ctl.presets.on_save = self.ctl._look_saved
        self.ctl.engine.set_live(True)
        self.srv = HTTP(("127.0.0.1", 0), make_handler(self.ctl, lambda: None, Auth(Path(self.r.tmp) / "auth.json")))
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        try:
            c.request(method, path, json.dumps(body) if body is not None else None,
                      {"Content-Type": "application/json", "X-Requested-With": "lights"})
            r = c.getresponse()
            return r.status, json.loads(r.read() or b"{}")
        finally:
            c.close()

    def test_a_posted_scene_is_held_to_3_a_second(self):
        code, out = self.call("POST", "/api/scene", {"scene": SAFE})
        self.assertEqual(code, 200, out)
        st = starts_on_the_house(self.ctl)
        self.assertLessEqual(most_in_a_second(st), 3)
        self.assertGreater(len(st), 8)
        self.assertFalse(self.call("GET", "/api/status")[1]["strobe_fast"])

    def test_the_override_is_honoured_and_shown(self):
        self.call("POST", "/api/scene", {"scene": FAST})
        st = starts_on_the_house(self.ctl)
        self.assertGreaterEqual(most_in_a_second(st), 9)
        self.assertTrue(self.call("GET", "/api/status")[1]["strobe_fast"])
        # Make it safe: off the house at once
        code, out = self.call("POST", "/api/strobe/safe", {})
        self.assertEqual((code, out["changed"]), (200, 1))
        self.assertLessEqual(most_in_a_second(starts_on_the_house(self.ctl)), 3)
        self.assertFalse(self.call("GET", "/api/status")[1]["strobe_fast"])
        self.assertNotIn("unsafe_ok", self.call("GET", "/api/scene")[1]["scene"]["layers"][0]["params"])

    def test_the_banner_hears_the_real_tempo_and_sees_a_cue_on_one_part(self):
        beat = {"layers": [{"effect": "strobe_pro", "params": {"sync": "to the beat", "per_beat": "1", "unsafe_ok": True}}]}
        self.call("POST", "/api/scene", {"scene": beat})
        self.assertFalse(self.call("GET", "/api/status")[1]["strobe_fast"])
        self.ctl.engine.master["bpm"] = 200.0
        self.assertTrue(self.call("GET", "/api/status")[1]["strobe_fast"])
        self.ctl.engine.master["bpm"] = 120.0
        e = self.ctl.engine
        e.set_scene(Scene.from_dict({"layers": [{"effect": "solid", "params": {}}]}))
        e.set_scene(Scene.from_dict(FAST), 0.0, only=e.layout.runs[0].name)
        self.assertTrue(self.call("GET", "/api/status")[1]["strobe_fast"])
        code, out = self.call("POST", "/api/strobe/safe", {})
        self.assertEqual((code, out["changed"]), (200, 1))
        self.assertFalse(self.call("GET", "/api/status")[1]["strobe_fast"])

    def test_a_bad_override_is_refused(self):
        code, out = self.call("POST", "/api/scene", {"scene": {"layers": [{"effect": "strobe_pro", "params": {"unsafe_ok": "false"}}]}})
        self.assertEqual(code, 400, out)
        self.assertIn("true or false", out.get("error", ""))

    def test_saved_looks_remember_the_override_and_safe_ones_stay_safe(self):
        for sc, fast in ((SAFE, False), (FAST, True)):
            code, out = self.call("POST", "/api/preset/save", {"scene": sc})
            self.assertEqual(code, 200, out)
            pid = out["id"]
            saved = self.ctl.presets.get(pid)
            self.assertEqual(saved["layers"][0]["params"].get("unsafe_ok", False), fast)
            self.call("POST", "/api/play", {"preset": pid, "fade": 0})
            st = starts_on_the_house(self.ctl)
            if fast:
                self.assertGreaterEqual(most_in_a_second(st), 9)
            else:
                self.assertLessEqual(most_in_a_second(st), 3)

    def test_a_visitors_pick_never_carries_the_override(self):
        ctl = self.ctl
        real = ctl.presets.get
        ctl.presets.get = lambda pid: json.loads(json.dumps(FAST)) if pid == "fast-one" else real(pid)
        ctl.play_preset("warm-white")
        code, out = self.call("POST", "/api/visit/tok-123/pick", {"id": "fast-one"})
        self.assertEqual(code, 200, out)
        self.r.tick(2, schedule=False)
        self.assertTrue((ctl.interrupt or {}).get("visitor"), ctl.interrupt)
        on = ctl.engine.scene.layers[0]                       # what the house plays (scene_dict stays the owner's)
        self.assertEqual((on.effect, on.params.get("rate")), ("strobe_pro", 12))
        self.assertNotIn("unsafe_ok", on.params)
        self.assertLessEqual(most_in_a_second(starts_on_the_house(ctl)), 3)
        self.assertFalse(ctl.status()["strobe_fast"])
        self.assertTrue(json.loads(json.dumps(FAST))["layers"][0]["params"]["unsafe_ok"])

    def test_a_celebration_never_carries_the_override(self):
        from datetime import timedelta
        ctl = self.ctl
        real = ctl.presets.get
        ctl.presets.get = lambda pid: json.loads(json.dumps(FAST)) if pid == "fast-one" else real(pid)
        ctl.cfg.data["events"] = [{"name": "Party", "month": EVENING.month, "day": EVENING.day, "time": "19:01",
                                   "minutes": 1, "celebrate": "fast-one", "countdown": 0, "enabled": True}]
        ctl.play_preset("warm-white")
        self.r.clock.t = (EVENING + timedelta(minutes=1)).timestamp()
        ctl._events_tick()
        self.assertTrue(ctl.interrupt, "the celebration did not start")
        on = ctl.engine.scene.layers[0]                       # what the house plays (scene_dict stays the owner's)
        self.assertEqual(on.effect, "strobe_pro")
        self.assertNotIn("unsafe_ok", on.params)
        self.assertLessEqual(most_in_a_second(starts_on_the_house(ctl)), 3)

    def test_the_pad_keeps_its_own_limits(self):
        from goveelights import controller as C
        self.assertEqual(C.STROBE_HOLD_RATE, 2.5)
        self.ctl.pad("strobe", on=True)
        d = self.ctl.engine.overlays["pad:strobe"][0].to_dict()
        self.assertLessEqual(d["layers"][0]["fx"][0]["params"]["rate"], 3)
        self.assertNotIn("strobe_pro", json.dumps(d))

    def test_its_settings_are_in_the_list_like_every_effects(self):
        # no special case: the first open's list (part=core) has the Strobe's settings, the
        # long words (part=text) have their help, and the whole list has both
        n = len(EFFECTS["strobe_pro"].params)
        code, core = self.call("GET", "/api/effects?part=core")
        e = next(x for x in core["effects"] if x["name"] == "strobe_pro")
        self.assertEqual((len(e["params"]), e["label"], e["group"]), (n, "Strobe", "Sparkle & glitter"))
        self.assertFalse(any("lazy" in x for x in core["effects"]))
        self.assertFalse(any("help" in p for p in e["params"]))
        code, text = self.call("GET", "/api/effects?part=text")
        self.assertEqual(len(text["effects"]["strobe_pro"]["help"]), n)
        self.assertTrue(text["effects"]["strobe_pro"]["blurb"])
        code, out = self.call("GET", "/api/effects")
        e = next(x for x in out["effects"] if x["name"] == "strobe_pro")
        self.assertEqual(len(e["params"]), n)
        self.assertTrue(all(p["help"] for p in e["params"]))
        code, one = self.call("GET", "/api/effect?name=strobe_pro")
        self.assertEqual((code, one), (200, e))
        self.assertEqual(self.call("GET", "/api/effect?name=nope")[0], 404)

    def test_strobe_js_is_served_and_not_in_the_first_open(self):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        c.request("GET", "/static/strobe.js")
        r = c.getresponse()
        body = r.read().decode()
        c.close()
        self.assertEqual(r.status, 200)
        self.assertIn("window.Strobe", body)
        html = (ROOT / "goveelights" / "web" / "app.html").read_text()
        self.assertNotIn("I understand — let it go faster", html)   # the sheet's words live in strobe.js


class Presets(unittest.TestCase):
    def test_the_strobe_presets_stay_safe(self):
        for pid in ("slow-white-strobe", "beat-party-strobe", "colour-burst-strobe"):
            d = json.loads((ROOT / "presets" / f"{pid}.json").read_text())
            self.assertEqual(d["layers"][0]["effect"], "strobe_pro")
            self.assertNotIn("unsafe_ok", d["layers"][0]["params"])
            L, ts, fr, st = play(None, secs=6, layers=d["layers"], song=lambda t: audio.synthetic(t, 150.0))
            self.assertLessEqual(most_in_a_second(st), 3, pid)
            self.assertGreater(len(st), 3, pid)


# ------------------------------------------------------------ nothing else makes a safe strobe flash fast
def bright_flashes(frames, times, gamma=2.8):
    """Flashes as the eye sees them: rising edges of the house's mean light (each bulb's
    brightest channel through the output gamma) across 10%, 25% and 50%; the worst."""
    lum = [sum(max(c) ** gamma for c in f) / len(f) for f in frames]
    worst = 0
    for th in (0.1, 0.25, 0.5):
        st, on = [], False
        for t, v in zip(times, lum):
            if v > th and not on:
                st.append(t)
            on = v > th
        worst = max(worst, most_in_a_second(st))
    return worst


def worst_second(layer, secs=5.0, fps=20.0, master=None, gamma=2.8):
    """The most flashes in a second, as the house shows them at this output gamma (2.8 on
    the owner's house; 1.0 is the engine's default)."""
    from goveelights.color import output_gamma
    L = house()
    sc = Scene.from_dict({"layers": [layer]})
    ts, fr = [], []
    with output_gamma(gamma):
        for k in range(int(secs * fps)):
            t = 10.0 + k / fps
            fr.append(sc.render(t, L, master or {"bpm": 120}))
            ts.append(t)
    return bright_flashes(fr, ts, gamma), sc


LONG = {"rate": 1, "duty": 0.95, "intensity": 0.5}
WHITE_BG = {"rate": 0.2, "background": "#ffffff", "bg_level": 0.5, "colors": ["#000000"], "duty": 0.05}


def sq(hz, **kw):
    return {"shape": "square", "rate": hz, "depth": 1, **kw}


class NothingElseMakesItFlashFast(unittest.TestCase):
    """Safe strobe holds the light the house shows, not only when flashes start: a setting
    that moves by itself (Intensity, Background level, On time, the flash length, the
    afterglow, the pattern's sizes, How strong), or an old Strobe extra on the layer, can't
    flash it more than 3 times a second either."""

    def test_moving_brightness_settings_are_held(self):
        cases = [("intensity", LONG), ("bg_level", WHITE_BG), ("_opacity", LONG), ("duty", {"rate": 1, "duty": 0.5}),
                 ("length_ms", {"rate": 1, "length_by": "milliseconds", "length_ms": 500}),
                 ("decay", {"rate": 1, "duty": 0.05, "decay": 1000}), ("size", {"rate": 1, "duty": 0.95, "pattern": "chase along the lights"}),
                 ("density", {"rate": 1, "duty": 0.95, "pattern": "random bulbs"})]
        for name, params in cases:
            for hz in (4, 6, 7, 9):
                for gm in (2.8, 1.0):
                    n, _ = worst_second({"effect": "strobe_pro", "params": params, "opacity": 0.5 if name == "_opacity" else 1,
                                         "mod": {name: sq(hz)}}, gamma=gm)
                    self.assertLessEqual(n, 3, f"{name} at {hz} Hz, gamma {gm}")

    def test_music_moving_the_intensity_is_held(self):
        L = house()
        sc = Scene.from_dict({"layers": [{"effect": "strobe_pro", "params": {**LONG, "intensity": 0.2},
                                          "mod": {"intensity": {"source": "kick", "depth": 1, "decay": 0.05}}}]})
        def fast(t):                                          # a kick every 0.1 s
            a = audio.synthetic(t, 150.0)
            return {**a, "presence": 1.0, "kick_age": (t * 10) % 1 / 10}
        ts, fr = [], []
        for k in range(100):
            t = 10 + k / 20
            fr.append(sc.render(t, L, {"bpm": 120}, fast(t)))
            ts.append(t)
        self.assertLessEqual(bright_flashes(fr, ts), 3)

    def test_a_slow_moving_background_still_moves(self):
        n, sc = worst_second({"effect": "strobe_pro", "params": {**WHITE_BG, "bg_level": 0.5},
                              "mod": {"bg_level": {"shape": "sine", "rate": 0.1, "depth": 1}}}, secs=6)
        L = house()
        lv = []
        for k in range(120):
            lv.append(max(sc.render(20 + k / 20, L)[0]))
        self.assertGreater(max(lv) - min(lv), 0.1)            # a slow breath is not held flat

    def test_the_override_lets_moving_settings_flash(self):
        n, sc = worst_second({"effect": "strobe_pro", "params": {**LONG, "unsafe_ok": True}, "mod": {"intensity": sq(9)}})
        self.assertGreater(n, 6)
        self.assertEqual(len(S.fast_layers(sc)), 1)          # and the house says so (the banner)
        n, sc = worst_second({"effect": "strobe_pro", "params": {**LONG, "unsafe_ok": True}, "mod": {"intensity": {"shape": "sine", "rate": 0.2, "depth": 1}}})
        self.assertEqual(S.fast_layers(sc), [])               # a slow breath isn't a fast strobe

    def test_an_old_strobe_extra_on_a_strobe_layer_is_held(self):
        fx = [{"type": "strobe", "params": {}}]
        for gm in (2.8, 1.0):
            n, sc = worst_second({"effect": "strobe_pro", "params": {"rate": 1, "duty": 0.95}, "fx": fx}, gamma=gm)
            self.assertLessEqual(n, 3, gm)
        self.assertEqual(S.fast_layers(sc), [])
        n, sc = worst_second({"effect": "strobe_pro", "params": {"rate": 1, "duty": 0.95, "unsafe_ok": True}, "fx": fx})
        self.assertGreater(n, 3)
        self.assertEqual(len(S.fast_layers(sc)), 1)
        for gm in (2.8, 1.0):
            n, _ = worst_second({"effect": "strobe_pro", "params": {"rate": 1, "duty": 0.95},
                                 "fx": [{"type": "adjust", "params": {}, "mod": {"brightness": sq(9)}}]}, gamma=gm)
            self.assertLessEqual(n, 3, gm)

    def test_settings_that_dont_move_draw_as_before(self):
        for params in (LONG, WHITE_BG, {"rate": 3, "attack": 100, "decay": 300, "pattern": "parts in turn"}):
            a = play(params, secs=3)[2]
            b = play(params, secs=3, layers=[{"effect": "strobe_pro", "params": params, "fx": [{"type": "hue", "params": {}}],
                                              "mod": {"_opacity": {"shape": "sine", "rate": 0.01, "depth": 0}}}])[2]
            self.assertEqual(a, b)

    def test_risk_counts_moving_brightness_and_old_strobe_extras(self):
        self.assertTrue(S.risky({"rate": 2}, mods={"intensity": sq(5)}))
        self.assertTrue(S.risky({"rate": 2}, mods={"bg_level": {"source": "kick", "depth": 1}}))
        self.assertTrue(S.risky({"rate": 2}, mods={"_opacity": {"shape": "square", "sync": True, "beats": 0.25}}, bpm=120))
        self.assertFalse(S.risky({"rate": 2}, mods={"intensity": {"shape": "sine", "rate": 0.2}}))
        self.assertFalse(S.risky({"rate": 2}, mods={"seed": sq(9)}))
        self.assertTrue(S.risky({"rate": 2}, units=[{"type": "strobe", "params": {}}]))
        self.assertFalse(S.risky({"rate": 2}, units=[{"type": "strobe", "params": {"rate": 2}}]))
        self.assertTrue(S.risky({"rate": 2}, units=[{"type": "strobe", "params": {"rate": 2}, "enabled": True, "mod": {"rate": sq(1)}}]))


class EveryLookOnTheHouse(unittest.TestCase):
    """The "fast strobe" banner and Make it safe see every look on the house: a show cue on
    one part (only on), the look fading out, overlays, and the real tempo."""

    def engine(self):
        from goveelights.engine import Engine

        class Out:
            def send(self, *a, **k):
                pass

            def close(self):
                pass
        L = house()
        return Engine(L, Out(), fps=20), L

    def test_a_cue_on_one_part(self):
        e, L = self.engine()
        e.set_scene(Scene.from_dict({"layers": [{"effect": "solid", "params": {}}]}))
        e.set_scene(Scene.from_dict(FAST), 0.0, only=L.runs[0].name)
        self.assertEqual(type(e.scene).__name__, "OnlyOn")
        self.assertEqual(len(S.fast_layers(S.on_the_house(e))), 1)
        self.assertEqual(S.make_safe_live(S.on_the_house(e)), 1)
        self.assertEqual(S.fast_layers(S.on_the_house(e)), [])

    def test_the_look_fading_out_and_overlays(self):
        e, L = self.engine()
        e.set_scene(Scene.from_dict(FAST))
        e.set_scene(Scene.from_dict({"layers": [{"effect": "solid", "params": {}}]}), 5.0)
        self.assertIsNotNone(e._prev)
        self.assertEqual(len(S.fast_layers(S.on_the_house(e))), 1)
        self.assertEqual(S.make_safe_live(S.on_the_house(e)), 1)
        e._prev = None
        e.overlays["x"] = (Scene.from_dict(FAST), "add", 1.0)
        self.assertEqual(len(S.fast_layers(S.on_the_house(e))), 1)

    def test_to_the_beat_at_a_fast_tempo(self):
        beat = {"layers": [{"effect": "strobe_pro", "params": {"sync": "to the beat", "per_beat": "1", "unsafe_ok": True}}]}
        sc = Scene.from_dict(beat)
        self.assertEqual(S.fast_layers(sc, 120), [])
        self.assertEqual(len(S.fast_layers(sc, 200)), 1)
        e, L = self.engine()
        e.set_scene(sc)
        e.master["bpm"] = 200.0
        self.assertEqual(len(S.fast_layers(S.on_the_house(e), S.house_bpm(e))), 1)


class PreviewsDontResetTheLimit(unittest.TestCase):
    def test_a_tile_drawn_between_frames_keeps_two_layers_counted_together(self):
        from goveelights import thumbs
        two = [{"effect": "strobe_pro", "params": {"rate": 3}},
               {"effect": "strobe_pro", "params": {"rate": 3, "pattern": "odd and even bulbs"}, "blend": "add"}]
        L = house()
        sc = Scene.from_dict({"layers": two})
        job = thumbs.tile({"scene": {"layers": [{"effect": "strobe_pro", "params": {"rate": 3}}]}, "look": {},
                           "frames": 200, "fps": 8.0, "warm": True}, L, {})
        starts = []
        for k in range(100):
            t = 500 + k / 20
            sc.render(t, L)
            starts += [t for lay in sc.layers if lay.state.get("last") == t]
            next(job, None)
        self.assertLessEqual(most_in_a_second(starts), 3)
        self.assertGreater(len(starts), 8)

    def test_a_new_look_from_its_own_start_isnt_held_by_an_earlier_one(self):
        a, b, d = (json.loads((ROOT / "presets" / f"{p}.json").read_text())
                   for p in ("beat-party-strobe", "colour-burst-strobe", "slow-white-strobe"))
        def run(L, d=d):
            sc = Scene.from_dict(d)
            return [sc.render(k * 0.5, L) for k in range(4)]
        L = house()
        run(L, a)                                           # two earlier looks, each drawn 0 to 1.5 s
        run(L, b)
        self.assertEqual(run(L), run(house()))


if __name__ == "__main__":
    unittest.main()
