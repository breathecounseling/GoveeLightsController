/* strobe.js: the Strobe layer's safety limit in the effect creator, loaded when a Strobe
   layer is first shown in Create or the "fast strobe" banner is tapped, so opening the app
   stays light (its settings are in /api/effects like every effect's; their help comes with
   Create's other long words, /api/effects?part=text).
   app.html calls Strobe.panel(layer, card) at the top of How it looks and Strobe.safeAll()
   from the banner. It uses app.html's own globals ($, h, esc, post, toast,
   draft, EFX, ST, changed, openSheet, closeSheet, refresh, housePlayingDraft).

   Safe strobe (goveelights/effects_ext/strobe.py) keeps a strobe to 3 flashes a second
   unless the layer carries "unsafe_ok": true; the server enforces it whatever this page does.
   Here:
   - a line at the top of the Strobe's settings says which it is, with "Allow faster…" or
     "Make it safe";
   - when a change makes the strobe able to go over 3 a second (Flashes per second over 3,
     several flashes a beat, kicks or snares, timing randomness, a brightness setting or an
     extra moving by itself faster than that, even when it was changed in Moves by itself),
     a sheet explains the risk, with how hard each flash hits (Intensity, a red flash):
     "Keep it safe (3 a second)", "Let it go faster, Intensity down to 40%" (for a strong
     flash) or "I understand — let it go faster"; closing it any other way keeps it safe
     and brings the setting back;
   - the banner's "Make it safe" takes the override off the house at once (and off this
     editor's copy when it is what the house plays). */
