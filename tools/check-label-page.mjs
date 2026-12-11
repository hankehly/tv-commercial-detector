// Checks the labeling page in headless Chrome, by hand: it isn't part of the test suite.
//
//   uv run tv-commercial-detector label-page
//   node tools/check-label-page.mjs <data folder>/label-page/label.html <work folder>
//
// It needs Google Chrome and the six pilot recordings (it goes to known scene changes in
// 2026-11-01_17-01-22.mp4). The work folder gets Chrome's throwaway profile, with the page's
// downloads inside it, and screenshots, so the check never touches work saved in your own browser.
// Each run deletes the profile folder and nothing else.
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync, existsSync, readFileSync, rmSync } from 'node:fs';
import { join, resolve } from 'node:path';

if (process.argv.length < 4) throw new Error('usage: node tools/check-label-page.mjs <label.html> <work folder>');
const page = resolve(process.argv[2]);
const work = resolve(process.argv[3]);
rmSync(join(work, 'profile'), { recursive: true, force: true });
// Inside the profile, so a run starts with no downloads left from the last without deleting anything else.
const downloads = join(work, 'profile', 'downloads');
mkdirSync(downloads, { recursive: true });
const PORT = 9337;
const chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', [
  '--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${join(work, 'profile')}`,
  '--autoplay-policy=no-user-gesture-required', '--window-size=1440,900', '--no-first-run', 'about:blank',
], { stdio: 'ignore' });

const sleep = ms => new Promise(r => setTimeout(r, ms));
let failures = 0;
const check = (name, ok, detail = '') => { if (!ok) failures++; console.log((ok ? 'ok   ' : 'FAIL ') + name + (detail !== '' ? '  → ' + detail : '')); };

