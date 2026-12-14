"""Music sync end to end, the way the owner uses it (tests/ui_music_e2e.js drives the page):
a real controller on the owner's house (Eaves, Peak, Tip, Accent) driving fake Govee boxes,
the look "Concert: whole band" picked on the Play tab, and the test song (tests/music_song.py:
kick on every beat, snare on 2 and 4, hi-hats on the eighths, a C-G-Am-F pad, sung phrases,
a plucked bass line on the eighths at 16-20 s, a breakdown at 20-24 s, a drop at 24 s, then
3 s of silence and the next song starting at 33 s) given to it two ways:

1. 🎤 Listen: Chrome's fake microphone plays the song once. From the frames sent to the house:
   the Accent pulses on the kicks (on time against when the microphone opened, the bass line's
   notes between them dark), the Tip sparkles on the hi-hats, the Eaves rise in the sung
   phrases, the Peak follows the pad, the breakdown hushes and the drop flashes the house (and
   the next song after the silence does not).
2. 🎵 Play a song: the page studies the same file, uploads the map, plays it. Lined up with the
   page's audio clock, the Accent's flashes land within one frame (50 ms) of the analysed
   kicks, none off them where the bass plays; pausing holds the house still; a seek moves the
   lights' song clock at once; the next song after the silence is not a drop.

Every frame the house gets is recorded from the output (what goes to the boxes over UDP).
MUSIC_SHOTS=<dir> saves the owner's screenshots; MUSIC_DEBUG=<file> dumps what was measured.
Skipped when node or Playwright is missing, or not on Linux (the fakes bind 127.0.0.N)."""
from __future__ import annotations

import bisect
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_r10_ui_playwright import NODE_PATH  # noqa: E402
import creator_house  # noqa: E402
import music_song as SONG  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else 0.0


class Recorder:
    """Every frame the engine sends to the house: (wall time, {part: mean brightness 0..1,
    part + "#": per-bulb brightness, part + "W": how white (the mean of each bulb's weakest
    channel)}, the lights' song position then, and whether the song was playing)."""

    def __init__(self, ctl, parts: dict):
        self.ctl, self.parts = ctl, parts          # part -> (mac, [visible bulb positions])
        self.frames: list = []
        self.beats: list = []                      # (arrival, body) of every /api/beat update
        self.lock = threading.Lock()
        out = ctl.engine.output
        self._send = out.send_frames
        out.send_frames = self._frames
        self._beat = ctl.beat
        ctl.beat = self._on_beat
        self.plays: list = []                      # (arrival, body) of every /api/song/play update
        self._play = ctl.song_play
        ctl.song_play = self._on_play

    def _on_play(self, b):
        with self.lock:
            self.plays.append((time.time(), dict(b)))
        return self._play(b)

    def _frames(self, frames):
        t = time.time()
        row = {}
        for part, (mac, vis) in self.parts.items():
            f = frames.get(mac)
            if f is None:
                continue
            b = [max(f[i]) / 255.0 for i in vis if i < len(f)]
            row[part] = mean(b)
            row[part + "#"] = b
            row[part + "W"] = mean(min(f[i]) / 255.0 for i in vis if i < len(f))      # how white
        st = self.ctl.engine.audio.song_state(self.ctl.engine.wall())
        with self.lock:
            self.frames.append((t, row, st["pos"] if st else None, st["playing"] if st else None))
        return self._send(frames)

    def _on_beat(self, b, addr=""):
        with self.lock:
            self.beats.append((time.time(), dict(b)))
        return self._beat(b, addr)

    def series(self, part, t0, a, b):
        """(song time, brightness) of `part` for song times a..b, song time = wall - t0."""
        with self.lock:
            fr = list(self.frames)
        return [(t - t0, r[part]) for t, r, *_ in fr if a <= t - t0 < b and part in r]


