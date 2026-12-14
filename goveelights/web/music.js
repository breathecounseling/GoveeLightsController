/* Music analysis for the lights (Play -> Listen, Listen to this PC, Play a song).

   One file, three places it runs:
   - the page (window.Music): the realtime Listener for the microphone or the PC's sound,
     and analyseSong() for a song file picked on the Play tab;
   - an AudioWorklet (registerProcessor below): a tap that hands the page raw sample blocks;
   - node (module.exports), for the unit tests (tests/test_music_analysis.py).
   It has no dependencies and touches no page globals.

   WHAT IT MEASURES (the fields of POST /api/beat and of a song map)
     bands      8 log-spaced bands, each auto-ranged on its own: sub 20-60 Hz, bass 60-150,
                lowmid 150-400, mid 400-1000, highmid 1000-2500, presence 2500-5000,
                brilliance 5000-10000, air 10000-16000. dB of the band's energy mapped
                between a slowly falling peak and a floor (>= 24 dB apart), so a quiet room and
                a loud party both use 0..1; below SILENT_DB the band reads 0. Envelope: fast
                attack, ~150 ms release.
     kick / snare / hat   drum hits, each from its own onset function with an adaptive
                threshold (mean + k * sd of the last second and 1.6 x the mean, never below a
                floor), a re-arm rule and a refractory gap: kick = log-magnitude spectral flux
                of 20-120 Hz, when 20-100 Hz is a real part of the sound (within 12 dB of the
                total) and what rose is the low end (its power rise >= 3 dB over the 150-1000
                Hz body's: not a guitar chug or a bright bass note), confirmed ~85 ms later
                only if the low end has died away like a kick's (LowEnv + kickFade: what the
                hit added falls >= 0.04 dB/ms, not a bass note, a held low note or beating
                partials) and is within 9 dB of the kicks around it (not an off-beat bass
                note); snare = the geometric mean of the rise of the body bands (150-1000 Hz)
                and of the rattle bands (2.5-10 kHz), so it needs both, when the body is
                within 15 dB of the total and the rattle carries real energy (its power rise
                no more than 11 dB under the body's: a guitar chug's is ~15 dB under); hat =
                flux of 5-16 kHz when no snare fires. The flux sees the top 40 dB under the
                loudest recent bin, so near-silent bins don't make hits. Snares are decided
                one frame (~21 ms) late, past the edge splatter of a hit's first frame, kicks
                ~85 ms late; the times reported are the hits' own.
                Strength = flux / a slowly decaying peak of that flux.
     harmonic / percussive   from harmonic/percussive separation (HPSS, FitzGerald 2010),
                150 Hz-5 kHz. Realtime it is causal: harmonic = the median across time of the
                last 9 frames (about 190 ms, never above the current frame), its own level
                auto-ranged (like a band) x its share of the whole sound (40 dB or more under
                it reads 0: the window leakage of a bass line or kick tails, not a pad) x how
                tonal it is (low spectral flatness, or most of its energy in 4+ clear spectral
                peaks, which a room's noise floor doesn't hide), so a new held chord reaches it
                about 100 ms late; percussive = the median across 1/3-octave bands of their rise
                since the last frame (a drum lifts every band at once, a new note only a
                few), so drums reach it at once. Offline (songs) the medians are centred
                (soft masks between a time median and a frequency median), the rest alike.
     vocal      a lead voice, looked for in the moving part of the harmonic spectrum (minus
                90% of its 1.5 s average, so held chords and pads under a singer fade out of
                it): its spectral peaks (80-4000 Hz, weighted by amplitude) mostly explained
                as the harmonics of one pitch (100-700 Hz) with its first harmonics all there
                (a chord or noise is not), harmonic levels that stray from a straight tilt
                (formants: vowels have them, saws and organs don't), a pitch that moves like
                a voice (vibrato, glides) and enough of the 200-4000 Hz energy, gated down a
                little by drums. Not a source separator: a voice much quieter than the band
                reads low.
     chroma     the spectral peaks of 80 Hz-5 kHz (of the harmonic part) folded into 12 pitch
                classes C..B, overtones weighted down (1/f above 200 Hz); max = 1.
     key        Krumhansl-Schmuckler: the long-term chroma against the 24 major/minor key
                profiles (Krumhansl & Kessler 1982); the tonic 0..11, or null while unsure.
     bright     spectral centroid, log-mapped 250 Hz..8 kHz to 0..1.
     energy     loudness over ~8 s (sections: verse vs chorus vs breakdown).
     section    a counter that steps when the music changes character (novelty between the
                last 4 s and the 4 s before of bands + chroma; at least 8 s apart).
     drop       the bass comes back hard after a breakdown (the bass at least 12 dB under its
                recent best for 2 s or more, then a kick with the bass back near its best).

   SONGS (analyseSong): the whole file is known, so the analysis is non-causal and does
   better: centred HPSS, per-song normalisation, hits picked as local peaks over a moving
   median, beats by dynamic programming (Ellis 2007: onset strength envelope, tempo from its
   autocorrelation with a log-Gaussian prior around 120 BPM, then the best-scoring beat
   sequence), downbeats from the bar phase with the most kick and bass, sections from a
   checkerboard kernel on the self-similarity of chroma + bands + loudness (Foote 2000),
   drops where loudness and bass jump at a section start after a quieter build, and the key.
   Output is the song map of POST /api/song (50 frames a second).
*/
(function (G) {
'use strict';

const BANDS = [[20, 60], [60, 150], [150, 400], [400, 1000], [1000, 2500], [2500, 5000], [5000, 10000], [10000, 16000]];
const BAND_NAMES = ['sub', 'bass', 'lowmid', 'mid', 'highmid', 'presence', 'brilliance', 'air'];
const KEY_NAMES = ['C', 'C♯', 'D', 'E♭', 'E', 'F', 'F♯', 'G', 'A♭', 'A', 'B♭', 'B'];
const SILENT_DB = -75;           // band energy (dB re a full-scale sine) under which a band reads 0
const FPS = 50;                  // song map frames a second
const LOGK = 100;                // log compression for flux: log(1 + LOGK * magnitude / ref), ref = the
                                 // loudest bin of the last few seconds (so flux sees the top 40 dB)
// Krumhansl & Kessler key profiles (C major, C minor)
const KK_MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88];
const KK_MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17];

const clamp01 = x => x < 0 ? 0 : x > 1 ? 1 : x;
const nextPow2 = n => { let p = 1; while (p < n) p <<= 1; return p };
const r3 = x => Math.round(x * 1000) / 1000;
const r2 = x => Math.round(x * 100) / 100;

// ----------------------------------------------------------------- FFT (radix-2)
const PLANS = new Map();
function fftPlan(n){
  let p = PLANS.get(n); if (p) return p;
  const bits = Math.round(Math.log2(n));
  if (1 << bits !== n) throw new Error('FFT size must be a power of two');
  const rev = new Uint32Array(n);
  for (let i = 0; i < n; i++){ let r = 0, x = i; for (let b = 0; b < bits; b++){ r = (r << 1) | (x & 1); x >>= 1 } rev[i] = r }
  const cos = new Float64Array(n >> 1), sin = new Float64Array(n >> 1);
  for (let i = 0; i < n >> 1; i++){ cos[i] = Math.cos(2 * Math.PI * i / n); sin[i] = -Math.sin(2 * Math.PI * i / n) }
  p = {n, rev, cos, sin}; PLANS.set(n, p); return p;
}
/* In-place forward complex FFT of (re, im), length a power of two. */
function fft(re, im){
  const n = re.length, p = fftPlan(n), rev = p.rev, C = p.cos, S = p.sin;
  for (let i = 0; i < n; i++){ const j = rev[i]; if (j > i){ let t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t } }
  for (let size = 2; size <= n; size <<= 1){
    const half = size >> 1, step = n / size;
    for (let i = 0; i < n; i += size){
      for (let j = 0, k = 0; j < half; j++, k += step){
        const a = i + j, b = a + half, wr = C[k], wi = S[k];
        const tr = re[b] * wr - im[b] * wi, ti = re[b] * wi + im[b] * wr;
        re[b] = re[a] - tr; im[b] = im[a] - ti; re[a] += tr; im[a] += ti;
      }
    }
  }
}
/* Magnitude spectrum of a real frame of n samples (n/2 + 1 bins), through one complex FFT of
   n/2 points. A Hann window is applied here; magnitudes are scaled so a full-scale sine
   reads 1 at its peak bin. */
class RealFFT {
  constructor(n){
    this.n = n; const m = this.m = n >> 1;
    this.re = new Float64Array(m); this.im = new Float64Array(m);
    this.win = new Float64Array(n);
    for (let i = 0; i < n; i++) this.win[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / n);
    this.wc = new Float64Array(m + 1); this.ws = new Float64Array(m + 1);
    for (let k = 0; k <= m; k++){ this.wc[k] = Math.cos(2 * Math.PI * k / n); this.ws[k] = Math.sin(2 * Math.PI * k / n) }
    this.scale = 4 / n;
  }
  /* x: n samples (or a getter-free array view); out: Float64Array(n/2 + 1). off: index of x[0]
     in the source (samples outside 0..x.length read as 0). */
  mag(x, out, off = 0){
    const m = this.m, re = this.re, im = this.im, w = this.win, len = x.length;
    if (off >= 0 && off + this.n <= len){
      for (let k = 0, i = off; k < m; k++, i += 2){ re[k] = x[i] * w[2 * k]; im[k] = x[i + 1] * w[2 * k + 1] }
    } else {
      for (let k = 0; k < m; k++){
        const i = off + 2 * k;
        re[k] = i >= 0 && i < len ? x[i] * w[2 * k] : 0;
        im[k] = i + 1 >= 0 && i + 1 < len ? x[i + 1] * w[2 * k + 1] : 0;
      }
    }
    fft(re, im);
    const sc = this.scale * 0.5;
    for (let k = 0; k <= m; k++){
      const a = k % m, b = (m - k) % m;
      const r1 = re[a], i1 = im[a], r2v = re[b], i2 = im[b];
      const er = r1 + r2v, ei = i1 - i2;              // 2 * even part
      const or_ = i1 + i2, oi = r2v - r1;             // 2 * odd part
      const c = this.wc[k], s = this.ws[k];
      const xr = er + c * or_ + s * oi, xi = ei + c * oi - s * or_;
      out[k] = Math.sqrt(xr * xr + xi * xi) * sc;
    }
    return out;
  }
}

