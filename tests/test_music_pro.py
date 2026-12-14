"""Concert-grade music sync (Track B): the richer /api/beat updates, song maps and the
song clock, per-source offsets and Tap along, the new modulation sources, the music_pro
effects and the music map, the new presets, and the endpoints.

The owner, Dec 2026: "build a professional grade music sync system ... based on waveform
and frequency so different parts of the house react to bass, strings, vocal... However
the pros do it."
"""
from __future__ import annotations

import json
import math
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(ROOT / "tools"))
from test_integration import Rig  # noqa: E402

from goveelights import addrun  # noqa: E402
from goveelights import audio as A  # noqa: E402
from goveelights import modulation  # noqa: E402
from goveelights.app_server import Server, make_handler  # noqa: E402
from goveelights.auth import Auth  # noqa: E402
from goveelights.effects import EFFECTS  # noqa: E402
from goveelights.effects_ext import music_pro as M  # noqa: E402
from goveelights.fx import Ctx  # noqa: E402
from goveelights.scene import Scene  # noqa: E402
from goveelights import effect_blurbs  # noqa: E402

from preview import house_layout  # noqa: E402

OWNER = ROOT / "layouts" / "house.json"
SNAP_KEYS = {"level", "bass", "beat_age", "phase", "bpm", "presence", "bands", "kick_age", "snare_age", "hat_age",
             "kick", "snare", "hat", "vocal", "harmonic", "percussive", "bright", "energy", "chroma", "key",
             "section_age", "drop_age", "source"}
NEW_EFFECTS = ["music_map", "spectrum", "kick_bloom", "vocal_glow", "string_swell", "hat_sparkle", "snare_snap",
               "drop_hit", "chroma_wash"]
NEW_PRESETS = ["concert-whole-band", "concert-bass-drop", "concert-vocals-out-front", "concert-strings-and-sparkle",
               "spectrum-on-the-eaves", "dance-party-pro"]
FRAME_BUDGET_MS = 3.0


def tipped():
    return addrun.layout_with_tip(house_layout(OWNER))


def song_map(duration=10.0, fps=50, bpm=120.0, name="Test song"):
    """A small, exact song map: energy ramps 0..1 over the song, bands[k] = k/10 + frame
    number % 2 * 0.05, a beat every 0.5 s, kicks on the beats, snares on 2 and 4, hats on
    the eighths, a drop at 6 s."""
    n = int(round(duration * fps))
    per = 60.0 / bpm
    beats = [round(k * per, 4) for k in range(int(duration / per) + 1) if k * per <= duration]
    return {"name": name, "duration": duration, "fps": fps,
            "frames": {"bands": [[round(k / 10 + (f % 2) * 0.05, 3) for k in range(8)] for f in range(n)],
                       "vocal": [0.5] * n, "harmonic": [round(f / n, 4) for f in range(n)], "percussive": [0.3] * n,
                       "bright": [0.4] * n, "energy": [round(f / n, 4) for f in range(n)],
                       "chroma": [[1.0 if k in (0, 4, 7) else 0.1 for k in range(12)] for _ in range(n)]},
            "beats": beats, "downbeats": beats[::4], "bpm": bpm,
            "hits": {"kick": [[b, 0.9] for b in beats], "snare": [[b, 0.8] for b in beats[1::2]],
                     "hat": [[round(k * per / 2, 4), 0.5] for k in range(int(duration / per * 2))]},
            "sections": [{"start": 0.0, "energy": 0.3}, {"start": round(duration * 0.4, 3), "energy": 0.8}],
            "drops": [round(duration * 0.6, 3)], "key": 0}


def scripted(**kw):
    """An audio dict with nothing in it but what's given (presence 1)."""
    d = dict(M._STILL)
    d.update(presence=1.0, level=0.0, bass=0.0, bands=(0.0,) * 8, vocal=0.0, harmonic=0.0, percussive=0.0,
             bright=0.0, energy=0.0, source="mic", bpm=120.0, phase=0.0, beat_age=0.3)
    d.update(kw)
    return d


