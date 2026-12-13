// Playwright check of More -> Map from the street at phone width (run by tests/test_r16_street_map_ui.py):
// no JS errors, no horizontal scroll at 390 px, 44 px touch targets, and the marker walk, marking
// corners, tape measurements, photo taps, Use this map and Undo last.
// usage: NODE_PATH=$(npm root -g) node tests/ui_street_map.js http://127.0.0.1:PORT/ [shot dir]
const { chromium } = require('playwright');
// a 40 x 30 grey PNG (the photo the owner picks)
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAACgAAAAeCAIAAADRv8uKAAAAK0lEQVR4nO3NoQ0AAAgDsN2JRvO/5AwQTeqb6jkRsVgsFovFYrFYLBb/jRcQen6Msb8uLwAAAABJRU5ErkJggg==', 'base64');

(async () => {
  const url = process.argv[2], shots = process.argv[3] || '';
  const out = { errors: [], overflow: [], small: [], steps: [], texts: {} };
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true });
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    let refusing = false;
    page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text()) && !(refusing && /400/.test(m.text()))) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => d.accept());
    await page.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForTimeout(800);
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
    const shot = async (name, sel) => { if (!shots) return; await page.evaluate(() => document.getElementById('toast').classList.remove('show')); await page.locator(sel).screenshot({ path: `${shots}/${name}.png` }).catch(() => {}) };
    const waitBig = async (re) => page.waitForFunction(r => { const b = document.querySelector('#smWalk .big'); return b && new RegExp(r).test(b.textContent) }, re.source, { timeout: 8000 });
    const toastText = async () => page.textContent('#toast');

    await page.click('#nav button[data-t="more"]');
    await page.locator('#smCard').scrollIntoViewIfNeeded();
    await page.waitForSelector('#smRuns .smrun', { timeout: 8000 });
    out.steps.push('card');
    out.texts.summary = await page.textContent('#smSum');
    await page.click('#smRuns .smrun:first-child details summary');
    await width('card');
    await touch('#smCard button, #smCard summary', 'card');
    await shot('card', '#smCard');

    // the marker on Eaves: it starts on the first corner's guess (bulb 1)
    await page.click('#smRuns .smrun:first-child button[data-a="walk"]');
    await waitBig(/^Bulb 1$/);
    out.steps.push('walk');
    await width('walk');
    await touch('#smWalk button, #smWalk summary', 'walk');
    await shot('walk', '#sheet');
    await page.click('#smLms .lm >> nth=0');                  // bulb 1 is the first corner
    await page.waitForFunction(() => /✓ bulb 1\b/.test(document.querySelector('#smLms .lm').textContent), null, { timeout: 8000 });
    for (const by of ['10', '10', '10', '1']) {
      await page.click(`#smWalk .step button[data-by="${by}"]`);
      await page.waitForTimeout(150);
    }
    await waitBig(/^Bulb 32$/);
    out.texts.near = await page.evaluate(() => (document.querySelector('#smLms .lm.near') || {}).textContent || '');
    await page.click('#smLms .lm.near');                       // the corner the drawing put at bulb 31 is really on 32
    await page.waitForFunction(() => [...document.querySelectorAll('#smLms .lm.done')].length === 2, null, { timeout: 8000 });
    out.steps.push('marked');
    await shot('walk-marked', '#sheet');
    // out of order: the far end can't be before the corner just marked
    await page.click('#smWalk .step button[data-by="-10"]');
    await waitBig(/^Bulb 22$/);
    refusing = true;
    await page.click('#smLms .lm >> nth=-1');
    await page.waitForTimeout(500);
    out.texts.refused = await toastText();
    refusing = false;
    // the jump button goes to the next corner's guess
    await page.click('#smWalk button[data-a="next"]');
    await waitBig(/^Bulb 4\d$/);
    out.texts.jump = await page.textContent('#smWalk .big');
    out.texts.banner = await page.evaluate(() => document.querySelector('#banners').textContent);
    await page.click('#smWalk button[data-a="done"]');
    await page.waitForFunction(() => !document.querySelector('#sheet').classList.contains('on'), null, { timeout: 8000 });
    out.steps.push('done');
    await page.waitForFunction(() => /2 of \d+ corners marked/.test(document.querySelector('#smRuns').textContent), null, { timeout: 8000 });

    // tape: one unreadable, then a good one
    await page.click('#smCard button:has-text("Tape measurements")');
    await page.waitForSelector('.smm input[data-id]', { timeout: 8000 });
    await width('tape');
    await touch('.smm button, .smm summary', 'tape');
    const first = page.locator('.smm input[data-id]').first();
    refusing = true;
    await first.fill('lots');
    await page.click('.smm button[data-a="save"]');
    await page.waitForTimeout(400);
    out.texts.unreadable = await toastText();
    refusing = false;
    await first.fill("31' 6\"");
    await page.click('.smm button[data-a="save"]');
    await page.waitForFunction(() => !document.querySelector('#sheet').classList.contains('on'), null, { timeout: 8000 });
    out.steps.push('tape');

    // a photo with a tap on each marked corner
    await page.click('#smCard button:has-text("Tap a photo")');
    await page.setInputFiles('#smFile', { name: 'house.png', mimeType: 'image/png', buffer: PNG });
    await page.waitForSelector('#smPhC', { timeout: 8000 });
    const box = await page.locator('#smPhC').boundingBox();
    const opts = await page.locator("#smWhat option").count();
    for (let k = 0; k < Math.min(3, opts); k++) {
      await page.selectOption('#smWhat', String(k));
      await page.locator('#smPhC').click({ position: { x: box.width * (0.2 + 0.3 * k), y: box.height * (0.5 - 0.1 * k) } });
    }
    await width('photo');
    await touch('#smPh button', 'photo');
    await shot('photo', '#sheet');
    await page.click('#smPh button[data-a="save"]');
    await page.waitForFunction(() => /taps/.test(document.querySelector('#smPhList').textContent), null, { timeout: 8000 });
    out.texts.photo = await page.textContent('#smPhList');
    out.steps.push('photo');
    await page.click('#sheet h3 button');
    await page.waitForFunction(() => !document.querySelector('#sheet').classList.contains('on'), null, { timeout: 8000 });

    // use it, then undo
    await page.waitForSelector('#smUse button.pri:not([disabled])', { timeout: 8000 });
    out.texts.use = await page.textContent('#smUse');
    await shot('card-ready', '#smCard');
    await page.click('#smUse button.pri');
    await page.waitForTimeout(600);
    out.texts.applied = await toastText();
    out.steps.push('applied');
    await page.click('#smUse button:has-text("Undo last")');
    await page.waitForTimeout(600);
    out.texts.undo = await toastText();
    out.steps.push('undone');
    await width('end');
  } catch (e) {
    out.errors.push('flow: ' + e.message);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
