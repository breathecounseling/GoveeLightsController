// Playwright check of finding, starting and finishing a look on an iPhone-sized screen (run by
// tests/test_creator_find_ui.py against fake boxes). The owner, Dec 2026: "do I have a truly
// optimized, easy to use, well constructed, and polished effect creator I can use to build my own?"
//   1. Create with nothing playing opens on "Make your own look": Surprise me, Blank, and the
//      looks with a search box and chips.
//   2. Blank opens "Choose an effect": Solid colour on the first screen, the whole list short.
//   3. A tap previews; closing the sheet puts the old effect back (the draft is unchanged).
//   4. Searching "warm" or "candle" puts Candlelight on the first screen; "Use this" keeps it.
//   5. Open… after saving: thumbnails, the Mine chip (picked), the new look first.
//   6. Play: a Mine chip and a visible ✎ that opens the editor.
//   7. Add a look to a new playlist in four taps, with no browser pop-up.
// No JS errors, no horizontal scroll, 44 px touch targets on every screen it touches.
// usage: NODE_PATH=$(npm root -g) node tests/ui_creator_find.js http://127.0.0.1:PORT/ [shots dir]
const { chromium } = require('playwright');

(async () => {
  const url = process.argv[2], shots = process.argv[3] || '';
  const out = { errors: [], overflow: [], small: [], steps: [], dialogs: [] };
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true });
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => { out.dialogs.push(d.type() + ': ' + d.message()); d.dismiss() });
    const scenes = [];
    page.on('request', r => { if (r.url().endsWith('/api/scene') && r.method() === 'POST') { try { scenes.push(JSON.parse(r.postData()).scene) } catch (e) {} } });
    await page.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForSelector('#presetGrid .pc', { timeout: 10000 });
    await page.waitForTimeout(500);
    const shot = async name => { if (shots) await page.screenshot({ path: `${shots}/${name}.png` }).catch(() => {}) };
    const width = async where => {
      // (against the layout width, not innerWidth: on a phone innerWidth grows with the overflow)
      const w = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth, document.documentElement.clientWidth]);
      if (w[0] > 390 || w[1] > 390 || w[2] > 390) out.overflow.push(`${where}: ${w.join('/')}`);
    };
    // every visible control in these places is at least 44 x 44
    const touch = async (sel, where) => {
      const small = await page.evaluate(s => [...document.querySelectorAll(s)].filter(b => b.offsetParent !== null && b.type !== 'hidden')
        .map(b => [(b.textContent || b.getAttribute('aria-label') || b.placeholder || b.tagName).trim().slice(0, 30), Math.round(b.getBoundingClientRect().height), Math.round(b.getBoundingClientRect().width)])
        .filter(x => x[1] < 44 || x[2] < 44), sel);
      small.forEach(x => out.small.push(`${where}: "${x[0]}" ${x[1]}x${x[2]}`));
    };
    const CONTROLS = s => `${s} button, ${s} input, ${s} select, ${s} [role=button]`;
    const onScreen = sel => page.evaluate(s => { const e = document.querySelector(s); if (!e) return false;
      const r = e.getBoundingClientRect(); return r.height > 0 && r.top >= 0 && r.bottom <= innerHeight }, sel);
    const sheetOpen = () => page.evaluate(() => document.getElementById('sheet').classList.contains('on'));
    const draftJson = () => page.evaluate(() => JSON.stringify(draft));
    const lit = sel => page.evaluate(s => [...document.querySelectorAll(s)].filter(el => {
      const r = el.getBoundingClientRect(); if (r.bottom < 0 || r.top > innerHeight) return false;
      const c = el.querySelector('canvas'); if (!c || !c.width || !c.height) return false;
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      for (let k = 0; k < d.length; k += 4) if (d[k] + d[k + 1] + d[k + 2] > 90) return true;
      return false }).length, sel);

    // 1. Create with nothing playing: the first screen
    await page.click('#nav button[data-t="create"]');
    await page.waitForSelector('#startPane .looks .pc', { timeout: 8000 });
    await page.waitForTimeout(400);
    out.starting = await page.evaluate(() => document.getElementById('s-create').classList.contains('starting'));
    out.editorHidden = await page.evaluate(() => document.getElementById('layerList').offsetParent === null && document.getElementById('nameBtn').offsetParent === null);
    out.startCards = await page.evaluate(() => [...document.querySelectorAll('#startPane .starts button b')].map(b => b.textContent.trim()));
    out.startChips = await page.evaluate(() => [...document.querySelectorAll('#startPane .lchips .chip')].map(c => c.dataset.f));
    out.startSearch = await page.evaluate(() => !!document.querySelector('#startPane input[type=search]'));
    out.startPosts = scenes.length;                          // nothing sent to the house yet
    await width('create start'); await touch(CONTROLS('#s-create'), 'create start');
    await shot('01-create-start');
    out.steps.push('start');

    // 2. Blank -> Choose an effect
    await page.click('#startPane .starts button[data-a="blank"]');
    await page.waitForSelector('#sheet.on .efx button[data-n]', { timeout: 5000 });
    await page.waitForTimeout(500);
    out.blankEditor = await page.evaluate(() => !document.getElementById('s-create').classList.contains('starting'));
    out.pickerTitle = await page.textContent('#sheetTitle');
    out.solidOnScreen = await onScreen('#sheet .efx button[data-n="solid"]');
    out.startHere = await page.evaluate(() => { const g = [...document.querySelectorAll('#sheet .efx > *')]; const k = g.findIndex(e => e.classList.contains('grp') && e.textContent === 'Start here');
      const ids = []; for (let i = k + 1; i < g.length && !g[i].classList.contains('grp'); i++) ids.push(g[i].dataset.n); return ids });
    out.groups = await page.evaluate(() => [...document.querySelectorAll('#sheet .efx .grp')].map(g => g.textContent));
    out.pickerHeight = await page.evaluate(() => document.getElementById('sheet').scrollHeight);
    out.blurbsCut = await page.evaluate(() => [...document.querySelectorAll('#sheet .efx button span')].filter(s => s.scrollHeight > s.clientHeight + 2).map(s => s.closest('button').dataset.n));
    out.hasUtility = await page.evaluate(() => !!document.querySelector('#sheet .efx button[data-n="mapcode"], #sheet .efx button[data-n="off"]'));
    await width('picker'); await touch(CONTROLS('#sheet'), 'picker');
    await shot('02-picker');

    // 3. preview, then close: the draft is what it was
    const before = await draftJson(), was = await page.evaluate(() => draft.layers[sel].effect);
    const posts0 = scenes.length;
    await page.click('#sheet .efx button[data-n="twinkle"]');
    await page.waitForTimeout(400);
    out.previewEffect = await page.evaluate(() => draft.layers[sel].effect);
    out.previewBar = await page.evaluate(() => { const b = document.querySelector('#sheet .pvbar'); return b && !b.hidden ? b.querySelector('b').textContent : '' });
    await page.waitForTimeout(300);
    out.previewSent = scenes.slice(posts0).some(s => s && s.layers && s.layers.some(L => L.effect === 'twinkle'));
    await touch(CONTROLS('#sheet .pvbar'), 'preview bar');
    await shot('03-preview');
    await page.mouse.click(195, 30);                         // tap outside the sheet (the scrim): put it back
    await page.waitForTimeout(400);
    out.afterClose = { same: (await draftJson()) === before, effect: await page.evaluate(() => draft.layers[sel].effect), was };
    await page.waitForTimeout(300);
    const last = scenes[scenes.length - 1];
    out.houseBack = !!last && last.layers[0].effect === was;
    // the sheet's Done keeps what he is trying (it is what "Done" means), as one undo step
    await page.evaluate(() => effectPicker(draft.layers[sel]));
    await page.waitForSelector('#sheet.on .efx button[data-n="fire"]');
    await page.click('#sheet .efx button[data-n="fire"]');
    await page.waitForTimeout(250);
    await page.click('#sheet h3 button');                    // Done
    await page.waitForTimeout(700);
    out.doneKeeps = { effect: await page.evaluate(() => draft.layers[sel].effect), closed: !(await sheetOpen()),
      recent: await page.evaluate(() => recentFx()[0]) };
    await page.evaluate(() => undo());
    await page.waitForTimeout(200);
    out.doneUndo = { effect: await page.evaluate(() => draft.layers[sel].effect), same: (await draftJson()) === before };
    // a change still settling when the picker opens is its own undo step, and a declined preview is never one
    await page.evaluate(() => { draft.layers[sel].params = {...draft.layers[sel].params, speed: 1.7}; changed() });
    await page.evaluate(() => effectPicker(draft.layers[sel]));
    await page.waitForSelector('#sheet.on .efx button[data-n="fire"]');
    await page.click('#sheet .efx button[data-n="fire"]');
    await page.waitForTimeout(250);
    await page.click('#sheet .pvbar button[data-a="keep"]');
    await page.waitForTimeout(800);                          // longer than the 450 ms settle
    out.declined = await page.evaluate(() => ({ effect: draft.layers[sel].effect,
      fireInHistory: [...hist.u, hist.last].some(e => JSON.parse(e.s).layers.some(L => L.effect === 'fire')) }));
    await page.evaluate(() => undo());
    await page.waitForTimeout(200);
    out.declinedUndo = { effect: await page.evaluate(() => draft.layers[sel].effect), same: (await draftJson()) === before };
    // the effect the layer has now is marked, and shown first when it is not in Start here
    out.nowTile = await page.evaluate(() => { const L = {...draft.layers[sel], effect: 'snowfall', target: 'Peak'}; effectPicker(L);
      const g = [...document.querySelectorAll('#sheet .efx > *')];
      return { first: g[0].textContent, firstTile: g[1].dataset.n, cur: [...document.querySelectorAll('#sheet .efx button.cur')].map(b => b.dataset.n) } });
    await page.waitForTimeout(400);
    await shot('02b-picker-now-on-peak');
    if (shots) { await page.evaluate(() => document.querySelector('#sheet .efx button[data-n="fireworks"]').scrollIntoView({block: 'center'})); await page.waitForTimeout(300); await shot('02c-picker-slice-tags') }
    await page.evaluate(() => closeSheet());
    await page.waitForTimeout(300);
    out.steps.push('preview');

    // a layer on one part of the house: the whole-house showpieces say they crop
    out.crop = await page.evaluate(async () => { const L = draft.layers[sel], was = L.target; L.target = 'Peak'; effectPicker(L);
      const r = [...document.querySelectorAll('#sheet .efx button[data-n] em')].map(e => e.closest('button').dataset.n);
      const em = document.querySelector('#sheet .efx button[data-n] em');
      const tag = { text: em.textContent, lines: Math.round(em.getBoundingClientRect().height / parseFloat(getComputedStyle(em).lineHeight)) };
      const tiles = [...document.querySelectorAll('#sheet .efx button[data-n]')];
      const mis = tiles.filter(b => Math.abs(b.querySelector('canvas').getBoundingClientRect().top - b.getBoundingClientRect().top) > 12).map(b => b.dataset.n);
      closeSheet(); L.target = was; return { r, tag, mis } });
    out.cropTag = out.crop.tag; out.cropMisaligned = out.crop.mis; out.crop = out.crop.r;
    await page.waitForTimeout(300);
    // 4. search: warm and candle find Candlelight on the first screen; Use this keeps it
    await page.evaluate(() => effectPicker(draft.layers[sel]));
    await page.waitForSelector('#sheet.on .sbox input');
    out.search = {};
    for (const q of ['warm', 'candle', 'snow']) {
      await page.fill('#sheet .sbox input', q);
      await page.waitForTimeout(350);
      out.search[q] = { first: await page.evaluate(() => [...document.querySelectorAll('#sheet .efx button[data-n]')].slice(0, 4).map(b => b.dataset.n)),
        candleOnScreen: await onScreen('#sheet .efx button[data-n="candlelight"]') };
      if (q === 'warm') await shot('04-search-warm');
    }
    out.placeholder = await page.getAttribute('#sheet .sbox input', 'placeholder');
    out.words = {};
    for (const q of ['broncos', 'christmas', 'valentine', 'july', 'halloween', 'game day']) {
      await page.fill('#sheet .sbox input', q);
      await page.waitForTimeout(300);
      out.words[q] = await page.evaluate(() => [...document.querySelectorAll('#sheet .efx button[data-n]')].map(b => b.dataset.n));
    }
    await page.fill('#sheet .sbox input', 'zzzz');
    await page.waitForTimeout(300);
    out.noMatch = await page.evaluate(() => document.querySelector('#sheet .efx .none')?.textContent || '');
    await page.fill('#sheet .sbox input', 'candle');
    await page.waitForTimeout(300);
    await page.click('#sheet .efx button[data-n="candlelight"]');
    await page.waitForTimeout(200);
    await page.click('#sheet .pvbar button[data-a="use"]');
    await page.waitForTimeout(700);                          // (one undo step is recorded once the change settles)
    out.used = { effect: await page.evaluate(() => draft.layers[sel].effect), closed: !(await sheetOpen()),
      recent: await page.evaluate(() => recentFx()), canUndo: await page.evaluate(() => !document.getElementById('undoB').disabled) };
    await page.evaluate(() => effectPicker(draft.layers[sel]));
    await page.waitForTimeout(300);
    out.recentRow = await page.evaluate(() => [...document.querySelectorAll('#sheet .efx .grp')].map(g => g.textContent).includes('Recently used'));
    await page.click('#sheet h3 button');
    await page.waitForTimeout(300);
    out.hiddenDraws = await page.evaluate(async () => { const real = window.drawThumb; let n = 0;
      window.drawThumb = (...a) => { n++; return real(...a) };
      openSheet('Something else', '<p>…</p>'); await new Promise(r => setTimeout(r, 1500)); closeSheet();
      window.drawThumb = real; return n });
    out.steps.push('search');

    // 5. save it (through the server, as Save does), then Open…
    const saved = await page.evaluate(async () => { draft.name = 'Porch warm'; const r = await post('preset/save', {scene: draft, id: null}); draftId = r.id; markSaved(); await loadPresets(); return r.id });
    out.savedId = saved;
    await page.evaluate(() => openSheet('Open a preset', loadPicker()));
    await page.waitForSelector('#sheet.on .looks .pc');
    await page.waitForTimeout(300);
    out.open = await page.evaluate(() => ({ chips: [...document.querySelectorAll('#sheet .lchips .chip')].map(c => [c.dataset.f, c.classList.contains('on')]),
      first: [...document.querySelectorAll('#sheet .looks .grid .pc')].slice(0, 2).map(c => c.dataset.id),
      mineBadge: !!document.querySelector('#sheet .looks .pc .mine'), cards: document.querySelectorAll('#sheet .looks .grid .pc').length }));
    await shot('05-open-mine');
    await page.click('#sheet .lchips .chip[data-f="all"]');
    await page.waitForTimeout(300);
    for (let k = 0; k < 40; k++) { out.openLit = await lit('#sheet .looks .pc'); if (out.openLit >= 4) break; await page.waitForTimeout(250) }
    await width('open'); await touch(CONTROLS('#sheet'), 'open');
    await shot('05-open-all');
    await page.fill('#sheet .looks input[type=search]', 'broncos');
    await page.waitForTimeout(350);
    out.openSearch = await page.evaluate(() => [...document.querySelectorAll('#sheet .looks .pc')].map(c => c.dataset.id));
    await page.click('#sheet .looks .pc[data-id="broncos-game-day"]');
    await page.waitForTimeout(800);
    out.opened = { closed: !(await sheetOpen()), id: await page.evaluate(() => draftId), name: await page.evaluate(() => draft.name) };
    out.steps.push('open');

    // 6. Play: Mine chip, visible ✎
    await page.click('#nav button[data-t="play"]');
    await page.waitForTimeout(300);
    out.playChips = await page.evaluate(() => [...document.querySelectorAll('#filters .chip')].map(c => c.dataset.f));
    await page.click('#filters .chip[data-f="_mine"]');
    await page.waitForTimeout(300);
    out.playMine = await page.evaluate(() => [...document.querySelectorAll('#presetGrid .pc')].map(c => c.dataset.id));
    out.editBtns = await page.evaluate(() => [...document.querySelectorAll('#presetGrid .pc .ed')].filter(b => b.offsetParent !== null).length);
    await page.locator('#filters').scrollIntoViewIfNeeded();
    await touch(CONTROLS('#presetGrid') + ', #filters .chip', 'play grid');
    await width('play');
    await shot('06-play-mine');
    await page.click(`#presetGrid .pc[data-id="${saved}"] .ed`);
    await page.waitForTimeout(700);
    out.editFromPlay = { tab: await page.evaluate(() => document.getElementById('s-create').classList.contains('on')), id: await page.evaluate(() => draftId) };
    out.steps.push('play');

    // 7. add it to a new playlist: tap the card (it plays), + Playlist, the name, Make it and add
    await page.click('#nav button[data-t="play"]');
    await page.waitForTimeout(300);
    let taps = 0;
    const tap = async sel => { taps++; await page.click(sel) };
    await tap(`#presetGrid .pc[data-id="${saved}"]`);
    await page.waitForFunction(() => getComputedStyle(document.getElementById('aplBtn')).display !== 'none', null, { timeout: 5000 });
    await page.locator('#aplBtn').scrollIntoViewIfNeeded();
    await touch('#evoBtn, #aplBtn, .nowbtns button', 'now playing');
    await tap('#aplBtn');
    await page.waitForSelector('#sheet.on #aplName');
    await touch(CONTROLS('#sheet'), 'add to playlist');
    await tap('#aplName');
    await page.keyboard.type('Porch nights');
    await shot('07-add-to-playlist');
    await tap('#aplMake');
    await page.waitForTimeout(600);
    out.playlistTaps = taps;
    out.playlists = await page.evaluate(() => get('playlists'));
    // the same look again: said, not added twice
    await page.click('#aplBtn');
    await page.waitForSelector('#sheet.on #aplName');
    await page.click('#sheet .plpick button[data-pl="Porch nights"]');
    await page.waitForTimeout(500);
    out.again = { toast: await page.textContent('#toast'), items: (await page.evaluate(() => get('playlists')))['Porch nights'].items.length };
    if (await sheetOpen()) await page.click('#sheet h3 button');
    // an unsaved change in the Shows editor is not saved behind his back
    await page.evaluate(() => { PL['Porch nights'].fade = 9 });
    await page.click('#aplBtn');
    await page.waitForSelector('#sheet.on #aplName');
    await page.fill('#aplName', 'Second list');
    await page.click('#aplMake');
    await page.waitForTimeout(500);
    out.unsavedKept = await page.evaluate(async () => ({ server: (await get('playlists'))['Porch nights'].fade, local: PL['Porch nights'].fade, second: (await get('playlists'))['Second list'].items.length }));
    // a new playlist the controller refused is not left behind
    await page.route('**/api/playlists', r => r.request().method() === 'POST' ? r.fulfill({ status: 500, body: '{"error":"no"}', contentType: 'application/json' }) : r.continue());
    await page.click('#aplBtn');
    await page.waitForSelector('#sheet.on #aplName');
    await page.fill('#aplName', 'Never made');
    await page.click('#aplMake');
    await page.waitForTimeout(500);
    out.refused = await page.evaluate(() => 'Never made' in PL);
    await page.unroute('**/api/playlists');
    if (await sheetOpen()) await page.click('#sheet h3 button');
    out.errors = out.errors.filter(e => !/500|Internal Server Error/.test(e));   // (the refusal above is on purpose)
    // Shows -> New: named in the app too
    await page.evaluate(() => { tabTo('shows'); segTo('lists') });
    await page.waitForTimeout(300);
    await page.click('#v-lists button:has-text("New")');
    await page.waitForSelector('#sheet.on #aplName');
    out.showsNew = await page.textContent('#sheetTitle');
    await page.fill('#aplName', 'Quiet nights');
    await page.click('#aplMake');
    await page.waitForTimeout(500);
    out.showsMade = Object.keys(await page.evaluate(() => get('playlists')));
    out.steps.push('playlist');
  } catch (e) {
    out.errors.push('test: ' + (e && e.stack || e));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