// ----------------------------------------------------------------- shared spectrum geometry
/* Bin ranges and lookup tables for one sample rate and frame size. */
function setup(sr, n){
  const bins = (n >> 1) + 1, hz = sr / n, top = bins - 1;
  const range = (f0, f1) => { const lo = Math.max(1, Math.ceil(f0 / hz)), hi = Math.min(top, Math.floor(f1 / hz - 1e-9)); return [lo, hi] };
  const bands = BANDS.map(([a, b]) => range(a, b));
  // 1/3-octave bands 150 Hz-12 kHz (at least one bin each) for the percussive measure
  const toct = [];
  for (let f = 150; f * Math.pow(2, 1 / 3) <= Math.min(12000, sr / 2); f *= Math.pow(2, 1 / 3)){ const r = range(f, f * Math.pow(2, 1 / 3)); if (r[0] <= r[1] && (!toct.length || r[0] > toct[toct.length - 1][1])) toct.push(r) }
  // pitch candidates for the voice detector: 100-700 Hz, a third of a semitone apart
  const f0s = [];
  for (let f = 100; f <= 700; f *= Math.pow(2, 1 / 36)) f0s.push(f);
  return {sr, n, bins, hz, bands, range, chroma: range(80, 5000),
          f0s, voice: range(200, 4000), hpss: range(150, 5000), cent: range(60, 16000),
          kick: range(20, 120), kickLow: range(20, 100), body: range(150, 1000), noise: range(2500, 10000), hat: range(5000, 16000),
          low: range(40, 180), onset: range(30, 8000), toct,
          toBody: toct.map((r, i) => r[0] * hz >= 140 && r[1] * hz <= 1100 ? i : -1).filter(i => i >= 0),
          toNoise: toct.map((r, i) => r[0] * hz >= 2400 && r[1] * hz <= 10500 ? i : -1).filter(i => i >= 0),
          m2: new Float64Array(bins)};
}
function bandSum(m2, lo, hi){ let s = 0; for (let k = lo; k <= hi; k++) s += m2[k]; return s }
const dB = p => 10 * Math.log10(p + 1e-12);

/* Snare evidence: the rise (dB) of the 1/3-octave bands since the last frame (st keeps the
   last levels; st.td holds the rises), a band 30 dB under the loudest one not counting; then
   the geometric mean of the body's (150-1000 Hz) and the rattle's (2.5-10 kHz) mean rise:
   a snare lifts both at once, a kick or a hi-hat only one. Band levels are steadier than
   single bins on noise. */
function snareRise(m2, S, st){
  const tb = S.toct, n = tb.length;
  if (!st.tn){ st.tn = new Float64Array(n); st.tl = new Float64Array(n); st.td = new Float64Array(n); st.ok = false }
  const tn = st.tn, tl = st.tl, td = st.td; let tmax = -120;
  for (let i = 0; i < n; i++){ tl[i] = dB(bandSum(m2, tb[i][0], tb[i][1])); if (tl[i] > tmax) tmax = tl[i] }
  for (let i = 0; i < n; i++){ td[i] = st.ok && tl[i] > tmax - 30 ? Math.max(0, tl[i] - Math.max(tn[i], tmax - 30)) : 0; tn[i] = tl[i] }
  st.ok = true;
  let rb = 0, rn = 0;
  for (const i of S.toBody) rb += td[i] / S.toBody.length;
  for (const i of S.toNoise) rn += td[i] / S.toNoise.length;
  return Math.sqrt(rb * rn);
}
/* The low end (under ~120 Hz) sample by sample: two cascaded second-order Butterworth
   low-passes (24 dB/octave), so its loudness can be read in short blocks with no analysis
   window smearing it. A kick drum's low end dies away fast (most of it within 100-200 ms);
   a bass note, a held low guitar note or the beating of a chord's low partials hangs on. */
class LowEnv {
  constructor(sr, fc = 120){
    const w = 2 * Math.PI * fc / sr, c = Math.cos(w), al = Math.sin(w) / (2 * Math.SQRT1_2), a0 = 1 + al;
    this.b0 = (1 - c) / 2 / a0; this.b1 = (1 - c) / a0; this.b2 = this.b0; this.a1 = -2 * c / a0; this.a2 = (1 - al) / a0;
    this.z = new Float64Array(8);
  }
  /* the low end's peak level (dB) in x[from..to) (the state carries on from the last call):
     a block of ~20 ms holds at least half a cycle of anything over 25 Hz, so its peak is the
     low end's envelope, without the ripple a mean over a cycle and a bit would have */
  block(x, from, to){
    const {b0, b1, b2, a1, a2} = this, z = this.z; let e = 0;
    for (let i = from; i < to; i++){
      let v = x[i];
      for (let s = 0; s < 8; s += 4){
        const y = b0 * v + b1 * z[s] + b2 * z[s + 1] - a1 * z[s + 2] - a2 * z[s + 3];
        z[s + 1] = z[s]; z[s] = v; z[s + 3] = z[s + 2]; z[s + 2] = y; v = y;
      }
      const a = v < 0 ? -v : v; if (a > e) e = a;
    }
    return dB(e * e);
  }
}
/* A kick is a low thump that dies away. lv(i): the low end's level (dB) in block i (LowEnv,
   ~20 ms blocks), pk: the hit's loudest block. kickFade() is how far (dB) what the hit
   added has fallen k blocks on (the mean of blocks pk + k - 1 and pk + k: a kick and a bass
   note of another pitch beat together, and one dip of that is not the kick dying away).
   "What the hit added" is its level over the low end that was already there, carried on
   at the rate that was already fading (the tail of the last kick, a held bass note). It
   counts as a kick when that fall is at least KICK_FADE dB a millisecond: a kick's low end
   decays with a time constant of about 0.1 s (0.06-0.09 dB/ms), a plucked bass note, a
   held low guitar note or the beating of low partials hangs on (0.01-0.035 dB/ms). */
const KICK_FADE = 0.04;
/* A kick with a long boom (an 808, a big room: a time constant up to ~0.3 s) fades as slowly
   as a bass note: it counts too when it fades at all (KICK_FADE_SLOW dB a millisecond) and
   jumped at least KICK_JUMP_DB out of the low end that was there (lv(pk) over lv(pk - 3)):
   a kick rises 10-40 dB out of the last one's tail, a bass note out of the last note 3-7 dB.
   (A note out of silence jumps as far: the first one of a bass line may read as a kick.) */
const KICK_FADE_SLOW = 0.008, KICK_JUMP_DB = 10;
function kickDies(lv, pk, k, ms){
  const f = kickFade(lv, pk, k);
  return f >= KICK_FADE * ms || f >= KICK_FADE_SLOW * ms && lv(pk) - lv(pk - 3) >= KICK_JUMP_DB;
}
function kickFade(lv, pk, k){
  const b1 = lv(pk - 2), b2 = lv(pk - 3), slope = Math.min(0, b1 - b2);
  const tail = j => Math.pow(10, (b1 + slope * (j - pk + 2)) / 10), P = j => Math.pow(10, lv(j) / 10);
  const a = P(pk) - tail(pk);
  if (a <= 0) return 0;
  let f = 0;
  for (const e of [pk + k - 1, pk + k]){
    const b = P(e) - tail(e);
    // under the tail we expected: the tail was a guess (beating, a ragged fade), so take
    // the whole low end's fall instead
    f += 0.5 * (b > 0.05 * a ? dB(a) - dB(b) : lv(pk) - lv(e));
  }
  return f;
}
const KICK_BLOCKS = 4;            // live: decided 4 blocks (~85 ms) after the peak
/* ...and is not much quieter than the kicks around it: a candidate whose low end peaks more
   than KICK_REL_DB under them is a bass note on the off-beat (or a ghost note too soft to
   matter). Live, "the kicks around it" is a level that jumps to each kick's peak and sinks
   by 2 dB a second. */
const KICK_REL_DB = 9;
/* What rises on a kick is the low end, not the 150-1000 Hz body: its power rise must be at
   least KICK_RISE_DB over the body's. Guitar chugs, power chords and bass notes with bright
   harmonics lift the body more than their lowest partial. */
const KICK_RISE_DB = 7;
/* A snare's rattle (2.5-10 kHz) carries real energy: its power rise at least SNARE_NB_DB
   relative to the body's (a guitar chug or a bass note lifts the body ~15 dB more), or
   SNARE_NB_SONG_DB in a song (its longer, overlapping frames see less of a hit's rise in
   two frames: a snare -2..-5 dB, a chug -8..-10). */
const SNARE_NB_DB = -11, SNARE_NB_SONG_DB = -6.5;
/* Rise check: power of band now minus two frames ago (the hit is between them). */
function riseOK(nowLow, wasLow, nowBody, wasBody){
  const dl = nowLow - wasLow, db = Math.max(0, nowBody - wasBody);
  return dl > 0 && dB(dl) - dB(db) >= KICK_RISE_DB;
}
function snareOK(nowNoise, wasNoise, nowBody, wasBody, least = SNARE_NB_DB){
  const dn = nowNoise - wasNoise, db = nowBody - wasBody;
  return dn > 0 && (db <= 0 || dB(dn) - dB(db) >= least);
}
/* Spectral flatness (geometric / arithmetic mean of magnitudes) of bins lo..hi: ~0.56 for
   noise, near 0 for a few clear tones. */
function flatness(mag, lo, hi){
  let g = 0, a = 0, n = 0;
  for (let k = lo; k <= hi; k++){ const m = mag[k] + 1e-9; g += Math.log(m); a += m; n++ }
  return n && a > 0 ? Math.exp(g / n) / (a / n) : 1;
}
/* The median of mag over bins k-w..k+w (within lo..hi): the local floor a spectral peak
   stands on (noise, or the valleys between a chord's partials). */
const FLOOR_BUF = new Float64Array(33);
function localFloor(mag, k, lo, hi, w = 8){
  let n = 0; for (let j = Math.max(lo, k - w); j <= Math.min(hi, k + w); j++) FLOOR_BUF[n++] = mag[j];
  return median(FLOOR_BUF, n);
}
/* How tonal a spectrum is, 0..1: the share of its energy (bins lo..hi) in spectral peaks
   standing at least 12 dB over their local floor (with the bin either side), counted
   when there are at least 4 of them (a chord, a pad, a voice's harmonics; not a drum's one
   ringing body tone). Notes, chords and pads are mostly such peaks; noise, drums and room
   hiss hardly have any, and a noise floor under the music doesn't hide the peaks (as it
   fills the valleys a global flatness measure would look at). */
function peakShare(mag, lo, hi){
  let all = 0, pk = 0, np = 0;
  for (let k = lo; k <= hi; k++) all += mag[k] * mag[k];
  if (all <= 1e-18) return 0;
  for (let k = Math.max(lo, 1); k <= hi; k++){
    const m = mag[k]; if (m <= mag[k - 1] || m < mag[k + 1]) continue;
    if (m < 4 * localFloor(mag, k, lo, hi)) continue;
    pk += m * m + mag[k - 1] * mag[k - 1] + (k + 1 <= hi ? mag[k + 1] * mag[k + 1] : 0); np++;
  }
  return np < 4 ? 0 : Math.min(1, pk / all);
}
/* How tonal the sustained part is, 0..1: low spectral flatness, or (when a noise floor
   fills the valleys between the partials: a quiet song in a room) most of its energy in
   clear spectral peaks. */
