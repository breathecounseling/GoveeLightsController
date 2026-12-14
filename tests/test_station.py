"""The radio station (goveelights/station.py): the PC plays a playlist out of its line-out
into a small FM transmitter, and the lights follow each song's map at the sound card's
own position.

The owner, Dec 2026: "a real self hosted radio station with a preset playlist and a sign
in the yard with the channel".

Everything runs with the NullPlayer (or a fake winmm) and a fake clock: no sound card, no
waiting. The Windows waveOut player's structures are checked against the Windows SDK's
sizes on any computer; the real waveOut test only runs on Windows."""
from __future__ import annotations

import ctypes
import io
import json
import random
import shutil
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).parent))
from test_integration import SCH, Rig  # noqa: E402
from test_music_pro import song_map  # noqa: E402

from goveelights import audio as A  # noqa: E402
from goveelights import schedule as sched  # noqa: E402
from goveelights import station as S  # noqa: E402
from goveelights.app_server import Server, make_handler  # noqa: E402
from goveelights.auth import Auth  # noqa: E402
from goveelights.effects_ext import music_pro as M  # noqa: E402

FRAME = 1 / 20                      # one frame of the lights at 20 fps


def wav_bytes(seconds: float, rate: int = 44100, ch: int = 1, bits: int = 16, tag: int = 1, ramp: bool = False) -> bytes:
    """A WAV file: silence, or a ramp so every sample is different (to check what was played)."""
    n = int(seconds * rate)
    block = ch * bits // 8
    if ramp:
        data = b"".join(struct.pack("<h", (k * 7) % 30000 - 15000) * ch for k in range(n))
    else:
        data = bytes(n * block)
    return (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, tag, ch, rate, rate * block, block, bits) + b"data"
            + struct.pack("<I", len(data)) + data)


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def add_song(store: A.SongStore, name: str, seconds: float = 10.0, audio: bool = True, bpm: float = 120.0) -> str:
    sid = store.save(song_map(duration=seconds, name=name, bpm=bpm))["id"]
    if audio:
        store.audio_path(sid).write_bytes(wav_bytes(seconds, rate=44100))
    return sid


class Rec:
    """The station's hooks, written down."""

    def __init__(self):
        self.calls = []

    def hooks(self):
        return {"on_air": lambda look: self.calls.append(("on_air", look)),
                "hand_back": lambda: self.calls.append(("hand_back",)),
                "song": lambda s: self.calls.append(("song", s.name))}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.songs = A.SongStore(Path(self.dir) / "user_songs")
        self.clock = Clock()
        self.audio = A.AudioState(clock=self.clock)
        self.rec = Rec()
        self.saved = []
        self.local = datetime(2026, 12, 14, 12, 0).astimezone()

    def station(self, player=None, **cfg) -> S.Station:
        st = S.Station(self.songs, lambda: self.audio, player=player or S.NullPlayer(self.clock, message=""),
                       save=self.saved.append, clock=self.clock, local_now=lambda: self.local, wall=self.clock,
                       location=lambda: (40.0, -104.5), hooks=self.rec.hooks(), rng=random.Random(7))
        if cfg:
            st.update(cfg)
        return st

    def run_for(self, st, seconds, step=0.25):
        end = self.clock.t + seconds
        while self.clock.t < end - 1e-9:
            self.clock.t = min(end, self.clock.t + step)
            self.local += timedelta(seconds=step)
            st.tick()

    def now_id(self, st):
        b = st.brief()
        return b["now"]["id"] if b["now"] else None


# ====================================================================== WAV files
class Wavs(unittest.TestCase):
    def test_parse_good_and_bad_headers(self):
        info = S.parse_wav(wav_bytes(1.0, 48000, 2)[:200], None)
        self.assertEqual((info["rate"], info["channels"], info["offset"], info["block"]), (48000, 2, 44, 4))
        for bad in (b"", b"RIFX" + bytes(40), wav_bytes(1, 22050), wav_bytes(1, bits=8), wav_bytes(1, tag=3),
                    wav_bytes(1, ch=3), b"RIFF\x00\x00\x00\x00WAVEdata\x04\x00\x00\x00abcd"):
            with self.assertRaises(ValueError, msg=bad[:40]):
                S.parse_wav(bad, len(bad))

    def test_a_streaming_writers_unknown_length_is_the_rest_of_the_file(self):
        w = bytearray(wav_bytes(1.0))
        w[40:44] = struct.pack("<I", 0xFFFFFFFF)
        info = S.parse_wav(bytes(w), len(w))
        self.assertEqual(info["bytes"], 44100 * 2)

    def test_extensible_pcm_is_taken(self):
        data = bytes(400)
        fmt = struct.pack("<HHIIHHH", 0xFFFE, 2, 44100, 44100 * 4, 4, 16, 22) + struct.pack("<HI", 16, 3) \
            + struct.pack("<H", 1) + bytes(14)
        w = b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 8 + len(data)) + b"WAVE" + b"fmt " \
            + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(data)) + data
        self.assertEqual(S.parse_wav(w, len(w))["channels"], 2)

    def test_volume_scaling(self):
        d = struct.pack("<4h", 1000, -1000, 32767, -32768)
        self.assertEqual(S.scale(d, 1.0), d)
        self.assertEqual(struct.unpack("<4h", S.scale(d, 0.5)), (500, -500, 16383, -16384))
        self.assertEqual(S.scale(d, 0.0), bytes(8))


