// Playwright check of the effect creator's trust and live feel at 390x844 (run by
// tests/test_creator_trust_ui.py against fake boxes; the house frames are sampled there).
//   drag     a 2 s finger drag at 60 inputs/s: scene posts while the finger moves, one at a time
//   tap      single taps on a slider: their input times (the test measures tap -> house frame)
//   guard    Start over / Open... with unsaved changes ask Keep editing / Discard / Save first
//   stale    Play Candy cane -> Create shows Candy cane; with unsaved changes, a bar asks
//   mod      opening "moves by itself" and closing it changes nothing
//   random   Randomize then Undo gives back the preset and its Save
//   save     Save as new with a name you used asks "Replace?"
//   builtin  built-ins: Save as my version, Restore the original, never Delete
// No JS errors, no horizontal scroll, 44 px touch targets on the sheets and bars this touches.
// usage: NODE_PATH=$(npm root -g) node tests/ui_creator_trust.js http://127.0.0.1:PORT/ [shots dir]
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
    await page.addInitScript(() => {
      try { localStorage.setItem('setupSkip', '1') } catch (e) {}
      // every POST /api/scene: when it left, when it came back, the opacity it carried
      window.__posts = []; window.__inflight = 0; window.__maxInflight = 0;
      const f = window.fetch;
      window.fetch = async (u, o) => {
        if (String(u).endsWith('/api/scene') && o && o.method === 'POST') {
          const rec = { t: Date.now(), body: JSON.parse(o.body) }; window.__posts.push(rec);
          window.__inflight++; window.__maxInflight = Math.max(window.__maxInflight, window.__inflight);
          try { return await f(u, o) } finally { window.__inflight--; rec.done = Date.now() }
        }
        return f(u, o);
      };
    });
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForFunction(() => typeof EFX !== 'undefined' && Object.keys(EFX).length > 10 && LAYOUT && PRESETS.length > 10, null, { timeout: 15000 });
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
    const shot = async (name) => { if (shots) { await page.evaluate(() => $('toast').classList.remove('show')); await page.waitForTimeout(350); await page.screenshot({ path: `${shots}/${name}.png` }).catch(() => {}) } };
    const sheetButtons = () => page.evaluate(() => [...document.querySelectorAll('#sheetBody button:not(.chip):not(#addtag)')].filter(b => b.offsetParent !== null).map(b => b.textContent.trim()));
    const sheetOpen = () => page.evaluate(() => document.getElementById('sheet').classList.contains('on'));
    const tapText = async (text, scope = '#sheetBody') => { await page.locator(`${scope} button`, { hasText: text }).first().click() };
    const state = () => page.evaluate(() => ({ id: draftId, name: draft && draft.name, opacity: draft && draft.layers[0].opacity, dirty: typeof isDirty === 'function' ? isDirty() : null }));
    // opens a preset in the editor without the unsaved-changes question (the steps set it up themselves)
    const openClean = (id) => page.evaluate(async id => { if (typeof isDirty === 'function' && isDirty()) markSaved(); closeSheet(); await editPreset(id); panel = 'mix'; renderEditor() }, id);
    // How strong is under Advanced: open it, so a tap lands on the slider (not on what follows it)
    const opacityRange = async () => { const r = page.locator('#layerPanel input[type=range]').last(); await r.evaluate(e => { const d = e.closest('details'); if (d && !d.open) d.open = true }); await r.scrollIntoViewIfNeeded(); return r };
    const nudge = (v) => page.evaluate(v => { const r = [...document.querySelectorAll('#layerPanel input[type=range]')].pop(); r.value = v; r.dispatchEvent(new Event('input', { bubbles: true })) }, v);
    const preset = (id) => page.evaluate(async id => (await (await fetch('/api/preset?id=' + id)).json()), id);
    const playing = () => page.evaluate(async () => (await (await fetch('/api/scene')).json()).playing || {});

    // a preset of the owner's own: solid orange (it holds still, so every frame change is the edit)
    const made = await page.evaluate(async () => {
      const r = await post('preset/save', { scene: { name: 'Trust solid', brightness: 1, layers: [{ effect: 'solid', params: { color: '#ff6a00' }, opacity: 1 }] } });
      await loadPresets(); return r && r.id;
    });
    if (made !== 'trust-solid') throw new Error('made ' + made);
    await page.click('#nav button[data-t="create"]');
    await openClean('trust-solid');
    await page.waitForTimeout(400);

    // ---------------------------------------------------------------- 1. drag
    {
      const r = await opacityRange(), box = await r.boundingBox(), y = box.y + box.height / 2;
      const x0 = box.x + 8, x1 = box.x + box.width - 8;
      await page.evaluate(() => { window.__inputs = 0; const r = [...document.querySelectorAll('#layerPanel input[type=range]')].pop(); r.addEventListener('input', () => window.__inputs++) });
      const cdp = await page.context().newCDPSession(page);
      await page.waitForTimeout(1200);                         // a still second first: the test checks the house holds still before
      const start = await page.evaluate(() => { window.__posts = []; window.__maxInflight = 0; return Date.now() });
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: x1, y }] });
      const N = 120, sent = [];                                // 2 s at 60 inputs a second, paced by the clock (not by each reply)
      const tStart = Date.now();
      for (let k = 1; k <= N; k++) {
        const x = x1 - (x1 - x0) * (k / N) * 0.85 + Math.sin(k / 5) * 6;
        sent.push(cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x, y }] }));
        const due = tStart + k * 1000 / 60 - Date.now();
        if (due > 0) await new Promise(z => setTimeout(z, due));
      }
      await Promise.all(sent);
      const release = await page.evaluate(() => Date.now());
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
      let inputs = await page.evaluate(() => window.__inputs), how = 'touch';
      if (inputs < 30) {                                       // this Chromium didn't drag the range by touch: drive it as the finger would
        how = 'synthetic';
        await page.evaluate(() => { window.__posts = []; window.__maxInflight = 0 });
        const t = await page.evaluate(async () => {
          const r = [...document.querySelectorAll('#layerPanel input[type=range]')].pop(), t0 = Date.now();
          for (let k = 1; k <= 120; k++) { r.value = (1 - 0.85 * k / 120 + Math.sin(k / 5) * 0.02).toFixed(2); r.dispatchEvent(new Event('input', { bubbles: true })); await new Promise(z => setTimeout(z, 1000 / 60)) }
          return [t0, Date.now()];
        });
        out.dragStart = t[0]; out.dragRelease = t[1];
      } else { out.dragStart = start; out.dragRelease = release }
      await page.waitForTimeout(700);
      const p = await page.evaluate(() => ({ posts: window.__posts.map(x => [x.t, x.body.scene.layers[0].opacity]), max: window.__maxInflight, inputs: window.__inputs }));
      const during = p.posts.filter(x => x[0] >= out.dragStart && x[0] <= out.dragRelease + 100);
      const last = p.posts.length ? p.posts[p.posts.length - 1][0] : 0;
      const sc = await page.evaluate(async () => (await (await fetch('/api/scene')).json()).scene);
      out.drag = { how, inputs: p.inputs, posts: during.length, maxInFlight: p.max, t0: out.dragStart, t1: out.dragRelease,
        lastPostAfterRelease: last - out.dragRelease, finalOpacity: (await state()).opacity, serverOpacity: sc.layers[0].opacity };
      await width('create after drag');
      await shot('create-after-drag');
      out.steps.push('drag');
    }

    // ---------------------------------------------------------------- 2. taps
    {
      await page.evaluate(() => { window.__taps = []; const r = [...document.querySelectorAll('#layerPanel input[type=range]')].pop(); r.addEventListener('input', () => window.__taps.push(Date.now())) });
      const r = await opacityRange(), box = await r.boundingBox(), y = box.y + box.height / 2;
      for (let k = 0; k < 9; k++) {
        await page.waitForTimeout(450);
        const before = await page.evaluate(() => window.__taps.length);
        await page.touchscreen.tap(box.x + box.width * (k % 2 ? 0.85 : 0.25), y);
        await page.waitForTimeout(30);
        if (await page.evaluate(() => window.__taps.length) === before)       // the tap didn't move the slider: set it as a tap would
          await page.evaluate(v => { const r = [...document.querySelectorAll('#layerPanel input[type=range]')].pop(); r.value = v; r.dispatchEvent(new Event('input', { bubbles: true })) }, k % 2 ? 0.85 : 0.25);
      }
      await page.waitForTimeout(400);
      out.taps = await page.evaluate(() => window.__taps);
      out.steps.push('tap');
    }

    // ---------------------------------------------------------------- 3. guard
    {
      const g = out.guard = {};
      g.dirtyOpacity = (await state()).opacity;
      g.dirtyLabel = /unsaved/.test(await page.textContent('#nameBtn'));
      await page.evaluate(() => scrollTo(0, 0));
      await tapText('Start over', '#s-create');
      await page.waitForTimeout(250);
      g.sheetButtons = await sheetButtons();
      await touch('#sheetBody button', 'unsaved sheet'); await width('unsaved sheet');
      await shot('unsaved-ask');
      await tapText('Keep editing');
      g.afterKeep = (await state()).id;
      await tapText('Start over', '#s-create');
      await tapText('Discard');
      await page.waitForTimeout(200);
      const s = await state(); g.afterDiscardNew = s.name === 'New scene' && s.id === null && !(await sheetOpen());
      await page.click('#undoB');
      await page.waitForTimeout(200);
      const u = await state(); g.afterUndo = { id: u.id, opacity: u.opacity };
      // Open... another preset with unsaved changes: Save first saves, then opens it
      await page.evaluate(() => { draft.layers[0].opacity = 0.42; changed() });
      g.openDirtyOpacity = 0.42;
      await tapText('Open', '#s-create');
      await page.waitForTimeout(250);
      // Open… starts on Mine once he has saved a look: All shows the built-in ones too
      if (await page.locator('#sheetBody .lchips .chip[data-f="all"]').count()) await page.click('#sheetBody .lchips .chip[data-f="all"]');
      await page.locator('#sheetBody [data-id="candy-cane"]').first().click();
      await page.waitForTimeout(250);
      g.openSheetButtons = await sheetButtons();
      await tapText('Save first');
      await page.waitForTimeout(250);
      await touch('#sheetBody button', 'save sheet'); await width('save sheet');
      await page.locator('#sheetBody #sv').click();
      await page.waitForFunction(() => draftId === 'candy-cane', null, { timeout: 8000 });
      g.afterSaveFirst = (await state()).id;
      g.savedFirstOpacity = (await preset('trust-solid')).layers[0].opacity;
      out.steps.push('guard');
    }

    // ---------------------------------------------------------------- 4. stale
    {
      const s = out.stale = { clean: {}, dirty: {} };
      await openClean('trust-solid');
      await page.click('#nav button[data-t="play"]');
      await page.evaluate(() => playPreset('candy-cane'));
      await page.waitForTimeout(300);
      await page.click('#nav button[data-t="create"]');
      await page.waitForFunction(() => draftId === 'candy-cane', null, { timeout: 8000 }).catch(() => {});
      s.clean.draftId = (await state()).id;
      await page.evaluate(() => { panel = 'mix'; renderEditor() });
      await nudge(0.6);
      await page.waitForTimeout(500);
      s.clean.playingAfterNudge = (await playing()).id;
      // unsaved changes, then the house moves on: a bar asks
      await openClean('trust-solid');
      await nudge(0.55);
      await page.waitForTimeout(400);
      await page.click('#nav button[data-t="play"]');
      await page.evaluate(() => playPreset('icicles'));
      await page.waitForTimeout(300);
      await page.click('#nav button[data-t="create"]');
      await page.waitForSelector('#staleBar', { state: 'visible', timeout: 8000 });
      s.dirty.bar = true;
      s.dirty.barText = await page.textContent('#staleBar');
      s.dirty.stillMine = (await state()).id;
      await touch('#staleBar button', 'stale bar'); await width('stale bar');
      await shot('stale-bar');
      await tapText('Edit Icicles', '#staleBar');
      await page.waitForTimeout(300);
      s.dirty.afterEditThat = (await state()).id;
      s.dirty.barGone = !(await page.isVisible('#staleBar'));
      await page.click('#undoB');
      s.dirty.undoBack = (await state()).id;
      out.steps.push('stale');
    }

    // ---------------------------------------------------------------- 5. mod sheet
    {
      await openClean('candy-cane');
      await page.evaluate(() => { panel = 'source'; renderEditor() });
      // "Moves by itself" lives under the How it looks card's Advanced
      const advanced = () => page.evaluate(() => { const d = [...document.querySelectorAll('#ed-how details')].find(d => /Advanced/.test(d.textContent)); if (d) d.open = true });
      await advanced();
      const mb = page.locator('#ed-how .mlist button').first();
      await mb.scrollIntoViewIfNeeded(); await mb.click();
      await page.waitForTimeout(250);
      await shot('mod-sheet-off');
      await page.click('#sheet h3 button');
      await page.waitForTimeout(500);
      out.mod = await page.evaluate(() => ({ after: draft.layers[0].mod, dirty: isDirty() }));
      await advanced(); await mb.scrollIntoViewIfNeeded(); await mb.click();
      await page.waitForTimeout(250);
      await page.evaluate(() => { const r = document.querySelector('#sheetBody #dp'); r.value = 0.3; r.dispatchEvent(new Event('input', { bubbles: true })) });
      await page.click('#sheet h3 button');
      out.mod.afterChange = await page.evaluate(() => Object.keys(draft.layers[0].mod).length);
      out.steps.push('mod');
    }

    // ---------------------------------------------------------------- 6. randomize then undo
    {
      await openClean('trust-solid');
      await page.evaluate(() => randomize());
      out.random = { randomId: (await state()).id };
      await page.click('#undoB');
      out.random.undoId = (await state()).id;
      await page.evaluate(() => saveSheet());
      await page.waitForTimeout(250);
      out.random.saveButtons = await sheetButtons();
      await page.evaluate(() => closeSheet());
      out.steps.push('random');
    }

    // ---------------------------------------------------------------- 7. Save as new with a used name
    {
      const v = out.save = {};
      await openClean('trust-solid');
      await page.evaluate(() => { draft.layers[0].opacity = 0.37; changed() });
      await page.evaluate(() => saveSheet());
      await tapText('Save as new');
      await page.waitForTimeout(250);
      v.askText = await page.textContent('#sheetBody');
      await touch('#sheetBody button', 'replace ask'); await width('replace ask');
      await shot('replace-ask');
      await tapText('Keep both');
      await page.waitForFunction(() => draftId && draftId !== 'trust-solid', null, { timeout: 5000 });
      v.keptBoth = (await state()).id;
      await page.evaluate(() => { draft.layers[0].opacity = 0.31; changed() });
      await page.evaluate(() => saveSheet());
      await tapText('Save as new');
      await page.waitForTimeout(250);
      await tapText('Replace');
      await page.waitForFunction(() => draftId === 'trust-solid', null, { timeout: 5000 }).catch(() => {});
      const s = await state(); v.replaced = s.id; v.replacedOpacity = s.opacity;
      out.steps.push('save');
    }

    // ---------------------------------------------------------------- 8. built-ins
    {
      const b = out.builtin = {};
      await openClean('icicles');
      await page.evaluate(() => saveSheet());
      await page.waitForTimeout(250);
      b.untouched = await sheetButtons();
      await shot('builtin-save-sheet');
      await page.evaluate(() => { draft.brightness = 0.5 });
      await tapText('Save as my version');
      await page.waitForFunction(() => PRESETS.some(p => p.id === 'icicles' && p.overridden), null, { timeout: 5000 });
      await page.evaluate(() => saveSheet());
      await page.waitForTimeout(250);
      b.overridden = await sheetButtons();
      await touch('#sheetBody button', 'built-in save sheet'); await width('built-in save sheet');
      await shot('builtin-your-version');
      await tapText('Restore the original');
      await tapText('Restore the original');                  // a second tap: your version is gone for good
      await page.waitForFunction(() => PRESETS.some(p => p.id === 'icicles' && !p.overridden), null, { timeout: 5000 }).catch(() => {});
      await page.waitForTimeout(300);
      const row = await page.evaluate(() => PRESETS.find(p => p.id === 'icicles'));
      b.restored = !!row && !row.overridden && (await preset('icicles')).brightness !== 0.5;
      b.draftIdAfterRestore = (await state()).id;
      await openClean('trust-solid');
      await page.evaluate(() => saveSheet());
      await page.waitForTimeout(250);
      b.mine = await sheetButtons();
      await shot('mine-save-sheet');
      await page.evaluate(() => closeSheet());
      out.steps.push('builtin');
    }

    // ---------------------------------------------------------------- 9. the review's cases
    {
      const v = out.review = {};
      // Edit on the now-playing card when the house already plays your unsaved scene: no question
      await openClean('trust-solid');
      await nudge(0.5);
      await page.waitForTimeout(500);
      v.playingBefore = (await playing()).id;
      await page.click('#nav button[data-t="play"]');
      await page.waitForTimeout(200);
      await page.locator('#s-play button', { hasText: /^Edit$/ }).first().click();
      await page.waitForTimeout(500);
      v.editNowPlaying = { sheet: await sheetOpen(), ...(await state()),
        tab: await page.evaluate(() => $('s-create').classList.contains('on')) };
      if (v.editNowPlaying.sheet) { await shot('review-edit-now-playing'); await page.evaluate(() => closeSheet()) }
      // the phone wakes on Create after the house moved on: Create shows what plays now
      await openClean('trust-solid');
      await page.waitForTimeout(400);
      await page.evaluate(async () => { await post('play', { preset: 'icicles' }) });
      await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
      await page.waitForFunction(() => draftId === 'icicles', null, { timeout: 5000 }).catch(() => {});
      v.wakeClean = (await state()).id;
      await page.evaluate(() => { panel = 'mix'; renderEditor() });
      await nudge(0.6);
      await page.waitForTimeout(500);
      v.wakeNudgePlaying = (await playing()).id;
      // ... and with unsaved changes the bar asks instead
      await openClean('trust-solid');
      await nudge(0.45);
      await page.waitForTimeout(500);
      await page.evaluate(async () => { await post('play', { preset: 'candy-cane' }) });
      await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })));
      v.wakeDirtyBar = await page.waitForSelector('#staleBar', { state: 'visible', timeout: 5000 }).then(() => true).catch(() => false);
      v.barButtons = await page.evaluate(() => [...document.querySelectorAll('#staleBar button')].map(b => [b.textContent.trim(), b.classList.contains('pri')]));
      await shot('stale-bar-on-wake');
      await tapText('Put my scene back on', '#staleBar');
      await page.waitForTimeout(400);
      v.backOn = (await playing()).id;
      // Delete one of yours: it stays open unsaved, Undo doesn't make it "saved" again, no stale bar
      await page.evaluate(async () => { await post('preset/save', { scene: { name: 'Del me', brightness: 1, layers: [{ effect: 'solid', params: { color: '#2266ff' }, opacity: 1 }] } }); await loadPresets() });
      await openClean('del-me');
      await nudge(0.7);
      await page.waitForTimeout(400);
      await page.evaluate(() => saveSheet());
      await page.waitForTimeout(250);
      v.saveInputs = await page.evaluate(() => [...document.querySelectorAll('#sheetBody input')].filter(i => i.offsetParent !== null)
        .map(i => [i.id, Math.round(i.getBoundingClientRect().height)]));
      await tapText('Delete preset');
      await tapText('Tap again');
      await page.waitForFunction(() => !draftId, null, { timeout: 5000 }).catch(() => {});
      await page.waitForTimeout(300);
      v.afterDelete = await state();
      await page.click('#undoB');
      v.afterDeleteUndo = await state();
      await page.click('#redoB');
      await page.click('#nav button[data-t="play"]');
      await page.waitForTimeout(200);
      await page.click('#nav button[data-t="create"]');
      await page.waitForTimeout(800);
      v.barAfterDelete = await page.isVisible('#staleBar');
      await shot('after-delete-back-to-create');
      out.steps.push('review');
    }
  } catch (e) {
    out.errors.push('flow: ' + e.message.slice(0, 1500));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
