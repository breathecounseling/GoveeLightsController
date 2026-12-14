// The Create screen on a phone (run by tests/test_creator_editor_ui.py against the owner's
// house with the Tip, on fake boxes): no JS errors, no sideways scroll, nothing under 44 px,
// every slider / colour / checkbox named, chips with aria-pressed; the preview stays >= 110 px
// and Undo stays on screen while you scroll; tap the house to pick a part; the highlight
// matches the engine; "Broncos with a different Peak" and "warm white + gold glints" by taps.
// usage: NODE_PATH=$(npm root -g) node tests/ui_creator_editor.js URL [SHOTS_DIR]
const { chromium } = require('playwright');

(async () => {
  const url = process.argv[2], shots = process.argv[3] || '';
  const out = { errors: [], overflow: [], small: [], unnamed: [], unpressed: [], steps: [] };
  const browser = await chromium.launch();
  try {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true });
    await ctx.addInitScript(() => { try { localStorage.setItem('setupSkip', '1'); localStorage.setItem('tab', 'create') } catch (e) {} });
    // Start over with unsaved changes asks first (an in-page sheet): these steps answer Discard
    await ctx.addInitScript(() => { window.discardAsk = () => { const d = document.querySelector('#sheetBody .ask [data-a=discard]'); if (d) d.click() } });
    const page = await ctx.newPage();
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => { out.errors.push('native dialog: ' + d.message()); d.dismiss() });
    const shot = async name => { if (shots) await page.screenshot({ path: `${shots}/${name}.png` }).catch(() => {}) };
    const wait = ms => page.waitForTimeout(ms);
    let taps = 0;
    const tap = async (sel, opt) => { taps++; const el = typeof sel === 'string' ? page.locator(sel).first() : sel; await el.scrollIntoViewIfNeeded(); await el.tap(opt); await wait(350) };
    // the scan: what's visible in Create, an open sheet and the big house view
    const scan = async where => {
      const r = await page.evaluate(() => {
        const roots = ['#s-create', '#sheet.on', '#hv.on'].map(s => document.querySelector(s)).filter(Boolean);
        const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden' && !e.closest('details:not([open]) > :not(summary)') && !(e.closest('#s-create') && document.querySelector('#hv.on')) };
        const els = roots.flatMap(r => [...r.querySelectorAll('button, input, select, summary, [role=button], .chip')]).filter(vis);
        const small = els.map(e => { const t = (e.type === 'checkbox' || e.type === 'radio') && e.closest('label') ? e.closest('label') : e; const r = t.getBoundingClientRect();
          return [(e.getAttribute('aria-label') || e.textContent || e.type || '').trim().slice(0, 40), Math.round(r.width), Math.round(r.height)] }).filter(x => x[1] < 44 || x[2] < 44);
        const named = e => e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') || (e.id && document.querySelector(`label[for="${e.id}"]`)) || e.closest('label');
        const unnamed = els.filter(e => /^(range|color|checkbox)$/.test(e.type) && !named(e)).map(e => e.type + ' in ' + (e.closest('.prm,.c,.fxu,label,div')?.textContent || '').trim().slice(0, 40));
        const unpressed = els.filter(e => e.classList.contains('chip') && !e.hasAttribute('aria-pressed') && !e.disabled).map(e => e.textContent.trim().slice(0, 30));
        return { small, unnamed, unpressed, sw: document.documentElement.scrollWidth };
      });
      r.small.forEach(x => out.small.push(`${where}: "${x[0]}" ${x[1]}x${x[2]}`));
      r.unnamed.forEach(x => out.unnamed.push(`${where}: ${x}`));
      r.unpressed.forEach(x => out.unpressed.push(`${where}: ${x}`));
      if (r.sw > 390) out.overflow.push(`${where}: ${r.sw}`);
    };
    const words = async () => page.evaluate(() => {
      const t = [...document.querySelectorAll('#s-create *')].filter(e => e.children.length === 0 && e.getClientRects().length && !e.closest('details:not([open]) > :not(summary)')).map(e => e.textContent).join(' | ');
      return t;
    });

    await page.goto(url);
    await page.waitForFunction(() => draft && document.querySelector('#layerList .lchip'), null, { timeout: 15000 });
    await page.evaluate(() => newScene());
    await wait(1200);
    await shot('01-create-top');
    await scan('create');
    const w0 = await words();
    out.jargon = ['Seed', 'LFO', 'strip', 'Source', 'Mix', 'Blend', 'Modulate'].filter(j => new RegExp(`(^|[^A-Za-z])${j}([^A-Za-z]|$)`).test(w0));
    out.axisWords = /along the lights/.test(w0) && /bottom → top/.test(w0);
    out.steps.push('create');

    // scroll to the last setting: the preview keeps its height, Undo stays on screen
    await page.evaluate(() => { const ps = [...document.querySelectorAll('#ed-how .prm')].filter(e => e.getClientRects().length && !e.closest('details:not([open])')); const r = ps[ps.length - 1].getBoundingClientRect(); window.scrollTo(0, scrollY + r.bottom - innerHeight + 90) });
    await wait(500);
    out.scrolled = await page.evaluate(() => { const u = document.getElementById('undoB').getBoundingClientRect(), hit = document.elementFromPoint(u.left + u.width / 2, u.top + u.height / 2);
      const ps = [...document.querySelectorAll('#ed-how .prm')].filter(e => e.getClientRects().length && !e.closest('details:not([open])')), last = ps[ps.length - 1].getBoundingClientRect();
      return { lastParamBottom: Math.round(last.bottom), innerH: innerHeight, pv: Math.round(document.getElementById('pv').getBoundingClientRect().height), y: Math.round(scrollY),
        undoTop: Math.round(u.top), undoOnTop: !!hit && !!hit.closest('#undoB'), mini: document.querySelector('header').classList.contains('mini') } });
    await shot('02-scrolled-to-last-setting');
    await page.evaluate(() => scrollTo(0, 0)); await wait(300);
    out.steps.push('scroll');

    // the highlight lights exactly the bulbs the engine does, for every target
    out.highlight = await page.evaluate(() => Object.fromEntries(['all', ...LAYOUT.targets].map(n => { highlight(n); return [n, hl.length] })));
    out.peakChip = await page.evaluate(() => tgtName('Peak'));

    // Quick changes go through undo
    const sp0 = await page.evaluate(() => draft.layers[0].params.speed ?? EFX[draft.layers[0].effect].params.find(p => p.name === 'speed').default);
    await tap('#quick [data-q="calmer"]');
    out.calmer = await page.evaluate(() => draft.layers[0].params.speed);
    out.calmerFrom = sp0;
    await tap('#undoB');
    out.calmerUndone = await page.evaluate(() => draft.layers[0].params.speed);
    await tap('#quick [data-q="dimmer"]');
    out.dimmer = await page.evaluate(() => draft.brightness);
    await tap('#undoB');
    out.steps.push('quick');

    // ---------------------------------------------------- Broncos with a different Peak
    await page.evaluate(() => newScene()); await wait(500);
    taps = 0;
    await tap('#ed-what .cats .chip[data-c="Teams"]');
    await scan('colours: Teams');
    await shot('03-colours-teams');
    await tap(page.locator('#ed-what .pals .pal', { hasText: 'Broncos' }));
    out.base = await page.evaluate(() => ({ palette: draft.layers[0].palette, colors: draft.layers[0].params.colors }));
    await tap('#layerList ~ .row button:has-text("+ Layer")');
    await scan('add a layer'); await shot('04-add-a-layer');
    await tap('#sheet .menu [data-k="part"]');
    await wait(400);
    // a bulb high on the zigzag (in Peak's upper rows): tap it on the drawing, then again for more
    const tapBulb = async (sel, idx) => { const xy = await page.evaluate(([s, i]) => { const g = s === '#hvc' ? HV.g : edMap.g, c = document.querySelector(s); c.scrollIntoView({ block: 'center' });
      const r = c.getBoundingClientRect(); return [r.left + g.pts[i][0], r.top + g.pts[i][1]] }, [sel, idx]); taps++; await page.touchscreen.tap(xy[0], xy[1]); await wait(450) };
    const peakBulb = await page.evaluate(() => { const top = LAYOUT.target_idx['Zigzag top half'], tip = LAYOUT.target_idx['Tip'] || []; return top.filter(i => !tip.includes(i))[5] });
    await tapBulb('.edmap', peakBulb);
    out.firstTap = await page.evaluate(() => draft.layers[sel].target);
    await shot('05-where-first-tap');
    await tapBulb('.edmap', peakBulb);
    out.secondTap = await page.evaluate(() => draft.layers[sel].target);
    await scan('where');
    await shot('06-where-peak');
    await tap('#ed-what .edfx');
    await wait(500);
    // the effect picker: a tap tries it (on the drawing, and the house when live), Use this keeps it
    await tap('#sheet .efx button[data-n="twinkle"]');
    await tap('#sheet .pvbar button[data-a="use"]');
    await wait(500);
    out.broncos = await page.evaluate(() => ({ layers: draft.layers.map(L => ({ effect: L.effect, target: L.target, blend: L.blend, palette: L.palette, colors: L.params.colors })) }));
    out.broncosTaps = taps;
    await page.evaluate(() => scrollTo(0, 0)); await wait(300);
    await shot('07-broncos-different-peak');
    out.steps.push('broncos');

    // the layer chip menu, the big house view, moves by itself, surprise me
    await tap('#layerList .lchip:first-child .lmore');
    await scan('layer menu'); await shot('08-layer-menu');
    await page.evaluate(() => closeSheet()); await wait(300);
    await tap('#pv');
    await page.waitForSelector('#hv.on');
    await wait(600);
    await scan('big view'); await shot('09-big-view');
    await tap('#hvMode button[data-v="pick"]');
    await tapBulb('#hvc', await page.evaluate(() => LAYOUT.target_idx['Porch'][3]));
    out.bigPick = await page.evaluate(() => draft.layers[sel].target);
    await tap('#hvBar .hvz');                       // zoom on the Peak
    out.zoom = await page.evaluate(() => HV.z);
    await shot('10-big-view-zoomed');
    await tap('#hvMode button[data-v="paint"]');
    await scan('paint'); await shot('11-paint');
    await tapBulb('#hvc', peakBulb);
    out.painted = await page.evaluate(() => Object.keys((draft.layers.find(L => L.effect === 'paint') || { params: {} }).params.pixels || {}).length);
    await tap('#hvClose');
    await tap(page.locator('#layerList .lmain', { hasText: 'Twinkle' }));
    out.steps.push('big view');

    await page.evaluate(() => { const s = [...document.querySelectorAll('#ed-how details')].find(d => /Advanced/.test(d.textContent)); s.open = true; s.scrollIntoView({ block: 'start' }) });
    await wait(400);
    await scan('advanced'); await shot('12-advanced');
    out.blendWords = await page.evaluate(() => [...document.querySelectorAll('#ed-how .blendc b')].map(b => b.textContent));
    await tap('#ed-how .mlist button');
    await scan('moves by itself'); await shot('13-moves-by-itself');
    out.modTitle = await page.evaluate(() => document.getElementById('sheetTitle').textContent);
    out.modWords = await page.evaluate(() => document.getElementById('sheetBody').textContent.replace(/\s+/g, ' '));
    await page.evaluate(() => closeSheet()); await wait(300);
    await tap('.qsur');
    await tap('#surL .chip:has-text("Colours")');
    await tap('#surGo'); await tap('#surGo');
    await scan('surprise'); await shot('14-surprise');
    // the colours of a layer, whichever colour settings its look has
    const colsOf = 'L => EFX[L.effect].params.filter(isColour).flatMap(p => [].concat(val(L, p)))';
    out.surprise = await page.evaluate(f => { const colsOf = eval(f); return { recent: SUR.recent.length, locked: [...SUR.locks], pal: draft.layers[0].palette, cols: colsOf(draft.layers[0]) } }, colsOf);
    await tap('#surK');
    out.steps.push('advanced');

    // ---------------------------------------------------- the review's fixes
    // Surprise me with Colours locked, 40 rolls from the Broncos look: every roll keeps them
    out.surpriseRolls = await page.evaluate(f => { const colsOf = eval(f), keep = JSON.parse(JSON.stringify(draft)), want = colsOf(keep.layers[0])[0], bad = [];
      for (let k = 0; k < 40; k++){ draft = JSON.parse(JSON.stringify(keep)); randomize(); const c = colsOf(draft.layers[0]);
        if (c[0] !== want) bad.push(draft.layers[0].effect + ':' + (c[0] || 'none')) }
      draft = keep; renderEditor(); push(); return { want, bad } }, colsOf);
    // opening Paint in the big view and leaving without painting adds no layer
    // Start over asks first when there are unsaved changes: Discard (Undo would bring them back)
    await page.evaluate(() => { newScene(); discardAsk() }); await wait(400);
    await tap('#pv'); await page.waitForSelector('#hv.on'); await wait(400);
    out.stageH = await page.evaluate(() => { hvZoom(false); hvRender(); const ys = HV.g.pts.map(p => p[1]); return { stage: Math.round($('hvStage').getBoundingClientRect().height), house: Math.round(Math.max(...ys) - Math.min(...ys)) } });
    await shot('16-big-view-sized');
    await tap('#hvMode button[data-v="paint"]');
    await tap('#hvMode button[data-v="look"]');
    await tap('#hvMode button[data-v="paint"]');
    await tap('#hvClose');
    out.paintLeft = await page.evaluate(() => draft.layers.map(L => L.effect));
    // a pinch never counts as a tap on the house
    out.pinchTap = await page.evaluate(async () => { hvOpen('pick'); await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
      const L = draft.layers[sel], before = JSON.stringify(L.target), c = $('hvc'), r = c.getBoundingClientRect(), i = LAYOUT.target_idx['Porch'][3];
      const at = (id, type, x, y) => c.dispatchEvent(new PointerEvent(type, { pointerId: id, clientX: x, clientY: y, bubbles: true, isPrimary: id === 1, pointerType: 'touch' }));
      const x = r.left + HV.g.pts[i][0], y = r.top + HV.g.pts[i][1];
      at(1, 'pointerdown', x, y); at(2, 'pointerdown', x + 80, y); at(2, 'pointermove', x + 140, y); at(2, 'pointerup', x + 140, y); at(1, 'pointerup', x + 2, y);
      const after = JSON.stringify(L.target); hvClose(); return { before, after } });
    // an extra's setting can move by itself (Glow: …)
    await page.evaluate(() => { draft.layers[0].fx.push({ type: 'glow', params: {}, mod: {}, enabled: true }); changed(true) }); await wait(400);
    await page.evaluate(() => { const s = [...document.querySelectorAll('#ed-how details')].find(d => /Advanced/.test(d.textContent)); s.open = true; s.scrollIntoView({ block: 'start' }) });
    await wait(300);
    out.fxMoves = await page.evaluate(() => [...document.querySelectorAll('#ed-how .mlist button span')].map(s => s.textContent).filter(t => /^Glow: /.test(t)));
    await tap(page.locator('#ed-how .mlist button', { hasText: 'Glow:' }).first());
    out.fxModTitle = await page.evaluate(() => document.getElementById('sheetTitle').textContent);
    // the sheet opens Off (just looking changes nothing); the first change below makes it move
    out.fxModOnOpen = await page.evaluate(() => Object.keys(draft.layers[0].fx[0].mod || {}).length);
    await page.evaluate(() => { const r = document.querySelector('#sheetBody #dp'); r.value = 0.3; r.dispatchEvent(new Event('input', { bubbles: true })) });
    out.fxMod = await page.evaluate(() => Object.keys(draft.layers[0].fx[0].mod || {}).length);
    await page.evaluate(() => closeSheet()); await wait(300);
    // retargeting keeps a Stencil or Darken; only the adding mixes switch to Cover
    out.blendKept = await page.evaluate(() => { const res = {};
      ['mask', 'multiply', 'add'].forEach(m => { draft.layers.push(blankLayer('gradient', { blend: m })); sel = draft.layers.length - 1; setTarget(draft.layers[sel], 'Peak'); res[m] = draft.layers[sel].blend; draft.layers.pop(); sel = 0 });
      changed(true); return res });
    // This phone while a show plays: asked first, in the page
    out.houseOff = await page.evaluate(() => { $('toast').classList.remove('show'); const was = [ST.live, ST.interrupt]; ST.live = true; ST.interrupt = { label: 'Touchdown!' }; showOn(false);
      const r = { title: $('sheetTitle').textContent, open: $('sheet').classList.contains('on'), text: $('sheetBody').textContent.replace(/\s+/g, ' ').trim(), label: $('soPhone').textContent.trim() };
      [ST.live, ST.interrupt] = was; return r });
    await wait(500); await scan('turn the house off'); await shot('17-house-off-ask');
    await tap('#soKeep');
    // the cost chip reads the draft's own cost first
    out.cost = await page.evaluate(() => { lastSceneCost = { cost_ms: 40, budget_ms: 50 }; costUI(); const heavy = $('costChip').textContent;
      lastSceneCost = { cost_ms: 5, budget_ms: 50 }; costUI(); const light = $('costChip').textContent; lastSceneCost = null; costUI(); return [heavy, light] });
    // text and time boxes are 44 px tall (New Year's ball drop: "Lands at (HH:MM)", "Message")
    await page.evaluate(() => { newScene(); discardAsk(); draft.layers[0] = blankLayer('ball_drop'); changed(true) }); await wait(500);
    await page.evaluate(() => document.querySelectorAll('#s-create details').forEach(d => d.open = true));
    await wait(300);
    out.textBoxes = await page.evaluate(() => [...document.querySelectorAll('#s-create .prm input[type=text], #s-create .prm input[type=number]')].map(i => Math.round(i.getBoundingClientRect().height)));
    await page.evaluate(() => { $('toast').classList.remove('show'); document.querySelector('#s-create .prm input[type=text]').scrollIntoView({ block: 'center' }) }); await wait(300);
    await scan('text boxes'); await shot('18-text-boxes');
    out.steps.push('fixes');

    // ---------------------------------------------------- warm white + gold glints
    await page.evaluate(() => { newScene(); discardAsk(); draft.layers[0] = blankLayer('solid', { palette: 'Warm white' }); changed(true) }); await wait(500);
    await tap('#layerList ~ .row button:has-text("+ Layer")');
    await tap('#sheet .menu [data-k="sparkle"]');
    await tap('#ed-what .cats .chip[data-c="Classic"]');
    await tap(page.locator('#ed-what .pals .pal', { hasText: 'Gold' }));
    await wait(1500);
    out.glints = await page.evaluate(async () => { const n = []; for (let k = 0; k < 20; k++){ await new Promise(r => setTimeout(r, 120));
      const hx = lastHex, cs = []; for (let i = 0; i < hx.length / 6; i++) cs.push(hx.substr(i * 6, 6));
      const cnt = {}; cs.forEach(c => cnt[c] = (cnt[c] || 0) + 1); const base = Object.entries(cnt).sort((a, b) => b[1] - a[1])[0][0];
      const d = c => [0, 2, 4].reduce((s, o) => s + Math.abs(parseInt(c.substr(o, 2), 16) - parseInt(base.substr(o, 2), 16)), 0);
      n.push(cs.filter(c => d(c) > 60).length) } return n });
    await shot('15-warm-white-gold-glints');
    out.steps.push('glints');
  } catch (e) {
    out.errors.push('flow: ' + e.message.split('\n')[0]);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