const tonalOf = (hm, lo, hi) => Math.max(clamp01((0.55 - flatness(hm, lo, hi)) / 0.4), clamp01((peakShare(hm, lo, hi) - 0.3) / 0.35));
function chromaOf(mag, S, out){
  out.fill(0);
  const [lo, hi] = S.chroma, hz = S.hz;
  for (let k = Math.max(lo, 1); k <= Math.min(hi, S.bins - 2); k++){
    const m = mag[k]; if (m <= mag[k - 1] || m < mag[k + 1] || m <= 0) continue;     // spectral peaks only: no window leakage
    const a = Math.log(mag[k - 1] + 1e-12), b = Math.log(m), c = Math.log(mag[k + 1] + 1e-12), den = a - 2 * b + c;
    const f = (k + (den < 0 ? Math.max(-0.5, Math.min(0.5, 0.5 * (a - c) / den)) : 0)) * hz;
    const p = 69 + 12 * Math.log2(f / 440), pc = ((p % 12) + 12) % 12, i0 = Math.floor(pc), fr = pc - i0;
    const e = m * m * 200 / Math.max(200, f);        // overtones count less than the notes they sit on
    out[i0 % 12] += e * (1 - fr); out[(i0 + 1) % 12] += e * fr;
  }
  return out;
}
/* How much of the whole sound the sustained part is, 0..1: 40 dB or more under it reads 0
   (the window leakage of a loud bass line or kick tails into 150 Hz+, not a pad), 25 dB
   under it or closer 1. The harmonic level is its own auto-ranged level times this, so a
   pad under a loud bass still reads, but a bass line alone is not strings. */
const ownShare = (ehDb, totDb) => clamp01((ehDb - totDb + 40) / 15);
function normMax(v){ let m = 0; for (let i = 0; i < v.length; i++) if (v[i] > m) m = v[i]; if (m > 0) for (let i = 0; i < v.length; i++) v[i] /= m; return v }

/* Spectral centroid of 60 Hz-16 kHz mapped to 0..1 (250 Hz -> 0, 8 kHz -> 1, log). */
function brightness(mag, S){
  const [lo, hi] = S.cent; let a = 0, b = 0;
  for (let k = lo; k <= hi; k++){ a += k * mag[k]; b += mag[k] }
  if (b <= 1e-9) return 0;
  return clamp01(Math.log2(a / b * S.hz / 250) / 5);
}

/* The voice measures of one spectrum (best read from its harmonic part). From the spectral
   peaks of 80-4000 Hz (parabolic-interpolated, weighted by dB above a floor 50 dB under the
   strongest), each pitch candidate (a strong peak divided by 1..6, kept within 100-700 Hz)
   scores (weight of the peaks it explains as harmonics, within 3%) / (all the weight) x
   (the share of its first harmonics, up to 10, that are there). Then:
   excess  that score for the best pitch: ~1 for one clear pitched voice, ~0.5 for a chord
           (no single pitch explains it), ~0 for noise and drums
   f0      that pitch (Hz)
   formant 0..1: how far the harmonics' levels stray from a straight spectral tilt (dB std,
           3 dB -> 0, 9 dB -> 1); vowels have formant peaks, saws and organs a smooth slope. */
function voiceOf(mag, S, out){
  const hz = S.hz, lo = Math.max(2, Math.ceil(80 / hz)), hi = Math.min(S.bins - 2, Math.floor(4000 / hz));
  out.excess = 0; out.f0 = 0; out.formant = 0;
  let mx = 0; for (let k = lo; k <= hi; k++) if (mag[k] > mx) mx = mag[k];
  if (mx < 1e-6) return out;
  const floor = 20 * Math.log10(mx) - 50, pf = S.pkF || (S.pkF = new Float64Array(64)), pw = S.pkW || (S.pkW = new Float64Array(64)), pd = S.pkD || (S.pkD = new Float64Array(64));
  let np = 0, tot = 0;
  for (let k = lo; k <= hi && np < 64; k++){
    const m = mag[k]; if (m <= mag[k - 1] || m < mag[k + 1]) continue;
    const d = 20 * Math.log10(m + 1e-12); if (d <= floor) continue;
    const a = Math.log(mag[k - 1] + 1e-12), b = Math.log(m + 1e-12), c = Math.log(mag[k + 1] + 1e-12), den = a - 2 * b + c;
    const off = den < 0 ? Math.max(-0.5, Math.min(0.5, 0.5 * (a - c) / den)) : 0;
    const w = Math.pow(10, (d - floor - 50) / 20);      // linear amplitude: quiet accompaniment counts little
    pf[np] = (k + off) * hz; pw[np] = w; pd[np] = d; tot += w; np++;
  }
  if (np < 2 || tot <= 0) return out;
  let best = 0, bf = 0;
  const score = f0 => {
    let ex = 0; const hmax = Math.min(10, Math.floor(4000 / f0)); let seen = 0;
    for (let i = 0; i < np; i++){
      const r = pf[i] / f0, h = Math.round(r);
      if (h >= 1 && Math.abs(r - h) < 0.03 * Math.max(1, h * 0.5)){ ex += pw[i]; if (h <= hmax) seen |= 1 << h }
    }
    let found = 0; for (let h = 1; h <= hmax; h++) if (seen & (1 << h)) found++;
    return ex / tot * found / Math.max(1, hmax);
  };
  // candidates from the 8 strongest peaks
  const order = Array.from({length: np}, (_, i) => i).sort((i, j) => pw[j] - pw[i]).slice(0, 8);
  for (const i of order) for (let d = 1; d <= 6; d++){
    const f = pf[i] / d; if (f < 100 || f > 700) continue;
    const s = score(f); if (s > best + 1e-9 || (Math.abs(s - best) <= 1e-9 && f > bf)){ best = s; bf = f }
  }
  if (!bf) return out;
  // refine: the pitch that best fits the matched peaks
  let num = 0, dn = 0;
  for (let i = 0; i < np; i++){ const r = pf[i] / bf, h = Math.round(r); if (h >= 1 && Math.abs(r - h) < 0.03 * Math.max(1, h * 0.5)){ num += pw[i] * pf[i] / h; dn += pw[i] } }
  if (dn > 0) bf = num / dn;
  out.excess = best; out.f0 = bf;
  // formants: the matched harmonics' levels against a straight line in (log f, dB)
  let n = 0, sx = 0, sy = 0, sxx = 0, sxy = 0; const xs = [], ys = [];
  for (let i = 0; i < np; i++){ const r = pf[i] / bf, h = Math.round(r);
    if (h >= 1 && pf[i] >= 150 && Math.abs(r - h) < 0.03 * Math.max(1, h * 0.5)){ const x = Math.log2(pf[i]), y = pd[i]; xs.push(x); ys.push(y); n++; sx += x; sy += y; sxx += x * x; sxy += x * y } }
  if (n >= 5){
    const b = (n * sxy - sx * sy) / Math.max(1e-9, n * sxx - sx * sx), a = (sy - b * sx) / n;
    let e = 0; for (let i = 0; i < n; i++){ const r = ys[i] - (a + b * xs[i]); e += r * r }
    out.formant = clamp01((Math.sqrt(e / n) - 3) / 6);
  }
  return out;
}

/* Krumhansl-Schmuckler: {key: tonic 0..11, minor: bool, r: correlation} for a chroma vector,
   or null when it is flat or silent. */
function keyOf(ch){
  let s = 0; for (let i = 0; i < 12; i++) s += ch[i];
  if (!(s > 1e-9)) return null;
  const corr = (prof, t) => {
    let ma = 0, mb = 0; for (let i = 0; i < 12; i++){ ma += ch[i]; mb += prof[i] } ma /= 12; mb /= 12;
    let ab = 0, aa = 0, bb = 0;
    for (let i = 0; i < 12; i++){ const a = ch[(i + t) % 12] - ma, b = prof[i] - mb; ab += a * b; aa += a * a; bb += b * b }
    return aa > 0 ? ab / Math.sqrt(aa * bb) : 0;
  };
  let best = null;
  for (let t = 0; t < 12; t++) for (const [prof, minor] of [[KK_MAJOR, false], [KK_MINOR, true]]){
    const r = corr(prof, t); if (!best || r > best.r) best = {key: t, minor, r} }
  return best;
}

// ----------------------------------------------------------------- realtime helpers
/* Auto-range in dB: a peak that jumps up and sinks `rel` dB/s, a floor that follows quiet
   passages down quickly and creeps up slowly; maps db to 0..1 over the top `span` dB
   (at least minSpan). The peak never sinks under `least` dB, so room hiss stays dim. */
function dbRange(st, db, dt, minSpan, rel, least = -45){
  if (st.peak == null){ st.peak = Math.max(db, least); st.floor = db - minSpan }
  st.peak = db > st.peak ? db : Math.max(least, st.peak - dt * rel);
  st.floor = db < st.floor ? st.floor + (db - st.floor) * Math.min(1, dt * 4) : st.floor + dt * 0.5;
  const span = Math.max(minSpan, st.peak - st.floor);
  return clamp01((db - (st.peak - span)) / span);
}
const follow = (prev, x, dt, att, rel) => prev + (x - prev) * (1 - Math.exp(-dt / Math.max(1e-4, x > prev ? att : rel)));

/* An onset detector on one flux signal: fires when the flux rises through
   max(floor, mean + k * sd of the last `win` s), at most once per `gap` s, and must fall
   back under 70% of the threshold to re-arm. Returns the hit's strength 0..1 (0 = none). */
class Onsets {
  constructor(o){ this.o = Object.assign({win: 1.0, k: 1.5, floor: 0.2, gap: 0.1}, o); this.h = []; this.last = -1e9; this.armed = true; this.peak = this.o.floor * 4; this.sum = 0; this.sq = 0 }
  step(x, t, dt, gate = true){
    const o = this.o, h = this.h;
    const n = h.length, mean = n ? this.sum / n : 0, sd = n ? Math.sqrt(Math.max(0, this.sq / n - mean * mean)) : 0;
    h.push(t, x); this.sum += x; this.sq += x * x;
    while (h.length > 2 && t - h[0] > o.win){ const v = h[1]; this.sum -= v; this.sq -= v * v; h.splice(0, 2) }
    const thr = Math.max(o.floor, mean + o.k * sd, mean * 1.6);
    this.peak = Math.max(x, this.peak * Math.exp(-dt / 4), o.floor * 3);
    let s = 0;
    if (t - h[0] < 0.25) return 0;                          // still learning the room's level
    if (x > thr && this.armed && t - this.last >= o.gap && gate){ s = Math.max(0.05, Math.min(1, x / this.peak)); this.last = t; this.armed = false }
    else if (x < thr * 0.7) this.armed = true;
    return s;
  }
}

/* The realtime listener. new Listener(sampleRate); then for each hop (about every 21 ms)
   process(frame, t): frame = the last `size` samples (Float32Array), t = when its last
   sample was heard (s). Returns the features (the same object every call: copy what you
   keep): {bands[8], kick, snare, hat (0 or this hit's strength), kickT, snareT, hatT
   (the hit's time), vocal, harmonic, percussive, chroma[12], key (0..11 | null), bright,
   energy, section (counter), drop (true on the frame a drop happens), rmsDb, lowFlux (the
   40-180 Hz flux on the analyser's byte scale, for the page's beat tracker)}. */
