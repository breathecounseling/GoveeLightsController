// The radio station end to end, on an iPhone-sized screen (run by tests/test_station_e2e.py
// against a real controller and server driving fake boxes; nothing is stubbed here):
//  1. Play -> 📻 Radio station -> 🎵 Add a new song file, twice: each song is studied in the
//     page, its map kept by the server and its sound sent as a WAV (PUT /api/song/audio).
//  2. The playlist (reordered and put back), On air from sunset until 10 pm, 88.1 FM.
//  3. Prints "READY {...}" and waits: the test moves the station's clock to sunset.
//  4. On air: the sheet and the Play card; 🪧 Print the yard sign.
//  5. The visitor page: 🎧 Listen on your phone, its audio clock sampled for the test to line
//     up with the station's player.
// Prints one JSON line at the end. Owner screenshots go to the shot dir when given.
// usage: NODE_PATH=$(npm root -g) node tests/ui_station_e2e.js URL visitor-token songA.wav songB.wav [shot-dir]
const { chromium } = require('playwright');

(async () => {
  const [url, tok, songA, songB, shots] = process.argv.slice(2);
  const out = { errors: [], overflow: [], small: [], steps: [], dialogs: [], puts: [] };
  const browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });
  try {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, hasTouch: true, isMobile: true,
      timezoneId: 'America/Denver' });
    await context.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    const page = await context.newPage();
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => { out.dialogs.push(d.message()); d.accept() });
    page.on('response', r => { const u = new URL(r.url()); if (u.pathname === '/api/song/audio' && r.request().method() === 'PUT')
      out.puts.push({ id: u.searchParams.get('id'), part: +u.searchParams.get('part'), parts: +u.searchParams.get('parts'), status: r.status() }) });
    const width = async (p, where) => {
      const w = await p.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth, innerWidth]);
      if (w[0] > w[2] || w[1] > w[2]) out.overflow.push(`${where}: ${w.join('/')}`);
    };
    const touch = async (p, sel, where) => {
      const small = await p.evaluate(s => [...document.querySelectorAll(s)].filter(b => b.offsetParent !== null)
        .map(b => [b.textContent.trim().slice(0, 30) || b.id || b.getAttribute('aria-label'), Math.round(b.getBoundingClientRect().height), Math.round(b.getBoundingClientRect().width)])
        .filter(x => x[1] < 44 || x[2] < 44), sel);
      small.forEach(x => out.small.push(`${where}: "${x[0]}" ${x[1]}x${x[2]}`));
    };
    const shot = async (p, name) => { if (shots) await p.screenshot({ path: `${shots}/${name}.png` }).catch(e => out.errors.push('shot: ' + e.message)) };
    const SHEET = '#sheet button:not([hidden]), #sheet select, #sheet input[type=time], #sheet input[type=text], #sheet a.btnlink';
    const sheetTo = (p, sel) => p.evaluate(s => { const sh = $('sheet'), e = document.querySelector(s);
      sh.scrollTop += e.getBoundingClientRect().top - sh.getBoundingClientRect().top - 60 }, sel);
    const stat = sel => page.evaluate(s => document.querySelector(s + ' [data-stn="stat"] span').textContent, sel);

    await page.goto(url, { waitUntil: 'load' });
    await page.waitForFunction(() => typeof refresh === 'function' && ST && ST.runs, null, { timeout: 15000 });
    out.lazy = await page.evaluate(() => !window.songSendSound);         // no station set up: station.js waits for its card
    await page.locator('#stnCard').scrollIntoViewIfNeeded();
    await page.waitForFunction(() => STN.s, null, { timeout: 15000 });
    out.card0 = await stat('#stnCard');
    await page.click('#stnOpen');
    await page.waitForSelector('#sheet.on #stnSheet', { timeout: 5000 });
    out.steps.push('sheet');

    // ---- two songs, studied here and sent to the lights computer with their sound
    for (const f of [songA, songB]){
      await page.setInputFiles('#stnFile', f);
      await page.waitForFunction(() => STN.importing, null, { timeout: 5000 }).catch(() => {});
      await page.waitForFunction(() => !STN.importing && /Added|playlist/.test($('stnAddNote').textContent), null, { timeout: 150000 });
      (out.added ||= []).push(await page.evaluate(() => $('stnAddNote').textContent));
    }
    await page.waitForTimeout(300);
    out.playlist = await page.evaluate(() => STN.s.playlist.slice());
    out.rows = await page.evaluate(() => [...document.querySelectorAll('#stnList .strow')].map(r => r.textContent.replace(/\s+/g, ' ').trim()));
    out.steps.push('songs');
    // the playlist: the second song up, then back down (the order stays A, B)
    await page.click('#stnList .strow[data-i="1"] [data-act="up"]');
    await page.waitForFunction(o => STN.s.playlist[0] === o[1], out.playlist, { timeout: 5000 });
    out.reordered = await page.evaluate(() => STN.s.playlist.slice());
    await sheetTo(page, '#stnList');
    await shot(page, '3-playlist-edit');
    await page.click('#stnList .strow[data-i="0"] [data-act="down"]');
    await page.waitForFunction(o => STN.s.playlist[0] === o[0], out.playlist, { timeout: 5000 });
    out.steps.push('playlist');
    // on air from sunset until 10 pm
    await page.click('#stnMode [data-v="sunset"]');
    await page.waitForFunction(() => STN.s.schedule.mode === 'sunset', null, { timeout: 5000 });
    await page.fill('#stnEnd', '22:00'); await page.dispatchEvent('#stnEnd', 'change');
    await page.waitForTimeout(1500);                            // the sheet's next look at the station
    out.offAir = await stat('#stnSheet');
    await page.evaluate(() => document.activeElement && document.activeElement.blur());
    await sheetTo(page, '#stnMode');
    await shot(page, '4-on-air-schedule');
    // the frequency
    await page.fill('#stnFreq', '88.1'); await page.press('#stnFreq', 'Enter');
    await page.waitForFunction(() => STN.s.frequency === '88.1', null, { timeout: 5000 });
    await sheetTo(page, '#stnFreq');
    await shot(page, '5-frequency');
    await width(page, 'sheet set up'); await touch(page, SHEET, 'sheet set up');
    out.steps.push('settings');

    // ---- the test moves the station's clock to sunset
    console.log('READY ' + JSON.stringify({ playlist: out.playlist }));
    await page.evaluate(() => { $('sheet').scrollTop = 0 });
    await page.waitForFunction(() => STN.s && STN.s.on_air && STN.s.now, null, { timeout: 30000, polling: 100 });
    out.onAirAt = Date.now();
    await page.waitForTimeout(2500);
    out.onAir = { stat: await stat('#stnSheet'), next: await page.textContent('#stnSheet [data-stn="next"]'),
      btn: await page.textContent('#stnSheet [data-stn="play"]'), cur: await page.evaluate(() => (document.querySelector('#stnList .strow.cur b') || {}).textContent) };
    await shot(page, '2-station-sheet');
    await width(page, 'sheet on air'); await touch(page, SHEET, 'sheet on air');
    out.steps.push('on air');
    // the yard sign (print stubbed: the preview is what the owner sees)
    await page.evaluate(() => { const o = window.open; window.open = (...a) => { const w = o.apply(window, a); if (w) w.print = () => { w.__printed = true }; return w } });
    await sheetTo(page, '#stnSheet .stfoot');
    const [pop] = await Promise.all([context.waitForEvent('page', { timeout: 8000 }), page.click('#stnSheet .stfoot button')]);
    await pop.waitForFunction(() => document.body && document.getElementById('fm') && window.__printed, null, { timeout: 8000 }).catch(() => {});
    await pop.setViewportSize({ width: 390, height: 844 }).catch(() => {});
    out.sign = await pop.evaluate(() => ({ text: document.body.innerText, fm: document.getElementById('fm') && document.getElementById('fm').textContent,
      qr: !!document.querySelector('#qr svg'), printed: !!window.__printed }));
    await shot(pop, '6-sign-print-preview');
    await pop.close();
    // the Play card on air
    await page.click('#sheet h3 button');
    await page.waitForTimeout(500);
    await page.evaluate(() => { const r = $('stnCard').getBoundingClientRect(); scrollBy(0, r.top - 80) });
    await page.waitForTimeout(300);
    out.card = { stat: await stat('#stnCard'), air: await page.evaluate(() => $('stnCard').classList.contains('air')),
      freq: await page.textContent('#stnFreqT'), name: await page.textContent('#stnCard [data-stn="name"]') };
    await width(page, 'card on air'); await touch(page, '#stnCard button:not([hidden])', 'card on air');
    await shot(page, '1-play-card-on-air');
    out.steps.push('sign');

    // ---- the visitor page: Listen on your phone, against the real station
    const vis = await context.newPage();
    vis.on('pageerror', e => out.errors.push('visitor pageerror: ' + e.message));
    vis.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('visitor console: ' + m.text()) });
    await vis.goto(new URL(`/visit/${tok}`, url).href, { waitUntil: 'load' });
    await vis.waitForFunction(() => !document.getElementById('radio').hidden, null, { timeout: 10000 });
    out.visitor = await vis.evaluate(() => ({ freq: document.getElementById('fmFreq').textContent, now: document.getElementById('fmNow').textContent,
      btn: document.getElementById('lsBtn').textContent }));
    await vis.click('#lsBtn');
    await vis.waitForFunction(() => R.a && !R.a.paused && R.a.currentTime > 0, null, { timeout: 15000 });
    out.visStart = Date.now();
    out.vis = [];
    while (Date.now() - out.visStart < 12000){
      await vis.waitForTimeout(250);
      out.vis.push(await vis.evaluate(() => [performance.timeOrigin + performance.now(), R.a.currentTime, R.a.paused ? 1 : 0, R.id, R.a.playbackRate]));
    }
    out.visPlaying = await vis.evaluate(() => document.getElementById('lsNow').textContent);
    await width(vis, 'visitor'); await touch(vis, '#radio button:not([hidden])', 'visitor listening');
    await vis.evaluate(() => document.getElementById('radio').scrollIntoView({ block: 'start' }));
    await shot(vis, '7-visitor-listen');
    await vis.click('#lsBtn');
    await vis.close();
    out.steps.push('visitor');
  } catch (e) {
    out.errors.push('test: ' + (e && e.stack || e));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
