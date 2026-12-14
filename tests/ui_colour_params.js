// Playwright check of the "Colours" section in Create -> What it is at phone width (run by
// tests/test_colour_params_ui.py against fake boxes): no JS errors, no horizontal scroll, the
// colours an effect drew built in listed under "Colours", still shown under a palette, and no
// palette row for an effect whose colours a palette would not change (rainbow, gallery).
// usage: NODE_PATH=$(npm root -g) node tests/ui_colour_params.js URL [SHOT_DIR]
const { chromium } = require('playwright');
(async () => {
  const [url, dir] = process.argv.slice(2);
  const out = { errors: [], overflow: [], small: [], shots: [], rows: {} };
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true });
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => d.dismiss());
    await page.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForTimeout(800);
    await page.click('#nav button[data-t="create"]');
    await page.waitForFunction(() => typeof draft !== 'undefined' && draft && document.querySelector('#layerPanel .card'), null, { timeout: 10000 });
    const cases = [['gallery', ''], ['rainbow', ''], ['fireworks', ''], ['fireworks', 'pal'], ['tree', '']];
    for (const [fx, pal] of cases) {
      await page.evaluate(([fx, pal]) => {
        const L = blankLayer(); L.effect = fx; L.params = {};
        if (pal) L.palette = Object.keys(PALS)[1];
        draft = { name: fx, brightness: 1, layers: [L] }; draftId = null; norm(); sel = 0; panel = 'source'; renderEditor();
      }, [fx, pal]);
      await page.waitForTimeout(300);
      const w = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth, innerWidth]);
      if (w[0] > w[2] || w[1] > w[2]) out.overflow.push(`${fx}${pal}: ${w.join('/')}`);
      // the section headings (## …), the palette picker (## Palette) and each setting, in page order
      // (# a card's title, ## a section in it)
      out.rows[fx + pal] = await page.evaluate(() => [...document.querySelectorAll('#layerPanel h2 .sp, #layerPanel .grp, #layerPanel .edsub, #layerPanel .pals, #layerPanel .prm .lbl')]
        .filter(e => !e.parentElement.closest('.pals'))
        .map(e => e.classList.contains('pals') ? '## Palette' : e.matches('h2 .sp') ? '# ' + e.textContent.trim() : (e.matches('.grp, .edsub') ? '## ' : '') + e.firstChild.textContent.trim()));
      out.tones = out.tones || {};
      out.tones[fx] = await page.evaluate(fx => EFX[fx].params.filter(p => p.keeps_palette).map(p => p.label), fx);
      const small = await page.evaluate(() => [...document.querySelectorAll('#layerPanel .tonegrp ~ .prm input, #layerPanel .tonegrp ~ .prm button, #layerPanel .tonegrp')]
        .filter(b => b.offsetParent !== null && !b.classList.contains('tonegrp') || false)
        .map(b => [b.tagName + (b.type ? ':' + b.type : '') + ' ' + (b.textContent || '').trim().slice(0, 20), Math.round(b.getBoundingClientRect().height), Math.round(b.getBoundingClientRect().width)])
        .filter(x => x[1] < 44 || x[2] < 44));
      small.forEach(x => out.small.push(`${fx}${pal}: ${x.join(' ')}`));
      // the colour rows: scroll the last part of the panel into view and shoot the whole panel
      if (!dir) continue;
      const p = `${dir}/${fx}${pal ? '-palette' : ''}.png`;
      await page.locator('#layerPanel').screenshot({ path: p });
      const last = page.locator('#layerPanel .prm').last();
      await last.scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${dir}/${fx}${pal ? '-palette' : ''}-screen.png` });
      out.shots.push(p);
    }
    // "Back to original": absent while a colour is untouched, appears on the first tweak, and
    // puts the effect's own colour back (the setting leaves the layer)
    out.reset = {};
    await page.evaluate(() => { const L = blankLayer(); L.effect = 'fireworks'; L.params = {};
      draft = { name: 'fw', brightness: 1, layers: [L] }; draftId = null; norm(); sel = 0; panel = 'source'; renderEditor() });
    await page.waitForTimeout(200);
    const row = page.locator('#layerPanel .prm', { has: page.locator('.lbl', { hasText: 'Burst flash colour' }) });
    out.reset.before = await page.locator('#layerPanel .tonereset:visible').count();
    await row.locator('input[type=color]').evaluate(i => { i.value = '#00ff00'; i.dispatchEvent(new Event('input', { bubbles: true })) });
    out.reset.tweaked = await page.evaluate(() => draft.layers[0].params.flash_color);
    const btn = row.locator('.tonereset');
    out.reset.shown = await btn.isVisible();
    out.reset.text = (await btn.textContent()).trim();
    const bb = await btn.boundingBox(); out.reset.size = [Math.round(bb.width), Math.round(bb.height)];
    if (dir) { await btn.scrollIntoViewIfNeeded(); await page.screenshot({ path: `${dir}/fireworks-tweaked-screen.png` }) }
    await btn.click();
    await page.waitForTimeout(200);
    out.reset.after = await page.evaluate(() => 'flash_color' in draft.layers[0].params);
    out.reset.value = await page.locator('#layerPanel .prm', { has: page.locator('.lbl', { hasText: 'Burst flash colour' }) }).locator('input[type=color]').inputValue();
    out.reset.left = await page.locator('#layerPanel .tonereset:visible').count();
    // a list of colours: removing a stop counts as a change too
    await page.evaluate(() => { const L = blankLayer(); L.effect = 'rainbow'; L.params = {};
      draft = { name: 'rb', brightness: 1, layers: [L] }; draftId = null; norm(); sel = 0; panel = 'source'; renderEditor() });
    await page.waitForTimeout(200);
    await page.locator('#layerPanel .cols .x').first().click();
    out.reset.listShown = await page.locator('#layerPanel .tonereset:visible').count();
    out.reset.listText = (await page.locator('#layerPanel .tonereset').first().textContent()).trim();
    if (dir) { await page.locator('#layerPanel .tonereset').first().scrollIntoViewIfNeeded(); await page.screenshot({ path: `${dir}/rainbow-tweaked-screen.png` }) }
    await page.locator('#layerPanel .tonereset').first().click();
    await page.waitForTimeout(200);
    out.reset.listAfter = await page.evaluate(() => draft.layers[0].params.colors === undefined);
    const w = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
    if (w[0] > w[1]) out.overflow.push('reset: ' + w.join('/'));
  } catch (e) { out.errors.push('script: ' + e.message) }
  await browser.close();
  console.log(JSON.stringify(out));
})();
