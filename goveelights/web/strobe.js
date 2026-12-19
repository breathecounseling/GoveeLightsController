/* strobe.js: the Strobe layer's safety limit in the effect creator, loaded when a Strobe
   layer is first shown in Create or the "fast strobe" banner is tapped, so opening the app
   stays light (the Strobe's settings come with the layer too: /api/effect?name=strobe_pro).
   app.html calls Strobe.panel(layer, card) at the top of How it looks and Strobe.safeAll()
   from the banner. It uses app.html's own globals ($, h, esc, post, toast,
   draft, EFX, ST, changed, openSheet, closeSheet, refresh, housePlayingDraft).

   Safe strobe (goveelights/effects_ext/strobe.py) keeps a strobe to 3 flashes a second
   unless the layer carries "unsafe_ok": true; the server enforces it whatever this page does.
   Here:
   - a line at the top of the Strobe's settings says which it is, with "Allow faster…" or
     "Make it safe";
   - when a change makes the strobe able to go over 3 a second (Flashes per second over 3,
     several flashes a beat, kicks or snares, timing randomness), a sheet explains the risk:
     "Keep it safe (3 a second)" or "I understand — let it go faster" (closing it any other
     way keeps it safe);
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
/* the layer's settings with the effect's defaults filled in */
function params(L){ const g = EFX[NAME], P = {}; (g ? g.params : []).forEach(p => P[p.name] = (L.params || {})[p.name] ?? p.default); return P }
/* the most flashes a second these settings can ask for (strobe.py most_per_second) */
function most(L){
  const P = params(L), moving = !!(L.mod && L.mod.rate), rate = moving ? 25 : +P.rate;
  if (P.sync === 'to the beat') return (PER_BEAT[P.per_beat] || 1) * bpm() / 60;
  if (P.sync === 'on kicks' || P.sync === 'on snares') return Infinity;
  const j = P.sync === 'free running' ? +P.jitter || 0 : 0;
  return rate / Math.max(.1, 1 - .9 * j);
}
const risky = L => most(L) > SAFE + 1e-9;
const allowed = L => !!(L.params && L.params.unsafe_ok === true);
/* why it can go fast, in a few words */
function why(L){
  const P = params(L);
  if (P.sync === 'on kicks') return 'it follows the kick drum, which can hit more than 3 times a second';
  if (P.sync === 'on snares') return 'it follows the snare, which can hit more than 3 times a second';
  if (P.sync === 'to the beat') return `${P.per_beat} flash${P.per_beat === '1' ? '' : 'es'} a beat at ${Math.round(bpm())} beats a minute is ${(most(L)).toFixed(1)} a second`;
  if (L.mod && L.mod.rate) return 'Flashes per second moves by itself and can go over 3';
  if (+P.jitter > 0 && +P.rate <= SAFE) return 'the timing randomness makes some gaps short enough to go over 3 a second';
  return `${(+P.rate).toFixed(1)} flashes a second`;
}
/* Keep it safe: the override off, and settings that would only be held back brought to 3 */
function keepSafe(L){
  L.params ||= {}; delete L.params.unsafe_ok;
  const P = params(L);
  if (P.sync === 'free running' || P.sync === 'on drops'){
    const j = P.sync === 'free running' ? +P.jitter || 0 : 0, top = Math.floor(SAFE * (1 - .9 * j) * 10) / 10;
    if (+P.rate > top) L.params.rate = Math.max(.2, top);
  } else if (P.sync === 'to the beat'){
    const ok = Object.entries(PER_BEAT).filter(([, f]) => f <= (PER_BEAT[P.per_beat] || 1) && f * bpm() / 60 <= SAFE).pop();
    if (ok) L.params.per_beat = ok[0];
  }
}
function warn(L){
  const el = h(`<div class="stwarn">
    <p><b>This strobe can flash more than 3 times a second</b> (${esc(why(L))}).</p>
    <ul><li>Fast flashing can cause <b>seizures</b> in people with photosensitive epilepsy, and <b>migraines</b> in others.</li>
      <li>Your house can be seen from the street: it can dazzle and <b>distract passing drivers</b>.</li>
      <li><b>Neighbours</b> see it through their windows.</li></ul>
    <p>Safe strobe keeps it to 3 flashes a second, skipping flashes when the music goes faster.</p>
    <button class="pri" data-a="safe">Keep it safe (3 a second)</button>
    <button class="bad" data-a="fast">I understand — let it go faster</button></div>`);
  el.querySelector('[data-a=safe]').onclick = () => { closeSheet(); keepSafe(L); changed(true); toast('Safe strobe: at most 3 flashes a second', 2500) };
  el.querySelector('[data-a=fast]').onclick = () => { closeSheet(); L.params ||= {}; L.params.unsafe_ok = true; changed(true); toast('Faster flashes allowed for this layer. "Make it safe" puts the limit back.', 3500) };
  openSheet('Fast strobe: a safety check', el);
}
/* the line at the top of the Strobe's settings, and the check after each change */
function panel(L, card){
  if (!card.isConnected) return;
  // the override is this line's and the sheet's, not a bare checkbox among the settings
  const ok = (EFX[NAME].params || []).find(p => p.name === 'unsafe_ok'), cb = ok && [...card.querySelectorAll('input[type=checkbox]')].find(i => i.getAttribute('aria-label') === ok.label);
  if (cb && cb.closest('.prm')) cb.closest('.prm').remove();
  const el = h('<div class="stsafe" role="status"></div>');
  const draw = () => {
    const fast = allowed(L), r = risky(L), m = most(L);
    el.classList.toggle('fast', fast && r);
    el.innerHTML = !fast ? `<span class="grow"><b><span aria-hidden="true">🛡</span> Safe strobe: on</b>At most 3 flashes a second.</span><button data-a="allow">Allow faster…</button>`
      : `<span class="grow"><b><span aria-hidden="true">⚠</span> Faster than 3 a second allowed</b>${r ? 'Up to ' + (m === Infinity ? 'what the drums do' : m.toFixed(1) + ' a second') + ', as fast as the lights can show.' : 'Not going over 3 a second with these settings.'}</span><button class="pri" data-a="safe">Make it safe</button>`;
    const b = el.querySelector('button');
    b.onclick = e => { e.stopPropagation(); if (b.dataset.a === 'allow') warn(L); else { keepSafe(L); changed(true); toast('Safe strobe: at most 3 flashes a second', 2500) } };
  };
  draw();
  const h2 = card.querySelector('h2'); card.insertBefore(el, h2 ? h2.nextSibling : card.firstChild);
  let was = risky(L);
  const check = () => setTimeout(() => {
    if (!card.isConnected) return;
    const now = risky(L);
    if (now && !was && !allowed(L) && !$('sheet').classList.contains('on')) warn(L);
    was = now; draw();
  }, 0);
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
window.Strobe = {panel, safeAll, risky, most, keepSafe};
})();
