// Playwright check of the radio station on an iPhone-sized screen (run by
// tests/test_station_ui.py against a real controller driving fake boxes). The song study
// (POST /api/song, GET /api/songs) is the real server's; the station's own endpoints
// (GET/POST /api/station, POST /api/station/cmd, PUT /api/song/audio, the visitor page's
// station and audio) are stubbed here exactly as the contract describes them.
//  1. Play -> 📻 Radio station: off air with nothing to play, then the station sheet.
//  2. 🎵 Add a new song file: a generated WAV is studied (real server) and its sound sent as a
//     16-bit stereo WAV in parts (bytes and headers checked); a 48 kHz file stays 48 kHz; a
//     sound that fails twice leaves the song with "Add the audio", which sends it again.
//  3. The playlist: reorder, take off (asks first), add back; On air from sunset until 10 pm;
//     88.1 FM (a wrong number is refused in plain words); play -> "On air: …".
//  4. 🪧 Print the yard sign: "Tune to 88.1 FM" and the visitor page's QR code.
//  5. The visitor page: Listen on your phone stays within 150 ms of the station for 20 s.
//  6. 🎤 Listen with: fake inputs listed, the choice remembered and used for the microphone.
// No JS errors, no horizontal scroll, 44 px touch targets.
// usage: NODE_PATH=$(npm root -g) node tests/ui_station.js http://127.0.0.1:PORT/ visitor-token song.wav song48.wav long.wav [shot-dir]
const { chromium } = require('playwright');
const fs = require('fs');

