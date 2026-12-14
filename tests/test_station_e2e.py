"""The radio station end to end, the way the owner uses it, with nothing stubbed: a real
controller on the owner's house (Eaves, Peak, Tip, Accent) driving fake Govee boxes, the real
app server, and the page in an iPhone-sized browser (tests/ui_station_e2e.js).

1. Play -> 📻 Radio station: two songs added from their files (the 35 s test song of
   tests/music_song.py, 120 BPM with kicks, snares, hats, a pad, singing, a breakdown and a
   drop; and the first 12 s of it as a second song). The page studies each one, the server
   keeps the map and the sound (user_songs/<id>.wav).
2. The playlist, On air from sunset until 10 pm, 88.1 FM. The normal schedule shows warm
   white all day.
3. The station's own clock is moved to sunset: it goes on air by itself, the house switches to
   the station's look (Concert: whole band), the player (a NullPlayer that keeps real time,
   standing in for the sound card) plays song 1, then song 2 after the 2 s gap.
4. Against the player's own position, the Accent flashes within one frame of each kick in the
   song's map (the lights run the station's offset ahead, on purpose).
5. The yard sign says "Tune to 88.1 FM" with the visitor QR code; the visitor page's Listen on
   your phone stays in time with the player.
6. The station's clock is moved past 10 pm while song 2 plays: the song finishes, the station
   goes off air and the house goes back to the normal schedule (warm white).

FM_SHOTS=<dir> saves the owner's screenshots; STATION_DEBUG=<file> dumps what was measured.
Skipped when node or Playwright is missing, or not on Linux (the fakes bind 127.0.0.N)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import unittest
import wave
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_r10_ui_playwright import NODE_PATH  # noqa: E402
import creator_house  # noqa: E402
import music_song as SONG  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "station-e2e-token-5678"
LAT, LON = 39.74, -104.99
FRAME = 0.05                                   # 20 fps


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else 0.0


def crop(src: Path, dst: Path, secs: float):
    with wave.open(str(src), "rb") as r:
        p = r.getparams()
        data = r.readframes(int(secs * p.framerate))
    with wave.open(str(dst), "wb") as w:
        w.setparams(p)
        w.writeframes(data)


class Clock:
    """The station's local time: the real one, shifted (to sunset, then past the end)."""

    def __init__(self):
        self.shift = timedelta(0)

    def __call__(self):
        return datetime.now().astimezone() + self.shift

    def go(self, when: datetime):
        self.shift = when - datetime.now().astimezone()


