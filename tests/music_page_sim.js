/* The page's own beat tracking (app.html: onsetPick, estimateBpm, beatPhase, phaseLock,
   lockPhase and the half-time check listenHalf / listenBeat), pulled out of app.html and
   run in node on music.js's Listener, the way listenFrame / listenTick drive them, without
   a browser. run(x, sr) -> [[t, bpm sent, phase sent], ...] every hop after `from` s. */
'use strict';
const path = require('path'), fs = require('fs');
const ROOT = path.resolve(__dirname, '..');
const M = require(path.join(ROOT, 'goveelights', 'web', 'music.js'));
const src = fs.readFileSync(path.join(ROOT, 'goveelights', 'web', 'app.html'), 'utf8');
function grab(name){
  const i = src.indexOf('function ' + name + '(');
  if (i < 0) throw new Error('app.html has no function ' + name);
  let d = 0;
  for (let k = src.indexOf('{', i); k < src.length; k++){
    if (src[k] === '{') d++;
    else if (src[k] === '}' && --d === 0) return src.slice(i, k + 1);
  }
  throw new Error('unbalanced ' + name);
}
const NAMES = ['onsetPick', 'estimateBpm', 'beatPhase', 'phaseLock', 'lockPhase', 'listenHalf', 'listenPhase', 'listenBeat'];
const page = new Function('Music', NAMES.map(grab).join('\n') + '\nreturn {' + NAMES.join(', ') + '};')(M);

function run(x, sr, from = 0){
  const P = page, mus = new M.Listener(sr), out = [];
  const L = {st: {}, onsets: [], ws: [], lock: {}, bpm: null, cand: null, drumT: [], hatT: [], half: false, halfVote: 0};
  let nextEst = 0, nextHalf = 0;
  for (let e = 2048; e <= x.length; e += 1024){
    const t = e / sr, f = mus.process(x.subarray(e - 2048, e), t), s = P.onsetPick(L.st, f.lowFlux, t);
    if (s){
      const t0 = t - 1024 / sr; L.onsets.push(t0); L.ws.push(s);
      while (L.onsets.length && t0 - L.onsets[0] > 12){ L.onsets.shift(); L.ws.shift() }
      if (L.bpm) P.phaseLock(L.lock, t0, s, L.bpm, L.onsets, L.ws);
    }
    for (const k of ['kick', 'snare', 'hat']) if (f[k]){ const l = k === 'hat' ? L.hatT : L.drumT; l.push(f[k + 'T']); while (l.length && l[l.length - 1] - l[0] > 10) l.shift() }
    if (t >= nextEst){ nextEst = t + 0.5; const es = P.estimateBpm(L.onsets);
      if (es && es.conf > 0.45){
        if (L.bpm == null || Math.abs(es.bpm - L.bpm) < 4){ L.bpm = L.bpm == null ? es.bpm : L.bpm * 0.7 + es.bpm * 0.3; L.cand = null }
        else if (L.cand != null && Math.abs(es.bpm - L.cand) < 3){ L.bpm = es.bpm; L.cand = null }
        else L.cand = es.bpm } }
    if (t >= nextHalf){ nextHalf = t + 0.5; P.listenHalf(L, t) }
    if (L.bpm && t >= from){ const b = P.listenBeat(L, t); out.push([t, b.bpm, b.phase]) }
  }
  return out;
}
module.exports = {run, page};
