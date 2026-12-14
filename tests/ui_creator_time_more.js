// More of time in Create, on a phone (run by tests/test_creator_time_more_ui.py against the
// owner's house on fake boxes): a finger swiping up over the Timeline strip still scrolls the
// page; ⋯ Copy this layer on a layer that waits for another keeps that wait on the copy (and
// the house takes the copy); a layer that starts when the look repeats says it never shows;
// strip rows with the same effect can be told apart; opening a saved build-up look starts its
// timeline at 0 instead of where the last look was.
// usage: NODE_PATH=$(npm root -g) node tests/ui_creator_time_more.js URL [SHOTS_DIR]
const { chromium } = require('playwright');

(async () => {
  const url = process.argv[2], shots = process.argv[3] || '';
  const out = { errors: [], steps: [] };
  const browser = await chromium.launch();
  try {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true });
    await ctx.addInitScript(() => { try { localStorage.setItem('setupSkip', '1'); localStorage.setItem('tab', 'create') } catch (e) {} });
    const page = await ctx.newPage();
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => { out.errors.push('native dialog: ' + d.message()); d.dismiss() });
    page.on('response', async r => { if (r.status() >= 400 && /\/api\//.test(r.url())) out.errors.push(`http ${r.status()} ${r.url()}: ${await r.text().catch(() => '')}`) });
    const shot = async name => { if (shots) await page.screenshot({ path: `${shots}/${name}.png` }).catch(() => {}) };
    const wait = ms => page.waitForTimeout(ms);
    const discard = () => page.evaluate(() => { const d = document.querySelector('#sheetBody .ask [data-a=discard]'); if (d) d.click() });

    await page.goto(url);
    await page.waitForFunction(() => draft && document.querySelector('#layerList .lchip'), null, { timeout: 15000 });
    await page.evaluate(() => editPreset('candy-cane')); await wait(300); await discard();
    await page.waitForFunction(() => window.TL && draft && draft.name && /candy/i.test(draft.name) && document.querySelector('#ed-when .tlsum'), null, { timeout: 10000 });

    // ---------------------------------------------------- five timed layers, then a finger swipe over the strip
    await page.evaluate(() => { const L0 = draft.layers[draft.layers.length - 1];
      while (draft.layers.length < 5) draft.layers.push(JSON.parse(JSON.stringify(L0)));
      draft.layers.forEach((L, k) => { L.life = { start_s: k * 2 } }); sel = 0; changed(true) });
    await wait(600);
    out.rows = await page.evaluate(() => document.querySelectorAll('#tlStrip .tlrow').length);
    out.names = await page.evaluate(() => [...document.querySelectorAll('#tlStrip .tln')].map(e => e.textContent));
    out.ticks = await page.evaluate(() => [...document.querySelectorAll('#tlStrip .tlticks span')].map(e => e.textContent));
    await page.evaluate(() => scrollTo(0, 0)); await wait(200);
    const tr = await page.evaluate(() => { const r = document.querySelectorAll('#tlStrip .tltrack')[2].getBoundingClientRect(); return { x: r.left + r.width * 0.7, y: r.top + r.height / 2 } });
    const starts0 = await page.evaluate(() => draft.layers.map(L => (L.life || {}).start_s));
    const cdp = await ctx.newCDPSession(page);
    const touch = (type, x, y) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y }] });
    await touch('touchStart', tr.x, tr.y);
    for (let k = 1; k <= 10; k++) { await touch('touchMove', tr.x, tr.y - k * 25); await wait(16) }
    await touch('touchEnd');
    await wait(600);
    out.swipeScroll = await page.evaluate(() => scrollY);
    out.swipeStarts = await page.evaluate(() => draft.layers.map(L => (L.life || {}).start_s));
    out.starts0 = starts0;
    await page.evaluate(() => scrollTo(0, 0)); await wait(200);
    await shot('01-strip-five-rows');
    out.steps.push('swipe');

    // ---------------------------------------------------- ⋯ Copy this layer on a layer that waits for the Path
    await page.evaluate(() => { draft.layers = draft.layers.slice(0, 1);
      draft.layers.push({ ...blankLayer('candy_cane'), target: 'Peak' });
      draft.layers.push(blankLayer('path', { blend: 'lighten' })); sel = 1; changed(true) });
    await wait(500);
    await page.locator('#ed-when [aria-label="Starts"] .chip:has-text("When Path arrives")').first().tap(); await wait(500);
    out.copyBefore = await page.evaluate(() => draft.layers.map(L => L.life || null));
    await page.evaluate(() => layerMenu(1)); await wait(400);
    await page.locator('#sheet .menu [data-a="dup"]').tap();
    await wait(1200);
    out.copyAfter = await page.evaluate(() => draft.layers.map(L => [L.effect, L.life || null]));
    out.copySay = await page.evaluate(() => document.querySelector('#ed-when .tlsum').textContent);
    out.housePath = await page.evaluate(async () => { const s = await (await fetch('/api/scene')).json(); return (s.scene || {}).layers ? s.scene.layers.map(L => L.life || null) : null });
    await page.evaluate(() => scrollTo(0, 0)); await wait(200);
    await shot('02-copied-layer-waits-too');
    out.steps.push('copy');

    // ---------------------------------------------------- starts when the look repeats: it says so
    await page.evaluate(() => { draft.layers = draft.layers.slice(0, 2); draft.layers[1].life = { start_s: 30 }; draft.length_s = 30; sel = 1; changed(true) });
    await wait(600);
    out.never = await page.evaluate(() => { const p = document.querySelector('#ed-when .tlnever'); return p ? p.textContent : '' });
    out.neverBar = await page.evaluate(() => { const b = document.querySelector('#tlStrip .tlrow .tlbar'); return parseFloat(b.style.left) + parseFloat(b.style.width) });
    await page.evaluate(() => document.querySelector('#ed-when .tlnever').scrollIntoView({ block: 'center' })); await wait(300);
    await shot('03-starts-when-it-repeats');
    await page.evaluate(() => { draft.layers[1].life = { start_s: 25, fade_in_s: 10 }; changed(true) }); await wait(400);
    out.notFully = await page.evaluate(() => { const p = document.querySelector('#ed-when .tlnever'); return p ? p.textContent : '' });
    await page.evaluate(() => { draft.layers[1].life = { start_s: 5 }; changed(true) }); await wait(400);
    out.fine = await page.evaluate(() => !document.querySelector('#ed-when .tlnever'));
    out.steps.push('never');

    // ---------------------------------------------------- opening a saved build-up starts it at 0
    await page.evaluate(async () => {
      await post('preset/save', { id: 'build-test', scene: { name: 'Build test', layers: [
        { effect: 'solid', params: { color: '#0000ff' } }, { effect: 'solid', params: { color: '#ff0000' }, target: 'Peak', life: { start_s: 5, fade_in_s: 2 } }] } });
      await post('play', { preset: 'comets', fade: 0 }); await loadPresets() });
    await wait(9000);
    out.tlBefore = await page.evaluate(async () => ((await (await fetch('/api/status')).json()).timeline || {}).timeline_s);
    await page.evaluate(() => editPreset('build-test')); await wait(300); await discard();
    await page.waitForFunction(() => draft && draft.name === 'Build test', null, { timeout: 10000 });
    await wait(1200);
    out.tlOpened = await page.evaluate(async () => ((await (await fetch('/api/status')).json()).timeline || {}).timeline_s);
    out.peakRedOpened = await page.evaluate(() => (LAYOUT.target_idx['Peak'] || []).filter(i => lastHex.slice(i * 6, i * 6 + 6) === 'ff0000').length);
    await page.evaluate(() => scrollTo(0, 0)); await wait(200);
    await shot('04-opened-build-up');
    out.steps.push('open');
  } catch (e) {
    out.errors.push('driver: ' + (e && e.stack || e));
  } finally {
    await browser.close();
    console.log(JSON.stringify(out));
  }
})();