try {
  let target;
  for (let i = 0; i < 50 && !target; i++) {
    await sleep(200);
    try { target = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find(t => t.type === 'page'); } catch { /* not up yet */ }
  }
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise(r => ws.addEventListener('open', r));
  let nextId = 1;
  const waiting = new Map();
  const problems = [];
  ws.addEventListener('message', ev => {
    const msg = JSON.parse(ev.data);
    if (msg.id && waiting.has(msg.id)) { waiting.get(msg.id)(msg); waiting.delete(msg.id); }
    if (msg.method === 'Runtime.exceptionThrown') problems.push('exception: ' + (msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text));
    if (msg.method === 'Runtime.consoleAPICalled' && ['error', 'warning'].includes(msg.params.type)) problems.push('console ' + msg.params.type + ': ' + msg.params.args.map(a => a.value ?? a.description).join(' '));
    if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') problems.push('log: ' + msg.params.entry.text + ' ' + (msg.params.entry.url || ''));
    if (msg.method === 'Page.javascriptDialogOpening') send('Page.handleJavaScriptDialog', { accept: true });
  });
  const send = (method, params = {}) => new Promise(resolve => { const id = nextId++; waiting.set(id, resolve); ws.send(JSON.stringify({ id, method, params })); });
  const evaluate = async expression => {
    const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description || r.result.exceptionDetails.text);
    return r.result.result.value;
  };
  const shot = async name => writeFileSync(join(work, name), Buffer.from((await send('Page.captureScreenshot', { format: 'png' })).result.data, 'base64'));
  const key = async (k, code, extra = {}) => {
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: k, code, text: k.length === 1 ? k : undefined, ...extra });
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: k, code, ...extra });
  };
  // Go to a picture and wait until Chrome has put it on screen; report the time Chrome gives that picture.
  const goto = n => evaluate(`new Promise(resolve => {
    const v = document.getElementById('video');
    let done = false;
    v.requestVideoFrameCallback((now, meta) => { done = true; resolve(meta.mediaTime); });
    labelPage.seekFrame(${n});
    setTimeout(() => { if (!done) resolve(null); }, 8000);
  })`);

  await send('Runtime.enable'); await send('Log.enable'); await send('Page.enable');
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: downloads });
  await send('Page.navigate', { url: 'file://' + page });
  for (let i = 0; i < 100 && !(await evaluate(`!!window.labelPage && document.getElementById('video').readyState >= 1`).catch(() => false)); i++) await sleep(100);

  check('opens on the shortest recording', await evaluate(`labelPage.rec().file`) === '2026-11-01_17-01-22.mp4');
  // This recording has a label file, so its channel is already filled in. Without one, the download has to wait for it.
  check('a labeled recording opens with its channel', (await evaluate(`document.getElementById('channel').value`)) === 'NTV', await evaluate(`document.getElementById('channel').value`));
  await evaluate(`(() => { const c = document.getElementById('channel'); c.value = ''; c.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  check('download waits for a channel', await evaluate(`document.getElementById('btn-download').disabled`), await evaluate(`document.getElementById('problems').textContent`));
  await evaluate(`(() => { const c = document.getElementById('channel'); c.value = 'NTV'; c.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  check('logo files are suggested as channels', (await evaluate(`[...document.querySelectorAll('#channels option')].map(o => o.value).join(',')`)) === 'Fuji TV,NTV,TBS,TV Asahi,TV Tokyo');
  check('video length matches the list of recordings', Math.abs(await evaluate(`document.getElementById('video').duration`) - 5342.37) < 0.05, await evaluate(`document.getElementById('video').duration`));

  // Pictures land where ffmpeg puts them: picture n is shown at n / frame rate.
  const FPS = 30000 / 1001;
  for (const n of [33337, 33338, 38284, 150605, 0, 160110]) {
    const t = await goto(n);
    check(`picture ${n} shows at ${(n / FPS).toFixed(3)} s`, t != null && Math.abs(t - n / FPS) < 0.002, t);
    if (n === 33337 || n === 33338) { await sleep(150); await shot(`chrome-${n}.png`); }
  }

  // Mark a commercial break from join_logo_scp's known cut points on this recording, which matched ffmpeg's scene changes.
  await goto(33338); await key('s', 'KeyS');
  check('S starts a commercial break with no end', (await evaluate(`labelPage.findProblems().length`)) === 1);
  await goto(38284); await key('e', 'KeyE');
  let toml = await evaluate(`labelPage.toml()`);
  check('S and E write 00:18:32.4 to 00:21:17.4', toml.includes('{ start = "00:18:32.4", end = "00:21:17.4" }'), toml.split('\n')[3]);
  await goto(38290); await key('e', 'KeyE');
  check('E again nearby moves the end', (await evaluate(`labelPage.toml()`)).includes('end = "00:21:17.6"'));
  await key('z', 'KeyZ', { modifiers: 4 });
  check('⌘Z undoes it', (await evaluate(`labelPage.toml()`)).includes('end = "00:21:17.4"'));
  await goto(60000); await key('e', 'KeyE');
  check('E in the program far after a commercial break moves its end there', (await evaluate(`JSON.stringify(labelPage.state().recs[labelPage.rec().file].breaks.map(b => [b.start, b.end]))`)) === '[[33338,60000]]', await evaluate(`document.getElementById('say').textContent`));
  await key('z', 'KeyZ', { modifiers: 4 });
  await goto(1000); await key('e', 'KeyE');
  check('E with no commercial break before it changes nothing', (await evaluate(`JSON.stringify(labelPage.state().recs[labelPage.rec().file].breaks.map(b => [b.start, b.end]))`)) === '[[33338,38284]]', await evaluate(`document.getElementById('say').textContent`));
  await goto(35000); await key('e', 'KeyE');
  check('E inside a commercial break far from its end is refused', (await evaluate(`JSON.stringify(labelPage.state().recs[labelPage.rec().file].breaks.map(b => [b.start, b.end]))`)) === '[[33338,38284]]' && (await evaluate(`document.getElementById('say').textContent`)).endsWith('use End here on its row.'), await evaluate(`document.getElementById('say').textContent`));
  await goto(36000); await key('s', 'KeyS');
  check('S inside a commercial break is refused', (await evaluate(`labelPage.state().recs[labelPage.rec().file].breaks.length`)) === 1, await evaluate(`document.getElementById('say').textContent`));

  // Station material inside that commercial break: Shift S and Shift E, with marks of their own.
  const SHIFT = { modifiers: 8 };
  const station = () => evaluate(`JSON.stringify(labelPage.state().recs[labelPage.rec().file].station.map(b => [b.start, b.end]))`);
  const breaks = () => evaluate(`JSON.stringify(labelPage.state().recs[labelPage.rec().file].breaks.map(b => [b.start, b.end]))`);
  const said = () => evaluate(`document.getElementById('say').textContent`);
  const problemText = () => evaluate(`labelPage.findProblems().map(p => p.text).join(' | ')`);
  const row = (n, button) => evaluate(`document.querySelectorAll('#breaks tr[data-id]')[${n}].querySelector('.acts button:nth-child(${button})').click()`);
  await goto(60000); await key('S', 'KeyS', SHIFT);
  check('Shift S outside a commercial break is refused', (await station()) === '[]' && (await said()).startsWith('Station material is part of a commercial break.'), await said());
  await goto(34000); await key('S', 'KeyS', SHIFT);
  check('Shift S starts station material with no end', (await station()) === '[[34000,null]]' && (await problemText()) === 'Station material 1 (starts 00:18:54.5) has no end yet.', await problemText());
  check('download waits for its end', await evaluate(`document.getElementById('btn-download').disabled`));
  await goto(34400); await key('E', 'KeyE', SHIFT);
  toml = await evaluate(`labelPage.toml()`);
  check('Shift S and Shift E write 00:18:54.5 to 00:19:07.8', toml.endsWith('commercial_breaks = [\n  { start = "00:18:32.4", end = "00:21:17.4" },\n]\nstation_material = [\n  { start = "00:18:54.5", end = "00:19:07.8" },\n]\n') && (await problemText()) === '', toml);
  await goto(34030); await key('S', 'KeyS', SHIFT);
  check('Shift S again nearby moves the station material start only', (await station()) === '[[34030,34400]]' && (await breaks()) === '[[33338,38284]]', await said());
  await key('z', 'KeyZ', { modifiers: 4 });
  check('⌘Z undoes it', (await station()) === '[[34000,34400]]');
  await key('s', 'KeyS');
  check('S near a station material start leaves it alone', (await station()) === '[[34000,34400]]' && (await breaks()) === '[[33338,38284]]', await said());
  await goto(34410); await key('Process', 'KeyE', SHIFT);
  check('Shift E works with Japanese input on', (await station()) === '[[34000,34410]]', await said());
  await key('z', 'KeyZ', { modifiers: 4 });
  await goto(34100); await sleep(300);
  const marked = await evaluate(`(() => {
    const rows = [...document.querySelectorAll('#breaks tr[data-id]')];
    return { here: document.getElementById('here').textContent, pill: document.getElementById('here').className, rows: rows.map(tr => tr.className.trim() + ':' + tr.firstChild.textContent).join(','),
      at: rows.filter(tr => tr.classList.contains('at')).length, bar: document.querySelectorAll('#tl-breaks .tl-station').length, tinted: document.querySelectorAll('#strip .th.in-station').length };
  })()`);
  check('says when the video is in station material', marked.here === 'Commercial break 1, station material' && marked.pill === 'here sm' && marked.at === 2, JSON.stringify(marked));
  check('station material has a row, a stretch on the bar and a tinted picture', marked.rows === 'at:1,sm at:↳ 1' && marked.bar === 1 && marked.tinted === 1, JSON.stringify(marked));
  await goto(34400); await key('S', 'KeyS', SHIFT);
  check('station material that touches is a problem', (await problemText()) === 'Station material 2 (starts 00:19:07.8) has no end yet. | Station material 1 and 2 overlap or touch at 00:19:07.8. Touching ones are one stretch: join them.', await problemText());
  await key('z', 'KeyZ', { modifiers: 4 });
  await goto(34001); await row(1, 2);
  check('station material that ends at its start is a problem', (await problemText()) === 'Station material 1 ends at or before its start (00:18:54.5 to 00:18:54.5).', await problemText());
  await key('z', 'KeyZ', { modifiers: 4 });
  await goto(34200); await row(0, 2);
  check('station material outside its commercial break is a problem', (await problemText()) === "Station material 1 (00:18:54.5 to 00:19:07.8) isn't inside a commercial break. Station material is part of a commercial break: mark the commercial break around it." && (await evaluate(`document.getElementById('btn-download').disabled`)), await problemText());
  await key('z', 'KeyZ', { modifiers: 4 });
  await row(0, 4);
  check('deleting a commercial break deletes its station material', (await breaks()) === '[]' && (await station()) === '[]', await said());
  await key('z', 'KeyZ', { modifiers: 4 });
  check('⌘Z brings both back', (await evaluate(`labelPage.toml()`)) === toml && (await problemText()) === '', await problemText());
  await goto(34200); await key('E', 'KeyE', SHIFT);
  await goto(34250); await key('S', 'KeyS', SHIFT);
  check('Shift S just after a short stretch starts another', (await station()) === '[[34000,34200],[34250,null]]', await said());
  await key('z', 'KeyZ', { modifiers: 4 }); await key('z', 'KeyZ', { modifiers: 4 });
  // Pictures 33338 and 33339 are both 00:18:32.4 in the label file, so station material from 33338
  // is inside a commercial break from 33339, and goes with it.
  await goto(33339); await key('s', 'KeyS');
  await evaluate(`labelPage.state().recs[labelPage.rec().file].station[0].start = 33338`);
  check('station material a picture early but at the same tenth is inside', (await breaks()) === '[[33339,38284]]' && (await problemText()) === '', await problemText());
  await row(0, 4);
  check('deleting that commercial break deletes the station material too', (await breaks()) === '[]' && (await station()) === '[]', await said());
  await key('z', 'KeyZ', { modifiers: 4 }); await key('z', 'KeyZ', { modifiers: 4 });
  check('⌘Z brings back the commercial break and its station material as they were', (await evaluate(`labelPage.toml()`)) === toml, await evaluate(`labelPage.toml()`));

  // Starting a commercial break earlier, from further than 10 s: S on the new first picture, then E inside it joins the two.
  await goto(32000); await key('s', 'KeyS');
  check('S before a commercial break says E inside it joins them', (await breaks()) === '[[33338,38284],[32000,null]]' && (await said()).endsWith('or press E anywhere in commercial break 2 to join them.'), await said());
  await goto(36000); await key('e', 'KeyE');
  check('E inside the next commercial break joins them, keeping its end and station material', (await breaks()) === '[[32000,38284]]' && (await station()) === '[[34000,34400]]' && (await problemText()) === '' && (await said()).endsWith('joined with what was commercial break 2.'), await said());
  await key('z', 'KeyZ', { modifiers: 4 });
  await goto(33338); await key('e', 'KeyE');
  check('E on the next commercial break\'s first picture joins them too', (await breaks()) === '[[32000,38284]]', await said());
  await key('z', 'KeyZ', { modifiers: 4 });
  await goto(40000); await key('e', 'KeyE');
  check('E past the next commercial break takes it in and ends there', (await breaks()) === '[[32000,40000]]' && (await problemText()) === '', await said());
  await key('z', 'KeyZ', { modifiers: 4 }); await key('z', 'KeyZ', { modifiers: 4 });
  check('⌘Z twice leaves it as it was', (await evaluate(`labelPage.toml()`)) === toml, await evaluate(`labelPage.toml()`));

  // Station material: its end moves from further than 10 s only inside its own commercial break.
  await goto(37000); await key('E', 'KeyE', SHIFT);
  check('Shift E further on in the same commercial break moves the station material end', (await station()) === '[[34000,37000]]' && (await problemText()) === '', await said());
  await key('z', 'KeyZ', { modifiers: 4 });
  await goto(60000); await key('E', 'KeyE', SHIFT);
  check('Shift E in the program after it changes nothing', (await station()) === '[[34000,34400]]', await said());

  await goto(150605); await key('s', 'KeyS');
  await goto(100000); await key('s', 'KeyS');
  check('a second S far away is refused while one has no end', (await evaluate(`labelPage.state().recs[labelPage.rec().file].breaks.length`)) === 2, await evaluate(`document.getElementById('say').textContent`));
  await evaluate(`document.getElementById('btn-to-end').click()`);
  toml = await evaluate(`labelPage.toml()`);
  check('"runs to the end" ends at 01:29:02.4', toml.includes('{ start = "01:23:45.2", end = "01:29:02.4" }'), toml.split('\n')[4]);
  check('no problems reported', (await evaluate(`labelPage.findProblems().length`)) === 0);
  check('download is enabled', !(await evaluate(`document.getElementById('btn-download').disabled`)));

  // Keys
  await goto(1000);
  await key('.', 'Period'); await sleep(300);
  check('. steps one picture forward', (await evaluate(`labelPage.curFrame()`)) === 1001);
  await key(',', 'Comma'); await key(',', 'Comma'); await sleep(300);
  check(', , steps two back', (await evaluate(`labelPage.curFrame()`)) === 999);
  await key('ArrowRight', 'ArrowRight'); await sleep(300);
  check('→ moves one second', (await evaluate(`labelPage.curFrame()`)) === 1029);
  await key('ArrowLeft', 'ArrowLeft', { modifiers: 8 }); await sleep(300);
  check('Shift ← moves ten seconds back', (await evaluate(`labelPage.curFrame()`)) === 729);
  await key('Process', 'KeyS'); await sleep(100);
  await key('z', 'KeyZ', { modifiers: 4 });
  check('S works with Japanese input on', (await evaluate(`document.getElementById('say').textContent`)) === 'Undone.');
  await key(' ', 'Space'); await sleep(1500);
  const playing = await evaluate(`(() => { const v = document.getElementById('video'); return { paused: v.paused, t: v.currentTime }; })()`);
  check('Space plays', !playing.paused && playing.t > 729 / FPS + 0.5, JSON.stringify(playing));
  await key(' ', 'Space'); await sleep(600);
  const paused = await evaluate(`(() => { const v = document.getElementById('video'); return { paused: v.paused, part: (v.currentTime * 30000 / 1001) % 1 }; })()`);
  check('Space pauses on a whole picture', paused.paused && Math.abs(paused.part - 0.5) < 0.01, JSON.stringify(paused));
  await key(']', 'BracketRight');
  check('] speeds up to 2×', (await evaluate(`document.getElementById('video').playbackRate`)) === 2);
  await key('[', 'BracketLeft');

  // Transitions: ↑ and ↓ stop on them, and the picture before shows beside the video.
  const found = await evaluate(`({ t: labelPage.rec().transitions, c: labelPage.rec().changes })`);
  check('both ends of the first commercial break are transitions', found.t.includes(33338) && found.t.includes(38284), `${found.t.length} transitions`);
  check('every transition is a picture change', found.t.every(n => found.c.includes(n)), `${found.c.length} picture changes`);
  const beside = () => evaluate(`({ off: document.getElementById('before-box').classList.contains('off'), t: document.getElementById('before').currentTime,
    change: document.getElementById('change').hidden ? '' : document.getElementById('change').textContent, into: document.getElementById('into').hidden ? '' : document.getElementById('into').textContent,
    said: document.getElementById('say').textContent })`);
  await goto(33345);
  await key('ArrowUp', 'ArrowUp'); await sleep(700);
  check('↑ stops on the transition before', (await evaluate(`labelPage.curFrame()`)) === 33338, await evaluate(`labelPage.curFrame()`));
  let side = await beside();
  check('the picture before shows beside it', !side.off && Math.abs(side.t - 33337.5 / FPS) < 0.002, JSON.stringify(side));
  check('says it is a transition at the start of the commercial break', side.change.startsWith('Transition') && side.into === '0.0 s into it', JSON.stringify(side));
  await shot('transition.png');
  await key('ArrowDown', 'ArrowDown'); await sleep(700);
  const nextTransition = found.t[found.t.indexOf(33338) + 1];
  check('↓ stops on the transition after', (await evaluate(`labelPage.curFrame()`)) === nextTransition, await evaluate(`labelPage.curFrame()`));
  await goto(33338);
  await key('ArrowDown', 'ArrowDown', { modifiers: 8 }); await sleep(700);
  const nextChange = found.c[found.c.indexOf(33338) + 1];
  side = await beside();
  check('Shift ↓ stops on the next picture change', (await evaluate(`labelPage.curFrame()`)) === nextChange && nextChange <= nextTransition, await evaluate(`labelPage.curFrame()`));
  check('says how far into the commercial break it is', side.into === ((nextChange - 33338) / FPS).toFixed(1) + ' s into it', JSON.stringify(side));
  await goto(nextChange + 1); await sleep(300);
  side = await beside();
  check('a picture that is no picture change says nothing', side.change === '' && !found.c.includes(nextChange + 1), JSON.stringify(side));
  await key(' ', 'Space'); await sleep(1000);
  side = await beside();
  check('the picture before is hidden while the video plays', side.off && side.change === '', JSON.stringify(side));
  await key('ArrowUp', 'ArrowUp'); await sleep(700);
  const stoppedOn = await evaluate(`labelPage.curFrame()`);
  check('↑ while playing stops on a transition', (await evaluate(`document.getElementById('video').paused`)) && found.t.includes(stoppedOn), stoppedOn);
  await goto(0);
  await key('ArrowUp', 'ArrowUp'); await sleep(300);
  side = await beside();
  check('↑ on the first picture says there is none before', side.said === 'No transition before this picture.' && side.off, JSON.stringify(side));

  // "Check" plays around both ends and stops.
  await evaluate(`document.querySelector('#breaks tr[data-id] .acts button:nth-child(3)').click()`);
  await sleep(1200);
  const mid = await evaluate(`document.getElementById('video').currentTime`);
  check('Check plays from 3 s before the start', mid > 33338 / FPS - 3 && mid < 33338 / FPS + 2, mid);
  for (let i = 0; i < 150 && !(await evaluate(`document.getElementById('video').paused`)); i++) await sleep(100);
  const after = await evaluate(`labelPage.curFrame()`);
  check('Check stops 2 s after the end', Math.abs(after - (38284 + 2 * FPS)) < 12, after);

  // The pictures and the layout
  await goto(33338); await sleep(1200);
  const strip = await evaluate(`(() => {
    const all = [...document.querySelectorAll('#strip .th')];
    const vis = all.filter(el => { const r = el.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; });
    return { all: all.length, tinted: document.querySelectorAll('#strip .th.in-break').length, visible: vis.length,
      loaded: vis.filter(el => el.firstChild.naturalWidth > 0).length, nowVisible: vis.some(el => el.classList.contains('now')),
      here: document.getElementById('here').textContent, rowAt: !!document.querySelector('#breaks tr.at'),
      scrolls: document.documentElement.scrollHeight <= innerHeight + 1 };
  })()`);
  check('535 pictures, one per 10 s', strip.all === 535, strip.all);
  check('pictures inside commercial breaks are tinted', strip.tinted === 16 + 32, strip.tinted);
  check('visible pictures have loaded', strip.visible > 0 && strip.loaded === strip.visible, `${strip.loaded} of ${strip.visible}`);
  check('the strip follows the video', strip.nowVisible);
  check('says where the video is', strip.here === 'Commercial break 1' && strip.rowAt, strip.here);
  check('the page itself does not scroll', strip.scrolls);
  await shot('page.png');

  // Details, summary, download
  await evaluate(`(() => { document.querySelector('input[name=logo][value=Yes]').click(); const n = document.getElementById('notes'); n.value = 'Logo is gone for every commercial.'; n.dispatchEvent(new Event('input', { bubbles: true })); document.getElementById('finished').click(); })()`);
  const summary = await evaluate(`labelPage.summaryText()`);
  check('summary has the logo answer and the note', summary.includes('| Yes |') && summary.includes('Logo is gone for every commercial.') && summary.includes('1 finished recording'), '\n' + summary);
  check('summary has the station material', summary.includes('| 2 (8.0 min, 0.2 min of it station material) |'));
  await evaluate(`document.getElementById('btn-download').click()`);
  const file = join(downloads, '2026-11-01_17-01-22.toml');
  for (let i = 0; i < 50 && !existsSync(file); i++) await sleep(100);
  check('the label file downloads', existsSync(file) && readFileSync(file, 'utf8') === toml);

  // Saved between visits, and a label file loads back to the same thing.
  // Work saved for a recording that isn't on the page this time must not be thrown away.
  await evaluate(`labelPage.state().recs['unplugged.mp4'] = { channel: 'TBS', breaks: [{ id: 1, start: 300, end: 900 }], nextId: 2, logo: 'Yes', notes: 'kept', spentMs: 60000, finished: true, pos: 0 }`);
  // Work saved before the page knew about station material has no list of it.
  await evaluate(`labelPage.state().recs['2026-11-01_13-59-38.mp4'] = { channel: 'Fuji TV', breaks: [{ id: 1, start: 300, end: 900 }], nextId: 2, logo: '', notes: '', spentMs: 0, finished: false, pos: 0 }`);
  await send('Page.reload'); await sleep(300);
  for (let i = 0; i < 100 && !(await evaluate(`!!window.labelPage && document.getElementById('video').readyState >= 1`).catch(() => false)); i++) await sleep(100);
  check('work survives a reload', (await evaluate(`labelPage.toml()`)) === toml);
  const kept = await evaluate(`JSON.stringify((JSON.parse(localStorage.getItem('tvcd-label-pilot-v1')).recs || {})['unplugged.mp4'] || null)`);
  check('work saved for a recording missing from the page is kept', kept === JSON.stringify({ channel: 'TBS', breaks: [{ id: 1, start: 300, end: 900 }], nextId: 2, logo: 'Yes', notes: 'kept', spentMs: 60000, finished: true, pos: 0 }), kept);
  check('a recording missing from the page is not shown', (await evaluate(`document.querySelectorAll('#recs .rec').length`)) === 6);
  const old = await evaluate(`JSON.stringify(labelPage.state().recs['2026-11-01_13-59-38.mp4'])`);
  check('work saved without station material opens with none', old === JSON.stringify({ channel: 'Fuji TV', breaks: [{ id: 1, start: 300, end: 900 }], station: [], nextId: 2, logo: '', notes: '', spentMs: 0, finished: false, pos: 0 }), old);
  await sleep(500);
  check('the place in the video survives a reload', (await evaluate(`labelPage.curFrame()`)) === 33338, await evaluate(`labelPage.curFrame()`));
  await evaluate(`labelPage.importToml(${JSON.stringify(toml)})`);
  check('loading a label file gives the same file back', (await evaluate(`labelPage.toml()`)) === toml);
  await evaluate(`labelPage.importToml('recording = "a24b31a34ad5c13200e232abee93f71390f1b71d468464719e85f26221ed91fd"\\nchannel = "TBS"\\ncommercial_breaks = [\\n  { start = "00:12:03.2", end = "00:15:03" },\\n]\\n')`);
  await sleep(1500);
  check('a label file for another recording opens that recording', (await evaluate(`labelPage.rec().file`)) === '2026-11-01_10-56-55.mp4' && (await evaluate(`labelPage.toml()`)).includes('{ start = "00:12:03.2", end = "00:15:03.0" }'));
  const tbs = 'recording = "a24b31a34ad5c13200e232abee93f71390f1b71d468464719e85f26221ed91fd"\nchannel = "TBS"\n';
  const load = async text => { await evaluate(`labelPage.importToml(${JSON.stringify(text)})`); return { toml: await evaluate(`labelPage.toml()`), said: await evaluate(`document.getElementById('say').textContent`) }; };
  let loaded = await load(tbs + 'commercial_breaks = [\n  # { start = "00:01:00", end = "00:02:00" },\n  { end = "00:20:00", start = "00:18:00.5" }, # swapped order\n]\n');
  check('a label file with comments and end before start loads as written', loaded.toml.includes('commercial_breaks = [\n  { start = "00:18:00.5", end = "00:20:00.0" },\n]'), loaded.said);
  check('a label file with no station material writes an empty list', loaded.toml.endsWith(']\nstation_material = []\n'), loaded.toml);
  const before = loaded.toml;
  for (const [what, text] of [
    ['an array of tables', tbs + '[[commercial_breaks]]\nstart = "00:01:00"\nend = "00:02:00"\n'],
    ['an unknown field', tbs + 'commercial_break = []\n'],
    ['a time that can\'t be read', tbs + 'commercial_breaks = [{ start = "12:03", end = "00:15:00" }]\n'],
    ['a break with no end', tbs + 'commercial_breaks = [{ start = "00:12:03" }]\n'],
    ['an end past the end of the recording', tbs + 'commercial_breaks = [{ start = "03:00:00", end = "03:01:27.8" }]\n'],
    ['a start past the end of the recording', tbs + 'commercial_breaks = [{ start = "03:02:00", end = "03:01:27.7" }]\n'],
    ['no channel', tbs.split('\n')[0] + '\ncommercial_breaks = []\n'],
    ['station material with an unknown field', tbs + 'station_material = [{ start = "00:01:00", end = "00:01:10", kind = "promo" }]\n'],
    ['station material with a time that can\'t be read', tbs + 'station_material = [{ start = "00:01:00", end = "1:10" }]\n'],
    ['station material with no end', tbs + 'station_material = [{ start = "00:01:00" }]\n'],
    ['station material past the end of the recording', tbs + 'commercial_breaks = [{ start = "03:00:00", end = "03:01:27.7" }]\nstation_material = [{ start = "03:01:00", end = "03:01:27.8" }]\n'],
    ['another recording\'s fingerprint', 'recording = "' + 'f'.repeat(64) + '"\nchannel = "TBS"\n'],
  ]) {
    loaded = await load(text);
    check(`a label file with ${what} changes nothing`, loaded.toml === before && loaded.said.endsWith('Nothing was changed.'), loaded.said);
  }
  loaded = await load(tbs + 'commercial_breaks = [{ start = "03:00:00", end = "03:01:27.7" }]\n');
  check('a label file ending exactly at the end of the recording loads as written', loaded.toml.includes('{ start = "03:00:00.0", end = "03:01:27.7" }') && (await evaluate(`labelPage.findProblems().length`)) === 0, loaded.said);
  loaded = await load(tbs + 'station_material = [{ end = "00:12:13.2", start = "00:12:03.2" }]\ncommercial_breaks = [{ start = "00:12:03.2", end = "00:15:03" }, { start = "00:20:00", end = "00:20:05" }]\n');
  check('a label file with station material loads as written', loaded.toml.endsWith('station_material = [\n  { start = "00:12:03.2", end = "00:12:13.2" },\n]\n') && loaded.said === 'Loaded 2 commercial breaks and 1 stretch of station material for 2026-11-01_10-56-55.mp4.' && (await evaluate(`labelPage.findProblems().length`)) === 0, loaded.said + ' ' + loaded.toml);
  loaded = await load(tbs + 'commercial_breaks = [{ start = "00:20:00", end = "00:20:05" }]\nstation_material = [{ start = "00:20:00", end = "00:20:05" }, { start = "00:30:00", end = "00:30:05" }]\n');
  check('station material may fill a commercial break, but not sit outside one', (await evaluate(`labelPage.findProblems().map(p => p.text).join(' | ')`)) === "Station material 2 (00:30:00.0 to 00:30:05.0) isn't inside a commercial break. Station material is part of a commercial break: mark the commercial break around it.", await evaluate(`labelPage.findProblems().map(p => p.text).join(' | ')`));
  loaded = await load(tbs + 'commercial_breaks = [{ start = "03:00:00", end = "03:01:27.7" }]\nstation_material = [{ start = "03:01:00", end = "03:01:27.7" }]\n');
  check('station material ending exactly at the end of the recording loads as written', loaded.toml.endsWith('station_material = [\n  { start = "03:01:00.0", end = "03:01:27.7" },\n]\n') && (await evaluate(`labelPage.findProblems().length`)) === 0, loaded.said);
  // Restoring a backup: Undo must not bring back what was marked before it.
  const backup = await evaluate(`JSON.stringify({ store: 'tvcd-label-pilot-v1', saved: 'the check', state: labelPage.state() })`);
  const restored = await evaluate(`labelPage.toml()`);
  await goto(200000); await key('s', 'KeyS');
  check('there is something to undo before restoring', !(await evaluate(`document.getElementById('btn-undo').disabled`)) && (await evaluate(`labelPage.toml()`)) === restored && (await evaluate(`labelPage.findProblems().length`)) === 1);
  await evaluate(`labelPage.restoreBackup(${JSON.stringify(backup)})`);
  await sleep(1500);
  check('restoring a backup brings its commercial breaks back', (await evaluate(`labelPage.toml()`)) === restored && (await evaluate(`labelPage.findProblems().length`)) === 0, await evaluate(`document.getElementById('say').textContent`));
  check('nothing is left to undo after restoring', await evaluate(`document.getElementById('btn-undo').disabled`));
  await key('z', 'KeyZ', { modifiers: 4 });
  check('⌘Z after restoring changes nothing', (await evaluate(`labelPage.toml()`)) === restored && (await evaluate(`labelPage.findProblems().length`)) === 0);
  check('the 3 h recording opens', Math.abs(await evaluate(`document.getElementById('video').duration`) - 10887.676) < 0.05);
  const far = await goto(300000);
  check('picture 300000 of the 3 h recording shows at the right time', far != null && Math.abs(far - 300000 / FPS) < 0.002, far);
  await sleep(800);
  await shot('page-tbs.png');

  check('no errors in the page', problems.length === 0, problems.join(' | '));
  ws.close();
} finally {
  chrome.kill();
}
console.log(failures ? `${failures} FAILED` : 'all passed');
process.exit(failures ? 1 : 0);
