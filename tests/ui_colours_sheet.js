// Playwright check of Play -> Colours (the colours sheet) and Shows -> Late-night dimming on an
// iPhone-sized screen (run by tests/test_colours_sheet_ui.py against fake boxes). The owner,
// Dec 2026: "make the night time dimming a slider instead of hard code, and give me the
// ability to edit individual colors in your effects".
//   1. Play a built-in on the house, open 🎨 on its card: every colour, by layer.
//   2. Change one colour: the house's frames change while the sheet is open (throttled, one
//      request at a time while dragging).
//   3. Save as my version: the card says "your version"; reopen: Put the original back (two
//      taps): the house and the card are as before.
//   4. Cancel puts back what was playing.
//   5. Now playing -> Colours opens the same sheet.
//   6. Shows: the dimming sliders save and come back after a reload; Try it now dims the
//      house and Stop puts it back.
// No JS errors, no horizontal scroll, 44 px touch targets.
// usage: NODE_PATH=$(npm root -g) node tests/ui_colours_sheet.js http://127.0.0.1:PORT/ PRESET_ID [shots dir]
const { chromium } = require('playwright');

(async () => {
  const url = process.argv[2], pid = process.argv[3], shots = process.argv[4] || '';
  const out = { errors: [], overflow: [], small: [], steps: [] };
  const browser = await chromium.launch();
  let page;
  try {
    page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true });
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => { out.errors.push('dialog: ' + d.message()); d.dismiss() });   // everything is in-page
    let inflight = 0;
    out.tries = 0; out.maxInflight = 0;
    page.on('request', r => { if (r.url().endsWith('/api/colours/try')) { out.tries++; inflight++; out.maxInflight = Math.max(out.maxInflight, inflight) } });
    const done = r => { if (r.url().endsWith('/api/colours/try')) inflight-- };
    page.on('requestfinished', done); page.on('requestfailed', done);
    await page.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForSelector('#presetGrid .pc', { timeout: 10000 });
    await page.waitForTimeout(600);
    const shot = async name => { if (shots) await page.screenshot({ path: `${shots}/${name}.png` }).catch(() => {}) };
    const width = async where => {
      const w = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth, innerWidth]);
      if (w[0] > w[2] || w[1] > w[2]) out.overflow.push(`${where}: ${w.join('/')}`);
    };
    const touch = async (sel, where) => {
      const small = await page.evaluate(s => [...document.querySelectorAll(s)].filter(b => b.offsetParent !== null || getComputedStyle(b).position === 'fixed')
        .filter(b => { const r = b.getBoundingClientRect(); return r.width && r.height })
        .map(b => [b.textContent.trim().slice(0, 30), Math.round(b.getBoundingClientRect().height), Math.round(b.getBoundingClientRect().width)])
        .filter(x => x[1] < 44 || x[2] < 44), sel);
      small.forEach(x => out.small.push(`${where}: "${x[0]}" ${x[1]}x${x[2]}`));
    };
    const hex = () => page.evaluate(() => lastHex);
    const waitHex = async (pred, ms = 4000) => { const t = Date.now(); let v;
      while (Date.now() - t < ms) { v = await hex(); if (pred(v)) return v; await page.waitForTimeout(100) } return v };
    const status = () => page.evaluate(async () => (await fetch('/api/status')).json());
    const card = () => page.locator(`#presetGrid .pc[data-id="${pid}"]`);

    // 1. play it on the house, open its colours
    await card().scrollIntoViewIfNeeded();
    await card().locator('canvas').click();
    await page.waitForFunction(id => ST.playing && ST.playing.id === id && ST.live, pid, { timeout: 6000 });
    await page.waitForTimeout(600);
    const A = await waitHex(v => v && v.length > 12);
    out.liveBefore = (await status()).live;
    await touch('.pc .cscard', 'cards');
    await card().locator('.cscard').click();
    await page.waitForSelector('#csSheet.on', { timeout: 5000 });
    await page.waitForTimeout(400);
    out.title = await page.textContent('#csTitle');
    out.layers = await page.$$eval('#csBody .csH', els => els.map(e => e.textContent.trim()));
    out.swatches = await page.$$eval('#csBody .csSw span', els => els.map(e => e.textContent.trim()));
    out.buttons = await page.$$eval('#csBar button', els => els.map(e => e.textContent.trim()));
    out.mineDisabled = await page.$eval('#csMine', b => b.disabled);
    await touch('#csSheet button', 'sheet');
    await width('sheet');
    await shot('1-colours-sheet');
    out.steps.push('open');

    // 2. change one colour: the house changes
    await page.click('#csBody .csSw >> nth=0');
    await page.waitForSelector('#csPad', { timeout: 3000 });
    await page.waitForTimeout(200);
    await touch('#csSheet button', 'chooser');
    await width('chooser');
    await page.click('.csPre button:has-text("Ice blue")');
    const B = await waitHex(v => v && v !== A);
    out.changed = B !== A;
    out.iceBlue = B.slice(0, 6);
    out.note = await page.textContent('#csNote');
    await shot('2-chooser');
    // a drag on the picker: many moves, still one request at a time
    const box = await page.locator('#csPad').boundingBox();
    const before = out.tries;
    await page.mouse.move(box.x + 10, box.y + 20); await page.mouse.down();
    for (let k = 0; k < 30; k++) { await page.mouse.move(box.x + 10 + k * (box.width - 20) / 30, box.y + 20 + k * 2); await page.waitForTimeout(12) }
    await page.mouse.up();
    await page.waitForTimeout(400);
    out.dragTries = out.tries - before;
    // a very dark colour warns
    await page.mouse.click(box.x + box.width / 2, box.y + box.height - 3);
    await page.waitForTimeout(150);
    out.darkNote = await page.textContent('#csNote');
    out.darkWarn = await page.$eval('#csNote', e => e.classList.contains('warn'));
    await shot('2b-chooser-dark');
    await page.click('.csPre button:has-text("Ice blue")');
    await page.waitForTimeout(300);
    await page.click('#csUse');
    await page.waitForSelector('#csBar #csMine', { timeout: 3000 });
    out.mineEnabled = !(await page.$eval('#csMine', b => b.disabled));
    out.swatchAfter = await page.$eval('#csBody .csSw i', i => getComputedStyle(i).backgroundColor);
    out.steps.push('changed');

    // 3. Save as my version, then put the original back
    await page.click('#csMine');
    await page.waitForFunction(() => !document.querySelector('#csSheet.on'), null, { timeout: 5000 });
    await page.waitForTimeout(800);
    out.cardTag = await card().locator('.tg').textContent();
    out.hexSaved = (await hex()) !== A;           // still showing the changed colour
    out.playingAfterSave = (await status()).playing;
    await card().scrollIntoViewIfNeeded();
    await shot('3-saved-card');
    await card().locator('.cscard').click();
    await page.waitForSelector('#csSheet.on #csOrig', { timeout: 5000 });
    out.buttonsMine = await page.$$eval('#csBar button', els => els.map(e => e.textContent.trim()));
    await page.click('#csOrig');
    out.confirmText = await page.textContent('#csOrig');
    await shot('3b-put-original-back');
    await page.click('#csOrig');
    await page.waitForFunction(() => !document.querySelector('#csSheet.on'), null, { timeout: 5000 });
    const C = await waitHex(v => v === A);
    out.restored = C === A;
    await page.waitForTimeout(500);
    out.cardTagAfter = await card().locator('.tg').textContent();
    out.steps.push('saved and restored');

    // 4. Cancel puts back what was playing
    await card().locator('.cscard').click();
    await page.waitForSelector('#csSheet.on', { timeout: 5000 });
    await page.click('#csBody .csSw >> nth=0');
    await page.click('.csPre button:has-text("Red")');
    out.cancelChanged = (await waitHex(v => v !== A)) !== A;
    await page.click('#csUse');
    await page.click('#csCancel');
    out.cancelRestored = (await waitHex(v => v === A)) === A;
    out.steps.push('cancel');

    // 5. Now playing -> Colours
    await page.evaluate(() => scrollTo(0, 0));
    await touch('#csNowBtn', 'now playing');
    await width('play');
    await shot('5-now-playing');
    await page.click('#csNowBtn');
    await page.waitForSelector('#csSheet.on', { timeout: 5000 });
    out.nowTitle = await page.textContent('#csTitle');
    await page.click('#csScrim', { position: { x: 200, y: 40 } });     // a tap outside cancels too
    await page.waitForFunction(() => !document.querySelector('#csSheet.on'), null, { timeout: 5000 });
    out.steps.push('now playing');

    // 5b. inside a playlist: Now playing -> Colours reaches the house, and says so
    await page.evaluate(async id => {
      await fetch('/api/playlists', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Requested-With': 'lights'},
        body: JSON.stringify({playlists: {Evening: {items: [{preset: id, minutes: 30}, {preset: 'candy-cane', minutes: 30}], fade: 0}}})});
      await fetch('/api/play', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Requested-With': 'lights'}, body: JSON.stringify({playlist: 'Evening'})});
    }, pid);
    await page.waitForFunction(id => ST.playing && ST.playing.kind === 'playlist' && ST.playing.item === id, pid, { timeout: 6000 });
    const P0 = await waitHex(v => v === A);
    await page.evaluate(() => scrollTo(0, 0));
    await page.click('#csNowBtn');
    await page.waitForSelector('#csSheet.on', { timeout: 5000 });
    out.plHelp = await page.textContent('#csBody .help');
    out.plPreview = await page.$$eval('#csBody .csPv', e => e.length);
    await page.waitForTimeout(600);
    await shot('5b-playlist-sheet');
    await page.click('#csBody .csSw >> nth=0');
    await page.click('.csPre button:has-text("Green")');
    out.plChanged = (await waitHex(v => v !== P0)) !== P0;
    out.plPlaying = (await status()).playing;
    await page.click('#csUse');
    await page.click('#csCancel');
    out.plRestored = (await waitHex(v => v === P0)) === P0;
    await page.evaluate(async id => fetch('/api/play', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Requested-With': 'lights'}, body: JSON.stringify({preset: id, fade: 0})}), pid);
    await page.waitForFunction(id => ST.playing && ST.playing.kind === 'preset' && ST.playing.id === id, pid, { timeout: 6000 });
    out.steps.push('playlist');

    // 5c. labels: one colour of a list reads "Colour 1", two layers alike are told apart
    await page.evaluate(() => coloursFor('paparazzi'));
    await page.waitForSelector('#csSheet.on', { timeout: 5000 });
    await page.waitForTimeout(300);
    out.papLayers = await page.$$eval('#csBody .csH', els => els.map(e => e.textContent.trim()));
    out.papSwatches = await page.$$eval('#csBody .csSw span', els => els.map(e => e.textContent.trim()));
    await shot('5c-paparazzi-labels');
    await page.click('#csBody [data-a=own]');
    await page.waitForTimeout(200);
    out.papOwn = await page.$$eval('#csBody .csSw span', els => els.map(e => e.textContent.trim()));
    await shot('5d-paparazzi-one-by-one');
    await page.click('#csCancel');
    await page.waitForFunction(() => !document.querySelector('#csSheet.on'), null, { timeout: 5000 });
    out.steps.push('labels');

    // 5e. Save as new look twice: the second never quietly replaces the first
    const askNew = async () => {
      await card().scrollIntoViewIfNeeded();
      await card().locator('.cscard').click();
      await page.waitForSelector('#csSheet.on', { timeout: 5000 });
      await page.click('#csBody .csSw >> nth=0');
      await page.click('.csPre button:has-text("Purple")');
      await page.click('#csUse');
      await page.click('#csNew');
      return page.inputValue('#csNm');
    };
    out.newName1 = await askNew();
    out.newClash1 = await page.$eval('#csClash', e => !e.hidden);
    await page.click('#csNmGo');
    await page.waitForFunction(() => !document.querySelector('#csSheet.on'), null, { timeout: 5000 });
    await page.waitForTimeout(500);
    out.newName2 = await askNew();
    out.newClash2 = await page.$eval('#csClash', e => !e.hidden);
    await page.fill('#csNm', out.newName1);
    out.clashText = await page.textContent('#csClash');
    out.clashBtn = await page.textContent('#csNmGo');
    await touch('#csSheet button', 'save as new');
    await width('save as new');
    await page.waitForTimeout(2600);           // the "Saved as" note from before has gone
    await shot('9b-save-as-new-clash');
    await page.click('#csNmGo');                   // one tap does not replace it
    out.clashBtn2 = await page.textContent('#csNmGo');
    out.sheetStillOpen = await page.$eval('#csSheet', e => e.classList.contains('on'));
    await page.fill('#csNm', out.newName2);
    out.clashGone = await page.$eval('#csClash', e => e.hidden);
    await page.click('#csNmGo');
    await page.waitForFunction(() => !document.querySelector('#csSheet.on'), null, { timeout: 5000 });
    await page.waitForTimeout(500);
    out.looks = await page.evaluate(() => PRESETS.filter(p => / \(my colours/.test(p.name)).map(p => [p.id, p.name]));
    await page.evaluate(async id => fetch('/api/play', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Requested-With': 'lights'}, body: JSON.stringify({preset: id, fade: 0})}), pid);
    await page.waitForFunction(id => ST.playing && ST.playing.kind === 'preset' && ST.playing.id === id, pid, { timeout: 6000 });
    await waitHex(v => v === A);
    out.steps.push('save as new');

    // 6. Shows: the dimming sliders
    await page.click('#nav button[data-t="shows"]');
    await page.waitForTimeout(300);
    await page.click('#showSeg button[data-v="sched"]');
    await page.waitForTimeout(300);
    await page.locator('#dmTry').scrollIntoViewIfNeeded();
    await shot('6-dimming-before');
    const setRange = (id, v) => page.$eval(id, (el, v) => { el.value = v; el.dispatchEvent(new Event('input', { bubbles: true })) }, v);
    await page.check('#dmEn');
    await setRange('#dmLvl', 40);
    await setRange('#dmFade', 60);
    out.lvlOut = await page.textContent('#dmLvlO');
    out.fadeOut = await page.textContent('#dmFadeO');
    out.dimHelp = await page.textContent('#dmHelp');
    await touch('#schedCard #dmTry', 'dimming');
    await width('dimming');
    // Try it now: the house dims, Stop puts it back
    const lum = h => { let s = 0; for (let i = 0; i < h.length; i += 6) s += parseInt(h.substr(i, 2), 16) + parseInt(h.substr(i + 2, 2), 16) + parseInt(h.substr(i + 4, 2), 16); return s };
    const L0 = lum(await hex());
    await page.click('#dmTry');
    await page.waitForTimeout(150);
    out.tryText = await page.textContent('#dmTry');
    out.tryStatus = (await status()).dim_try;
    const L1 = lum(await waitHex(v => lum(v) < L0 * 0.8));
    out.dimmed = L1 < L0 * 0.8;
    await page.locator('#dmTry').scrollIntoViewIfNeeded();
    await shot('6b-dimming-trying');
    await page.click('#dmTry');
    out.tryAfter = (await status()).dim_try;
    out.undimmed = lum(await waitHex(v => lum(v) > L0 * 0.95)) > L0 * 0.95;
    out.tryTextAfter = await page.textContent('#dmTry');
    await page.click('#schedCard button:has-text("Save schedule")');
    await page.waitForTimeout(500);
    await page.reload({ waitUntil: 'load' });
    await page.waitForSelector('#presetGrid .pc', { state: 'attached', timeout: 10000 });
    await page.waitForTimeout(500);
    await page.click('#nav button[data-t="shows"]');
    await page.click('#showSeg button[data-v="sched"]');
    await page.waitForTimeout(300);
    out.reloaded = await page.evaluate(() => [$('dmEn').checked, +$('dmLvl').value, +$('dmFade').value, $('dmLvlO').textContent, $('dmFadeO').textContent]);
    out.saved = await page.evaluate(async () => (await (await fetch('/api/schedule')).json()).dim);
    await page.locator('#dmTry').scrollIntoViewIfNeeded();
    await shot('6c-dimming-after-reload');
    out.steps.push('dimming');

    // 7. a schedule saved elsewhere (0.33, 7 min; 180 min) is shown as it is and saved back unchanged
    const keep = async dim => {
      await page.evaluate(async dim => {
        await fetch('/api/schedule', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Requested-With': 'lights'}, body: JSON.stringify({schedule: {dim}})});
      }, dim);
      await page.reload({ waitUntil: 'load' });
      await page.waitForSelector('#presetGrid .pc', { state: 'attached', timeout: 10000 });
      await page.waitForTimeout(400);
      await page.click('#nav button[data-t="shows"]');
      await page.click('#showSeg button[data-v="sched"]');
      await page.waitForTimeout(300);
      const shown = await page.evaluate(() => [$('dmLvlO').textContent, $('dmFadeO').textContent, $('dmHelp').textContent]);
      await page.click('#schedCard button:has-text("Save schedule")');
      await page.waitForTimeout(400);
      return [shown, await page.evaluate(async () => (await (await fetch('/api/schedule')).json()).dim)];
    };
    [out.odd, out.oddSaved] = await keep({enabled: true, from: '22:30', level: 0.33, fade_min: 7});
    await page.locator('#dmTry').scrollIntoViewIfNeeded();
    await shot('6d-dimming-odd-values');
    [out.long, out.longSaved] = await keep({enabled: true, from: '22:00', level: 0.5, fade_min: 180});
    // moving a slider writes the slider's value
    await page.$eval('#dmFade', el => { el.value = 45; el.dispatchEvent(new Event('input', { bubbles: true })) });
    await page.click('#schedCard button:has-text("Save schedule")');
    await page.waitForTimeout(400);
    out.movedSaved = await page.evaluate(async () => (await (await fetch('/api/schedule')).json()).dim);
    out.steps.push('kept');
  } catch (e) {
    out.errors.push('test: ' + e.message);
    out.atFailure = await page.evaluate(() => ({playing: ST.playing, live: ST.live, sheet: !!document.querySelector('#csSheet.on')})).catch(() => null);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