# ====================================================================== settings
class Settings(Base):
    def test_defaults(self):
        st = self.station(player=S.NullPlayer(self.clock))
        v = st.view()
        self.assertEqual(v["frequency"], "88.1")
        self.assertEqual(v["playlist"], [])
        self.assertEqual(v["gap_s"], 2.0)
        self.assertEqual(v["schedule"], {"mode": "off", "start": "17:00", "end": "22:00", "days": list(range(7))})
        self.assertEqual(v["offset_ms"], 0)
        self.assertEqual(v["output"], "default")
        self.assertEqual(v["look"], "concert-whole-band")
        self.assertFalse(v["on_air"])
        self.assertIsNone(v["now"])
        self.assertEqual(v["player"], {"kind": "none", "ok": False, "error": S.NO_OUTPUT})
        self.assertEqual(v["status"], S.NO_OUTPUT)

    def test_every_field_is_checked(self):
        a = add_song(self.songs, "Alpha")
        st = self.station()
        good = {"frequency": "107.9", "playlist": [a], "shuffle": True, "loop": False, "gap_s": 3, "volume": 0.5,
                "offset_ms": -120, "output": "default", "look": "warm-white",
                "schedule": {"mode": "times", "start": "18:30", "end": "23:00", "days": [4, 5, 5]}}
        v = st.update(good)
        self.assertEqual(v["frequency"], "107.9")
        self.assertEqual(v["schedule"]["days"], [4, 5])
        self.assertEqual(self.saved[-1]["frequency"], "107.9")
        self.assertEqual(st.update({"frequency": 88})["frequency"], "88.0")
        self.assertEqual(st.update({"frequency": "88.10"[:4]})["frequency"], "88.1")
        bad = [{"frequency": "87.4"}, {"frequency": "108.1"}, {"frequency": "88.15"}, {"frequency": "FM"},
               {"frequency": True}, {"frequency": None}, {"frequency": float("nan")},
               {"playlist": "x"}, {"playlist": [a, a]}, {"playlist": ["../../etc"]}, {"playlist": ["nope-123456"]},
               {"playlist": [1]}, {"shuffle": "yes"}, {"loop": 1}, {"gap_s": "2"}, {"gap_s": float("inf")},
               {"volume": None}, {"offset_ms": "late"}, {"output": ""}, {"output": "Speakers"}, {"output": 3},
               {"look": "no-such-look"}, {"look": ""}, {"schedule": "sunset"}, {"schedule": {"mode": "dawn"}},
               {"schedule": {"start": "25:00"}}, {"schedule": {"end": "7pm"}}, {"schedule": {"days": [7]}},
               {"schedule": {"days": "weekends"}}, {"schedule": {"days": [True]}}, {"schedule": {"when": 1}},
               {"schedule": {"mode": "times", "start": "20:00", "end": "20:00"}}, {"colour": "red"}, []]
        st.look_exists = lambda pid: pid in ("warm-white", "concert-whole-band")
        before = st.settings()
        for b in bad:
            with self.assertRaises(ValueError, msg=b):
                st.update(b)
        self.assertEqual(st.settings(), before)               # nothing changed by a bad update
        v = st.update({"gap_s": 99, "volume": 2, "offset_ms": -9999})
        self.assertEqual((v["gap_s"], v["volume"], v["offset_ms"]), (10.0, 1.0, -400))
        self.assertEqual(st.update({"schedule": {"end": "1:05"}})["schedule"]["end"], "01:05")

    def test_messages_are_plain(self):
        st = self.station()
        with self.assertRaises(ValueError) as cm:
            st.update({"frequency": "120"})
        self.assertIn("between 87.5 and 108.0", str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            st.update({"schedule": {"start": "6pm"}})
        self.assertIn("a time like 18:30", str(cm.exception))

    def test_saved_settings_come_back_and_damage_is_repaired(self):
        st = S.Station(self.songs, lambda: self.audio, player=S.NullPlayer(self.clock), clock=self.clock,
                       settings={"frequency": "999", "gap_s": 5, "volume": "loud", "junk": 1})
        v = st.settings()
        self.assertEqual((v["frequency"], v["gap_s"], v["volume"]), ("88.1", 5.0, 1.0))
        self.assertNotIn("junk", v)

    def test_offset_reaches_the_lights(self):
        st = self.station()
        st.update({"offset_ms": 150})
        self.assertAlmostEqual(self.audio.offsets["station"], (A.OFFSET_MS + 150) / 1000.0)


# ====================================================================== the playlist
class Playlist(Base):
    def test_in_order_with_gaps_then_off_air_without_loop(self):
        a, b, c = (add_song(self.songs, n, 4.0) for n in ("Alpha", "Bravo", "Charlie"))
        st = self.station(playlist=[a, b, c], loop=False, gap_s=2)
        st.command({"cmd": "play"})
        self.assertEqual(self.rec.calls[:2], [("on_air", "concert-whole-band"), ("song", "Alpha")])
        self.assertTrue(st.brief()["on_air"])
        self.assertEqual(st.brief()["next"]["id"], b)
        self.run_for(st, 4.0)
        self.assertEqual(st.phase, "gap")                       # the gap: no song drives the lights
        self.assertIsNone(self.audio.station_state(self.clock.t))
        self.assertIsNone(st.brief()["now"])
        self.assertEqual(st.brief()["next"]["id"], b)
        self.assertIn("in a moment", st.status_line())
        self.run_for(st, 1.75)
        self.assertEqual(st.phase, "gap")
        self.run_for(st, 0.25)
        self.assertEqual(self.now_id(st), b)
        self.run_for(st, 6.0)
        self.assertEqual(self.now_id(st), c)
        self.assertIsNone(st.brief()["next"])                   # the last one, no loop
        self.run_for(st, 4.0)
        self.assertFalse(st.on_air)
        self.assertEqual(self.rec.calls[-1], ("hand_back",))
        self.assertEqual([c[1] for c in self.rec.calls if c[0] == "song"], ["Alpha", "Bravo", "Charlie"])
        self.assertIn("finished", st.status_line())

    def test_loop_starts_again(self):
        a, b = (add_song(self.songs, n, 3.0) for n in ("Alpha", "Bravo"))
        st = self.station(playlist=[a, b], loop=True, gap_s=0)
        st.command({"cmd": "play"})
        self.run_for(st, 3.0)
        self.assertEqual(self.now_id(st), b)
        self.assertEqual(st.brief()["next"]["id"], a)
        self.run_for(st, 3.0)
        self.assertEqual(self.now_id(st), a)
        self.assertTrue(st.on_air)

    def test_shuffle_plays_each_once_a_round_and_never_twice_running(self):
        ids = [add_song(self.songs, f"Song {k}", 2.0) for k in range(6)]
        st = self.station(playlist=ids, shuffle=True, loop=True, gap_s=0)
        st.command({"cmd": "play"})
        played = []
        for _ in range(18):
            played.append(self.now_id(st))
            self.run_for(st, 2.0)
        for r in range(3):
            self.assertEqual(sorted(played[6 * r:6 * r + 6]), sorted(ids), f"round {r}")
        self.assertNotEqual(played[:6], ids)                    # (seeded: a real shuffle)
        self.assertTrue(all(x != y for x, y in zip(played, played[1:])))

    def test_next_prev_pause_play_id_stop(self):
        a, b, c = (add_song(self.songs, n, 10.0) for n in ("Alpha", "Bravo", "Charlie"))
        st = self.station(playlist=[a, b, c], loop=False)
        st.command({"cmd": "next"})                             # off air: Next starts it
        self.assertEqual(self.now_id(st), a)
        st.command({"cmd": "next"})
        self.assertEqual(self.now_id(st), b)
        self.run_for(st, 1.0)
        st.command({"cmd": "prev"})                             # early in a song: the one before
        self.assertEqual(self.now_id(st), a)
        self.run_for(st, 5.0)
        st.command({"cmd": "prev"})                             # later: this one again from the start
        self.assertEqual(self.now_id(st), a)
        self.assertLess(st.brief()["now"]["pos"], 0.5)
        self.run_for(st, 2.0)
        st.command({"cmd": "pause"})
        p = st.brief()["now"]["pos"]
        self.run_for(st, 30.0)
        self.assertEqual(st.brief()["now"]["pos"], p)           # paused: holds
        self.assertTrue(st.brief()["on_air"])
        self.assertFalse(st.brief()["now"]["playing"])
        self.assertEqual(self.audio.snapshot(self.clock.t)["level"], 0.0)   # the house holds still
        self.assertTrue(st.status_line().startswith("Paused: Alpha, 0:02 of 0:10"))
        st.command({"cmd": "play"})
        self.run_for(st, 1.0)
        self.assertAlmostEqual(st.brief()["now"]["pos"], p + 1.0, places=3)
        st.command({"cmd": "play_id", "id": c})
        self.assertEqual(self.now_id(st), c)
        with self.assertRaises(ValueError):
            st.command({"cmd": "play_id", "id": "nope-123456"})
        with self.assertRaises(ValueError):
            st.command({"cmd": "rewind"})
        st.command({"cmd": "stop"})
        self.assertFalse(st.on_air)
        self.assertEqual(self.rec.calls[-1], ("hand_back",))
        self.assertIsNone(self.audio.station_state(self.clock.t))

    def test_empty_playlist_says_so(self):
        st = self.station()
        v = st.command({"cmd": "play"})
        self.assertFalse(v["on_air"])
        self.assertIn("playlist is empty", v["message"])

    def test_playlist_edit_while_playing_keeps_the_song(self):
        a, b, c = (add_song(self.songs, n, 10.0) for n in ("Alpha", "Bravo", "Charlie"))
        st = self.station(playlist=[a, b, c])
        st.command({"cmd": "play"})
        self.run_for(st, 2.0)
        st.update({"playlist": [c, a]})
        self.assertEqual(self.now_id(st), a)
        self.assertEqual(st.brief()["next"]["id"], c)            # (the loop: after the last, the first)
        st.update({"playlist": [b, c]})                          # the song playing taken out: it finishes
        self.assertEqual(self.now_id(st), a)
        self.run_for(st, 8.0 + 2.0 + 0.25)
        self.assertIn(self.now_id(st), (b, c))

    def test_missing_audio_is_skipped_with_a_warning(self):
        a = add_song(self.songs, "Alpha", 3.0)
        b = add_song(self.songs, "Bravo", 3.0, audio=False)
        c = add_song(self.songs, "Charlie", 3.0)
        st = self.station(playlist=[a, b, c], gap_s=0, loop=False)
        st.command({"cmd": "play"})
        with self.assertLogs("goveelights", "WARNING") as logs:
            self.run_for(st, 3.0)
        self.assertEqual(self.now_id(st), c)
        self.assertIn("Bravo", st.view()["warning"])
        self.assertIn("Add the audio", st.view()["warning"])
        self.assertTrue(any("skipping Bravo" in m for m in logs.output))

    def test_no_song_has_audio(self):
        a = add_song(self.songs, "Alpha", 3.0, audio=False)
        st = self.station(playlist=[a])
        with self.assertLogs("goveelights", "WARNING"):
            v = st.command({"cmd": "play"})
        self.assertFalse(v["on_air"])
        self.assertIn("Add the audio", v["status"])

    def test_a_damaged_wav_is_skipped(self):
        a = add_song(self.songs, "Alpha", 3.0)
        b = add_song(self.songs, "Bravo", 3.0)
        self.songs.audio_path(a).write_bytes(b"RIFF....junk")
        st = self.station(playlist=[a, b])
        with self.assertLogs("goveelights", "WARNING"):
            st.command({"cmd": "play"})
        self.assertEqual(self.now_id(st), b)

    def test_deleting_a_song_takes_it_out_of_the_playlist(self):
        a, b = (add_song(self.songs, n, 10.0) for n in ("Alpha", "Bravo"))
        st = self.station(playlist=[a, b])
        st.command({"cmd": "play"})
        st.forget_song(a)
        self.assertEqual(st.settings()["playlist"], [b])
        self.assertEqual(self.now_id(st), b)
        self.assertEqual(self.saved[-1]["playlist"], [b])


# ====================================================================== player trouble
class Flaky(S.NullPlayer):
    def __init__(self, clock, start_fails=0, play_fails=0):
        super().__init__(clock, message="")
        self.start_fails, self.play_fails = start_fails, play_fails

    def start(self, wav, pos=0.0, volume=1.0, device="default"):
        if self.start_fails:
            self.start_fails -= 1
            raise S.PlayerError("Couldn't open the sound output: the sound output is busy with another program (code 4)")
        super().start(wav, pos, volume, device)

    def failed(self):
        if self.wav is not None and self.play_fails and self.position() > 1.0:
            self.play_fails -= 1
            return "The sound stopped (aplay quit)"
        return None


class PlayerTrouble(Base):
    def test_an_error_while_playing_is_tried_again_from_the_same_place(self):
        a = add_song(self.songs, "Alpha", 10.0)
        p = Flaky(self.clock, play_fails=1)
        st = self.station(player=p, playlist=[a])
        st.command({"cmd": "play"})
        with self.assertLogs("goveelights", "WARNING"):
            self.run_for(st, 2.0)
        self.assertEqual(p.starts, 2)
        self.assertEqual(st.phase, "playing")
        self.assertGreater(st.brief()["now"]["pos"], 1.0)        # carried on, not from the start
        self.assertIsNone(st.view()["message"])

    def test_a_second_failure_pauses_with_the_reason(self):
        a = add_song(self.songs, "Alpha", 10.0)
        p = Flaky(self.clock, start_fails=5)
        st = self.station(player=p, playlist=[a])
        with self.assertLogs("goveelights", "WARNING"):
            v = st.command({"cmd": "play"})
        self.assertTrue(v["on_air"])
        self.assertTrue(v["paused"])
        self.assertIn("busy with another program", v["message"])
        self.assertIn("Tap Play to try again", v["status"])
        self.assertEqual(p.start_fails, 3)                       # tried twice, not forever
        p.start_fails = 0
        v = st.command({"cmd": "play"})                          # the owner taps Play: it plays
        self.assertEqual(v["phase"], "playing")
        self.assertIsNone(v["message"])

    def test_a_player_exception_never_stops_the_station_thread(self):
        a = add_song(self.songs, "Alpha", 10.0)
        p = S.NullPlayer(self.clock, message="")
        st = self.station(player=p, playlist=[a])
        st.command({"cmd": "play"})
        p.done = mock.Mock(side_effect=OSError("driver gone"))
        st.tick()
        self.assertEqual(st.phase, "playing")


class Frozen(S.NullPlayer):
    """A sound output that stopped taking sound without a word (a USB transmitter's sound
    card unplugged, a dead output after the PC slept): its position stops at freeze_at,
    and it says neither done nor failed."""
    freeze_at = None

    def position(self):
        p = super().position()
        return min(p, self.freeze_at) if self.freeze_at is not None else p

    def done(self):
        return False if self.freeze_at is not None else super().done()


class Stalls(Base):
    def test_a_sound_output_that_stops_moving_is_tried_again_then_paused(self):
        a = add_song(self.songs, "Alpha", 60.0)
        p = Frozen(self.clock, message="")
        st = self.station(player=p, playlist=[a])
        st.command({"cmd": "play"})
        self.run_for(st, 5.0)
        p.freeze_at = 5.0
        with self.assertLogs("goveelights", "WARNING") as cm:
            self.run_for(st, S.STALL_S + 0.5)
        self.assertEqual(p.starts, 2)                             # tried again, from where it was
        self.assertEqual(st.phase, "playing")
        self.assertTrue(any("stopped moving" in m for m in cm.output))
        p.freeze_at = 5.0                                         # still nothing: paused, with the reason
        with self.assertLogs("goveelights", "WARNING"):
            self.run_for(st, S.STALL_S + 0.5)
        v = st.view()
        self.assertEqual(v["phase"], "paused")
        self.assertIn("stopped moving", v["message"])
        self.assertIn("Tap Play to try again", v["status"])

    def test_a_song_that_never_finishes_still_goes_off_air_after_the_on_air_time(self):
        a = add_song(self.songs, "Long", 200.0)
        p = Frozen(self.clock, message="")
        self.local = datetime(2026, 12, 14, 21, 59, 0).astimezone()
        st = self.station(player=p, playlist=[a], schedule={"mode": "times", "start": "17:00", "end": "22:00"})
        self.run_for(st, 2.0)
        self.assertTrue(st.on_air)
        p.freeze_at = 30.0                     # frozen, and only ever looked at every 5 s (no watchdog)
        self.run_for(st, 3 * 3600, step=5.0)
        self.assertFalse(st.on_air)
        self.assertEqual(self.rec.calls[-1], ("hand_back",))
        self.assertTrue(st.status_line().startswith("Off air until"))

    def test_pausing_and_the_end_of_a_song_are_not_stalls(self):
        a = add_song(self.songs, "Alpha", 6.0)
        p = Frozen(self.clock, message="")
        st = self.station(player=p, playlist=[a], loop=False)
        st.command({"cmd": "play"})
        self.run_for(st, 1.0)
        st.command({"cmd": "pause"})
        self.run_for(st, 10.0)
        self.assertEqual(st.phase, "paused")
        self.assertIsNone(st.view()["message"])
        st.command({"cmd": "play"})
        self.run_for(st, 6.0)
        self.assertFalse(st.on_air)
        self.assertEqual(st.view()["message"], "The playlist has finished.")
        self.assertEqual(p.starts, 1)


class HandStarted(Base):
    def test_a_station_started_by_hand_after_its_on_air_time_ends_within_hours(self):
        a, b = (add_song(self.songs, n, 30.0) for n in ("Alpha", "Bravo"))
        self.local = datetime(2026, 12, 14, 22, 30).astimezone()                    # after 10 pm
        st = self.station(playlist=[a, b], schedule={"mode": "times", "start": "17:00", "end": "22:00"})
        st.tick()
        st.command({"cmd": "play"})
        v = st.view()
        self.assertTrue(v["on_air"])
        self.assertFalse(v["by_schedule"])
        self.assertEqual(v["hand_until"], datetime(2026, 12, 15, 1, 30).astimezone().isoformat(timespec="minutes"))
        self.run_for(st, S.HAND_MAX_S - 60, step=5.0)
        self.assertTrue(st.on_air)                                                  # loops till then
        self.run_for(st, 60 + 31, step=1.0)                                         # then the song finishes
        self.assertFalse(st.on_air)
        self.assertEqual(self.rec.calls[-1], ("hand_back",))

    def test_end_soon_finishes_the_song(self):
        a = add_song(self.songs, "Alpha", 30.0)
        st = self.station(playlist=[a])
        st.command({"cmd": "play"})
        self.run_for(st, 10.0)
        st.end_soon("lights off")
        self.assertTrue(st.on_air and st.ending)
        self.assertIsNone(st.view()["hand_until"])
        self.run_for(st, 21.0)
        self.assertFalse(st.on_air)

    def test_the_on_air_time_takes_over_a_station_started_by_hand(self):
        a = add_song(self.songs, "Alpha", 30.0)
        self.local = datetime(2026, 12, 14, 16, 59, 30).astimezone()
        st = self.station(playlist=[a], schedule={"mode": "times", "start": "17:00", "end": "22:00"})
        st.command({"cmd": "play"})
        self.assertIsNotNone(st.view()["hand_until"])
        self.run_for(st, 40.0, step=1.0)
        self.assertTrue(st.by_window)
        self.assertIsNone(st.view()["hand_until"])
        self.run_for(st, S.HAND_MAX_S + 60, step=10.0)                              # 17:00 to 20:00: on air
        self.assertTrue(st.on_air)


class Restarts(Base):
    def station_from(self, saved, **kw):
        return S.Station(self.songs, lambda: self.audio, player=S.NullPlayer(self.clock, message=""),
                         save=self.saved.append, clock=self.clock, local_now=lambda: self.local, wall=self.clock,
                         location=lambda: (40.0, -104.5), hooks=self.rec.hooks(), rng=random.Random(7), settings=saved)

    def test_a_stop_holds_for_the_night_after_a_restart(self):
        a = add_song(self.songs, "A", 60.0)
        self.local = datetime(2026, 12, 14, 19, 0).astimezone()
        st = self.station(playlist=[a], schedule={"mode": "times", "start": "17:00", "end": "22:00"})
        self.run_for(st, 2.0)
        self.assertTrue(st.on_air)
        st.command({"cmd": "stop"})
        saved = json.loads(json.dumps(self.saved[-1]))
        self.assertEqual(saved["done_window"], datetime(2026, 12, 14, 17, 0).astimezone().isoformat())
        st2 = self.station_from(saved)                                          # the app restarts
        self.run_for(st2, 3.0)
        self.assertFalse(st2.on_air)
        self.assertTrue(st2.status_line().startswith("Off air"))
        self.assertNotIn("done_window", st2.view())
        self.local = datetime(2026, 12, 15, 17, 0, 1).astimezone()              # tomorrow: on air again
        self.run_for(st2, 2.0)
        self.assertTrue(st2.on_air)

    def test_a_show_running_at_a_restart_carries_on(self):
        a = add_song(self.songs, "A", 60.0)
        self.local = datetime(2026, 12, 14, 19, 0).astimezone()
        st = self.station(playlist=[a], schedule={"mode": "times", "start": "17:00", "end": "22:00"})
        st.command({"cmd": "stop"})          # (an old stop from another night doesn't matter)
        self.run_for(st, 2.0)
        st.command({"cmd": "play"})
        self.assertTrue(st.on_air)
        self.assertNotIn("done_window", self.saved[-1])                         # on air: nothing held
        st2 = self.station_from(json.loads(json.dumps(self.saved[-1])))
        self.run_for(st2, 2.0)
        self.assertTrue(st2.on_air)

    def test_a_finished_playlist_stays_finished_after_a_restart(self):
        a = add_song(self.songs, "A", 5.0)
        self.local = datetime(2026, 12, 14, 19, 0).astimezone()
        st = self.station(playlist=[a], loop=False, schedule={"mode": "times", "start": "17:00", "end": "22:00"})
        self.run_for(st, 7.0)
        self.assertFalse(st.on_air)
        st2 = self.station_from(json.loads(json.dumps(self.saved[-1])))
        self.run_for(st2, 2.0)
        self.assertFalse(st2.on_air)


# ====================================================================== the on-air time
class OnAir(Base):
    def setUp(self):
        super().setUp()
        self.local = datetime(2026, 12, 14, 16, 0).astimezone()      # a Monday
        _, sunset = sched.sun_times(self.local.date(), 40.0, -104.5)
        self.sunset = sunset.astimezone().replace(second=0, microsecond=0)

    def test_from_sunset_until_ten(self):
        a, b = (add_song(self.songs, n, 30.0) for n in ("Alpha", "Bravo"))
        st = self.station(playlist=[a, b], schedule={"mode": "sunset", "end": "22:00"})
        st.tick()
        self.assertFalse(st.on_air)
        self.assertEqual(st.status_line(), f"Off air until sunset ({S.clock_text(self.sunset)})")
        self.assertEqual(st.view()["window"]["start"], self.sunset.isoformat(timespec="minutes"))
        self.local = self.sunset - timedelta(seconds=2)
        st.tick(self.clock.t + 1)
        self.assertFalse(st.on_air)
        self.clock.t += 2
        self.local = self.sunset + timedelta(seconds=1)
        st.tick()
        self.assertTrue(st.on_air)
        self.assertTrue(st.view()["by_schedule"])
        self.assertEqual(self.rec.calls[0], ("on_air", "concert-whole-band"))
        # 10 pm: the song playing finishes, then it hands back
        self.local = datetime(2026, 12, 14, 21, 59, 50).astimezone()
        self.clock.t += 3
        st.tick()
        pos = st.brief()["now"]["pos"]
        self.run_for(st, 15.0, step=1.0)
        self.assertTrue(st.on_air)                               # still finishing the song
        self.assertTrue(st.view()["ending"])
        self.assertIsNone(st.brief()["next"])
        self.run_for(st, 30.0 - pos - 15.0 + 1.0, step=1.0)
        self.assertFalse(st.on_air)
        self.assertEqual(self.rec.calls[-1], ("hand_back",))
        self.assertTrue(st.status_line().startswith("Off air until sunset tomorrow ("))
        # stopped by the window's end: it doesn't start again the same evening
        self.run_for(st, 60.0, step=5.0)
        self.assertFalse(st.on_air)

    def test_between_times_on_chosen_days_and_a_restart_mid_window(self):
        a = add_song(self.songs, "Alpha", 30.0)
        st = self.station(playlist=[a], schedule={"mode": "times", "start": "18:00", "end": "21:00", "days": [1, 2]})
        st.tick()
        self.assertEqual(st.status_line(), "Off air until tomorrow at 6:00 pm")       # Tuesday
        self.local = datetime(2026, 12, 14, 19, 0).astimezone()                       # Monday: not ticked
        self.clock.t += 2
        st.tick()
        self.assertFalse(st.on_air)
        self.local = datetime(2026, 12, 15, 19, 30).astimezone()                      # Tuesday mid-window
        self.clock.t += 2
        st.tick()
        self.assertTrue(st.on_air)
        st.command({"cmd": "stop"})                              # stopped by the owner: stays off tonight
        self.clock.t += 2
        st.tick()
        self.assertFalse(st.on_air)
        st.command({"cmd": "play"})                              # unless played again
        self.assertTrue(st.on_air)
        self.assertTrue(st.by_window)

    def test_an_end_time_before_sunset_means_no_station_that_day(self):
        st = self.station(schedule={"mode": "sunset", "end": "16:30", "days": [0]})
        self.assertIsNone(S.window_on(self.local.date(), st.settings()["schedule"], (40.0, -104.5)))
        w = S.window_on(self.local.date(), {"mode": "sunset", "end": "01:00", "days": [0]}, (40.0, -104.5))
        self.assertEqual(w[1], datetime(2026, 12, 15, 1, 0).astimezone())

    def test_no_days_ticked(self):
        a = add_song(self.songs, "Alpha")
        st = self.station(playlist=[a], schedule={"mode": "sunset", "days": []})
        self.assertEqual(st.status_line(), "Off air: no days are ticked")

    def test_a_window_long_over_fades_out(self):
        a = add_song(self.songs, "Alpha", 60.0)
        st = self.station(playlist=[a], schedule={"mode": "times", "start": "18:00", "end": "18:01"})
        self.local = datetime(2026, 12, 14, 18, 0, 30).astimezone()
        st.tick()
        self.assertTrue(st.on_air)
        self.local = datetime(2026, 12, 14, 18, 9).astimezone()                       # the PC slept
        self.clock.t += 1.5
        st.tick()
        self.assertIsNotNone(st.fade)
        self.run_for(st, 5.0, step=0.5)
        self.assertLess(st.player.volume, 0.6)
        self.assertTrue(st.on_air)
        self.run_for(st, 5.5, step=0.5)
        self.assertFalse(st.on_air)
        self.assertEqual(self.rec.calls[-1], ("hand_back",))

    def test_a_song_much_too_long_fades_at_the_end_time(self):
        a = add_song(self.songs, "Alpha", 40.0)
        st = self.station(playlist=[a], schedule={"mode": "times", "start": "18:00", "end": "18:01"})
        self.local = datetime(2026, 12, 14, 18, 0, 50).astimezone()
        st.tick()
        with mock.patch.object(S, "MAX_SONG_S", 20.0):
            self.run_for(st, 12.0, step=1.0)
            self.assertIsNotNone(st.fade)
            self.run_for(st, 11.0, step=1.0)
        self.assertFalse(st.on_air)


# ====================================================================== the lights' clock
class LightsClock(Base):
    def test_the_lights_follow_the_players_position_plus_the_offset(self):
        a = add_song(self.songs, "Alpha", 20.0)
        st = self.station(playlist=[a], offset_ms=100)
        st.command({"cmd": "play"})
        for _ in range(37):
            self.clock.t += 0.137
            st.tick()
            pos = st.player.position()
            s = self.audio.station_state(self.clock.t)
            self.assertAlmostEqual(s["pos"], pos, delta=1e-6)
            self.assertAlmostEqual(s["lights"], pos + (A.OFFSET_MS + 100) / 1000.0, delta=FRAME)
            # a frame drawn a little later (between the station's words) runs on with the music
            later = self.clock.t + 0.03
            snap = self.audio.snapshot(later)
            self.assertEqual(snap["source"], "station")
            want = st.song.features(pos + 0.03 + (A.OFFSET_MS + 100) / 1000.0)
            self.assertAlmostEqual(snap["energy"], want["energy"], places=6)
            self.assertAlmostEqual(snap["beat_age"], want["beat_age"], places=6)

    def test_the_station_wins_over_a_browser_song_and_the_phones(self):
        a = add_song(self.songs, "Alpha", 20.0)
        b = self.songs.get(add_song(self.songs, "Bravo", 20.0, bpm=90.0))
        self.audio.song_play(b, 5.0, True, now=self.clock.t)
        self.audio.update({"level": 0.5, "bass": 0.5, "bpm": 128, "phase": 0.0}, now=self.clock.t, client="phone")
        self.assertEqual(self.audio.snapshot(self.clock.t)["source"], "song")
        st = self.station(playlist=[a])
        st.command({"cmd": "play"})
        self.assertEqual(self.audio.snapshot(self.clock.t)["source"], "station")
        self.assertFalse(self.audio.basic(self.clock.t))
        st.command({"cmd": "stop"})
        self.assertEqual(self.audio.snapshot(self.clock.t)["source"], "song")   # the browser's again

    def test_a_silent_station_stops_driving(self):
        a = add_song(self.songs, "Alpha", 20.0)
        st = self.station(playlist=[a])
        st.command({"cmd": "play"})
        self.assertIsNotNone(self.audio.snapshot(self.clock.t))
        self.assertIsNone(self.audio.snapshot(self.clock.t + A.STATION_HOLD + 0.1))   # its thread stuck: let go

    def test_tap_along_for_the_station(self):
        a = add_song(self.songs, "Alpha", 20.0)
        st = self.station(playlist=[a])
        st.command({"cmd": "play"})
        self.clock.t += 8.0
        st.tick()
        # taps 80 ms after each beat: the radio is that late; beats every 0.5 s
        taps = [round((self.clock.t - (b + 0.08 + st.player.t0 - st.player.base)) * 1000) for b in (5.0, 5.5, 6.0, 6.5, 7.0, 7.5)]
        r = self.audio.calibrate("station", taps, now=self.clock.t)
        self.assertEqual(r["offset_ms"], -80)
        with self.assertRaises(ValueError):
            A.AudioState(clock=self.clock).calibrate("station", taps)


# ====================================================================== Windows waveOut
class WaveOutLayout(unittest.TestCase):
    """The structures handed to winmm, checked against the Windows SDK on any computer:
    a wrong size or offset would make the sound card read the wrong memory."""
    P64 = ctypes.sizeof(ctypes.c_void_p) == 8

    def test_sizes(self):
        self.assertEqual(ctypes.sizeof(S.WAVEFORMATEX), 18)
        self.assertEqual(ctypes.sizeof(S.WAVEHDR), 48 if self.P64 else 32)
        self.assertEqual(ctypes.sizeof(S.MMTIME), 12)
        self.assertEqual(ctypes.sizeof(S.WAVEOUTCAPSW), 84)
        self.assertEqual((ctypes.sizeof(S.DWORD), ctypes.sizeof(S.WORD), ctypes.sizeof(S.UINT)), (4, 2, 4))

    def test_field_offsets(self):
        f = S.WAVEFORMATEX
        self.assertEqual([getattr(f, n).offset for n in ("wFormatTag", "nChannels", "nSamplesPerSec", "nAvgBytesPerSec",
                                                         "nBlockAlign", "wBitsPerSample", "cbSize")],
                         [0, 2, 4, 8, 12, 14, 16])
        h = S.WAVEHDR
        want = [0, 8, 12, 16, 24, 28, 32, 40] if self.P64 else [0, 4, 8, 12, 16, 20, 24, 28]
        self.assertEqual([getattr(h, n).offset for n in ("lpData", "dwBufferLength", "dwBytesRecorded", "dwUser",
                                                         "dwFlags", "dwLoops", "lpNext", "reserved")], want)
        self.assertEqual((S.MMTIME.wType.offset, S.MMTIME.u.offset), (0, 4))
        self.assertEqual(S.WAVEOUTCAPSW.szPname.offset, 8)
        self.assertEqual(S.WAVEOUTCAPSW.dwSupport.offset, 80)

    def test_constants(self):
        self.assertEqual((S.WAVE_MAPPER, S.WHDR_DONE, S.TIME_SAMPLES, S.WAVERR_STILLPLAYING), (0xFFFFFFFF, 1, 2, 33))


class FakeMM:
    """winmm's waveOut functions, played by Python: a sound card that plays the buffers
    it is handed in real time, as Windows does."""

    def __init__(self, names=("Speakers (Realtek)", "Line Out (USB Audio)"), open_result=0, write_fail_at=None):
        self.names = list(names)
        self.open_result = open_result
        self.write_fail_at = write_fail_at
        self.queue = []                  # (hdr, frames)
        self.data = bytearray()
        self.calls = []
        self.handle = None
        self.played_paused = 0.0
        self.t0 = None
        self.paused_at = None
        self.volume = None
        self.lock = threading.Lock()

    def waveOutGetNumDevs(self):
        return len(self.names)

    def waveOutGetDevCapsW(self, i, pcaps, size):
        caps = pcaps._obj
        for k, ch in enumerate(self.names[i][:31]):
            caps.szPname[k] = ord(ch)
        return 0

    def waveOutOpen(self, ph, dev, pfmt, cb, inst, flags):
        self.calls.append(("open", dev))
        if self.open_result:
            return self.open_result
        fmt = pfmt._obj
        self.rate, self.block = fmt.nSamplesPerSec, fmt.nBlockAlign
        assert fmt.wBitsPerSample == 16 and fmt.nAvgBytesPerSec == fmt.nSamplesPerSec * fmt.nBlockAlign
        ph._obj.value = 0x1234
        self.handle = 0x1234
        self.t0 = time.monotonic()
        threading.Thread(target=self._card, daemon=True).start()
        return 0

    def _card(self):
        """The sound card marks the buffers it has played as done, by itself."""
        while self.handle is not None:
            with self.lock:
                self._played()
            time.sleep(0.005)

    def _played(self):
        t = (self.paused_at if self.paused_at is not None else time.monotonic()) - self.t0 - self.played_paused
        total = sum(n for _, n in self.queue)
        played = min(total, int(t * self.rate))
        end = 0
        for hdr, n in self.queue:
            end += n
            if end <= played:
                hdr.dwFlags |= S.WHDR_DONE
        return played

    def waveOutPrepareHeader(self, h, ph, size):
        assert getattr(h, "value", h) == 0x1234 and size == ctypes.sizeof(S.WAVEHDR)
        ph._obj.dwFlags |= S.WHDR_PREPARED
        return 0

    def waveOutWrite(self, h, ph, size):
        hdr = ph._obj
        if self.write_fail_at is not None and len(self.queue) >= self.write_fail_at:
            return 5
        assert hdr.dwFlags & S.WHDR_PREPARED
        with self.lock:
            if not self.queue:
                self.t0 = time.monotonic()
            hdr.dwFlags |= S.WHDR_INQUEUE
            self.data += ctypes.string_at(hdr.lpData, hdr.dwBufferLength)
            self.queue.append((hdr, hdr.dwBufferLength // self.block))
        return 0

    def waveOutUnprepareHeader(self, h, ph, size):
        hdr = ph._obj
        with self.lock:
            self._played()
        if hdr.dwFlags & S.WHDR_INQUEUE and not hdr.dwFlags & S.WHDR_DONE:
            return S.WAVERR_STILLPLAYING
        hdr.dwFlags &= ~S.WHDR_PREPARED
        self.calls.append("unprepare")
        return 0

    def waveOutGetPosition(self, h, pt, size):
        assert size == ctypes.sizeof(S.MMTIME) and pt._obj.wType == S.TIME_SAMPLES
        with self.lock:
            pt._obj.u.sample = self._played()
        return 0

    def waveOutSetVolume(self, h, v):
        self.volume = v
        return 0

    def waveOutPause(self, h):
        self.paused_at = time.monotonic()
        return 0

    def waveOutRestart(self, h):
        self.played_paused += time.monotonic() - self.paused_at
        self.paused_at = None
        return 0

    def waveOutReset(self, h):
        self.calls.append("reset")
        with self.lock:
            for hdr, _ in self.queue:
                hdr.dwFlags |= S.WHDR_DONE
        return 0

    def waveOutClose(self, h):
        self.calls.append("close")
        self.handle = None
        return 0

    def waveOutGetErrorTextW(self, code, buf, n):
        return 1


class WaveOutWithAFakeCard(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = self.dir / "a.wav"
        self.path.write_bytes(wav_bytes(0.6, rate=44100, ch=2, ramp=True))
        self.wav = S.Wav(self.path)

    def wait(self, cond, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.01)
        return False

    def test_plays_every_sample_in_order_reports_the_true_position_and_cleans_up(self):
        mm = FakeMM()
        p = S.WaveOutPlayer(dll=mm)
        self.assertTrue(p.ok)
        self.assertEqual(p.outputs(), ["Speakers (Realtek)", "Line Out (USB Audio)"])
        p.start(self.wav, 0.0, 1.0, "Line Out (USB Audio)")
        self.assertEqual(mm.calls[0], ("open", 1))
        self.assertEqual(mm.volume, 0xFFFFFFFF)
        time.sleep(0.25)
        pos = p.position()
        self.assertTrue(0.1 < pos < 0.45, pos)
        self.assertTrue(self.wait(p.done))
        self.assertAlmostEqual(p.position(), 0.6, places=3)
        self.assertEqual(bytes(mm.data), self.path.read_bytes()[44:])
        p.stop()
        self.assertEqual(mm.calls[-2:], ["reset", "close"])
        self.assertIsNone(mm.handle)
        self.assertIsNone(p.failed())

    def test_start_part_way_pause_resume_and_stop_mid_song(self):
        mm = FakeMM()
        p = S.WaveOutPlayer(dll=mm)
        with self.assertLogs("goveelights", "WARNING"):
            p.start(self.wav, 0.3, 0.5, "No such output")
        self.assertEqual(mm.calls[0], ("open", S.WAVE_MAPPER))           # gone: the default output
        self.assertEqual(mm.volume, (0x8000 << 16) | 0x8000)
        self.assertGreaterEqual(p.position(), 0.3)
        time.sleep(0.1)
        p.pause()
        a = p.position()
        time.sleep(0.15)
        self.assertAlmostEqual(p.position(), a, places=3)
        p.resume()
        time.sleep(0.05)
        self.assertGreater(p.position(), a)
        p.stop()                                                          # buffers still queued
        self.assertIn("reset", mm.calls)
        self.assertEqual(mm.calls[-1], "close")
        self.assertFalse(p.done())

    def test_a_busy_card_says_so(self):
        p = S.WaveOutPlayer(dll=FakeMM(open_result=4))
        with self.assertRaises(S.PlayerError) as cm:
            p.start(self.wav)
        self.assertIn("busy with another program", str(cm.exception))

    def test_a_write_failure_is_reported_not_hung(self):
        mm = FakeMM(write_fail_at=S.WaveOutPlayer.NBUF)
        p = S.WaveOutPlayer(dll=mm)
        p.start(self.wav)
        self.assertTrue(self.wait(lambda: p.failed() is not None))
        self.assertIn("Couldn't hand the sound card the next piece", p.failed())
        t = time.monotonic()
        p.stop()
        self.assertLess(time.monotonic() - t, 1.5)
        self.assertEqual(mm.calls[-1], "close")

    def test_outputs_with_the_same_short_name_each_open_their_own_device(self):
        mm = FakeMM(names=("Speakers (High Definition Audio Device)", "Speakers (High Definition Audio Device) 2",
                           "", "Line Out (USB Audio)"))
        p = S.WaveOutPlayer(dll=mm)
        outs = p.outputs()
        self.assertEqual(outs, ["Speakers (High Definition Audio", "Speakers (High Definition Audio (2)",
                                "Sound output 3", "Line Out (USB Audio)"])
        self.assertEqual(p._device_id("Line Out (USB Audio)"), 3)
        self.assertEqual(p._device_id("Speakers (High Definition Audio (2)"), 1)
        mm.names.insert(0, "Headphones")                                  # plugged in: the IDs move
        self.assertEqual(p._device_id("Line Out (USB Audio)"), 4)

    def test_an_output_that_appears_after_the_start_clears_no_sound(self):
        mm = FakeMM(names=())
        p = S.WaveOutPlayer(dll=mm)
        self.assertFalse(p.info()["ok"])
        mm.names.append("Line Out (USB Audio)")
        self.assertFalse(p.info()["ok"])                                  # (looked at every few seconds)
        p._checked = float("-inf")
        self.assertEqual(p.info(), {"kind": "windows", "ok": True, "error": None})
        mm.names.clear()
        p.check(force=True)
        self.assertFalse(p.ok)
        mm.names.append("Line Out (USB Audio)")
        p.start(self.wav)                                                 # opened: there is one
        self.assertTrue(p.ok)
        p.stop()

    def test_no_cards(self):
        p = S.WaveOutPlayer(dll=FakeMM(names=()))
        self.assertFalse(p.ok)
        self.assertEqual(p.info()["error"], S.NO_OUTPUT)


@unittest.skipUnless(sys.platform == "win32", "the real waveOut needs Windows")
class WaveOutOnWindows(unittest.TestCase):
    def test_plays_silence_and_counts_samples(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / "s.wav").write_bytes(wav_bytes(0.5, 44100, 2))
        p = S.WaveOutPlayer()
        if not p.ok:
            self.skipTest("no sound output on this computer")
        p.start(S.Wav(d / "s.wav"), 0.0, 0.0)
        time.sleep(0.25)
        self.assertGreater(p.position(), 0.05)
        end = time.monotonic() + 3
        while not p.done() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertTrue(p.done())
        p.stop()


# ====================================================================== the house
class House(unittest.TestCase):
    """The station in the controller: the look on air, the normal schedule handed back."""

    def rig(self, now, station=None, schedule=None):
        r = Rig(self, now, {"schedule": dict(SCH, **(schedule or {}))})
        self.addCleanup(r.ctl.station.shutdown)
        st = r.ctl.station
        st.player = S.NullPlayer(r.clock.time, message="")
        st.clock = r.clock.time
        self.ids = [add_song(r.ctl.songs, n, 30.0) for n in ("Alpha", "Bravo")]
        st.update({"playlist": self.ids, **(station or {})})
        return r

    def run_for(self, r, seconds, step=1.0):
        end = r.clock.t + seconds
        while r.clock.t < end - 1e-9:
            r.clock.t = min(end, r.clock.t + step)
            r.ctl._tick_once(r.clock.t)
            if int(r.clock.t) % 10 == 0:
                r.ctl._schedule_tick()
            r.ctl.station.tick()

    def test_sunset_on_air_then_the_normal_schedule_again(self):
        day = datetime(2026, 12, 14).date()
        on = sched.window(day, SCH)[0]                      # the normal schedule: on at sunset too
        r = self.rig(on - timedelta(minutes=2), station={"schedule": {"mode": "sunset", "end": "20:00"}})
        ctl = r.ctl
        self.run_for(r, 60)
        self.assertFalse(ctl.station.on_air)
        self.run_for(r, 120)
        self.assertTrue(ctl.station.on_air)
        self.assertEqual((ctl.playing or {}).get("id"), "concert-whole-band")
        self.assertTrue(ctl.engine.live)
        self.run_for(r, 30)                                  # the schedule's checks don't take it over
        self.assertEqual((ctl.playing or {}).get("id"), "concert-whole-band")
        e = ctl.engine
        self.assertEqual(e.audio.snapshot(e.wall())["source"], "station")
        self.assertEqual(ctl.status()["station"]["on_air"], True)
        self.assertEqual(ctl.status()["station"]["now"]["name"] in ("Alpha", "Bravo"), True)
        self.assertEqual(e.master["bpm"], 120.0)
        # 8 pm: finishes the song, then back to the normal schedule's look (warm white till 11)
        r.clock.t = datetime(2026, 12, 14, 19, 59, 58).astimezone().timestamp()
        self.run_for(r, 40)
        self.assertFalse(ctl.station.on_air)
        self.assertEqual((ctl.playing or {}).get("id"), "warm-white")
        self.assertTrue(ctl.engine.live)
        self.assertIsNone(e.audio.snapshot(e.wall()))

    def test_without_a_schedule_the_house_goes_back_to_what_it_showed(self):
        r = self.rig(datetime(2026, 12, 14, 19, 0).astimezone(), schedule={"enabled": False})
        ctl = r.ctl
        ctl.play_preset("warm-white")
        ctl.set_live(True)
        ctl.station_cmd({"cmd": "play"})
        self.assertEqual(ctl.playing["id"], "concert-whole-band")
        ctl.station_cmd({"cmd": "stop"})
        self.assertEqual(ctl.playing["id"], "warm-white")
        self.assertTrue(ctl.engine.live)
        # lights off before: off again after
        ctl.stop()
        ctl.station_cmd({"cmd": "play"})
        self.assertTrue(ctl.engine.live)
        ctl.station_cmd({"cmd": "stop"})
        self.assertFalse(ctl.engine.live)

    def test_a_station_started_by_hand_ends_when_the_schedule_turns_the_lights_off(self):
        r = self.rig(datetime(2026, 12, 14, 22, 58).astimezone(), station={"loop": True})
        ctl = r.ctl
        self.run_for(r, 10)
        ctl.station_cmd({"cmd": "play"})
        self.assertTrue(ctl.station.on_air)
        self.run_for(r, 60)
        self.assertTrue(ctl.station.on_air)                 # 10:59 pm: the lights are on till 11
        self.run_for(r, 120)                                # 11 pm: the song finishes, then lights off
        self.assertFalse(ctl.station.on_air)
        self.assertFalse(ctl.engine.live)

    def test_settings_persist_and_the_look_must_exist(self):
        r = self.rig(datetime(2026, 12, 14, 19, 0).astimezone())
        r.ctl.station_update({"frequency": "101.3", "look": "warm-white"})
        saved = json.loads((Path(r.tmp) / "cfg.json").read_text())
        self.assertEqual(saved["station"]["frequency"], "101.3")
        self.assertEqual(saved["station"]["playlist"], self.ids)
        with self.assertRaises(ValueError):
            r.ctl.station_update({"look": "no-such-preset"})

    def test_deleting_a_song_takes_its_sound_too(self):
        r = self.rig(datetime(2026, 12, 14, 19, 0).astimezone())
        sid = self.ids[0]
        self.assertTrue(r.ctl.songs.audio_path(sid).exists())
        r.ctl.song_delete(sid)
        self.assertFalse(r.ctl.songs.audio_path(sid).exists())
        self.assertEqual(r.ctl.station.settings()["playlist"], [self.ids[1]])


# ====================================================================== the endpoints
class Endpoints(unittest.TestCase):
    def setUp(self):
        self.r = Rig(self, datetime(2026, 12, 14, 19, 0).astimezone())
        st = self.r.ctl.station
        st.player = S.NullPlayer(self.r.clock.time, message="")
        st.clock = self.r.clock.time
        self.addCleanup(st.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(M.set_house_map, None)
        srv = Server(("127.0.0.1", 0), make_handler(self.r.ctl, lambda: None, Auth(Path(tmp.name) / "auth.json")))
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.base = f"http://127.0.0.1:{srv.server_address[1]}/api/"
        self.sid = self.r.ctl.songs.save(song_map(duration=3.0, name="Jingle Bell Rock"))["id"]

    def call(self, path, body=None, method=None, headers=None, raw=None):
        h = {"Content-Type": "application/json", "X-Requested-With": "lights", **(headers or {})}
        data = raw if raw is not None else None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data, method=method or ("POST" if data is not None else "GET"),
                                     headers={k: v for k, v in h.items() if v})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                b = r.read()
                return r.status, (json.loads(b) if r.headers.get("Content-Type", "").startswith("application/json") else b), r.headers
        except urllib.error.HTTPError as e:
            b = e.read()
            try:
                return e.code, json.loads(b or b"{}"), e.headers
            except ValueError:
                return e.code, b, e.headers

    def put(self, sid, data, part=None, parts=None, ctype="audio/wav"):
        q = f"song/audio?id={sid}" + (f"&part={part}&parts={parts}" if part is not None else "")
        return self.call(q, raw=data, method="PUT", headers={"Content-Type": ctype})

    def test_upload_whole_then_listed_then_range_requests(self):
        w = wav_bytes(1.0, 44100, 2, ramp=True)
        code, j, _ = self.put(self.sid, w)
        self.assertEqual((code, j["ok"], j["done"], j["received"]), (200, True, True, len(w)))
        p = self.r.ctl.songs.audio_path(self.sid)
        self.assertEqual(p.read_bytes(), w)
        self.assertEqual(p.parent.name, "user_songs")
        self.assertEqual(list(p.parent.glob(".upload-*")), [])
        code, j, _ = self.call("songs")
        self.assertTrue(j["songs"][0]["audio"])
        code, body, h = self.call(f"song/audio?id={self.sid}")
        self.assertEqual((code, body, h["Content-Type"], h["Accept-Ranges"]), (200, w, "audio/wav", "bytes"))
        code, body, h = self.call(f"song/audio?id={self.sid}", headers={"Range": "bytes=0-99"})
        self.assertEqual((code, body, h["Content-Range"]), (206, w[:100], f"bytes 0-99/{len(w)}"))
        code, body, h = self.call(f"song/audio?id={self.sid}", headers={"Range": "bytes=1000-"})
        self.assertEqual((code, body), (206, w[1000:]))
        code, body, h = self.call(f"song/audio?id={self.sid}", headers={"Range": "bytes=-10"})
        self.assertEqual((code, body), (206, w[-10:]))
        code, body, h = self.call(f"song/audio?id={self.sid}", headers={"Range": f"bytes={len(w)}-"})
        self.assertEqual((code, h["Content-Range"]), (416, f"bytes */{len(w)}"))
        code, body, h = self.call(f"song/audio?id={self.sid}", headers={"Range": "bytes=0-10,20-30"})
        self.assertEqual(code, 206)

    def test_upload_in_parts(self):
        w = wav_bytes(1.0, 48000, 2)
        cuts = [0, 7, 30000, 120000, len(w)]                    # a first part smaller than the header
        for k in range(4):
            code, j, _ = self.put(self.sid, w[cuts[k]:cuts[k + 1]], k, 4)
            self.assertEqual(code, 200, j)
            self.assertEqual(j["done"], k == 3)
            self.assertEqual(j["received"], cuts[k + 1])
            self.assertEqual(self.r.ctl.songs.audio_path(self.sid).exists(), k == 3)
        self.assertEqual(self.r.ctl.songs.audio_path(self.sid).read_bytes(), w)
        # counting from 1 works too
        sid2 = self.r.ctl.songs.save(song_map(duration=3.0, name="Two"))["id"]
        self.assertEqual(self.put(sid2, w[:1000], 1, 2)[1]["done"], False)
        self.assertEqual(self.put(sid2, w[1000:], 2, 2)[1]["done"], True)
        self.assertEqual(self.r.ctl.songs.audio_path(sid2).read_bytes(), w)

    def test_parts_out_of_order_start_again(self):
        w = wav_bytes(1.0)
        self.assertEqual(self.put(self.sid, w[:5000], 0, 3)[0], 200)
        code, j, _ = self.put(self.sid, w[10000:], 2, 3)
        self.assertEqual(code, 400)
        self.assertIn("send the song's sound again from the start", j["error"])
        self.assertFalse(self.r.ctl.songs.audio_path(self.sid).exists())
        self.assertEqual(list(self.r.ctl.songs.dir.glob(".upload-*")), [])

    def test_bad_wav_rejected_and_nothing_kept(self):
        for bad in (b"ID3\x04mp3 data here" * 10, wav_bytes(1.0, 22050), wav_bytes(1.0, bits=24), b"RIFF"):
            code, j, _ = self.put(self.sid, bad)
            self.assertEqual(code, 400, bad[:20])
            self.assertIn("16-bit WAV", j["error"])
        self.assertFalse(self.r.ctl.songs.audio_path(self.sid).exists())
        self.assertEqual(list(self.r.ctl.songs.dir.glob(".upload-*")), [])
        code, j, _ = self.put(self.sid, b"RIFF\x00\x00\x00\x00WAVE", 0, 2)        # a bad header fails early
        self.assertEqual(code, 200)
        code, j, _ = self.put(self.sid, b"junk", 1, 2)
        self.assertEqual(code, 400)

    def test_caps(self):
        w = wav_bytes(1.0)
        with mock.patch.object(self.r.ctl.uploads, "cap", 50_000):
            code, j, _ = self.put(self.sid, w[:40_000], 0, 2)
            self.assertEqual(code, 200)
            code, j, _ = self.put(self.sid, w[40_000:], 1, 2)
            self.assertEqual(code, 413)
            self.assertIn("too big", j["error"])
        self.assertEqual(list(self.r.ctl.songs.dir.glob(".upload-*")), [])
        # the whole request over the hard cap is refused before reading it
        req = urllib.request.Request(self.base + f"song/audio?id={self.sid}", b"x", method="PUT",
                                     headers={"X-Requested-With": "lights",
                                              "Content-Length": str(S.UPLOAD_CAP + 1)})
        try:
            urllib.request.urlopen(req, timeout=10)
            self.fail("not refused")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 413)
        except (urllib.error.URLError, ConnectionError):
            pass                                                 # hung up on: refused too

    def test_ids_and_guards(self):
        w = wav_bytes(0.2)
        for bad in ("../../govee_config", "..%2F..%2Fx", "", "A-Upper", "x" * 80, "nope-123456"):
            code, j, _ = self.put(bad, w)
            self.assertEqual(code, 400, bad)
        self.assertFalse(any(Path(self.r.tmp).glob("*.wav")))
        self.assertEqual(self.call("song/audio?id=../cfg", raw=None)[0], 400)
        self.assertEqual(self.call(f"song/audio?id={self.sid}")[0], 404)                  # no sound yet
        code, j, _ = self.call(f"song/audio?id={self.sid}", raw=w, method="PUT", headers={"X-Requested-With": ""})
        self.assertEqual(code, 403)
        self.assertEqual(self.call(f"songs/audio?id={self.sid}", raw=w, method="PUT")[0], 404)

    def test_station_endpoints_and_status(self):
        self.put(self.sid, wav_bytes(3.0))
        code, j, _ = self.call("station")
        self.assertEqual((code, j["ok"], j["on_air"], j["frequency"]), (200, True, False, "88.1"))
        self.assertIn("player", j)
        self.assertEqual(set(j["player"]), {"kind", "ok", "error"})
        code, j, _ = self.call("station", {"frequency": "200"})
        self.assertEqual(code, 400)
        self.assertIn("87.5", j["error"])
        code, j, _ = self.call("station", {"playlist": [self.sid], "frequency": "89.3", "gap_s": 0})
        self.assertEqual((code, j["playlist"], j["frequency"]), (200, [self.sid], "89.3"))
        code, j, _ = self.call("station/cmd", {"cmd": "play"})
        self.assertEqual((code, j["on_air"], j["now"]["id"], j["now"]["name"]), (200, True, self.sid, "Jingle Bell Rock"))
        self.assertTrue(j["status"].startswith("On air: Jingle Bell Rock, 0:00 of 0:03"))
        code, j, _ = self.call("status")
        self.assertEqual(j["station"]["on_air"], True)
        self.assertEqual(j["station"]["now"]["id"], self.sid)
        self.assertEqual(self.call("station/cmd", {"cmd": "explode"})[0], 400)
        code, j, _ = self.call("station/cmd", {"cmd": "stop"})
        self.assertFalse(j["on_air"])
        code, j, _ = self.call("music/live")
        self.assertIn("station", j)

    def test_the_visitor_page_hears_only_the_song_on_air(self):
        ctl = self.r.ctl
        other = ctl.songs.save(song_map(duration=3.0, name="Not on air"))["id"]
        self.put(self.sid, wav_bytes(3.0))
        self.put(other, wav_bytes(3.0))
        with ctl.cfg.lock:
            ctl.cfg.data.setdefault("visitor", {}).update(enabled=True, token="tok123")
        vis = self.base.replace("/api/", "/api/visit/tok123/")
        def get(p, headers=None):
            req = urllib.request.Request(vis + p, headers=headers or {})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()
        self.assertEqual(json.loads(get("station")[1]), {"station": None})       # no station set up
        ctl.station_update({"playlist": [self.sid]})
        st = json.loads(get("station")[1])["station"]
        self.assertEqual((st["frequency"], st["on_air"], st["now"]), ("88.1", False, None))
        self.assertEqual(get(f"audio?id={self.sid}")[0], 404)                     # off air: nothing to hear
        ctl.station_cmd({"cmd": "play"})
        st = json.loads(get("station")[1])["station"]
        self.assertEqual(st["now"]["id"], self.sid)
        code, body = get(f"audio?id={self.sid}", {"Range": "bytes=0-43"})
        self.assertEqual((code, body[:4]), (206, b"RIFF"))
        self.assertEqual(get(f"audio?id={other}")[0], 404)
        self.assertEqual(get("audio?id=../../govee_config")[0], 404)
        self.assertEqual(json.loads(urllib.request.urlopen(vis + "state", timeout=10).read())["station"]["frequency"], "88.1")
        bad = self.base.replace("/api/", "/api/visit/wrong/")
        try:
            urllib.request.urlopen(bad + "station", timeout=10)
            self.fail("a wrong token got in")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 404)


    def test_the_setup_guide_page(self):
        req = urllib.request.Request(self.base.replace("/api/", "/guide/station"))
        with urllib.request.urlopen(req, timeout=10) as r:
            page = r.read().decode()
        self.assertIn("<title>Your radio station</title>", page)
        self.assertTrue("FM_STATION.md" in page or "<h1" in page)


class Ranges(unittest.TestCase):
    def test_parse_range(self):
        self.assertIsNone(S.parse_range(None, 100))
        self.assertIsNone(S.parse_range("items=0-5", 100))
        self.assertEqual(S.parse_range("bytes=0-9", 100), (0, 9))
        self.assertEqual(S.parse_range("bytes=90-200", 100), (90, 99))
        self.assertEqual(S.parse_range("bytes=-30", 100), (70, 99))
        self.assertEqual(S.parse_range("bytes=-300", 100), (0, 99))
        self.assertEqual(S.parse_range("bytes=100-", 100), "bad")
        self.assertEqual(S.parse_range("bytes=5-2", 100), "bad")
        self.assertEqual(S.parse_range("bytes=-0", 100), "bad")


class Uploads(unittest.TestCase):
    def test_stale_uploads_are_forgotten(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        songs = A.SongStore(Path(d))
        sid = songs.save(song_map(duration=2.0))["id"]
        clock = Clock(0.0)
        up = S.AudioUploads(songs, clock=clock)
        w = wav_bytes(0.5)
        up.put(sid, io.BytesIO(w[:100]), 100, 0, 2)
        self.assertTrue(any(Path(d).glob(".upload-*")))
        clock.t = S.UPLOAD_STALE_S + 1
        other = songs.save(song_map(duration=2.0, name="Other"))["id"]
        up.put(other, io.BytesIO(w), len(w))
        self.assertFalse(any(Path(d).glob(".upload-*")))
        with self.assertRaises(ValueError):
            up.put(sid, io.BytesIO(w[100:]), len(w) - 100, 1, 2)          # its place was lost

    def test_half_sent_sound_is_cleared_at_start_and_with_its_song(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        songs = A.SongStore(Path(d))
        sid = songs.save(song_map(duration=2.0))["id"]
        w = wav_bytes(0.5)
        S.AudioUploads(songs).put(sid, io.BytesIO(w[:100]), 100, 0, 2)
        self.assertTrue(any(Path(d).glob(".upload-*")))
        up = S.AudioUploads(songs)                                         # the app started again
        self.assertFalse(any(Path(d).glob(".upload-*")))
        up.put(sid, io.BytesIO(w[:100]), 100, 0, 2)
        up.forget(sid)                                                     # the song deleted
        self.assertFalse(any(Path(d).glob(".upload-*")))
        clock = Clock(0.0)
        up = S.AudioUploads(songs, clock=clock)
        up.put(sid, io.BytesIO(w[:100]), 100, 0, 2)
        clock.t = S.UPLOAD_STALE_S + 1
        up.sweep()                                                         # an hour on, with no upload since
        self.assertFalse(any(Path(d).glob(".upload-*")))

    def test_a_short_body_is_cut_off(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        songs = A.SongStore(Path(d))
        sid = songs.save(song_map(duration=2.0))["id"]
        up = S.AudioUploads(songs)
        with self.assertRaises(ValueError) as cm:
            up.put(sid, io.BytesIO(b"RIFF"), 1000)
        self.assertIn("cut off", str(cm.exception))


class Players(unittest.TestCase):
    def test_make_player_null_when_forced_or_nothing_there(self):
        with mock.patch.dict("os.environ", {"GOVEE_STATION_PLAYER": "null"}):
            self.assertIsInstance(S.make_player(), S.NullPlayer)
        if sys.platform.startswith("linux"):
            with mock.patch.object(S.shutil, "which", return_value=None):
                p = S.make_player()
            self.assertIsInstance(p, S.NullPlayer)
            self.assertIn("No sound output found", p.info()["error"])

    def test_pipe_player_with_a_fake_program(self):
        """The Linux player's pacing and position with `cat` standing in for aplay."""
        cat = shutil.which("cat")
        if not cat or sys.platform == "win32":
            self.skipTest("no cat")
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / "a.wav").write_bytes(wav_bytes(0.5, 44100, 2))
        p = S.PipePlayer(cat)
        p._cmd = lambda wav: [cat]
        p.STARTUP = 0.0
        p.start(S.Wav(d / "a.wav"))
        time.sleep(0.2)
        self.assertTrue(0.1 < p.position() < 0.45, p.position())
        p.pause()
        a = p.position()
        time.sleep(0.1)
        self.assertEqual(p.position(), a)
        p.resume()
        end = time.monotonic() + 3
        while not p.done() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertTrue(p.done())
        self.assertIsNone(p.failed())
        p.stop()

    def test_clock_text(self):
        self.assertEqual(S.clock_text(datetime(2026, 1, 1, 16, 52)), "4:52 pm")
        self.assertEqual(S.clock_text(datetime(2026, 1, 1, 0, 5)), "12:05 am")
        self.assertEqual(S.mmss(83.9), "1:23")


if __name__ == "__main__":
    unittest.main()