class Recorder:
    """Every frame sent to the house: (wall time, Accent brightness, the station's song,
    the player's position then); and the station's phase every 10 ms."""

    def __init__(self, ctl, accent):
        self.ctl, self.accent = ctl, accent
        self.frames: list = []
        self.phases: list = []
        self.lock = threading.Lock()
        out = ctl.engine.output
        self._send = out.send_frames
        out.send_frames = self._frames
        self._halt = threading.Event()
        threading.Thread(target=self._watch, daemon=True).start()

    def stop(self):
        self._halt.set()

    def _now(self):
        st = self.ctl.station
        with st.lock:
            pl = st.player
            pos = pl.position() if st.phase == "playing" and pl.wav is not None else None
            return st.phase, (st.cur or {}).get("id"), pos, st.on_air

    def _frames(self, frames):
        t = time.time()
        mac, vis = self.accent
        f = frames.get(mac)
        phase, sid, pos, _ = self._now()
        if f is not None:
            b = mean(max(f[i]) / 255.0 for i in vis if i < len(f))
            with self.lock:
                self.frames.append((t, b, sid, pos))
        return self._send(frames)

    def _watch(self):
        while not self._halt.wait(0.01):
            phase, sid, pos, on = self._now()
            with self.lock:
                self.phases.append((time.time(), phase, sid, pos, on))


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
@unittest.skipUnless(sys.platform.startswith("linux"), "the fake boxes bind 127.0.0.N")
@unittest.skipUnless(creator_house.OWNER.exists(), "the owner's layout is not in this copy")
class RadioStationEndToEnd(unittest.TestCase):
    def test_on_air_at_sunset_in_time_and_back_to_the_schedule(self):
        from goveelights import schedule as sched
        from goveelights import station as S

        def prepare(cfg):
            cfg.data["schedule"].update(enabled=True, on="time", on_time="00:00", off_time="00:00", lat=LAT, lon=LON,
                                        default={"preset": "warm-white"}, rules=[], dusk_intro_minutes=0)
            cfg.data["visitor"] = {"enabled": True, "token": TOKEN, "title": "Pick the lights!", "presets": []}

        url, ctl, tmp = creator_house.start(self.addCleanup, prepare=prepare)
        song_a = Path(SONG.make_song(tmp / "Test Song.wav"))
        song_b = tmp / "Second Song.wav"
        crop(song_a, song_b, 12.0)
        st = ctl.station
        clock = Clock()
        today = clock().date()
        sunset = sched.sun_times(today, LAT, LON)[1].astimezone()
        clock.go(sunset - timedelta(minutes=10))
        with st.lock:
            st.player = S.NullPlayer(message="")       # a sound card in real time (no aplay on the test box)
            st.local_now = clock
            st._win_at = float("-inf")
        lay = ctl.engine.layout
        run = next(r for r in lay.runs if r.name == "Accent")
        rec = Recorder(ctl, (run.mac, sorted(p.local for p in run.pixels)))
        self.addCleanup(rec.stop)
        for _ in range(40):                              # the normal schedule: warm white
            if (ctl.playing or {}).get("id") == "warm-white":
                break
            time.sleep(0.25)
        self.assertEqual((ctl.playing or {}).get("id"), "warm-white")

        shots = os.environ.get("FM_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(["node", str(ROOT / "tests" / "ui_station_e2e.js"), url, TOKEN, str(song_a), str(song_b),
                                 *([shots] if shots else [])], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env={**os.environ, "NODE_PATH": NODE_PATH})
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        dbg: dict = {}
        ready = None
        deadline = time.time() + 420
        lines = []
        while time.time() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            lines.append(line)
            if line.startswith("READY "):
                ready = json.loads(line[6:])
                break
        self.assertIsNotNone(ready, "".join(lines) + proc.stderr.read() if proc.poll() is not None else "".join(lines))

        # --- what the page set up, on the lights computer
        v = ctl.station_view()
        ids = v["playlist"]
        self.assertEqual(ids, ready["playlist"])
        self.assertEqual(len(ids), 2)
        rows = {r["id"]: r for r in ctl.songs.list()}
        self.assertEqual([rows[i]["name"] for i in ids], ["Test Song", "Second Song"])
        self.assertTrue(all(rows[i]["audio"] for i in ids), rows)
        for i in ids:
            w = S.Wav(ctl.songs.audio_path(i))
            self.assertAlmostEqual(w.duration, rows[i]["duration"], delta=0.1)
        self.assertEqual(v["frequency"], "88.1")
        self.assertEqual(v["schedule"]["mode"], "sunset")
        self.assertEqual(v["schedule"]["end"], "22:00")
        self.assertEqual(v["schedule"]["days"], list(range(7)))
        self.assertFalse(v["on_air"])
        self.assertRegex(v["status"], r"^Off air until sunset \(\d{1,2}:\d\d pm\)$")

        # --- sunset: on air by itself
        clock.go(sunset.replace(second=0, microsecond=0) + timedelta(seconds=1))
        t_air = time.time()
        while not st.on_air and time.time() - t_air < 5:
            time.sleep(0.02)
        self.assertTrue(st.on_air)
        time.sleep(2.5)                                  # the look's fade
        self.assertEqual((ctl.playing or {}).get("id"), "concert-whole-band")
        self.assertTrue(ctl.engine.live)
        e = ctl.engine
        self.assertEqual(e.audio.snapshot(e.wall())["source"], "station")
        self.assertEqual(ctl.status()["station"]["now"]["id"], ids[0])

        # the page finishes (sheet, sign, visitor page) while song 1 plays
        rest, err = proc.communicate(timeout=240)
        self.assertEqual(proc.returncode, 0, err)
        out = json.loads(rest.strip().splitlines()[-1])
        dbg["out"] = {k: v for k, v in out.items() if k != "vis"}
        try:
            self._checks(out, ctl, st, ids, rec, clock, dbg)
        finally:
            if os.environ.get("STATION_DEBUG"):
                Path(os.environ["STATION_DEBUG"]).write_text(json.dumps(dbg, indent=1, ensure_ascii=False, default=str))

    def _checks(self, out, ctl, st, ids, rec, clock, dbg):
        self.assertEqual(out["errors"], [], out["errors"])
        self.assertEqual(out["overflow"], [], out["overflow"])
        self.assertEqual(out["small"], [], out["small"])
        self.assertTrue(out["lazy"])                  # station.js waited for its card (no station set up yet)
        self.assertEqual(out["steps"], ["sheet", "songs", "playlist", "settings", "on air", "sign", "visitor"], out["steps"])
        self.assertTrue(all("Added" in a for a in out["added"]), out["added"])
        self.assertTrue(out["puts"] and all(p["status"] == 200 for p in out["puts"]), out["puts"])
        self.assertEqual({p["id"] for p in out["puts"]}, set(ids))
        self.assertEqual(out["reordered"], ids[::-1])
        self.assertRegex(out["offAir"], r"^Off air until sunset \(\d{1,2}:\d\d pm\)$")
        # on air, in the sheet and on the Play card
        self.assertRegex(out["onAir"]["stat"], r"^On air: Test Song, 0:0\d of 0:35$")
        self.assertEqual(out["onAir"]["next"], "Next: Second Song")
        self.assertEqual(out["onAir"]["btn"], "⏸ Pause")
        self.assertEqual(out["onAir"]["cur"], "🔊 Test Song")
        self.assertTrue(out["card"]["air"])
        self.assertEqual((out["card"]["freq"], out["card"]["name"]), ("88.1 FM", "Test Song"))
        self.assertTrue(out["card"]["stat"].startswith("On air: Test Song, "), out["card"])
        # the yard sign
        sign = out["sign"]
        self.assertEqual(sign["fm"], "Tune to 88.1 FM")
        self.assertTrue(sign["qr"])
        self.assertTrue(sign["printed"])
        self.assertIn("Sunset to 10:00 pm", sign["text"])
        # the visitor page: the frequency big, and the phone's sound in time with the player
        self.assertEqual(out["visitor"]["freq"], "88.1 FM")
        self.assertEqual(out["visitor"]["now"], "Now playing: Test Song")
        self.assertIn("in time with the lights", out["visPlaying"])
        with rec.lock:
            phases = list(rec.phases)

        def player_at(t, sid):
            """The player's position in song sid at wall time t (from the 10 ms samples)."""
            k = min(range(len(phases)), key=lambda j: abs(phases[j][0] - t))
            pt, ph, s, pos, _ = phases[k]
            if ph != "playing" or s != sid or pos is None:
                return None
            return pos + (t - pt)
        errs = []
        for w, ct, paused, sid, rate in out["vis"]:
            if w / 1000.0 - out["visStart"] / 1000.0 < 2.0:
                continue                                 # the first re-sync
            p = player_at(w / 1000.0, sid)
            if p is not None:
                errs.append((round((ct - p) * 1000), paused))
        dbg["visitor_errs_ms"] = errs
        self.assertGreater(len(errs), 25, errs)
        self.assertFalse(any(p for _, p in errs), errs)
        self.assertLess(max(abs(x) for x, _ in errs), 150, errs)

        # --- song 1 to song 2 after the gap; then past the end time while song 2 plays
        t0 = time.time()
        while time.time() - t0 < 60 and not (st.phase == "playing" and (st.cur or {}).get("id") == ids[1]):
            time.sleep(0.02)
        self.assertEqual((st.cur or {}).get("id"), ids[1])
        time.sleep(2.0)
        end = clock().replace(hour=22, minute=0, second=30, microsecond=0)
        clock.go(end)
        t_end = time.time()
        while st.on_air and time.time() - t_end < 30:
            time.sleep(0.02)
        self.assertFalse(st.on_air)
        time.sleep(3.0)                                  # the hand-back's fade
        self.assertEqual((ctl.playing or {}).get("id"), "warm-white")
        self.assertTrue(ctl.engine.live)
        e = ctl.engine
        self.assertIsNone(e.audio.snapshot(e.wall()))
        rec.stop()
        with rec.lock:
            phases, frames = list(rec.phases), list(rec.frames)
        # the gap: song 1 played to its end, 2 s of the look on its own, then song 2 from the top
        a_last = max(t for t, ph, s, pos, on in phases if ph == "playing" and s == ids[0])
        a_end_pos = max(pos for t, ph, s, pos, on in phases if ph == "playing" and s == ids[0] and pos is not None)
        b_first = min(t for t, ph, s, pos, on in phases if ph == "playing" and s == ids[1])
        gap = [ph for t, ph, s, pos, on in phases if a_last < t < b_first]
        dbg["gap"] = (round(b_first - a_last, 3), round(a_end_pos, 3))
        self.assertAlmostEqual(a_end_pos, SONG.LENGTH, delta=0.1)
        self.assertAlmostEqual(b_first - a_last, 2.0, delta=0.15)
        self.assertTrue(gap and all(ph == "gap" for ph in gap), set(gap))
        # off air only once song 2 had finished (not cut off at the end time)
        b_end_pos = max(pos for t, ph, s, pos, on in phases if ph == "playing" and s == ids[1] and pos is not None)
        off = min(t for t, ph, s, pos, on in phases if t > b_first and not on)
        dbg["end"] = (round(b_end_pos, 3), round(off - t_end, 3))
        self.assertAlmostEqual(b_end_pos, 12.0, delta=0.1)
        self.assertGreater(off - b_first, 11.9)

        # --- the Accent on the kicks of song 1, against the player's own position
        sm = ctl.songs.get(ids[0])
        self.assertAlmostEqual(sm.bpm, 120, delta=1)
        kicks = sm.hit_t["kick"]
        offset = ctl.engine.audio.offsets["station"]
        dbg["offset"] = offset
        acc = [(t, b, pos) for t, b, sid, pos in frames if sid == ids[0] and pos is not None]
        self.assertGreater(len(acc), 0.8 * SONG.LENGTH / FRAME, len(acc))
        jumps = [pb + offset for (ta, va, pa), (tb, vb, pb) in zip(acc, acc[1:]) if vb - va > 0.25]
        lo, hi = acc[0][2] + offset + 0.1, acc[-1][2] + offset - 0.1
        played = [k for k in kicks if lo <= k <= hi and not SONG.in_break(k) and not SONG.in_gap(k)]
        self.assertGreater(len(played), 40, played)
        errs = []
        for k in played:
            j = min(jumps, key=lambda x: abs(x - k), default=None)
            errs.append(None if j is None else round(j - k, 3))
        dbg["kick_errs"] = errs
        good = [x for x in errs if x is not None and -0.005 <= x <= FRAME + 0.005]
        self.assertGreater(len(good), 0.9 * len(played), errs)
        # and nothing flashes between them where the bass plays
        extra = [j for j in jumps if SONG.BASS[0] <= j < SONG.BASS[1] and min(abs(j - k) for k in kicks) > 0.1]
        self.assertEqual(extra, [])


if __name__ == "__main__":
    unittest.main()
