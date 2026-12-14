// Playwright check of the "Colours" group in Create -> Source at phone width (run by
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
      out.rows[fx + pal] = await page.evaluate(() => [...document.querySelectorAll('#layerPanel .grp, #layerPanel .prm .lbl')].map(e => (e.classList.contains('grp') ? '## ' : '') + e.firstChild.textContent.trim()));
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
  } catch (e) { out.errors.push('script: ' + e.message) }
  await browser.close();
  console.log(JSON.stringify(out));
})();