(async () => {
  const [url, tok, songWav, song48Wav, longWav, shots] = process.argv.slice(2);
  const out = { errors: [], overflow: [], small: [], steps: [], parts: [], stationPosts: [], cmds: [], dialogs: [] };
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream',
    `--use-file-for-fake-audio-capture=${songWav}`, '--autoplay-policy=no-user-gesture-required'] });
  // ---- the station, as the contract describes it
  const SONGS = {};                         // id -> {name, duration} (from the real /api/songs)
  const AUDIO = {};                         // id -> true once all its parts arrived
  const S = { frequency: '', playlist: [], shuffle: false, loop: true, gap_s: 2,
    schedule: { mode: 'off', start: '18:00', end: '22:00', days: [0, 1, 2, 3, 4, 5, 6] },
    volume: 0.8, offset_ms: 0, output: 'default', outputs: ['default', 'Speakers (Realtek)', 'USB Audio Device'], look: 'concert-whole-band' };
  const P = { on: false, playing: false, cur: 0, t0: 0, pos: 0 };
  let failSound = 0;                        // the next PUTs to answer 500
  const pos = () => P.playing ? (Date.now() - P.t0) / 1000 : P.pos;
  const row = id => id ? { id, name: (SONGS[id] || {}).name || id, duration: (SONGS[id] || {}).duration || 0 } : null;
  const view = () => ({ ...S, on_air: P.on, now: P.on ? { ...row(S.playlist[P.cur]), pos: Math.round(pos() * 1000) / 1000, playing: P.playing } : null,
    next: P.on && S.playlist.length > 1 ? row(S.playlist[(P.cur + 1) % S.playlist.length]) : null, player: { kind: 'waveout', ok: true, error: '' } });
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
  const uploads = {};
  async function station(route){
    const r = route.request(), u = new URL(r.url()), m = r.method();
    if (u.pathname === '/api/status'){                // the contract: status carries station {on_air, now, next}
      const res = await route.fetch(), j = await res.json(), v = view();
      j.station = { on_air: v.on_air, now: v.now, next: v.next };
      return json(route, j);
    }
    if (u.pathname === '/api/songs'){
      const res = await route.fetch(), j = await res.json();
      for (const s of j.songs || []){ SONGS[s.id] = { name: s.name, duration: s.duration }; if (AUDIO[s.id]) s.audio = true }
      return json(route, j);
    }
    if (u.pathname === '/api/song/audio' && m === 'PUT'){
      const id = u.searchParams.get('id'), part = +u.searchParams.get('part'), parts = +u.searchParams.get('parts'), body = r.postDataBuffer();
      out.parts.push({ id, part, parts, bytes: body ? body.length : 0, type: r.headers()['content-type'], xrw: r.headers()['x-requested-with'] });
      if (failSound > 0){ failSound--; return json(route, { ok: false, error: 'disk full' }, 500) }
      (uploads[id] ||= [])[part] = body;
      if (uploads[id].filter(Boolean).length === parts){ AUDIO[id] = Buffer.concat(uploads[id]); }
      return json(route, { ok: true });
    }
    if (u.pathname === '/api/station' && m === 'GET') return json(route, view());
    if (u.pathname === '/api/station' && m === 'POST'){
      const b = JSON.parse(r.postData() || '{}'); out.stationPosts.push(b);
      if ('frequency' in b && !(/^\d{2,3}\.\d$/.test(b.frequency) && +b.frequency >= 87.5 && +b.frequency <= 108))
        return json(route, { ok: false, error: 'The frequency must be between 87.5 and 108.0' }, 400);
      Object.assign(S, b); return json(route, { ok: true, ...view() });
    }
    if (u.pathname === '/api/station/cmd'){
      const b = JSON.parse(r.postData() || '{}'); out.cmds.push(b);
      if (b.cmd === 'play'){ if (!P.on){ P.on = true; P.cur = 0; P.pos = 0 } P.playing = true; P.t0 = Date.now() - P.pos * 1000 }
      else if (b.cmd === 'pause'){ P.pos = pos(); P.playing = false }
      else if (b.cmd === 'stop'){ P.on = false; P.playing = false; P.pos = 0 }
      else if (b.cmd === 'play_id'){ P.on = true; P.cur = Math.max(0, S.playlist.indexOf(b.id)); P.playing = true; P.t0 = Date.now() }
      else if (b.cmd === 'next' || b.cmd === 'prev'){ P.cur = (P.cur + (b.cmd === 'next' ? 1 : S.playlist.length - 1)) % S.playlist.length; P.t0 = Date.now(); P.pos = 0 }
      return json(route, { ok: true, ...view() });
    }
    return route.continue();
  }
  try {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, hasTouch: true, isMobile: true, timezoneId: 'America/Denver' });
    await context.grantPermissions(['microphone']);
    await context.addInitScript(() => { try { localStorage.setItem('setupSkip', '1') } catch (e) {} });
    const page = await context.newPage();
    page.on('pageerror', e => out.errors.push('pageerror: ' + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/favicon|status of 500/.test(m.text())) out.errors.push('console: ' + m.text()) });
    let accept = true;
    page.on('dialog', d => { out.dialogs.push(d.message()); accept ? d.accept() : d.dismiss() });
    await page.route(/\/api\/(station(\/cmd)?|songs|song\/audio|status)(\?.*)?$/, station);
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
    const shot = async (p, name, sel) => { if (!shots) return;
      await (sel ? p.locator(sel).screenshot({ path: `${shots}/${name}.png` }) : p.screenshot({ path: `${shots}/${name}.png` })).catch(e => out.errors.push('shot: ' + e.message)) };
    const SHEET = '#sheet button:not([hidden]), #sheet select, #sheet input[type=time], #sheet input[type=text], #sheet a.btnlink';
    const status = () => page.evaluate(() => document.querySelector('#sheet.on [data-stn="stat"] span, #stnCard [data-stn="stat"] span').textContent);

    await page.goto(url, { waitUntil: 'load' });
    await page.waitForFunction(() => typeof refresh === 'function' && ST && ST.runs, null, { timeout: 10000 });
    await page.locator('#stnCard').scrollIntoViewIfNeeded();             // (station.js loads once the card is near)
    await page.waitForFunction(() => STN.s, null, { timeout: 10000 });
    out.card = await page.evaluate(() => ({ stat: document.querySelector('#stnCard [data-stn="stat"] span').textContent, open: $('stnOpen').textContent,
      freq: $('stnFreqT').textContent, nowHidden: document.querySelector('#stnCard [data-stn="nowbox"]').hidden }));
    await width(page, 'card'); await touch(page, '#stnCard button:not([hidden])', 'card');
    await shot(page, '1-card-off-air', '#stnCard');
    out.steps.push('card');

    // ---- the sheet
    await page.click('#stnOpen');
    await page.waitForSelector('#sheet.on #stnSheet', { timeout: 5000 });
    out.sheet0 = await page.evaluate(() => ({ list: $('stnList').textContent.trim(), outVisible: !$('stnOutW').hidden,
      outs: [...$('stnOut').options].map(o => o.textContent), look: $('stnLook').value, when: $('stnWhen').hidden }));
    await width(page, 'sheet'); await touch(page, SHEET, 'sheet');
    await shot(page, '2-sheet-empty');
    // a new song: studied by the real server, its sound sent in parts
    await page.setInputFiles('#stnFile', songWav);
    await page.waitForFunction(() => /Added|playlist/.test($('stnAddNote').textContent), null, { timeout: 90000 });
    out.added1 = await page.evaluate(() => ({ note: $('stnAddNote').textContent, playlist: STN.s.playlist.slice(), rows: [...document.querySelectorAll('#stnList .strow')].map(r => r.textContent.replace(/\s+/g, ' ').trim()) }));
    // the 48 kHz song: the first two tries of its first part fail -> no sound -> Add the audio
    failSound = 2;
    await page.setInputFiles('#stnFile', song48Wav);
    await page.waitForFunction(() => /playlist|Added/.test($('stnAddNote').textContent) && !STN.importing, null, { timeout: 90000 });
    await page.waitForTimeout(300);
    out.added2 = await page.evaluate(() => ({ note: $('stnAddNote').textContent, playlist: STN.s.playlist.slice(), sound: !!document.querySelector('#stnList [data-act="sound"]') }));
    await touch(page, SHEET, 'sheet with songs');
    await shot(page, '3-no-audio');
    const [chooser] = await Promise.all([page.waitForEvent('filechooser', { timeout: 5000 }).catch(() => null), page.click('#stnList [data-act="sound"]')]);
    if (chooser) await chooser.setFiles(song48Wav); else await page.setInputFiles('#stnSoundFile', song48Wav);
    await page.waitForFunction(() => /has its sound now/.test($('stnAddNote').textContent), null, { timeout: 60000 });
    await page.waitForTimeout(300);
    out.sounded = await page.evaluate(() => ({ note: $('stnAddNote').textContent, sound: !!document.querySelector('#stnList [data-act="sound"]') }));
    out.steps.push('songs');
    for (const [id, buf] of Object.entries(AUDIO)) if (Buffer.isBuffer(buf)){
      const sr = buf.readUInt32LE(24);
      let peak = 0; for (let o = 44; o < buf.length; o += 2) peak = Math.max(peak, Math.abs(buf.readInt16LE(o)));
      (out.wavs ||= {})[id] = { riff: buf.toString('ascii', 0, 4), wave: buf.toString('ascii', 8, 12), fmt: buf.readUInt16LE(20), ch: buf.readUInt16LE(22), sr,
        byteRate: buf.readUInt32LE(28), bits: buf.readUInt16LE(34), data: buf.toString('ascii', 36, 40), dataLen: buf.readUInt32LE(40), riffLen: buf.readUInt32LE(4),
        bytes: buf.length, secs: (buf.length - 44) / (sr * 4), peak };
    }
    // reorder, take off (asks; "no" keeps it), add back
    const order0 = await page.evaluate(() => STN.s.playlist.slice());
    await page.click('#stnList .strow[data-i="0"] [data-act="down"]');
    await page.waitForFunction(o => STN.s.playlist[0] === o[1], order0, { timeout: 5000 });
    out.reordered = await page.evaluate(() => STN.s.playlist.slice());
    out.reorderNames = await page.evaluate(() => [...document.querySelectorAll('#stnList .strow b')].map(b => b.textContent));
    accept = false;
    await page.click('#stnList .strow[data-i="1"] [data-act="rm"]');
    await page.waitForTimeout(300);
    out.keptOnNo = await page.evaluate(() => STN.s.playlist.length);
    accept = true;
    await page.click('#stnList .strow[data-i="1"] [data-act="rm"]');
    await page.waitForFunction(() => STN.s.playlist.length === 1, null, { timeout: 5000 });
    out.removed = await page.evaluate(() => ({ playlist: STN.s.playlist.slice(), lib: [...document.querySelectorAll('#stnLib [data-add]')].map(b => b.dataset.add) }));
    await page.click('#stnLib [data-add]');
    await page.waitForFunction(() => STN.s.playlist.length === 2, null, { timeout: 5000 });
    out.addedBack = await page.evaluate(() => STN.s.playlist.slice());
    out.steps.push('playlist');
    // on air from sunset until 10 pm
    await page.click('#stnMode [data-v="sunset"]');
    await page.waitForFunction(() => STN.s.schedule.mode === 'sunset', null, { timeout: 5000 });
    await page.waitForTimeout(200);
    out.sunset = await page.evaluate(() => ({ end: $('stnEnd').value, startHidden: $('stnStart').hidden, label: $('stnWhenA').textContent,
      days: [...document.querySelectorAll('#stnDays button.on')].length, note: $('stnWhenNote').textContent, line: stnLine()[1],
      sun: (sunsetOn(new Date(2026, 11, 14)) || {}).toISOString && sunsetOn(new Date(2026, 11, 14)).toISOString() }));
    await page.fill('#stnEnd', '22:00'); await page.dispatchEvent('#stnEnd', 'change');
    // a weekend-only station, then every day again
    await page.click('#stnDays [data-d="0"]');
    await page.waitForFunction(() => !STN.s.schedule.days.includes(0), null, { timeout: 5000 });
    await page.click('#stnDays [data-d="0"]');
    await page.waitForFunction(() => STN.s.schedule.days.includes(0), null, { timeout: 5000 });
    // the frequency: a wrong number is refused without asking the lights, then 88.1
    const posts0 = out.stationPosts.length;
    await page.fill('#stnFreq', '120'); await page.dispatchEvent('#stnFreq', 'change');
    await page.waitForTimeout(200);
    out.badFreq = { err: await page.textContent('#stnFreqErr'), posted: out.stationPosts.length - posts0 };
    // a whole number is saved with its tenth, and said; one car radios can't tune is warned about (not refused)
    await page.fill('#stnFreq', '88'); await page.press('#stnFreq', 'Enter');
    await page.waitForFunction(() => STN.s.frequency === '88.0', null, { timeout: 5000 });
    await page.waitForTimeout(300);
    out.evenFreq = { field: await page.inputValue('#stnFreq'), warn: await page.evaluate(() => $('stnFreqWarn').hidden ? '' : $('stnFreqWarn').textContent),
      toast: await page.textContent('#toast'), posts: out.stationPosts.filter(x => x.frequency === '88.0').length };
    out.offRange = await page.evaluate(() => { const i = document.querySelector('#stnOff input'); return [i.min, i.max, i.step] });
    await page.fill('#stnFreq', '88.1'); await page.press('#stnFreq', 'Enter');
    await page.waitForFunction(() => STN.s.frequency === '88.1', null, { timeout: 5000 });
    await page.waitForTimeout(200);
    out.freqWarnAfter = await page.evaluate(() => $('stnFreqWarn').hidden);
    out.freq = { err: await page.textContent('#stnFreqErr'), card: await page.textContent('#stnFreqT') };
    await shot(page, '4-sheet-set-up');
    await page.evaluate(() => { $('sheet').scrollTop = $('sheet').scrollHeight });
    await shot(page, '5-sheet-bottom');
    await width(page, 'sheet set up'); await touch(page, SHEET, 'sheet set up');
    out.steps.push('settings');
    // play: on air
    await page.evaluate(() => { $('sheet').scrollTop = 0 });
    await page.click('#stnSheet [data-cmd="toggle"]');
    await page.waitForFunction(() => /^On air: /.test(document.querySelector('#stnSheet [data-stn="stat"] span').textContent), null, { timeout: 5000 });
    await page.waitForTimeout(1600);
    out.onAir = await page.evaluate(() => ({ stat: document.querySelector('#stnSheet [data-stn="stat"] span').textContent, btn: document.querySelector('#stnSheet [data-stn="play"]').textContent,
      next: document.querySelector('#stnSheet [data-stn="next"]').textContent, cur: document.querySelector('#stnList .strow.cur b') && document.querySelector('#stnList .strow.cur b').textContent }));
    await shot(page, '6-on-air');
    out.steps.push('on air');
    // the yard sign
    await page.evaluate(() => { const o = window.open; window.open = (...a) => { const w = o.apply(window, a); if (w) w.print = () => { w.__printed = true }; return w } });
    const [pop] = await Promise.all([context.waitForEvent('page', { timeout: 8000 }), page.click('#stnSheet .stfoot button')]);
    await pop.waitForFunction(() => document.body && document.body.textContent.includes('FM') && window.__printed, null, { timeout: 8000 }).catch(() => {});
    out.sign = await pop.evaluate(() => ({ text: document.body.innerText, fm: document.getElementById('fm') && document.getElementById('fm').textContent,
      qr: !!document.querySelector('#qr svg'), printed: !!window.__printed }));
    if (shots) await pop.screenshot({ path: `${shots}/7-yard-sign.png`, fullPage: true }).catch(e => out.errors.push('shot: ' + e.message));
    await pop.close();
    await page.click('#sheet h3 button');
    await page.waitForTimeout(400);
    await page.locator('#stnCard').scrollIntoViewIfNeeded();
    out.cardOn = await page.evaluate(() => ({ stat: document.querySelector('#stnCard [data-stn="stat"] span').textContent, freq: $('stnFreqT').textContent,
      air: $('stnCard').classList.contains('air'), name: document.querySelector('#stnCard [data-stn="name"]').textContent }));
    await width(page, 'card on air'); await touch(page, '#stnCard button:not([hidden])', 'card on air');
    await shot(page, '8-card-on-air', '#stnCard');
    out.steps.push('sign');

    // ---- the visitor page: Listen on your phone, against a stubbed station 2 s into a 40 s song
    const LONG = fs.readFileSync(longWav), T0 = Date.now(), BASE = 2;
    const vis = await context.newPage();
    vis.on('pageerror', e => out.errors.push('visitor pageerror: ' + e.message));
    vis.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('visitor console: ' + m.text()) });
    out.visAsked = [];
    await vis.route(/\/api\/visit\/[^/]+\/(station|audio)(\?.*)?$/, route => {
      const u = new URL(route.request().url()); out.visAsked.push(u.pathname.split('/').pop() + u.search);
      if (u.pathname.endsWith('/station')) return json(route, { on_air: true, frequency: '88.1',
        now: { id: 'long-song', name: 'Long Song', pos: BASE + (Date.now() - T0) / 1000, duration: 40, playing: true }, next: null });
      const range = route.request().headers()['range'], total = LONG.length;
      const m = range && /bytes=(\d+)-(\d*)/.exec(range);
      if (m){ const a = +m[1], b = m[2] ? Math.min(+m[2], total - 1) : total - 1;
        return route.fulfill({ status: 206, headers: { 'Content-Type': 'audio/wav', 'Accept-Ranges': 'bytes', 'Content-Range': `bytes ${a}-${b}/${total}` }, body: LONG.subarray(a, b + 1) }) }
      return route.fulfill({ status: 200, headers: { 'Content-Type': 'audio/wav', 'Accept-Ranges': 'bytes' }, body: LONG });
    });
    await vis.goto(new URL(`/visit/${tok}`, url).href, { waitUntil: 'load' });
    await vis.waitForFunction(() => !document.getElementById('radio').hidden, null, { timeout: 10000 });
    out.visitor = await vis.evaluate(() => ({ freq: document.getElementById('fmFreq').textContent, now: document.getElementById('fmNow').textContent, btn: document.getElementById('lsBtn').textContent }));
    await width(vis, 'visitor'); await touch(vis, '#radio button:not([hidden])', 'visitor');
    await shot(vis, '9-visitor-radio', '#radio');
    await vis.click('#lsBtn');
    await vis.waitForFunction(() => R.a && !R.a.paused && R.a.currentTime > 0, null, { timeout: 10000 });
    const tPlay = Date.now(), errs = [];
    while (Date.now() - tPlay < 21500){
      await vis.waitForTimeout(250);
      const x = await vis.evaluate(() => ({ ct: R.a.currentTime, at: Date.now(), paused: R.a.paused, rate: R.a.playbackRate }));
      if (Date.now() - tPlay > 1500) errs.push({ e: Math.round((x.ct - (BASE + (x.at - T0) / 1000)) * 1000), paused: x.paused, rate: x.rate });
    }
    out.sync = { n: errs.length, max: Math.max(...errs.map(e => Math.abs(e.e))), paused: errs.filter(e => e.paused).length,
      worst: errs.slice().sort((a, b) => Math.abs(b.e) - Math.abs(a.e)).slice(0, 3), last: errs.slice(-3), stationFetches: out.visAsked.filter(a => a === 'station').length };
    out.visPlaying = await vis.evaluate(() => document.getElementById('lsNow').textContent);
    await vis.click('#lsEarly');
    out.nudge = await vis.evaluate(() => ({ late: R.late, text: document.getElementById('lsNudge').textContent }));
    await vis.click('#lsLate');
    await touch(vis, '#radio button:not([hidden])', 'visitor listening');
    await shot(vis, '10-visitor-listening', '#radio');
    await vis.click('#lsBtn');
    out.visStopped = await vis.evaluate(() => ({ on: R.on, paused: R.a.paused, btn: document.getElementById('lsBtn').textContent }));
    await vis.close();
    out.steps.push('visitor');

    // ---- 🎤 Listen with: the inputs this computer has (faked), remembered and used
    const mp = await context.newPage();
    mp.on('pageerror', e => out.errors.push('mic pageerror: ' + e.message));
    mp.on('console', m => { if (m.type() === 'error' && !/favicon/.test(m.text())) out.errors.push('mic console: ' + m.text()) });
    await mp.route(/\/api\/(station(\/cmd)?|songs|song\/audio|status)(\?.*)?$/, station);
    await mp.addInitScript(() => {
      const fake = [['default', 'audioinput', 'Default'], ['mic-usb', 'audioinput', 'Microphone (USB)'], ['line-in', 'audioinput', 'Line In (Realtek Audio)'], ['spk', 'audiooutput', 'Speakers']]
        .map(([deviceId, kind, label]) => ({ deviceId, kind, label, groupId: 'g-' + deviceId, toJSON(){ return { deviceId, kind, label } } }));
      navigator.mediaDevices.enumerateDevices = async () => fake;
      const orig = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      window.__gum = [];
      navigator.mediaDevices.getUserMedia = async c => { window.__gum.push(JSON.parse(JSON.stringify(c)));
        const a = { ...(c.audio || {}) }; const want = a.deviceId && a.deviceId.exact; delete a.deviceId;
        if (want === 'gone'){ const e = new Error('no such input'); e.name = 'OverconstrainedError'; throw e }
        return orig({ audio: a }) };
    });
    await mp.goto(url, { waitUntil: 'load' });
    await mp.waitForFunction(() => typeof refresh === 'function' && ST && ST.runs && !$('micPick').hidden, null, { timeout: 10000 });
    await mp.locator('#musCard').scrollIntoViewIfNeeded();
    out.mic = await mp.evaluate(() => ({ options: [...$('micSel').options].map(o => o.textContent), value: $('micSel').value, note: document.querySelector('#micPick .help').textContent }));
    await mp.selectOption('#micSel', 'line-in');
    out.micStored = await mp.evaluate(() => localStorage.getItem('micInput'));
    await width(mp, 'mic picker'); await touch(mp, '#musCard button:not([hidden]), #musCard select', 'mic picker');
    await shot(mp, '11-listen-with', '#musCard');
    await mp.click('#listenBtn');
    await mp.waitForFunction(() => LS.on, null, { timeout: 8000 });
    out.micUsed = await mp.evaluate(() => window.__gum.map(c => c.audio && c.audio.deviceId));
    await mp.click('#listenBtn');
    // remembered after a reload; an unplugged input falls back to the usual microphone and says so
    await mp.reload({ waitUntil: 'load' });
    await mp.waitForFunction(() => typeof refresh === 'function' && ST && ST.runs && !$('micPick').hidden, null, { timeout: 10000 });
    out.micAfterReload = await mp.evaluate(() => $('micSel').value);
    await mp.evaluate(() => localStorage.setItem('micInput', JSON.stringify({ id: 'gone', label: 'Old USB mic' })));
    await mp.click('#listenBtn');
    await mp.waitForFunction(() => LS.on, null, { timeout: 8000 });
    await mp.waitForFunction(() => /usual microphone/.test($('listenNote').textContent), null, { timeout: 8000 }).catch(() => {});
    out.micFallback = await mp.evaluate(() => ({ asked: window.__gum.map(c => c.audio && c.audio.deviceId ? c.audio.deviceId.exact : null), note: $('listenNote').textContent }));
    await mp.click('#listenBtn');
    await mp.close();
    out.steps.push('mic');
  } catch (e) {
    out.errors.push('test: ' + (e && e.stack || e));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
