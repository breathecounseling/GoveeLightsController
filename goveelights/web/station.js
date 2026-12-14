/* The radio station's sheet and the sending of a song's sound (loaded by app.html the first
   time either is needed: stationJs()). It uses app.html's own globals ($, h, esc, post, toast,
   STN, SONG, stnLoad, stnSave, stnDraw...). Contract: README, "Radio station". */
'use strict';
(() => { const st = document.createElement('style'); st.textContent = `
.stn input[type=range]{height:44px}
.ststat.air i{background:#ef4444;box-shadow:0 0 9px #ef4444;animation:stair 1.6s ease-in-out infinite}
@keyframes stair{50%{opacity:.35}}
@media (prefers-reduced-motion:reduce){.ststat.air i{animation:none}}
.stnow b{display:block;font-size:19px;overflow-wrap:anywhere;margin:1px 0 2px}
.sttime{display:flex;justify-content:space-between;font-size:12.5px;color:var(--dim);font-variant-numeric:tabular-nums}
.stnext{font-size:13px;margin:4px 0 0;overflow-wrap:anywhere}
.stctl{display:grid;grid-template-columns:1fr 1.6fr 1fr 1fr;gap:8px;margin:10px 0 8px}
.stctl button{min-height:56px;font-size:19px;padding:6px 4px}
.stn .wide,.stfoot>*{width:100%}
#stnCard.air{border-color:#7f1d1d}
.stlist{margin-bottom:6px}
.strow{display:flex;gap:6px;align-items:center;padding:6px 0;border-top:1px solid var(--line)}
.strow .nm{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px;overflow-wrap:anywhere}
.strow .nm small{font-size:12px}
.strow.cur .nm b{color:var(--acc)}
.strow>button{flex:none;min-width:44px;padding:4px}.strow>button:disabled{opacity:.3}
.stn .ends{display:flex;justify-content:space-between;font-size:11.5px;color:var(--dim);margin-top:2px}
.strow .stsound{align-self:flex-start;margin-top:4px}
.stbad{color:var(--warn);font-size:12.5px}
.stchk{min-height:44px;font-size:14px}
.stwhen{flex-wrap:wrap;margin:4px 0}.stwhen input{width:auto;flex:1 1 110px}
.stdays{display:grid;grid-template-columns:repeat(7,1fr);gap:4px;margin:8px 0 2px}
.stdays button{min-width:0;padding:4px 0;font-size:12.5px}
.stdays button.on{background:#1e3a5f;border-color:var(--blue)}
.stfreq{font-size:16px}.stfreq input{width:5.4ch;flex:none;font-size:26px;font-weight:800;text-align:center;padding:4px 6px}.stfreq b{font-size:22px}
.stsel{margin:10px 0}.stsel label{display:block;font-size:13px;color:var(--dim);margin-bottom:4px}
.stfoot{display:grid;grid-template-columns:1fr;gap:8px}
.btnlink{display:flex;align-items:center;justify-content:center;min-height:44px;box-sizing:border-box;border:1px solid var(--line);border-radius:12px;background:var(--p2);color:var(--text);text-decoration:none;padding:9px 12px;text-align:center}
`; document.head.appendChild(st) })();

// ------------------------------------------------------------- the station's state, and the Play card
/* The lights computer plays a playlist of studied songs through its own sound output, into a
   small FM transmitter (docs/FM_STATION.md); cars outside tune in and the lights follow each
   song's map exactly. This page only shows it and changes it: GET /api/station (settings +
   on_air, now {id, name, pos, duration}, next, player {kind, ok, error}), POST /api/station
   (a partial change), POST /api/station/cmd {cmd: play | pause | stop | next | prev |
   play_id, id}. /api/status carries station {on_air, now, next} every 2 s; the full state is
   fetched when that changes, and every second while the station sheet is open. Between
   fetches the song's position moves on with this phone's clock. */
const STN_DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];          // schedule days: 0 = Monday (as the schedule's rules)
const STN_LOOK = 'concert-whole-band';
async function stnLoad(){
  try {
    const t0 = performance.now(), r = await fetch('/api/station', {cache: 'no-store'});
    if (authFail(r)) return null;
    if (r.status === 404){ STN.missing = true; STN.s = null; stnDraw(); return null }
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) throw new Error(j.error || r.status);
    STN.missing = false; STN.s = j; STN.at = (t0 + performance.now()) / 2; STN.err = '';
  } catch (e) { STN.err = 'Couldn’t reach the radio station on the lights computer.' }
  stnDraw(); return STN.s;
}
const stnPaused = () => !!(STN.s && STN.s.now && (STN.s.now.playing === false || STN.s.paused === true));
function stnPos(){
  const n = STN.s && STN.s.now; if (!n) return 0;
  const run = STN.s.on_air && !stnPaused();
  return Math.max(0, Math.min(n.duration || 1e9, (+n.pos || 0) + (run ? (performance.now() - STN.at) / 1000 : 0)));
}
const stnSetUp = s => !!(s && (s.playlist || []).length && /^\d{2,3}\.\d$/.test(String(s.frequency || '')));
const stnClock = d => d.toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'}).replace(/\s?([AP])M$/i, (m, x) => ' ' + x.toLowerCase() + 'm');
function atHM(d, hm){ const [hh, mm] = String(hm || '22:00').split(':').map(Number); return new Date(d.getFullYear(), d.getMonth(), d.getDate(), hh || 0, mm || 0) }
/* Sunset on day d at the house (the schedule's location), as schedule.sun_times works it
   out; null when no location is set (or the sun doesn't set). */
