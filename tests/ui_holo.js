// Playwright check of More -> Hologram fans at 390x844 (run by tests/test_holo_ui.py):
//   start    the app opens without holo.js and with the fan studio's screen empty
//   open     More -> Open the fan studio: holo.js arrives once, the screen fills (scenes,
//            display, sizes), a preview of fans is drawn
//   frame    Display -> Projector or screen: one picture instead of fans
//   back     ‹ More and in again: holo.js is not asked for a second time
//   reload   opened again on the fan studio (the tab is remembered): it fills from boot
// No JS errors, no sideways scroll, 44 px touch targets on the Display buttons.
// usage: NODE_PATH=$(npm root -g) node tests/ui_holo.js http://127.0.0.1:PORT/ [shots dir]
const { chromium } = require('playwright');

(async () => {
  const url = process.argv[2], shots = process.argv[3] || '';
  const out = { errors: [], overflow: [], small: [], steps: [] };
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true });
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => { out.errors.push('native dialog: ' + d.message()); d.dismiss() });
    await page.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    const scripts = [];
    page.on('request', r => { if (/\/static\/[a-z]+\.js/.test(r.url())) scripts.push(r.url().split('/static/')[1]) });
    const width = async (where) => {
      const w = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth, innerWidth]);
      if (w[0] > w[2] || w[1] > w[2]) out.overflow.push(`${where}: ${w.join('/')}`);
    };
    const shot = async name => { if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true }) };
    const holoCount = () => scripts.filter(s => s === 'holo.js').length;
    const filled = () => page.waitForFunction(() => document.querySelectorAll('#hoScenes button').length > 3
      && document.querySelector('#hoStage .fan, #hoStage .scr img'), null, { timeout: 60000 });

    await page.goto(url, { waitUntil: 'load' });
    await page.waitForFunction(() => typeof refresh === 'function' && ST && ST.runs && document.querySelector('#s-play .card'), null, { timeout: 30000 });
    await page.waitForTimeout(800);
    out.start = { holo: holoCount(), empty: await page.evaluate(() => document.getElementById('s-holo').children.length === 0 && !window.loadHolo) };
    out.steps.push('start');

    await page.click('#nav button[data-t="more"]');
    await page.click('text=Open the fan studio');
    await filled();
    out.open = await page.evaluate(() => ({ on: document.getElementById('s-holo').classList.contains('on'),
      scenes: document.querySelectorAll('#hoScenes button').length, chosen: document.querySelectorAll('#hoScenes button.on').length,
      fans: document.querySelectorAll('#hoStage .fan').length, css: !!document.getElementById('holoCss'),
      fanRound: getComputedStyle(document.querySelector('#hoStage .fan') || document.body).borderRadius,
      disp: [...document.querySelectorAll('#hoDisp button')].map(b => b.textContent.trim()) }));
    out.open.holo = holoCount();
    for (const b of await page.$$('#hoDisp button')) { const r = await b.boundingBox(); if (r && r.height < 44) out.small.push('hoDisp: ' + Math.round(r.height)) }
    await width('open'); await shot('holo-open');
    out.steps.push('open');

    await page.click('#hoDisp button[data-v="frame"]');
    await page.waitForFunction(() => document.querySelector('#hoStage .scr img'), null, { timeout: 60000 });
    out.frame = await page.evaluate(() => ({ fans: document.querySelectorAll('#hoStage .fan').length, note: document.getElementById('hoNote').textContent }));
    await width('frame'); await shot('holo-frame');
    await page.click('#hoDisp button[data-v="fans"]');
    await page.waitForFunction(() => document.querySelector('#hoStage .fan'), null, { timeout: 60000 });
    out.steps.push('frame');

    await page.click('#s-holo .tb button');
    await page.waitForFunction(() => document.getElementById('s-more').classList.contains('on'));
    await page.click('text=Open the fan studio');
    await filled();
    out.back = { holo: holoCount() };
    out.steps.push('back');

    scripts.length = 0;
    await page.reload({ waitUntil: 'load' });
    await filled();
    out.reload = await page.evaluate(() => ({ on: document.getElementById('s-holo').classList.contains('on'), nav: document.querySelector('#nav button.on')?.dataset.t }));
    out.reload.holo = holoCount();
    await width('reload');
    out.steps.push('reload');
  } catch (e) {
    out.errors.push('probe: ' + (e && e.stack || e));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
