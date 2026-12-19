// Playwright check of Create when the effects' long words (/api/effects?part=text) are slow,
// stalled or fail, at 390x844 (run by tests/test_fx_text_ui.py):
//   search   the text request fails: searching "fine" in Choose an effect does not match every
//            effect on the word "undefined" (a missing blurb is no text, not the word)
//   slow     the text takes 9 s: the layer editor says it is loading at once, draws without the
//            text after ~4 s, and draws again with its help (i) and blurb when the text lands
//   retry    the first text request fails, a later one works: the open editor panel gets its
//            help (i) and blurb without anything else redrawing it
// No JS errors.
// usage: NODE_PATH=$(npm root -g) node tests/ui_fx_text.js http://127.0.0.1:PORT/
const { chromium } = require('playwright');

(async () => {
  const url = process.argv[2];
  const out = { errors: [], steps: [] };
  const browser = await chromium.launch();
  const fresh = async (route) => {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true });
    const page = await ctx.newPage();
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon|Failed to load resource/.test(m.text())) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => { out.errors.push('native dialog: ' + d.message()); d.dismiss() });
    await page.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    await page.route(/\/api\/effects\?part=text/, route);
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForSelector('#presetGrid .pc', { timeout: 15000 });
    await page.waitForTimeout(400);
    await page.click('#nav button[data-t="create"]');
    // (the house still has the last scenario's look: start this one from a blank too)
    await page.waitForFunction(() => draft, null, { timeout: 8000 });
    await page.evaluate(() => { if (!document.getElementById('s-create').classList.contains('starting')) { loadDraft(blankScene(), null); startSheet() } });
    await page.waitForSelector('#startPane .starts button[data-a="blank"]', { timeout: 8000 });
    await page.click('#startPane .starts button[data-a="blank"]');
    await page.waitForSelector('#sheet.on .efx button[data-n]', { timeout: 8000 });
    return { ctx, page };
  };
  const panel = page => page.evaluate(() => { const p = document.getElementById('layerPanel');
    return { kids: p.children.length, status: (p.querySelector('[role=status]') || {}).textContent || '',
      what: !!p.querySelector('#ed-what'), info: p.querySelectorAll('button.info').length,
      blurb: ((p.querySelector('.edfx .dim') || {}).textContent || '').trim() } });
  const useTwinkle = async page => {
    await page.click('#sheet .efx button[data-n="twinkle"]');
    await page.locator('#sheetBody button', { hasText: 'Use this' }).click();
    await page.waitForFunction(() => !document.getElementById('sheet').classList.contains('on'));
  };
  try {
    { // search
      const { ctx, page } = await fresh(r => r.abort());
      await page.fill('#sheetBody input[type=search]', 'fine');
      await page.waitForTimeout(300);
      out.search = await page.evaluate(() => ({ head: document.querySelector('#sheet .efx .grp').textContent,
        hits: document.querySelectorAll('#sheet .efx button[data-n]').length, ok: fxTextOk }));
      await ctx.close(); out.steps.push('search');
    }
    { // slow
      const { ctx, page } = await fresh(async r => { await new Promise(ok => setTimeout(ok, 9000)); r.continue().catch(() => {}) });
      await useTwinkle(page);
      await page.waitForTimeout(300);
      out.slow = { first: await panel(page) };
      await page.waitForTimeout(4500);
      out.slow.bare = await panel(page);
      await page.waitForFunction(() => fxTextOk, null, { timeout: 15000 });
      await page.waitForTimeout(300);
      out.slow.after = await panel(page);
      await ctx.close(); out.steps.push('slow');
    }
    { // retry
      let n = 0;
      const { ctx, page } = await fresh(r => { if (n++ === 0) return r.abort(); return r.continue() });
      await useTwinkle(page);
      await page.waitForFunction(() => document.querySelector('#layerPanel #ed-what'), null, { timeout: 8000 });
      out.retry = { bare: await panel(page) };
      // the later quiet try (normally 20 s on), as the effect picker or another panel makes it
      await page.evaluate(() => { fxTextAt = 0; return fxText() });
      await page.waitForTimeout(300);
      out.retry.after = await panel(page);
      out.retry.asks = n;
      await ctx.close(); out.steps.push('retry');
    }
  } catch (e) {
    out.errors.push('probe: ' + (e && e.stack || e));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
