// Playwright check of how the effect creator loads and how hard it leans on the house
// (run by tests/test_creator_perf_ui.py against fake boxes from tools/fake_govee.py, with a
// six-layer look on the lights). Phone-sized screen, optional CPU throttle (Chrome DevTools).
//   first open / repeat open: bytes over the wire (the live stream not counted)
//   Create usable: ms until the layer list and its panel are drawn (on a slow network if asked)
//   effect picker: ms until the tiles in sight are drawn, bytes for them, tile requests before
//     and after scrolling, and tile requests in the 2 s after the sheet closes
//   Mix: the blend tiles of the whole look
//   stream: preview frames a second
// It prints one JSON line; the phase times (Date.now()) let the test line them up with the
// frames the house got. No JS errors, no horizontal scroll, the picker tiles 44 px or more.
// usage: NODE_PATH=$(npm root -g) node tests/ui_creator_perf.js URL [cpu-rate] [slow-net 0/1] [shot-dir]
const { chromium } = require('playwright');

(async () => {
  const [url, rateArg, slowArg, shots] = process.argv.slice(2);
  const rate = +(rateArg || 1), slow = slowArg === '1';
  const out = { errors: [], overflow: [], small: [], steps: [], phases: {} };
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, hasTouch: true, isMobile: true });
  await ctx.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
  try {
    let page = await ctx.newPage();
    const watch = async (page) => {
      page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
      page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('console: ' + m.text()) });
      const cdp = await ctx.newCDPSession(page);
      await cdp.send('Network.enable');
      if (rate > 1) await cdp.send('Emulation.setCPUThrottlingRate', { rate });
      const reqs = new Map();          // requestId -> {url, t, bytes, status}
      cdp.on('Network.requestWillBeSent', e => reqs.set(e.requestId, { url: e.request.url, t: Date.now(), bytes: 0, status: 0 }));
      cdp.on('Network.responseReceived', e => { const r = reqs.get(e.requestId); if (r) r.status = e.response.status });
      cdp.on('Network.responseReceivedExtraInfo', e => { const r = reqs.get(e.requestId); if (r) r.wire = e.statusCode });   // 304 here when the phone's copy was still good
      cdp.on('Network.dataReceived', e => { const r = reqs.get(e.requestId); if (r) r.bytes += e.encodedDataLength });
      cdp.on('Network.loadingFinished', e => { const r = reqs.get(e.requestId); if (r) { r.bytes = Math.max(r.bytes, e.encodedDataLength); r.done = Date.now() } });
      return { cdp, reqs };
    };
    const sum = (reqs, from, to, test) => { let b = 0, n = 0;
      for (const r of reqs.values()) if (r.t >= from && r.t <= to && !/\/api\/stream/.test(r.url) && (!test || test(r.url))) { b += r.bytes; n++ }
      return { kB: Math.round(b / 102.4) / 10, requests: n } };
    const width = async (where) => {
      const w = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth, innerWidth]);
      if (w[0] > w[2] || w[1] > w[2]) out.overflow.push(`${where}: ${w.join('/')}`);
    };
    const ready = () => page.waitForFunction(() => typeof refresh === 'function' && typeof ST === 'object' && ST && ST.runs
      && document.querySelector('#s-play .card'), null, { timeout: 30000 });
    const shot = async name => { if (shots) await page.screenshot({ path: `${shots}/${name}.png` }).catch(e => out.errors.push('shot: ' + e.message)) };

    // ---- first open (a fresh phone: nothing cached)
    let w = await watch(page);
    let t0 = Date.now();
    await page.goto(url, { waitUntil: 'load' });
    await ready();
    await page.waitForTimeout(2500);         // the boot calls and the preset cards in sight
    out.first = { ...sum(w.reqs, t0, Date.now()), ms: Date.now() - t0 };
    out.firstReqs = [...w.reqs.values()].filter(r => !/\/api\/stream/.test(r.url)).map(r => [r.url.replace(/^https?:\/\/[^/]+/, ''), Math.round(r.bytes / 102.4) / 10]).sort((a, b) => b[1] - a[1]);
    out.steps.push('first open');

    // ---- repeat open (the same phone a little later)
    t0 = Date.now();
    await page.reload({ waitUntil: 'load' });
    await ready();
    await page.waitForTimeout(2500);
    // Chrome reports a revalidated reply as 200 (from its cache); the status on the wire is 304
    const again = [...w.reqs.values()].filter(r => r.t >= t0 && r.done && !/\/api\/stream/.test(r.url));
    out.repeat = { ...sum(w.reqs, t0, Date.now()), ms: Date.now() - t0, replies: again.length,
      notModified: again.filter(r => r.status === 304 || r.wire === 304).length };
    out.steps.push('repeat open');
    await page.close();

    // ---- Create, on a slow network if asked (120 ms, 3 Mbps), from a fresh cache
    const ctx2 = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, hasTouch: true, isMobile: true });
    await ctx2.addInitScript(() => { try { localStorage.setItem('setupSkip', '1'); localStorage.setItem('tab', 'create') } catch (e) {} });
    // the moment Create is first shown, is what's playing (ST, from /api/status) already known?
    await ctx2.addInitScript(() => { addEventListener('DOMContentLoaded', () => { const s = document.querySelector('#s-create'); if (!s) return;
      const mo = new MutationObserver(() => { if (s.classList.contains('on')){ mo.disconnect();
        window.__statusAtCreate = typeof ST === 'object' && !!ST && 'playing' in ST } });
      mo.observe(s, { attributes: true, attributeFilter: ['class'] }) }) });
    page = await ctx2.newPage();
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('console: ' + m.text()) });
    let cdp2 = await ctx2.newCDPSession(page);
    await cdp2.send('Network.enable');
    if (rate > 1) await cdp2.send('Emulation.setCPUThrottlingRate', { rate });
    if (slow) await cdp2.send('Network.emulateNetworkConditions', { offline: false, latency: 120,
      downloadThroughput: 3e6 / 8, uploadThroughput: 1e6 / 8 });
    t0 = Date.now();
    await page.goto(url, { waitUntil: 'commit' });
    await page.waitForFunction(() => { const s = document.querySelector('#s-create');
      return s && s.classList.contains('on') && document.querySelector('#layerList .lchip') && document.querySelector('#layerPanel .card') }, null, { timeout: 30000, polling: 20 });
    out.createMs = Date.now() - t0;
    out.statusAtCreate = await page.evaluate(() => window.__statusAtCreate);   // what is playing is known when Create first shows
    out.steps.push('create usable');
    if (slow) await cdp2.send('Network.emulateNetworkConditions', { offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1 });
    await page.close();
    await ctx2.close();

    // ---- the effect picker and the Mix tab, with the look on the house
    page = await ctx.newPage();
    w = await watch(page);
    await ctx.addInitScript(() => { try { localStorage.setItem('tab', 'create') } catch (e) {} });
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForFunction(() => typeof draft === 'object' && draft && draft.layers && document.querySelector('#layerList .lchip'), null, { timeout: 30000 });
    await page.waitForTimeout(1500);
    await width('create');
    await shot('1-create');
    const isThumb = u => /\/api\/thumb/.test(u);
    // the tiles inside the sheet's visible part, once it has slid up; [drawn, in sight]
    const inSight = () => page.evaluate(() => { const sh = document.querySelector('#sheet');
      if (sh.getAnimations().length) return [0, 0];
      const top = Math.max(0, sh.getBoundingClientRect().top);
      const cs = [...sh.querySelectorAll('canvas')].filter(c => { const r = c.getBoundingClientRect(); return r.width && r.bottom > top && r.top < innerHeight });
      const done = cs.filter(c => { const k = mini.els.get(c); const d = k && mini.data[k]; return d && d !== 'loading' && d.frames });
      return [done.length, cs.length] });
    const openPicker = async () => { const t = Date.now(); await page.evaluate(() => effectPicker(draft.layers[sel])); let seen;
      for (;;) { seen = await inSight(); if ((seen[1] && seen[0] >= seen[1]) || Date.now() - t > 15000) break; await page.waitForTimeout(20) }
      return { ms: Date.now() - t, seen } };
    // 1: open, the first screen of tiles, and close straight away
    let tp = Date.now();
    let o = await openPicker();
    out.picker = { firstScreenMs: o.ms, tiles: o.seen, firstScreen: sum(w.reqs, tp, Date.now(), isThumb),
      firstAsk: Math.min(...[...w.reqs.values()].filter(r => r.t >= tp && isThumb(r.url)).map(r => r.t - tp)),
      reqMs: [...w.reqs.values()].filter(r => r.t >= tp && isThumb(r.url)).map(r => (r.done || 0) - r.t) };
    out.picker.tilesTotal = await page.evaluate(() => document.querySelectorAll('#sheet canvas').length);
    const small = await page.evaluate(() => [...document.querySelectorAll('#sheet .pick button')].filter(b => b.offsetParent !== null)
      .map(b => [b.textContent.trim().slice(0, 30), Math.round(b.getBoundingClientRect().height), Math.round(b.getBoundingClientRect().width)])
      .filter(x => x[1] < 44 || x[2] < 44));
    small.forEach(x => out.small.push(`picker: "${x[0]}" ${x[1]}x${x[2]}`));
    await shot('2-effect-picker');
    let tc = Date.now();
    await page.evaluate(() => closeSheet());
    out.picker.beforeClose = sum(w.reqs, tp, tc, isThumb).requests;
    await page.waitForTimeout(2000);
    out.picker.afterClose = [...w.reqs.values()].filter(r => r.t > tc + 50 && isThumb(r.url)).length;
    // 2: open again and scroll the whole list, as a thumb would (about 4 s): the house is watched
    tp = Date.now();
    await openPicker();
    for (let k = 0; k < 16; k++) { await page.evaluate(() => { const s = document.querySelector('#sheet'); s.scrollTop += s.clientHeight * 0.9 }); await page.waitForTimeout(250) }
    await page.waitForTimeout(1500);
    await width('picker');
    await shot('3-effect-picker-scrolled');
    out.picker.all = sum(w.reqs, tp - 2100, Date.now(), isThumb);
    out.picker.all.kB = Math.round((out.picker.all.kB + out.picker.firstScreen.kB) * 10) / 10;
    // the tiles in sight at the end of the list are drawn (those scrolled past quickly were dropped from the queue)
    out.picker.endTiles = await inSight();
    await page.evaluate(() => closeSheet());
    out.phases.picker = [tp, Date.now()];
    out.steps.push('picker');
    // 3: a third open comes from the phone's cache: no new requests
    const tr = Date.now();
    o = await openPicker();
    await page.waitForTimeout(500);
    out.picker.reopen = sum(w.reqs, tr, Date.now(), isThumb).requests;
    out.picker.reopenMs = o.ms;
    await page.evaluate(() => closeSheet());

    // Mix tab of the top layer: the whole look blended each way
    const tm = Date.now();
    await page.evaluate(() => { sel = draft.layers.length - 1; panel = 'mix'; edOpen.adv = true; renderEditor();
      const g = document.querySelector('#layerPanel .blendc') || document.querySelector('#layerPanel'); g.scrollIntoView({block: 'start'}) });
    for (;;) { const n = await page.evaluate(() => { const cs = [...document.querySelectorAll('#layerPanel canvas')].filter(c => {
      const r = c.getBoundingClientRect(); return r.width && r.bottom > 0 && r.top < innerHeight });
      return [cs.filter(c => { const d = mini.data[mini.els.get(c)]; return d && d !== 'loading' }).length, cs.length] });
      out.mix = { tiles: n }; if ((n[1] && n[0] >= n[1]) || Date.now() - tm > 20000) break; await page.waitForTimeout(50) }
    out.mix.ms = Date.now() - tm;
    out.mix.bytes = sum(w.reqs, tm, Date.now(), isThumb);
    await page.waitForTimeout(3000);
    await width('mix');
    await shot('4-mix');
    out.phases.mix = [tm, Date.now()];
    out.steps.push('mix');

    // a sheet opened and closed while blend tiles are still on their way: the tiles on the
    // page are still drawn (closing a sheet drops only the sheet's own tiles from the queue)
    await page.evaluate(() => new Promise(res => {
      draft.layers[0].opacity = 0.61; sel = draft.layers.length - 1; panel = 'mix'; edOpen.adv = true; renderEditor();
      document.querySelector('#layerPanel .blendc').scrollIntoView({block: 'start'});
      setTimeout(() => { openSheet('Test', '<p>hi</p>'); setTimeout(() => { closeSheet(); res() }, 100) }, 150) }));
    const tb = Date.now();
    for (;;) { const n = await page.evaluate(() => { const cs = [...document.querySelectorAll('#layerPanel .blendc canvas')];
      return [cs.filter(c => { const d = mini.data[mini.els.get(c)]; return d && d !== 'loading' }).length, cs.length] });
      out.mixAfterSheet = { tiles: n }; if ((n[1] && n[0] >= n[1]) || Date.now() - tb > 10000) break; await page.waitForTimeout(100) }
    out.mixAfterSheet.ms = Date.now() - tb;
    await shot('5-mix-after-sheet');
    out.steps.push('mix after sheet');

    // the live preview stream
    out.streamFps = await page.evaluate(() => new Promise(res => { let n = 0; const es = new EventSource('/api/stream');
      let t; es.onmessage = () => { if (!t) t = performance.now(); n++ };
      setTimeout(() => { es.close(); res(Math.round((n - 1) / ((performance.now() - t) / 1000) * 10) / 10) }, 4000) }));
    out.steps.push('stream');
  } catch (e) {
    out.errors.push('test: ' + e.message);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
