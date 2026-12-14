"""The music analysis in goveelights/web/music.js, run with node on synthesised signals
(tests/music_synth.js): the FFT, the realtime Listener (kick / snare / hat onsets, singing
vs chords vs drums, chroma, silence and room hiss), the song analysis (beats and tempo by
dynamic programming, drum hits, sections, a drop, key, the song map's shape and speed),
the tap-along timing and the AudioWorklet tap."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MUSIC = ROOT / "goveelights" / "web" / "music.js"
SYNTH = ROOT / "tests" / "music_synth.js"
PRELUDE = f"const M = require({json.dumps(str(MUSIC))}), Y = require({json.dumps(str(SYNTH))});\n"


def node(code: str, timeout: int = 120):
    r = subprocess.run(["node", "-e", PRELUDE + "(async () => {\n" + code + "\n})().catch(e => { console.error(e && e.stack || e); process.exit(1) });"],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


def nearest(t, ref):
    return min(abs(t - r) for r in ref)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Basics(unittest.TestCase):
    def test_fft_matches_a_plain_dft(self):
        err = node("""
const n = 256, x = new Float64Array(n); for (let i = 0; i < n; i++) x[i] = Math.sin(i * 0.7) + 0.3 * Math.cos(i * 2.1) + (i % 5) / 7;
const F = new M.RealFFT(n), out = new Float64Array(n / 2 + 1); F.mag(x, out);
let e = 0; for (let k = 0; k <= n / 2; k++){ let re = 0, im = 0;
  for (let i = 0; i < n; i++){ const w = F.win[i] * x[i]; re += w * Math.cos(2 * Math.PI * k * i / n); im -= w * Math.sin(2 * Math.PI * k * i / n) }
  e = Math.max(e, Math.abs(Math.hypot(re, im) * 4 / n - out[k])) }
// a full-scale sine centred on a bin reads 1
const s = Y.tone(Y.buf(48000, 1), 48000, 48000 / 2048 * 40, 1), o = new Float64Array(1025); new M.RealFFT(2048).mag(s, o, 0);
console.log(JSON.stringify([e, o[40]]))""")
        self.assertLess(err[0], 1e-9)
        self.assertAlmostEqual(err[1], 1.0, places=3)

    def test_key_profiles(self):
        out = node("""
const major = [1,0,1,0,1,1,0,1,0,1,0,1].map((v, i) => v ? 1 + (i === 0 || i === 7 ? 1 : 0) : 0.1);
const rot = (a, k) => a.map((_, i) => a[(i - k + 12) % 12]);
const minor = [1,0,1,1,0,1,0,1,1,0,1,0].map((v, i) => v ? 1 + (i === 0 || i === 7 ? 1 : 0) : 0.1);
console.log(JSON.stringify([M.keyOf(major), M.keyOf(rot(major, 7)), M.keyOf(rot(minor, 9)), M.keyOf(new Array(12).fill(0))]))""")
        self.assertEqual((out[0]["key"], out[0]["minor"]), (0, False))      # C major
        self.assertEqual((out[1]["key"], out[1]["minor"]), (7, False))      # G major
        self.assertEqual((out[2]["key"], out[2]["minor"]), (9, True))       # A minor
        self.assertIsNone(out[3])

    def test_tap_along(self):
        out = node("""
const beats = []; for (let t = 10; t < 30; t += 0.5) beats.push(t);
const taps = beats.slice(4, 16).map((b, i) => b + 0.12 + (i % 3 - 1) * 0.015);
const off = taps.slice(); off[3] += 0.25;                       // one mistimed tap
const random = [10.1, 11.37, 12.21, 13.05, 14.4, 15.33, 16.2];
console.log(JSON.stringify([M.tapOffset(taps, beats), M.tapOffset(off, beats), M.tapOffset(taps.slice(0, 4), beats), M.tapOffset(taps, [])]))""")
        self.assertAlmostEqual(out[0], 120, delta=10)
        self.assertAlmostEqual(out[1], 120, delta=15)
        self.assertIsNone(out[2])                                    # too few taps
        self.assertIsNone(out[3])

    def test_worklet_tap_hands_over_1024_samples(self):
        """music.js loaded as an AudioWorklet module registers 'lights-tap', which posts each
        1024 samples (stereo mixed to mono) with the audio clock of the last one."""
        out = node(f"""
