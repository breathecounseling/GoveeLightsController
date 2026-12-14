"""Scenes are checked once, when they are read or saved (scene.Layer.__post_init__,
Scene.from_dict, modulation.check): anything that would fail while the lights play is
refused with a plain message (ValueError, which the app shows as it is), strength out of
range is clamped, and whatever is accepted renders. Before, a layer with "opacity": "x" or a
moving setting with "rate": "fast" was accepted and then failed on every frame, 20 log
lines a second."""
import json
import logging
import math
import random
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_rack import house  # noqa: E402

from goveelights import effects_ext  # noqa: E402,F401
from goveelights.controller import PresetStore  # noqa: E402
from goveelights.scene import MAX_LAYERS, Scene  # noqa: E402

SOLID = {"effect": "solid", "params": {"color": "#ff8000"}}


def scene(**layer):
    return {"name": "t", "layers": [{**SOLID, **layer}]}


class Refused(unittest.TestCase):
    def bad(self, d, *words):
        with self.assertRaises(ValueError) as cm:
            Scene.from_dict(d)
        msg = str(cm.exception)
        for w in words:
            self.assertIn(w, msg)
        self.assertNotIn("Traceback", msg)
        return msg

    def test_layer_fields(self):
        self.bad(scene(opacity="x"), "How strong", "opacity")
        self.bad(scene(opacity=True), "opacity")
        self.bad(scene(opacity=float("nan")), "opacity")
        self.bad(scene(opacity=None), "opacity")
        self.bad(scene(target=5), "Where it plays")
        self.bad(scene(target=["Peak", 3]), "Where it plays")
        self.bad(scene(enabled="no"), "On or off (enabled)")
        self.bad(scene(params=["#fff"]), "settings")
        self.bad(scene(blend="glow"), "blend")
        self.bad(scene(effect="nope"), "unknown effect")
        self.bad(scene(effect=["solid"]), "unknown effect")
        self.bad(scene(palette=7), "palette")
        self.bad({"layers": [{"params": {}}]}, "layer 1 needs an effect")

    def test_scene_fields(self):
        self.bad({"layers": "solid"}, "layers")
        self.bad({"layers": [SOLID, "comet"]}, "layers")
        self.bad({"layers": [SOLID], "brightness": "bright"}, "brightness")
        self.bad({"layers": [SOLID], "brightness": None}, "brightness")
        self.bad({"layers": [SOLID], "tags": "Party"}, "tags")
        self.bad({"layers": [SOLID] * (MAX_LAYERS + 1)}, f"at most {MAX_LAYERS} layers")
        self.bad({"layers": [SOLID], "length_s": 0}, "length")
        self.bad({"layers": [SOLID], "length_s": "10"}, "length")
        self.bad([SOLID], "must be an object")

    def test_moving_settings(self):
        self.bad(scene(mod=[1]), "moving settings must be an object")
        self.bad(scene(mod={"speed": 3}), "must be an object")
        self.bad(scene(mod={"speed": {"source": "radio"}}), "isn't something it can follow")
        self.bad(scene(mod={"speed": {"shape": "zigzag"}}), "shape")
        self.bad(scene(mod={"speed": {"rate": "fast"}}), "rate must be a number")
        self.bad(scene(mod={"speed": {"depth": float("inf")}}), "depth must be a number")
        self.bad(scene(mod={"speed": {"sync": "yes"}}), "true or false")
        self.bad(scene(mod={"_glow": {}}), "isn't a setting that can move")
        self.bad(scene(mod={"_opacity": {"rate": None}}), "How strong")
        self.bad(scene(fx=[{"type": "glow", "mod": {"amount": {"beats": "four"}}}]), "beats must be a number")

    def test_extras(self):
        self.bad(scene(fx={"type": "glow"}), "extras")
        self.bad(scene(fx=["glow"]), "extras")
        self.bad(scene(fx=[{"type": "sparkles"}]), "unknown fx")
        self.bad(scene(fx=[{"type": "glow", "params": [0.5]}]), "settings")
        self.bad(scene(fx=[{"type": "glow", "enabled": "off"}]), "true or false")

    def test_life(self):
        self.bad(scene(life=10), "when it plays")
        self.bad(scene(life={"start": 3}), "isn't a setting here")
        self.bad(scene(life={"start_s": -1}), "start_s")
        self.bad(scene(life={"fade_in_s": "10"}), "fade_in_s must be a number")
        self.bad(scene(life={"hold_s": 1e9}), "hold_s")
        self.bad(scene(life={"after": True}), "after")
        self.bad(scene(life={"after": -1}), "after")


class Accepted(unittest.TestCase):
    def test_strength_is_clamped_and_in_range_values_are_kept_as_given(self):
        L = Scene.from_dict({"brightness": 3, "layers": [{**SOLID, "opacity": 1.7}, {**SOLID, "opacity": -0.2},
                                                          {**SOLID, "opacity": 1}]})
        self.assertEqual(L.brightness, 1.0)
        self.assertEqual([x.opacity for x in L.layers], [1.0, 0.0, 1])
        self.assertIsInstance(L.layers[2].opacity, int)                # kept: the saved bytes don't change
        self.assertEqual(Scene.from_dict({"brightness": -1, "layers": []}).brightness, 0.0)

    def test_nulls_mean_the_defaults(self):
        sc = Scene.from_dict({"layers": [{**SOLID, "params": None, "mod": None, "fx": None, "palette": None,
                                          "target": None, "life": None}]})
        self.assertEqual(sc.layers[0].target, "all")
        sc.render(0.0, house())

    def test_hold_null_means_for_good(self):
        Scene.from_dict(scene(life={"start_s": 1, "fade_in_s": 2, "hold_s": None}))

    def test_every_preset_still_loads(self):
        for f in sorted((Path(__file__).resolve().parent.parent / "presets").glob("*.json")):
            Scene.from_dict(json.loads(f.read_text(encoding="utf-8-sig")))