@unittest.skipUnless(NODE_PATH, "node + Playwright not installed")
@unittest.skipUnless(sys.platform.startswith("linux"), "the fake boxes bind 127.0.0.N")
@unittest.skipUnless(creator_house.OWNER.exists(), "the owner's layout is not in this copy")
class MusicEndToEnd(unittest.TestCase):
    def test_listen_and_play_a_song(self):
        from goveelights.effects_ext import music_pro
        url, ctl, tmp = creator_house.start(self.addCleanup)
        self.addCleanup(music_pro.set_house_map, None)
        wav = SONG.make_song(tmp / "Test Song.wav")
        lay = ctl.engine.layout
        parts = {}
        for name in ("Eaves", "Peak", "Tip", "Accent"):
            run = next(r for r in lay.runs if r.name == name)
            parts[name] = (run.mac, sorted(p.local for p in run.pixels))
        self.assertEqual(len(parts["Tip"][1]), 12)          # the H705E's 12 bulbs on the apex
        ctl.set_live(True)
        rec = Recorder(ctl, parts)
        shots = os.environ.get("MUSIC_SHOTS", "")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["node", str(ROOT / "tests" / "ui_music_e2e.js"), url, str(wav), *([shots] if shots else [])],
                             capture_output=True, text=True, timeout=420,
                             env={**os.environ, "NODE_PATH": NODE_PATH, "MUSIC_SONG_S": str(SONG.LENGTH)})
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        ev = {k: v / 1000.0 for k, v in out["ev"].items()}
        dbg = {"out": {k: v for k, v in out.items() if k != "samples"}}
        try:
            self._check(out, ev, rec, ctl, dbg)
        finally:
            if os.environ.get("MUSIC_DEBUG"):
                Path(os.environ["MUSIC_DEBUG"]).write_text(json.dumps(dbg, indent=1, ensure_ascii=False, default=str))

    # ------------------------------------------------------------------ the checks
    def _check(self, out, ev, rec, ctl, dbg):
        self.assertEqual(out["errors"], [], out["errors"])
        self.assertEqual(out["overflow"], [], out["overflow"])
        self.assertEqual(out["small"], [], out["small"])
        self.assertEqual(out["steps"], ["look", "listened", "studied", "played", "timing", "pc"], out["steps"])
        # the Play tab's music card reads top to bottom: give it music, pick a look, fine-tune
        card = out["card"]
        self.assertEqual(card["steps"], ["1 · Give it music", "2 · Pick a look", "3 · Fine-tune"])
        self.assertEqual(card["give"], 2)                   # Listen + Play a song (a phone can't share its sound)
        self.assertIn("Concert: whole band", card["looks"])
        self.assertEqual(card["tune"], ["🎛 Music map", "⏱ Lights early / late"])
        self.assertEqual(card["order"], sorted(card["order"]))
        self.listen_checks(out, ev, rec, ctl, dbg)
        self.song_checks(out, ev, rec, ctl, dbg)
        # the Music map's meters while the song played, and the desktop's own sound
        self.assertIn("Following the song", out["map"]["now"])
        self.assertEqual(out["pc"], {"on": True, "src": "pc", "text": "🖥 Listening to this PC"})

    def listen_checks(self, out, ev, rec, ctl, dbg):
        self.assertTrue(out["listening"]["worklet"])        # raw samples through the AudioWorklet tap
        self.assertIn("BPM", out["listening"]["note"])
        # when the song started: the microphone opened then (roughly); the kicks the phone
        # reported, lined up with the song's, say exactly
        t0 = ev["micAt"]
        heard = []
        for at, b in rec.beats:
            if b.get("kick") and "kick_ago" in b and ev["micAt"] <= at <= ev["listenStop"]:
                heard.append(at - b.get("rtt", 0) / 2000.0 - b["kick_ago"] / 1000.0)
        self.assertGreater(len(heard), 30, len(heard))
        song_kicks = SONG.kicks()

        def resid(t0):
            r = []
            for h in heard:
                s = h - t0
                k = min(song_kicks, key=lambda x: abs(x - s))
                r.append(s - k)
            return sorted(r)
        r = resid(t0)
        # centre on the busiest 0.24 s (the page's timing jitters under load; the median
        # can sit at one edge of it)
        t0 += max((sum(1 for y in r if abs(y - x) < 0.12), -abs(x - r[len(r) // 2]), x)
                  for x in r)[2]
        r = resid(t0)
        dbg["live_t0_shift"] = t0 - ev["micAt"]
        dbg["kick_resid"] = r[::3]
        # the kicks are reported where they were heard: the song started when the microphone
        # opened (Chrome's fake microphone plays the file from then), give or take a frame
        # (was 0.4 s: a whole late Listen would have passed)
        self.assertLess(abs(t0 - ev["micAt"]), 0.1)
        inside = sum(1 for x in r if abs(x) < 0.12) / len(r)
        self.assertGreater(inside, 0.8, r)                  # the phone hears the kicks where they are
        # a frame sent at wall time t shows the music at t + the microphone's offset (the
        # lights run that far ahead: the boxes take about that long to show a frame)
        t0 -= ctl.engine.audio.offsets["mic"]

        def avg(part, a, b):
            return mean(v for _, v in rec.series(part, t0, a, b))
        sec = {p: {name: round(avg(p, a, b), 3) for name, (a, b) in (
            ("drums", (2.0, 3.9)), ("drums_only", (4.5, 7.9)), ("vocal", (9.0, 15.9)), ("pad_drums", (16.5, 19.9)),
            ("breakdown", (20.6, 21.9)), ("build", (22.0, 23.8)), ("after", (25.0, 29.5)))} for p in ("Eaves", "Peak", "Tip", "Accent")}
        dbg["live_sections"] = sec
        dbg["live_heard"] = {name: {k: round(mean(b.get(k) or 0 for at, b in rec.beats if a <= at - t0 < e), 3)
                                    for k in ("harmonic", "vocal", "hat", "kick", "music", "bass")}
                             for name, (a, e) in (("drums_only", (4.5, 7.9)), ("vocal", (9.0, 15.9)), ("pad_drums", (16.5, 19.9)),
                                                  ("breakdown", (20.6, 21.9)))}
        # the Accent pulses on the kicks: folded on the beat, bright just after it, dark between;
        # timed from when the microphone opened (not from the kicks heard), so a late chain shows
        t_mic = ev["micAt"] - ctl.engine.audio.offsets["mic"]

        def accent_fold(a, b):
            fold = [[] for _ in range(10)]
            for s, v in rec.series("Accent", t_mic, a, b):
                fold[int(((s % SONG.BEAT) / SONG.BEAT) * 10) % 10].append(v)
            return [round(mean(f), 3) for f in fold]
        fold = accent_fold(1.0, 19.9)
        dbg["accent_fold"] = fold
        dbg["accent_4_6"] = [(round(s, 3), round(v, 3)) for s, v in rec.series("Accent", t0, 4.0, 6.0)]
        dbg["beats_4_6"] = [(round(at - t0, 3), {k: b.get(k) for k in ("kick", "kick_ago", "hat", "harmonic", "vocal", "music", "energy", "bands")})
                            for at, b in rec.beats if 4.0 <= at - t0 < 6.0]
        self.assertIn(fold.index(max(fold)), (0, 1, 9), fold)          # on the beat, within a frame or two
        self.assertGreater(max(fold), 2.0 * mean(fold[4:8]), fold)      # and dark between
        # where the plucked bass plays (its notes on the eighths, in the kick's range), the
        # Accent still flashes on the kicks only: the "and" between them stays dark
        bass = accent_fold(*SONG.BASS)
        dbg["accent_fold_bass"] = bass
        self.assertIn(bass.index(max(bass)), (0, 1, 9), bass)
        top = bass.index(max(bass))
        after = [bass[(top + k) % 10] for k in range(1, 8)]                # the flash dies away and
        self.assertTrue(all(b <= a + 0.04 for a, b in zip(after, after[1:])), bass)   # nothing lights at the "and"
        self.assertLess(bass[(top + 5) % 10], 0.6 * max(bass), bass)
        # the Tip sparkles on the hi-hats: lit while they play, bulbs differing (sparkles, not a wash)
        self.assertGreater(sec["Tip"]["drums_only"], 1.6 * sec["Tip"]["breakdown"], sec["Tip"])
        fold = [[] for _ in range(5)]                       # on the eighths: a burst on each hat
        for s, v in rec.series("Tip", t0, 1.0, 19.9):
            fold[int(((s % (SONG.BEAT / 2)) / (SONG.BEAT / 2)) * 5) % 5].append(v)
        fold = [round(mean(f), 3) for f in fold]
        dbg["tip_fold"] = fold
        self.assertGreater(max(fold), 1.15 * min(fold), fold)
        spread = mean(max(r["Tip#"]) - min(r["Tip#"]) for t, r, *_ in rec.frames
                      if 4.5 <= t - t0 < 19.9 and "Tip#" in r)
        dbg["tip_spread"] = spread
        self.assertGreater(spread, 0.2)
        # the Eaves rise in the sung phrases
        self.assertGreater(sec["Eaves"]["vocal"], 1.4 * max(sec["Eaves"]["drums_only"], sec["Eaves"]["pad_drums"]), sec["Eaves"])
        self.assertGreater(sec["Eaves"]["after"], 1.4 * sec["Eaves"]["drums_only"], sec["Eaves"])
        # the Peak follows the pad: it fills with the chords (and rises with the voice over
        # them), lower while the drums play alone; its fill goes with what the phone hears
        self.assertGreater(sec["Peak"]["pad_drums"], 1.25 * sec["Peak"]["drums_only"], sec["Peak"])
        self.assertGreater(sec["Peak"]["breakdown"], 1.25 * sec["Peak"]["drums_only"], sec["Peak"])
        self.assertGreater(sec["Peak"]["vocal"], sec["Peak"]["pad_drums"], sec["Peak"])
        hv = sorted((at - t0, b["harmonic"]) for at, b in rec.beats if "harmonic" in b and 1.0 <= at - t0 < 29.5)
        pk = rec.series("Peak", t0, 1.5, 29.0)
        xs = [hv[max(0, bisect.bisect(hv, (s,)) - 1)][1] for s, _ in pk]
        ys = [v for _, v in pk]
        mx, my = mean(xs), mean(ys)
        corr = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / max(1e-9, (sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys)) ** 0.5)
        dbg["peak_corr"] = corr
        self.assertGreater(corr, 0.6)
        # the breakdown hushes the drums' parts: no more kick flashes, a low glow
        self.assertLess(sec["Accent"]["breakdown"], 0.6 * sec["Accent"]["pad_drums"], sec["Accent"])
        top = {w: max(v for _, v in rec.series("Accent", t0, a, b)) for w, (a, b) in (("breakdown", (20.6, 21.9)), ("pad_drums", (16.5, 19.9)))}
        dbg["accent_top"] = top
        self.assertLess(top["breakdown"], 0.5 * top["pad_drums"], top)
        # the drop flashes the whole house white (the Tip's sparkles are white anyway)
        white = [(t - t0, mean(r[p + "W"] for p in ("Eaves", "Peak", "Accent")), min(r[p] for p in ("Eaves", "Peak", "Tip", "Accent")))
                 for t, r, *_ in rec.frames if 1.0 <= t - t0 < SONG.LENGTH - 0.5]
        flash = max((w for s, w, _ in white if 23.9 <= s < 24.6), default=0)
        lit = max((m for s, w, m in white if 23.9 <= s < 24.6), default=0)
        other = max(w for s, w, _ in white if not 23.9 <= s < 25.6)
        dbg["live_drop"] = (round(flash, 3), round(lit, 3), round(other, 3))
        dbg["live_gap"] = round(max((w for s, w, _ in white if SONG.GAP[0] <= s < SONG.LENGTH - 0.5), default=-1), 3)
        self.assertGreaterEqual(dbg["live_gap"], 0)                 # (the frames reach past the gap)
        self.assertGreater(flash, 0.6)
        self.assertGreater(lit, 0.6)                        # every part of the house at once
        self.assertLess(other, 0.3)                         # and nowhere else in the song

    def song_checks(self, out, ev, rec, ctl, dbg):
        sid = out["song"]["id"]
        self.assertIn("Studied in", out["song"]["note"])
        sm = ctl.songs.get(sid)
        self.assertAlmostEqual(sm.bpm, 120, delta=1)
        self.assertTrue(any(abs(d - SONG.DROP) < 0.1 for d in sm.drops), sm.drops)
        self.assertTrue(all(abs(d - SONG.DROP) < 0.1 for d in sm.drops), sm.drops)   # not the next song after the silence
        kicks = sm.hit_t["kick"]
        self.assertGreater(len(kicks), 45)
        bass_hits = [k for k in kicks if SONG.BASS[0] <= k < SONG.BASS[1]]
        self.assertGreaterEqual(len(bass_hits), 6, bass_hits)
        self.assertTrue(all(min(abs(k - g) for g in SONG.kicks()) < 0.05 for k in bass_hits), bass_hits)   # no bass note
        offset = ctl.engine.audio.offsets["song"]
        # the page's audio clock: wall (s) -> song position, fitted per stretch of playing
        smp = [(w / 1000.0, p) for w, p, paused in out["samples"] if not paused]
        segs, cur = [], [smp[0]]
        for a, b in zip(smp, smp[1:]):
            if b[1] < a[1] - 0.05 or b[1] - a[1] > 0.3 or b[0] - a[0] > 0.1:     # a seek, a pause
                segs.append(cur)
                cur = []
            cur.append(b)
        segs.append(cur)
        fits = []
        for sg in segs:
            if len(sg) < 20:
                continue
            n = len(sg)
            mw, mp = mean(w for w, _ in sg), mean(p for _, p in sg)
            k = sum((w - mw) * (p - mp) for w, p in sg) / sum((w - mw) ** 2 for w, _ in sg)
            fits.append((sg[0][0], sg[-1][0], mp - k * mw, k))
            self.assertAlmostEqual(k, 1.0, delta=0.02)
        dbg["song_fits"] = [(round(a, 3), round(b, 3), round(k, 4)) for a, b, c, k in fits]

        def at(t):                                           # the song position heard at wall time t
            for a, b, c, k in fits:
                if a <= t <= b:
                    return c + k * t
            return None
        # the Accent flashes on each analysed kick, within one frame of it (the lights run
        # `offset` ahead of the sound on purpose: the boxes take that long to show it)
        acc = [(t, r["Accent"]) for t, r, *_ in rec.frames if "Accent" in r]
        jumps = []
        for (ta, va), (tb, vb) in zip(acc, acc[1:]):
            p = at(tb)
            if p is not None and vb - va > 0.25:
                jumps.append(p + offset)
        played = [k for k in kicks if any(at(a) is not None and at(a) + offset <= k - 0.06 and at(b) + offset >= k + 0.06
                                          for a, b, *_ in fits) and not SONG.in_break(k)]
        self.assertGreater(len(played), 20, played)
        errs = []
        for k in played:
            j = min(jumps, key=lambda x: abs(x - k), default=None)
            errs.append(None if j is None else round(j - k, 3))
        dbg["song_kick_errs"] = errs
        good = [e for e in errs if e is not None and -0.005 <= e <= 0.055]
        self.assertGreater(len(good), 0.9 * len(played), errs)
        # pause: the lights' song clock stops and the house holds still (no flashes)
        held = [(t, r, pos) for t, r, pos, playing in rec.frames if ev["pause"] + 0.3 <= t <= ev["pauseEnd"] - 0.1]
        self.assertTrue(held)
        self.assertTrue(all(playing is False for t, r, pos, playing in rec.frames if ev["pause"] + 0.3 <= t <= ev["pauseEnd"] - 0.1))
        self.assertLess(max(pos for _, _, pos in held) - min(pos for _, _, pos in held), 0.01)
        self.assertLess(max(r["Accent"] for _, r, _ in held), 0.25)
        self.assertAlmostEqual(held[0][2], out["paused"]["t"], delta=0.1)
        # seek: the lights' clock is where the audio is within a frame, a moment after it
        after = [(t, pos) for t, r, pos, playing in rec.frames if ev["seeked"] + 0.25 <= t <= ev["seeked"] + 1.5 and pos is not None]
        self.assertTrue(after)
        dev = [abs(pos - at(t)) for t, pos in after if at(t) is not None]
        dbg["seek_dev"] = [round(x, 3) for x in dev]
        dbg["seek_posts"] = [(round(t - ev["seeked"], 3), b.get("pos"), b.get("playing"), b.get("rtt"), round(at(t) or -1, 3))
                             for t, b in rec.plays if ev["seek"] - 0.3 <= t <= ev["seeked"] + 1.0]
        self.assertTrue(dev)
        self.assertLess(max(dev), 0.05, dev)
        # the drop flashes the house white on the song's own drop, on time
        drop = next(d for d in sm.drops if abs(d - SONG.DROP) < 0.1)
        white = []
        for t, r, *_ in rec.frames:
            p = at(t)
            if p is not None and 19.5 <= p + offset < SONG.LENGTH - 0.2:
                white.append((p + offset, mean(r[q + "W"] for q in ("Eaves", "Peak", "Accent"))))
        first = next(p for p, w in white if w > 0.5)
        dbg["song_drop"] = (round(drop, 3), round(first, 3))
        self.assertLess(abs(first - drop), 0.055)           # within a frame
        self.assertLess(max(w for p, w in white if not drop - 0.06 <= p < drop + 1.2), 0.3)
        self.assertGreater(max(p for p, w in white), SONG.GAP[1] + 1.0)     # (it played past the gap)


if __name__ == "__main__":
    unittest.main()