# ====================================================================== the update
class Updates(unittest.TestCase):
    def test_bad_updates_are_refused_in_plain_words(self):
        s = A.AudioState(clock=lambda: 10.0)
        ok = {"level": 0.5, "bass": 0.5}
        for extra, words in (({"source": "radio"}, "source must be mic, pc or song"),
                             ({"bands": [0.1] * 7}, "bands must be a list of 8 numbers"),
                             ({"bands": [0.1] * 7 + [float("nan")]}, "bands must be a list of 8 numbers"),
                             ({"bands": [0.1] * 7 + [True]}, "bands must be a list of 8 numbers"),
                             ({"chroma": [0.1] * 11}, "chroma must be a list of 12 numbers"),
                             ({"key": 12}, "key must be a whole number"),
                             ({"key": True}, "key must be a whole number"),
                             ({"kick": "big"}, "kick must be a number"),
                             ({"kick": 0.5, "kick_ago": 4000}, "kick_ago must be between"),
                             ({"vocal": float("inf")}, "vocal must be a number"),
                             ({"section": 1.5}, "section must be a whole number"),
                             ({"drop": 1}, "drop must be true or false")):
            with self.subTest(extra=extra):
                with self.assertRaises(ValueError) as cm:
                    s.update({**ok, **extra}, client="p")
                self.assertIn(words, str(cm.exception))
        self.assertEqual(s.sources, {})                      # nothing taken from a bad update

    def test_levels_are_clamped(self):
        s = A.AudioState(clock=lambda: 10.0)
        s.offset = 0.0
        s.update({"level": 0.5, "bass": 0.5, "vocal": 1.7, "bands": [2, -1, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5]}, now=10.0)
        a = s.snapshot(10.0)
        self.assertEqual(a["vocal"], 1.0)
        self.assertEqual(a["bands"][:2], (1.0, 0.0))

    def test_an_older_phone_still_gives_every_key(self):
        s = A.AudioState(clock=lambda: 10.0)
        s.update({"level": 0.6, "bass": 0.8, "bpm": 120, "phase": 0.0}, now=10.0)
        a = s.snapshot(10.1)
        self.assertTrue(SNAP_KEYS <= set(a), SNAP_KEYS - set(a))
        self.assertEqual(len(a["bands"]), 8)
        self.assertEqual(len(a["chroma"]), 12)
        self.assertIsNone(a["key"])
        self.assertEqual(a["source"], "mic")
        self.assertAlmostEqual(a["kick_age"], a["beat_age"])        # its beats are the kicks
        self.assertAlmostEqual(a["kick"], 0.8)
        self.assertEqual(a["snare_age"], A.NO_BEAT)
        self.assertGreater(a["bands"][1], a["bands"][7])          # the bass band from its bass
        for k in ("vocal", "harmonic", "percussive", "energy"):
            self.assertTrue(0.0 <= a[k] <= 1.0, k)
        # it can't hear singing or strings: those parts stay dark instead of following the
        # loudness, and basic() says so (the Music map tells the owner to reload that page)
        s.update({"level": 0.8, "bass": 0.9, "bpm": 120, "phase": 0.0, "beat": True}, now=10.2)
        a = s.snapshot(10.25)
        self.assertEqual((a["vocal"], a["harmonic"]), (0.0, 0.0))
        self.assertTrue(s.basic(10.25))
        from goveelights.effects_ext import music_pro
        m = music_pro.meters(a)
        self.assertEqual(m["Eaves"], 0.0, m)
        self.assertEqual(m["Peak"], 0.0, m)
        self.assertGreater(m["Accent"], 0.5, m)
        s.update({"level": 0.8, "bass": 0.9, "bands": [0.5] * 8, "vocal": 0.6}, now=10.3)    # the page reloaded
        self.assertFalse(s.basic(10.35))

    def test_a_newer_phone_hits_render_ahead_and_fade_with_presence(self):
        s = A.AudioState(clock=lambda: 10.0)
        s.offsets["pc"] = 0.1
        s.update({"level": 0.6, "bass": 0.8, "source": "pc", "bands": [0.9, 0.8, 0.5, 0.4, 0.3, 0.2, 0.1, 0.05],
                  "kick": 0.9, "kick_ago": 50, "snare": 0.0, "hat": 0.4, "hat_ago": 10, "vocal": 0.7, "harmonic": 0.2,
                  "percussive": 0.6, "bright": 0.3, "energy": 0.5, "chroma": [1, 0, 0, 0, 0.8, 0, 0, 0.6, 0, 0, 0, 0],
                  "key": 0, "section": 3, "rtt": 40}, now=10.0)
        a = s.snapshot(10.0)
        self.assertEqual(a["source"], "pc")
        # the kick was 50 ms before sending, 20 ms of network: 70 ms ago, shown 100 ms ahead (the PC's offset)
        self.assertAlmostEqual(a["kick_age"], 0.17, places=6)
        self.assertAlmostEqual(a["hat_age"], 0.13, places=6)
        self.assertEqual(a["snare_age"], A.NO_BEAT)               # strength 0: no snare
        self.assertAlmostEqual(a["kick"], 0.9)
        self.assertEqual(a["key"], 0)
        self.assertEqual(a["section_age"], A.NO_BEAT)             # the first counter isn't a change
        s.update({"level": 0.6, "bass": 0.8, "section": 4, "drop": True}, now=11.0)
        a = s.snapshot(11.0)
        self.assertAlmostEqual(a["section_age"], 0.1, places=6)
        self.assertAlmostEqual(a["drop_age"], 0.1, places=6)
        a = s.snapshot(11.0 + A.HOLD + A.FADE / 2)                # fading out: levels with presence
        self.assertAlmostEqual(a["presence"], 0.5)
        self.assertAlmostEqual(a["vocal"], 0.35)
        self.assertAlmostEqual(a["bands"][0], 0.45)

    def test_kicks_on_the_grid_flash_on_the_beat_not_when_heard(self):
        """A kick reaches the lights ~0.1 s after it sounds; once kicks keep to the locked beat
        grid, the next one is shown on the grid's beat (rendered ahead like the beat), and a
        kick that stops is shown only once more."""
        s = A.AudioState()
        s.offsets["mic"] = 0.0
        base = {"level": 0.6, "bass": 0.7, "bpm": 120.0, "bands": [0.8] * 8, "source": "mic"}
        for k in range(6):                                   # kicks at 0, 0.5 ... 2.5, each heard 100 ms late
            t = k * 0.5 + 0.1
            s.update({**base, "phase": 0.2, "kick": 0.9, "kick_ago": 100}, now=t)
        a = s.snapshot(3.02)                                 # just after the grid's beat at 3.0: not heard yet
        self.assertAlmostEqual(a["kick_age"], 0.02, places=3)
        self.assertAlmostEqual(a["kick"], 0.9)
        s.update({**base, "phase": 0.2, "kick": 0.9, "kick_ago": 100}, now=3.1)    # heard: the same kick
        self.assertAlmostEqual(s.snapshot(3.12)["kick_age"], 0.12, places=3)
        s.update({**base, "phase": 0.6}, now=3.3)            # the drums stop: 3.5 is still due ...
        self.assertAlmostEqual(s.snapshot(3.52)["kick_age"], 0.02, places=3)
        s.update({**base, "phase": 0.2}, now=4.1)
        self.assertAlmostEqual(s.snapshot(4.02)["kick_age"], 1.02, places=3)   # ... 4.0 is not (the last heard: 3.0)
        # a kick on 1 and 3 (every other beat) is due two beats on
        s = A.AudioState()
        s.offsets["mic"] = 0.0
        for k in range(4):
            s.update({**base, "phase": 0.2, "kick": 0.9, "kick_ago": 100}, now=k * 1.0 + 0.1)
        self.assertAlmostEqual(s.snapshot(4.02)["kick_age"], 0.02, places=3)
        self.assertAlmostEqual(s.snapshot(3.52)["kick_age"], 0.52, places=3)   # not on the beat between
        # without a tempo, hits are shown when heard
        s = A.AudioState()
        s.offsets["mic"] = 0.0
        for k in range(4):
            s.update({"level": 0.6, "bass": 0.7, "bands": [0.8] * 8, "kick": 0.9, "kick_ago": 100}, now=k * 0.5 + 0.1)
        self.assertAlmostEqual(s.snapshot(2.02)["kick_age"], 0.52, places=3)   # the 2.0 kick only once heard

    def flashes(self, pattern, bars=4, per=0.5, late=0.1):
        """Kicks on the beats `pattern` (0..3) of each bar on a locked grid, reported `late`
        s late at 20 updates a second; snapshot() at 100 Hz; returns (kick times, times the
        lights start a kick flash)."""
        s = A.AudioState()
        s.offsets["mic"] = 0.07
        t0 = 100.0
        kicks = [t0 + b * 4 * per + k * per for b in range(bars) for k in pattern]
        flashes, prev, last, t = [], None, None, t0
        while t < t0 + bars * 4 * per:
            heard = [k for k in kicks if last is not None and last < k + late <= t]
            body = {"level": 0.5, "bass": 0.5, "bpm": 60 / per, "phase": ((t - t0) / per) % 1.0, "source": "mic",
                    "bands": [0.5] * 8, "kick": 1.0 if heard else 0}
            if heard:
                body["kick_ago"] = round((t - heard[-1]) * 1000)
            s.update(body, now=t, client="p")
            last = t
            for k in range(5):
                n = t + k * 0.01
                age = s.snapshot(n)["kick_age"]
                if prev is not None and age < prev - 0.02:
                    flashes.append(round(n + 0.07 - age - t0, 3))
                prev = age
            t += 0.05
        return [round(k - t0, 3) for k in kicks], sorted(set(flashes))

    def test_the_flywheel_follows_the_bar_pattern(self):
        """Only beats the pattern has get a flash before the kick is heard: a kick on 1 and 2,
        or on 1, 3 and 4, gets no flash on the beat after a pair (at most the one documented
        flash once the drums stop); four on the floor and 1-and-3 are flashed on the beat."""
        for pattern in ([0, 1], [0, 2, 3], [0, 2], [0, 1, 2, 3], [0]):
            kicks, fl = self.flashes(pattern)
            extra = [f for f in fl if min(abs(f - k) for k in kicks) > 0.08]
            self.assertLessEqual(len(extra), 1, (pattern, extra))
            for f in extra:                                  # only past the last kick
                self.assertGreater(f, kicks[-1], (pattern, extra))
            # every kick flashes, and once the pattern is known (bar 3 on) on the beat
            for k in kicks:
                self.assertTrue(any(abs(f - k) <= 0.12 for f in fl), (pattern, k, fl))
            for k in kicks:
                if k >= 4 * 0.5 * 2 + 0.01:
                    self.assertTrue(any(abs(f - k) <= 0.03 for f in fl), (pattern, k, fl))

    def test_no_drop_right_after_a_gap(self):
        """A drop that comes within 2 s of the phone saying it wasn't sure music was playing
        (the silence between two songs) is the next song starting, not a drop."""
        s = A.AudioState()
        base = {"level": 0.6, "bass": 0.7, "bpm": 120.0, "phase": 0.1, "bands": [0.8] * 8, "source": "mic"}
        s.update({**base, "music": 0.2}, now=10.0)
        s.update({**base, "music": 0.7, "drop": True}, now=11.0)
        self.assertEqual(s.snapshot(11.1)["drop_age"], A.NO_BEAT)
        s.update({**base, "music": 0.9, "drop": True}, now=12.5)
        self.assertAlmostEqual(s.snapshot(12.6)["drop_age"], 0.1 + s.offsets["mic"], places=6)

    def test_offsets_per_source(self):
        s = A.AudioState(clock=lambda: 10.0)
        s.offsets.update(mic=0.0, pc=0.2, song=0.0)
        s.update({"level": 0.5, "bass": 0.5, "bpm": 120, "phase": 0.0, "source": "mic"}, now=10.0, client="a")
        self.assertAlmostEqual(s.snapshot(10.0)["beat_age"], 0.0, places=6)
        s.clear()
        s.update({"level": 0.5, "bass": 0.5, "bpm": 120, "phase": 0.0, "source": "pc"}, now=10.0, client="b")
        self.assertAlmostEqual(s.snapshot(10.0)["beat_age"], 0.2, places=6)
        s.offset = 0.05                                       # the older single setting is the mic's
        self.assertEqual(s.offsets["mic"], 0.05)