function sunsetOn(d){
  const la = SCH && SCH.lat, lo = SCH && SCH.lon;
  if (la == null || lo == null || la === '' || lo === '' || !isFinite(+la) || !isFinite(+lo)) return null;
  const rad = Math.PI / 180, n = (Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) - Date.UTC(2000, 0, 1)) / 864e5 + 0.0008;
  const js = n - lo / 360, M = (357.5291 + 0.98560028 * js) % 360, Mr = M * rad;
  const C = 1.9148 * Math.sin(Mr) + 0.02 * Math.sin(2 * Mr) + 0.0003 * Math.sin(3 * Mr);
  const lam = ((M + C + 180 + 102.9372) % 360) * rad;
  const jt = 2451545 + js + 0.0053 * Math.sin(Mr) - 0.0069 * Math.sin(2 * lam);
  const dec = Math.asin(Math.sin(lam) * Math.sin(23.4397 * rad)), phi = la * rad;
  const cw = (Math.sin(-0.833 * rad) - Math.sin(phi) * Math.sin(dec)) / (Math.cos(phi) * Math.cos(dec));
  if (cw < -1 || cw > 1) return null;
  return new Date((jt + Math.acos(cw) / rad / 360 - 2440587.5) * 864e5);
}
/* The on-air window around now: {inside, end} while in it, else {start, label} for the next
   one in the coming week; null when the station has no schedule. */
function stnWindow(s){
  const sc = s.schedule || {}; if (sc.mode !== 'sunset' && sc.mode !== 'times') return null;
  const days = Array.isArray(sc.days) && sc.days.length ? sc.days : [0, 1, 2, 3, 4, 5, 6], now = new Date();
  for (let k = -1; k < 8; k++){
    const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + k);
    if (!days.includes((d.getDay() + 6) % 7)) continue;
    const sun = sc.mode === 'sunset' ? sunsetOn(d) : null;
    const start = sc.mode === 'sunset' ? sun || atHM(d, '17:00') : atHM(d, sc.start || '18:00');
    let end = atHM(d, sc.end || '22:00'); if (end <= start) end = new Date(end.getTime() + 864e5);
    if (now >= start && now < end) return {inside: true, end};
    if (start > now){
      const day = k === 0 ? '' : k === 1 ? 'tomorrow' : d.toLocaleDateString([], {weekday: 'long'});
      const label = sc.mode === 'sunset' ? (sun ? `sunset${day ? ' ' + day : ''} (${stnClock(sun)})` : `sunset${day ? ' ' + day : ''}`)
        : `${stnClock(start)}${day ? ' ' + day : ''}`;
      return {start, label};
    }
  }
  return null;
}
/* One plain line: what the station is doing, and why. [kind, text]: kind 'air' (on air),
   'bad' (something to fix) or '' (off air). */
function stnLine(){
  const s = STN.s;
  if (STN.missing) return ['bad', 'This lights computer doesn’t have the radio station yet: update the app there.'];
  if (!s) return ['', STN.err || 'Checking the radio station…'];
  const p = s.player || {}, n = s.now, quiet = p.ok === false ? ' (no sound)' : '';
  if (s.on_air && n && stnPaused() && s.message) return ['bad', s.message];          // why it paused (the sound stopped…)
  if (s.on_air && n) return ['air', `${stnPaused() ? 'Paused' : 'On air' + quiet}: ${n.name}, ${mmss(stnPos())} of ${mmss(n.duration)}`];
  if (s.on_air) return ['air', s.next ? `On air${quiet}: ${s.next.name} is next` : 'On air' + quiet];
  // off air: the lights computer's own line knows its clock, the house's sunset, a Stop
  if (typeof s.status === 'string' && s.status) return [p.ok === false || s.message ? 'bad' : '', s.status];
  if (p.ok === false) return ['bad', p.error || 'No sound output found on this computer.'];
  if (!(s.playlist || []).length) return ['', 'Off air. Add songs to the playlist to start.'];
  const w = stnWindow(s);
  if (!w) return ['', 'Off air. Press ▶ to start the playlist now, or choose when it goes on air.'];
  if (w.inside) return ['', `Off air: stopped. Press ▶ to start again (the station ends at ${stnClock(w.end)}).`];
  return ['', `Off air until ${w.label}`];
}
/* The player (status, now playing, progress, controls) is drawn in the Play card and in
   the station sheet: every element with data-stn is kept up to date here. */
const STN_PLAYER = `<div class="ststat" data-stn="stat"><i aria-hidden="true"></i><span></span></div>
  <div class="stnow" data-stn="nowbox"><div class="dim" style="font-size:12px">Now playing</div><b data-stn="name"></b>
    <div class="sbar" aria-hidden="true"><i data-stn="bar"></i></div><div class="sttime"><span data-stn="pos"></span><span data-stn="dur"></span></div></div>
  <div class="stnext dim" data-stn="next"></div>
  <div class="stnext dim" data-stn="until" hidden></div>
  <p class="help stbad" data-stn="warn" aria-live="polite" hidden></p>
  <div class="stctl" role="group" aria-label="Radio station buttons"><button data-cmd="prev" aria-label="Previous song">⏮</button><button data-cmd="toggle" data-stn="play" class="pri">▶ Play</button><button data-cmd="next" aria-label="Next song">⏭</button><button data-cmd="stop" aria-label="Stop the station">■</button></div>`;
