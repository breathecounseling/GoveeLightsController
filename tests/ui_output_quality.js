// Playwright check of More -> Output health and Match the runs -> "Make it look its best" at phone
// width (run by tests/test_r16_output_quality.py): no JS errors, no horizontal scroll at 390 px,
// 44 px touch targets, the per-box verdicts, the diagnostics report, and the five guided steps.
// usage: NODE_PATH=$(npm root -g) node tests/ui_output_quality.js URL [shot-dir]
const { chromium } = require('playwright');

(async () => {
  const url = process.argv[2], shots = process.argv[3] || '';
  const out = { errors: [], overflow: [], small: [], steps: [], swatches: [], nudges: [] };
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true });
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => d.accept());
    await page.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForTimeout(800);
    await page.click('#nav button[data-t="more"]');
    await page.waitForSelector('#ohBoxes .ohb', { timeout: 8000 });
    const api = async p => page.evaluate(async p => (await fetch('/api/' + p)).json(), p);
    const width = async where => {
      const w = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth, innerWidth]);
      if (w[0] > w[2] || w[1] > w[2]) out.overflow.push(`${where}: ${w.join('/')}`);
    };
    const touch = async (where, sel) => {
      const small = await page.evaluate(sel => [...document.querySelectorAll(sel)]
        .filter(b => b.offsetParent !== null)
        .map(b => [b.textContent.trim().slice(0, 30), Math.round(b.getBoundingClientRect().height), Math.round(b.getBoundingClientRect().width)])
        .filter(x => x[1] < 44 || x[2] < 44), sel);
      small.forEach(x => out.small.push(`${where}: "${x[0]}" ${x[1]}x${x[2]}`));
    };
    // ---- Output health
    out.boxes = await page.$$eval('#ohBoxes .ohb', b => b.map(x => [x.querySelector('.ohd').className, x.querySelector('b').textContent, x.querySelector('small').textContent]));
    out.pace = await page.textContent('#ohPace');
    await width('health');
    await touch('health', '#ohCard button');
    await page.locator('#ohCard').scrollIntoViewIfNeeded();
    if (shots) await page.locator('#ohCard').screenshot({ path: shots + '/output-health.png' });
    out.steps.push('health');
    await page.click('#ohCopy');
    await page.waitForFunction(() => document.querySelector('#toast').classList.contains('show') || document.querySelector('#ohRep'));
    out.report = await page.evaluate(async () => (await fetch('/api/report')).text());
    out.steps.push('report');
    // ---- Make it look its best
    await page.locator('#matchCard').scrollIntoViewIfNeeded();
    await page.click('#lbGo');
    await page.waitForSelector('#lbBox:not([hidden]) h3');
    for (let k = 0; k < 5; k++) {
      await page.waitForFunction(k => document.querySelector('#lbBox .lbs').textContent.includes(`Step ${k + 1} of 5`), k);
      await page.waitForFunction(() => !!document.querySelector('#mtSw button.on'));
      await page.waitForTimeout(250);
      const st = await api('status');
      out.swatches.push(st.match && st.match.color);
      out.nudges.push(await page.$$eval('#mtRuns .mtr:nth-child(1) .nb button', b => b.map(x => x.dataset.n)));
      await width('step ' + (k + 1));
      await touch('step ' + (k + 1), '#matchCard button:not(.ghost), #matchCard summary');
      if (k === 1) {                                     // brightness: the Eaves come down
        await page.click('#mtRuns .mtr:nth-child(1) button[data-n="dimmer"]');
        await page.waitForFunction(() => /95% bright/.test(document.querySelector('#mtRuns .mtr:nth-child(1) small').textContent));
      }
      if (k === 3) {                                     // soft colours: the Peak washed out
        await page.click('#mtRuns .mtr:nth-child(2) button[data-n="deeper"]');
        await page.waitForFunction(() => /deeper/.test(document.querySelector('#mtRuns .mtr:nth-child(2) small').textContent));
      }
      if (k === 4) {                                     // dim end: the Accent flickers
        await page.click('#mtRuns .mtr:nth-child(3) button[data-n="steadier"]');
        await page.waitForSelector('#mtRuns .mtr:nth-child(3) button[data-n="smoother"]');
        out.afterSteadier = await page.$$eval('#mtRuns .mtr:nth-child(3) .nb button', b => b.map(x => x.textContent));
        if (shots) await page.locator('#matchCard').screenshot({ path: shots + '/look-its-best-dim.png' });
      }
      if (k === 0 && shots) await page.locator('#matchCard').screenshot({ path: shots + '/look-its-best-1.png' });
      await page.click('#lbBox button.pri');
    }
    await page.waitForSelector('#lbBox[hidden]', { state: 'attached' });
    await page.waitForTimeout(300);
    out.matchAfter = (await api('status')).match;
    out.cal = (await api('status')).runs.map(r => r.cal);
    out.defaultNudges = await page.$$eval('#mtRuns .mtr:nth-child(1) .nb button', b => b.map(x => x.dataset.n));
    out.goVisible = await page.evaluate(() => !document.querySelector('#lbGo').hidden);
    out.steps.push('guided');
  } catch (e) {
    out.errors.push('flow: ' + e.message);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