# ====================================================================== synthetic
class Synthetic(unittest.TestCase):
    def old(self, t, bpm=120.0):
        """synthetic() as it was before the new keys: its values must not move."""
        per = 60.0 / bpm
        beat_age = t % per
        n = int(t // per)
        accent = 1.0 if n % 4 == 0 else 0.7
        kick = math.exp(-beat_age / 0.12) * accent
        swell = 0.55 + 0.35 * math.sin(2 * math.pi * t / (32 * per))
        return {"level": min(1.0, swell * (0.75 + 0.25 * kick)), "bass": min(1.0, 0.15 + 0.85 * kick),
                "beat_age": beat_age, "phase": beat_age / per, "bpm": bpm, "presence": 1.0}

    def test_old_keys_unchanged_new_keys_there(self):
        for k in range(400):
            t = k * 0.137
            a = A.synthetic(t, 124)
            self.assertEqual({x: a[x] for x in self.old(t, 124)}, self.old(t, 124))
            self.assertTrue(SNAP_KEYS <= set(a))

    def test_a_plausible_song(self):
        per = 0.5
        a = A.synthetic(0.01, 120)
        self.assertLess(a["kick_age"], 0.02)                  # kick on the beat
        self.assertEqual(a["snare_age"], A.NO_BEAT)           # no snare before beat 2
        self.assertAlmostEqual(A.synthetic(per + 0.01, 120)["snare_age"], 0.01, places=6)   # beat 2
        self.assertAlmostEqual(A.synthetic(2 * per + 0.01, 120)["snare_age"], per + 0.01, places=6)
        self.assertAlmostEqual(A.synthetic(per / 2 + 0.01, 120)["hat_age"], 0.01, places=6)  # the eighths
        sung = [A.synthetic(k * per, 120)["vocal"] for k in range(1, 12)]
        rest = [A.synthetic(k * per, 120)["vocal"] for k in range(12, 16)]
        self.assertGreater(min(sung), 0.5)
        self.assertEqual(max(rest), 0.0)                      # the fourth bar of a phrase rests
        chords = {A.synthetic(bar * 4 * per + 0.1, 120)["chroma"].index(1.0) for bar in range(4)}
        self.assertEqual(chords, {0, 7, 9, 5})                # C, G, A minor, F
        drop = A.SYN_PHRASE * per
        self.assertEqual(A.synthetic(drop - 0.1, 120)["drop_age"], A.NO_BEAT)
        self.assertAlmostEqual(A.synthetic(drop + 0.1, 120)["drop_age"], 0.1, places=6)
        self.assertAlmostEqual(A.synthetic(drop - 0.1, 120)["drop_next"], 0.1, places=6)


# ====================================================================== song maps
class SongMaps(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = A.SongStore(self.tmp / "user_songs")

    def test_bad_maps_are_refused_in_plain_words(self):
        good = song_map()
        cases = [({"name": ""}, "needs a name"), ({"duration": "long"}, "duration must be a number"),
                 ({"duration": 20.0}, "frames don't match its length"), ({"fps": 50.5}, "fps must be a whole number"),
                 ({"beats": [1.0, float("nan")]}, "beats must hold times"), ({"bpm": 900}, "bpm must be between"),
                 ({"key": 13}, "key must be a whole number"), ({"hits": {"kick": [[1.0]]}}, "hits.kick must be a list"),
                 ({"sections": "intro"}, "sections must be a list")]
        for change, words in cases:
            with self.subTest(change=change):
                with self.assertRaises(ValueError) as cm:
                    A.check_song({**good, **change})
                self.assertIn(words, str(cm.exception))
        bad = json.loads(json.dumps(good))
        bad["frames"]["vocal"][3] = None
        with self.assertRaises(ValueError) as cm:
            A.check_song(bad)
        self.assertIn("frames.vocal must hold numbers", str(cm.exception))
        bad = json.loads(json.dumps(good))
        bad["frames"]["bands"][3] = [0.1] * 7
        with self.assertRaises(ValueError):
            A.check_song(bad)
        # within 1 %: a frame short is fine
        ok = json.loads(json.dumps(good))
        for k in ok["frames"]:
            ok["frames"][k] = ok["frames"][k][:-1]
        self.assertEqual(len(A.check_song(ok)["frames"]["energy"]), 499)

    def test_store_save_list_get_delete(self):
        meta = self.store.save(song_map(name="Jingle Bell Rock!"))
        self.assertRegex(meta["id"], r"^jingle-bell-rock-[0-9a-f]{6}$")
        self.assertEqual(self.store.save(song_map(name="Jingle Bell Rock!"))["id"], meta["id"])   # same song, one file
        self.store.save(song_map(name="Another", duration=4.0))
        self.assertEqual([s["name"] for s in self.store.list()], ["Another", "Jingle Bell Rock!"])
        self.assertEqual(len(list((self.tmp / "user_songs").glob("*.tmp"))), 0)     # atomic writes leave nothing
        sm = self.store.get(meta["id"])
        self.assertEqual(sm.n, 500)
        self.assertTrue(self.store.delete(meta["id"]))
        self.assertFalse(self.store.delete(meta["id"]))
        with self.assertRaises(ValueError):
            self.store.get(meta["id"])
        for bad in ("../x", "", "A", "x/y"):
            with self.assertRaises(ValueError):
                self.store.get(bad)

    def test_too_big_is_refused(self):
        with mock.patch.object(A, "SONG_MAX_BYTES", 200_000), self.assertRaises(ValueError) as cm:
            self.store.save(song_map(duration=60.0))
        self.assertIn("too big", str(cm.exception))

    def test_kept_the_size_it_was_sent(self):
        """A song map is kept at about the size the browser sent (whole numbers stay ints:
        a 0 doesn't become 0.0), so the 8 MB cap means the same on both sides: a map sent
        just under it is taken."""
        m = song_map(duration=10.0)
        n = len(m["frames"]["energy"])
        m["frames"]["bands"] = [[0, 0.123, 0, 0.5, 1, 0, 0, 0.25] for _ in range(n)]
        m["frames"]["chroma"] = [[1, 0, 0, 0, 0.37, 0, 0, 0.62, 0, 0, 0, 0] for _ in range(n)]
        m["frames"]["vocal"] = [0] * n
        sent = len(json.dumps(m, separators=(",", ":")))
        with mock.patch.object(A, "SONG_MAX_BYTES", sent + 200):
            out = self.store.save(m)
        kept = (self.tmp / "user_songs" / f"{out['id']}.json").stat().st_size
        self.assertLessEqual(kept, sent + 200)

    def test_the_page_checks_the_same_size_and_length(self):
        """The page refuses a song before studying it if it is longer than always fits, and
        checks the map against the same cap before sending."""
        page = (ROOT / "goveelights" / "web" / "app.html").read_text(encoding="utf-8")
        self.assertIn(f"SONG_MAX_BYTES = {A.SONG_MAX_BYTES}", page)
        mins = int(page.split("SONG_MAX_MIN = ")[1].split(",")[0])
        self.assertLessEqual(mins * 60 * 7000, A.SONG_MAX_BYTES)       # ~6.5 kB a second, with room

    def test_lookup_at_a_position(self):
        sm = A.SongMap(A.check_song(song_map()), "t")
        f = sm.features(2.01)                       # frame 100 (even) and 101 (odd), half way
        self.assertAlmostEqual(f["bands"][3], 0.3 + 0.025, places=6)
        self.assertAlmostEqual(f["energy"], 100.5 / 500, places=4)
        self.assertAlmostEqual(f["kick_age"], 0.01, places=6)          # the kick at 2.0
        self.assertAlmostEqual(f["snare_age"], 0.51, places=6)         # snares at 1.5, 2.5
        self.assertAlmostEqual(f["hat_age"], 0.01, places=6)
        self.assertAlmostEqual(f["beat_age"], 0.01, places=6)
        self.assertAlmostEqual(f["phase"], 0.02, places=6)
        self.assertAlmostEqual(f["bpm"], 120.0)
        self.assertEqual(f["drop_age"], A.NO_BEAT)
        self.assertAlmostEqual(f["drop_next"], 3.99, places=6)
        self.assertAlmostEqual(f["section_age"], 2.01, places=6)
        self.assertAlmostEqual(sm.features(6.3)["drop_age"], 0.3, places=6)
        self.assertEqual(sm.features(6.3)["drop_next"], A.NO_BEAT)
        self.assertEqual(f["chroma"][0], 1.0)
        self.assertTrue(SNAP_KEYS <= set(f))
        self.assertIsNone(A.SongMap(A.check_song({**song_map(), "beats": []}), "t").features(1.0)["phase"])
        # a position on an event boundary, before the start and past the end
        self.assertEqual(sm.features(2.0)["kick_age"], 0.0)
        self.assertEqual(sm.features(-0.5)["kick_age"], A.NO_BEAT)
        self.assertAlmostEqual(sm.features(9.99)["energy"], 499 / 500, places=4)

    def test_lookup_is_constant_time(self):
        """A long song: a lookup costs the same anywhere in it."""
        sm = A.SongMap(A.check_song(song_map(duration=120.0)), "t")
        t0 = time.perf_counter()
        for k in range(2000):
            sm.features((k * 0.0531) % 120.0)
        per = (time.perf_counter() - t0) / 2000 * 1000
        self.assertLess(per, 0.5, f"{per:.3f} ms per lookup")


class SongClock(unittest.TestCase):
    def setUp(self):
        self.sm = A.SongMap(A.check_song(song_map()), "song-a")
        self.s = A.AudioState(clock=lambda: 0.0)
        self.s.offsets.update(mic=0.0, song=0.0)

    def pos(self, now):
        return self.s.song.pos(now)

    def test_runs_its_own_clock_and_slews_small_errors(self):
        s = self.s
        s.song_play(self.sm, 1.0, True, now=100.0)
        self.assertAlmostEqual(self.pos(100.5), 1.5)
        s.song_play(self.sm, 2.0, True, now=101.0)
        # the browser says 2.6 at 101.5: 0.1 s ahead of our clock, taken up at 10 % at most
        s.song_play(self.sm, 2.6, True, now=101.5)
        self.assertAlmostEqual(self.pos(101.5), 2.5)              # not a jump
        self.assertAlmostEqual(self.pos(101.75), 2.75 + 0.025, places=6)
        self.assertAlmostEqual(self.pos(102.5), 3.6, places=6)     # all of it taken up after 1 s
        self.assertAlmostEqual(self.pos(107.0), 8.1, places=6)
        self.assertAlmostEqual(s.snapshot(101.75)["energy"], 2.775 * 50 / 500, places=3)

    def test_settles_quickly_after_a_start(self):
        s = self.s
        s.song_play(self.sm, 19.0, True, now=100.0)               # a seek: the browser's clock reads 19.0 ...
        s.song_play(self.sm, 19.18, True, now=100.25)              # ... but stood still for 70 ms: taken at once
        self.assertAlmostEqual(self.pos(100.25), 19.18)
        s.song_play(self.sm, 19.42, True, now=100.5)               # within 15 ms: slewed as usual
        self.assertAlmostEqual(self.pos(100.5), 19.43)
        s.song_play(self.sm, 20.4, True, now=101.5)                # settled: 20 ms is slewed now
        self.assertAlmostEqual(self.pos(101.5), 20.42, places=6)
        self.assertAlmostEqual(self.pos(101.9), 20.42 + 0.4 - 0.02, places=6)

    def test_jumps_on_a_seek_and_holds_on_pause(self):
        s = self.s
        s.song_play(self.sm, 1.0, True, now=100.0)
        s.song_play(self.sm, 5.0, True, now=100.25)                # a seek: taken at once
        self.assertAlmostEqual(self.pos(100.25), 5.0)
        s.song_play(self.sm, 5.5, False, now=100.75)               # paused
        self.assertAlmostEqual(self.pos(103.0), 5.5)
        a = s.snapshot(100.8)                                      # a paused song holds the house still
        self.assertEqual((a["presence"], a["level"], a["kick"], a["vocal"], a["source"]), (1.0, 0.0, 0.0, 0.0, "song"))
        self.assertEqual(a["kick_age"], A.NO_BEAT)
        self.assertEqual(set(a), set(A.HUSH))
        self.assertIsNone(s.snapshot(102.8))                       # and lets go 2 s after the browser's last word
        s.song_play(self.sm, 5.5, False, now=103.0)                 # the paused page keeps saying so (once a second)
        s.update({"level": 0.3, "bass": 0.2}, now=103.1, client="phone")
        self.assertEqual(s.snapshot(103.2)["source"], "mic")       # a listening phone wins over a paused song
        s.song_play(self.sm, 5.5, True, rate=2.0, now=103.5)
        self.assertAlmostEqual(self.pos(104.0), 6.5)

    def test_a_forgotten_pause_lets_the_look_play_again(self):
        """A song paused and left (the phone still on the Lights page, saying so once a
        second) holds the house still for a minute, then the look plays again."""
        s = self.s
        s.song_play(self.sm, 1.0, True, now=100.0)
        s.song_play(self.sm, 5.5, False, now=101.0)                # paused
        for t in range(102, 200):                                  # the paused page keeps saying so
            s.song_play(self.sm, 5.5, False, now=float(t))
            s.song_play(self.sm, 7.0 if t == 140 else 5.5, False, now=t + 0.5)   # a seek while paused
            a = s.snapshot(t + 0.6)
            st = s.song_state(t + 0.6)
            if t + 0.6 - 101.0 <= A.SONG_PAUSE_HOLD:
                self.assertEqual(a["source"], "song", t)
                self.assertTrue(st["holding"])
            else:
                self.assertIsNone(a, t)                            # the look plays as it would
                self.assertFalse(st["holding"])
                self.assertEqual(st["id"], "song-a")               # (the song is still there to play)
        s.song_play(self.sm, 5.5, True, now=200.0)                 # Play again: it follows the song at once
        self.assertEqual(s.snapshot(200.1)["source"], "song")
        s.song_play(self.sm, 5.6, False, now=200.1)                # and a new pause holds again
        self.assertEqual(s.snapshot(200.2)["source"], "song")
        self.assertTrue(s.song_state(200.2)["holding"])

    def test_the_page_lets_go_of_a_pause_at_the_same_time(self):
        page = (ROOT / "goveelights" / "web" / "app.html").read_text(encoding="utf-8")
        self.assertIn(f"SONG_PAUSE_HOLD = {int(A.SONG_PAUSE_HOLD)}", page)

    def test_song_wins_over_the_microphone_then_hands_back(self):
        s = self.s
        s.update({"level": 0.3, "bass": 0.2, "bpm": 100, "phase": 0.0}, now=100.0, client="phone")
        self.assertEqual(s.snapshot(100.0)["source"], "mic")
        s.song_play(self.sm, 2.0, True, now=100.1)
        a = s.snapshot(100.2)
        self.assertEqual(a["source"], "song")
        self.assertAlmostEqual(a["bpm"], 120.0)
        s.update({"level": 0.3, "bass": 0.2, "bpm": 100, "phase": 0.0}, now=101.0, client="phone")
        self.assertEqual(s.snapshot(101.1)["source"], "song")      # still the song
        s.update({"level": 0.3, "bass": 0.2, "bpm": 100, "phase": 0.0}, now=102.2, client="phone")
        self.assertEqual(s.snapshot(102.2)["source"], "mic")       # 2 s after its last word: back to the phone
        self.assertIsNone(s.song_state(102.2))

    def test_song_offset_and_the_end(self):
        s = self.s
        s.offsets["song"] = 0.1
        s.song_play(self.sm, 1.95, True, now=10.0)
        self.assertAlmostEqual(s.snapshot(10.0)["kick_age"], 0.05, places=6)   # shown 100 ms ahead: past 2.0
        s.song_play(self.sm, 10.6, True, now=11.0)
        self.assertIsNone(s.snapshot(11.0))                        # past the end

    def test_validation(self):
        for pos, playing, rate in (("x", True, 1.0), (1.0, "yes", 1.0), (1.0, True, 0.0), (float("nan"), True, 1.0)):
            with self.assertRaises(ValueError):
                self.s.song_play(self.sm, pos, playing, rate, now=1.0)


class TapAlong(unittest.TestCase):
    def test_song_taps_late_by_100ms(self):
        s = A.AudioState(clock=lambda: 0.0)
        sm = A.SongMap(A.check_song(song_map()), "s")
        s.song_play(sm, 1.0, True, now=100.0)
        s.song_play(sm, 3.9, True, now=102.9)                    # the browser's latest word
        now = 103.0                                               # song position 4.0
        # heard beats at song 2.0, 2.5, ... 3.5 come 100 ms late (a Bluetooth speaker): taps at +0.1
        taps = [round((now - (100.0 + (b - 1.0) + 0.1)) * 1000) for b in (1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0 - 0.5)]
        r = s.calibrate("song", taps, now=now)
        self.assertEqual(r["error_ms"], 100)
        self.assertEqual(r["offset_ms"], 5 * round((A.OFFSET_MS - 100) / 5))
        self.assertEqual(r["taps"], 7)

    def test_mic_taps_against_the_grid_and_uneven_taps(self):
        s = A.AudioState(clock=lambda: 0.0)
        s.update({"level": 0.5, "bass": 0.5, "bpm": 120, "phase": 0.0}, now=50.0, client="p")
        now = 52.0
        early = [round((now - (48.0 + k * 0.5 - 0.04)) * 1000) for k in range(8)]   # 40 ms ahead of the grid
        r = s.calibrate("mic", early, now=now, lag=0.0)
        self.assertEqual(r["error_ms"], -40)
        self.assertEqual(r["offset_ms"], 5 * round((A.OFFSET_MS + 40) / 5))
        rough = [round((now - (48.0 + k * 0.5 + (0.15 if k % 2 else -0.12))) * 1000) for k in range(8)]
        with self.assertRaises(ValueError) as cm:
            s.calibrate("mic", rough, now=now)
        self.assertIn("too uneven", str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            s.calibrate("song", early, now=now)
        self.assertIn("play a song first", str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            s.calibrate("pc", early, now=now)
        self.assertIn("start listening", str(cm.exception))
        with self.assertRaises(ValueError):
            s.calibrate("mic", early[:3], now=now)


# ====================================================================== modulation
class Sources(unittest.TestCase):
    def test_new_sources_follow_their_features(self):
        a = A.synthetic(0.0, 120)
        a.update(kick_age=0.0, kick=1.0, snare_age=A.NO_BEAT, vocal=0.8, bands=(0.4, 0, 0.2, 0.4, 0, 0, 0.6, 0.2))
        f = lambda src, **kw: modulation.apply({"source": src, "depth": 1.0, **kw}, 0.0, 0.0, 2.0, 0.0, audio=a)  # noqa: E731
        self.assertAlmostEqual(f("kick"), 1.0)                    # a kick right now: full
        self.assertAlmostEqual(f("snare"), 0.0)
        self.assertAlmostEqual(f("vocal"), 0.8)
        self.assertAlmostEqual(f("sub"), 0.4)
        self.assertAlmostEqual(f("mid"), 0.3)
        self.assertAlmostEqual(f("high"), 0.4)
        a["kick_age"] = 0.25                                       # falls away like the beat
        self.assertAlmostEqual(f("kick", decay=0.25), math.exp(-1))
        # no music: the slider stays, unless it keeps time (then the made-up song)
        self.assertEqual(modulation.apply({"source": "vocal", "depth": 1.0}, 0.5, 0.0, 2.0, 0.0), 0.5)
        v = modulation.apply({"source": "vocal", "depth": 1.0, "idle": True}, 0.0, 0.0, 2.0, 1.0, beats=2.0)
        self.assertAlmostEqual(v, A.synthetic(1.0, 120)["vocal"])
        # an older caller's dict (no newer keys) still works
        self.assertGreaterEqual(modulation.apply({"source": "harmonic", "depth": 1.0}, 0.0, 0.0, 2.0, 0.0,
                                                 audio={"level": 0.5, "bass": 0.5, "beat_age": 0.1, "phase": 0.2,
                                                        "bpm": 120, "presence": 1.0}), 0.0)

    def test_sources_listed_and_unknown_refused(self):
        self.assertEqual(modulation.SOURCES[:4], ["lfo", "level", "bass", "beat"])
        for s in ("sub", "kick", "snare", "hat", "vocal", "harmonic", "percussive", "bright", "energy", "mid", "high"):
            self.assertIn(s, modulation.SOURCES)
        with self.assertRaises(ValueError) as cm:
            Scene.from_dict({"layers": [{"effect": "solid", "mod": {"opacity": {"source": "guitar"}}}]})
        self.assertIn("isn't something it can follow", str(cm.exception))
        with self.assertRaises(ValueError):
            Scene.from_dict({"layers": [{"effect": "solid", "fx": [{"type": "beat", "mod": {"amount": {"source": "x"}}}]}]})
        # every saved preset still loads
        for p in sorted((ROOT / "presets").glob("*.json")):
            Scene.from_dict(json.loads(p.read_text()))

    def test_every_source_has_plain_words_in_the_app(self):
        html = (ROOT / "goveelights" / "web" / "app.html").read_text()
        line = html[html.index("const SOURCE_WORDS"):html.index("};", html.index("const SOURCE_WORDS"))]
        for s in modulation.SOURCES:
            self.assertRegex(line, rf"\b{s}: '", s)
        for jargon in ("HPSS", "chroma", "centroid", "percussive'", "harmonic'"):
            self.assertNotIn(jargon, line.split(":", 1)[1].replace("harmonic: ", "").replace("percussive: ", ""))


# ====================================================================== the effects
@unittest.skipUnless(OWNER.exists(), "the owner's layout is not in this copy")
class Looks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.L = tipped()
        cls.runs = {r.name: [p.i for p in r.pixels] for r in cls.L.runs}

    def setUp(self):
        M.set_house_map(None)
        self.addCleanup(M.set_house_map, None)

    def render(self, name, audio_fn, frames=40, params=None):
        sc = Scene.from_dict({"layers": [{"effect": name, "params": params or {}}]})
        out, most = None, 0.0
        times = []
        for k in range(frames):
            t = 30.0 + k / 20
            a = audio_fn(t)
            t0 = time.perf_counter()
            out = sc.render(t, self.L, {"bpm": 120}, a)
            times.append(time.perf_counter() - t0)
            most = max(most, sum(sum(c) for c in out))
        times.sort()
        return out, times[len(times) // 2] * 1000, most            # the median frame (the box is shared)

    def test_each_renders_fast_with_and_without_music(self):
        scripted_a = lambda t: scripted(kick_age=(t % 0.5), kick=0.9, snare_age=(t % 1.0), snare=0.8,  # noqa: E731
                                        hat_age=(t % 0.25), hat=0.5, vocal=0.6, harmonic=0.5, energy=0.7,
                                        bands=(0.8, 0.7, 0.5, 0.4, 0.3, 0.3, 0.2, 0.1), bright=0.5,
                                        chroma=(1, 0, 0, 0, 0.8, 0, 0, 0.6, 0, 0, 0, 0), key=0,
                                        drop_age=(t % 4.0), drop_next=4.0 - (t % 4.0))
        for name in NEW_EFFECTS:
            for label, fn in (("no music", lambda t: None), ("synthetic", lambda t: A.synthetic(t, 120)),
                              ("scripted", scripted_a)):
                with self.subTest(effect=name, music=label):
                    cols, ms, most = self.render(name, fn)
                    self.assertEqual(len(cols), self.L.n)
                    self.assertTrue(all(0.0 <= v <= 1.0 for c in cols for v in c))
                    self.assertLess(ms, FRAME_BUDGET_MS, f"{name}: {ms:.2f} ms a frame on {self.L.n} bulbs")
                    if name != "snare_snap" or label != "no music":
                        self.assertGreater(most, 1.0, f"{name} stays dark")

    def lit(self, a, frames=6, params=None):
        sc = Scene.from_dict({"layers": [{"effect": "music_map", "params": {"floor": 0.0, **(params or {})}}]})
        for k in range(frames):
            cols = sc.render(k / 20, self.L, {"bpm": 120}, a)
        return {n: sum(sum(cols[i]) for i in ii) for n, ii in self.runs.items()}

    def test_music_map_routes_each_instrument_to_its_part(self):
        kick = self.lit(scripted(kick_age=0.02, kick=1.0, bass=0.9, bands=(0.9, 0.9, 0, 0, 0, 0, 0, 0)))
        self.assertGreater(kick["Accent"], 5)
        self.assertEqual((kick["Eaves"], kick["Peak"], kick["Tip"]), (0, 0, 0))
        vocal = self.lit(scripted(vocal=0.9))
        self.assertGreater(vocal["Eaves"], 5)
        self.assertEqual((vocal["Accent"], vocal["Peak"], vocal["Tip"]), (0, 0, 0))
        harm = self.lit(scripted(harmonic=0.9))
        self.assertGreater(harm["Peak"], 5)
        self.assertEqual((harm["Accent"], harm["Eaves"], harm["Tip"]), (0, 0, 0))
        hat = self.lit(scripted(hat_age=0.01, hat=1.0), frames=1)
        self.assertGreater(hat["Tip"], 0.5)
        self.assertEqual((hat["Accent"], hat["Eaves"], hat["Peak"]), (0, 0, 0))
        quiet = self.lit(scripted())
        self.assertEqual(sum(quiet.values()), 0)
        # a drop flashes the whole house
        drop = self.lit(scripted(drop_age=0.02), frames=1)
        self.assertTrue(all(v > 5 for v in drop.values()), drop)

    def test_the_saved_map_wins_and_check_map(self):
        m = M.check_map({"Eaves": {"listen": "Bass & kick", "move": "pulse"}, "Accent": {"listen": "Vocals"}})
        self.assertEqual(m["Peak"], M.DEFAULT_MAP["Peak"])          # parts left out: the default
        M.set_house_map(m)
        vocal = self.lit(scripted(vocal=0.9))
        self.assertGreater(vocal["Accent"], 5)
        self.assertEqual(vocal["Eaves"], 0)
        own = self.lit(scripted(vocal=0.9), params={"follow": "these settings"})
        self.assertGreater(own["Eaves"], 5)
        for bad, words in (({"Garage": {}}, "no part called"), ({"Eaves": {"listen": "Banjo"}}, "it can listen to"),
                           ({"Eaves": {"move": "spin"}}, "it can glow"), ({"Eaves": {"colors": []}}, "pick 1 to 8"),
                           ({"Eaves": {"colors": ["blue"]}}, "is not a #rrggbb"), ({"Eaves": {"key": "yes"}}, "on or off"),
                           ({"drops": 1}, "drops must be on or off"), ("x", "must be an object")):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as cm:
                    M.check_map(bad)
                self.assertIn(words, str(cm.exception))

    def test_meters_and_parts(self):
        self.assertEqual(M.parts_present(self.L), {"Eaves": ["Eaves"], "Peak": ["Peak"], "Tip": ["Tip"],
                                                   "Accent": ["Accent"]})
        m = M.meters(scripted(vocal=0.7))
        self.assertAlmostEqual(m["Eaves"], 0.7)
        self.assertEqual(m["Accent"], 0.0)
        self.assertEqual(M.meters(None), {p: 0.0 for p in M.PARTS})

    def test_kick_bloom_lights_the_accent_on_a_kick(self):
        idx = self.runs["Accent"]
        ctx = lambda a, dt: Ctx(self.L, idx, 1.0, dt, 120.0, {}, a, 2.0)  # noqa: E731
        st, P = {}, EFFECTS["kick_bloom"].resolve({"floor": 0.0})
        on = EFFECTS["kick_bloom"].fn(1.0, ctx(scripted(kick_age=0.03, kick=1.0), 0.05), P, st)
        off = EFFECTS["kick_bloom"].fn(1.0, ctx(scripted(kick_age=2.0, kick=1.0), 0.05), P, st)
        self.assertGreater(sum(sum(on[i]) for i in idx), 3 * sum(sum(off[i]) for i in idx) + 1)
        soft = EFFECTS["kick_bloom"].fn(1.0, ctx(scripted(kick_age=0.03, kick=0.2), 0.05), P, {})
        lit = lambda f: sum(1 for i in idx if sum(f[i]) > 0.05)  # noqa: E731
        self.assertGreater(lit(on), lit(soft))                     # a harder kick blooms bigger

    def test_snare_snap_takes_turns(self):
        idx = [i for ii in self.runs.values() for i in ii]
        P = EFFECTS["snare_snap"].resolve({})
        st, seen = {}, []
        for k in range(3):
            for age in (0.6, 0.01):
                f = EFFECTS["snare_snap"].fn(1.0, Ctx(self.L, idx, 1.0, 0.05, 120.0, {}, scripted(snare_age=age, snare=1.0), 2.0), P, st)
            seen.append(max(self.runs, key=lambda n: sum(sum(f[i]) for i in self.runs[n])))
        self.assertEqual(len(set(seen)), 3, seen)

    def test_string_swell_fills_from_the_bottom(self):
        idx = self.runs["Peak"]
        P = EFFECTS["string_swell"].resolve({"colour": "my colours", "floor": 0.0, "rise": 0.05})
        st = {}
        for _ in range(30):
            f = EFFECTS["string_swell"].fn(1.0, Ctx(self.L, idx, 1.0, 0.05, 120.0, {}, scripted(harmonic=0.4), 2.0), P, st)
        px = self.L.pixels
        lit = [px[i].y for i in idx if sum(f[i]) > 0.3]
        dark = [px[i].y for i in idx if sum(f[i]) < 0.01]
        self.assertTrue(lit and dark)
        self.assertLess(max(lit), max(dark))

    def test_every_new_effect_has_a_blurb_and_group(self):
        for name in NEW_EFFECTS:
            self.assertIn(name, effect_blurbs.BLURBS)
            self.assertEqual(EFFECTS[name].group, "Music")
        self.assertIn("music_map", effect_blurbs.WHOLE_HOUSE)


# ====================================================================== presets
class Presets(unittest.TestCase):
    def test_new_presets_load_and_are_music(self):
        for pid in NEW_PRESETS:
            with self.subTest(pid=pid):
                d = json.loads((ROOT / "presets" / f"{pid}.json").read_text())
                self.assertIn("Music", d["tags"])
                Scene.from_dict(d)
        used = {L["effect"] for pid in NEW_PRESETS for L in json.loads((ROOT / "presets" / f"{pid}.json").read_text())["layers"]}
        self.assertTrue(set(NEW_EFFECTS) <= used, set(NEW_EFFECTS) - used)
        srcs = {m.get("source") for pid in NEW_PRESETS
                for L in json.loads((ROOT / "presets" / f"{pid}.json").read_text())["layers"] for m in (L.get("mod") or {}).values()}
        self.assertTrue({"energy", "harmonic"} <= srcs)

    def test_recorded_frames(self):
        from test_r8_opensource import GOLDEN
        from test_r13_tip import TIP_GOLDEN
        for pid in NEW_PRESETS:
            self.assertTrue(pid in GOLDEN and pid in TIP_GOLDEN, f"{pid}: no recorded frames")


# ====================================================================== the endpoints
class Endpoints(unittest.TestCase):
    def setUp(self):
        self.r = Rig(self, datetime(2026, 12, 14, 20, 0).astimezone())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(M.set_house_map, None)
        srv = Server(("127.0.0.1", 0), make_handler(self.r.ctl, lambda: None, Auth(Path(tmp.name) / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.base = f"http://127.0.0.1:{srv.server_address[1]}/api/"

    def call(self, path, body=None, method=None, headers=None):
        h = {"Content-Type": "application/json", "X-Requested-With": "lights", **(headers or {})}
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data, method=method or ("POST" if body is not None else "GET"),
                                     headers={k: v for k, v in h.items() if v})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_beat_takes_the_new_fields(self):
        e = self.r.ctl.engine
        code, j = self.call("beat", {"level": 0.6, "bass": 0.7, "bpm": 120, "phase": 0.1, "source": "pc",
                                     "bands": [0.9, 0.8, 0.5, 0.4, 0.3, 0.2, 0.1, 0.05], "kick": 0.8, "kick_ago": 10,
                                     "vocal": 0.4, "chroma": [1] + [0] * 11, "key": 0, "drop": False})
        self.assertEqual((code, j["ok"]), (200, True))
        a = e.audio.snapshot(e.wall())
        self.assertEqual(a["source"], "pc")
        self.assertAlmostEqual(a["vocal"], 0.4, places=3)
        self.assertEqual(self.call("beat", {"level": 0.6, "bass": 0.7, "bands": [1, 2]})[0], 400)
        code, j = self.call("beat", {"level": 0.6, "bass": 0.7, "key": "C"})
        self.assertEqual(code, 400)
        self.assertIn("key must be", j["error"])

    def test_songs_upload_list_play_delete(self):
        ctl, e = self.r.ctl, self.r.ctl.engine
        big = song_map(duration=300.0, name="Long one")               # about 1.5 MB: over the usual 1 MB cap
        self.assertGreater(len(json.dumps(big)), 1_000_000)
        code, j = self.call("song", big)
        self.assertEqual((code, j["ok"]), (200, True), j)
        sid = j["id"]
        self.assertTrue((Path(self.r.tmp) / "user_songs" / f"{sid}.json").exists())
        code, j = self.call("song", {**song_map(), "frames": {}})
        self.assertEqual(code, 400)
        self.assertIn("frames don't match", j["error"])
        code, j = self.call("songs")
        self.assertEqual([(s["id"], s["name"], s["duration"], s["bpm"]) for s in j["songs"]], [(sid, "Long one", 300.0, 120.0)])
        # play it: the lights follow its map, the tempo is the song's
        code, j = self.call("song/play", {"id": sid, "pos": 6.0, "playing": True, "rate": 1.0, "rtt": 20})
        self.assertEqual(code, 200, j)
        self.assertEqual(j["song"]["id"], sid)
        self.assertEqual(e.master["bpm"], 120.0)
        a = e.audio.snapshot(e.wall())
        self.assertEqual(a["source"], "song")
        self.assertEqual(self.call("song/play", {"id": "nope-123456", "pos": 1, "playing": True})[0], 400)
        self.assertEqual(self.call("song/play", {"id": sid, "pos": "x", "playing": True})[0], 400)
        code, j = self.call("music/live")
        self.assertEqual(j["source"], "song")
        self.assertEqual(set(j["parts"]), set(M.PARTS))
        self.assertEqual(len(j["bands"]), 8)
        # delete: needs the request header, removes the file, stops the song
        self.assertEqual(self.call(f"song?id={sid}", method="DELETE", headers={"X-Requested-With": ""})[0], 403)
        code, j = self.call(f"song?id={sid}", method="DELETE")
        self.assertEqual((code, j["deleted"]), (200, sid))
        self.assertFalse((Path(self.r.tmp) / "user_songs" / f"{sid}.json").exists())
        self.assertIsNone(e.audio.song_state(e.wall()))
        self.assertEqual(self.call(f"song?id={sid}", method="DELETE")[0], 400)
        self.assertEqual(self.call("song?id=../../x", method="DELETE")[0], 400)
        self.assertEqual(self.call("song/play", {"stop": True})[1]["song"], None)

    def test_music_settings_offsets_and_map(self):
        ctl, e = self.r.ctl, self.r.ctl.engine
        code, j = self.call("music/settings")
        self.assertEqual(j["offset_ms"], {"mic": round(A.OFFSET_MS), "pc": round(A.OFFSET_MS), "song": round(A.OFFSET_MS)})
        self.assertEqual(j["map"], M.default_map())
        self.assertEqual(j["listen"], M.LISTEN)
        self.assertIn("Peak", j["parts"])
        code, j = self.call("music/settings", {"offset_ms": {"song": -150, "pc": 9999, "mic": 30}})
        self.assertEqual(j["offset_ms"], {"mic": 30, "pc": 400, "song": -150})
        self.assertAlmostEqual(e.audio.offsets["song"], -0.15)
        self.assertAlmostEqual(e.audio.offset, 0.03)
        saved = json.loads((Path(self.r.tmp) / "cfg.json").read_text())
        self.assertEqual(saved["music"]["offset_ms"], {"pc": 400, "song": -150})
        self.assertEqual(saved["engine"]["audio_offset_ms"], 30)       # the microphone's: the older setting
        for bad in ({"offset_ms": {"radio": 1}}, {"offset_ms": {"mic": "x"}}, {"map": {"Eaves": {"move": "spin"}}}):
            self.assertEqual(self.call("music/settings", bad)[0], 400, bad)
        # try a map (not saved), put the saved one back, then save one
        mp = {"Eaves": {"listen": "Hi-hats", "move": "sparkle", "colors": ["#ff0000"], "key": False}}
        j = self.call("music/settings", {"map": mp, "try": True})[1]
        self.assertEqual(j["map"]["Eaves"]["listen"], "Hi-hats")
        self.assertFalse(j["saved"])
        self.assertNotIn("map", json.loads((Path(self.r.tmp) / "cfg.json").read_text())["music"])
        j = self.call("music/settings", {})[1]
        self.assertEqual(j["map"]["Eaves"]["listen"], "Vocals")
        j = self.call("music/settings", {"map": mp})[1]
        self.assertTrue(j["saved"])
        self.assertEqual(json.loads((Path(self.r.tmp) / "cfg.json").read_text())["music"]["map"]["Eaves"]["move"], "sparkle")
        ctl.build_engine()
        self.assertAlmostEqual(ctl.engine.audio.offsets["song"], -0.15)       # kept across a rebuild
        j = self.call("music/settings", {"map": None})[1]
        self.assertFalse(j["saved"])
        self.assertEqual(j["map"], M.default_map())
        # the look that plays it
        self.assertFalse(j["playing_map"])
        ctl.play_preset("concert-whole-band", fade=0)
        self.assertTrue(self.call("music/settings")[1]["playing_map"])

    def test_says_whether_the_look_follows_music(self):
        """The Music card offers a look that follows music when a song or Listen starts and
        nothing on the house would: status()["look_music"]."""
        ctl = self.r.ctl
        self.assertFalse(ctl.status()["look_music"])                       # nothing playing
        ctl.play_preset("christmas-twinkle", fade=0)
        self.assertFalse(ctl.status()["look_music"])
        for pid in ("concert-whole-band", "spectrum-on-the-eaves", "dance-party-pro"):
            ctl.play_preset(pid, fade=0)
            self.assertTrue(ctl.status()["look_music"], pid)
        twinkle = {"effect": "twinkle", "params": {"colors": ["#fff4e0"]}}
        for layer, follows in (({**twinkle, "mod": {"density": {"source": "bass", "depth": 0.5}}}, True),
                               ({**twinkle, "mod": {"density": {"source": "lfo", "rate": 0.1, "depth": 0.5}}}, False),
                               ({**twinkle, "fx": [{"type": "beat", "params": {}}]}, True),
                               ({**twinkle, "fx": [{"type": "beat", "params": {}, "enabled": False}]}, False),
                               ({"effect": "spectrum", "params": {}, "enabled": False}, False)):
            ctl.play_scene({"name": "t", "layers": [{"effect": "solid", "params": {"colors": ["#102030"]}}, layer]}, fade=0)
            self.assertEqual(ctl.status()["look_music"], follows, layer)

    def test_tap_along_sets_the_offset(self):
        e = self.r.ctl.engine
        self.call("beat", {"level": 0.6, "bass": 0.7, "bpm": 120, "phase": 0.0})
        a = e.audio.sources[next(iter(e.audio.sources))]
        now = e.wall()
        taps = [round((now - (a.anchor + k * 0.5 + 0.03)) * 1000) for k in range(-8, 0)]
        code, j = self.call("music/calibrate", {"source": "mic", "taps": taps, "rtt": 0})
        self.assertEqual(code, 200, j)
        self.assertLess(abs(j["error_ms"] - 30), 15)                      # a little time passes in the request
        self.assertEqual(self.call("music/settings")[1]["offset_ms"]["mic"], j["offset_ms"])
        code, j = self.call("music/calibrate", {"source": "song", "taps": taps})
        self.assertEqual(code, 400)
        self.assertIn("play a song first", j["error"])


if __name__ == "__main__":
    unittest.main()