function stnDraw(){
  const s = STN.s, [kind, text] = stnLine(), n = s && s.now, run = !!(s && s.on_air && n && !stnPaused());
  const q = k => document.querySelectorAll(`[data-stn="${k}"]`);
  q('stat').forEach(e => { e.className = 'ststat ' + kind; const t = e.querySelector('span'); if (t.textContent !== text) t.textContent = text });
  q('nowbox').forEach(e => e.hidden = !(s && s.on_air && n));
  if (n){ const p = stnPos(), d = +n.duration || 0;
    q('name').forEach(e => { if (e.textContent !== n.name) e.textContent = n.name });
    q('bar').forEach(e => e.style.width = (d ? Math.min(100, p / d * 100) : 0).toFixed(1) + '%');
    q('pos').forEach(e => e.textContent = mmss(p)); q('dur').forEach(e => e.textContent = mmss(d)) }
  const nx = s && s.next ? `Next: ${s.next.name}` : '';
  q('next').forEach(e => { e.textContent = nx; e.hidden = !nx || !(s && s.on_air) });
  const hu = s && s.on_air && s.hand_until ? new Date(s.hand_until) : null;      // started by hand: it ends on its own
  const ut = hu && !isNaN(hu) ? `Started by hand: plays until ${stnClock(hu)} at the latest (■ stops it now)` : '';
  q('until').forEach(e => { if (e.textContent !== ut) e.textContent = ut; e.hidden = !ut });
  const wn = s && typeof s.warning === 'string' ? s.warning : '';                 // a song skipped (no sound on the PC)…
  q('warn').forEach(e => { if (e.textContent !== wn) e.textContent = wn; e.hidden = !wn });
  q('play').forEach(e => { const t = run ? '⏸ Pause' : '▶ Play'; if (e.textContent !== t) e.textContent = t; e.setAttribute('aria-label', run ? 'Pause the station' : 'Play the station') });
  document.querySelectorAll('.stctl').forEach(e => e.hidden = !s);
  const f = $('stnFreqT'); if (f) f.textContent = stnSetUp(s) ? `${s.frequency} FM` : 'music for the cars outside';
  const c = $('stnCard'); if (c) c.classList.toggle('air', !!(s && s.on_air));
  const o = $('stnOpen'); if (o) o.textContent = s && !(s.playlist || []).length ? '📻 Set up the radio station' : 'Open the radio station';
  if ($('stnSheet')) stnSheetDraw();
}
setInterval(() => { if (!document.hidden && STN.s && STN.s.on_air && STN.s.now) stnDraw() }, 500);
document.addEventListener('click', e => { const b = e.target.closest && e.target.closest('.stctl [data-cmd]'); if (b) stnCmd(b.dataset.cmd) });
async function stnCmd(cmd, id){
  const s = STN.s; if (!s) return;
  if (cmd === 'toggle') cmd = s.on_air && s.now && !stnPaused() ? 'pause' : 'play';
  if ((cmd === 'play' || cmd === 'next' || cmd === 'prev') && !(s.playlist || []).length) return toast('Add songs to the playlist first');
  const r = await post('station/cmd', id ? {cmd, id} : {cmd});
  if (r && r.player && r.player.ok === false) toast(r.player.error || 'No sound output found on this computer.', 4000);
  await stnLoad();
}
/* A partial change (POST /api/station): shown at once, then the lights' answer is kept. */
async function stnSave(patch, quiet){
  const r = await post('station', patch);
  if (!r){ await stnLoad(); return false }
  if (STN.s){ Object.assign(STN.s, patch);
    for (const k of Object.keys(patch)) if (k in r) STN.s[k] = r[k];        // what the lights computer kept (a number it capped…)
    if ('offset_ms' in patch && 'offset_ms' in r){ const o = $('stnOff'), i = o && o.querySelector('input');
      if (i && +i.value !== +r.offset_ms){ i.value = r.offset_ms; o.querySelector('output').textContent = offWords(+r.offset_ms) } } }
  if (!quiet) toast('Saved'); stnDraw(); return true;
}
const stnSaveSoon = debounce(p => stnSave(p, true), 300);
/* /api/status's station part: moves the clock on, and fetches the rest when it changed. */
function stnStatusApply(x){
  if (!STN.s){ if (!STN.loading){ STN.loading = true; stnLoad().finally(() => { STN.loading = false }) } return }
  const key = JSON.stringify([x.on_air, x.now && x.now.id, x.now && x.now.playing, x.next && x.next.id]);
  Object.assign(STN.s, {on_air: x.on_air, now: x.now || null, next: x.next || null}); STN.at = performance.now();
  if (key !== STN.key){ STN.key = key; stnLoad() } else stnDraw();
}
function stnHours(s){
  const sc = s.schedule || {}; if (sc.mode !== 'sunset' && sc.mode !== 'times') return '';
  const days = Array.isArray(sc.days) && sc.days.length && sc.days.length < 7 ? ' · ' + [...sc.days].sort().map(d => STN_DAYS[d]).join(' ') : ' · every night';
  const t = hm => stnClock(atHM(new Date(), hm));
  const from = sc.mode === 'times' ? t(sc.start || '18:00') : sunsetOn(new Date()) ? 'Sunset' : t('17:00');   // (no location: the station starts at 5 pm)
  return `${from} to ${t(sc.end || '22:00')}` + days;
}

/* The radio station plays songs on the lights computer itself, so it needs the sound, not
   only the study: the page decodes the file again (stereo, 44.1 kHz, or 48 kHz when the
   file is 48 kHz) and sends it as a plain 16-bit WAV, in 4 MB parts so a weak Wi-Fi link
   only resends a part (PUT /api/song/audio?id=&part=0..N-1&parts=N). The lights keep up to
   120 MB a song: about 11 minutes. */
const SOUND_PART = 4 << 20, SOUND_MAX_BYTES = 120 * 1024 * 1024, SOUND_TOO_LONG = 'This song is too long for the radio station';
/* The longest song the station takes, in whole minutes (at 44.1 kHz; a 48 kHz file is a little less). */
const stnMaxMin = (sr = 44100) => Math.floor((SOUND_MAX_BYTES - 44) / (sr * 4) / 60);
const stnTooLong = secs => 44 + Math.ceil(secs * 44100) * 4 > SOUND_MAX_BYTES;
/* The file's own sample rate when it says so cheaply (WAV, FLAC, MP3, Ogg; Opus is always
   48 kHz): 48000 stays 48000, everything else becomes 44100. */