class Listener {
  constructor(sr, opt){
    opt = opt || {};
    const n = this.n = opt.size || 2048;
    this.sr = sr; this.S = setup(sr, n); this.F = new RealFFT(n);
    const B = this.S.bins;
    this.mag = new Float64Array(B); this.lm = new Float64Array(B); this.lmPrev = new Float64Array(B); this.first = true;
    this.byte = new Float64Array(B); this.bytePrev = new Float64Array(B);
    const [h0, h1] = this.S.hpss; this.hw = h1 - h0 + 1;
    this.rise = {}; this.pPeak = 6;
    this.M = 9; this.ring = new Float64Array(this.M * this.hw); this.rn = 0;
    this.hm = new Float64Array(B); this.steady = new Float64Array(B); this.lead = new Float64Array(B); this.tmp = new Float64Array(17);
    this.bst = BANDS.map(() => ({})); this.lst = {}; this.est = {}; this.hst = {};
    this.det = {kick: new Onsets({floor: 0.25, k: 1.6, gap: 0.12}), snare: new Onsets({floor: 4, k: 1.6, gap: 0.12}),
                hat: new Onsets({floor: 0.12, k: 1.5, gap: 0.06})};
    this.ch = new Float64Array(12); this.chLong = new Float64Array(12); this.chLongW = 0; this.keyAt = 0; this.key = null; this.keyR = 0;
    this.f0h = []; this.vo = {};
    this.energyP = 0; this.blk = {n: 0, v: new Float64Array(21)}; this.hist = []; this.nov = []; this.lastSection = -1e9;
    this.bassS = -120; this.bassRef = -120; this.lowSince = null; this.lowEnd = -1e9; this.lastDrop = -1e9;
    this.low = new LowEnv(sr); this.lb = []; this.bi = 0; this.bp = []; this.kc = null;
    this.t = null;
    this.out = {bands: [0, 0, 0, 0, 0, 0, 0, 0], kick: 0, snare: 0, hat: 0, kickT: null, snareT: null, hatT: null,
                vocal: 0, harmonic: 0, percussive: 0, chroma: new Array(12).fill(0), key: null, bright: 0, energy: 0,
                section: 0, drop: false, rmsDb: -120, lowFlux: 0};
  }
  process(frame, t){
    const S = this.S, n = this.n, mag = this.mag, o = this.out;
    const dt = this.t == null ? n / this.sr / 2 : Math.max(1e-3, Math.min(0.2, t - this.t)); this.t = t;
    const off = frame.length - n;
    this.F.mag(frame, mag, off);
    let rms = 0; for (let i = Math.max(0, off); i < frame.length; i++) rms += frame[i] * frame[i];
    o.rmsDb = dB(rms / n);
    const m2 = S.m2; for (let k = 0; k < S.bins; k++) m2[k] = mag[k] * mag[k];
    const hitT = t - n / this.sr / 2;              // a hit is heard about half a window before the frame ends
    // bands
    for (let b = 0; b < 8; b++){
      const [lo, hi] = S.bands[b];
      const db = lo <= hi ? dB(bandSum(m2, lo, hi)) : -120;
      const v = db < SILENT_DB ? 0 : dbRange(this.bst[b], db, dt, 24, 1.0);
      o.bands[b] = follow(o.bands[b], v, dt, 0.01, 0.15);
    }
    const totDb = dB(bandSum(m2, 1, S.bins - 1));
    const loud = d => d < SILENT_DB ? 0 : clamp01((d - (this.lst.peak - Math.max(30, this.lst.peak - this.lst.floor))) / Math.max(30, this.lst.peak - this.lst.floor));
    dbRange(this.lst, totDb, dt, 30, 0.5);
    // flux
    const lm = this.lm, lp = this.lmPrev;
    let mx = 0; for (let k = 1; k < S.bins; k++) if (mag[k] > mx) mx = mag[k];
    this.ref = Math.max(mx, (this.ref || 0) * Math.exp(-dt / 3), 0.01);
    const lk = LOGK / this.ref;
    for (let k = 0; k < S.bins; k++) lm[k] = Math.log(1 + lk * mag[k]);
    const flux = ([lo, hi]) => { if (this.first || lo > hi) return 0; let f = 0; for (let k = lo; k <= hi; k++){ const d = lm[k] - lp[k]; if (d > 0) f += d } return f / (hi - lo + 1) };
    const fk = flux(S.kick), fb = flux(S.body), fn = flux(S.noise), fh = flux(S.hat);
    // the old beat tracker's input: 40-180 Hz flux on the AnalyserNode's byte scale (-100..-30 dB)
    const by = this.byte, bp = this.bytePrev; let lf = 0;
    const [l0, l1] = S.low;
    for (let k = l0; k <= l1; k++){ by[k] = Math.max(0, Math.min(255, (20 * Math.log10(mag[k] * 0.21 + 1e-12) + 100) / 70 * 255)); const d = by[k] - (this.first ? 0 : bp[k]); if (d > 0) lf += d }
    o.lowFlux = lf / Math.max(1, l1 - l0 + 1);
    this.byte = bp; this.bytePrev = by;
    this.lm = lp; this.lmPrev = lm; this.first = false;
    // Kick and snare are decided a frame late (~21 ms; the hit times still say when they
    // happened): the frame where a hit first enters the window is all edge splatter, the
    // next one shows its real spectrum. A kick needs the low end (20-100 Hz) to be a real
    // part of the sound and a snare its body (150-1000 Hz): a snare only leaks into the
    // first, a kick's click and a hi-hat only into the second.
    const snareIn = snareRise(m2, S, this.rise), td = this.rise.td;
    const lowShare = dB(bandSum(m2, S.kickLow[0], S.kickLow[1])) - totDb;
    const bodyShare = dB(bandSum(m2, S.body[0], S.body[1])) - totDb;
    // ...and what rose must be the right thing: on a kick the low end's power (not the body's,
    // as on guitar chugs and bright bass notes), on a snare the rattle's as well as the body's
    const lowP = bandSum(m2, S.kick[0], S.kick[1]), bodyP = bandSum(m2, S.body[0], S.body[1]), noiseP = bandSum(m2, S.noise[0], S.noise[1]);
    const bph = this.bp, was = bph.length === 2 ? bph[0] : null;
    const kRise = !!was && riseOK(lowP, was[0], bodyP, was[1]), sRise = !!was && snareOK(noiseP, was[2], bodyP, was[1]);
    bph.push([lowP, bodyP, noiseP]); if (bph.length > 2) bph.shift();
    // the low end's loudness in this hop's new samples (no window): a kick must die away
    const hop = Math.max(1, Math.min(frame.length, Math.round(dt * this.sr)));
    const lb = this.low.block(frame, frame.length - hop, frame.length), lbs = this.lb;
    lbs.push(lb); if (lbs.length > 8) lbs.shift(); this.bi++;
    const bi = this.bi, lowAt = i => lbs[Math.max(0, Math.min(lbs.length - 1, i - bi + lbs.length - 1))];
    const pend = this.pend || (this.pend = {fk: 0, fs: 0, t: hitT});
    const kc = this.det.kick.step(pend.fk, t, dt, lowShare > -12 && kRise);
    const ss = this.det.snare.step(pend.fs, t, dt, bodyShare > -15 && sRise);
    const pt = pend.t; pend.fk = fk; pend.fs = snareIn; pend.t = hitT;
    let hs = this.det.hat.step(pend.fh || 0, t, dt); pend.fh = fh;
    if (ss || t - this.det.snare.last < 0.06) hs = 0;   // a snare's rattle is not a hi-hat
    // A kick candidate waits until KICK_BLOCKS blocks after its loudest one (about 60 ms)
    // and counts only if its low end dies away like a kick's (kickFades). The time it
    // reports is still the hit's own (the server's kick flywheel keeps the flash on the beat).
    if (kc){
      let pk = -Infinity, pi = bi;
      for (let i = bi - 2; i <= bi; i++) if (lowAt(i) > pk){ pk = lowAt(i); pi = i }
      this.kc = {s: kc, t: pt, pk, pi, b0: bi};
    } else if (this.kc && lb > this.kc.pk){ this.kc.pk = lb; this.kc.pi = bi }
    let ks = 0, kT = null;
    const c = this.kc;
    this.kRef = Math.max(-120, (this.kRef == null ? -120 : this.kRef) - 2 * dt);
    if (c && bi - c.pi >= KICK_BLOCKS){
      if (c.pk >= this.kRef - KICK_REL_DB && kickDies(lowAt, c.pi, KICK_BLOCKS, (KICK_BLOCKS - 0.5) * hop / this.sr * 1000)){
        ks = c.s; kT = c.t; this.kRef = Math.max(this.kRef, c.pk) }
      this.kc = null }
    else if (c && bi - c.b0 > 8) this.kc = null;
    o.kick = ks; o.snare = ss; o.hat = hs;
    if (ks) o.kickT = kT;
    if (ss) o.snareT = pt;
    if (hs) o.hatT = pt;
    // harmonic: the sustained part (median of the last 9 frames, ~190 ms, never above now),
    // weighted by how tonal it is; percussive: the median across 1/3-octave bands of their
    // rise since the last frame (a drum lifts every band at once, a new note only a few)
    const [h0, h1] = S.hpss, hw = this.hw, M = this.M, ring = this.ring, slot = (this.rn % M) * hw, tmp = this.tmp;
    for (let k = h0; k <= h1; k++) ring[slot + k - h0] = mag[k];
    this.rn++;
    const have = Math.min(M, this.rn);
    let eh = 0;
    const hm = this.hm; hm.fill(0);
    for (let k = h0; k <= h1; k++){
      for (let j = 0; j < have; j++) tmp[j] = ring[j * hw + k - h0];
      const H = Math.min(median(tmp, have), mag[k]);
      hm[k] = H; eh += H * H;
    }
    const tonal = tonalOf(hm, h0, h1);
    const rise = median(td.slice(), td.length);
    this.pPeak = Math.max(rise, this.pPeak * Math.exp(-dt / 4), 6);
    const pr = loud(totDb) > 0 ? clamp01(rise / this.pPeak) : 0;
    const ehDb = dB(eh), hl = ehDb < SILENT_DB ? 0 : dbRange(this.hst, ehDb, dt, 24, 1.0, -60) * ownShare(ehDb, totDb);
    o.harmonic = follow(o.harmonic, hl * tonal, dt, 0.08, 0.3);
    o.percussive = follow(o.percussive, pr, dt, 0.005, 0.3);
    // voice: looked for in what moves (the harmonic part minus its slow average), so steady
    // chords and pads under a singer don't hide the voice's harmonics
    const lv = leadPart(hm, this.steady, this.lead, S.hpss, 1 - Math.exp(-dt / 1.5));
    const v = voiceOf(this.lead, S, this.vo);
    const fh0 = this.f0h; fh0.push(v.excess > 0.2 ? 1200 * Math.log2(v.f0 / 100) : NaN, t);
    while (fh0.length > 2 && t - fh0[1] > 0.6) fh0.splice(0, 2);
    const moving = pitchMotion(fh0); const vb = dB(bandSum(m2, S.voice[0], S.voice[1])), vl = loud(vb) > 0 ? clamp01((lv - vb + 24) / 18) : 0;
    o.vocal = follow(o.vocal, vocalScore(v.excess, v.formant, moving, o.percussive, vl), dt, 0.06, 0.35);
    // chroma and key
    const ch = chromaOf(hm, S, this.ch); normMax(ch);
    for (let i = 0; i < 12; i++) o.chroma[i] = follow(o.chroma[i], ch[i], dt, 0.12, 0.25);
    const wl = loud(dB(eh));
    const kl = Math.exp(-dt / 30);
    for (let i = 0; i < 12; i++) this.chLong[i] = this.chLong[i] * kl + ch[i] * wl * dt;
    this.chLongW = this.chLongW * kl + wl * dt;
    if (t - this.keyAt > 1){
      this.keyAt = t;
      const k = this.chLongW > 4 ? keyOf(this.chLong) : null;
      if (!k || k.r < 0.5) this.key = null;
      else if (this.key == null || (k.key !== this.key && k.r > this.keyR + 0.05)) { this.key = k.key; this.keyR = k.r }
      else if (k.key === this.key) this.keyR = k.r;
      o.key = this.key;
    }
    o.bright = follow(o.bright, brightness(mag, S), dt, 0.1, 0.25);
    // energy: loudness over ~8 s, on a slow range
    const pw = Math.pow(10, totDb / 10);
    this.energyP = this.energyP ? this.energyP + (pw - this.energyP) * (1 - Math.exp(-dt / 8)) : pw;
    const ed = dB(this.energyP);
    o.energy = ed < SILENT_DB ? 0 : dbRange(this.est, ed, dt, 24, 0.1);
    // sections: novelty between the last 4 s and the 4 s before
    const B = this.blk; B.n++;
    for (let b = 0; b < 8; b++) B.v[b] += o.bands[b];
    for (let i = 0; i < 12; i++) B.v[8 + i] += ch[i] * 0.5;
    B.v[20] += o.bright;
    o.drop = false;
    if (B.t0 == null) B.t0 = t;
    if (t - B.t0 >= 0.5){
      const vec = Array.from(B.v, x => x / B.n); B.v.fill(0); B.n = 0; B.t0 = t;
      this.hist.push(vec); if (this.hist.length > 16) this.hist.shift();
      if (this.hist.length === 16){
        const a = meanVec(this.hist.slice(0, 8)), b = meanVec(this.hist.slice(8));
        const nv = 1 - cosine(a, b);
        const nh = this.nov; const mu = nh.length ? nh.reduce((s, x) => s + x, 0) / nh.length : nv;
        const sd = nh.length ? Math.sqrt(nh.reduce((s, x) => s + (x - mu) * (x - mu), 0) / nh.length) : 0;
        if (nh.length >= 8 && nv > Math.max(0.04, mu + 2.5 * sd) && t - this.lastSection >= 8){ o.section++; this.lastSection = t }
        nh.push(nv); if (nh.length > 60) nh.shift();
      }
    }
    // drops: the bass far under its best for 2 s or more while the music goes on (a
    // breakdown: the whole sound within DROP_LIVE_DB of its best most of that time, not the
    // silence or room hiss between two songs or a band stopping), then back hard with a kick
    const [bb0] = S.bands[0], [, bb1] = S.bands[1];
    const bdb = dB(bandSum(m2, bb0, bb1));
    this.bassS = follow(this.bassS, bdb, dt, 0.3, 0.3);
    this.bassRef = Math.max(this.bassS, this.bassRef - dt * 0.2);
    this.totRef = Math.max(totDb, (this.totRef == null ? -120 : this.totRef) - dt);
    if (this.bassRef > SILENT_DB + 10 && this.bassS < this.bassRef - 12){
      if (this.lowSince == null){ this.lowSince = t; this.lowN = this.lowLive = 0 }
      this.lowEnd = t; this.lowN += dt; if (totDb > this.totRef - DROP_LIVE_DB) this.lowLive += dt }
    else if (this.lowSince != null && t - this.lowEnd > 0.5 && this.lowEnd - this.lowSince < 2) this.lowSince = null;
    if (this.lowSince != null && this.lowEnd - this.lowSince >= 2 && t - this.lowEnd < 10 && ks && bdb > this.bassRef - 6 && t - this.lastDrop > 16
        && this.lowLive >= DROP_LIVE_SHARE * this.lowN){
      o.drop = true; this.lastDrop = t; this.lowSince = null;
    }
    if (this.lowSince != null && t - this.lowEnd >= 10) this.lowSince = null;
    return o;
  }
}
function median(a, n){
  for (let i = 1; i < n; i++){ const x = a[i]; let j = i - 1; while (j >= 0 && a[j] > x){ a[j + 1] = a[j]; j-- } a[j + 1] = x }
  return n & 1 ? a[n >> 1] : 0.5 * (a[(n >> 1) - 1] + a[n >> 1]);
}
/* The moving part of a harmonic spectrum: hm minus 90% of its slow average (`steady`,
   updated here with rate a), into `out`; returns its energy in dB. A held pad
   or organ fades out of it within a second or two; a voice (vibrato, new notes, words)
   stays. */
