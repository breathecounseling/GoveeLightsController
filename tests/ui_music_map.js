// Playwright check of Play -> 🎛 Music map and ⏱ Lights early / late on an iPhone-sized screen
// (run by tests/test_music_map_ui.py against fake boxes, the owner's house with the Tip). The owner,
// Dec 2026: "different parts of the house react to bass, strings, vocal... However the pros do it."
//   1. Play "Concert: whole band"; Play -> 🎛 Music map: the house picture, the four parts, what
//      each listens to and how it moves.
//   2. A phone sends singing: the Eaves' meter rises, the Accent's doesn't.
//   3. Peak -> Sparkle is tried on the house at once (not saved); tapping the Accent on the picture
//      chooses it; Save keeps the change; closing without saving puts back what was saved; Reset to
//      default (two taps) clears it.
//   4. ⏱ Lights early / late: three sliders; Tap along 8 taps 30 ms after the phone's beats sets
//      the microphone's offset to about 40 ms early.
// No JS errors, no horizontal scroll, 44 px touch targets.
// usage: NODE_PATH=$(npm root -g) node tests/ui_music_map.js http://127.0.0.1:PORT/ [shots dir]
const { chromium } = require('playwright');

(async () => {
  const url = process.argv[2], shots = process.argv[3] || '';
  const out = { errors: [], overflow: [], small: [], steps: [], tries: 0 };
  const browser = await chromium.launch();
  let page;
  try {
    page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, hasTouch: true, isMobile: true });
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => { out.errors.push('dialog: ' + d.message()); d.dismiss() });
    page.on('request', r => { if (r.url().endsWith('/api/music/settings') && r.method() === 'POST' && /"try":true/.test(r.postData() || '')) out.tries++ });
    await page.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForSelector('#presetGrid .pc', { timeout: 10000 });
    await page.waitForTimeout(500);
    const shot = async name => { if (shots) await page.screenshot({ path: `${shots}/${name}.png` }).catch(() => {}) };
    const width = async where => {
      const w = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth, innerWidth,
        Math.max(0, ...[...document.querySelectorAll('#sheet *')].map(e => e.getBoundingClientRect().right))]);
      if (w[0] > w[2] || w[1] > w[2] || w[3] > w[2] + 0.5) out.overflow.push(`${where}: ${w.join('/')}`);
    };
    const touch = async (sel, where) => {
      const small = await page.evaluate(s => [...document.querySelectorAll(s)].filter(b => b.offsetParent !== null)
        .filter(b => { const r = b.getBoundingClientRect(); return r.width && r.height })
        .map(b => [b.textContent.trim().slice(0, 30), Math.round(b.getBoundingClientRect().height), Math.round(b.getBoundingClientRect().width)])
        .filter(x => x[1] < 44 || x[2] < 44), sel);
      small.forEach(x => out.small.push(`${where}: "${x[0]}" ${x[1]}x${x[2]}`));
    };
    const api = (p, body, method) => page.evaluate(async ([p, body, method]) => {
      const r = await fetch('/api/' + p, body === undefined && !method ? {} : {method: method || 'POST',
        headers: {'Content-Type': 'application/json', 'X-Requested-With': 'lights'}, body: body === undefined ? undefined : JSON.stringify(body)});
      return r.json() }, [p, body, method]);
    const settings = () => api('music/settings');

    // 1. the look on the house, then the sheet from the Play tab
    await api('play', {preset: 'concert-whole-band', fade: 0, live: true});
    await page.waitForTimeout(400);
    await touch('#musicRow button', 'play tab');
    out.rowButtons = await page.$$eval('#musicRow button', bs => bs.map(b => b.textContent.trim()));
    await page.click('#musicRow button:first-child');
    await page.waitForSelector('#sheet.on .mmw', { timeout: 5000 });
    await page.waitForTimeout(500);
    out.title = await page.textContent('#sheetTitle');
    out.parts = await page.$$eval('#mmParts button', bs => bs.map(b => b.dataset.p));
    out.selected = await page.$eval('#mmParts button.on', b => b.dataset.p);
    const onChips = () => page.$$eval('#mmPart .tgt', gs => gs.map(g => (g.querySelector('.chip.on') || {}).textContent || ''));
    out.eavesOn = await onChips();
    out.listen = await page.$$eval('#mmPart .tgt', gs => [...gs[0].querySelectorAll('.chip')].map(c => c.textContent));
    out.playHidden = await page.$eval('#mmPlay', e => e.hidden);
    out.canvasH = await page.$eval('#mmHouse', c => c.getBoundingClientRect().height);
    out.steps.push('open');
    await shot('music-map');

    // 2. a phone that hears singing: the Eaves' meter rises, the Accent's stays down
    const sing = setInterval(() => api('beat', {client: 'uitest', level: 0.6, bass: 0.1, source: 'mic', vocal: 0.9, harmonic: 0.1,
      bands: [0.05, 0.1, 0.4, 0.6, 0.5, 0.3, 0.1, 0.05], kick: 0, hat: 0, snare: 0}).catch(() => {}), 150);
    await page.waitForFunction(() => {
      const b = document.querySelector('#mmParts button[data-p="Eaves"] .lvl i'); return b && parseFloat(b.style.width) > 50 }, null, { timeout: 6000 });
    out.meters = await page.$$eval('#mmParts button', bs => Object.fromEntries(bs.map(b => [b.dataset.p, parseFloat(b.querySelector('.lvl i').style.width) || 0])));
    out.hearing = await page.textContent('#mmNow');
    clearInterval(sing);
    await api('beat', {client: 'uitest', stop: true});
    out.steps.push('meters');
    await shot('music-map-meters');

    // 3. Peak -> Sparkle: tried at once, not saved
    await page.click('#mmParts button[data-p="Peak"]');
    out.peakOn = await onChips();
    const triesBefore = out.tries;
    await page.locator('#mmPart .tgt').nth(1).locator('.chip', { hasText: 'Sparkle' }).click();
    await page.waitForTimeout(500);
    out.tried = out.tries > triesBefore;
    let s = await settings();
    out.afterTry = {move: s.map.Peak.move, saved: s.saved};
    await touch('.mmw button', 'music map');
    await touch('.mmw label.hck', 'music map toggles');
    if (shots){ await page.evaluate(() => $('mmDrops').scrollIntoView({ block: 'center' })); await shot('music-map-toggles'); await page.evaluate(() => $('mmHouse').scrollIntoView({ block: 'start' })); await page.waitForTimeout(200) }
    out.ticks = await page.evaluate(() => [...document.querySelectorAll('.mmw label.hck input[type=checkbox]')].filter(b => b.offsetParent !== null)
      .map(b => Math.round(Math.min(b.getBoundingClientRect().width, b.getBoundingClientRect().height))));
    await width('music map');
    // tap the Accent on the picture
    const pt = await page.evaluate(() => { const i = [...MM.sets.Accent][5]; const r = document.querySelector('#mmHouse').getBoundingClientRect();
      return [r.left + MM.g.pts[i][0], r.top + MM.g.pts[i][1]] });
    await page.mouse.click(pt[0], pt[1]);
    await page.waitForTimeout(200);
    out.tappedAccent = await page.$eval('#mmParts button.on', b => b.dataset.p);
    // Save
    await page.click('#mmSave');
    await page.waitForTimeout(500);
    s = await settings();
    out.afterSave = {move: s.map.Peak.move, saved: s.saved};
    out.steps.push('saved');
    // change something, close without saving: back to the saved map
    await page.click('#mmParts button[data-p="Eaves"]');
    await page.locator('#mmPart .tgt').nth(1).locator('.chip', { hasText: 'Chase' }).click();
    await page.waitForTimeout(400);
    out.triedEaves = (await settings()).map.Eaves.move;
    await page.click('#sheet h3 button');
    await page.waitForTimeout(900);
    s = await settings();
    out.afterClose = {eaves: s.map.Eaves.move, peak: s.map.Peak.move, saved: s.saved};
    out.steps.push('closed');
    // Reset to default: two taps
    await page.click('#musicRow button:first-child');
    await page.waitForSelector('#sheet.on .mmw', { timeout: 5000 });
    await page.waitForTimeout(300);
    await page.click('#mmReset');
    out.resetArm = await page.textContent('#mmReset');
    out.savedAfterOneTap = (await settings()).saved;
    await page.click('#mmReset');
    await page.waitForTimeout(500);
    s = await settings();
    out.afterReset = {peak: s.map.Peak.move, saved: s.saved};
    out.resetOn = await onChips();
    out.steps.push('reset');
    await page.click('#sheet h3 button');
    await page.waitForTimeout(400);

    // 4. Lights early / late + Tap along against a phone beating at 120 BPM
    await page.click('#musicRow button:nth-child(2)');
    await page.waitForSelector('#sheet.on .tapw', { timeout: 5000 });
    await page.waitForTimeout(300);
    out.timingTitle = await page.textContent('#sheetTitle');
    out.sliders = await page.$$eval('.tapw .prm .lbl', ls => ls.map(l => l.textContent));
    out.sliderVals = await page.$$eval('.tapw .prm output', os => os.map(o => o.textContent));
    await touch('.tapw button', 'timing');
    await width('timing');
    await shot('lights-early-late');
    await page.evaluate(() => {          // a phone on the beat: a beat every 500 ms from t0
      window.__t0 = performance.now();
      window.__beat = setInterval(() => { const ph = ((performance.now() - __t0) / 500) % 1;
        fetch('/api/beat', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Requested-With': 'lights'},
          body: JSON.stringify({client: 'uitap', level: 0.6, bass: 0.6, bpm: 120, phase: ph, rtt: 0})}) }, 100) });
    await page.waitForTimeout(900);
    await page.evaluate(() => new Promise(res => {      // then 8 taps, 30 ms after each beat
      const pad = document.querySelector('#tapPad'), k0 = Math.ceil((performance.now() - __t0) / 500) + 1;
      for (let k = 0; k < 8; k++){
        const at = __t0 + (k0 + k) * 500 + 30 - performance.now();
        setTimeout(() => pad.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, cancelable: true})), at);
      }
      setTimeout(res, __t0 + (k0 + 8) * 500 - performance.now() + 1500);
    }));
    await page.waitForFunction(() => /Set:|Not set/.test(document.querySelector('#tapRes').textContent), null, { timeout: 8000 });
    out.tapRes = await page.textContent('#tapRes');
    out.tapNote = await page.textContent('#tapNote');
    out.micOffset = (await settings()).offset_ms.mic;
    out.micSlider = await page.$eval('.tapw .prm[data-k="mic"] input', i => +i.value);
    await page.evaluate(() => clearInterval(__beat));
    out.steps.push('tap along');
    await shot('tap-along');
    await page.click('#sheet h3 button');
  } catch (e) {
    out.errors.push('test: ' + (e && e.stack || e));
    if (page && shots) await page.screenshot({ path: `${shots}/failure.png` }).catch(() => {});
  } finally {
    await browser.close();
    console.log(JSON.stringify(out));
  }
})();
