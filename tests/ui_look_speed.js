// Playwright check of Play -> Now playing -> "Speed of this look" on an iPhone-sized screen
// (run by tests/test_r17_look_speed_ui.py against fake boxes from tools/fake_govee.py): set
// look A's speed with the knob, switch to look B (it plays at 1x, the knob shows 1x and no
// Reset), back to A (its speed again), reload the page (still remembered), then Reset.
// No JS errors, no horizontal scroll, 44 px touch targets.
// usage: NODE_PATH=$(npm root -g) node tests/ui_look_speed.js http://127.0.0.1:PORT/ A B [shot-dir]
const { chromium } = require('playwright');

(async () => {
  const [url, A, B, shots] = process.argv.slice(2);
  const out = { errors: [], overflow: [], small: [], steps: [] };
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, hasTouch: true, isMobile: true });
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('console: ' + m.text()) });
    await page.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    const width = async (where) => {
      const w = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth, innerWidth]);
      if (w[0] > w[2] || w[1] > w[2]) out.overflow.push(`${where}: ${w.join('/')}`);
    };
    const touch = async (sel, where) => {
      const small = await page.evaluate(s => [...document.querySelectorAll(s)].filter(b => b.offsetParent !== null)
        .map(b => [b.textContent.trim().slice(0, 30), Math.round(b.getBoundingClientRect().height), Math.round(b.getBoundingClientRect().width)])
        .filter(x => x[1] < 44 || x[2] < 44), sel);
      small.forEach(x => out.small.push(`${where}: "${x[0]}" ${x[1]}x${x[2]}`));
    };
    const ui = () => page.evaluate(() => ({ out: document.querySelector('#oSpd').textContent, value: +document.querySelector('#kSpd').value,
      reset: !document.querySelector('#spdReset').hidden, label: document.querySelector('label[for="kSpd"]').textContent,
      help: document.querySelector('#spdHelp').textContent, disabled: document.querySelector('#kSpd').disabled }));
    const server = () => page.evaluate(async () => { const s = await (await fetch('/api/status')).json(); return s.look });
    const play = id => page.evaluate(async id => { await post('play', { preset: id }); await refresh() }, id);
    const shot = async name => { if (shots) await page.locator('#s-play .card:has(#kSpd)').screenshot({ path: `${shots}/${name}.png` }).catch(e => out.errors.push('shot: ' + e.message)) };

    await page.goto(url, { waitUntil: 'load' });
    await page.waitForFunction(() => typeof refresh === 'function' && ST && ST.runs, null, { timeout: 8000 });
    await page.evaluate(() => refresh());
    out.idle = await ui();
    out.steps.push('idle');

    await play(A);
    out.a0 = await ui();
    await shot('1-look-a-at-1x');
    // drag the knob to 2x (as a finger would: pointer down, input events, pointer up)
    await page.locator('#kSpd').scrollIntoViewIfNeeded();
    await page.evaluate(() => { const el = document.querySelector('#kSpd');
      el.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
      for (const v of [1.2, 1.5, 1.8, 2]) { el.value = v; el.dispatchEvent(new Event('input', { bubbles: true })) }
      el.dispatchEvent(new PointerEvent('pointerup', { bubbles: true })) });
    await page.waitForTimeout(700);                                       // the debounced save
    out.a1 = await ui();
    out.a1server = await server();
    await touch('#spdReset', 'reset');
    await width('a at 2x');
    await shot('2-look-a-at-2x');
    out.steps.push('a set');

    await play(B);
    out.b = await ui();
    out.bserver = await server();
    await shot('3-look-b-at-1x');
    out.steps.push('b');

    await play(A);
    out.a2 = await ui();
    out.steps.push('a again');

    await page.reload({ waitUntil: 'load' });
    await page.waitForFunction(() => typeof refresh === 'function' && ST && ST.runs, null, { timeout: 8000 });
    await page.evaluate(() => refresh());
    out.reloaded = await ui();
    out.steps.push('reloaded');

    await page.locator('#spdReset').scrollIntoViewIfNeeded();
    await page.click('#spdReset');
    await page.waitForTimeout(300);
    out.afterReset = await ui();
    out.resetServer = await server();
    await page.evaluate(() => refresh());
    out.afterReset2 = await ui();
    await shot('4-after-reset');
    await width('end');
    out.steps.push('reset');

    // a drag still waiting to be sent must not undo Reset
    await page.evaluate(() => { const el = document.querySelector('#kSpd');
      el.value = 2.5; el.dispatchEvent(new Event('input', { bubbles: true })); lookSpeedReset() });
    await page.waitForTimeout(800);
    await page.evaluate(() => refresh());
    out.raceUi = await ui();
    out.raceServer = await server();
    out.steps.push('reset beats a pending drag');

    // a finger still dragging when the next look starts does not change the next look
    await page.evaluate(() => { const el = document.querySelector('#kSpd');
      el.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
      el.value = 1.5; el.dispatchEvent(new Event('input', { bubbles: true })) });
    await play(B);
    await page.evaluate(() => { const el = document.querySelector('#kSpd');
      el.value = 2.2; el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new PointerEvent('pointerup', { bubbles: true })) });
    await page.waitForTimeout(800);
    await page.evaluate(() => refresh());
    out.acrossUi = await ui();
    out.acrossServer = await server();
    // the Speed track lines up with the other sliders
    out.tracks = await page.evaluate(() => ['kBri', 'kSpd', 'kHue'].map(id => Math.round(document.getElementById(id).getBoundingClientRect().right)));
    await shot('5-look-b-after-drag-across');
    await width('after drag across');
    out.steps.push('drag across a look change');

    // the "Colours shifted" chip (with its own Reset) only shows when the hue is shifted
    out.hueChip = await page.evaluate(() => { const c = document.querySelector('#hueChip'), seen = () => c.getBoundingClientRect().height > 0;
      const at0 = seen(); hueChip({ master: { hue: 0.25 } }); const at90 = seen(); hueChip({ master: { hue: 0 } }); return [at0, at90, seen()] });
  } catch (e) {
    out.errors.push('flow: ' + e.message.split('\n')[0]);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