function leadPart(hm, steady, out, [lo, hi], a){
  out.fill(0); let e = 0;
  for (let k = lo; k <= hi; k++){ const st = steady[k], v = Math.max(0, hm[k] - 0.9 * st); out[k] = v; e += v * v; steady[k] = st + (hm[k] - st) * a }
  return dB(e);
}
/* How much it sounds like a lead voice, 0..1: one clear pitch, formants, a moving pitch,
   loud enough, not drowned by drums. */
function vocalScore(excess, formant, motion, perc, loud){
  return clamp01(1.4 * clamp01((excess - 0.6) / 0.3) * (0.2 + 0.8 * formant) * (0.5 + 0.5 * motion) * (1 - 0.4 * perc) * Math.sqrt(loud));
}
/* 0..1: the pitch moves like a voice (vibrato, glides: a spread of ~10-200 cents over
   0.6 s) rather than sitting still (organs, pads) or jumping about (no single pitch).
   h is [cents, t, cents, t, ...] with NaN for unpitched frames. */
function pitchMotion(h){
  const c = []; for (let i = 0; i < h.length; i += 2) if (h[i] === h[i]) c.push(h[i]);
  if (c.length < 6) return 0;
  // fold octave errors onto the median
  const s = c.slice().sort((a, b) => a - b), md = s[s.length >> 1];
  let m = 0, q = 0, d = 0;
  const y = c.map(x => x - 1200 * Math.round((x - md) / 1200));
  for (const v of y){ m += v; q += v * v }
  m /= c.length; const sd = Math.sqrt(Math.max(0, q / c.length - m * m));
  for (let i = 1; i < y.length; i++) d += Math.abs(y[i] - y[i - 1]);
  if (d / (c.length - 1) > 150) return 0;          // jumping about
  return sd < 8 ? sd / 8 * 0.5 : sd <= 250 ? 1 : Math.max(0, 1 - (sd - 250) / 250);
}
function meanVec(rows){ const v = new Array(rows[0].length).fill(0); for (const r of rows) for (let i = 0; i < v.length; i++) v[i] += r[i] / rows.length; return v }
function cosine(a, b){ let ab = 0, aa = 0, bb = 0; for (let i = 0; i < a.length; i++){ ab += a[i] * b[i]; aa += a[i] * a[i]; bb += b[i] * b[i] } return aa > 0 && bb > 0 ? ab / Math.sqrt(aa * bb) : 1 }

// ----------------------------------------------------------------- songs (offline)
const pause = () => new Promise(r => setTimeout(r, 0));
function pct(arr, p){ const s = Float64Array.from(arr).sort(); return s.length ? s[Math.min(s.length - 1, Math.max(0, Math.round(p * (s.length - 1))))] : 0 }
function movMean(x, half){
  const n = x.length, out = new Float64Array(n); let s = 0, c = 0, lo = 0, hi = -1;
  for (let i = 0; i < n; i++){
    while (hi < Math.min(n - 1, i + half)){ hi++; s += x[hi]; c++ }
    while (lo < i - half){ s -= x[lo]; lo++; c-- }
    out[i] = s / c;
  }
  return out;
}
function movMedian(x, half){
  const n = x.length, out = new Float64Array(n), w = new Float64Array(2 * half + 1);
  for (let i = 0; i < n; i++){ let c = 0; for (let j = Math.max(0, i - half); j <= Math.min(n - 1, i + half); j++) w[c++] = x[j]; out[i] = median(w, c) }
  return out;
}
/* Forward envelope over a whole track: instant attack, release time constant rel (s). */
function release(x, rel){ const k = Math.exp(-1 / (FPS * rel)); let e = 0; for (let i = 0; i < x.length; i++){ e = Math.max(x[i], e * k); x[i] = e } return x }

/* Peaks of an onset function f (one value per frame): local maxima over +-w frames above a
   moving median (+-1 s) + delta, delta = d * (98th percentile), at least `gap` s apart.
   Returns [[frame + sub-frame offset, strength 0..1], ...]. */
function pickPeaks(f, o){
  o = Object.assign({w: 3, d: 0.25, gap: 0.1, floor: 0.05}, o);
  const n = f.length, med = movMedian(subsample(f), 25), top = Math.max(o.floor, pct(f, 0.98));
  const out = []; let last = -1e9;
  for (let i = 1; i < n - 1; i++){
    const x = f[i]; if (x < o.floor) continue;
    let ok = true; for (let j = Math.max(0, i - o.w); j <= Math.min(n - 1, i + o.w); j++) if (f[j] > x || (f[j] === x && j < i)){ ok = false; break }
    if (!ok) continue;
    if (x < med[Math.min(med.length - 1, i >> 1)] * 1.5 + o.d * top) continue;
    if ((i - last) / FPS < o.gap) continue;
    if (o.gate && !o.gate(i)) continue;
    const a = f[i - 1], c = f[i + 1], den = a - 2 * x + c;
    const sub = den < 0 ? Math.max(-0.5, Math.min(0.5, 0.5 * (a - c) / den)) : 0;
    out.push([i + sub, Math.min(1, x / top)]); last = i;
  }
  return out;
}
function subsample(f){ const o = new Float64Array(Math.ceil(f.length / 2)); for (let i = 0; i < o.length; i++) o[i] = f[2 * i]; return o }

/* Tempo (frames per beat) from an onset envelope: its autocorrelation over 40-240 BPM,
   weighted by a log-Gaussian prior around `mid` BPM (sd 1 octave); parabolic refinement. */
