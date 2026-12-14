"""Every colour an effect draws is a setting (a Tone, kind "color" or "colors"): each effect
outside Utility has at least one colour setting; each new colour setting really changes what
is drawn; at its default (or untouched) every effect draws exactly what it drew before the
settings existed; and a palette applied to a scene leaves these extra colours alone."""
import datetime as _dt
import hashlib
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from goveelights import addrun, livedata  # noqa: E402
from goveelights.color import hex_to_rgb  # noqa: E402
from goveelights.effects import EFFECTS, RAINBOW, Tone  # noqa: E402
from goveelights.effects_ext import dusk_depth, light_craft, night_sky  # noqa: E402
from goveelights.legacy_defaults import LEGACY_DEFAULTS  # noqa: E402
from goveelights.scene import Scene, apply_palette  # noqa: E402
from preview import house_layout  # noqa: E402

OWNER = ROOT / "layouts" / "house.json"
FROZEN = 1796940000.0
SKIP = {"peak_picture"}            # retired: draws a picture, not colours
HAS_LEGACY = all(v is not None for v in LEGACY_DEFAULTS.values())

# What every effect drew at its defaults on the owner house + Tip, 80 frames 0.25 s apart,
# recorded from the code before any colour became a setting (8-bit, Linux, America/Denver).
DEFAULT_FRAMES = {
    "advent": "e7708bc8dbaa071b", "alternate": "bf3252eae08fbf21", "aurora": "1c1af1a66858b521",
    "ball_drop": "50a0b42eebd5e788", "beat_chase": "29b9ce5be2b96e30", "breathe": "0b821385cbbd66a2",
    "build_drop": "61faa4b4a2d34d1d", "bursts": "2f4cdb6285a1a249", "call_response": "3e6b0126d4da23a4",
    "candlelight": "5d8341560143749a", "candy_cane": "3c397e4b0bd42a4f", "chase": "8a1055bf2409481d",
    "chimes": "be1de9d763ed64c8", "coaster": "b2e7c12569126673", "colour_ripple": "d120d819e1245828",
    "comet": "2ed0e132f23359de", "countdown": "c346342fe7192681", "digits": "c0a0ca1ac3bbef2c",
    "dusk": "00b83384672e2d64", "embers": "742e5e109764c52d", "falling_star": "ba101ca58a888730",
    "fan": "b142cd408c603a39", "fire": "699529a6b899b524", "fireflies": "8b1a56441d7be158",
    "fireworks": "e565c24953628008", "fizz": "dcb95787c56d6e31", "flag": "3de76ee5d610d322",
    "floaters": "841fabe1d308898f", "flurry": "ee6a872cc799e7db", "fuse": "9947c2de0b71eb37",
    "gallery": "d425478f560e64d4", "galton": "9018f41fdc2c0799", "gift_wrap": "a1918efcad48b1b2",
    "glitter": "a6493e9e5fcd2147", "gradient": "4133a9efda3a7c0e", "heartbeat": "852732dd4a65f44e",
    "house_hit": "8f26b4c96bc95809", "icicles": "f2f6f43d6c3287f6", "in_step": "e579a987ce823b4d",
    "lamplighter": "1880c86e91e6a4c0", "lightning": "aa18a0953d828493", "mapcode": "0639f11d9aa8a1be",
    "meet_at_apex": "c6b02681f6d4c0eb", "music_rows": "4ab1758f5bebc674", "off": "c8dad7efb8870710",
    "paint": "c8dad7efb8870710", "peak_picture": "d458cbaa1a8a5531", "peak_text": "68087f39eedfb329",
    "peal": "cf84cb3c4790e490", "pendulum_wave": "1995d1ab63fbd9e6", "picture": "ca0f1e6e7f7390ff",
    "plasma": "47628ced2993c057", "pour": "4f0e3d3fc1759fa3", "power_cut": "ec64150b7256d10b",
    "presents": "bd54bff418d8fdcd", "rain": "3ef86432f4e0bd9a", "rainbow": "88c7397135f79226",
    "resonance": "fade918040e37292", "ripple": "b0f2d8a9a01e59b1", "salvo": "d7c7e101b322b688",
    "scanner": "11f67af6a74f3a48", "searchlights": "6568760a9150e2d5", "sequins": "2ba21c4df276d4cb",
    "shimmer": "da6af37b3ca638ed", "signal_fire": "1129538f36fbbdfe", "sleigh": "39a728f033cf64f9",
    "sleigh_tour": "8c62fb74ca1f9558", "snowdrift": "8580288e0e6c7baa", "snowfall": "049a5528c250e5bb",
    "solid": "0b74a8139f96e441", "sparkle": "51cee765e342ceaa", "stadium_wave": "8930e5d335ac7545",
    "starry_night": "c7ab62732906b2ef", "strings": "2dd3e69fb4ee8c7c", "sweep": "991ddf4050b8c304",
    "text": "aec2b81b91ef1aba", "tide": "e979f3ad9772ef30", "tree": "6904297b5b78192d",
    "tug_of_war": "46126b13786e467a", "twinkle": "f2112fbc7f702247", "veil": "c29ae5761b3e2410",
    "wave": "fe0b6f959bfd43cb", "wipe": "dfe3608caa376949",
}

