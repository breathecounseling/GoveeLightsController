/* Synthetic test signals for the music analysis (tests/test_music_analysis.py and the
   Playwright listen/song test): pure tones, kick-like decaying 55 Hz sine bursts, high-passed
   white-noise hats, snares, a formant vowel-like harmonic stack with vibrato ("vocal"), a
   sustained detuned saw pad ("strings"), drum loops, and a WAV writer. */
'use strict';

function rng(seed){ let s = seed >>> 0 || 1; return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296 } }
const buf = (sr, secs) => new Float32Array(Math.round(sr * secs));

function tone(x, sr, f, amp, t0 = 0, t1 = x.length / sr){
  for (let i = Math.round(t0 * sr); i < Math.min(x.length, Math.round(t1 * sr)); i++) x[i] += amp * Math.sin(2 * Math.PI * f * i / sr);
  return x;
}
function kick(x, sr, t0, amp = 0.6){
  const i0 = Math.round(t0 * sr), n = Math.round(0.9 * sr);
  for (let i = 0; i < n && i0 + i < x.length; i++){ const t = i / sr;
    x[i0 + i] += amp * Math.min(1, t / 0.002) * Math.exp(-t / 0.12) * Math.sin(2 * Math.PI * 55 * t) }
  return x;
}
/* A kick with a long boom (an 808, a big room): the beater's click sweeps down to 50 Hz and
   the boom dies away with time constant tau (s) (a tight kick: ~0.1 s). */
function boom(x, sr, t0, amp = 0.6, tau = 0.25){
  const i0 = Math.round(t0 * sr), n = Math.round(Math.min(2, 6 * tau) * sr);
  let ph = 0;
  for (let i = 0; i < n && i0 + i < x.length; i++){ const t = i / sr;
    ph += 2 * Math.PI * (50 + 70 * Math.exp(-t / 0.03)) / sr;
    x[i0 + i] += amp * Math.min(1, t / 0.002) * Math.exp(-t / tau) * Math.sin(ph) }
  return x;
}
/* white noise, differentiated twice (a steep high-pass, like a real hi-hat) */
function hat(x, sr, t0, amp = 0.25, seed = 7){
  const r = rng(seed + Math.round(t0 * 1000)), i0 = Math.round(t0 * sr), n = Math.round(0.08 * sr);
  let p1 = 0, p2 = 0;
  for (let i = 0; i < n && i0 + i < x.length; i++){ const t = i / sr, w = r() * 2 - 1, d1 = w - p1, d2 = d1 - p2; p1 = w; p2 = d1;
    x[i0 + i] += amp * 0.5 * d2 * Math.min(1, t / 0.0005) * Math.exp(-t / 0.025) }
  return x;
}
function snare(x, sr, t0, amp = 0.4, seed = 3){
  const r = rng(seed + Math.round(t0 * 1000)), i0 = Math.round(t0 * sr), n = Math.round(0.25 * sr);
  let p = 0;
  for (let i = 0; i < n && i0 + i < x.length; i++){ const t = i / sr, w = r() * 2 - 1, d = w - p; p = w;
    x[i0 + i] += amp * Math.min(1, t / 0.001) * (0.6 * Math.exp(-t / 0.06) * Math.sin(2 * Math.PI * 190 * t) + 0.6 * Math.exp(-t / 0.09) * d) }
  return x;
}
/* A sung vowel "ah": a harmonic stack on a melody (a note every 0.6 s) with 5.5 Hz vibrato
   (+-40 cents), shaped by formants at 700, 1220 and 2600 Hz. */