function soundRate(buf){
  const b = new Uint8Array(buf, 0, Math.min(buf.byteLength, 1 << 16)), s = (o, t) => [...t].every((c, i) => b[o + i] === c.charCodeAt(0));
  const u32 = o => (b[o] | b[o + 1] << 8 | b[o + 2] << 16 | b[o + 3] << 24) >>> 0;
  let r = 0;
  if (s(0, 'RIFF') && s(8, 'WAVE')){ for (let o = 12; o + 16 < b.length; o += 8 + u32(o + 4) + (u32(o + 4) & 1)) if (s(o, 'fmt ')){ r = u32(o + 12); break } }
  else if (s(0, 'fLaC') && b.length > 21) r = (b[18] << 12 | b[19] << 4 | b[20] >> 4) >>> 0;
  else if (s(0, 'OggS')){ if (s(28, '\x01vorbis')) r = u32(40); else if (s(28, 'OpusHead')) r = 48000 }
  else {
    let o = s(0, 'ID3') && b.length > 10 ? 10 + ((b[6] & 127) << 21 | (b[7] & 127) << 14 | (b[8] & 127) << 7 | (b[9] & 127)) : 0;
    for (; o + 3 < b.length; o++) if (b[o] === 0xff && (b[o + 1] & 0xe6) === 0xe2 && (b[o + 2] & 0x0c) !== 0x0c){
      const ver = (b[o + 1] >> 3) & 3, base = [11025, 0, 22050, 44100][ver], k = (b[o + 2] >> 2) & 3;
      r = base * [1, 48 / 44.1, 32 / 44.1][k]; break }
  }
  return Math.round(r) === 48000 ? 48000 : 44100;
}
/* Bytes [start, end) of a 16-bit stereo WAV of channels L and R (Float32Arrays) at sr. */
function wavSlice(L, R, sr, start, end){
  const total = 44 + L.length * 4, out = new Uint8Array(end - start), dv = new DataView(out.buffer);
  if (start < 44){
    const hd = new DataView(new ArrayBuffer(44)), str = (o, t) => [...t].forEach((c, i) => hd.setUint8(o + i, c.charCodeAt(0)));
    str(0, 'RIFF'); hd.setUint32(4, total - 8, true); str(8, 'WAVE'); str(12, 'fmt '); hd.setUint32(16, 16, true);
    hd.setUint16(20, 1, true); hd.setUint16(22, 2, true); hd.setUint32(24, sr, true); hd.setUint32(28, sr * 4, true);
    hd.setUint16(32, 4, true); hd.setUint16(34, 16, true); str(36, 'data'); hd.setUint32(40, L.length * 4, true);
    out.set(new Uint8Array(hd.buffer, start, Math.min(44, end) - start));
  }
  const q = v => v >= 1 ? 32767 : v <= -1 ? -32768 : Math.round(v * 32767);
  for (let f = Math.max(0, (start - 44) >> 2), last = (end - 44) >> 2; f < last; f++){
    const o = 44 + f * 4 - start; dv.setInt16(o, q(L[f]), true); dv.setInt16(o + 2, q(R[f]), true) }
  return out;
}
/* Decode `file` and send its sound to the lights computer for song `id`. prog(p, text)
   shows progress. Returns '' when it worked, else a plain sentence saying what happened
   (the song still plays on the phone; the radio station skips it until it has its sound). */
async function songSendSound(id, file, prog, expect){
  const later = ' The song still plays here; for the radio station, open 📻 Radio station and tap “Add the audio” on it.';
  prog(0, 'Getting the sound ready for the radio station…');
  let L, R, sr;
  try {
    const buf = await file.arrayBuffer(); sr = soundRate(buf);
    const OAC = window.OfflineAudioContext || window.webkitOfflineAudioContext;
    const ab = await new Promise((ok, no) => { const p = new OAC(2, 1, sr).decodeAudioData(buf, ok, no); if (p && p.then) p.then(ok, no) });
    L = ab.getChannelData(0); R = ab.numberOfChannels > 1 ? ab.getChannelData(1) : L; sr = ab.sampleRate;
  } catch (e) { return 'The sound couldn’t be read for the radio station.' + later }
  if (expect && Math.abs(L.length / sr - expect) > 2
      && !confirm(`This file is ${mmss(L.length / sr)} long, but the song on the playlist is ${mmss(expect)}. The lights would be out of step if it isn’t the same song. Use it anyway?`))
    return 'Not sent: pick the same file the song was studied from.';
  const total = 44 + L.length * 4;
  if (total > SOUND_MAX_BYTES) return `${SOUND_TOO_LONG} (songs up to ${stnMaxMin(sr)} minutes). It still plays here.`;
  const parts = Math.ceil(total / SOUND_PART);
  for (let k = 0; k < parts; k++){
    const body = wavSlice(L, R, sr, k * SOUND_PART, Math.min(total, (k + 1) * SOUND_PART));
    prog(k / parts, `Sending the sound to the lights computer… ${Math.round(k / parts * 100)}%`);
    let r = null, why = '';
    for (let tries = 0; tries < 2 && !(r && r.ok); tries++){
      try { r = await fetch(`/api/song/audio?id=${encodeURIComponent(id)}&part=${k}&parts=${parts}`,
              {method: 'PUT', headers: {'Content-Type': 'audio/wav', 'X-Requested-With': 'lights'}, body}) }
      catch (e) { r = null; why = 'no connection' }
      if (r && (r.status === 401 || r.status === 404 || r.status === 405 || r.status === 413)) break;     // trying again won't help
    }
    if (r && r.status === 401){ location.href = '/login'; return 'Signing in again…' }
    if (!r || !r.ok){
      const j = r ? await r.json().catch(() => ({})) : {};
      if (r && (r.status === 404 || r.status === 405)) return 'The lights computer can’t keep songs’ sound yet: update the app there.' + later;
      return `The sound didn’t reach the lights computer (${esc(j.error || why || (r && r.status) || 'no answer')}).` + later;
    }
  }
  prog(1, 'Sound sent.');
  return '';
}