function tempoOf(o, mid = 120){
  const n = o.length, lo = Math.floor(FPS * 60 / 240), hi = Math.min(n - 2, Math.ceil(FPS * 60 / 40));
  if (hi <= lo + 2) return null;
  const ac = new Float64Array(hi + 2);
  for (let L = lo - 1; L <= hi + 1; L++){ let s = 0; for (let i = L; i < n; i++) s += o[i] * o[i - L]; ac[L] = s / (n - L) }
  const w = L => Math.exp(-0.5 * Math.pow(Math.log2(FPS * 60 / L / mid), 2));
  // a harmonic-enhanced ACF: a beat's lag also lines up at twice the lag
  const sc = L => (ac[L] + (2 * L <= hi + 1 ? 0.5 * ac[2 * L] : 0)) * w(L);
  let best = lo, bs = -Infinity;
  for (let L = lo; L <= hi; L++){ const s = sc(L); if (s > bs){ bs = s; best = L } }
  const a = ac[best - 1], b = ac[best], c = ac[best + 1], den = a - 2 * b + c;
  const d = den < 0 ? Math.max(-0.5, Math.min(0.5, 0.5 * (a - c) / den)) : 0;
  return best + d;
}
/* Beat times (frames) by dynamic programming (Ellis 2007): the beat sequence that best sums
   onset strength while keeping inter-beat intervals close to `period` (penalty
   tight * log(interval / period)^2). */
function beatDP(o, period, tight = 100){
  const n = o.length, cum = new Float64Array(n), back = new Int32Array(n).fill(-1);
  const lo = Math.round(period / 2), hi = Math.round(period * 2);
  for (let i = 0; i < n; i++){
    let best = -Infinity, arg = -1;
    for (let tau = i - hi; tau <= i - lo; tau++){
      if (tau < 0) continue;
      const r = Math.log((i - tau) / period), v = cum[tau] - tight * r * r;
      if (v > best){ best = v; arg = tau }
    }
    if (arg >= 0 && best > 0){ cum[i] = o[i] + best; back[i] = arg } else cum[i] = o[i];
  }
  let end = n - 1, be = -Infinity;
  for (let i = Math.max(0, n - Math.round(period * 1.5)); i < n; i++) if (cum[i] > be){ be = cum[i]; end = i }
  const beats = []; for (let i = end; i >= 0; i = back[i]) beats.push(i);
  return beats.reverse();
}

/* Analyse a whole song. x: mono samples (Float32Array), sr: their rate (32 kHz is ideal:
   room for the air band, light to compute). opt: {name, onProgress(fraction 0..1)}.
   Resolves to the song map of POST /api/song. */