(() => {
'use strict';
const SAFE = 3, NAME = 'strobe_pro';
const PER_BEAT = {'1/4': .25, '1/2': .5, '1': 1, '2': 2, '4': 4};
const css = `
.stsafe{display:flex;align-items:center;gap:10px;flex-wrap:wrap;border:1px solid var(--line);border-radius:12px;padding:8px 10px;margin:0 0 10px;font-size:13.5px}
.stsafe .grow{flex:1;min-width:150px}
.stsafe b{display:block;font-size:14px}
.stsafe button{min-height:44px}
.stsafe.fast{border-color:var(--warn);background:#3a2d0b}
.stwarn p{margin:0 0 8px;font-size:14.5px}.stwarn ul{margin:0 0 6px;padding-left:20px;font-size:14px}.stwarn li{margin:4px 0}
.stwarn button{display:block;width:100%;min-height:48px;margin-top:10px}
`;
const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);

const bpm = () => (ST && ST.master && +ST.master.bpm) || 120;
/* settings that change how bright the house is (strobe.py BRIGHT): one moving faster than
   3 times a second is a strobe too */
const BRIGHT = ['intensity', 'duty', 'length_ms', 'attack', 'decay', 'bg_level', 'density', 'size', 'sections', '_opacity'];
const PER_BEAT_ORDER = ['1/4', '1/2', '1', '2', '4'];      // slowest first (not Object.keys: '1' would come first)
/* the layer's settings with the effect's defaults filled in */
function params(L){ const g = EFX[NAME], P = {}; (g ? g.params : []).forEach(p => P[p.name] = (L.params || {})[p.name] ?? p.default); return P }
const label = n => n === '_opacity' ? 'How strong' : (((EFX[NAME].params || []).find(p => p.name === n) || {}).label || n);
/* how many times a second a moving setting can swing (strobe.py mod_speed) */
function modSpeed(m){
  if (!m || m.enabled === false) return 0;
  if (m.source && m.source !== 'lfo') return Infinity;
  return m.sync ? bpm() / 60 / Math.max(1e-6, +(m.beats ?? 4)) : Math.abs(+(m.rate ?? .2));
}
/* the fastest thing that moves the brightness by itself: {what, speed}, or null */
function mover(L){
  let best = null;
  const see = (what, speed) => { if (speed > SAFE + 1e-9 && (!best || speed > best.speed)) best = {what, speed} };
  BRIGHT.forEach(n => { if (L.mod && L.mod[n]) see(label(n) + ' moves by itself', modSpeed(L.mod[n])) });
  (L.fx || []).forEach(u => { if (!u || u.enabled === false) return;
    if (u.type === 'strobe') see('the Strobe extra flashes the layer', u.mod && u.mod.rate ? 25 : +((u.params || {}).rate ?? 4));
    Object.values(u.mod || {}).forEach(m => see('an extra moves by itself', modSpeed(m))) });
  return best;
}
/* the most flashes a second these settings can ask for (strobe.py most_per_second) */
function speed(L){
  const P = params(L), moving = !!(L.mod && L.mod.rate), rate = moving ? 25 : +P.rate;
  if (P.sync === 'to the beat') return (PER_BEAT[P.per_beat] || 1) * bpm() / 60;
  if (P.sync === 'on kicks' || P.sync === 'on snares') return Infinity;
  const j = P.sync === 'free running' ? +P.jitter || 0 : 0;
  return rate / Math.max(.1, 1 - .9 * j);
}
function most(L){ const m = mover(L); return Math.max(speed(L), m ? m.speed : 0) }
const risky = L => most(L) > SAFE + 1e-9;
const allowed = L => !!(L.params && L.params.unsafe_ok === true);
/* why it can go fast, in a few words */
function why(L){
  const P = params(L);
  if (speed(L) <= SAFE + 1e-9){ const m = mover(L); if (m) return m.what + (m.speed === Infinity ? ', with the music' : `, ${m.speed.toFixed(1)} times a second`) }
  if (P.sync === 'on kicks') return 'it follows the kick drum, which can hit more than 3 times a second';
  if (P.sync === 'on snares') return 'it follows the snare, which can hit more than 3 times a second';
  if (P.sync === 'to the beat') return `${P.per_beat} flash${P.per_beat === '1' ? '' : 'es'} a beat at ${Math.round(bpm())} beats a minute is ${speed(L).toFixed(1)} a second`;
  if (L.mod && L.mod.rate) return 'Flashes per second moves by itself and can go over 3';
  if (+P.jitter > 0 && +P.rate <= SAFE) return 'the timing randomness makes some gaps short enough to go over 3 a second';
  return `${(+P.rate).toFixed(1)} flashes a second`;
}
/* how hard each flash hits: Intensity, the flash colour against the background */
const rgb = hx => { const n = parseInt(String(hx || '#ffffff').slice(1), 16) || 0; return [(n >> 16 & 255) / 255, (n >> 8 & 255) / 255, (n & 255) / 255] };
function hit(L){
  const P = params(L), cols = (Array.isArray(P.colors) && P.colors.length ? P.colors : ['#ffffff']).map(rgb),
    i = Math.max(0, Math.min(1, +P.intensity)), bg = Math.max(...rgb(P.background)) * Math.max(0, Math.min(1, +P.bg_level));
  const strong = Math.max(...cols.map(c => Math.max(...c))) * i - bg,
    red = P.color_mode !== 'rainbow' ? cols.some(c => c[0] > .6 && c[1] < .3 && c[2] < .3) && i > .3 : i > .3;
  return {i, strong, red};
}
function hitText(L){
  const x = hit(L), pc = Math.round(x.i * 100) + '%';
  const s = x.strong > .6 ? `Each flash is strong: Intensity ${pc}, against ${x.strong > .9 ? 'a dark' : 'a dim'} background.`
    : x.strong > .3 ? `Each flash is medium: Intensity ${pc}.` : `Each flash is soft: Intensity ${pc}, close to the background.`;
  return s + (x.red ? ' <b>Red flashes</b> are the most likely to set off a seizure.' : '');
}
/* Keep it safe: the override off, and settings that would only be held back brought to 3.
   Returns true when something changed. */
function keepSafe(L){
  const was = JSON.stringify(L.params || {});
  L.params ||= {}; delete L.params.unsafe_ok;
  const P = params(L);
  if (P.sync === 'free running' || P.sync === 'on drops'){
    const j = P.sync === 'free running' ? +P.jitter || 0 : 0, top = Math.floor(SAFE * (1 - .9 * j) * 10) / 10;
    if (+P.rate > top) L.params.rate = Math.max(.2, top);
  } else if (P.sync === 'to the beat'){
    const want = PER_BEAT[P.per_beat] || 1, ok = PER_BEAT_ORDER.filter(n => PER_BEAT[n] <= want && PER_BEAT[n] * bpm() / 60 <= SAFE).pop();
    if (ok) L.params.per_beat = ok;
  }
  return JSON.stringify(L.params) !== was;
}
const safeToast = () => toast('Safe strobe: at most 3 flashes a second', 2500);
function warn(L){
  const r = risky(L), strong = hit(L).i > .5 && hit(L).strong > .3;
  const lead = r ? `<p><b>This strobe can flash more than 3 times a second</b> (${esc(why(L))}).</p>`
    : `<p><b>Allowing more than 3 flashes a second</b> lets this strobe go faster when you raise it (now ${esc(why(L))}).</p>`;
  const el = h(`<div class="stwarn">${lead}
    <p>${hitText(L)}</p>
    <ul><li>Fast flashing can cause <b>seizures</b> in people with photosensitive epilepsy, and <b>migraines</b> in others. Bright, hard flashes are worse than soft ones.</li>
      <li>Your house can be seen from the street: it can dazzle and <b>distract passing drivers</b>.</li>
      <li><b>Neighbours</b> see it through their windows.</li></ul>
    <p>Safe strobe keeps it to 3 flashes a second, skipping flashes when the music goes faster, and keeps the brightness from flickering faster than that.</p>
    <button class="pri" data-a="safe">Keep it safe (3 a second)</button>
    ${strong ? '<button data-a="soft">Let it go faster, Intensity down to 40%</button>' : ''}
    <button class="bad" data-a="fast">I understand — let it go faster</button></div>`);
  let done = false;
  const head = $('sheet').querySelector('h3 button');
  const fast = (soft) => { done = true; closeSheet(); L.params ||= {}; L.params.unsafe_ok = true; if (soft) L.params.intensity = Math.min(+params(L).intensity, .4); seen.set(L, risky(L)); changed(true);
    toast('Faster flashes allowed for this layer. "Make it safe" puts the limit back.', 3500) };
  el.querySelector('[data-a=safe]').onclick = () => { done = true; closeSheet(); keepSafe(L); seen.set(L, risky(L)); changed(true); safeToast() };
  el.querySelector('[data-a=fast]').onclick = () => fast(false);
  const sb = el.querySelector('[data-a=soft]'); if (sb) sb.onclick = () => fast(true);
  openSheet('Fast strobe: a safety check', el);
  // closing it any other way (tapping outside, the header button, another screen) keeps it safe,
  // and the slider comes back too, so the line and the slider agree
  if (head){ head.dataset.was = head.textContent; head.textContent = 'Keep it safe' }
  const mo = new MutationObserver(() => {
    if ($('sheet').classList.contains('on') && el.isConnected) return;
    mo.disconnect(); if (head && head.dataset.was){ head.textContent = head.dataset.was; delete head.dataset.was }
    if (done) return; done = true;
    const ch = keepSafe(L); seen.set(L, risky(L)); if (ch) changed(true); safeToast();
  });
  mo.observe($('sheet'), {attributes: true, attributeFilter: ['class'], childList: true, subtree: true});
}
/* what each layer last looked like to the check: a change made outside the settings card
   (Moves by itself, an extra) is caught when the card is drawn again */
const seen = new WeakMap();
/* the line at the top of the Strobe's settings, and the check after each change */
function panel(L, card){
  if (!card.isConnected) return;
  // the override is this line's and the sheet's, not a bare checkbox among the settings
  const ok = (EFX[NAME].params || []).find(p => p.name === 'unsafe_ok'), cb = ok && [...card.querySelectorAll('input[type=checkbox]')].find(i => i.getAttribute('aria-label') === ok.label);
  if (cb && cb.closest('.prm')) cb.closest('.prm').remove();
  const el = h('<div class="stsafe" role="status"></div>');
  const draw = () => {
    const fast = allowed(L), r = risky(L), m = most(L), pc = Math.round(hit(L).i * 100);
    el.classList.toggle('fast', fast && r);
    el.innerHTML = !fast ? `<span class="grow"><b><span aria-hidden="true">🛡</span> Safe strobe: on</b>At most 3 flashes a second.</span><button data-a="allow">Allow faster…</button>`
      : `<span class="grow"><b><span aria-hidden="true">⚠</span> Faster than 3 a second allowed</b>${r ? 'Up to ' + (m === Infinity ? 'what the music does' : m.toFixed(1) + ' a second') + `, at Intensity ${pc}%.` : 'Not going over 3 a second with these settings.'}</span><button class="pri" data-a="safe">Make it safe</button>`;
    const b = el.querySelector('button');
    b.onclick = e => { e.stopPropagation(); if (b.dataset.a === 'allow') warn(L); else { keepSafe(L); changed(true); safeToast() } };
  };
  draw();
  const h2 = card.querySelector('h2'); card.insertBefore(el, h2 ? h2.nextSibling : card.firstChild);
  // a new risk is remembered only once the warning has been shown and answered (warn() records
  // it): a redraw while another sheet is open (Moves by itself) leaves it for the next look
  const look = () => {
    const now = risky(L), was = seen.has(L) ? seen.get(L) : now;
    if (now && !was && !allowed(L)){ if (!$('sheet').classList.contains('on')) warn(L); return }
    seen.set(L, now);
  };
  look();
  const check = () => setTimeout(() => { if (!card.isConnected) return; look(); draw() }, 0);
  card.addEventListener('change', check); card.addEventListener('click', check);
}
/* the banner's "Make it safe": the house now, and this editor's copy when the house plays it */
async function safeAll(){
  const r = await post('strobe/safe');
  if (r && draft && typeof housePlayingDraft === 'function' && housePlayingDraft(ST.playing)){
    let n = 0; draft.layers.forEach(L => { if (L.effect === NAME && allowed(L)){ delete L.params.unsafe_ok; n++ } });
    if (n) changed(true);
  }
  if (r) toast('Safe strobe: at most 3 flashes a second. A saved look keeps its own setting until you change it in Create.', 4000);
  refresh();
}
window.Strobe = {panel, safeAll, risky, most, keepSafe, why};
})();