function vocal(x, sr, t0, t1, amp = 0.3, notes = [220, 247, 262, 247, 220, 196]){
  const F = [[700, 110, 1], [1220, 120, 0.5], [2600, 160, 0.35]];
  const env = f => { let s = 0; for (const [c, bw, g] of F) s += g / (1 + ((f - c) / (bw / 2)) ** 2); return s + 0.02 };
  let ph = new Float64Array(40);
  for (let i = Math.round(t0 * sr); i < Math.min(x.length, Math.round(t1 * sr)); i++){
    const t = i / sr, k = Math.floor((t - t0) / 0.6) % notes.length;
    const f0 = notes[k] * Math.pow(2, 40 / 1200 * Math.sin(2 * Math.PI * 5.5 * t));
    let s = 0;
    for (let h = 1; h <= 30 && h * f0 < sr / 2 - 500; h++){ ph[h] += 2 * Math.PI * h * f0 / sr; s += env(h * f0) / h ** 0.5 * Math.sin(ph[h]) }
    const fade = Math.min(1, (t - t0) / 0.05, (t1 - t) / 0.05);
    x[i] += amp * s * fade;
  }
  return x;
}
/* Sustained detuned saws (3 voices +-7 cents per note): strings or a synth pad. */
function pad(x, sr, t0, t1, amp = 0.25, notes = [261.63, 329.63, 392.0]){
  const voices = []; for (const f of notes) for (const c of [-7, 0, 7]) voices.push(f * Math.pow(2, c / 1200));
  const ph = voices.map(() => new Float64Array(60));
  for (let i = Math.round(t0 * sr); i < Math.min(x.length, Math.round(t1 * sr)); i++){
    const t = i / sr; let s = 0;
    voices.forEach((f, v) => { for (let h = 1; h <= 40 && h * f < Math.min(8000, sr / 2 - 500); h++){ ph[v][h] += 2 * Math.PI * h * f / sr; s += Math.sin(ph[v][h]) / h } });
    const fade = Math.min(1, (t - t0) / 0.3, (t1 - t) / 0.3);
    x[i] += amp * s / voices.length * fade;
  }
  return x;
}
/* A rock/pop drum loop: kick on 1 and 3, snare on 2 and 4, hats on the eighths. */
function drums(x, sr, bpm, t0, t1, o = {}){
  const p = 60 / bpm;
  for (let b = 0; t0 + b * p < t1; b++){
    const t = t0 + b * p;
    if (b % 2 === 0) kick(x, sr, t, o.kick ?? 0.6); else if (o.snare !== 0) snare(x, sr, t, o.snare ?? 0.4);
    if (o.hat !== 0){ hat(x, sr, t, o.hat ?? 0.2); hat(x, sr, t + p / 2, (o.hat ?? 0.2) * 0.7) }
  }
  return x;
}
/* Bass notes on every beat (an 8th-note bass line, 55-82 Hz). */
function bassline(x, sr, bpm, t0, t1, amp = 0.35){
  const p = 60 / bpm, notes = [55, 55, 65.4, 73.4];
  for (let b = 0; t0 + b * p / 2 < t1; b++){
    const ts = t0 + b * p / 2, f = notes[Math.floor(b / 4) % 4], i0 = Math.round(ts * sr), n = Math.round(p / 2 * sr * 0.9);
    for (let i = 0; i < n && i0 + i < x.length; i++){ const t = i / sr; x[i0 + i] += amp * Math.min(1, t / 0.005) * Math.exp(-t / 0.4) * Math.sin(2 * Math.PI * f * t) }
  }
  return x;
}
/* A plucked bass line on the eighths (41-55 Hz, a sine with some saw, 0.25 s decay): no
   drums, but its notes start as suddenly as kicks. */
function bassPluck(x, sr, bpm, t0, t1, amp = 0.4){
  const p = 60 / bpm / 2, notes = [41.2, 41.2, 55, 49];
  for (let b = 0; t0 + b * p < t1; b++){
    const ts = t0 + b * p, f = notes[b % 4], i0 = Math.round(ts * sr); let ph = 0;
    for (let i = 0; i < p * sr * 0.95 && i0 + i < x.length; i++){ const t = i / sr; ph += f / sr; ph -= Math.floor(ph);
      x[i0 + i] += amp * Math.min(1, t / 0.004) * Math.exp(-t / 0.25) * (0.7 * Math.sin(2 * Math.PI * f * t) + 0.3 * (2 * ph - 1)) }
  }
  return x;
}
/* A distorted power chord (root, fifth, octave saws through tanh): held (chug 0) or
   palm-muted chugs every `chug` seconds. */
function guitar(x, sr, t0, t1, amp = 0.3, root = 82.41, chug = 0){
  const fs = [root, root * 1.5, root * 2], ph = [0, 0, 0];
  for (let i = Math.round(t0 * sr); i < Math.min(x.length, Math.round(t1 * sr)); i++){
    const t = i / sr; let s = 0;
    fs.forEach((f, k) => { ph[k] += f / sr; ph[k] -= Math.floor(ph[k]); s += 2 * ph[k] - 1 });
    const g = chug ? Math.exp(-3 * (((t - t0) % chug) / chug)) : 1;
    x[i] += amp * Math.tanh(4 * s) * g * Math.min(1, (t - t0) / 0.01, (t1 - t) / 0.01);
  }
  return x;
}
function noise(x, sr, amp, seed = 11){ const r = rng(seed); for (let i = 0; i < x.length; i++) x[i] += amp * (r() * 2 - 1); return x }

function wav(x, sr){
  const n = x.length, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVE', 8); b.write('fmt ', 12);
  b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(sr, 24);
  b.writeUInt32LE(sr * 2, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.max(-32767, Math.min(32767, Math.round(x[i] * 32767))), 44 + i * 2);
  return b;
}

/* Run the realtime Listener over a signal in 1024-sample hops; returns the frames' features
   (copied) with their times. */
function listen(M, x, sr, hop = 1024){
  const L = new M.Listener(sr), out = [];
  for (let e = 2048; e <= x.length; e += hop){
    const f = L.process(x.subarray(e - 2048, e), e / sr);
    out.push(Object.assign({}, f, {t: e / sr, bands: f.bands.slice(), chroma: f.chroma.slice()}));
  }
  return out;
}

module.exports = {rng, buf, tone, kick, boom, hat, snare, vocal, pad, drums, bassline, bassPluck, guitar, noise, wav, listen};