// --- the station sheet
async function stnSheetOpen(){
  if (!STN.s && !STN.missing) await stnLoad();      // (STN.missing: the status says this computer has no station)
  if (STN.missing) return toast('This lights computer doesn’t have the radio station yet: update the app there.', 4000);
  if (!STN.s) return toast(STN.err || 'Couldn’t reach the radio station.');
  await songLoadList();
  const s = STN.s, sc = s.schedule || {};
  const el = h(`<div id="stnSheet" class="stn">
    ${STN_PLAYER}
    <div class="knob stvol"><label for="stnVol">Volume</label><input id="stnVol" type="range" min="0" max="1" step="0.01"><output id="stnVolO"></output></div>
    <div class="grp">Playlist</div>
    <div id="stnList" class="stlist"></div>
    <label class="row stchk"><input type="checkbox" id="stnShuf"><span>Shuffle (a new order each time round)</span></label>
    <label class="row stchk"><input type="checkbox" id="stnLoop"><span>Loop (start again after the last song)</span></label>
    <div class="knob"><label for="stnGap">Quiet between songs</label><input id="stnGap" type="range" min="0" max="10" step="1"><output id="stnGapO"></output></div>
    <div class="grp">Add songs</div>
    <div id="stnLib"></div>
    <div id="stnProg" hidden><div class="sbar"><i></i></div><span class="dim" id="stnProgT" aria-live="polite"></span></div>
    <p class="help" id="stnAddNote" aria-live="polite"></p>
    <button class="wide" id="stnAddNew">🎵 Add a new song file</button>
    <input type="file" id="stnFile" accept="audio/*,.mp3,.m4a,.aac,.wav,.ogg,.flac" hidden>
    <input type="file" id="stnSoundFile" accept="audio/*,.mp3,.m4a,.aac,.wav,.ogg,.flac" hidden>
    <div class="grp">On air</div>
    <div class="seg" id="stnMode" role="group" aria-label="When the station is on air"><button data-v="off">Off</button><button data-v="sunset">From sunset</button><button data-v="times">Between times</button></div>
    <div class="row stwhen" id="stnWhen"><span id="stnWhenA"></span><input type="time" id="stnStart" aria-label="On air from"><span id="stnWhenB"></span><input type="time" id="stnEnd" aria-label="On air until"></div>
    <div class="row stdays" id="stnDays" role="group" aria-label="Days">${STN_DAYS.map((d, k) => `<button data-d="${k}" aria-pressed="false">${d}</button>`).join('')}</div>
    <p class="help" id="stnWhenNote"></p>
    <div class="grp">Your station</div>
    <div class="row stfreq"><label for="stnFreq">Your station:</label><input type="text" id="stnFreq" inputmode="decimal" maxlength="5" autocomplete="off" aria-describedby="stnFreqNote"><b>FM</b></div>
    <p class="help stbad" id="stnFreqErr" aria-live="polite"></p>
    <p class="help stbad" id="stnFreqWarn" aria-live="polite" hidden></p>
    <p class="help" id="stnFreqNote">Pick a number where your car radio hears only hiss, with no station on the numbers either side. In the US, FM stations are on odd tenths (88.1, 88.3 … 107.9). Set the same number on the transmitter. The setup guide shows how to find one.</p>
    <div class="prm" id="stnOff"><div class="top"><span class="lbl">Lights early / late (radio station)</span><output></output></div>
      <input type="range" min="-400" max="400" step="5" aria-label="Radio station: lights early or late"><div class="ends"><span>← later</span><span>earlier →</span></div>
      <p class="help">A car radio plays the transmitter with almost no delay, so this is usually “on time”. Sitting in the car, if the lights flash after the beat you hear, slide right; before it, slide left.</p></div>
    <div class="stsel" id="stnOutW" hidden><label for="stnOut">Sound comes out of</label><select id="stnOut"></select></div>
    <div class="stsel"><label for="stnLook">Look while on air</label><select id="stnLook"></select><p class="help">What the house plays while the station is on air. It follows each song’s map.</p></div>
    <div class="grp">Sign and help</div>
    <div class="row wrap stfoot"><button onclick="printSign()">🪧 Print the yard sign</button><a class="btnlink" href="/guide/fm" target="_blank" rel="noopener">📖 Setup guide (transmitter, frequency)</a></div>
  </div>`);
  // volume, toggles, gap
  const vol = el.querySelector('#stnVol'), volO = el.querySelector('#stnVolO');
  vol.value = s.volume ?? 1; volO.textContent = Math.round(vol.value * 100) + '%';
  vol.oninput = () => { volO.textContent = Math.round(vol.value * 100) + '%'; STN.s.volume = +vol.value; stnSaveSoon({volume: +vol.value}) };
  el.querySelector('#stnShuf').checked = !!s.shuffle; el.querySelector('#stnLoop').checked = s.loop !== false;
  el.querySelector('#stnShuf').onchange = e => stnSave({shuffle: e.target.checked}, true);
  el.querySelector('#stnLoop').onchange = e => stnSave({loop: e.target.checked}, true);
  const gap = el.querySelector('#stnGap'), gapO = el.querySelector('#stnGapO');
  gap.value = s.gap_s ?? 2; gapO.textContent = gap.value + ' s';
  gap.oninput = () => { gapO.textContent = gap.value + ' s'; stnSaveSoon({gap_s: +gap.value}) };
  // adding songs
  el.querySelector('#stnAddNew').onclick = () => el.querySelector('#stnFile').click();
  el.querySelector('#stnFile').onchange = e => { const f = e.target.files && e.target.files[0]; e.target.value = ''; if (f) stnAddFile(f) };
  el.querySelector('#stnSoundFile').onchange = e => { const f = e.target.files && e.target.files[0]; e.target.value = ''; if (f && STN.soundFor) stnAddSound(STN.soundFor, f) };
  el.querySelector('#stnList').onclick = e => { const b = e.target.closest('button[data-act]'); if (b) stnRow(b.dataset.act, b.closest('[data-i]')) };
  el.querySelector('#stnLib').onclick = e => { const b = e.target.closest('button[data-add]'); if (b) stnSave({playlist: [...(STN.s.playlist || []), b.dataset.add]}, true) };
  // on air
  el.querySelector('#stnMode').onclick = e => { const b = e.target.closest('button[data-v]'); if (!b) return;
    const sc = {...(STN.s.schedule || {}), mode: b.dataset.v}; if (sc.mode === 'times' && !sc.start) sc.start = '18:00'; if (!sc.end) sc.end = '22:00';
    if (!Array.isArray(sc.days) || !sc.days.length) sc.days = [0, 1, 2, 3, 4, 5, 6];
    stnSave({schedule: sc}, true) };
  const tm = (id, k) => el.querySelector(id).onchange = e => { if (!/^\d\d:\d\d$/.test(e.target.value)) return; stnSave({schedule: {...(STN.s.schedule || {}), [k]: e.target.value}}, true) };
  tm('#stnStart', 'start'); tm('#stnEnd', 'end');
  el.querySelector('#stnDays').onclick = e => { const b = e.target.closest('button[data-d]'); if (!b) return;
    const sc = {...(STN.s.schedule || {})}, d = +b.dataset.d, cur = Array.isArray(sc.days) && sc.days.length ? sc.days : [0, 1, 2, 3, 4, 5, 6];
    const days = cur.includes(d) ? cur.filter(x => x !== d) : [...cur, d].sort();
    if (!days.length) return toast('Keep at least one day (or set On air to Off)');
    stnSave({schedule: {...sc, days}}, true) };
  // frequency
  const fq = el.querySelector('#stnFreq'); fq.value = s.frequency || '';
  const fqSave = () => { const v = fq.value.trim().replace(',', '.'), err = el.querySelector('#stnFreqErr'), x = +v;
    if (v === String(STN.s.frequency || '') || v === STN.fqSending) return (err.textContent = '');
    if (!/^\d{2,3}(\.\d)?$/.test(v) || !(x >= 87.5 && x <= 108)){ err.textContent = 'FM numbers go from 87.5 to 108.0, with one decimal (like 88.1).'; return }
    err.textContent = ''; fq.value = STN.fqSending = x.toFixed(1);       // (Enter blurs too: one save, not two)
    const whole = !/\./.test(v);
    stnSave({frequency: x.toFixed(1)}, whole).then(ok => { STN.fqSending = null; if (ok && whole) toast(`Saved as ${x.toFixed(1)} FM`) }) };
  fq.onchange = fqSave; fq.onkeydown = e => { if (e.key === 'Enter'){ e.preventDefault(); fq.blur(); fqSave() } };
  // lights early / late for the station
  const off = el.querySelector('#stnOff input'), offO = el.querySelector('#stnOff output');
  off.value = s.offset_ms || 0; offO.textContent = offWords(+off.value);
  off.oninput = () => { offO.textContent = offWords(+off.value); stnSaveSoon({offset_ms: +off.value}) };
  // output and look
  const outs = Array.isArray(s.outputs) ? s.outputs.filter(x => typeof x === 'string' && x) : [];
  if (outs.length > 1){ el.querySelector('#stnOutW').hidden = false;
    const sel = el.querySelector('#stnOut');
    sel.innerHTML = `<option value="default">The computer’s usual sound output</option>` + outs.filter(o => o !== 'default').map(o => `<option>${esc(o)}</option>`).join('');
    sel.value = s.output || 'default'; sel.onchange = () => stnSave({output: sel.value}) }
  const look = el.querySelector('#stnLook'), cur = s.look || STN_LOOK, looks = [...MUS_LOOKS];
  if (!looks.some(([id]) => id === cur)) looks.push([cur, (PRESETS.find(p => p.id === cur) || {}).name || cur]);
  look.innerHTML = looks.map(([id, n]) => `<option value="${esc(id)}">${esc(n)}</option>`).join(''); look.value = cur;
  look.onchange = () => stnSave({look: look.value});
  STN.plKey = '';
  openSheet('📻 Radio station', el);
  stnDraw();
  stnPoll();
}
/* While the sheet is open: the station's state once a second (the lights computer is on the
   home network, and the position is exact from it). */
