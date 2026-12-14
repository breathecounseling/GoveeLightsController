// Playwright check of the retired Peak pictures in the app on an iPhone-sized screen (run by
// tests/test_r16_retire_pictures_ui.py against fake boxes from tools/fake_govee.py). The
// owner, Dec 2026: "instead of images, focus on making the lights cool in other ways".
//   1. Play: the preset grid, Featured strip and filter chips hold no old picture; a
//      collapsed "Old pictures" section below the grid holds every one of them.
//   2. Open it and tap one: it plays on the house (still playable).
//   3. Long-press it: it opens in the editor (still editable).
//   4. Shows: the playlist item picker and the show list put them under "Old pictures".
// No JS errors, no horizontal scroll, 44 px touch targets.
// usage: NODE_PATH=$(npm root -g) node tests/ui_old_pictures.js http://127.0.0.1:PORT/ [shots dir]
const { chromium } = require('playwright');

(async () => {
  const url = process.argv[2], shots = process.argv[3] || '';
  const out = { errors: [], overflow: [], small: [], steps: [] };
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true });
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => d.accept('Old pictures test'));
    await page.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForSelector('#presetGrid .pc', { timeout: 10000 });
    await page.waitForTimeout(600);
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
    const ids = sel => page.evaluate(s => [...document.querySelectorAll(s)].map(e => e.dataset.id), sel);
    // 1. the main lists
    out.grid = await ids('#presetGrid .pc');
    out.featured = await ids('#featStrip .pc');
    out.chips = await page.evaluate(() => [...document.querySelectorAll('#filters .chip')].map(c => c.dataset.f));
    out.oldShown = await page.evaluate(() => getComputedStyle(document.querySelector('#oldPics')).display !== 'none');
    out.oldOpen = await page.evaluate(() => document.querySelector('#oldPics').open);
    out.oldCount = await page.textContent('#oldPicsN');
    out.old = await ids('#oldGrid .pc');
    // every chip's list, too
    out.chipLeaks = [];
    for (const f of out.chips) {
      await page.click(`#filters .chip[data-f="${f}"]`);
      await page.waitForTimeout(150);
      const g = await ids('#presetGrid .pc');
      const bad = g.filter(id => out.old.includes(id));
      if (bad.length) out.chipLeaks.push(`${f}: ${bad.join(',')}`);
    }
    await page.click('#filters .chip[data-f="all"]');
    // each chip reloads the list from the server; on a busy machine the last answer can land
    // seconds later and grow the grid above the old pictures, so wait for the whole list
    await page.waitForFunction(n => document.querySelector('#filters .chip[data-f="all"]').classList.contains('on')
      && document.querySelectorAll('#presetGrid .pc').length === n, out.grid.length, { timeout: 30000 }).catch(() => {});
    await page.waitForTimeout(200);
    out.steps.push('lists');
    await width('play');
    await touch('#oldPics summary', 'old pictures');
    // 2. open the section and play one
    if (shots) { await page.locator('#oldPics').scrollIntoViewIfNeeded(); await page.screenshot({ path: shots + '/old-pictures-closed.png' }).catch(() => {}) }
    await page.click('#oldPics summary');
    await page.waitForTimeout(300);
    out.oldOpenAfter = await page.evaluate(() => document.querySelector('#oldPics').open);
    const card = page.locator('#oldGrid .pc[data-id="peak-wreath"]');
    await card.scrollIntoViewIfNeeded();
    await width('old pictures open');
    // the thumbnails load as they scroll into view (IntersectionObserver): once the section is
    // open and on screen, the cards there draw something, not blank black boxes
    const litThumbs = () => page.evaluate(() => [...document.querySelectorAll('#oldGrid .pc')].filter(el => {
      const r = el.getBoundingClientRect(); if (r.bottom < 0 || r.top > innerHeight) return false;
      const c = el.querySelector('canvas'); if (!c || !c.width || !c.height) return false;
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      for (let k = 0; k < d.length; k += 4) if (d[k] + d[k + 1] + d[k + 2] > 90) return true;
      return false;
    }).map(el => el.dataset.id));
    out.oldThumbsOnScreen = await page.evaluate(() => [...document.querySelectorAll('#oldGrid .pc')].filter(el => {
      const r = el.getBoundingClientRect(); return r.bottom >= 0 && r.top <= innerHeight }).length);
    // (the server renders each thumbnail on first request: give the ones on screen time to arrive)
    for (let k = 0; k < 40; k++) {
      out.oldThumbsLit = await litThumbs();
      if (out.oldThumbsLit.length >= out.oldThumbsOnScreen) break;
      await page.waitForTimeout(500);
    }
    if (shots) await page.locator('#oldPics').screenshot({ path: shots + '/old-pictures.png' }).catch(() => {});
    await card.click();
    await page.waitForTimeout(800);
    out.playing = await page.evaluate(async () => { const s = await (await fetch('/api/status')).json(); return s.playing && s.playing.id });
    out.steps.push('played');
    // 3. long-press opens it in the editor (once the card shows it playing and the page has settled:
    //    a status update can move the card out from under the pointer, which ends a press)
    await page.waitForFunction(() => { const c = document.querySelector('#oldGrid .pc[data-id="peak-wreath"]'); return c && c.classList.contains('on') }, null, { timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(600);
    await card.hover();
    await card.dispatchEvent('pointerdown');
    await page.waitForTimeout(900);
    await card.dispatchEvent('pointerup').catch(() => {});
    await page.waitForFunction(() => document.querySelector('#s-create').classList.contains('on'), null, { timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(300);
    out.editorName = await page.evaluate(() => (window.draft && draft.name) || (typeof draft !== 'undefined' && draft && draft.name) || '');
    out.editorTab = await page.evaluate(() => document.querySelector('#s-create').classList.contains('on'));
    out.steps.push('editor');
    // 4. Shows: playlist picker and show list
    await page.click('#nav button[data-t="shows"]');
    await page.waitForTimeout(500);
    out.showGroups = await page.evaluate(() => [...document.querySelectorAll('#shSel optgroup')].map(g => [g.label, [...g.querySelectorAll('option')].map(o => o.value)]));
    await page.click('#showSeg button[data-v="lists"]');
    await page.waitForTimeout(200);
    await page.click('#v-lists button:has-text("New")');       // named in the app's own sheet (no browser pop-up)
    await page.waitForSelector('#sheet.on #aplName');
    await page.fill('#aplName', 'Old pictures test');
    await page.click('#aplMake');
    await page.waitForTimeout(400);
    await page.click('#plAdd');
    await page.waitForTimeout(200);
    out.plFirst = await page.evaluate(() => document.querySelector('#plItems select').value);
    out.plGroups = await page.evaluate(() => [...document.querySelectorAll('#plItems select optgroup')].map(g => [g.label, [...g.querySelectorAll('option')].map(o => o.value)]));
    out.plMain = await page.evaluate(() => [...document.querySelectorAll('#plItems select > option')].map(o => o.value));
    await width('shows');
    out.steps.push('shows');
  } catch (e) {
    out.errors.push('test: ' + e.message);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
