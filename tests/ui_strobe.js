// Playwright check of the Strobe's safety limit in Create at 390x844 (run by tests/test_strobe_ui.py
// against fake boxes):
//   build    a look's layer changed to Strobe with the effect picker (search "strobe", Use this);
//            strobe.js arrives with the layer, not with the app; the Safe strobe line shows
//   allow    "Allow faster…" at the safe defaults: the sheet says it's an opt-in, not that it
//            already goes over 3; its header button reads "Keep it safe" and keeps it safe
//   beat     "Keep it safe" on 2 or 4 flashes a beat at 120 bpm lands on 1 a beat (2 a second)
//   warn     Flashes per second raised to 8: the warning sheet (speed and how hard each flash
//            hits), its three buttons
//   safe     Keep it safe (3 a second): the rate back to 3, no override, on the house too
//   fast     raised to 10 again: the sheet again; I understand: the override on, the house
//            flashes fast, the banner shows in Create and on Play (Now playing)
//   badge    the banner's Make it safe: the override off on the house and in the editor
//   scrim    closing the sheet by tapping outside keeps it safe and brings the slider back to 3;
//            raising it again brings the sheet again
//   moves    Intensity made to move by itself (Advanced, Moves by itself, fast): when that
//            sheet closes, the warning opens and names Intensity
// No JS errors, no sideways scroll, 44 px touch targets on what this touches.
// usage: NODE_PATH=$(npm root -g) node tests/ui_strobe.js http://127.0.0.1:PORT/ [shots dir]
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
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForFunction(() => typeof EFX !== 'undefined' && EFX.strobe_pro && LAYOUT && PRESETS.length > 10, null, { timeout: 15000 });
    out.lazyAtStart = !scripts.includes('strobe.js') && await page.evaluate(() => !window.Strobe);
    const width = async (where) => {
      const w = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth, innerWidth]);
      if (w[0] > w[2] || w[1] > w[2]) out.overflow.push(`${where}: ${w.join('/')}`);
    };
    const touch = async (sel, where) => {
      const small = await page.evaluate(s => [...document.querySelectorAll(s)].filter(b => b.offsetParent !== null && !b.disabled)
        .map(b => [b.textContent.trim().slice(0, 30), Math.round(b.getBoundingClientRect().height), Math.round(b.getBoundingClientRect().width)])
        .filter(x => x[1] < 44 || x[2] < 44), sel);
      small.forEach(x => out.small.push(`${where}: "${x[0]}" ${x[1]}x${x[2]}`));
    };
    const shot = async (name) => { if (shots) { await page.evaluate(() => $('toast').classList.remove('show')); await page.waitForTimeout(300); await page.screenshot({ path: `${shots}/${name}.png` }).catch(() => {}) } };
    const sheet = () => page.evaluate(() => ({ on: $('sheet').classList.contains('on'), title: $('sheetTitle').textContent,
      text: $('sheetBody').innerText, buttons: [...document.querySelectorAll('#sheetBody button')].map(b => b.textContent.trim()) }));
    const layer = () => page.evaluate(() => JSON.parse(JSON.stringify(draft.layers[sel])));
    const server = () => page.evaluate(async () => (await (await fetch('/api/scene')).json()).scene.layers[0]);
    const status = () => page.evaluate(async () => (await (await fetch('/api/status')).json()).strobe_fast);
    const settle = () => page.evaluate(() => new Promise(ok => { const t0 = Date.now(); const w = () => (!pushBusy && !pushWant && !pushTimer) || Date.now() - t0 > 3000 ? ok() : setTimeout(w, 30); setTimeout(w, 120) }));
    // drags Flashes per second to v and lets go (input while moving, change on release)
    const rate = (v) => page.evaluate(v => { const r = document.querySelector('#layerPanel input[aria-label="Flashes per second"]');
      r.value = v; r.dispatchEvent(new Event('input', { bubbles: true })); r.dispatchEvent(new Event('change', { bubbles: true })) }, v);
    const tapSheet = (text) => page.locator('#sheetBody button', { hasText: text }).first().click();

    // ------------------------------------------------------------- build
    {
      const made = await page.evaluate(async () => {
        const r = await post('preset/save', { scene: { name: 'Strobe house', brightness: 1, layers: [{ effect: 'solid', params: { color: '#202020' } }] } });
        await loadPresets(); return r && r.id });
      if (made !== 'strobe-house') throw new Error('made ' + made);
      await page.click('#nav button[data-t="create"]');
      await page.evaluate(async () => { if (typeof isDirty === 'function' && isDirty()) markSaved(); closeSheet(); await editPreset('strobe-house'); renderEditor() });
      await page.waitForTimeout(400);
      out.lazyInCreate = !scripts.includes('strobe.js');
      await page.locator('#layerPanel button.edfx').first().click();
      await page.waitForSelector('#sheetBody input[type=search]');
      await page.fill('#sheetBody input[type=search]', 'strobe');
      await page.waitForTimeout(250);
      out.searchHits = await page.evaluate(() => [...document.querySelectorAll('#sheetBody button[data-n]')].map(b => b.dataset.n));
      await page.locator('#sheetBody button[data-n="strobe_pro"]').click();
      await page.locator('#sheetBody button', { hasText: 'Use this' }).click();
      await page.waitForSelector('#layerPanel .stsafe', { timeout: 5000 });
      await settle();
      out.loadedWithLayer = scripts.includes('strobe.js');
      out.built = { effect: (await layer()).effect, line: await page.locator('#layerPanel .stsafe').innerText(), server: (await server()).effect };
      out.unsafeCheckbox = await page.locator('#layerPanel input[aria-label="Allow more than 3 flashes a second"]').count();
      await width('create with strobe'); await touch('#layerPanel .stsafe button', 'safe line');
      await page.evaluate(() => document.querySelector('#layerPanel .stsafe').scrollIntoView({ block: 'center' }));
      await shot('1-strobe-safe');
      out.steps.push('build');
    }
    // ------------------------------------------------------------- allow (an opt-in at safe settings)
    {
      await page.locator('#layerPanel .stsafe button', { hasText: 'Allow faster' }).click();
      await page.waitForFunction(() => $('sheet').classList.contains('on'), null, { timeout: 3000 });
      out.allow = await sheet();
      out.allow.head = await page.evaluate(() => $('sheet').querySelector('h3 button').textContent);
      await shot('1b-allow-at-2');
      await page.evaluate(() => $('sheet').querySelector('h3 button').click());
      await page.waitForTimeout(300); await settle();
      const L = await layer();
      out.allow.after = { sheet: (await sheet()).on, unsafe: 'unsafe_ok' in L.params, rate: L.params.rate ?? null,
        head: await page.evaluate(() => $('sheet').querySelector('h3 button').textContent) };
      out.steps.push('allow');
    }
    // ------------------------------------------------------------- beat: Keep it safe picks 1 a beat
    {
      out.beat = await page.evaluate(() => ['2', '4', '1'].map(pb => { const L = { effect: 'strobe_pro', params: { sync: 'to the beat', per_beat: pb, unsafe_ok: true } };
        Strobe.keepSafe(L); return L.params.per_beat }));
      out.steps.push('beat');
    }
    // ------------------------------------------------------------- warn
    {
      await rate(8);
      await page.waitForFunction(() => $('sheet').classList.contains('on'), null, { timeout: 3000 });
      out.warn = await sheet();
      await width('warning'); await touch('#sheetBody button', 'warning');
      await shot('2-warning');
      out.steps.push('warn');
    }
    // ------------------------------------------------------------- safe
    {
      await tapSheet('Keep it safe');
      await page.waitForTimeout(300); await settle();
      const L = await layer(), s = await server();
      out.safe = { sheet: (await sheet()).on, rate: L.params.rate, unsafe: 'unsafe_ok' in L.params, serverRate: s.params.rate,
        serverUnsafe: 'unsafe_ok' in s.params, line: await page.locator('#layerPanel .stsafe').innerText(),
        slider: await page.evaluate(() => document.querySelector('#layerPanel input[aria-label="Flashes per second"]').value) };
      out.steps.push('safe');
    }
    // ------------------------------------------------------------- fast
    {
      await rate(10);
      await page.waitForFunction(() => $('sheet').classList.contains('on'), null, { timeout: 3000 });
      await tapSheet('I understand');
      await page.waitForTimeout(300); await settle();
      const L = await layer(), s = await server();
      out.fast = { sheet: (await sheet()).on, rate: L.params.rate, unsafe: L.params.unsafe_ok, serverUnsafe: s.params.unsafe_ok, serverRate: s.params.rate,
        line: await page.locator('#layerPanel .stsafe').innerText(), lineFast: await page.locator('#layerPanel .stsafe.fast').count() };
      await page.waitForSelector('#strobeBan', { timeout: 5000 });
      out.fast.status = await status();
      out.fast.banner = await page.locator('#strobeBan').innerText();
      await touch('#strobeBan button', 'banner in Create'); await touch('#layerPanel .stsafe button', 'fast line');
      await width('create fast');
      await page.evaluate(() => document.querySelector('#layerPanel .stsafe').scrollIntoView({ block: 'center' }));
      await shot('3-create-fast-line');
      await page.evaluate(() => scrollTo(0, 0));
      await shot('3-create-fast-banner');
      await page.click('#nav button[data-t="play"]');
      await page.waitForTimeout(500);
      out.fast.bannerOnPlay = await page.locator('#strobeBan').isVisible();
      await touch('#strobeBan button', 'banner on Play'); await width('play fast');
      await shot('4-now-playing-badge');
      out.steps.push('fast');
    }
    // ------------------------------------------------------------- badge: Make it safe
    {
      await page.locator('#strobeBan button', { hasText: 'Make it safe' }).click();
      await page.waitForFunction(() => !document.getElementById('strobeBan'), null, { timeout: 6000 });
      await settle();
      const s = await server();
      out.badge = { serverUnsafe: 'unsafe_ok' in s.params, status: await status(), draftUnsafe: 'unsafe_ok' in (await layer()).params };
      await shot('5-made-safe');
      out.steps.push('badge');
    }
    // ------------------------------------------------------------- scrim
    {
      await page.click('#nav button[data-t="create"]');
      await page.waitForTimeout(500);
      if (await page.evaluate(() => $('sheet').classList.contains('on'))) await page.evaluate(() => closeSheet());
      await page.waitForSelector('#layerPanel .stsafe', { timeout: 5000 });
      await rate(2); await page.waitForTimeout(150);
      await rate(9);
      await page.waitForFunction(() => $('sheet').classList.contains('on'), null, { timeout: 3000 });
      await page.mouse.click(195, 60);                              // outside the sheet
      await page.waitForTimeout(300); await settle();
      const L = await layer(), s = await server();
      out.scrim = { sheet: (await sheet()).on, unsafe: 'unsafe_ok' in L.params, serverUnsafe: 'unsafe_ok' in s.params, rate: L.params.rate,
        slider: await page.evaluate(() => document.querySelector('#layerPanel input[aria-label="Flashes per second"]').value) };
      await rate(12);
      await page.waitForTimeout(300);
      out.scrim.again = (await sheet()).on;
      if (out.scrim.again) await tapSheet('Keep it safe');
      await page.waitForTimeout(300); await settle();
      out.steps.push('scrim');
    }
    // ------------------------------------------------------------- moves: Intensity moving by itself
    {
      await page.evaluate(() => { const d = [...document.querySelectorAll('#layerPanel details.edmore')].find(x => /Advanced/.test(x.querySelector('summary').textContent)); d.open = true });
      await page.waitForTimeout(200);
      await page.locator('#layerPanel .mlist button', { hasText: 'Intensity' }).first().click();
      await page.waitForFunction(() => $('sheet').classList.contains('on') && /Moves by itself/.test($('sheetTitle').textContent), null, { timeout: 3000 });
      await page.evaluate(() => { const set = (sel, v) => { const r = document.querySelector(sel); r.value = v; r.dispatchEvent(new Event('input', { bubbles: true })) };
        set('#sheetBody #rateBox input', 1); set('#sheetBody #dp', 1) });
      await page.waitForTimeout(200);
      await page.evaluate(() => $('sheet').querySelector('h3 button').click());        // Done
      await page.waitForFunction(() => $('sheet').classList.contains('on') && /safety check/.test($('sheetTitle').textContent), null, { timeout: 4000 }).catch(() => {});
      out.moves = { ...(await sheet()), mod: !!(await layer()).mod.intensity };
      await width('moves'); await touch('#sheetBody button', 'moves warning');
      await shot('6-intensity-moves-warning');
      if (out.moves.on) await tapSheet('Keep it safe');
      out.steps.push('moves');
    }
  } catch (e) {
    out.errors.push('driver: ' + (e && e.stack || e));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