function stnPoll(){
  clearTimeout(STN.poll);
  if (!$('stnSheet') || !$('sheet').classList.contains('on')) return;
  STN.poll = setTimeout(async () => { if (!document.hidden) await stnLoad(); stnPoll() }, 1000);
}
function stnSheetDraw(){
  const s = STN.s; if (!s) return;
  const sc = s.schedule || {}, mode = ['sunset', 'times'].includes(sc.mode) ? sc.mode : 'off';
  document.querySelectorAll('#stnMode button').forEach(b => { const y = b.dataset.v === mode; b.classList.toggle('on', y); b.setAttribute('aria-pressed', y ? 'true' : 'false') });
  const st = $('stnStart'), en = $('stnEnd');
  $('stnWhen').hidden = $('stnDays').hidden = mode === 'off';
  st.hidden = mode !== 'times';
  $('stnWhenA').textContent = mode === 'times' ? 'Between' : 'From sunset until';
  $('stnWhenB').textContent = mode === 'times' ? 'and' : ''; $('stnWhenB').hidden = mode !== 'times';
  if (document.activeElement !== st) st.value = sc.start || '18:00';
  if (document.activeElement !== en) en.value = sc.end || '22:00';
  const days = Array.isArray(sc.days) && sc.days.length ? sc.days : [0, 1, 2, 3, 4, 5, 6];
  document.querySelectorAll('#stnDays button').forEach(b => { const y = days.includes(+b.dataset.d); b.classList.toggle('on', y); b.setAttribute('aria-pressed', y ? 'true' : 'false') });
  const fw = $('stnFreqWarn'), fwt = stnFreqWarn(s.frequency);
  if (fw){ fw.hidden = !fwt; if (fw.textContent !== fwt) fw.textContent = fwt }
  const sunNote = mode === 'sunset' && !sunsetOn(new Date()) ? ' Set the house’s location (Shows → Schedule → Location) so the station knows when sunset is.' : '';
  $('stnWhenNote').textContent = mode === 'off' ? 'The station plays only when you press ▶.'
    : `At the start the house switches to the look below and the playlist starts; at the end the song playing finishes and the lights go back to their usual schedule.${sunNote}`;
  stnListDraw();
}
/* US car radios tune odd tenths from 87.9 to 107.9: a warning (not a block) for the others. */
function stnFreqWarn(f){
  const x = +f; if (!/^\d{2,3}\.\d$/.test(String(f || '')) || !(x >= 87.5 && x <= 108)) return '';
  const t = Math.round(x * 10) % 10;
  if (x < 87.9) return `Most car radios can’t tune ${x.toFixed(1)}: they start at 87.9. Pick 87.9 or higher.`;
  if (t % 2 === 0){ const lo = (x - 0.1).toFixed(1), hi = (x + 0.1).toFixed(1);
    return `US car radios can’t tune ${x.toFixed(1)} (only odd tenths, like 88.1): use ${x >= 108 ? lo : x - 0.1 < 87.9 ? hi : `${hi} or ${lo}`}.` }
  return '';
}
function stnSong(id){ return SONG.list.find(x => x.id === id) || null }
function stnListDraw(){
  const s = STN.s, pl = s.playlist || [], cur = s.on_air && s.now ? s.now.id : null;
  const key = JSON.stringify([pl, cur, SONG.list.map(x => [x.id, x.name, !!x.audio]), STN.importing]);
  if (key === STN.plKey) return; STN.plKey = key;
  const list = $('stnList');
  list.innerHTML = pl.length ? '' : '<p class="help">No songs yet. Add songs you’ve studied below, or a new song file.</p>';
  pl.forEach((id, i) => {
    const g = stnSong(id), name = g ? g.name : (s.now && s.now.id === id ? s.now.name : 'A song that was forgotten');
    const warn = !g ? '<span class="stbad">Not on the lights computer any more: take it off.</span>'
      : !g.audio && stnTooLong(g.duration) ? `<span class="stbad">Too long for the radio station (songs up to ${stnMaxMin()} minutes): the station skips it. Take it off (✕).</span>`
      : !g.audio ? `<span class="stbad">No sound on the lights computer: the station skips it.</span><button class="sm stsound" data-act="sound">Add the audio</button>` : '';
    list.appendChild(h(`<div class="strow${id === cur ? ' cur' : ''}" data-i="${i}" data-id="${esc(id)}">
      <div class="nm"><b>${id === cur ? '🔊 ' : ''}${esc(name)}</b><small class="dim">${g ? mmss(g.duration) : ''}${id === cur ? ' · on air now' : ''}</small>${warn}</div>
      <button class="sm" data-act="play" aria-label="Play “${esc(name)}” now" ${g && g.audio ? '' : 'disabled'}>▶</button>
      <button class="sm" data-act="up" aria-label="Move “${esc(name)}” up" ${i ? '' : 'disabled'}>↑</button>
      <button class="sm" data-act="down" aria-label="Move “${esc(name)}” down" ${i < pl.length - 1 ? '' : 'disabled'}>↓</button>
      <button class="sm" data-act="rm" aria-label="Take “${esc(name)}” off the playlist">✕</button></div>`));
  });
  const lib = $('stnLib'), rest = SONG.list.filter(x => !pl.includes(x.id));
  lib.innerHTML = rest.length ? '' : `<p class="help">${SONG.list.length ? 'Every studied song is on the playlist.' : 'No studied songs yet.'}</p>`;
  for (const g of rest){ const long = !g.audio && stnTooLong(g.duration);
    lib.appendChild(h(`<div class="strow"><div class="nm"><b>${esc(g.name)}</b><small class="dim">${mmss(g.duration)}${long ? ` · too long for the radio station (songs up to ${stnMaxMin()} minutes)` : g.audio ? '' : ' · no sound on the lights computer yet'}</small></div>
    <button class="sm" data-add="${esc(g.id)}" aria-label="Add “${esc(g.name)}” to the playlist" ${long ? 'disabled' : ''}>+ Add</button></div>`)) }
  $('stnAddNew').disabled = STN.importing;
}
async function stnRow(act, row){
  const pl = [...(STN.s.playlist || [])], i = +row.dataset.i, id = pl[i], g = stnSong(id);
  if (act === 'play') return stnCmd('play_id', id);
  if (act === 'sound'){ STN.soundFor = id; return $('stnSoundFile').click() }
  if (act === 'up' && i > 0) [pl[i - 1], pl[i]] = [pl[i], pl[i - 1]];
  else if (act === 'down' && i < pl.length - 1) [pl[i + 1], pl[i]] = [pl[i], pl[i + 1]];
  else if (act === 'rm'){
    if (!confirm(`Take “${g ? g.name : 'this song'}” off the playlist? The song stays on the lights computer; you can add it back any time.`)) return;
    pl.splice(i, 1);
  } else return;
  await stnSave({playlist: pl}, true);
}
function stnProg(p, text){ const b = $('stnProg'); if (!b) return; b.hidden = p == null; if (p != null){ b.querySelector('i').style.width = Math.round(p * 100) + '%'; $('stnProgT').textContent = text || '' } }
const stnAddNote = t => { const n = $('stnAddNote'); if (n) n.innerHTML = t || '' };
/* 🎵 Add a new song file: studied and kept like Play a song (both its map and its sound),
   then put at the end of the playlist. */
