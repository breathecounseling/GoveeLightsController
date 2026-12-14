/* timeline.js: time and choreography in the effect creator, loaded when Create first shows a
   layer (or Shows first shows a show), so opening the app stays light. app.html calls
   TL.when(layer, card) for the "When it plays" section and TL.cues(box) for a show's cues.
   It uses app.html's own globals ($, h, esc, opt, get, post, toast, draft, sel, EFX, LAYOUT,
   ST, LS, edit, commit, changed, renderEditor, renderPanel, modSheet, modDesc, fitHouse,
   paintHouse, nearBulb, tgtIdx, tgtName, fxName, lastHex, listenToggle, shCur, …).

   What it adds:
   - When it plays (each layer): starts at / when another layer arrives, fades in over, then
     stays, fades out over, and the whole scene repeating every so long (scene.py "life",
     "length_s"); ▶ Watch from the start.
   - A timeline strip over the layer chips (once something has a time): one bar per layer,
     drag it to move when the layer starts; a line shows where the house is now.
   - The Path layer's route: tap the parts of the house in the order the light goes.
   - ∿ next to How strong: the layer's strength moves by itself or with the music.
   - A Music card: 🎤 Listen, ♪ Pretend music (120 bpm) and a three-bar meter.
   - Shows: each cue can play on one part of the house only, and ▶ From here plays the show
     from that cue. */