JUNK = ["x", "", None, True, False, -1, 0, 0.5, 2.5, 1e12, float("nan"), float("inf"), [], [1, "a"], {},
        {"a": 1}, "#zzzzzz", "#00ff00", "Peak", ["Peak", "Eaves"]]
KEYS = ["opacity", "target", "enabled", "blend", "palette", "params", "mod", "fx", "life", "effect"]


class Fuzz(unittest.TestCase):
    def test_refused_in_words_or_renders(self):
        """Random junk in every field: from_dict either refuses it with a ValueError or the
        scene renders (no other exception, now or on a later frame)."""
        rnd = random.Random(7)
        L = house()
        base = [{"effect": "comet", "params": {"speed": 20}, "mod": {"tail": {"shape": "sine", "rate": 0.2}}},
                {"effect": "glitter", "blend": "add", "fx": [{"type": "glow"}]},
                {"effect": "path", "params": {"route": ["Eaves", "Peak"]}, "life": {"start_s": 0.1, "fade_in_s": 1}}]
        refused = played = 0
        for k in range(600):
            layers = json.loads(json.dumps(base))
            for _ in range(rnd.randint(1, 3)):
                Lr = rnd.choice(layers)
                key = rnd.choice(KEYS + ["param", "modspec", "lifekey", "fxparam"])
                v = rnd.choice(JUNK)
                if key == "param" and isinstance(Lr.get("params", {}), dict):
                    Lr.setdefault("params", {})[rnd.choice(["speed", "tail", "route", "colors", "travel_s"])] = v
                elif key == "param":
                    continue
                elif key == "modspec":
                    Lr["mod"] = {rnd.choice(["tail", "speed", "_opacity"]): {rnd.choice(
                        ["shape", "rate", "depth", "source", "sync", "beats", "phase", "decay"]): v}}
                elif key == "lifekey":
                    Lr["life"] = {rnd.choice(["start_s", "fade_in_s", "hold_s", "fade_out_s", "after"]): v}
                elif key == "fxparam":
                    Lr["fx"] = [{"type": "glow", "params": {"amount": v}}]
                else:
                    Lr[key] = v
            d = {"layers": layers}
            if rnd.random() < 0.2:
                d["length_s"] = rnd.choice(JUNK)
            try:
                sc = Scene.from_dict(d)
            except ValueError:
                refused += 1
                continue
            for f in range(3):
                cols = sc.render(k + f * 0.05, L)
                self.assertEqual(len(cols), L.n)
                self.assertTrue(all(0.0 <= c <= 1.0 for px in cols for c in px), d)
            played += 1
        self.assertGreater(refused, 50)
        self.assertGreater(played, 50)


class AtSave(unittest.TestCase):
    def test_store_refuses_with_the_message(self):
        with tempfile.TemporaryDirectory() as d:
            st = PresetStore(Path(d) / "built", user=Path(d) / "user")
            with self.assertRaises(ValueError) as cm:
                st.save({"name": "Bad", "layers": [{**SOLID, "opacity": "x"}]})
            self.assertIn("How strong", str(cm.exception))
            self.assertEqual(list((Path(d) / "user").glob("*.json")) if (Path(d) / "user").exists() else [], [])

    def test_the_app_says_why_and_the_engine_never_sees_it(self):
        from datetime import datetime
        from test_integration import Rig
        from goveelights.app_server import Server, make_handler
        from goveelights.auth import Auth
        r = Rig(self, datetime(2026, 12, 10, 19, 0).astimezone(), {"schedule": {"enabled": False}})
        ctl = r.ctl
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        srv = Server(("127.0.0.1", 0), make_handler(ctl, lambda: None, Auth(Path(tmp) / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        url = f"http://127.0.0.1:{srv.server_address[1]}/api/"
        ctl.play_preset("candy-cane", fade=0)
        before = ctl.engine.scene

        def post(path, body):
            req = urllib.request.Request(url + path, json.dumps(body).encode(), {"Content-Type": "application/json",
                                                                                 "X-Requested-With": "lights"})
            try:
                with urllib.request.urlopen(req, timeout=10) as f:
                    return f.status, json.loads(f.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        bad = {"name": "Bad", "layers": [{"effect": "comet", "mod": {"speed": {"rate": "fast"}}}]}
        for path, body in (("scene", {"scene": bad}), ("preset/save", {"scene": bad})):
            code, out = post(path, body)
            self.assertEqual(code, 400, out)
            self.assertIn("rate must be a number", out["error"])
        self.assertIs(ctl.engine.scene, before)
        # nothing logged per frame: a few hundred frames of what is playing, no errors
        with self.assertLogs("goveelights", logging.WARNING) as cm:
            logging.getLogger("goveelights").warning("start")
            for k in range(200):
                ctl.engine.render(k * 0.05)
        self.assertEqual(len(cm.output), 1, cm.output)


if __name__ == "__main__":
    unittest.main()