async function analyseSong(x, sr, opt){
  opt = opt || {};
  const prog = typeof opt.onProgress === 'function' ? opt.onProgress : () => {};
  const n = nextPow2(Math.round(sr * 0.064)), S = setup(sr, n), F = new RealFFT(n), B = S.bins;
  const duration = x.length / sr, nf = Math.max(1, Math.round(duration * FPS)), hop = sr / FPS;
  const mag = new Float64Array(B), lm = new Float64Array(B), lp = new Float64Array(B);
  const bandsDb = new Float64Array(nf * 8), totDb = new Float64Array(nf), bright = new Float64Array(nf);
  const lowP = new Float64Array(nf), bodyP = new Float64Array(nf), noiseP = new Float64Array(nf), lowB = new Float64Array(nf), LE = new LowEnv(sr);
  const fK = new Float64Array(nf), fSn = new Float64Array(nf), lowSh = new Float64Array(nf), bodySh = new Float64Array(nf), rise = {}, fHat = new Float64Array(nf), fOn = new Float64Array(nf);
  const tonalA = new Float64Array(nf), riseA = new Float64Array(nf), eH = new Float64Array(nf), eP = new Float64Array(nf), vEx = new Float64Array(nf), vF0 = new Float64Array(nf), vFm = new Float64Array(nf), vDb = new Float64Array(nf);
  const chroma = new Float64Array(nf * 12);
  const [h0, h1] = S.hpss, hw = h1 - h0 + 1, M = 9, R = (M >> 1), ring = new Float64Array(M * hw), fr = new Float64Array(M * B);
  const tmp = new Float64Array(M + 9), hm = new Float64Array(B), steady = new Float64Array(B), lead = new Float64Array(B), m2 = S.m2, vo = {}, ch = new Float64Array(12);
  const centre = c => {                                      // HPSS etc. for frame c (frames c-R..c+R are in the ring)
    const s0 = Math.max(0, c - R), s1 = Math.min(nf - 1, c + R), base = (c % M) * B;
    let eh = 0, ep = 0; hm.fill(0);
    for (let k = h0; k <= h1; k++){
      let q = 0; for (let j = s0; j <= s1; j++) tmp[q++] = ring[(j % M) * hw + k - h0];
      const H = median(tmp, q);
      q = 0; for (let j = Math.max(h0, k - 4); j <= Math.min(h1, k + 4); j++) tmp[q++] = fr[base + j];
      const P = median(tmp, q), mk = fr[base + k], h2 = H * H, p2 = P * P, w = h2 + p2 > 0 ? h2 / (h2 + p2) : 0.5;
      eh += mk * mk * w; ep += mk * mk * (1 - w); hm[k] = mk * w;
    }
    eH[c] = dB(eh); eP[c] = dB(ep); tonalA[c] = tonalOf(hm, h0, h1);
    vDb[c] = leadPart(hm, steady, lead, S.hpss, 1 - Math.exp(-1 / FPS / 1.5));
    voiceOf(lead, S, vo); vEx[c] = vo.excess; vF0[c] = vo.f0; vFm[c] = vo.formant;
    chromaOf(hm, S, ch); for (let i = 0; i < 12; i++) chroma[c * 12 + i] = ch[i];
  };
  const flux = ([lo, hi], first) => { if (first || lo > hi) return 0; let f = 0; for (let k = lo; k <= hi; k++){ const d = lm[k] - lp[k]; if (d > 0) f += d } return f / (hi - lo + 1) };
  let t0 = Date.now(), ref = 0;
  for (let i = 0; i < nf; i++){
    F.mag(x, mag, Math.round(i * hop) - (n >> 1));
    let mx = 0; for (let k = 1; k < B; k++) if (mag[k] > mx) mx = mag[k];
    ref = Math.max(mx, ref * Math.exp(-1 / FPS / 3), 0.01);
    const lk = LOGK / ref;
    for (let k = 0; k < B; k++){ m2[k] = mag[k] * mag[k]; lm[k] = Math.log(1 + lk * mag[k]) }
    for (let b = 0; b < 8; b++){ const [lo, hi] = S.bands[b]; bandsDb[i * 8 + b] = lo <= hi ? dB(bandSum(m2, lo, hi)) : -120 }
    totDb[i] = dB(bandSum(m2, 1, B - 1));
    lowSh[i] = dB(bandSum(m2, S.kickLow[0], S.kickLow[1])) - totDb[i]; bodySh[i] = dB(bandSum(m2, S.body[0], S.body[1])) - totDb[i];
    bright[i] = brightness(mag, S);
    lowP[i] = bandSum(m2, S.kick[0], S.kick[1]); bodyP[i] = bandSum(m2, S.body[0], S.body[1]); noiseP[i] = bandSum(m2, S.noise[0], S.noise[1]);
    lowB[i] = LE.block(x, Math.min(x.length, Math.round(i * hop)), Math.min(x.length, Math.round((i + 1) * hop)));
    fK[i] = flux(S.kick, i === 0); fSn[i] = snareRise(m2, S, rise); riseA[i] = median(rise.td.slice(), rise.td.length); fHat[i] = flux(S.hat, i === 0); fOn[i] = flux(S.onset, i === 0);
    lp.set(lm);
    for (let k = h0; k <= h1; k++) ring[(i % M) * hw + k - h0] = mag[k];
    fr.set(mag, (i % M) * B);
    if (i >= R) centre(i - R);
    if (Date.now() - t0 > 40){ prog(0.85 * i / nf); await pause(); t0 = Date.now() }
  }
  for (let c = Math.max(0, nf - R); c < nf; c++) centre(c);
  prog(0.86); await pause();

  // --- per-song normalisation
  const loudHi = pct(totDb, 0.99), loudSpan = 36;
  const loud = d => d < SILENT_DB ? 0 : clamp01((d - (loudHi - loudSpan)) / loudSpan);
  const bands = [];
  const bandV = new Float64Array(nf * 8);
  for (let b = 0; b < 8; b++){
    const col = new Float64Array(nf); for (let i = 0; i < nf; i++) col[i] = bandsDb[i * 8 + b];
    const hi = pct(col, 0.99), lo = Math.max(pct(col, 0.1), hi - 36), span = Math.max(24, hi - lo);
    const v = new Float64Array(nf); for (let i = 0; i < nf; i++) v[i] = col[i] < SILENT_DB ? 0 : clamp01((col[i] - (hi - span)) / span);
    release(v, 0.15);
    for (let i = 0; i < nf; i++) bandV[i * 8 + b] = v[i];
  }
  for (let i = 0; i < nf; i++){ const r = new Array(8); for (let b = 0; b < 8; b++) r[b] = r3(bandV[i * 8 + b]); bands.push(r) }
  const harmonic = new Float64Array(nf), percussive = new Float64Array(nf);
  const rTop = Math.max(6, pct(riseA, 0.98));
  // harmonic: the sustained part's own level over the song (auto-ranged like a band) x its
  // share of the whole sound (ownShare) x how tonal it is, as live
  const ehHi = Math.max(-60, pct(eH, 0.99)), ehSpan = Math.max(24, ehHi - Math.max(pct(eH, 0.1), ehHi - 36));
  for (let i = 0; i < nf; i++){
    harmonic[i] = eH[i] < SILENT_DB ? 0 : clamp01((eH[i] - (ehHi - ehSpan)) / ehSpan) * ownShare(eH[i], totDb[i]) * tonalA[i];
    percussive[i] = loud(totDb[i]) > 0 ? clamp01(riseA[i] / rTop) : 0 }
  const hS = movMean(harmonic, 3); release(percussive, 0.3);
  // vocal: voice measures, pitch motion over +-0.3 s, gated by drums
  const vocal = new Float64Array(nf), hh = [];
  for (let i = 0; i < nf; i++){
    hh.length = 0;
    for (let j = Math.max(0, i - 15); j <= Math.min(nf - 1, i + 15); j++) hh.push(vEx[j] > 0.2 ? 1200 * Math.log2(vF0[j] / 100) : NaN, j / FPS);
    const pe = Math.pow(10, eP[i] / 10), he = Math.pow(10, eH[i] / 10), pr = pe + he > 0 ? pe / (pe + he) : 0;
    vocal[i] = vocalScore(vEx[i], vFm[i], pitchMotion(hh), pr, loud(vDb[i]));
  }
  const vocalS = movMean(movMedian(vocal, 3), 3);
  const brightS = movMean(bright, 4);
  // energy: loudness over ~8 s (centred), the song's loudest stretch = 1, 24 dB below = 0
  const pw = new Float64Array(nf); for (let i = 0; i < nf; i++) pw[i] = Math.pow(10, totDb[i] / 10);
  const pwm = movMean(pw, 4 * FPS), eDb = new Float64Array(nf); for (let i = 0; i < nf; i++) eDb[i] = dB(pwm[i]);
  const eHi = pct(eDb, 1), energy = new Float64Array(nf);
  for (let i = 0; i < nf; i++) energy[i] = eDb[i] < SILENT_DB ? 0 : clamp01((eDb[i] - (eHi - 24)) / 24);
  // chroma: max-normalised per frame, smoothed over +-60 ms
  const chromaOut = [];
  for (let k = 0; k < 12; k++){ const col = new Float64Array(nf); for (let i = 0; i < nf; i++) col[i] = chroma[i * 12 + k];
    const s = movMean(col, 3); for (let i = 0; i < nf; i++) chroma[i * 12 + k] = s[i] }
  for (let i = 0; i < nf; i++){ const r = Array.from(chroma.subarray(i * 12, i * 12 + 12)); normMax(r); chromaOut.push(r.map(r2)) }
  prog(0.9); await pause();

  // --- hits
  // (as realtime: a kick needs the low end to be a real part of the sound, a snare its body,
  // looked at one frame on, past the edge splatter of the hit's first frame)
  const after = (a, i) => a[Math.min(nf - 1, Math.round(i) + 1)];
  // (and, as realtime, what rose must be the drum's: the low end on a kick, the rattle as
  // well as the body on a snare; and a kick's low end must die away, kickFade)
  const at = (a, i) => a[Math.min(nf - 1, Math.max(0, i))];
  const lowAt = i => at(lowB, i);
  const kickGate = i => {
    if (!(after(lowSh, i) > -12) || !riseOK(at(lowP, i + 1), at(lowP, i - 1), at(bodyP, i + 1), at(bodyP, i - 1))) return false;
    let pk = i - 1; for (let j = i; j <= i + 1; j++) if (lowAt(j) > lowAt(pk)) pk = j;
    return kickDies(lowAt, pk, 5, 4.5 * 1000 / FPS);
  };
  const kickPk = i => { let pk = Math.round(i) - 1; for (let j = pk + 1; j <= Math.round(i) + 1; j++) if (lowAt(j) > lowAt(pk)) pk = j; return lowAt(pk) };
  const kick0 = pickPeaks(fK, {floor: 0.2, gap: 0.12, gate: kickGate}), kickL = kick0.map(p => kickPk(p[0]));
  const kickP = kick0.filter((p, j) => { let ref = -120;
    for (let q = 0; q < kick0.length; q++) if (Math.abs(kick0[q][0] - p[0]) <= 2 * FPS) ref = Math.max(ref, kickL[q]);
    return kickL[j] >= ref - KICK_REL_DB });
  const snP = pickPeaks(fSn, {floor: 4, gap: 0.12, gate: i => after(bodySh, i) > -15 && snareOK(at(noiseP, i + 1), at(noiseP, i - 1), at(bodyP, i + 1), at(bodyP, i - 1), SNARE_NB_SONG_DB)});
  const hatP0 = pickPeaks(fHat, {floor: 0.1, gap: 0.06});
  const snT = snP.map(p => p[0]);
  const hatP = hatP0.filter(p => !snT.some(q => Math.abs(q - p[0]) <= 3));
  const T = f => Math.max(0, r3(f / FPS + HIT_SHIFT));
  const hits = {kick: kickP.map(p => [T(p[0]), r3(p[1])]), snare: snP.map(p => [T(p[0]), r3(p[1])]), hat: hatP.map(p => [T(p[0]), r3(p[1])])};

  // --- beats
  const on = new Float64Array(nf), om = movMean(fOn, 25);
  for (let i = 0; i < nf; i++) on[i] = Math.max(0, fOn[i] - om[i]);
  let sd = 0; for (let i = 0; i < nf; i++) sd += on[i] * on[i]; sd = Math.sqrt(sd / nf) || 1;
  for (let i = 0; i < nf; i++) on[i] /= sd;
  const period = tempoOf(on);
  let beats = [], bpm = null;
  if (period){
    let bf = beatDP(on, period);
    // drop beats in silence at the ends
    const act = movMean(on, Math.round(period));
    const strong = 0.15 * pct(act, 0.95);
    while (bf.length && act[bf[0]] < strong) bf.shift();
    while (bf.length && act[bf[bf.length - 1]] < strong) bf.pop();
    beats = bf.map(b => {
      const a = on[b - 1] || 0, x0 = on[b], c = on[b + 1] || 0, den = a - 2 * x0 + c;
      const sub = den < 0 ? Math.max(-0.5, Math.min(0.5, 0.5 * (a - c) / den)) : 0;
      return (b + sub) / FPS;
    });
    bpm = tempoFromBeats(beats) || FPS * 60 / period;
  }
  // half time (halfTimeParity): keep the beats that carry the drums
  if (bpm && bpm >= 100 && beats.length >= 8){
    const drumT = hits.kick.concat(hits.snare).map(h => h[0]).sort((a, b) => a - b), hatT = hits.hat.map(h => h[0]);
    const q = halfTimeParity(beats, drumT, hatT);
    if (q >= 0){ beats = beats.filter((_, j) => (j & 1) === q); bpm = tempoFromBeats(beats) || bpm / 2 }
  }
  // downbeats: the bar phase (of 4) with the most kick and bass on its beats
  let downbeats = [];
  if (beats.length >= 8){
    const score = [0, 0, 0, 0];
    let ki = 0;
    beats.forEach((b, j) => {
      const f = Math.min(nf - 1, Math.max(0, Math.round(b * FPS)));
      let s = 0.5 * (bandV[f * 8] + bandV[f * 8 + 1]);
      while (ki < hits.kick.length && hits.kick[ki][0] < b - 0.07) ki++;
      if (ki < hits.kick.length && Math.abs(hits.kick[ki][0] - b) <= 0.07) s += hits.kick[ki][1];
      score[j % 4] += s;
    });
    const ph = score.indexOf(Math.max(...score));
    downbeats = beats.filter((_, j) => j % 4 === ph);
  }
  prog(0.95); await pause();

  // --- sections (Foote novelty on 0.5 s blocks), drops, key
  const sections = sectionsOf(nf, bandV, chroma, energy);
  const drops = bassDrops(nf, bandsDb, hits.kick, totDb);
  const bassAt = (a, b) => { let s = 0, c = 0; for (let i = Math.max(0, a); i < Math.min(nf, b); i++){ s += 0.5 * (bandV[i * 8] + bandV[i * 8 + 1]); c++ } return c ? s / c : 0 };
  const enAt = (a, b) => { let s = 0, c = 0; for (let i = Math.max(0, a); i < Math.min(nf, b); i++){ s += energy[i]; c++ } return c ? s / c : 0 };
  for (let j = 1; j < sections.length; j++){
    const f = Math.round(sections[j].start * FPS), w = 6 * FPS;
    const e0 = enAt(f - w, f - FPS), e1 = enAt(f + FPS, f + w), b0 = bassAt(f - w, f - FPS), b1 = bassAt(f + FPS, f + w);
    if (e1 - e0 > 0.12 && b1 - b0 > 0.25 && e0 < 0.8){
      // on the strongest kick near the boundary, else on the nearest downbeat
      let at = sections[j].start, bk = 0;
      for (const [t, s] of hits.kick) if (Math.abs(t - sections[j].start) <= 1.0 && s > bk * 1.2 + 0.05 && (bk === 0 || t < at + 0.6)){ if (bk === 0 || s > bk){ bk = s; at = t } }
      if (!bk && downbeats.length){ const nd = downbeats.reduce((a, b) => Math.abs(b - at) < Math.abs(a - at) ? b : a); if (Math.abs(nd - at) < 1) at = nd }
      if (!drops.some(d => Math.abs(d - at) < 2)) drops.push(r3(at));
    }
  }
  drops.sort((a, b) => a - b);
  for (const d of drops) if (!sections.some(s => Math.abs(s.start - d) < 2)) sections.push({start: d, energy: 0});   // a drop starts a section
  sections.sort((a, b) => a.start - b.start);
  sections.forEach((s, j) => { s.energy = mean(energy, Math.round(s.start * FPS), j + 1 < sections.length ? Math.round(sections[j + 1].start * FPS) : nf) });
  const tot = new Float64Array(12);
  for (let i = 0; i < nf; i++){ const w = harmonic[i]; for (let k = 0; k < 12; k++) tot[k] += chroma[i * 12 + k] * w }
  const k = keyOf(tot);
  prog(1);
  return {name: String(opt.name || 'Song').slice(0, 120), duration: r3(duration), fps: FPS,
          frames: {bands, vocal: Array.from(vocalS, r3), harmonic: Array.from(hS, r3), percussive: Array.from(percussive, r3),
                   bright: Array.from(brightS, r3), energy: Array.from(energy, r3), chroma: chromaOut},
          beats: beats.map(r3), downbeats: downbeats.map(r3), bpm: bpm ? Math.round(bpm * 10) / 10 : null, hits,
          sections: sections.map(s => ({start: r3(s.start), energy: r3(s.energy)})), drops,
          key: k && k.r > 0.4 ? k.key : null};
}
/* A drop needs music playing through the low stretch before it: the whole sound within
   DROP_LIVE_DB of its best (sinking 1 dB a second) for at least DROP_LIVE_SHARE of it. */
const DROP_LIVE_DB = 20, DROP_LIVE_SHARE = 0.6;
/* Drops the way the Listener finds them live: the bass (20-150 Hz, smoothed over 0.3 s) at
   least 12 dB under its recent best for 2 s or more while the music goes on (DROP_LIVE_DB:
   not a silent bar), then a kick that brings it back to within 6 dB of that best.
   bandsDb: 8 band levels (dB) per frame; totDb: the whole sound's level (dB) per frame;
   kicks: [[t, strength]...]. Works anywhere in the song, also near its ends, where the
   section novelty can't look. */