(() => {
'use strict';
const css = `
#tlStrip{padding:10px 12px}
#tlStrip .tlhead{display:flex;align-items:center;gap:8px;margin-bottom:6px}
#tlStrip .tlhead b{font-size:14px}#tlStrip .tlhead .dim{font-size:12px;flex:1}
.tlrows{position:relative}
.tlrow{display:flex;align-items:center;gap:8px;min-height:44px}
.tlrow .tln{flex:none;width:74px;font-size:12px;color:var(--dim);line-height:1.25}
.tlrow .tln b,.tlrow .tln small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:400}
.tlrow .tln small{font-size:10.5px}
.tlrow.sel .tln{color:var(--text)}.tlrow.sel .tln b{font-weight:600}
.tltrack{position:relative;flex:1;height:44px;background:var(--p2);border-radius:8px;touch-action:pan-y}
.tlbar{position:absolute;top:0;bottom:0;border:8px solid transparent;border-left:0;border-right:0;background-clip:padding-box!important;border-radius:14px;min-width:6px;cursor:grab;outline-offset:2px}
.tlbar::after{content:'';position:absolute;top:-8px;bottom:-8px;left:-19px;right:-19px}
.tlrow.sel .tlbar{box-shadow:inset 0 0 0 2px var(--blue)}
.tlcur{position:absolute;top:0;bottom:0;width:2px;background:var(--warn);pointer-events:none;left:0}
.tlticks{position:relative;height:14px;font-size:10.5px;color:var(--dim);margin-left:82px}
.tlticks span{position:absolute;top:0;transform:translateX(-50%);white-space:nowrap}
.tlticks span:first-child{transform:none}.tlticks span.end{transform:translateX(-100%)}
.tlnever{font-size:13px;color:var(--warn);margin:8px 0 0}
.tlwhen .grp{margin-top:10px}
.tlwhen .tgt{display:flex;flex-wrap:wrap;gap:6px}
.tlwhen .chip{min-width:52px}
.tlsum{font-size:13px;margin:0 0 6px}
.tlroute{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}
.tlroute .chip b{color:var(--warn);margin-right:4px}
.tlmod{display:flex;align-items:center;gap:8px;width:100%;margin-top:6px;text-align:left;font-size:13px}
.tlmod span{flex:1;color:var(--dim)}.tlmod.on span{color:var(--mod)}
#edMusic .emrow{display:flex;gap:8px}#edMusic .emrow button{flex:1}
#edMusic button[aria-pressed=true]{background:#1e3a5f;border-color:var(--blue)}
.emeter{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:10px}
.emeter div{display:flex;flex-direction:column;gap:3px;font-size:11.5px;color:var(--dim)}
.emeter i{display:block;height:10px;border-radius:5px;background:var(--p3);overflow:hidden;position:relative}
.emeter i b{position:absolute;left:0;top:0;bottom:0;width:0;background:var(--acc);transition:width .08s linear}
.emeter div:nth-child(2) i b{background:var(--blue)}.emeter div:nth-child(3) i b{background:var(--warn)}
.cueon{display:flex;align-items:center;gap:6px}
.cueon select{flex:1;min-height:44px}
button.sm.cuego{min-height:44px;white-space:nowrap}
.cuero .cuego{margin-left:auto;flex:none}
`;
const S = {inited: false, tgt: new WeakMap(), anchor: null, raf: 0, meterBusy: false, meterAt: 0, drag: null};
const OPA = {name: '_opacity', label: 'How strong', kind: 'number', min: 0, max: 1};
const START = [[0, 'At once'], [2, '2 s'], [5, '5 s'], [10, '10 s'], [30, '30 s']];
const FADES = [[0, 'Straight on'], [2, '2 s'], [5, '5 s'], [10, '10 s'], [30, '30 s']];
const HOLDS = [[null, 'For good'], [5, '5 s'], [10, '10 s'], [30, '30 s'], [60, '1 min']];
const OUTS = [[0, 'Straight off'], [2, '2 s'], [5, '5 s'], [10, '10 s']];
const LOOPS = [[null, "Doesn't repeat"], [30, '30 s'], [60, '1 min'], [120, '2 min'], [300, '5 min']];
const secs = v => v == null ? '' : v >= 60 && v % 60 === 0 ? `${v / 60} min` : `${+(+v).toFixed(1)} s`;
const num = (v, d = 0) => Number.isFinite(+v) && v !== null && v !== '' ? +v : d;
const isPath = L => !!(EFX[L.effect] && EFX[L.effect].params.some(p => p.kind === 'route'));
const pval = (L, n) => { const p = (EFX[L.effect] || {params: []}).params.find(q => q.name === n); return (L.params || {})[n] ?? (p && p.default) };

// ------------------------------------------------------------------ the timeline, as scene.py works it out
/* Seconds from layer i's start until it arrives: a Path at the end of its route, any other
   layer when it has faded in. */
const arrives = i => { const L = draft.layers[i]; return isPath(L) ? num(pval(L, 'travel_s'), 8) : num((L.life || {}).fade_in_s) };
function starts(){
  const n = draft.layers.length, out = {}, busy = new Set();
  const st = i => { if (i in out) return out[i];
    const life = draft.layers[i].life || {}, a = life.after; let s = num(life.start_s);
    if (Number.isInteger(a) && a >= 0 && a < n && a !== i && !busy.has(i)){ busy.add(i); const sa = st(a); s += sa + arrives(a); busy.delete(i) }
    return out[i] = s };
  return draft.layers.map((_, i) => st(i));
}
/* Does layer j wait (directly or round a chain) for layer i? (Then i can't wait for j.) */
function waitsFor(j, i, seen = new Set()){
  const a = (draft.layers[j].life || {}).after;
  if (!Number.isInteger(a) || seen.has(j)) return false;
  seen.add(j); return a === i || (a >= 0 && a < draft.layers.length && waitsFor(a, i, seen));
}
/* A life at its defaults is no life: "always on" is no "life" key at all (the saved look
   stays exactly as before). */
function tidy(L){
  const f = L.life; if (!f) return;
  if (!num(f.start_s)) delete f.start_s;
  if (!num(f.fade_in_s)) delete f.fade_in_s;
  if (f.hold_s == null) { delete f.hold_s; delete f.fade_out_s }
  else if (!num(f.fade_out_s)) delete f.fade_out_s;
  if (!Number.isInteger(f.after)) delete f.after;
  if (!Object.keys(f).length) delete L.life;
}
const setLife = (L, kv) => { L.life = {...(L.life || {}), ...kv}; tidy(L) };
/* "after" is a layer's place in the list: keep it pointing at the same layer when layers are
   moved, copied or deleted (layer objects keep their identity through ⋯ Move / Delete). */
function fixAfter(){
  if (!draft) return false;
  let moved = false;
  draft.layers.forEach((L, i) => {
    const a = L.life && L.life.after;
    if (!Number.isInteger(a)) return;
    const T = S.tgt.get(L);
    if (T){ const k = draft.layers.indexOf(T);
      if (k < 0 || k === i){ delete L.life.after; tidy(L); moved = true }
      else if (k !== a){ L.life.after = k; moved = true } }
  });
  draft.layers.forEach(L => { const a = L.life && L.life.after; if (Number.isInteger(a) && draft.layers[a]) S.tgt.set(L, draft.layers[a]); else S.tgt.delete(L) });
  return moved;
}
/* ⋯ Copy this layer (before the copy goes in): the copy waits for the same layer as the
   original, wherever the insert moves it. */
function copied(L, C){
  const a = L.life && L.life.after, T = S.tgt.get(L) || (Number.isInteger(a) ? draft.layers[a] : null);
  if (T && T !== L) S.tgt.set(C, T);
}
const used = () => !!draft && (draft.length_s != null || draft.layers.some(L => L.life));
function sayLife(L, i){
  const f = L.life; if (!f) return 'Always on, from the moment the look starts.';
  const st = starts()[i], a = f.after;
  const from = Number.isInteger(a) && draft.layers[a] ? `${num(f.start_s) ? secs(num(f.start_s)) + ' after ' : 'When '}${fxName(draft.layers[a])} ${isPath(draft.layers[a]) ? 'arrives' : 'is in'}`
    : st ? `At ${secs(st)}` : 'At once';
  const fi = num(f.fade_in_s), how = fi ? `, comes in over ${secs(fi)}` : '';
  const stay = f.hold_s == null ? ', then stays' : `, stays ${secs(f.hold_s)}${num(f.fade_out_s) ? `, goes over ${secs(num(f.fade_out_s))}` : ', then goes'}`;
  return `${from}${how}${stay}.`;
}

/* A layer the repeat cuts off: it starts at or after the loop goes back to 0 (it never
   shows), or it is still coming in then (it never shows fully). '' when it is fine. */
function neverShows(i){
  const len = draft.length_s; if (!len) return '';
  const s = starts()[i], fi = num((draft.layers[i].life || {}).fade_in_s);
  if (s >= len) return `This starts at ${secs(s)}, but the look repeats every ${secs(len)}, so it never shows. Start it earlier, or let the look repeat later.`;
  if (s + fi > len) return `This is still coming in when the look repeats (every ${secs(len)}), so it never shows fully. Start it earlier, bring it in faster, or let the look repeat later.`;
  return '';
}
/* The strip's name for layer i: its effect, and its number and part, so layers with the same
   effect can be told apart. */
const whereName = L => { const t = L.target; return !t || t === 'all' ? 'everywhere' : Array.isArray(t) ? t.map(tgtName).join(', ') : tgtName(t) };
/* Tick marks at round numbers of seconds (0, 5, 10, … rather than quarters). */
function ticks(T){
  const step = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1200].find(v => T / v <= 5) || Math.ceil(T / 5);
  const out = []; for (let v = 0; v <= T + 1e-9; v += step) out.push(v);
  return out;
}

// ------------------------------------------------------------------ When it plays
function chips(box, label, items, isOn, pick){
  box.appendChild(h(`<div class="grp">${esc(label)}</div>`));
  const row = h('<div class="tgt" role="group"></div>'); row.setAttribute('aria-label', label);
  items.forEach(([v, t]) => { const on = isOn(v), b = h(`<button class="chip ${on ? 'on' : ''}" aria-pressed="${on}">${esc(t)}</button>`);
    b.onclick = () => { if (!isOn(v)) edit(() => pick(v)) }; row.appendChild(b) });
  box.appendChild(row); return row;
}
function slider(box, label, v, max, set){
  const el = h(`<div class="prm"><div class="top"><span class="lbl">${esc(label)}</span><output>${secs(v)}</output></div><input type="range" min="0" max="${max}" step="0.5" value="${v}"></div>`);
  const r = el.querySelector('input'); r.setAttribute('aria-label', label);
  r.oninput = () => { el.querySelector('output').textContent = secs(+r.value); set(+r.value); changed(); drawStrip() };
  r.onchange = () => { commit(); renderPanel() };
  box.appendChild(el);
}
function when(L, card){
  init();
  if (fixAfter()) changed();
  const i = draft.layers.indexOf(L); if (i < 0) return;
  card.classList.add('tlwhen');
  const f = L.life || {};
  if (isPath(L)) routePanel(L, card);
  card.appendChild(h(`<p class="tlsum" aria-live="polite">${esc(sayLife(L, i))}</p>`));
  const after = Number.isInteger(f.after);
  const others = draft.layers.map((M, j) => [M, j]).filter(([M, j]) => j !== i && !waitsFor(j, i));
  chips(card, 'Starts', [...START.map(([v, t]) => [v, t]), ...others.map(([M, j]) => [`a${j}`, `When ${fxName(M)}${draft.layers.filter(x => fxName(x) === fxName(M)).length > 1 ? ' ' + (j + 1) : ''} ${isPath(M) ? 'arrives' : 'is in'}`])],
    v => typeof v === 'string' ? after && f.after === +v.slice(1) : !after && num(f.start_s) === v,
    v => typeof v === 'string' ? setLife(L, {after: +v.slice(1), start_s: 0}) : setLife(L, {after: null, start_s: v}));
  chips(card, 'Comes in over', FADES, v => num(f.fade_in_s) === v, v => setLife(L, {fade_in_s: v}));
  chips(card, 'Then stays', HOLDS, v => (f.hold_s ?? null) === v, v => setLife(L, {hold_s: v, ...(v != null && f.fade_out_s == null ? {fade_out_s: 2} : {})}));
  if (f.hold_s != null) chips(card, 'Then goes over', OUTS, v => num(f.fade_out_s) === v, v => setLife(L, {fade_out_s: v}));
  // the sliders are made when Exact times opens (a closed one holds none)
  const ex = keepOpen(h('<details class="edmore"><summary>Exact times</summary></details>'), 'tlexact');
  const exact = () => { if (!ex.open || ex.querySelector('.prm')) return;
    slider(ex, after ? 'Then waits' : 'Starts at', num(f.start_s), 300, v => setLife(L, {start_s: v}));
    slider(ex, 'Comes in over', num(f.fade_in_s), 120, v => setLife(L, {fade_in_s: v}));
    if (f.hold_s != null){ slider(ex, 'Then stays', num(f.hold_s), 600, v => setLife(L, {hold_s: v})); slider(ex, 'Then goes over', num(f.fade_out_s), 120, v => setLife(L, {fade_out_s: v})) } };
  ex.addEventListener('toggle', exact); exact();
  card.appendChild(ex);
  const row = h(`<div class="edrow2"><button class="pri" data-a="play"><span aria-hidden="true">▶</span> Watch from the start</button>${L.life ? '<button data-a="always">Always on</button>' : ''}</div>`);
  row.querySelector('[data-a="play"]').onclick = fromStart;
  const al = row.querySelector('[data-a="always"]'); if (al) al.onclick = () => edit(() => { delete L.life });
  card.appendChild(row);
  chips(card, 'The whole look repeats', LOOPS, v => (draft.length_s ?? null) === v, v => { if (v == null) delete draft.length_s; else draft.length_s = v });
  card.appendChild(h('<p class="help">Repeating starts every layer\'s times again from the beginning, like a loop.</p>'));
  const never = neverShows(i); if (never) card.appendChild(h(`<p class="tlnever" role="status">${esc(never)}</p>`));
  opacityButton(L);
  drawStrip();
}
/* ∿ next to How strong (in Advanced): the layer's strength moves by itself or with the music. */
function opacityButton(L){
  const r = document.querySelector('#ed-how input[aria-label="How strong"]'); if (!r) return;
  const prm = r.closest('.prm'); if (!prm || prm.querySelector('.tlmod')) return;
  const m = (L.mod || {})._opacity;
  const b = h(`<button class="tlmod ${m ? 'on' : ''}"><b aria-hidden="true">∿</b><span>${m ? 'Moves by itself: ' + esc(modDesc(m)) : 'Make it move by itself or with the music'}</span>›</button>`);
  b.setAttribute('aria-label', m ? `How strong moves by itself: ${modDesc(m)}. Change it` : 'Make How strong move by itself or with the music');
  b.onclick = () => { L.mod ||= {}; modSheet(L, OPA) };
  prm.appendChild(b);
}
/* ▶ Watch from the start: the same scene, its timeline back at 0. */
async function fromStart(){
  const r = await post('scene', {scene: draft, id: draftId, restart: true});
  if (r){ if (r.cost_ms != null) lastSceneCost = r; S.anchor = {t: 0, at: performance.now(), len: draft.length_s || null}; toast('From the start') }
  drawStrip();
}

// ------------------------------------------------------------------ the Path's route
function routePanel(L, card){
  const route = () => [].concat(pval(L, 'route') || []);
  card.appendChild(h('<div class="edsub">The route</div>'));
  card.appendChild(h('<p class="help" style="margin-top:0">Tap the parts of the house in the order the light should go. Tap the same part again for more of the house there.</p>'));
  const c = h('<canvas class="edmap" role="img"></canvas>'); c.setAttribute('aria-label', 'Your house. Tap the parts in order to make the route');
  card.appendChild(c);
  const list = h('<div class="tlroute" role="list" aria-label="The route, in order"></div>'); card.appendChild(list);
  const rt = route();
  if (!rt.length) list.appendChild(h('<p class="help" style="margin:0">No route yet: the light goes along the whole house.</p>'));
  rt.forEach((n, k) => { const b = h(`<button class="chip" role="listitem" aria-pressed="true"><b>${k + 1}</b>${esc(tgtName(n))} ✕</button>`);
    b.setAttribute('aria-label', `Step ${k + 1}: ${tgtName(n)}. Take it off the route`);
    b.onclick = () => edit(() => { const a = route(); a.splice(k, 1); L.params.route = a }); list.appendChild(b) });
  const row = h('<div class="edrow2 tlrp"><button data-a="last">Take off the last</button><button data-a="clear">Start again</button></div>');
  row.querySelector('[data-a="last"]').disabled = !rt.length; row.querySelector('[data-a="clear"]').disabled = !rt.length;
  row.querySelector('[data-a="last"]').onclick = () => edit(() => { L.params.route = route().slice(0, -1) });
  row.querySelector('[data-a="clear"]').onclick = () => edit(() => { L.params.route = [] });
  card.appendChild(row);
  const d = keepOpen(h('<details class="edmore tlrp"><summary>Add from the list</summary><div class="tgt" style="margin:6px 0"></div></details>'), 'tlroute');
  LAYOUT.targets.forEach(n => { const b = h(`<button class="chip" aria-pressed="false">+ ${esc(tgtName(n))}</button>`);
    b.onclick = () => edit(() => { L.params.route = [...route(), n] }); d.querySelector('.tgt').appendChild(b) });
  card.appendChild(d);
  // tap: the smallest part there; the same part as the last step again: the next bigger one instead
  c.addEventListener('click', e => { const g = c._g, i = nearBulb(g, e, c); if (i < 0) return;
    const cands = LAYOUT.targets.filter(n => tgtIdx(n).includes(i)).sort((a, b) => tgtIdx(a).length - tgtIdx(b).length);
    if (!cands.length) return;
    const a = route(), last = a[a.length - 1], k = cands.indexOf(last);
    edit(() => { if (k >= 0) a[a.length - 1] = cands[(k + 1) % cands.length]; else a.push(cands[0]); L.params.route = a });
    toast(`${tgtName(route()[route().length - 1])} is step ${route().length}`) });
  const draw = () => { if (!c.isConnected) return; const on = new Set(); route().forEach(n => tgtIdx(n).forEach(i => on.add(i)));
    paintHouse(c, c._g, lastHex, route().length ? on : null) };
  requestAnimationFrame(() => { const [x0, y0, x1, y1] = LAYOUT.bounds, W = c.clientWidth || 300;
    c._g = fitHouse(c, Math.max(120, Math.min(200, (y1 - y0) * 2.2 * (W - 20) / Math.max(1, x1 - x0) + 20))); draw();
    const tick = () => { if (!c.isConnected) return; draw(); setTimeout(() => requestAnimationFrame(tick), 250) }; tick() });
}

// ------------------------------------------------------------------ the timeline strip
function total(st){
  if (draft.length_s) return draft.length_s;
  let end = 20;
  draft.layers.forEach((L, i) => { const f = L.life || {}; const e = st[i] + num(f.fade_in_s) + (f.hold_s != null ? num(f.hold_s) + num(f.fade_out_s) : 10);
    end = Math.max(end, e + 2); if (isPath(L)) end = Math.max(end, st[i] + arrives(i) + 2) });
  return Math.ceil(end / 5) * 5;
}
function drawStrip(){
  let box = $('tlStrip'); if (!box) return;
  if (!used()){ box.hidden = true; return }
  box.hidden = false;
  const st = starts(), T = total(st), n = draft.layers.length;
  const rows = box.querySelector('.tlrows'); rows.innerHTML = '';
  [...draft.layers.keys()].reverse().forEach(i => {
    const L = draft.layers[i], f = L.life || {}, s = st[i], fi = num(f.fade_in_s), forever = f.hold_s == null;
    const end = forever ? T : Math.min(T, s + fi + num(f.hold_s) + num(f.fade_out_s));
    const pc = x => Math.max(0, Math.min(100, x / T * 100));
    const left = pc(s), width = Math.max(1.5, pc(end) - left), len = Math.max(0.001, end - s);
    const a = Math.min(100, fi / len * 100), b = forever ? 100 : Math.max(a, 100 - num(f.fade_out_s) / len * 100);
    const col = L.enabled === false ? '96,104,118' : '96,165,250';
    const bg = `linear-gradient(90deg,rgba(${col},.15) 0%,rgba(${col},.9) ${a}%,rgba(${col},.9) ${b}%,rgba(${col},${forever ? .9 : .15}) 100%)`;
    const never = neverShows(i);
    const row = h(`<div class="tlrow ${i === sel ? 'sel' : ''}"><span class="tln"><b>${esc(fxName(L))}</b><small>${i + 1} · ${esc(whereName(L))}</small></span><div class="tltrack"><div class="tlbar" role="slider" tabindex="0" style="left:${Math.min(left, 100 - width)}%;width:${width}%;background:${never && s >= draft.length_s ? 'repeating-linear-gradient(90deg,var(--warn) 0 3px,transparent 3px 6px)' : bg}"></div></div></div>`);
    const bar = row.querySelector('.tlbar');
    bar.setAttribute('aria-label', `Layer ${i + 1} of ${n}, ${fxName(L)} ${whereName(L) === 'everywhere' ? 'everywhere' : 'on ' + whereName(L)}: starts at ${secs(s)}${never && s >= draft.length_s ? ', after the look repeats, so it never shows' : ''}. Drag, or use the arrow keys, to move it`);
    bar.setAttribute('aria-valuemin', 0); bar.setAttribute('aria-valuemax', T); bar.setAttribute('aria-valuenow', s);
    bar.setAttribute('aria-valuetext', `starts at ${secs(s)}`);
    bar.onkeydown = e => { const d = e.key === 'ArrowRight' ? 0.5 : e.key === 'ArrowLeft' ? -0.5 : 0; if (!d) return; e.preventDefault();
      edit(() => setLife(L, {start_s: Math.max(0, num(f.start_s) + d)})) };
    const track = row.querySelector('.tltrack');
    track.addEventListener('pointerdown', e => {
      const onBar = e.target === bar;
      S.drag = {i, x: e.clientX, w: track.clientWidth || 1, s0: num(f.start_s), moved: false, onBar};
      if (onBar) bar.setPointerCapture(e.pointerId);
    });
    bar.addEventListener('pointermove', e => { const d = S.drag; if (!d || d.i !== i || !d.onBar) return;
      const ds = (e.clientX - d.x) / d.w * T; if (Math.abs(e.clientX - d.x) > 4) d.moved = true; if (!d.moved) return;
      const v = Math.max(0, Math.round((d.s0 + ds) * 2) / 2);
      if (v === num((L.life || {}).start_s)) return;
      // live on the house as the finger moves; the bar moves in place (rebuilding the strip
      // now would drop the finger's hold on it)
      setLife(L, {start_s: v}); push(); commitSoon();
      const ns = starts()[i]; bar.style.left = Math.max(0, Math.min(100, ns / T * 100)) + '%';
      bar.setAttribute('aria-valuenow', ns); bar.setAttribute('aria-valuetext', `starts at ${secs(ns)}`) });
    const up = () => { const d = S.drag; S.drag = null; if (!d || d.i !== i) return;
      if (d.moved){ commit(); renderPanel(); toast(`${fxName(L)} starts at ${secs(starts()[i])}`) }
      else if (sel !== i){ sel = i; renderEditor() } };
    track.addEventListener('pointerup', up); track.addEventListener('pointercancel', () => { S.drag = null });
    rows.appendChild(row);
  });
  rows.appendChild(h('<div class="tlcur" aria-hidden="true"></div>'));
  const tk = ticks(T);
  box.querySelector('.tlticks').innerHTML = tk.map(v => `<span ${Math.abs(v - T) < 1e-9 && v ? 'class="end" ' : ''}style="left:${v / T * 100}%">${secs(v)}</span>`).join('');
  box.querySelector('.tlhead .dim').textContent = draft.length_s ? `repeats every ${secs(draft.length_s)}` : 'from when the look starts';
  cursor();
}
/* The line on the strip: where the house is on the timeline (from /api/status, or the last
   ▶ Watch from the start), moving on by itself between updates. */
function cursor(){
  const box = $('tlStrip'); if (!box || box.hidden) return;
  const tl = ST.timeline;
  if (tl && tl.timeline_s != null && tl !== S.stT){ S.stT = tl; S.anchor = {t: tl.timeline_s, at: performance.now(), len: tl.length_s} }
  const cur = box.querySelector('.tlcur'), track = box.querySelector('.tltrack'); if (!cur || !track || !S.anchor) return;
  const T = total(starts()); let t = S.anchor.t + (performance.now() - S.anchor.at) / 1000;
  if (S.anchor.len) t %= S.anchor.len;
  const x0 = track.offsetLeft, w = track.clientWidth;
  cur.style.left = (x0 + Math.min(1, t / T) * w) + 'px';
  $('tlNow').textContent = t > T ? `past ${secs(T)}` : secs(Math.floor(t));
}

// ------------------------------------------------------------------ the Music card
function musicCard(){
  const el = h(`<div class="card" id="edMusic" role="group" aria-labelledby="emH">
    <h2 id="emH"><span class="sp">Music</span><span class="dim" style="font-size:12px;font-weight:400">for settings that follow it</span></h2>
    <div class="emrow"><button id="emMic" aria-pressed="false"><span aria-hidden="true">🎤</span> Listen</button><button id="emFake" aria-pressed="false"><span aria-hidden="true">♪</span> Pretend music</button></div>
    <div class="emeter" role="img" aria-label="No music"><div>Loudness<i><b></b></i></div><div>Bass<i><b></b></i></div><div>Beat<i><b></b></i></div></div>
    <p class="help" id="emNote">Listen hears the music through this phone. Pretend music plays a made-up song at 120 beats a minute, so you can try settings that follow the music without any.</p></div>`);
  el.querySelector('#emMic').onclick = () => listenToggle('mic');
  el.querySelector('#emFake').onclick = async () => {
    const on = !ST.pretend, r = await post('music/pretend', {on, bpm: 120});
    if (r){ ST.pretend = r.pretend; toast(r.pretend ? 'Pretend music on: 120 beats a minute' : 'Pretend music off'); meterUI(r) } };
  const q = $('quick'); q.parentNode.insertBefore(el, q.nextSibling);
  setInterval(meterTick, 120);
}
function meterUI(m){
  const box = $('edMusic'); if (!box) return;
  const bars = box.querySelectorAll('.emeter b'), v = [m.level || 0, m.bass || 0, m.beat || 0];
  bars.forEach((b, k) => b.style.width = Math.round(Math.min(1, v[k]) * 100) + '%');
  const src = m.pretend && m.source === 'pretend' ? 'Pretend music' : m.presence > 0 ? 'Music' : '';
  box.querySelector('.emeter').setAttribute('aria-label', src ? `${src}: loudness ${Math.round(v[0] * 100)}%, bass ${Math.round(v[1] * 100)}%` : 'No music');
  const mic = !!(LS.on || LS.starting), fake = !!m.pretend;
  [['emMic', mic, mic ? 'Stop listening' : 'Listen'], ['emFake', fake, fake ? 'Stop pretend music' : 'Pretend music']].forEach(([id, on, t]) => {
    const b = $(id); b.setAttribute('aria-pressed', on); const sp = b.lastChild; if (sp && sp.nodeType === 3 && sp.textContent.trim() !== t) sp.textContent = ' ' + t });
}
async function meterTick(){
  if (!$('s-create').classList.contains('on') || !$('edMusic') || S.meterBusy || document.hidden) return;
  const hot = LS.on || ST.pretend || (ST.music || 0) > 0, now = performance.now();
  if (!hot && now - S.meterAt < 2000) return meterUI({pretend: ST.pretend});
  S.meterBusy = true; S.meterAt = now;
  try { const m = await get('music/meter'); ST.pretend = m.pretend; meterUI(m) } catch (e) { /* the next tick tries again */ }
  finally { S.meterBusy = false }
}

// ------------------------------------------------------------------ setup
function init(){
  if (S.inited) return; S.inited = true;
  init0();
  const strip = h(`<div class="card" id="tlStrip" hidden role="group" aria-label="Timeline: when each layer plays"><div class="tlhead"><b>Timeline</b><span class="dim"></span><span id="tlNow" aria-hidden="true"></span></div><div class="tlrows"></div><div class="tlticks" aria-hidden="true"></div></div>`);
  const ll = $('layerList'); ll.parentNode.insertBefore(strip, ll);
  musicCard();
  // keep "after" on the same layer through moves and deletes, and the strip in step with
  // every change (app.html's changed() is the one door every edit goes through)
  const ch = window.changed;
  window.changed = r => { fixAfter(); ch(r); drawStrip() };
  const tick = () => { if ($('s-create').classList.contains('on')) cursor(); setTimeout(tick, 100) }; tick();
}

// ------------------------------------------------------------------ Shows: only on, from this cue
/* The index a cue has once the controller drops cues it can't play (cue_ok). */
const playable = (cues, k) => cues.slice(0, k).filter(c => c && (c.preset || c.countdown_to)).length;
function cues(box){
  init0();
  const builtin = isBuiltinShow(shCur), sh = builtin ? builtinShows()[shCur] : EXTRAS.shows[shCur];
  if (!sh) return;
  const cs = sh.cues || [];
  const go = k => async () => {
    if (!builtin && !(await saveExtras('shows', ''))) return;
    const r = await post('show/play', {name: shCur, from: playable(cs, k)});
    if (r){ toast(`Playing ${shCur} from cue ${k + 1}`); refresh() } };
  const rows = box.querySelectorAll(builtin ? '.cuero' : '#cues .cue');
  rows.forEach((el, k) => {
    const c = cs[k]; if (!c || el.querySelector('.cuego')) return;
    const b = h(`<button class="sm cuego"><span aria-hidden="true">▶</span> From here</button>`);
    b.setAttribute('aria-label', `Play the show from cue ${k + 1}`); b.onclick = go(k);
    if (builtin){ if (c.only) el.querySelector('.grow span').textContent += ` · only on ${c.only}`; el.appendChild(b); return }
    if (!c.countdown_to){
      const on = h(`<div class="full cueon"><label class="dim" style="font-size:12px;flex:none">Plays on</label><select>${opt('', 'the whole house', !c.only)}${LAYOUT.targets.map(n => opt(n, 'only ' + tgtName(n), c.only === n)).join('')}${c.only && !LAYOUT.targets.includes(c.only) ? opt(c.only, 'only ' + c.only, true) : ''}</select></div>`);
      const s = on.querySelector('select'); s.setAttribute('aria-label', `Cue ${k + 1} plays on`);
      s.onchange = () => { if (s.value) c.only = s.value; else delete c.only;
        toast(s.value ? `Cue ${k + 1} plays on ${tgtName(s.value)} only; the rest keeps what was on` : `Cue ${k + 1} plays on the whole house`) };
      el.insertBefore(on, el.lastElementChild);
    }
    el.lastElementChild.insertBefore(b, el.lastElementChild.firstChild.nextSibling);
  });
}
function init0(){ if (!S.css0){ S.css0 = true; document.head.appendChild(h(`<style>${css}</style>`)) } }

window.TL = {when, cues, starts, fixAfter, drawStrip, copied};
})();
