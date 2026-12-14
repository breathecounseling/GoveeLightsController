// End to end, the way the owner uses it (run by tests/test_music_e2e.py against a real controller
// driving fake boxes; that test records every frame sent to the house and checks it):
//   1. Play tab -> Music: "2 · Pick a look" -> Concert: whole band.
//   2. 🎤 Listen: Chrome's fake microphone plays the test song (tests/music_song.py) once through.
//   3. 🎵 Play a song: the same file is studied in the page, its map uploaded (the real
//      /api/song), then played here: play, pause, play, a seek to 21 s, on through the drop to
//      the end. The audio clock is sampled every 10 ms so the test can line the lights up with it.
//   4. 🎛 Music map (with its meters while the song plays) and ⏱ Lights early / late.
//   5. A desktop browser: 🖥 Listen to this PC.
// Prints one JSON line: wall-clock moments (ms, Date.now) of each step, the audio samples, errors.
// usage: NODE_PATH=$(npm root -g) node tests/ui_music_e2e.js URL song.wav [shot-dir]
const { chromium } = require('playwright');

(async () => {
  const [url, wav, shots] = process.argv.slice(2);
  const out = { errors: [], overflow: [], small: [], steps: [], ev: {}, samples: [] };
  const now = () => Date.now();
  // %noloop: the fake microphone plays the file once, from when the page opens it
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream',
    `--use-file-for-fake-audio-capture=${wav}%noloop`, '--autoplay-policy=no-user-gesture-required'] });
  try {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, hasTouch: true, isMobile: true });
    await context.grantPermissions(['microphone']);
    const page = await context.newPage();
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('console: ' + m.text()) });
    page.on('dialog', d => { out.errors.push('dialog: ' + d.message()); d.dismiss() });
    await page.addInitScript(() => {
      try { localStorage.setItem('setupSkip', '1') } catch (e) {}
      // when the microphone opens: the fake device starts the file then
      const md = navigator.mediaDevices, gum = md && md.getUserMedia && md.getUserMedia.bind(md);
      if (gum) md.getUserMedia = async c => { const s = await gum(c); window.__micAt = Date.now(); return s };
    });
    const shot = async (name, what) => {
      if (!shots) return;
      try { if (what) await page.locator(what).screenshot({ path: `${shots}/${name}.png` }); else await page.screenshot({ path: `${shots}/${name}.png` }) }
      catch (e) { out.errors.push('shot ' + name + ': ' + e.message) }
    };
    const width = async where => {
      const w = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth, innerWidth]);
      if (w[0] > w[2] || w[1] > w[2]) out.overflow.push(`${where}: ${w.join('/')}`);
    };
    const touch = async (sel, where) => {
      const small = await page.evaluate(s => [...document.querySelectorAll(s)].filter(b => b.offsetParent !== null)
        .filter(b => { const r = b.getBoundingClientRect(); return r.width && r.height })
        .map(b => [b.textContent.trim().slice(0, 30) || b.id, Math.round(b.getBoundingClientRect().height), Math.round(b.getBoundingClientRect().width)])
        .filter(x => x[1] < 44 || x[2] < 44), sel);
      small.forEach(x => out.small.push(`${where}: "${x[0]}" ${x[1]}x${x[2]}`));
    };
    const cardTop = () => page.evaluate(() => { const r = $('musCard').getBoundingClientRect(); scrollBy(0, r.top - 100) });
    const songAt = t => page.waitForFunction(t => $('songAudio').currentTime >= t, t, { polling: 10, timeout: 60000 });

    await page.goto(url, { waitUntil: 'load' });
    await page.waitForSelector('#presetGrid .pc', { timeout: 15000 });
    await page.waitForFunction(() => ST && ST.runs, null, { timeout: 10000 });
    await cardTop();
    await page.waitForTimeout(300);
    out.card = await page.evaluate(() => ({
      steps: [...document.querySelectorAll('#musCard .mstep')].map(e => e.textContent),
      give: [...document.querySelectorAll('#musCard .mrow')][0].querySelectorAll('button:not([hidden])').length,
      looks: [...document.querySelectorAll('#musLooks button')].map(b => b.textContent),
      tune: [...document.querySelectorAll('#musicRow button')].map(b => b.textContent),
      order: ['listenBtn', 'songPick', 'musLooks', 'musicRow'].map(id => Math.round($(id).getBoundingClientRect().top)) }));
    await width('music card'); await touch('#musCard button:not([hidden]), #musCard summary', 'music card');

    // 1. pick a Concert look
    await page.click('#musLooks [data-look="concert-whole-band"]');
    await page.waitForFunction(() => ST.playing && ST.playing.id === 'concert-whole-band'
      && document.querySelector('#musLooks [data-look="concert-whole-band"]').classList.contains('on'), null, { timeout: 8000 });
    await shot('1-play-music');
    out.steps.push('look');

    // 2. Listen with the (fake) microphone: the song once through
    out.ev.listenClick = now();
    await page.click('#listenBtn');
    await page.waitForFunction(() => LS.on && window.__micAt, null, { timeout: 10000 });
    out.ev.micAt = await page.evaluate(() => window.__micAt);
    await page.waitForTimeout(11000);
    out.listening = await page.evaluate(() => ({ note: $('listenNote').textContent, pressed: $('listenBtn').getAttribute('aria-pressed'), worklet: !!LS.tap }));
    await shot('2-listening');
    const songMs = 1000 * (+process.env.MUSIC_SONG_S || 30);       // (the test track's length)
    while (now() < out.ev.micAt + songMs + 1500) await page.waitForTimeout(250);
    await page.click('#listenBtn');
    out.ev.listenStop = now();
    out.steps.push('listened');
    await page.waitForTimeout(2600);                           // the listening phone is let go

    // 3. Play a song: the same file, studied here and uploaded
    out.ev.pick = now();
    await page.setInputFiles('#songFile', wav);
    await page.waitForFunction(() => !$('songProg').hidden, null, { timeout: 10000 });
    await page.waitForFunction(() => /Studying/.test($('songProgT').textContent), null, { timeout: 15000, polling: 20 }).catch(() => {});
    await shot('3-song-analysing');
    await page.waitForFunction(() => !$('songPlayer').hidden && SONG.id, null, { timeout: 90000 });
    out.ev.studied = now();
    out.song = await page.evaluate(() => ({ id: SONG.id, note: $('songNote').textContent, name: $('songName').textContent }));
    await width('song ready'); await touch('#musCard button:not([hidden]), #musCard summary', 'song ready');
    out.steps.push('studied');
    // the audio clock, every 10 ms, against the wall clock
    await page.evaluate(() => { window.__aud = []; const a = $('songAudio');
      setInterval(() => window.__aud.push([performance.timeOrigin + performance.now(), a.currentTime, a.paused ? 1 : 0]), 10) });
    await page.click('#songPlay');
    out.ev.play1 = now();
    await songAt(3.0);
    await shot('4-song-playing');
    await shot('house-01-drums', 'header');
    await songAt(6.0);
    await page.click('#songPlay');                             // pause
    out.ev.pause = now();
    await page.waitForTimeout(1500);
    out.paused = await page.evaluate(() => ({ btn: $('songPlay').textContent, t: $('songAudio').currentTime }));
    out.ev.pauseEnd = now();
    await page.click('#songPlay');                             // and on
    out.ev.play2 = now();
    await songAt(9.5);
    await shot('house-02-vocals', 'header');
    await songAt(10.5);
    out.ev.seek = now();
    await page.evaluate(() => { $('songAudio').currentTime = 19.0 });   // a seek (the slider does the same)
    await page.waitForFunction(() => $('songAudio').currentTime >= 19 && !$('songAudio').seeking, null, { polling: 10 });
    out.ev.seeked = now();
    await songAt(21.5);
    await shot('house-03-breakdown', 'header');
    await songAt(23.95);
    await page.waitForTimeout(60);
    await shot('house-04-drop', 'header');
    await songAt(25.0);
    await shot('house-05-after-the-drop', 'header');
    // the Music map with its meters, while the song plays
    await page.click('#musicRow button:first-child');
    await page.waitForSelector('#sheet.on .mmw', { timeout: 5000 });
    await page.waitForFunction(() => /Following the song/.test(document.querySelector('#mmNow').textContent), null, { timeout: 4000 }).catch(() => {});
    await page.waitForTimeout(600);
    out.map = await page.evaluate(() => ({ now: document.querySelector('#mmNow').textContent,
      meters: Object.fromEntries([...document.querySelectorAll('#mmParts button')].map(b => [b.dataset.p, parseFloat(b.querySelector('.lvl i').style.width) || 0])) }));
    await shot('5-music-map-meters');
    await width('music map'); await touch('#sheet button:not([hidden])', 'music map');
    await page.click('#sheet h3 button');
    await page.waitForFunction(() => $('songAudio').ended, null, { timeout: 15000, polling: 50 });
    out.ev.ended = now();
    out.steps.push('played');
    out.samples = await page.evaluate(() => window.__aud);
    // Lights early / late, from the Music card
    await page.waitForTimeout(300);
    await page.click('#musicRow button:nth-child(2)');
    await page.waitForSelector('#sheet.on .tapw', { timeout: 5000 });
    await page.waitForTimeout(400);
    await shot('6-lights-early-late');
    await width('timing'); await touch('#sheet button:not([hidden])', 'timing');
    await page.click('#sheet h3 button');
    out.steps.push('timing');

    // 4. a desktop browser: Listen to this PC
    const desk = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const dp = await desk.newPage();
    dp.on('pageerror', e => out.errors.push('desktop pageerror: ' + e.message));
    await dp.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    await dp.goto(url, { waitUntil: 'load' });
    await dp.waitForFunction(() => ST && ST.runs, null, { timeout: 10000 });
    await dp.click('#pcBtn');
    await dp.waitForFunction(() => !LS.starting, null, { timeout: 10000 }).catch(() => {});
    await dp.waitForTimeout(2500);
    out.pc = await dp.evaluate(() => ({ on: !!LS.on, src: LS.src, text: $('pcBtn').textContent }));
    await dp.evaluate(() => $('musCard').scrollIntoView({ block: 'center' }));
    await dp.waitForTimeout(300);
    if (shots) await dp.locator('#musCard').screenshot({ path: `${shots}/7-desktop-listen-to-this-pc.png` }).catch(e => out.errors.push('shot: ' + e.message));
    await dp.click('#pcBtn');
    await desk.close();
    out.steps.push('pc');
  } catch (e) {
    out.errors.push('driver: ' + (e && e.stack || e));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