function bassDrops(nf, bandsDb, kicks, totDb){
  const out = [], a = 1 - Math.exp(-1 / FPS / 0.4), raw = new Float64Array(nf);
  for (let i = 0; i < nf; i++) raw[i] = Math.pow(10, bandsDb[i * 8] / 10) + Math.pow(10, bandsDb[i * 8 + 1] / 10);
  let pw = raw[0], ref = -120, tRef = -120, lowSince = null, lowEnd = -1e9, last = -1e9, kj = 0, lowN = 0, lowLive = 0;
  for (let i = 0; i < nf; i++){
    const t = i / FPS;
    pw += (raw[i] - pw) * a;                     // the power, smoothed (a level in dB would follow the gaps between kicks)
    const bs = dB(pw);
    ref = Math.max(bs, ref - 0.2 / FPS);
    tRef = Math.max(totDb[i], tRef - 1 / FPS);
    if (ref > SILENT_DB + 10 && bs < ref - 12){
      if (lowSince == null){ lowSince = t; lowN = lowLive = 0 }
      lowEnd = t; lowN++; if (totDb[i] > tRef - DROP_LIVE_DB) lowLive++ }
    else if (lowSince != null && t - lowEnd > 0.5 && lowEnd - lowSince < 2) lowSince = null;
    if (lowSince != null && t - lowEnd >= 10) lowSince = null;
    while (kj < kicks.length && kicks[kj][0] < t - 0.5 / FPS) kj++;
    if (kj < kicks.length && kicks[kj][0] <= t + 0.5 / FPS && lowSince != null && lowEnd - lowSince >= 2 && t - last > 16
        && lowLive >= DROP_LIVE_SHARE * lowN){
      let back = 0; for (let j = i; j < Math.min(nf, i + 4); j++) back = Math.max(back, raw[j]);
      if (dB(back) > ref - 6){ out.push(r3(kicks[kj][0])); last = t; lowSince = null }
    }
  }
  return out;
}
/* Half time? Onsets alone can't tell a 75 BPM groove (kick and snare on the quarters, hats
   on the eighths) from 150 BPM: the eighths are the densest pulse. Where the drums land
   can: when the kicks and snares fall on every other beat of the grid (at least 70% of
   those, at most 20% of the others) and the beats between have mostly hi-hats, the song's
   beat is the slower one. beats: grid beat times (s); drums: kick and snare times; hats:
   hi-hat times (sorted). Returns the parity (0/1, of the index in beats) of the beats that
   carry the drums, or -1 (not half time, or too few beats to tell). */
function halfTimeParity(beats, drums, hats, tol = 0.06){
  const occ = [0, 0], hh = [0, 0], n = [0, 0];
  const near = (list, t) => { const v = nearest(list, t); return v != null && Math.abs(v - t) <= tol };
  beats.forEach((b, j) => { const q = j & 1; n[q]++; if (near(drums, b)) occ[q]++; else if (near(hats, b)) hh[q]++ });
  if (n[0] < 4 || n[1] < 4) return -1;
  for (const q of [0, 1]){ const o = 1 - q;
    if (occ[q] >= 0.7 * n[q] && occ[o] <= 0.2 * n[o] && hh[o] >= 0.5 * n[o]) return q }
  return -1;
}
/* An onset is centred in the analysis window when its frame's flux peaks: the hit itself is
   a little earlier (measured on synthetic kicks, hats and clicks). */
const HIT_SHIFT = 0.005;
/* BPM from beat times: a least-squares line through them (beat number -> time) when the
   tempo is steady, else the median of 8-beat spans. */
function tempoFromBeats(b){
  const n = b.length; if (n < 4) return null;
  let sx = 0, sy = 0, sxx = 0, sxy = 0;
  for (let i = 0; i < n; i++){ sx += i; sy += b[i]; sxx += i * i; sxy += i * b[i] }
  const slope = (n * sxy - sx * sy) / (n * sxx - sx * sx), a = (sy - slope * sx) / n;
  let e = 0; for (let i = 0; i < n; i++){ const r = b[i] - (a + slope * i); e += r * r }
  if (Math.sqrt(e / n) < 0.04) return 60 / slope;
  const sp = []; for (let i = 0; i + 8 < n; i++) sp.push((b[i + 8] - b[i]) / 8);
  if (!sp.length) return 60 / slope;
  sp.sort((p, q) => p - q); return 60 / sp[sp.length >> 1];
}
/* Section starts: features per 0.5 s block (bands, chroma, energy), z-scored; a
   self-similarity matrix; novelty from a Gaussian-tapered checkerboard kernel 2 x 6 s
   along its diagonal; peaks above mean + 0.5 sd, at least 8 s apart and from the ends. */
function sectionsOf(nf, bandV, chroma, energy){
  const bl = FPS / 2, nb = Math.floor(nf / bl), D = 8 + 12 + 1;
  if (nb < 32) return [{start: 0, energy: mean(energy, 0, nf)}];
  const V = new Float64Array(nb * D);
  for (let j = 0; j < nb; j++){
    for (let i = j * bl; i < (j + 1) * bl; i++){
      for (let b = 0; b < 8; b++) V[j * D + b] += bandV[i * 8 + b] / bl;
      let m = 0; for (let k = 0; k < 12; k++) m = Math.max(m, chroma[i * 12 + k]);
      for (let k = 0; k < 12; k++) V[j * D + 8 + k] += (m > 0 ? chroma[i * 12 + k] / m : 0) / bl;
      V[j * D + 20] += energy[i] / bl;
    }
  }
  for (let d = 0; d < D; d++){
    let mu = 0, s = 0; for (let j = 0; j < nb; j++) mu += V[j * D + d]; mu /= nb;
    for (let j = 0; j < nb; j++) s += (V[j * D + d] - mu) ** 2; s = Math.sqrt(s / nb) || 1;
    const w = d >= 8 && d < 20 ? 0.6 : d === 20 ? 2 : 1;            // chroma counts a little less, loudness more
    for (let j = 0; j < nb; j++) V[j * D + d] = (V[j * D + d] - mu) / s * w;
  }
  const dist = (a, b) => { let s = 0; for (let d = 0; d < D; d++){ const x = V[a * D + d] - V[b * D + d]; s += x * x } return s };
  let md = 0, c = 0; for (let j = 1; j < nb; j++){ md += dist(j, j - 1); c++ } md = Math.max(1e-6, md / c * 4);
  const L = 12, nov = new Float64Array(nb);
  for (let i = L; i < nb - L; i++){
    let s = 0;
    for (let a = -L; a < L; a++) for (let b = -L; b < L; b++){
      const g = Math.exp(-((a + 0.5) ** 2 + (b + 0.5) ** 2) / (2 * (L / 2) ** 2));
      const sign = (a < 0) === (b < 0) ? 1 : -1;
      s += sign * g * Math.exp(-dist(i + a, i + b) / md);
    }
    nov[i] = Math.max(0, s);
  }
  let mu = 0, sd = 0; for (let i = 0; i < nb; i++) mu += nov[i]; mu /= nb;
  for (let i = 0; i < nb; i++) sd += (nov[i] - mu) ** 2; sd = Math.sqrt(sd / nb);
  const minGap = 16, peaks = [];
  for (let i = minGap; i < nb - minGap; i++){
    if (nov[i] <= mu + 0.5 * sd || nov[i] <= 0) continue;
    let ok = true; for (let j = Math.max(0, i - minGap); j <= Math.min(nb - 1, i + minGap); j++) if (nov[j] > nov[i] || (nov[j] === nov[i] && j < i)){ ok = false; break }
    if (ok) peaks.push(i);
  }
  const starts = [0, ...peaks.map(p => p * bl)];
  return starts.map((s, j) => ({start: s / FPS, energy: mean(energy, s, j + 1 < starts.length ? starts[j + 1] : nf)}));
}
function mean(a, lo, hi){ let s = 0, c = 0; for (let i = lo; i < hi; i++){ s += a[i]; c++ } return c ? s / c : 0 }

/* Mono samples at `rate` from an encoded file (ArrayBuffer), in the browser: the
   OfflineAudioContext decodes and resamples; channels are averaged. */
async function decodeMono(buf, rate = 32000){
  const OAC = G.OfflineAudioContext || G.webkitOfflineAudioContext;
  if (!OAC) throw new Error('This browser can’t open sound files.');
  const ctx = new OAC(1, 1, rate);
  const ab = await new Promise((ok, no) => { const p = ctx.decodeAudioData(buf, ok, no); if (p && p.then) p.then(ok, no) });
  const n = ab.length, out = new Float32Array(n), ch = ab.numberOfChannels;
  for (let c = 0; c < ch; c++){ const d = ab.getChannelData(c); for (let i = 0; i < n; i++) out[i] += d[i] / ch }
  return {x: out, sr: ab.sampleRate};
}

/* Song-map lookups for the page (the playing song's beat for the tap-along check). */
function nearest(list, t){ let lo = 0, hi = list.length - 1; if (hi < 0) return null;
  while (lo < hi){ const m = (lo + hi) >> 1; if (list[m] < t) lo = m + 1; else hi = m }
  const a = list[lo], b = lo > 0 ? list[lo - 1] : a; return Math.abs(a - t) < Math.abs(b - t) ? a : b }

/* Tap-along: given tap times and the times the beats really happened (same clock), how much
   later the taps came, in ms (median, robust to a missed tap), or null when the taps don't
   line up with the beats (fewer than 6 taps within a third of a beat). */
function tapOffset(taps, beats){
  if (!beats || beats.length < 2) return null;
  const d = [];
  for (const t of taps){ const b = nearest(beats, t); if (b == null) continue;
    const per = beats.length > 1 ? Math.abs(beats[Math.min(beats.length - 1, beats.indexOf(b) + 1)] - b) || Math.abs(b - beats[Math.max(0, beats.indexOf(b) - 1)]) : 0.5;
    if (Math.abs(t - b) <= per / 3) d.push(t - b) }
  if (d.length < 6) return null;
  d.sort((a, b) => a - b); return Math.round(d[d.length >> 1] * 1000);
}

const API = {BANDS, BAND_NAMES, KEY_NAMES, FPS, SILENT_DB, HIT_SHIFT, fft, RealFFT, setup, voiceOf, chromaOf, keyOf, brightness,
             Listener, Onsets, pitchMotion, analyseSong, tempoOf, beatDP, tempoFromBeats, pickPeaks, sectionsOf, decodeMono,
             tapOffset, nearest, median, LowEnv, kickFade, peakShare, flatness, halfTimeParity};
if (typeof module === 'object' && module.exports) module.exports = API;
else if (typeof registerProcessor !== 'function') G.Music = API;

/* The AudioWorklet tap: hands the page each 1024 new samples with the audio clock time of
   the last one. Loaded with audioWorklet.addModule('/static/music.js'). */
if (typeof registerProcessor === 'function' && typeof AudioWorkletProcessor === 'function'){
  class LightsTap extends AudioWorkletProcessor {
    constructor(){ super(); this.buf = new Float32Array(1024); this.n = 0 }
    process(inputs){
      const ch = inputs[0], a = ch && ch[0];
      if (a){
        const b = ch.length > 1 ? ch[1] : null;
        for (let i = 0; i < a.length; i++){
          this.buf[this.n++] = b ? 0.5 * (a[i] + b[i]) : a[i];
          if (this.n === this.buf.length){
            // eslint-disable-next-line no-undef
            const t = currentTime + (i + 1) / sampleRate;
            this.port.postMessage({x: this.buf, t}, [this.buf.buffer]);
            this.buf = new Float32Array(1024); this.n = 0;
          }
        }
      }
      return true;
    }
  }
  registerProcessor('lights-tap', LightsTap);
}
})(typeof globalThis !== 'undefined' ? globalThis : this);