const vm = require('vm'), fs = require('fs');
const posted = [], reg = {{}};
class AudioWorkletProcessor {{ constructor(){{ this.port = {{postMessage: (m) => posted.push(m)}} }} }}
const ctx = {{AudioWorkletProcessor, registerProcessor: (n, c) => reg[n] = c, currentTime: 1.0, sampleRate: 48000}};
vm.createContext(ctx); vm.runInContext(fs.readFileSync({json.dumps(str(MUSIC))}, 'utf8'), ctx);
const P = new reg['lights-tap']();
for (let b = 0; b < 10; b++){{ const L = new Float32Array(128).fill(0.5), R = new Float32Array(128).fill(-0.1); P.process([[L, R]]) }}
console.log(JSON.stringify([Object.keys(reg), posted.length, posted[0].x.length, posted[0].x[5], posted[0].t, typeof ctx.Music]))""")
        self.assertEqual(out[0], ["lights-tap"])
        self.assertEqual(out[1:3], [1, 1024])
        self.assertAlmostEqual(out[3], 0.2, places=5)
        self.assertAlmostEqual(out[4], 1.0 + 128 / 48000, places=6)
        self.assertEqual(out[5], "undefined")            # nothing else is defined in the worklet scope


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Realtime(unittest.TestCase):
    """The Listener on 1024-sample hops at 48 kHz, as the page runs it."""

    def hits(self, build, secs=8):
        return node(f"""