# Settings that make a rarely drawn colour show within the test window; the key is the effect,
# or (effect, setting) for one colour only.
SHOW = {
    "chimes": {"preview": True}, ("chimes", "ping_colors"): {}, "dusk": {"demo": 20, "aurora": 1}, "fan": {"style": "sunset"},
    ("fan", "glint_color"): {}, "in_step": {"start_at": 0}, "ripple": {"sharpness": 1},
    "peak_text": {"text": "HI <3", "transition": "flash"}, "text": {"text": "HI <3"},
    "sleigh_tour": {"peak": "glitter wake"}, ("sleigh_tour", "moon_color"): {}, ("sleigh_tour", "santa_color"): {},
    "tree": {"ignite_flash": 1},
}


class _FixedDT(_dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return _dt.datetime(2026, 12, 10, 18, 0, tzinfo=tz) if tz else _dt.datetime(2026, 12, 10, 18, 0)


def tones():
    return [(n, p) for n in sorted(EFFECTS) for p in EFFECTS[n].params if isinstance(p, Tone)]


def other(p):
    return "#00ff00" if p.kind == "color" else ["#00ff00"] * len(p.default)


class _House(unittest.TestCase):
    def setUp(self):
        self._tz = __import__("os").environ.get("TZ")
        __import__("os").environ["TZ"] = "America/Denver"
        time.tzset()
        self.L = addrun.layout_with_tip(house_layout(OWNER))
        home, games = livedata.LIVE.get("home"), livedata.LIVE.get("games")
        self.addCleanup(livedata.LIVE.update, {"home": home, "games": games})
        livedata.LIVE["games"] = {}
        livedata.set_home((LEGACY_DEFAULTS["schedule.lat"], LEGACY_DEFAULTS["schedule.lon"]))
        for p in (mock.patch("time.time", return_value=FROZEN),
                  mock.patch.object(night_sky, "_today", lambda: _dt.date(2026, 12, 10)),
                  mock.patch.object(dusk_depth, "datetime", _FixedDT)):
            p.start()
            self.addCleanup(p.stop)
        dusk_depth._memo.__dict__.clear()

    def tearDown(self):
        import os
        if self._tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = self._tz
        time.tzset()


class EveryEffectHasColours(unittest.TestCase):
    def test_every_drawing_effect_has_a_colour_setting(self):
        bare = [n for n, e in EFFECTS.items() if n not in SKIP and e.group != "Utility"
                and not any(p.kind in ("color", "colors", "pixels") for p in e.params)]
        self.assertEqual(bare, [])

    def test_new_colours_come_last_with_plain_labels(self):
        for n, e in EFFECTS.items():
            kinds = [isinstance(p, Tone) for p in e.params]
            if True in kinds:
                self.assertEqual(kinds, sorted(kinds), f"{n}: colour settings are appended after the old ones")
            names = [p.name for p in e.params]
            self.assertEqual(len(names), len(set(names)), n)
        for n, p in tones():
            self.assertIn(p.kind, ("color", "colors"))
            self.assertTrue(p.label and p.label[0].isupper() and "_" not in p.label, (n, p.label))
            self.assertNotIn("_exact", p.to_dict())
            self.assertTrue(p.to_dict()["keeps_palette"])

    def test_untouched_and_default_resolve_the_same(self):
        for n, p in tones():
            e = EFFECTS[n]
            self.assertEqual(e.resolve({})[p.name], e.resolve({p.name: p.default})[p.name], (n, p.name))


@unittest.skipUnless(OWNER.exists() and HAS_LEGACY, "the owner's layout is not in this copy")
class ColoursChangeTheFrames(_House):
    def test_each_colour_setting_changes_what_is_drawn(self):
        # a quarter past six local, so the chimes' quarter pings are due
        q = time.mktime((2026, 12, 10, 18, 14, 58, 0, 0, -1))
        dead = []
        with mock.patch.object(light_craft, "_now", lambda: q + (time.time() - FROZEN)):
            for n, p in tones():
                extra = SHOW.get((n, p.name), SHOW.get(n, {}))
                a = Scene.from_dict({"name": n, "layers": [{"effect": n, "params": dict(extra)}]})
                b = Scene.from_dict({"name": n, "layers": [{"effect": n, "params": {**extra, p.name: other(p)}}]})
                if not any(a.render(k / 4, self.L) != b.render(k / 4, self.L) for k in range(400)):
                    dead.append(f"{n}.{p.name}")
        self.assertEqual(dead, [])

    def test_rainbow_takes_its_own_colours(self):
        a = Scene.from_dict({"name": "r", "layers": [{"effect": "rainbow", "params": {}}]})
        b = Scene.from_dict({"name": "r", "layers": [{"effect": "rainbow", "params": {"colors": ["#ff0000", "#0000ff"]}}]})
        fa, fb = a.render(1.0, self.L), b.render(1.0, self.L)
        self.assertNotEqual(fa, fb)
        self.assertTrue(all(abs(c[1]) < 1e-9 for c in fb), "red to blue holds no green")


@unittest.skipUnless(OWNER.exists() and HAS_LEGACY, "the owner's layout is not in this copy")
@unittest.skipUnless(sys.platform.startswith("linux"), "the frames were recorded on Linux")
class DefaultsDrawWhatTheyDidBefore(_House):
    def test_every_effect_at_defaults_matches_the_recorded_frames(self):
        got = {}
        for n in sorted(DEFAULT_FRAMES):
            dusk_depth._memo.__dict__.clear()
            sc = Scene.from_dict({"name": n, "layers": [{"effect": n, "params": {}}]})
            hh = hashlib.sha256()
            for k in range(80):
                hh.update(bytes(min(255, max(0, int(c * 255 + .5))) for px in sc.render(k / 4, self.L) for c in px))
            got[n] = hh.hexdigest()[:16]
        self.assertEqual({k: v for k, v in got.items() if v != DEFAULT_FRAMES[k]}, {})
        self.assertEqual(set(DEFAULT_FRAMES) - set(EFFECTS), set())

    def test_typing_the_default_colour_draws_the_same(self):
        for n in sorted({n for n, _ in tones()}):
            P = {p.name: p.default for p in EFFECTS[n].params if isinstance(p, Tone)}
            a = Scene.from_dict({"name": n, "layers": [{"effect": n, "params": {}}]})
            b = Scene.from_dict({"name": n, "layers": [{"effect": n, "params": P}]})
            for k in range(0, 80, 8):
                self.assertEqual(a.render(k / 4, self.L), b.render(k / 4, self.L), n)


class PalettesLeaveTheExtraColours(unittest.TestCase):
    def test_a_palette_restyles_the_main_colours_only(self):
        pal = [hex_to_rgb("#123456"), hex_to_rgb("#654321")]
        for n in ("fireworks", "rainbow", "gallery", "tree"):
            fx = EFFECTS[n]
            P = fx.resolve({})
            before = dict(P)
            apply_palette(fx, P, pal)
            for p in fx.params:
                if isinstance(p, Tone):
                    self.assertIs(P[p.name], before[p.name], (n, p.name))
        P = EFFECTS["fireworks"].resolve({})
        apply_palette(EFFECTS["fireworks"], P, pal)
        self.assertEqual(P["colors"], pal)              # the main colours still follow the palette
        self.assertEqual(EFFECTS["rainbow"].resolve({})["colors"], RAINBOW)


class BadColourValuesFallBack(unittest.TestCase):
    """A colour sent as null, a number list or a number (a bad API post, a hand-edited preset)
    falls back to the default instead of stopping the lights."""
    BAD = (None, [1, 2, 3], 5, {"a": 1})

    def test_every_colour_setting_survives_a_bad_value(self):
        for n, e in EFFECTS.items():
            want = e.resolve({})
            for p in e.params:
                if p.kind not in ("color", "colors"):
                    continue
                for bad in self.BAD:
                    if p.kind == "colors" and bad is None:
                        continue                                 # an empty list already means the default
                    vals = [bad] if p.kind == "colors" else bad
                    with self.subTest(effect=n, setting=p.name, value=vals):
                        self.assertEqual(e.resolve({p.name: vals})[p.name], want[p.name])

    def test_tone_passes_other_param_fields_through(self):
        t = Tone("x", "#ffffff", "X", help="h", step=0.5)
        self.assertEqual((t.kind, t.default, t.label, t.help, t.step), ("color", "#ffffff", "X", "h", 0.5))
        self.assertTrue(t.to_dict()["keeps_palette"])


if __name__ == "__main__":
    unittest.main()
