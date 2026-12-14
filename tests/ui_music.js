// Playwright check of Play -> Music on an iPhone-sized screen (run by
// tests/test_music_listen_ui.py against a real controller driving fake boxes):
//  1. Listen: Chrome's fake microphone plays a generated WAV (drums, a pad, a voice); the
//     page's updates to /api/beat (the real server) carry bands, kick/snare/hat, singing...
//  2. Play a song: a generated WAV is picked (setInputFiles), studied, and its map POSTed to
//     /api/song (the real server keeps it); then it plays and /api/song/play gets the
//     position; ⏱ Lights early / late -> Tap along sets the song timing on the lights' own
//     song clock (/api/music/calibrate); Forget asks, then DELETEs it.
// No JS errors, no horizontal scroll, 44 px touch targets in the card.
// usage: NODE_PATH=$(npm root -g) node tests/ui_music.js http://127.0.0.1:PORT/ mic.wav song.wav [shot-dir]
const { chromium } = require('playwright');

(async () => {
  const [url, micWav, songWav, shots] = process.argv.slice(2);
  const out = { errors: [], overflow: [], small: [], steps: [], beats: [], beatReplies: [], songMaps: [], plays: [], calibrations: [], deletes: [] };
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream',
    `--use-file-for-fake-audio-capture=${micWav}`, '--autoplay-policy=no-user-gesture-required'] });
  try {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, hasTouch: true, isMobile: true });
    await context.grantPermissions(['microphone']);
    const page = await context.newPage();
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('console: ' + m.text()) });
    await page.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    page.on('request', r => { if (r.url().endsWith('/api/beat') && r.method() === 'POST') out.beats.push({ at: Date.now(), body: JSON.parse(r.postData() || '{}') }) });
    page.on('response', async r => { if (r.url().endsWith('/api/beat') && r.request().method() === 'POST') out.beatReplies.push(r.status()) });
    // what the page asks of the song endpoints (the real server answers)
    const asked = new Set();
    page.on('request', r => { const p = new URL(r.url()).pathname; if (/^\/api\/(songs?|music)/.test(p)) asked.add(r.method() + ' ' + p);
      if (p === '/api/song' && r.method() === 'POST') out.songMaps.push(JSON.parse(r.postData()));
      if (p === '/api/song' && r.method() === 'DELETE') out.deletes.push([r.method(), r.url()]);
      if (p === '/api/song/play') out.plays.push({ at: Date.now(), body: JSON.parse(r.postData()) });
      if (p === '/api/music/calibrate') out.calibrations.push(JSON.parse(r.postData())) });
    page.on('response', async r => { const p = new URL(r.url()).pathname;
      if (p === '/api/song' && r.request().method() === 'POST') out.songReply = { status: r.status(), body: await r.json().catch(() => null) };
      if (p === '/api/music/calibrate') out.calReply = { status: r.status(), body: await r.json().catch(() => null) } });
    const width = async (where) => {
      const w = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth, innerWidth]);
      if (w[0] > w[2] || w[1] > w[2]) out.overflow.push(`${where}: ${w.join('/')}`);
    };
    const touch = async (sel, where) => {
      const small = await page.evaluate(s => [...document.querySelectorAll(s)].filter(b => b.offsetParent !== null)
        .map(b => [b.textContent.trim().slice(0, 30) || b.id, Math.round(b.getBoundingClientRect().height), Math.round(b.getBoundingClientRect().width)])
        .filter(x => x[1] < 44 || x[2] < 44), sel);
      small.forEach(x => out.small.push(`${where}: "${x[0]}" ${x[1]}x${x[2]}`));
    };
    const shot = async (name, sel = '#musCard') => { if (shots) await page.evaluate(() => { const r = $('musCard').getBoundingClientRect(); scrollBy(0, r.top - 110) }), await page.locator(sel).screenshot({ path: `${shots}/${name}.png` }).catch(e => out.errors.push('shot: ' + e.message)) };

    await page.goto(url, { waitUntil: 'load' });
    await page.waitForFunction(() => typeof refresh === 'function' && ST && ST.runs, null, { timeout: 10000 });
    await page.waitForFunction(() => document.querySelector('#songSaved'), null, { timeout: 5000 });
    await page.locator('#musCard').scrollIntoViewIfNeeded();
    out.idle = await page.evaluate(() => ({ pcHidden: $('pcBtn').hidden, note: $('listenNote').textContent, pick: $('songPick').textContent,
      savedOpen: $('songSaved').open, playerHidden: $('songPlayer').hidden }));
    out.idle.asked = [...asked];
    await width('idle'); await touch('#musCard button:not([hidden]), #musCard summary', 'idle');
    await shot('1-music-card');
    out.steps.push('idle');

    // 1. Listen with the (fake) microphone
    await page.click('#listenBtn');
    await page.waitForFunction(() => LS.on && LS.f, null, { timeout: 8000 });
    out.worklet = await page.evaluate(() => !!LS.tap);
    const t0 = Date.now();
    await page.waitForTimeout(9000);
    out.listening = await page.evaluate(() => ({ pressed: $('listenBtn').getAttribute('aria-pressed'), text: $('listenBtn').textContent, note: $('listenNote').textContent,
      bpm: LS.bpm, noLook: !$('musNoLook').hidden, lookMusic: ST.look_music }));
    out.beatWindow = (Date.now() - t0) / 1000;
    await width('listening'); await touch('#musCard button:not([hidden]), #musCard summary', 'listening');
    await shot('2-listening');
    await page.click('#listenBtn');
    await page.waitForTimeout(300);
    out.stopped = await page.evaluate(() => ({ on: !!LS.on, pressed: $('listenBtn').getAttribute('aria-pressed') }));
    out.steps.push('listened');

    // 2. Pick a song: studied, uploaded, played
    await page.setInputFiles('#songFile', songWav);
    await page.waitForFunction(() => !$('songProg').hidden || !$('songPlayer').hidden, null, { timeout: 8000 });
    await shot('3-studying');
    await page.waitForFunction(() => !$('songPlayer').hidden, null, { timeout: 60000 });
    await page.waitForFunction(() => $('songN').textContent !== '', null, { timeout: 10000 });   // the saved list reloads after the upload
    out.ready = await page.evaluate(() => ({ name: $('songName').textContent, note: $('songNote').textContent, id: SONG.id, saved: $('songN').textContent,
      micNote: !$('listenNote').hidden, noLook: !$('musNoLook').hidden }));
    await width('song ready'); await touch('#musCard button:not([hidden]), #musCard summary', 'song ready');
    await shot('4-song-ready');
    out.steps.push('studied');
    const p0 = out.plays.length;
    await page.click('#songPlay');
    await page.waitForTimeout(2200);
    out.playing = await page.evaluate(() => ({ btn: $('songPlay').textContent, time: $('songTime').textContent, t: $('songAudio').currentTime,
      noLook: !$('musNoLook').hidden, micNote: !$('listenNote').hidden }));
    await touch('#musCard button:not([hidden]), #musCard summary', 'song playing');
    await shot('5-song-playing');
    // nothing on the house follows music: one tap puts on a look that does
    await page.click('#musNoLook button');
    await page.waitForFunction(() => ST && ST.look_music === true, null, { timeout: 5000 }).catch(() => {});
    out.lookOn = await page.evaluate(() => ({ noLook: !$('musNoLook').hidden, lookMusic: ST.look_music, playing: ST.playing && ST.playing.id }));
    await shot('5b-look-on');
    // ⏱ Lights early / late -> Tap along: 8 taps 0.1 s after the song's beats (the audio clock)
    await page.click('#musicRow button:nth-child(2)');
    await page.waitForSelector('#sheet.on #tapPad', { timeout: 5000 });
    await page.waitForFunction(() => /the song playing/.test(document.querySelector('#tapNote').textContent), null, { timeout: 4000 }).catch(() => {});
    if (shots) await page.locator('#sheet').screenshot({ path: `${shots}/6-tap-along.png` }).catch(e => out.errors.push('shot: ' + e.message));
    for (let i = 0; i < 8; i++){
      const wait = await page.evaluate(() => { const a = $('songAudio'), t = a.currentTime, b = SONG.beats.find(b => b + 0.1 > t + 0.03); return b == null ? null : (b + 0.1 - t) * 1000 });
      if (wait == null) break;
      await page.waitForTimeout(Math.max(0, wait - 6));
      await page.dispatchEvent('#tapPad', 'pointerdown');
    }
    await page.waitForFunction(() => /Set:|Not set/.test(document.querySelector('#tapRes').textContent), null, { timeout: 6000 }).catch(() => {});
    out.tap = await page.evaluate(() => ({ res: document.querySelector('#tapRes').textContent }));
    await touch('#sheet button', 'tap along');
    if (shots) await page.locator('#sheet').screenshot({ path: `${shots}/7-tap-result.png` }).catch(e => out.errors.push('shot: ' + e.message));
    await page.click('#sheet h3 button');
    await page.waitForTimeout(200);
    await page.click('#songPlay');                                   // pause
    await page.waitForTimeout(400);
    out.paused = await page.evaluate(() => ({ btn: $('songPlay').textContent, note: $('songNote').textContent }));
    if (shots) await page.locator('#musCard').screenshot({ path: `${shots}/7b-paused.png` }).catch(e => out.errors.push('shot: ' + e.message));
    // the Music map's Hearing line says a paused song is holding the house
    await page.click('#musicRow button:first-child');
    await page.waitForSelector('#sheet.on .mmw', { timeout: 5000 });
    await page.waitForFunction(() => /paused/.test(document.querySelector('#mmNow').textContent), null, { timeout: 4000 }).catch(() => {});
    out.pausedMap = await page.evaluate(() => document.querySelector('#mmNow').textContent);
    if (shots) await page.screenshot({ path: `${shots}/7c-paused-music-map.png` }).catch(e => out.errors.push('shot: ' + e.message));
    await page.click('#sheet h3 button');
    await page.waitForTimeout(200);
    await page.evaluate(() => { const a = $('songAudio'); a.currentTime = 12 });
    await page.waitForTimeout(500);
    // paused and left for a minute: the page lets go (the look plays again) and says so
    const pl = out.plays.length;
    await page.evaluate(() => { SONG.pausedAt -= SONG_PAUSE_HOLD * 1000 + 500 });
    await page.waitForTimeout(1300);
    out.lapsed = await page.evaluate(() => ({ note: $('songNote').textContent, posting: !!SONG.timer }));
    out.lapsed.posts = out.plays.slice(pl).map(p => p.body);
    await page.evaluate(() => { const a = $('songAudio'); a.currentTime = 13 });   // a seek after: still let go
    await page.waitForTimeout(400);
    out.lapsed.after = out.plays.length - pl - out.lapsed.posts.length;
    out.playPosts = out.plays.slice(p0).map(p => p.body);
    out.steps.push('played');
    await page.evaluate(() => { $('songSaved').open = true });
    await page.waitForTimeout(100);
    await width('saved'); await touch('#musCard button:not([hidden]), #musCard summary', 'saved');
    await shot('8-saved-songs');
    // picking the same file again reuses the study (no second upload)
    await page.setInputFiles('#songFile', songWav);
    await page.waitForFunction(() => !$('songPlayer').hidden, null, { timeout: 10000 });
    out.reused = out.songMaps.length;
    page.once('dialog', d => d.accept());
    await page.click('#songList button');
    await page.waitForTimeout(500);
    out.forgot = await page.evaluate(() => ({ player: $('songPlayer').hidden, n: $('songN').textContent, list: $('songList').textContent }));
    out.steps.push('forgot');
    out.songMaps = out.songMaps.map(m => ({ name: m.name, duration: m.duration, fps: m.fps, bpm: m.bpm, key: m.key, n: m.frames.vocal.length,
      frameKeys: Object.keys(m.frames).sort(), bandsN: m.frames.bands.length, band0: m.frames.bands[100], chroma0: m.frames.chroma[100],
      beats: m.beats, downbeats: m.downbeats.length, hits: Object.fromEntries(Object.entries(m.hits).map(([k, v]) => [k, v.length])),
      kicks: m.hits.kick.slice(0, 12), sections: m.sections, drops: m.drops, bytes: JSON.stringify(m).length }));
    // 3. on a desktop browser: "Listen to this PC" (screen sharing with the system sound)
    const desk = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const dp = await desk.newPage();
    dp.on('pageerror', e => out.errors.push('desktop pageerror: ' + e.message));
    await dp.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    await dp.goto(url, { waitUntil: 'load' });
    await dp.waitForFunction(() => typeof refresh === 'function' && ST && ST.runs, null, { timeout: 10000 });
    await dp.waitForTimeout(300);
    out.desktop = await dp.evaluate(() => ({ pc: !$('pcBtn').hidden && $('pcBtn').offsetParent !== null, text: $('pcBtn').textContent }));
    await dp.evaluate(() => $('musCard').scrollIntoView({ block: 'center' }));
    if (shots) await dp.screenshot({ path: `${shots}/9-desktop-pc.png` }).catch(e => out.errors.push('shot: ' + e.message));
    // Chrome's fake devices share the fake microphone's sound as the screen's
    const pcBeats = [];
    dp.on('request', r => { if (r.url().endsWith('/api/beat') && r.method() === 'POST') pcBeats.push(JSON.parse(r.postData() || '{}')) });
    await dp.click('#pcBtn');
    await dp.waitForFunction(() => !LS.starting, null, { timeout: 10000 }).catch(() => {});
    await dp.waitForTimeout(2500);
    out.pcNote = await dp.evaluate(() => ({ note: $('listenNote').textContent, on: !!LS.on, src: LS.src, pressed: $('pcBtn').getAttribute('aria-pressed'),
      mic: $('listenBtn').getAttribute('aria-pressed'), text: $('pcBtn').textContent, video: LS.stream ? LS.stream.getVideoTracks().length : -1 }));
    if (shots) await dp.screenshot({ path: `${shots}/10-desktop-pc-listening.png` }).catch(e => out.errors.push('shot: ' + e.message));
    await dp.click('#pcBtn');
    out.pcBeats = pcBeats.filter(b => !b.stop).map(b => b.source);
    out.pcStop = pcBeats.some(b => b.stop);
    // a share without sound: the page says what to tick
    await dp.evaluate(() => { navigator.mediaDevices.getDisplayMedia = async () => { const c = document.createElement('canvas'); return c.captureStream(1) } });
    await dp.click('#pcBtn');
    await dp.waitForFunction(() => !LS.starting, null, { timeout: 10000 }).catch(() => {});
    out.pcNoSound = await dp.evaluate(() => ({ note: $('listenNote').textContent, on: !!LS.on }));
    if (shots) await dp.screenshot({ path: `${shots}/11-desktop-pc-no-sound.png` }).catch(e => out.errors.push('shot: ' + e.message));
    await desk.close();
  } catch (e) {
    out.errors.push('driver: ' + (e && e.stack || e));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