async function stnAddFile(file){
  if (STN.importing || SONG.busy) return toast('One song at a time: wait for the one being added.');
  STN.importing = true; STN.plKey = ''; stnListDraw(); stnAddNote('');
  try {
    const r = await songImport(file, {prog: stnProg, studied: () => {}});
    await songLoadList();
    const g = stnSong(r.id), name = esc(g ? g.name : songTitle(file.name));
    if ((r.soundNote || '').startsWith(SOUND_TOO_LONG) || (g && !g.audio && stnTooLong(g.duration)))   // can never play on the radio
      return stnAddNote(`“${name}” isn’t on the playlist: the radio station plays songs up to ${stnMaxMin()} minutes${g ? `, and this one is ${mmss(g.duration)}` : ''}. Pick a shorter song, or an edit of it.`);
    const pl = STN.s.playlist || [];
    if (!pl.includes(r.id)) await stnSave({playlist: [...pl, r.id]}, true);
    stnAddNote(r.soundNote ? name + ' is on the playlist. ' + r.soundNote.replace(/ The song still plays here;[^.]*\./, ' Tap “Add the audio” on it to try again.') : `Added “${name}”.`);
  } catch (e) { stnAddNote(esc(e && e.message || e)) }
  finally { STN.importing = false; STN.plKey = ''; stnProg(null); stnDraw() }
}
/* Add the audio: a song studied before the station existed (or whose sound didn't arrive)
   gets its sound from the same file, picked again. */