const sr = 48000, x = Y.buf(sr, {secs}); {build}
const fr = Y.listen(M, x, sr), o = {{}};
for (const k of ['kick', 'snare', 'hat']) o[k] = fr.filter(f => f[k]).map(f => [f[k + 'T'], f[k]]);
console.log(JSON.stringify(o))""")

    def test_kicks_are_found_on_time_and_are_not_hats(self):
        kicks = [0.5 + 0.513 * k for k in range(14)]
        o = self.hits(f"for (const t of {json.dumps(kicks)}) Y.kick(x, sr, t); Y.noise(x, sr, 0.002);")
        self.assertGreaterEqual(len(o["kick"]), 13, o)
        self.assertLessEqual(len(o["kick"]), 14, o)
        for t, s in o["kick"]:
            self.assertLess(nearest(t, kicks), 0.025, o["kick"])
            self.assertGreater(s, 0)
        self.assertEqual(o["hat"], [])
        self.assertEqual(o["snare"], [])

    def test_hats_are_found_and_are_not_kicks(self):
        hats = [0.5 + 0.377 * k for k in range(19)]
        o = self.hits(f"for (const t of {json.dumps(hats)}) Y.hat(x, sr, t); Y.noise(x, sr, 0.002);")
        self.assertGreaterEqual(len(o["hat"]), 17, o)
        for t, _ in o["hat"]:
            self.assertLess(nearest(t, hats), 0.025, o["hat"])
        self.assertEqual(o["kick"], [])

    def test_a_drum_loop_splits_into_kick_snare_and_hat(self):
        o = self.hits("Y.drums(x, sr, 120, 0.25, 8); Y.noise(x, sr, 0.003);")
        kicks = [0.25 + k for k in range(8)]
        snares = [0.75 + k for k in range(8)]
        self.assertGreaterEqual(len(o["kick"]), 6, o)
        self.assertGreaterEqual(len(o["snare"]), 6, o)
        self.assertGreaterEqual(len(o["hat"]), 8, o)
        for t, _ in o["kick"]:
            self.assertLess(nearest(t, kicks), 0.025, o)
        for t, _ in o["snare"]:
            self.assertLess(nearest(t, snares), 0.025, o)
        for t, _ in o["hat"]:                              # hats on the eighths, never on a snare
            self.assertLess(nearest(t, [0.25 + 0.25 * k for k in range(32)]), 0.025, o)
            self.assertGreater(nearest(t, snares), 0.05, o)

    def test_snare_alone_is_not_a_kick_or_a_hat(self):
        o = self.hits("for (let t = 0.5; t < 8; t += 0.5) Y.snare(x, sr, t);")
        self.assertGreaterEqual(len(o["snare"]), 13, o)
        self.assertEqual(o["kick"], [])
        self.assertEqual(o["hat"], [])

    def test_pitched_low_end_is_not_drums(self):
        """A bass line, a plucked bass, a held distorted E2 power chord (its partials beat) and
        palm-muted guitar chugs start notes as suddenly as drums, in the kick's range: none of
        them is a kick or a snare. A kick's low end dies away within ~0.1 s and its rise is
        the low end's, a snare lifts its rattle as well as its body."""
        for name, build in (("bass line", "Y.bassline(x, sr, 120, 0.5, 8, 0.3);"),
                            ("plucked bass", "Y.bassPluck(x, sr, 120, 0.5, 8, 0.4);"),
                            ("held E2 chord", "Y.guitar(x, sr, 0, 8, 0.3);"),
                            ("guitar chugs", "Y.guitar(x, sr, 0, 8, 0.3, 82.41, 0.25);")):
            o = self.hits(build)
            # (was 21-39 each; a plucked bass's notes die away fast enough that a few of its
            # 30 still pass for a soft kick, and its first, out of silence, for an 808)
            self.assertLessEqual(len(o["kick"]), 4 if name == "plucked bass" else 2, (name, o["kick"]))
            self.assertEqual(o["snare"], [], name)

    def test_kicks_with_a_long_boom(self):
        """An 808 or a kick in a big room fades as slowly as a bass note (0.13-0.3 s), but jumps
        out of the low end that was there: it is a kick, alone, under a pad and a voice whose
        notes start on the beat, and in a song."""
        kicks = [0.5 + 0.5 * k for k in range(15)]
        for tau in (0.13, 0.2, 0.3):          # (was 15/15 for 0.13 s only before the long-boom rule)
            for name, extra in (("alone", ""), ("pad and voice", "Y.pad(x, sr, 0, 8, 0.1); Y.vocal(x, sr, 0, 8, 0.3);")):
                o = self.hits(f"for (const t of {json.dumps(kicks)}) Y.boom(x, sr, t, 0.6, {tau}); {extra}")
                found = [t for t, s in o["kick"] if nearest(t, kicks) < 0.03]
                self.assertGreaterEqual(len(found), len(kicks) - 2, (tau, name, o["kick"]))
                self.assertEqual(len(o["kick"]) - len(found), 0, (tau, name, o["kick"]))
        out = node(f"""
const sr = 32000, x = Y.buf(sr, 8);
for (const t of {json.dumps(kicks)}) Y.boom(x, sr, t, 0.6, 0.2); Y.pad(x, sr, 0, 8, 0.1); Y.vocal(x, sr, 0, 8, 0.3);
const m = await M.analyseSong(x, sr, {{}});
console.log(JSON.stringify(m.hits.kick.map(h => h[0])))""", timeout=120)
        self.assertGreaterEqual(len([t for t in out if nearest(t, kicks) < 0.03]), len(kicks) - 2, out)
        self.assertLessEqual(len([t for t in out if nearest(t, kicks) >= 0.03]), 1, out)

    def test_kicks_and_snares_over_a_bass_line_and_guitar(self):
        """With a bass line (or plucked bass, or guitar chugs) under the drums, the kicks are the
        drum's: (nearly) all found, on time, and at most one hit that is not a kick."""
        kicks = [0.5 + k for k in range(8)]
        snares = [1.0 + k for k in range(8)]
        for name, build in (("bass line", "Y.bassline(x, sr, 120, 0.5, 8.5, 0.3);"),
                            ("loud bass line", "Y.bassline(x, sr, 120, 0.5, 8.5, 0.5);"),
                            ("plucked bass", "Y.bassPluck(x, sr, 120, 0.5, 8.5, 0.3);"),
                            ("guitar chugs", "Y.guitar(x, sr, 0, 8.5, 0.15, 82.41, 0.25);")):
            o = self.hits("Y.drums(x, sr, 120, 0.5, 8.5); " + build, secs=8.8)
            got = [t for t, _ in o["kick"]]
            on = [t for t in got if nearest(t, kicks) < 0.03]
            self.assertGreaterEqual(len(on), 7, (name, got))
            self.assertLessEqual(len(got) - len(on), 1, (name, got))
            sn = [t for t, _ in o["snare"]]
            self.assertGreaterEqual(len([t for t in sn if nearest(t, snares) < 0.045]), 6, (name, sn))
            self.assertLessEqual(len([t for t in sn if nearest(t, snares) >= 0.045]), 1, (name, sn))

    def features(self):
        return node("""
const sr = 48000, S = 6, out = {};
const sigs = {vocal: Y.vocal(Y.buf(sr, S), sr, 0, S), pad: Y.pad(Y.buf(sr, S), sr, 0, S), drums: Y.drums(Y.buf(sr, S), sr, 120, 0, S),
              band: Y.vocal(Y.pad(Y.drums(Y.buf(sr, S), sr, 120, 0, S), sr, 0, S, 0.05), sr, 0, S, 0.25),
              padDrums: Y.pad(Y.drums(Y.buf(sr, S), sr, 120, 0, S), sr, 0, S, 0.1),
              silence: Y.buf(sr, S), hiss: Y.noise(Y.buf(sr, S), sr, 0.001)};
for (const [k, x] of Object.entries(sigs)){
  const fr = Y.listen(M, x, sr).filter(f => f.t > 1.5), avg = n => fr.reduce((s, f) => s + f[n], 0) / fr.length;
  out[k] = {vocal: avg('vocal'), harmonic: avg('harmonic'), percussive: avg('percussive'), bright: avg('bright'),
            hits: fr.filter(f => f.kick || f.snare || f.hat).length, bands: fr[fr.length - 1].bands, last: fr[fr.length - 1]};
}
console.log(JSON.stringify(out))""")

    def test_singing_chords_and_drums_are_told_apart(self):
        f = self.features()
        v, p, d = f["vocal"], f["pad"], f["drums"]
        self.assertGreater(v["vocal"], 0.6, v)                   # a voice: one pitch, formants, vibrato
        self.assertLess(p["vocal"], 0.3, p)                      # a chord of saws is not singing
        self.assertLess(p["vocal"], v["vocal"] / 3, (p, v))
        self.assertGreater(p["harmonic"], 0.5, p)                # but it is sustained and tonal
        self.assertGreater(p["harmonic"], 2 * p["percussive"], p)
        self.assertGreater(d["percussive"], 0.3, d)              # drums
        self.assertGreater(d["percussive"], d["harmonic"], d)
        self.assertGreater(d["percussive"], 3 * p["percussive"], (d, p))
        self.assertLess(d["vocal"], 0.1, d)
        self.assertGreater(d["bright"], p["bright"] - 0.2)
        # a voice over chords and drums is still heard; chords and drums without one are not
        self.assertGreater(f["band"]["vocal"], 0.5, f["band"])
        self.assertLess(f["padDrums"]["vocal"], 0.25, f["padDrums"])

    def test_silence_reads_zero_and_hiss_stays_dim(self):
        f = self.features()
        s = f["silence"]
        self.assertEqual(s["bands"], [0] * 8)
        for k in ("vocal", "harmonic", "percussive"):
            self.assertEqual(s[k], 0, k)
        self.assertEqual(s["hits"], 0)
        self.assertIsNone(s["last"]["key"])
        h = f["hiss"]
        self.assertEqual(h["hits"], 0, h)
        self.assertLess(max(h["bands"]), 0.6, h)                # room hiss never fills the meters
        self.assertEqual(h["vocal"], 0)

    def test_chroma(self):
        out = node("""
const sr = 48000, last = x => { const fr = Y.listen(M, x, sr); return fr[fr.length - 1].chroma };
const a = last(Y.tone(Y.buf(sr, 3), sr, 440, 0.5));
const c = Y.buf(sr, 3); for (const f of [261.63, 329.63, 392]) for (let h = 1; h <= 4; h++) Y.tone(c, sr, f * h, 0.3 / h);
console.log(JSON.stringify([a, last(c)]))""")
        a, c = out
        self.assertEqual(a.index(max(a)), 9)                     # A
        self.assertAlmostEqual(max(a), 1.0, places=2)
        top3 = sorted(range(12), key=lambda i: -c[i])[:3]
        self.assertEqual(sorted(top3), [0, 4, 7])                # C E G

    def test_sections_and_a_drop_live(self):
        """Full drums and bass, a breakdown (hats and a pad, no bass) of 12 s, then the bass
        back with the kick: the section counter steps and a drop fires right after 34 s."""
        out = node("""
const sr = 48000, x = Y.buf(sr, 46);
Y.drums(x, sr, 128, 0.5, 22, {kick: 0.5, snare: 0.3, hat: 0.15}); Y.bassline(x, sr, 128, 0.5, 22, 0.2);
Y.drums(x, sr, 128, 22, 34, {kick: 0, snare: 0, hat: 0.1}); Y.pad(x, sr, 22, 34, 0.08, [220, 261.63, 329.63]);
Y.drums(x, sr, 128, 34, 46, {kick: 0.7, snare: 0.4, hat: 0.2}); Y.bassline(x, sr, 128, 34, 46, 0.35);
const fr = Y.listen(M, x, sr);
console.log(JSON.stringify({drops: fr.filter(f => f.drop).map(f => f.t), sections: fr.filter((f, i) => i && f.section !== fr[i - 1].section).map(f => f.t),
  e: [fr.find(f => f.t > 20).energy, fr.find(f => f.t > 33).energy, fr.find(f => f.t > 45).energy]}))""", timeout=180)
        self.assertEqual(len(out["drops"]), 1, out)
        self.assertTrue(34 <= out["drops"][0] <= 35.5, out)
        self.assertTrue(any(22 <= t <= 30 for t in out["sections"]), out)    # into the breakdown
        self.assertTrue(any(34 <= t <= 42 for t in out["sections"]), out)    # out of it
        self.assertLess(out["e"][1], out["e"][0])                            # the breakdown is quieter
        self.assertGreater(out["e"][2], out["e"][1])


    def test_a_bass_line_is_not_a_pad(self):
        """Strings & pads (harmonic) ignore a bass line and kick tails, rise when a pad comes
        in, and read alike live and in a song map."""
        out = node("""
const S = 10, res = {};
const sigs = {bass: (x, sr) => Y.bassline(x, sr, 120, 0.5, S, 0.3), drums: (x, sr) => Y.drums(x, sr, 120, 0.5, S),
              drumsBass: (x, sr) => { Y.drums(x, sr, 120, 0.5, S); Y.bassline(x, sr, 120, 0.5, S, 0.3) },
              drumsBassPad: (x, sr) => { Y.drums(x, sr, 120, 0.5, S); Y.bassline(x, sr, 120, 0.5, S, 0.3); Y.pad(x, sr, 0, S, 0.08) },
              pad: (x, sr) => Y.pad(x, sr, 0, S, 0.1)};
for (const [k, f] of Object.entries(sigs)){
  const x = Y.buf(48000, S); f(x, 48000);
  const fr = Y.listen(M, x, 48000).filter(q => q.t > 2);
  const y = Y.buf(32000, S); f(y, 32000); const m = await M.analyseSong(y, 32000, {}), h = m.frames.harmonic.slice(100);
  res[k] = {live: fr.reduce((s, q) => s + q.harmonic, 0) / fr.length, song: h.reduce((a, b) => a + b, 0) / h.length};
}
console.log(JSON.stringify(res))""", timeout=240)
        for k in ("bass", "drums", "drumsBass"):
            for w in ("live", "song"):
                self.assertLess(out[k][w], 0.15, (k, w, out))
        for w in ("live", "song"):
            self.assertGreater(out["pad"][w], 0.6, (w, out))
            self.assertGreater(out["drumsBassPad"][w], out["drumsBass"][w] + 0.25, (w, out))

    def test_quiet_music_in_a_room_keeps_its_strings_and_voice(self):
        """Drums, a pad and a voice played 35 dB down with room hiss 15 dB under them (music
        in the background on a phone): the sustained part and the voice still read, not just
        the drums."""
        out = node("""
const sr = 48000, S = 12, res = [];
for (const [g, hiss] of [[1, 0], [0.018, 0.0005]]){
  const x = Y.buf(sr, S); Y.drums(x, sr, 120, 0.25, S); Y.pad(x, sr, 0, S, 0.08); Y.vocal(x, sr, 4, S, 0.15);
  for (let i = 0; i < x.length; i++) x[i] *= g; if (hiss) Y.noise(x, sr, hiss, 5);
  const fr = Y.listen(M, x, sr).filter(f => f.t > 5), avg = n => fr.reduce((s, f) => s + f[n], 0) / fr.length;
  res.push({harmonic: avg('harmonic'), vocal: avg('vocal'), kicks: fr.filter(f => f.kick).length});
}
console.log(JSON.stringify(res))""", timeout=180)
        clean, quiet = out
        self.assertGreater(quiet["harmonic"], 0.6 * clean["harmonic"], out)
        self.assertGreater(quiet["harmonic"], 0.4, out)
        self.assertGreater(quiet["vocal"], 0.6 * clean["vocal"], out)
        self.assertGreaterEqual(quiet["kicks"], clean["kicks"] - 1, out)

    def test_no_drop_between_two_songs(self):
        """Silence or room hiss between two songs is not a breakdown: the next song's first
        kick is not a drop. (A breakdown with music in it still is: the test above.)"""
        out = node("""
const sr = 48000, res = {};
for (const gap of ['silence', 'hiss']){
  const x = Y.buf(sr, 30); Y.drums(x, sr, 120, 0.5, 12); Y.bassline(x, sr, 120, 0.5, 12, 0.3);
  if (gap === 'hiss') Y.noise(x, sr, 0.0005);
  Y.drums(x, sr, 100, 16, 30); Y.bassline(x, sr, 100, 16, 30, 0.3);
  res[gap] = Y.listen(M, x, sr).filter(f => f.drop).map(f => f.t);
}
console.log(JSON.stringify(res))""", timeout=180)
        self.assertEqual(out, {"silence": [], "hiss": []})


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Songs(unittest.TestCase):
    """analyseSong at 32 kHz, as the page runs it after decoding a file."""

    def loop(self, bpm, secs=30):
        p = 60.0 / bpm
        return node(f"""
const sr = 32000, x = Y.buf(sr, {secs}); Y.drums(x, sr, {bpm}, 0.5, {secs}); Y.noise(x, sr, 0.002);
const m = await M.analyseSong(x, sr, {{name: 'loop'}});
console.log(JSON.stringify({{bpm: m.bpm, beats: m.beats, downbeats: m.downbeats, hits: m.hits}}))"""), p

    def check_loop(self, bpm):
        m, p = self.loop(bpm)
        self.assertAlmostEqual(m["bpm"], bpm, delta=1.0, msg=m["bpm"])
        beats = m["beats"]
        self.assertGreater(len(beats), 0.9 * 29.5 / p)
        for b in beats:
            k = round((b - 0.5) / p)
            self.assertLess(abs(b - (0.5 + k * p)), 0.03, (b, bpm))
        self.assertGreater(len(m["downbeats"]), len(beats) / 4 - 2)
        kicks = [0.5 + 2 * k * p for k in range(int(30 / (2 * p)) + 1)]
        for t, s in m["hits"]["kick"]:
            self.assertLess(nearest(t, kicks), 0.025, (t, bpm))
            self.assertTrue(0 < s <= 1)
        self.assertGreater(len(m["hits"]["kick"]), 0.9 * 29.5 / (2 * p))

    def test_beats_at_120(self):
        self.check_loop(120)

    def test_beats_at_128(self):
        self.check_loop(128)

    def test_beats_at_95(self):
        self.check_loop(95)

    def test_kicks_and_hats_in_a_song(self):
        out = node("""
const sr = 32000, x = Y.buf(sr, 12), K = [], H = [];
for (let t = 0.5; t < 6; t += 0.513){ Y.kick(x, sr, t); K.push(t) }
for (let t = 6.25; t < 12; t += 0.381){ Y.hat(x, sr, t); H.push(t) }
Y.noise(x, sr, 0.002);
const m = await M.analyseSong(x, sr, {});
console.log(JSON.stringify({K, H, hits: m.hits}))""")
        K, H, hits = out["K"], out["H"], out["hits"]
        self.assertEqual(len(hits["kick"]), len(K), hits["kick"])
        for t, _ in hits["kick"]:
            self.assertLess(nearest(t, K), 0.025)
        self.assertEqual(len(hits["hat"]), len(H), hits["hat"])
        for t, _ in hits["hat"]:
            self.assertLess(nearest(t, H), 0.025)
        self.assertEqual(hits["snare"], [])

    def test_pitched_low_end_in_a_song(self):
        """Song analysis: a bass line, a plucked bass and guitar chugs alone give no kicks or
        snares; under the drums the kicks and snares are the drum's."""
        out = node("""
const sr = 32000, S = 20, K = [], N = [];
for (let b = 0; 0.5 + b * 0.5 < S; b++) (b % 2 ? N : K).push(0.5 + b * 0.5);
const sigs = {bass: x => Y.bassline(x, sr, 120, 0.5, S, 0.3), pluck: x => Y.bassPluck(x, sr, 120, 0.5, S, 0.4),
              chugs: x => Y.guitar(x, sr, 0, S, 0.3, 82.41, 0.25), held: x => Y.guitar(x, sr, 0, S, 0.3),
              drumsBass: x => { Y.drums(x, sr, 120, 0.5, S); Y.bassline(x, sr, 120, 0.5, S, 0.3) },
              drumsPluck: x => { Y.drums(x, sr, 120, 0.5, S); Y.bassPluck(x, sr, 120, 0.5, S, 0.3) },
              drumsChugs: x => { Y.drums(x, sr, 120, 0.5, S); Y.guitar(x, sr, 0, S, 0.15, 82.41, 0.25) }};
const out = {K, N};
for (const [k, f] of Object.entries(sigs)){ const x = Y.buf(sr, S); f(x); const m = await M.analyseSong(x, sr, {});
  out[k] = {kick: m.hits.kick.map(h => h[0]), snare: m.hits.snare.map(h => h[0])} }
console.log(JSON.stringify(out))""", timeout=240)
        K, N = out["K"], out["N"]
        for k in ("bass", "pluck", "chugs", "held"):
            # (a note out of silence may read as an 808's boom: at most the very first)
            self.assertTrue(len(out[k]["kick"]) <= 1 and all(t < 0.6 for t in out[k]["kick"]), (k, out[k]["kick"]))
            self.assertEqual(out[k]["snare"], [], k)
        for k in ("drumsBass", "drumsPluck", "drumsChugs"):
            kick, sn = out[k]["kick"], out[k]["snare"]
            self.assertGreaterEqual(len([t for t in kick if nearest(t, K) < 0.03]), len(K) - 1, (k, kick))
            self.assertLessEqual(len([t for t in kick if nearest(t, K) >= 0.03]), 1, (k, kick))
            self.assertGreaterEqual(len([t for t in sn if nearest(t, N) < 0.045]), len(N) - 1, (k, sn))
            self.assertLessEqual(len([t for t in sn if nearest(t, N) >= 0.045]), 1, (k, sn))

    def test_half_time(self):
        """A 75 BPM groove (kick and snare on the quarters, hats on the eighths) is 75, not
        150, in a song map and live (the page's own tracker); 150 BPM drums stay 150, and the
        live beat's phase is on the drums."""
        out = node(f"const P = require({json.dumps(str(ROOT / 'tests' / 'music_page_sim.js'))});\n" + """
const res = {};
for (const bpm of [75, 150]){
  const y = Y.buf(32000, 40); Y.drums(y, 32000, bpm, 0.5, 40); const m = await M.analyseSong(y, 32000, {});
  const x = Y.buf(48000, 30); Y.drums(x, 48000, bpm, 0.5, 30);
  const live = P.run(x, 48000, 15), per = 60 / bpm;
  let err = 0; for (const [t, , ph] of live){ const tr = ((t - 0.5) / per) % 1; err = Math.max(err, Math.abs(((ph - tr + 0.5) % 1 + 1) % 1 - 0.5)) }
  res[bpm] = {song: m.bpm, beats: m.beats.length, live: [Math.min(...live.map(q => q[1])), Math.max(...live.map(q => q[1]))], phaseErr: err};
}
// the rule on its own: drums on every other beat, hats between -> the drums' parity
const beats = [], dr = [], hh = []; for (let j = 0; j < 16; j++){ beats.push(j * 0.4); (j % 2 ? hh : dr).push(j * 0.4 + 0.01) }
res.rule = [M.halfTimeParity(beats, dr, hh), M.halfTimeParity(beats.slice(1), dr, hh), M.halfTimeParity(beats, beats, hh)];
console.log(JSON.stringify(res))""", timeout=240)
        self.assertAlmostEqual(out["75"]["song"], 75, delta=1, msg=out)
        self.assertAlmostEqual(out["150"]["song"], 150, delta=1.5, msg=out)
        for b in ("75", "150"):
            lo, hi = out[b]["live"]
            self.assertAlmostEqual(lo, float(b), delta=1.5, msg=out)
            self.assertAlmostEqual(hi, float(b), delta=1.5, msg=out)
            self.assertLess(out[b]["phaseErr"], 0.1, out)
        self.assertEqual(out["rule"], [0, 1, -1])

    def test_a_silent_bar_is_not_a_breakdown(self):
        """A song that stops dead for 3 s and comes back: no drop marked at the return."""
        out = node("""
const sr = 32000, x = Y.buf(sr, 34);
Y.drums(x, sr, 120, 0.5, 14); Y.bassline(x, sr, 120, 0.5, 14, 0.3);
Y.drums(x, sr, 120, 17, 34); Y.bassline(x, sr, 120, 17, 34, 0.3);
const m = await M.analyseSong(x, sr, {}); console.log(JSON.stringify(m.drops))""", timeout=180)
        self.assertFalse([d for d in out if 16 <= d <= 18.5], out)

    def test_a_song_map(self):
        """Drums, bass and a C major pad for 20 s; a 12 s breakdown (hats, an A minor pad);
        then the bass back harder: sections at ~20 and ~32 s, a drop at 32 s; and the map
        has exactly the shape POST /api/song takes."""
        m = node("""
const sr = 32000, bpm = 128, x = Y.buf(sr, 52);
Y.drums(x, sr, bpm, 0.5, 20, {kick: 0.5, snare: 0.3, hat: 0.15}); Y.bassline(x, sr, bpm, 0.5, 20, 0.2); Y.pad(x, sr, 0, 20, 0.12);
Y.drums(x, sr, bpm, 20, 32, {kick: 0, snare: 0, hat: 0.1}); Y.pad(x, sr, 20, 32, 0.08, [220, 261.63, 329.63]);
Y.drums(x, sr, bpm, 32, 52, {kick: 0.7, snare: 0.4, hat: 0.2}); Y.bassline(x, sr, bpm, 32, 52, 0.35); Y.pad(x, sr, 32, 52, 0.15, [220, 261.63, 329.63]);
Y.noise(x, sr, 0.002);
const prog = []; const m = await M.analyseSong(x, sr, {name: 'Test song.mp3', onProgress: p => prog.push(p)});
m._prog = prog; m._bytes = JSON.stringify(m).length;
console.log(JSON.stringify(m))""", timeout=180)
        self.assertEqual(m["name"], "Test song.mp3")
        self.assertEqual(m["fps"], 50)
        self.assertAlmostEqual(m["duration"], 52, places=2)
        n = round(m["duration"] * 50)
        fr = m["frames"]
        self.assertEqual(sorted(fr), ["bands", "bright", "chroma", "energy", "harmonic", "percussive", "vocal"])
        for k in ("vocal", "harmonic", "percussive", "bright", "energy"):
            self.assertEqual(len(fr[k]), n, k)
            self.assertTrue(all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in fr[k]), k)
        self.assertEqual(len(fr["bands"]), n)
        self.assertTrue(all(len(r) == 8 and all(0 <= v <= 1 for v in r) for r in fr["bands"]))
        self.assertEqual(len(fr["chroma"]), n)
        self.assertTrue(all(len(r) == 12 and all(0 <= v <= 1 for v in r) and (max(r) == 1 or max(r) == 0) for r in fr["chroma"]))
        self.assertAlmostEqual(m["bpm"], 128, delta=1)
        self.assertEqual(m["beats"], sorted(m["beats"]))
        self.assertTrue(set(m["downbeats"]) <= set(m["beats"]))
        self.assertEqual(sorted(m["hits"]), ["hat", "kick", "snare"])
        for k, v in m["hits"].items():
            self.assertTrue(all(len(h) == 2 and 0 <= h[0] <= 52 and 0 < h[1] <= 1 for h in v), k)
        starts = [s["start"] for s in m["sections"]]
        self.assertEqual(starts[0], 0)
        self.assertEqual(len(starts), 3, m["sections"])
        self.assertAlmostEqual(starts[1], 20, delta=1.5)
        self.assertAlmostEqual(starts[2], 32, delta=1.5)
        self.assertLess(m["sections"][1]["energy"], m["sections"][0]["energy"])
        self.assertGreater(m["sections"][2]["energy"], m["sections"][1]["energy"])
        self.assertEqual(len(m["drops"]), 1, m["drops"])
        self.assertAlmostEqual(m["drops"][0], 32, delta=0.3)
        self.assertIn(m["key"], list(range(12)))
        # per frame: the breakdown has no bass, the drop is loud
        self.assertLess(fr["bands"][26 * 50][1], 0.2)
        self.assertGreater(fr["energy"][40 * 50], fr["energy"][26 * 50] + 0.3)
        # progress is reported and ends at 1; ~7 kB a second of song (a 4-minute song ~1.6 MB)
        self.assertEqual(m["_prog"][-1], 1)
        self.assertEqual(m["_prog"], sorted(m["_prog"]))
        self.assertLess(m["_bytes"] / 52, 8000)

    def test_singing_chords_and_drums_in_songs(self):
        out = node("""
const sr = 32000, out = {};
for (const [k, x] of [['vocal', Y.vocal(Y.buf(sr, 8), sr, 0, 8)], ['pad', Y.pad(Y.buf(sr, 8), sr, 0, 8)], ['drums', Y.drums(Y.buf(sr, 8), sr, 120, 0, 8)]]){
  const m = await M.analyseSong(x, sr, {}), avg = n => m.frames[n].slice(50, 350).reduce((a, b) => a + b, 0) / 300;
  out[k] = {vocal: avg('vocal'), harmonic: avg('harmonic'), percussive: avg('percussive'), chroma: m.frames.chroma[200], key: m.key};
}
const a = await M.analyseSong(Y.tone(Y.buf(sr, 4), sr, 440, 0.5), sr, {});
out.a = a.frames.chroma[100];
console.log(JSON.stringify(out))""")
        v, p, d = out["vocal"], out["pad"], out["drums"]
        self.assertGreater(v["vocal"], 0.6, v)
        self.assertLess(p["vocal"], 0.3, p)
        self.assertGreater(p["harmonic"], 0.5, p)
        self.assertGreater(p["harmonic"], 3 * p["percussive"], p)
        self.assertGreater(d["percussive"], 0.3, d)
        self.assertGreater(d["percussive"], 3 * d["harmonic"], d)
        self.assertLess(d["vocal"], 0.1, d)
        self.assertEqual(out["a"].index(1), 9)
        self.assertEqual(sorted(sorted(range(12), key=lambda i: -p["chroma"][i])[:3]), [0, 4, 7], p["chroma"])

    def test_four_minutes_in_good_time(self):
        """A 4-minute song: the page yields to the browser while it works (progress at least
        every few % of the song), and it is quick enough here for a phone to do it in < 20 s."""
        out = node("""
const sr = 32000, x = Y.buf(sr, 240);
const one = Y.buf(sr, 8); Y.drums(one, sr, 120, 0, 8); Y.bassline(one, sr, 120, 0, 8, 0.2); Y.pad(one, sr, 0, 8, 0.1); Y.vocal(one, sr, 0, 8, 0.1);
for (let i = 0; i < x.length; i++) x[i] = one[i % one.length];
let n = 0, gap = 0, last = 0; const t0 = Date.now();
const m = await M.analyseSong(x, sr, {onProgress: p => { n++; gap = Math.max(gap, p - last); last = p }});
console.log(JSON.stringify({ms: Date.now() - t0, n, gap, frames: m.frames.vocal.length, bytes: JSON.stringify(m).length, bpm: m.bpm}))""", timeout=300)
        self.assertEqual(out["frames"], 12000)
        self.assertLess(out["gap"], 0.1, out)
        self.assertGreater(out["n"], 20)
        self.assertLess(out["ms"], 8000, out)             # ~3 s on this container; phones are ~2-4x slower
        self.assertLess(out["bytes"], 3_000_000, out)
        self.assertAlmostEqual(out["bpm"], 120, delta=1)


if __name__ == "__main__":
    unittest.main()
