// Time and choreography in Create, on a phone (run by tests/test_creator_time_ui.py against the
// owner's house with the Tip, on fake boxes): "Peak fades in over 10 s" by taps (counted), the
// timeline strip (drag a bar), How strong moving with the beat, Pretend music and its meter,
// a Path route tapped on the house with another layer starting when it arrives, and in Shows a
// cue on one part only played "from here". No JS errors, no sideways scroll, nothing under
// 44 px, every slider named.
// usage: NODE_PATH=$(npm root -g) node tests/ui_creator_time.js URL [SHOTS_DIR]
const { chromium } = require('playwright');

(async () => {
  const url = process.argv[2], shots = process.argv[3] || '';
  const out = { errors: [], overflow: [], small: [], unnamed: [], steps: [] };
  const browser = await chromium.launch();
  try {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true });
    await ctx.addInitScript(() => { try { localStorage.setItem('setupSkip', '1'); localStorage.setItem('tab', 'create') } catch (e) {} });
    await ctx.addInitScript(() => { window.discardAsk = () => { const d = document.querySelector('#sheetBody .ask [data-a=discard]'); if (d) d.click() } });
    const page = await ctx.newPage();
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => { out.errors.push('native dialog: ' + d.message()); d.dismiss() });
    page.on('response', async r => { if (r.status() >= 400 && /\/api\//.test(r.url())) out.errors.push(`http ${r.status()} ${r.url()}: ${await r.text().catch(() => '')}`) });
    const shot = async name => { if (shots) await page.screenshot({ path: `${shots}/${name}.png` }).catch(() => {}) };
    const wait = ms => page.waitForTimeout(ms);
    let taps = 0;
    const tap = async (sel) => { taps++; const el = typeof sel === 'string' ? page.locator(sel).first() : sel; await el.evaluate(e => e.scrollIntoView({ block: 'center' })); await wait(150); await el.tap(); await wait(400) };
    const scan = async where => {
      const r = await page.evaluate(() => {
        const roots = ['#s-create', '#s-shows', '#sheet.on'].map(s => document.querySelector(s)).filter(r => r && (r.id === 'sheet' || r.classList.contains('on')));
        const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden' && !e.closest('details:not([open]) > :not(summary)') && !e.closest('[hidden]') };
        const els = roots.flatMap(r => [...r.querySelectorAll('button, input, select, summary, [role=button], [role=slider], .chip')]).filter(vis)
          .filter(e => e.closest('#tlStrip, #edMusic, .tlwhen, .tlroute, .tlrp, .tlmod, .cueon, .cuego'));
        const small = els.map(e => { const t = (e.type === 'checkbox' || e.type === 'radio') && e.closest('label') ? e.closest('label') : e; const r = t.getBoundingClientRect(); if (e.classList.contains('tlbar')) return ['bar', 44, Math.round(r.height)];
          return [(e.getAttribute('aria-label') || e.textContent || e.type || '').trim().slice(0, 40), Math.round(r.width), Math.round(r.height)] }).filter(x => x[1] < 44 || x[2] < 44);
        const named = e => e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') || (e.id && document.querySelector(`label[for="${e.id}"]`)) || e.closest('label');
        const unnamed = els.filter(e => (/^(range|color|checkbox)$/.test(e.type) || e.tagName === 'SELECT' || e.getAttribute('role') === 'slider') && !named(e)).map(e => (e.type || e.tagName) + ' in ' + (e.closest('.prm,.cue,div')?.textContent || '').trim().slice(0, 40));
        return { small, unnamed, sw: document.documentElement.scrollWidth };
      });
      r.small.forEach(x => out.small.push(`${where}: "${x[0]}" ${x[1]}x${x[2]}`));
      r.unnamed.forEach(x => out.unnamed.push(`${where}: ${x}`));
      if (r.sw > 390) out.overflow.push(`${where}: ${r.sw}`);
    };
    const tapBulb = async (sel, idx) => { const xy = await page.evaluate(([s, i]) => { const c = document.querySelector(s), g = c._g || edMap.g; c.scrollIntoView({ block: 'center' });
      const r = c.getBoundingClientRect(); return [r.left + g.pts[i][0], r.top + g.pts[i][1]] }, [sel, idx]); taps++; await page.touchscreen.tap(xy[0], xy[1]); await wait(450) };

    await page.goto(url);
    await page.waitForFunction(() => draft && document.querySelector('#layerList .lchip'), null, { timeout: 15000 });
    await page.evaluate(() => newScene());
    await wait(800);
    // When it plays loads with the layer (timeline.js), not with the app
    await page.waitForFunction(() => window.TL && document.querySelector('#ed-when .tlsum'), null, { timeout: 10000 });
    out.lazy = await page.evaluate(() => performance.getEntriesByType('resource').some(e => /timeline\.js/.test(e.name)));
    await page.evaluate(() => document.getElementById('ed-when').scrollIntoView({ block: 'start' })); await wait(300);
    await scan('when'); await shot('01-when-section');
    out.steps.push('when');

    // ---------------------------------------------------- "Peak fades in over 10 s", by taps
    await page.evaluate(() => scrollTo(0, 0)); await wait(200);
    taps = 0;
    await tap('#layerList ~ .row button:has-text("+ Layer")');
    await tap('#sheet .menu [data-k="part"]');
    await wait(400);
    // the fewest taps on the drawing that pick the Peak (each tap on the same part takes in more)
    const pick = await page.evaluate(() => { let best = null;
      (LAYOUT.target_idx['Peak'] || []).forEach(i => { const c = LAYOUT.targets.filter(n => tgtIdx(n).includes(i)).sort((a, b) => tgtIdx(a).length - tgtIdx(b).length);
        const k = c.indexOf('Peak'); if (k >= 0 && (!best || k < best.k)) best = { i, k } }); return best });
    for (let k = 0; k <= pick.k; k++) await tapBulb('.edmap', pick.i);
    out.peakTarget = await page.evaluate(() => draft.layers[sel].target);
    await tap('#ed-when [aria-label="Comes in over"] .chip:has-text("10 s")');
    await tap('#ed-when button:has-text("Watch from the start")');
    out.peakTaps = taps;
    out.peak = await page.evaluate(() => ({ n: draft.layers.length, top: draft.layers[draft.layers.length - 1], sel }));
    await wait(300);
    // to see it on the drawing: the Peak layer made solid blue (not counted as taps)
    await page.evaluate(() => { const L = draft.layers[sel]; L.effect = 'solid'; L.params = { color: '#2050ff' }; L.palette = ''; changed(true) });
    await page.evaluate(() => TL && document.querySelector('#ed-when button.pri').click());
    await wait(1500);
    await page.evaluate(() => scrollTo(0, 0)); await wait(200);
    await shot('02-peak-fading-in-2s');
    out.early = await page.evaluate(() => lastHex);
    await wait(9000);
    out.late = await page.evaluate(() => lastHex);
    out.peakIdx = await page.evaluate(() => LAYOUT.target_idx['Peak']);
    await shot('03-peak-in-after-10s');
    out.steps.push('peak');

    // ---------------------------------------------------- the timeline strip: drag a bar
    out.strip = await page.evaluate(() => { const s = document.getElementById('tlStrip'); return { shown: !s.hidden, rows: s.querySelectorAll('.tlrow').length } });
    await scan('strip');
    const bar = page.locator('#tlStrip .tlrow').first().locator('.tlbar');
    const bb = await bar.boundingBox();
    const tw = await page.evaluate(() => document.querySelector('#tlStrip .tltrack').clientWidth);
    await page.evaluate(() => document.getElementById('tlStrip').scrollIntoView({ block: 'center' })); await wait(200);
    const b2 = await bar.boundingBox();
    await page.mouse.move(b2.x + Math.min(20, b2.width / 2), b2.y + b2.height / 2);
    await page.mouse.down();
    for (let k = 1; k <= 10; k++) { await page.mouse.move(b2.x + Math.min(20, b2.width / 2) + k * tw / 40, b2.y + b2.height / 2); await wait(30) }
    await page.mouse.up();
    await wait(600);
    out.dragged = await page.evaluate(() => draft.layers[draft.layers.length - 1].life);
    out.dragTotal = await page.evaluate(() => { const s = TL.starts(); return s });
    await shot('04-timeline-strip-dragged');
    out.steps.push('strip');

    // ---------------------------------------------------- How strong follows the beat
    await page.evaluate(() => { const s = [...document.querySelectorAll('#ed-how details')].find(d => /Advanced/.test(d.textContent)); s.open = true });
    await page.waitForSelector('#ed-how .tlmod');
    await tap('#ed-how .tlmod');
    out.opaTitle = await page.evaluate(() => document.getElementById('sheetTitle').textContent);
    await tap('#sheetBody #src .chip:has-text("Music: beat")');
    await scan('how strong moves'); await shot('05-how-strong-follows-the-beat');
    await page.evaluate(() => closeSheet()); await wait(400);
    out.opa = await page.evaluate(() => draft.layers[sel].mod._opacity);
    out.steps.push('opacity');

    // ---------------------------------------------------- Pretend music and the meter
    await page.evaluate(() => document.getElementById('edMusic').scrollIntoView({ block: 'center' })); await wait(200);
    await tap('#emFake');
    await wait(1500);
    out.meter = await page.evaluate(() => [...document.querySelectorAll('#edMusic .emeter b')].map(b => parseFloat(b.style.width) || 0));
    out.fakePressed = await page.evaluate(() => document.getElementById('emFake').getAttribute('aria-pressed'));
    // the beat bar moves: sample it a few times
    out.beatSeen = await page.evaluate(async () => { const s = new Set(); for (let k = 0; k < 20; k++){ s.add(document.querySelectorAll('#edMusic .emeter b')[2].style.width); await new Promise(r => setTimeout(r, 90)) } return s.size });
    await scan('music'); await shot('06-pretend-music-meter');
    await tap('#emFake');
    await wait(500);
    out.fakeOff = await page.evaluate(() => document.getElementById('emFake').getAttribute('aria-pressed'));
    out.steps.push('music');

    // ---------------------------------------------------- a Path, and a layer that starts when it arrives
    await page.evaluate(() => { draft.layers.push(blankLayer('path', { blend: 'lighten' })); sel = draft.layers.length - 1; changed(true) });
    await page.waitForSelector('#ed-when canvas.edmap');
    await wait(500);
    const eave = await page.evaluate(() => LAYOUT.target_idx['Eaves'][10]);
    const porch = await page.evaluate(() => LAYOUT.target_idx['Porch'][2]);
    taps = 0;
    await tapBulb('#ed-when canvas.edmap', eave);
    await tapBulb('#ed-when canvas.edmap', porch);
    out.routeTaps = taps;
    out.route = await page.evaluate(() => draft.layers[sel].params.route);
    await page.evaluate(() => document.querySelector('#ed-when .tlroute').scrollIntoView({ block: 'center' })); await wait(200);
    await scan('route'); await shot('07-path-route');
    // the Peak layer starts when the Path arrives
    const peakLayer = await page.evaluate(() => draft.layers.findIndex(L => JSON.stringify(L.target) === JSON.stringify('Peak') || (Array.isArray(L.target) && L.target.includes('Peak'))));
    await page.evaluate(i => { sel = i; renderEditor() }, peakLayer); await wait(500);
    await tap('#ed-when [aria-label="Starts"] .chip:has-text("When Path arrives")');
    out.afterLife = await page.evaluate(i => draft.layers[i].life, peakLayer);
    out.afterSay = await page.evaluate(() => document.querySelector('#ed-when .tlsum').textContent);
    // move the Path below the Peak layer: "after" follows the Path to its new place
    await page.evaluate(() => { const ls = draft.layers, i = ls.length - 1; [ls[i], ls[i - 1]] = [ls[i - 1], ls[i]]; changed(true) });
    await wait(400);
    out.afterMoved = await page.evaluate(() => draft.layers.map(L => [L.effect, L.life ? L.life.after : null]));
    await page.evaluate(() => scrollTo(0, 0)); await wait(300);
    await shot('08-strip-with-path');
    out.steps.push('path');
    await wait(1200);                                // the last push lands
    out.finalDraft = await page.evaluate(() => draft);

    // ---------------------------------------------------- Shows: only on the Peak, from cue 2
    await page.evaluate(() => { tabTo('shows'); segTo('shows');
      EXTRAS.shows['Time test'] = { end: 'resume', cues: [{ preset: 'candy-cane', seconds: 20, transition: 'crossfade', fade: 1.5 },
        { preset: 'comets', seconds: 20, transition: 'crossfade', fade: 1 }, { preset: 'candy-cane', seconds: 20, transition: 'cut', fade: 0 }] };
      shCur = 'Time test'; shSelect() });
    await page.waitForSelector('#shEd .cue .cueon select');
    await wait(300);
    await page.locator('#shEd .cue').nth(1).locator('.cueon select').selectOption('Peak');
    await page.locator('#shEd .cue').nth(1).scrollIntoViewIfNeeded();
    await scan('show cues'); await shot('09-show-cue-only-on-peak');
    await tap(page.locator('#shEd .cue').nth(1).locator('.cuego'));
    await wait(1200);
    out.showCue = await page.evaluate(() => EXTRAS.shows['Time test'].cues[1]);
    // playing a show turns the house on, which takes a moment with the boxes
    out.playing = await page.evaluate(async () => { for (let k = 0; k < 60; k++){ const s = await (await fetch('/api/status')).json();
      if (s.show) return s.show; await new Promise(r => setTimeout(r, 250)) } return null });
    // a built-in show: ▶ From here on every cue
    out.builtinGo = await page.evaluate(async () => { const n = Object.keys(builtinShows())[0]; shCur = n; shEditor(); await new Promise(r => setTimeout(r, 300));
      return { cues: document.querySelectorAll('#shEd .cuero').length, go: document.querySelectorAll('#shEd .cuero .cuego').length } });
    await scan('built-in show'); await shot('10-built-in-show-from-here');
    out.steps.push('shows');
  } catch (e) {
    out.errors.push('driver: ' + (e && e.stack || e));
  } finally {
    await browser.close();
    console.log(JSON.stringify(out));
  }
})();