async function stnAddSound(id, file){
  if (STN.importing || SONG.busy) return toast('One song at a time: wait for the one being added.');
  const g = stnSong(id); STN.importing = true; STN.plKey = ''; stnListDraw(); stnAddNote('');
  try {
    const note = await songSendSound(id, file, stnProg, g && g.duration);
    await songLoadList();
    stnAddNote(note ? note.replace(/ The song still plays here;[^.]*\./, '').replace(' It still plays here.', ' Take it off the playlist (✕).') : `“${esc(g ? g.name : songTitle(file.name))}” has its sound now.`);
  } finally { STN.importing = false; STN.plKey = ''; stnProg(null); stnDraw() }
}

/* The yard sign, in the window w printSign() opened during the tap: the visitor QR code and,
   with a station set up, "Tune to 88.1 FM" and its hours. */
async function stnPrintSign(w){
  const url = visitorUrl(), vis = !!(url && EXTRAS.visitor && EXTRAS.visitor.enabled);
  let st = null;
  if (!STN.missing) st = STN.s || await stnLoad();
  const radio = !!(st && stnSetUp(st));
  if (!vis && !radio){ w.close(); return toast('Turn the visitor page on and save first, or set up the radio station (a playlist and a frequency)', 4000) }
  let qr = '';
  if (vis){
    try { await needQR() } catch (e) { w.close(); return toast('Could not load the QR code maker; try again') }
    const q = qrcode(0, 'M'); q.addData(url); q.make(); qr = q.createSvgTag({cellSize: radio ? 10 : 12, margin: 2}).replace('<svg ', '<svg style="max-width:100%;height:auto" ');
  }
  const v = EXTRAS.visitor || {}, hours = radio ? stnHours(st) : '';
  w.document.write(`<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><title>Light sign</title><body style="font-family:system-ui;text-align:center;padding:32px 16px;margin:0">
    <h1 style="font-size:min(${radio ? 44 : 54}px,10vw);margin:0">${esc(v.title || (radio ? 'Lights and music' : 'Pick the lights!'))}</h1>
    ${radio ? `<div id="fm" style="font-size:min(104px,15vw);font-weight:900;line-height:1.02;margin:18px 0 6px;letter-spacing:-.02em">Tune to ${esc(st.frequency)} FM</div>
    <p style="font-size:26px;margin:0 0 ${vis ? 20 : 8}px">📻 The music for the lights is on your car radio${hours ? `<br><span style="font-size:20px">${esc(hours)}</span>` : ''}</p>` : ''}
    ${vis ? `<p style="font-size:${radio ? 20 : 24}px">Scan with your phone camera and choose what the house does ✨${radio ? '<br>(or listen on your phone)' : ''}</p>
    <div id="qr" style="display:inline-block;padding:14px;border:6px solid #111;border-radius:24px">${qr}</div>` : ''}
    <p style="font-size:20px">${esc(v.message || '')}</p></body>`);
  w.document.close(); setTimeout(() => w.print(), 400);
}

// the Play card's player, now that this has loaded
$('stnCardP').innerHTML = STN_PLAYER; stnDraw();
