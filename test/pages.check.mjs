// Tests admin, TV and phone together in headless Chrome, against a copy of the app on port 8798, so a running
// OpenSing isn't touched. Run: npm run pages. Windows only for now (Chrome's path and taskkill).
// It needs the song library saved in helper/work/state-before-admin-2026-11-30 (not in git: it holds songs).
// Screenshots go to helper/.tmp/pages-shots.
import assert from 'node:assert/strict';
import { spawn, execFileSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { readFileSync, readdirSync, writeFileSync, rmSync, cpSync, mkdirSync } from 'node:fs';
import { createServer } from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const MAIN = path.resolve(fileURLToPath(import.meta.url), '../..');
const tmp = path.join(MAIN, 'helper/.tmp');
const root = path.join(tmp, 'pages-app'), shots = path.join(tmp, 'pages-shots');
rmSync(root, { recursive: true, force: true });
for (const f of ['src', 'public', 'migrations', 'wrangler.jsonc', 'package.json']) cpSync(path.join(MAIN, f), path.join(root, f), { recursive: true });
writeFileSync(path.join(root, '.dev.vars'), `HOST_KEY=${randomBytes(16).toString('hex')}
`);
process.chdir(root);
mkdirSync(shots, { recursive: true });
const stateDir = path.join(tmp, 'pages-state'), profile = path.join(tmp, 'pages-chrome');
const BASE = 'http://127.0.0.1:8798';
const KEY = readFileSync('.dev.vars', 'utf8').match(/^HOST_KEY=(.+)$/m)[1].trim();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const kill = (p) => {
  if (process.platform !== 'win32') return p.kill();
  try { execFileSync('taskkill', ['/PID', String(p.pid), '/T', '/F'], { stdio: 'ignore' }); } catch { /* gone */ }
};
for (const d of [stateDir, profile]) rmSync(d, { recursive: true, force: true });
cpSync(path.join(MAIN, 'helper/work/state-before-admin-2026-11-30'), stateDir, { recursive: true });

const dev = spawn(process.execPath, [path.join(MAIN, 'node_modules/wrangler/bin/wrangler.js'), 'dev', '--var', 'BREAK_SECONDS:20', '--ip', '127.0.0.1', '--port', '8798', '--inspector-port', '9240', '--persist-to', stateDir], { stdio: 'ignore' });
const chrome = spawn(process.platform === 'darwin' ? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' : 'C:/Program Files/Google/Chrome/Application/chrome.exe', ['--headless=new', '--mute-audio', '--remote-debugging-port=9333', `--user-data-dir=${profile}`, '--no-first-run', '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows', 'about:blank'], { stdio: 'ignore' });

const problems = [];
async function page(url, width, height, mobile = false) {
  const t = await (await fetch(`http://127.0.0.1:9333/json/new?${encodeURIComponent('about:blank')}`, { method: 'PUT' })).json();
  return attach(t.webSocketDebuggerUrl, url, width, height, mobile);
}
async function attach(wsUrl, url, width, height, mobile) {
  const ws = new WebSocket(wsUrl);
  await new Promise((r) => { ws.onopen = r; });
  let id = 0;
  const waiting = {};
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.id) { waiting[m.id]?.(m); delete waiting[m.id]; }
    if (m.method === 'Runtime.exceptionThrown') problems.push(`${url}: ${m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text}`);
    if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') problems.push(`${url}: ${m.params.args.map((a) => a.value).join(' ')}`);
  };
  const cdp = (method, params = {}) => new Promise((r) => { waiting[++id] = r; ws.send(JSON.stringify({ id, method, params })); });
  await cdp('Runtime.enable');
  await cdp('Page.enable');
  await cdp('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile });
  if (url) await cdp('Page.navigate', { url });
  const p = {
    cdp,
    async js(expression) {
      const r = await cdp('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
      if (r.result.exceptionDetails) throw new Error(`${expression}: ${r.result.exceptionDetails.exception?.description}`);
      return r.result.result.value;
    },
    async until(expression, ms = 10000) {
      for (let i = 0; i < ms / 100; i++) {
        try { if (await p.js(expression)) return; } catch { /* loading */ }
        await sleep(100);
      }
      throw new Error(`timed out: ${expression}`);
    },
    async click(find) { // a real click, which counts as a user action
      const b = await p.js(`(() => { const e = ${find}; e.scrollIntoView({ block: 'center' }); const r = e.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`);
      for (const type of ['mousePressed', 'mouseReleased']) await cdp('Input.dispatchMouseEvent', { type, ...b, button: 'left', clickCount: 1 });
    },
    async type(sel, text) {
      await cdp('Page.bringToFront');
      const before = await p.js(`document.querySelector('${sel}').focus(); document.querySelector('${sel}').value`);
      await cdp('Input.insertText', { text });
      // Headless Chrome on a Mac sometimes drops typing for a page that isn't focused: then put the text in directly.
      if (await p.js(`document.querySelector('${sel}').value`) === before) {
        await p.js(`(() => { const e = document.querySelector('${sel}'); e.value += ${JSON.stringify(text)}; e.dispatchEvent(new Event('input', { bubbles: true })); })()`);
      }
    },
    async shot(name) {
      await cdp('Page.bringToFront');
      const r = await cdp('Page.captureScreenshot', { format: 'png' });
      writeFileSync(path.join(shots, `${name}.png`), Buffer.from(r.result.data, 'base64'));
    },
    text: (idName) => p.js(`document.getElementById('${idName}').textContent`),
    overflow: () => p.js(`document.documentElement.scrollWidth - document.documentElement.clientWidth`),
  };
  return p;
}
// A frame in a page: only to look inside it and run something there.
async function attachFrame(wsUrl) {
  const ws = new WebSocket(wsUrl);
  await new Promise((r) => { ws.onopen = r; });
  let id = 0;
  const waiting = {};
  ws.onmessage = (e) => { const m = JSON.parse(e.data); waiting[m.id]?.(m); delete waiting[m.id]; };
  const js = async (expression) => {
    const r = await new Promise((ok) => { waiting[++id] = ok; ws.send(JSON.stringify({ id, method: 'Runtime.evaluate', params: { expression, returnByValue: true, awaitPromise: true } })); });
    if (r.result?.exceptionDetails) throw new Error(`${expression}: ${r.result.exceptionDetails.exception?.description}`);
    return r.result?.result?.value;
  };
  return { js, async until(expression, ms = 10000) { for (let i = 0; i < ms / 100; i++) { if (await js(expression).catch(() => false)) return; await sleep(100); } throw new Error(`timed out in the frame: ${expression}`); } };
}
const SITE_SONGS = [
  { id: 'siteSong001', title: 'Total Eclipse of the Fridge', artist: 'Bonnie Tyrant', duration: 421 },
  { id: 'siteSong002', title: 'Wannabe Asleep by Ten', artist: 'The Spice Rack', duration: 173 },
  { id: 'siteSong003', title: 'Sweet Caroline’s Lasagne', artist: 'Neil Dishwasher', duration: 203 },
  { id: 'siteSong004', title: 'Don’t Stop Me Now, I’m Microwaving', artist: 'The Queues', duration: 209 },
];
const CRATED = { id: 'bBanana0001', title: 'Ripe', artist: 'Test Artist', duration: 20, store: 'Banana crate' }; // a search's song from an add-on's store
const SITE_QR = 'https://www.youtube.com/watch?v=oHg5SJYRHA0';
const SITE_LINES = ['I opened up the fridge at three a.m.', 'and all I found was a banana', 'so sing it louder, sing it with your friends', 'we’re never going home again'];
const tab = (p, name) => p.click(`document.getElementById('tab-${name}')`);
const btn = (label) => `[...document.querySelectorAll('button')].find((b) => (b.getAttribute('aria-label') || b.textContent).startsWith(${JSON.stringify(label)}))`;

let failed = false;
try {
  for (let i = 0; ; i++) {
    try { if ((await fetch(`${BASE}/api/songs`, { headers: { Authorization: `Bearer ${KEY}` } })).ok && (await fetch('http://127.0.0.1:9333/json/version')).ok) break; } catch { /* starting */ }
    if (i > 60) throw new Error('did not start');
    await sleep(500);
  }
  const respect = (await (await fetch(`${BASE}/api/songs`, { headers: { Authorization: `Bearer ${KEY}` } })).json()).find((s) => s.title === 'Respect');
  // A stand-in helper, so nothing is really made.
  const helper = new WebSocket(`${BASE.replace('http', 'ws')}/api/party`);
  await new Promise((r) => { helper.onopen = r; });
  const helperHello = { type: 'hello', role: 'helper', key: KEY, busy: null, search: 'on',
    request: [{ name: 'extras.note', label: 'A note for the host', placeholder: 'Anything to say?', fill: true }], colours: [{ name: 'Hot pink', c: '#ff4fa3', deep: '#3a0a22', pale: '#ffe6f2' }],
    queue: [{ id: 'hello', label: 'Vote' }], browse: [{ id: 'hello', title: 'Hello' }], hostButtons: [{ id: 'hello', label: 'Star' }], effects: [{ id: 'hello', label: 'Key', version: '1.0.0', choices: ['-1', '+1', '+2'] }], songButtons: [{ id: 'hello', label: 'Peel', guests: true }], gates: ['hello'],
    host: [{ id: 'hello', title: 'Announce', note: 'Tell everyone something.', fields: [{ name: 'say', label: 'What to say' }], actions: [{ name: 'go', label: 'Announce', primary: true }] },
      ...['two', 'three', 'four'].map((id) => ({ id, title: `Card ${id}`, note: 'Another add-on’s card, to crowd the page.', fields: [{ name: 'a', label: 'A' }], actions: id === 'three' ? [{ name: 'on', label: 'On', switch: 'on' }, { name: 'off', label: 'Off', switch: 'off' }] // the switch
        : [{ name: 'on', label: 'Switch on', primary: true, ...(id === 'two' && { switch: 'on' }) }, { name: 'off', label: 'Switch off', ...(id === 'two' && { switch: 'off' }) }] }))], // two: a choice of the two
    guest: [{ id: 'vote', title: 'Cheer', note: 'Cheer for whoever is singing.', fields: [{ name: 'for', label: 'Who for', placeholder: 'A name' }], actions: [{ name: 'cheer', label: 'Cheer', primary: true }] },
      { id: 'bar', pin: 'mark-1', title: 'Bar', note: 'For whoever is behind the bar.', fields: [{ name: 'n', label: 'Order number' }], actions: [{ name: 'served', label: 'Served' }] },
      ...['two'].map((id) => ({ id, title: `More ${id}`, note: 'Another add-on’s card.', fields: [], actions: [{ name: 'go', label: 'Go', primary: true }] }))],
    addons: { hello: { title: 'Hello', version: '1.0.0', error: '', look: true, note: 'An example.', adds: ['the effect Tremolo', { code: 'adds.files', name: 'XYZ', types: '.xyz' }],
      fields: [{ name: 'greeting', label: 'Greeting' }, { name: 'mode', label: 'Mode', kind: 'choice', options: ['one', { value: 'two', label: 'Two' }] },
        { name: 'loud', label: 'Loud', kind: 'switch' }, { name: 'speed', label: 'Speed', kind: 'slider', min: 1, max: 12 }, { name: 'byhand', label: 'By hand', advanced: true },
        { name: 'music', label: 'Music', kind: 'folder' }, { name: 'words', label: 'Words', kind: 'list', placeholder: 'A word' },
        { name: 'old', label: 'Old list', kind: 'list' }], tooLong: ['old'],
      guide: 'https://example.com/guide', steps: ['First this.', 'Then that.'], actions: [{ name: 'save', label: 'Save', primary: true }, { name: 'manual', label: 'Do it by hand', advanced: true }], status: { text: 'It says: <b>Hello</b>', values: { mode: 'two', speed: 5, words: ['ripe'] } } },
      // One being built, loaded from a folder: the helper sends its own log lines and how long each part last took.
      'banana-welcome': { title: 'Banana welcome', version: '1.0.0', error: '', note: 'Its own note.', adds: [], log: ['20:01:02 Peeled <b>one</b>', '20:01:03 queue_changed failed: TypeError()'],
        took: { singer_joined: 0.002, queue_changed: 0.013 } } } };
  helper.send(JSON.stringify(helperHello));
  // Its answers, on whichever connection asked: a helper that starts again has a new one.
  const answers = (ws) => (e) => {
    const m = JSON.parse(e.data);
    // Its store, browsed: two pages, the second with a saved song.
    if (m.type === 'files' && m.browse) ws.send(JSON.stringify({ type: 'files', rid: m.rid, browse: m.browse, page: m.page, items: m.page ? [respect] : SITE_SONGS, more: !m.page }));
    else if (m.type === 'files') ws.send(JSON.stringify({ type: 'files', rid: m.rid, q: m.q, items: m.q === 'zombie' ? [{ id: 'fAbCdEfGhIj', title: 'Zombie', artist: 'The Cranberries', duration: 306 }] : m.q === 'ripe' ? [CRATED] : m.q === 'the' ? SITE_SONGS : [] }));
    // It fills in the note for Nonna's songs, and its bar card opens with 2468.
    if (m.type === 'fill') ws.send(JSON.stringify({ type: 'filled', rid: m.rid, n: m.n, values: m.request.singer === 'Nonna' ? { 'extras.note': `The usual for ${m.request.title}` } : {} }));
    if (m.type === 'guest' && 'pin' in m) return ws.send(JSON.stringify({ type: 'guestDone', rid: m.rid, addon: m.addon, pin: true, ok: m.pin === '2468', opened: m.pin === '2468' ? 'mark-1' : '' }));
    // Its request gate lets everything in, but sends a request with a note to the host.
    if (m.type === 'gate') ws.send(JSON.stringify({ type: 'gated', rid: m.rid, ...(m.request.notes['extras.note'] ? { answer: 'host', note: [{ code: 'gate.asked', names: 'hello' }] } : { answer: 'in' }) }));
    if (m.type === 'job') ws.send(JSON.stringify({ type: 'progress', id: m.id, step: 'Removing the lead vocal' }));
    // An effect on one song, rendered: here the song's own tracks, put beside it as a render.
    if (m.type === 'fx') (async () => {
      for (const name of ['backing.m4a', 'lead.m4a', 'bvox.m4a', 'lead1.m4a', 'lead2.m4a']) {
        const r = await fetch(`${BASE}/api/files/${m.song}/${name}`, { headers: { Authorization: `Bearer ${KEY}` } });
        if (r.ok) await fetch(`${BASE}/api/fx/${m.song}/${m.key}/${name}`, { method: 'PUT', body: await r.arrayBuffer(), headers: { Authorization: `Bearer ${KEY}` } });
      }
      ws.send(JSON.stringify({ type: 'fxDone', qid: m.qid, addon: m.addon, choice: m.choice, key: m.key, ok: true }));
    })();
    if (m.type === 'search') ws.send(JSON.stringify({ type: 'results', rid: m.rid, items: [...(m.q === 'respect' ? [respect] : []), { id: 'aaaaaaaaaaa', title: 'A New Song With Quite A Long Name', artist: 'Somebody', duration: 201 }, { id: 'bbbbbbbbbbb', title: 'Another', artist: 'Singer', duration: 99 }] }));
  };
  helper.onmessage = answers(helper);
  let breakId = null; // the break on now, as add-ons are told: break_music names it
  helper.addEventListener('message', (e) => { const m = JSON.parse(e.data); if (m.type === 'event' && m.name === 'break_started') breakId = m.data.id; });

  const admin = await page(`${BASE}/admin#key=${KEY}&join=127.0.0.1:8798`, 1440, 900);
  // The cast tab follows the TV: a retry that worked from another tab replaces an old error, and a stop brings the button back.
  const cast = await page(`${BASE}/cast#key=${KEY}&join=127.0.0.1:8798`, 900, 600);
  await cast.until(`!document.getElementById('go').hidden`);
  const tvCast = new WebSocket(`${BASE.replace('http', 'ws')}/api/party`);
  await new Promise((r) => { tvCast.onopen = r; });
  tvCast.send(JSON.stringify({ type: 'hello', role: 'screen', key: KEY, cast: true }));
  await cast.until(`document.getElementById('go').hidden && document.getElementById('status').textContent.startsWith('The TV is showing')`);
  tvCast.close();
  await cast.until(`!document.getElementById('go').hidden && document.getElementById('status').textContent.startsWith('The cast stopped')`);
  // Closing Chrome's list without choosing a TV isn't a problem to report.
  await cast.js(`PresentationRequest.prototype.start = async () => { throw new DOMException('Dialog closed.', 'NotAllowedError'); }; document.getElementById('go').click()`);
  await cast.until(`/^(Looking for TVs|A TV is ready|Choose Cast)/.test(document.getElementById('status').textContent)`);
  await cast.cdp('Page.close');
  await admin.until(`document.querySelectorAll('#songs li').length === 5`);
  assert.equal(await admin.js('location.hash'), '', 'the key leaves the address');
  // The saved party may still have a current song. Finish it.
  if (!(await admin.js(`document.getElementById('next').disabled`))) await admin.click(`document.getElementById('next')`);
  await admin.until(`document.getElementById('singer').textContent === 'Nobody is singing'`);
  assert.equal(await admin.js(`document.getElementById('tvState').getAttribute('aria-label')`), 'No TV open');
  await admin.shot('admin-empty');
  // Lyrics timing moves a step at a time, with minus and plus.
  await admin.click(`document.querySelector('[data-step="sync"][data-by="1"]')`);
  await admin.until(`document.getElementById('syncOut').textContent === '+25 ms'`);
  await admin.shot('admin-steps');
  await admin.click(`document.querySelector('[data-step="sync"][data-by="-1"]')`);
  await admin.until(`document.getElementById('syncOut').textContent === '0 ms' && document.querySelector('[data-step="screenDelay"][data-by="-1"]').disabled`);
  // Settings open from the gear in place of the tabs, and Escape goes back.
  await admin.click(`document.getElementById('gear')`);
  await admin.until(`!document.getElementById('settingsPanel').hidden && document.getElementById('livePanel').hidden`);
  assert.match(await admin.text('version'), /^OpenSing \d+\.\d+\.\d+$/);
  await admin.shot('admin-settings');
  // The three cards on the first row are the same height, at every width. The secret stays hidden until the version
  // has been clicked 16 times. Add-ons have their own section at the end.
  const cardTops = () => admin.js(`[...document.querySelectorAll('#settingsPanel .card:not([hidden])')].map((c) => { const r = c.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.height)]; })`);
  assert.equal(await admin.js(`document.getElementById('secretHide').hidden`), true, 'the secret is hidden');
  const rowText = await admin.js(`document.querySelector('#addonList details.addon').textContent`);
  for (const part of ['Hello', '1.0.0', 'An example.', 'It adds: the effect Tremolo; XYZ files (.xyz).', 'It says: <b>Hello</b>']) assert.ok(rowText.includes(part), `the add-on the helper loaded has a row in the Add-ons tab, drawn from what it says, as text: ${part}`);
  await admin.js(`for (let i = 0; i < 16; i++) document.getElementById('version').click(); 1`);
  await admin.until(`!document.getElementById('secretHide').hidden`);
  assert.equal(await admin.text('tickle'), 'Fine, fine! Look in Add-ons.');
  assert.ok(await admin.js(`document.querySelectorAll('.banana').length`) > 0, 'bananas rain');
  await sleep(1200);
  await admin.shot('admin-bananas');
  for (const [w, h] of [[2560, 1300], [1269, 800], [1440, 900]]) {
    await admin.cdp('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: false });
    await sleep(300);
    const [making, folder, phone] = await cardTops();
    assert.ok(making[1] === folder[1] && folder[1] === phone[1] && making[2] === folder[2], `the cards line up in one row at ${w}px: ${JSON.stringify([making, folder, phone])}`);
    await admin.shot(`admin-settings-${w}`);
  }
  // Hide it again locks the secret for the whole party; the later checks need it unlocked, so it's unlocked again.
  await admin.js(`document.getElementById('secretHide').click(); 1`); // it is in the Add-ons tab
  await admin.until(`document.getElementById('secretHide').hidden`);
  await admin.js(`for (let i = 0; i < 16; i++) document.getElementById('version').click(); 1`);
  await admin.until(`!document.getElementById('secretHide').hidden`);
  await admin.js(`document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })); 1`);
  await admin.until(`document.getElementById('settingsPanel').hidden && !document.getElementById('livePanel').hidden`);

  // Add song searches the music folder as you type, once one is chosen.
  await admin.click(`document.getElementById('openFind')`);
  await admin.until(`document.getElementById('find').open && document.querySelector('#files li')?.textContent.includes('Choose the folder with your music')`);
  const host = new WebSocket(`${BASE.replace('http', 'ws')}/api/party`);
  await new Promise((r) => { host.onopen = r; });
  host.send(JSON.stringify({ type: 'hello', role: 'admin', key: KEY }));
  host.send(JSON.stringify({ type: 'set', folder: 'C:/Music' }));
  await admin.type('#q', 'zombie');
  await admin.until(`document.querySelectorAll('#files li').length === 1 && document.querySelector('#files li').textContent.includes('The Cranberries')`);
  await admin.shot('admin-music-folder');
  // A song from an add-on's store says which store it comes from (#192).
  await admin.js(`document.getElementById('q').value = 'ripe'; document.getElementById('q').dispatchEvent(new Event('input')); 1`);
  await admin.until(`document.querySelector('#files li')?.textContent.includes('0:20, from Banana crate')`);
  // The picture for the site's first card (site/img/folder.jpg): the same window with the secret locked, and made-up songs.
  host.send(JSON.stringify({ type: 'set', banana: false }));
  await admin.until(`document.getElementById('bananaState').hidden`);
  await admin.js(`document.getElementById('q').value = 'the'; document.getElementById('q').dispatchEvent(new Event('input')); 1`);
  await admin.until(`document.querySelectorAll('#files li').length === 4`);
  await sleep(4000); // the falling bananas have gone
  await admin.shot('site-folder');
  // With nothing typed, the add-on's store can be browsed a page at a time, and its songs added as a search's are.
  const inFiles = (label) => `[...document.querySelectorAll('#files button')].find((b) => (b.getAttribute('aria-label') || b.textContent).startsWith(${JSON.stringify(label)}))`;
  await admin.js(`document.getElementById('q').value = ''; document.getElementById('q').dispatchEvent(new Event('input')); 1`);
  await admin.click(inFiles('Browse Hello'));
  await admin.until(`document.querySelectorAll('#files li').length === 5 && document.querySelector('#files li').textContent.startsWith('Hello, page 1') && ${inFiles('Previous')}.disabled`);
  await admin.shot('admin-browse');
  await admin.click(inFiles('Next'));
  await admin.until(`document.querySelectorAll('#files li').length === 2 && document.querySelector('#files li').textContent.startsWith('Hello, page 2') && ${inFiles('Next')}.disabled`);
  await admin.click(inFiles('Add: Respect'));
  await admin.until(`document.getElementById('ask').open && document.getElementById('askSong').textContent.startsWith('Respect')`);
  await admin.type('#askName', 'Browser');
  await admin.click(`document.querySelector('#askForm .primary')`);
  await admin.until(`!document.getElementById('ask').open && document.getElementById('queue').textContent.includes('Browser')`);
  host.send(JSON.stringify({ type: 'remove', qid: Number(await admin.js(`[...document.querySelectorAll('#queue li')].find((li) => li.textContent.includes('Browser')).dataset.qid`)) }));
  await admin.until(`!document.getElementById('queue').textContent.includes('Browser')`);
  await admin.click(`document.getElementById('openFind')`);
  // Typing leaves the store's pages; cleared again, the Browse buttons are back, with no page or Loading left behind.
  await admin.click(inFiles('Browse Hello'));
  await admin.until(`document.querySelector('#files li').textContent.startsWith('Hello, page 1')`);
  await admin.type('#q', 'the');
  await admin.until(`document.querySelectorAll('#files li').length === 4 && !${inFiles('Next')}`);
  await admin.js(`document.getElementById('q').value = ''; document.getElementById('q').dispatchEvent(new Event('input')); 1`);
  // The music folder can be browsed too, first.
  await admin.until(`document.querySelectorAll('#files li').length === 2 && ${inFiles('Browse Music folder')} && ${inFiles('Browse Hello')} && !document.getElementById('files').textContent.includes('Loading')`);
  host.send(JSON.stringify({ type: 'set', banana: true }));
  await admin.until(`!document.getElementById('bananaState').hidden`);
  host.send(JSON.stringify({ type: 'set', folder: '' }));
  host.close();
  await admin.js(`document.getElementById('q').value = ''; document.getElementById('q').dispatchEvent(new Event('input')); document.getElementById('find').close(); 1`);

  // Open the TV from admin. It gets the key without it being in the address.
  await admin.click(`document.getElementById('controlsBtn')`); // the windows the host can open are in the Controls menu
  await admin.until(`document.getElementById('controlsMenu').matches(':popover-open')`);
  await admin.shot('admin-controls');
  await admin.click(`document.getElementById('openTv')`);
  await admin.until(`!document.getElementById('controlsMenu').matches(':popover-open')`); // and it closes after the choice
  let target;
  for (let i = 0; i < 50 && !target; i++) {
    target = (await (await fetch('http://127.0.0.1:9333/json')).json()).find((t) => t.url === `${BASE}/tv`);
    await sleep(100);
  }
  assert.ok(target, 'the TV window opened');
  const tv = await attach(target.webSocketDebuggerUrl, '', 1920, 1080, false);
  // The TV needs no click. The sound turned on with the first click in admin, and plays from admin.
  await admin.until(`document.getElementById('tvState').getAttribute('aria-label') === 'TV open'`);
  assert.equal(await tv.js(`document.getElementById('unlock').hidden`), true, 'the TV has the key');
  assert.equal(await admin.js(`document.getElementById('soundState').getAttribute('aria-label')`), 'Sound on, from this computer');
  assert.equal(await admin.js(`document.getElementById('soundHere').hidden`), true);
  await sleep(500);
  await tv.shot('tv-empty');

  // A guest scans the TV's QR code, which carries the session's code, then joins and adds a song.
  await admin.until(`!!document.getElementById('code').textContent`);
  const CODE = await admin.js(`document.getElementById('code').textContent`);
  assert.equal(await tv.js(`document.getElementById('joinCode').textContent`), `Code ${CODE}`, 'the TV shows the code');
  // A wrong code says so and goes back to the join screen. The song list isn't loaded until the phone is let in,
  // so its error can't hide the reason.
  const stranger = await page(`${BASE}/#code=WRONG1`, 390, 844, true);
  await stranger.until(`document.getElementById('join')?.hidden === false`);
  await stranger.type('#name', 'Zed');
  await stranger.click(btn('Join the party'));
  await stranger.until(`document.getElementById('status').textContent.includes('isn’t right')`);
  await sleep(1500);
  assert.match(await stranger.js(`document.getElementById('status').textContent`), /isn’t right/, 'the reason stays');
  assert.equal(await stranger.js(`document.getElementById('join').hidden`), false, 'back on the join screen');
  // The pages share storage, admin's host key included, so remove only what this phone saved.
  await stranger.js(`for (const k of ['name', 'code', 'colour']) localStorage.removeItem(k)`);
  const phone = await page(`${BASE}/#code=${CODE}`, 390, 844, true);
  await phone.until(`document.getElementById('join')?.hidden === false`);
  await sleep(300);
  await phone.cdp('Page.bringToFront');
  await phone.type('#name', 'Ann');
  // Choosing a colour changes the page straight away.
  const look = () => phone.js(`getComputedStyle(document.documentElement).getPropertyValue('--gel').trim()`);
  await phone.click(`document.querySelector('#join [aria-label="Pink"]')`);
  assert.equal(await look(), '#f28bc0');
  await phone.shot('phone-join');
  await phone.click(`document.querySelector('#join [aria-label="Coral"]')`);
  assert.equal(await look(), '#ff8463');
  assert.equal(await phone.js(`document.getElementById('code').value`), CODE, 'scanning fills in the code');
  assert.equal(await phone.js('location.hash'), '', 'and takes it out of the address');
  await phone.click(btn('Join the party'));
  await phone.until(`document.querySelectorAll('#songs li').length === 5`);
  await phone.shot('phone-songs');
  await phone.click(btn('Add: Respect'));
  // Their own name and colour are already filled in, so it only takes one more tap. The keyboard stays closed.
  const sheet = () => phone.js(`(() => { const f = document.getElementById('askForm').elements; return [document.getElementById('ask').open, f.who.value, f.colour.value, document.activeElement.id].join(); })()`);
  assert.equal(await sheet(), 'true,Ann,0,askGo');
  await phone.shot('phone-ask');
  await phone.click(`document.getElementById('askGo')`);
  await admin.until(`document.querySelectorAll('#queue button').length === 3`); // Top, Remove, and the stand-in add-on's Star

  // The host adds songs for people without phones, by typing part of a name.
  await admin.cdp('Page.bringToFront');
  const key = async (key, code, windowsVirtualKeyCode, modifiers) => {
    const text = key === 'Enter' ? '\r' : undefined;
    await admin.cdp('Input.dispatchKeyEvent', { type: text ? 'keyDown' : 'rawKeyDown', key, code, windowsVirtualKeyCode, modifiers, text });
    await admin.cdp('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode, modifiers });
  };
  for (const [who, song, search] of [['Nonna', 'Un nuovo bacio', 'bacio dalessio'], ['Marco', 'Bohemian Rhapsody', 'bohemian']]) {
    await key(...(who === 'Nonna' ? ['k', 'KeyK', 75, 2] : ['/', 'Slash', 191, 0])); // both shortcuts
    await admin.until(`document.getElementById('find').open && document.activeElement.id === 'q'`);
    assert.equal(await admin.js(`document.getElementById('q').value`), '', 'the search starts empty');
    assert.equal(await admin.text('hits'), 'Type to search your saved songs.');
    await admin.cdp('Input.insertText', { text: search });
    assert.equal(await admin.js(`document.querySelectorAll('#hits li button').length`), 1, `search finds ${song}`);
    assert.equal(await admin.js(`document.querySelectorAll('#songs li').length`), 5, 'the list behind it stays');
    assert.equal(await admin.text('go'), `Search externally for “${search}”`);
    if (who === 'Nonna') await admin.click(`document.querySelector('#hits button')`);
    else await key('Enter', 'Enter', 13, 0); // Enter chooses the first song
    await admin.until(`document.getElementById('ask').open && document.activeElement.id === 'askName'`);
    await admin.cdp('Input.insertText', { text: who });
    await key('Enter', 'Enter', 13, 0);
    await admin.until(`!document.getElementById('find').open && !document.getElementById('ask').open && document.getElementById('queue').textContent.includes('${who}')`);
  }
  await tab(admin, 'live');
  // The Sound tab: where the song plays, and the microphones, off until the host turns them on.
  await tab(admin, 'voice');
  assert.ok(await admin.js(`!!document.querySelector('#voicePanel #out [data-out="tv"]') && !!document.getElementById('voiceAdvice').textContent`), 'the Sound tab');
  await admin.js(`document.getElementById('micsMix').hidden = false; document.querySelector('#micRow1 details').open = true; 1`);
  await admin.shot('admin-voice');
  await admin.js(`document.getElementById('micsMix').hidden = true; 1`);
  await tab(admin, 'live');
  // Drag Marco's card up one place.
  await admin.js(`document.getElementById('queue').scrollIntoView({ block: 'center' })`);
  const row = (i) => admin.js(`(() => { const b = document.querySelectorAll('#queue li')[${i}].getBoundingClientRect(); return { x: b.x + 200, y: b.y + b.height / 2, top: b.y }; })()`);
  assert.ok((await admin.js(`document.querySelectorAll('#queue li')[2].textContent`)).includes('Marco'));
  const [from, to] = [await row(2), await row(1)];
  await admin.cdp('Input.dispatchMouseEvent', { type: 'mousePressed', x: from.x, y: from.y, button: 'left', clickCount: 1 });
  for (let y = from.y; y > to.top + 5; y -= 10) await admin.cdp('Input.dispatchMouseEvent', { type: 'mouseMoved', x: from.x, y, button: 'left', buttons: 1 });
  await admin.shot('admin-drag');
  await admin.cdp('Input.dispatchMouseEvent', { type: 'mouseReleased', x: from.x, y: to.top + 5, button: 'left', clickCount: 1 });
  await admin.until(`document.querySelectorAll('#queue li')[1].textContent.includes('Marco') && !document.querySelector('#queue .dragging')`);
  await sleep(300);
  assert.ok((await admin.js(`document.querySelectorAll('#queue li')[1].textContent`)).includes('Marco'), 'the server kept the dragged order');
  // The keyboard moves it too, and focus follows the card.
  await admin.js(`document.querySelectorAll('#queue li')[1].focus()`);
  const altKey = (k, code) => ['rawKeyDown', 'keyUp'].reduce((p, type) => p.then(() => admin.cdp('Input.dispatchKeyEvent', { type, key: k, code: k, windowsVirtualKeyCode: code, modifiers: 1 })), Promise.resolve());
  await altKey('ArrowDown', 40);
  await admin.until(`document.querySelectorAll('#queue li')[2].textContent.includes('Marco') && document.activeElement.textContent.includes('Marco')`);
  await altKey('ArrowUp', 38);
  await admin.until(`document.querySelectorAll('#queue li')[1].textContent.includes('Marco') && document.activeElement.textContent.includes('Marco')`);

  // Play, pause, resume, restart.
  await admin.click(`document.getElementById('play')`);
  await tv.until(`document.getElementById('singer').textContent === 'Ann'`);
  await admin.until(`document.getElementById('phase').textContent === 'Playing'`, 15000);
  assert.equal(await admin.js(`document.getElementById('bvoxBox').hidden`), true, 'an older song has no backing vocals slider');
  await sleep(1500);
  const clock = async () => Number((await admin.text('clock')).match(/^(\d+):(\d+)/)?.slice(1).reduce((a, b) => a * 60 + +b, 0));
  const t1 = await clock();
  await sleep(3000);
  assert.ok((await clock()) - t1 >= 2, 'the clock moves');
  await admin.click(`document.getElementById('play')`);
  await admin.until(`document.getElementById('phase').textContent === 'Paused'`);
  await tv.until(`document.getElementById('count').textContent === 'Paused'`);
  const t2 = await clock();
  await sleep(1500);
  assert.equal(await clock(), t2, 'the clock stops when paused');
  await admin.click(`document.getElementById('play')`);
  await admin.until(`document.getElementById('phase').textContent === 'Playing'`);
  await tv.until(`document.querySelector('#lyrics .current .w')`, 30000);
  await sleep(2500);
  await tv.shot('tv-singing');
  // The admin preview is the TV page, silent, showing the same singer and lyrics.
  await admin.cdp('Page.bringToFront');
  const pv = `document.querySelector('#screen iframe').contentDocument`;
  await admin.until(`${pv}.getElementById('singer').textContent === 'Ann' && ${pv}.querySelector('#lyrics .current .w')`, 15000);
  assert.equal(await admin.js(`${pv}.getElementById('full').checkVisibility()`), false, 'the preview has no buttons');
  assert.equal(await admin.js(`document.getElementById('tvState').getAttribute('aria-label')`), 'TV open', 'the preview is not counted as a TV');
  await admin.shot('admin-playing');
  await admin.click(`document.getElementById('zoom')`);
  await sleep(400);
  const big = await admin.js(`(() => { const r = document.getElementById('screen').getBoundingClientRect(); return { w: r.width, inside: r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight }; })()`);
  assert.ok(big.w > 1000 && big.inside, `the preview expands: ${JSON.stringify(big)}`);
  const shut = await admin.js(`(() => { const s = document.getElementById('screen').getBoundingClientRect(), b = document.getElementById('zoom').getBoundingClientRect(); return { right: Math.abs(s.right - b.right), below: b.top - s.bottom, onScreen: b.bottom <= innerHeight }; })()`);
  assert.ok(shut.right < 8 && shut.below > 0 && shut.onScreen, `Close preview is under its bottom right: ${JSON.stringify(shut)}`);
  await admin.shot('admin-zoom');
  await admin.cdp('Input.dispatchKeyEvent', { type: 'rawKeyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
  await admin.cdp('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
  await admin.until(`!document.body.classList.contains('zoom')`);
  assert.equal(await tv.overflow(), 0);
  // Two quick clicks must end up playing.
  await admin.js(`document.getElementById('play').click()`);
  await tv.until(`document.getElementById('count').textContent === 'Paused'`);
  await admin.until(`document.getElementById('play').textContent === 'Play'`);
  await admin.js(`document.getElementById('play').click()`);
  await admin.until(`document.getElementById('phase').textContent === 'Playing'`);
  await admin.click(`document.getElementById('restart')`);
  await admin.until(`document.getElementById('phase').textContent === 'Getting ready'`);
  await admin.until(`document.getElementById('phase').textContent === 'Playing'`, 15000);
  assert.ok((await clock()) <= 2, 'starts again from the beginning');

  // Settings, requests and songs to make.
  await admin.js(`(() => { const r = document.getElementById('volume'); r.value = 60; r.oninput(); })()`);
  await tab(admin, 'live');
  await admin.click(btn('Ask me first'));
  await phone.click(`document.getElementById('tabAdd')`);
  await phone.until(`!document.getElementById('viewAdd').hidden`);
  await phone.click(btn('Add: I Want It That Way'));
  await phone.until(`document.getElementById('askGo').textContent === 'Ask the host'`); // the setting may still be on its way
  await phone.click(`document.getElementById('askGo')`);
  await admin.until(`document.querySelectorAll('#pending li').length === 1`);
  await phone.until(`document.getElementById('queue').textContent.includes('Waiting for the host')`);
  await phone.shot('phone-queue');
  await sleep(1600);
  // Nothing saved matches, so the external search is the main choice. Its messages appear in the search window.
  await admin.cdp('Page.bringToFront');
  await admin.click(`document.getElementById('openFind')`);
  await admin.until(`document.activeElement.id === 'q'`);
  await admin.cdp('Input.insertText', { text: 'new song' });
  assert.equal(await admin.text('hits'), 'No saved songs match.');
  assert.equal(await admin.js(`document.getElementById('go').className`), 'primary');
  await admin.shot('admin-none');
  await admin.click(`document.getElementById('go')`);
  await admin.until(`document.querySelectorAll('#results li').length === 2`);
  assert.equal(await admin.text('foundTitle'), 'Found externally');
  await admin.shot('admin-banana-tree');
  await admin.click(btn('Save for later: A New'));
  await admin.until(`document.getElementById('status').closest('dialog')?.id === 'find' && document.getElementById('status').textContent.includes('will be made')`);
  await admin.click(btn('Save for later: Another'));
  await admin.until(`document.querySelectorAll('#makingNow li, #wishes li:not(.note)').length === 2`);
  // Changing the search clears the external results. Space types a space here, and doesn't pause the song.
  await admin.type('#q', 's');
  await admin.until(`document.getElementById('found').hidden && !document.querySelector('#results li')`);
  await admin.click(`document.getElementById('closeFind')`);
  await admin.until(`!document.getElementById('find').open && !document.getElementById('status').closest('dialog')`);
  // The Making box shows the song being made, its step and how long it's taken, and opens to show the rest.
  await admin.until(`!document.getElementById('making').hidden && document.getElementById('makingNow').textContent.includes('Removing the lead vocal')`);
  await admin.until(`/^0:[0-9][0-9]$/.test(document.querySelector('#makingNow .run span').textContent)`);
  assert.equal(await admin.text('makingMore'), '1 more');
  await admin.shot('admin-busy');
  await admin.click(`document.getElementById('makingMore')`);
  await admin.until(`!document.getElementById('makingAll').hidden && document.querySelectorAll('#wishes li').length === 1`);
  await admin.shot('admin-making');
  await admin.click(`document.getElementById('makingMore')`);
  assert.equal(await admin.overflow(), 0);
  await admin.click(btn('Accept: Ann'));
  await admin.until(`document.querySelectorAll('#queue li').length === 3 && !document.querySelectorAll('#pending li').length`);

  assert.equal(await tv.js(`document.getElementById('guide').getBoundingClientRect().width`), 0, 'no duet colours in a solo song');
  // During a song, the TV shows its title at the bottom right and nothing about the next songs.
  assert.equal(await tv.js(`document.getElementById('warm').hidden`), true, 'no next songs during a song');
  const title = await tv.js(`(() => { const s = document.getElementById('song'), r = document.createRange(); r.selectNodeContents(s); const b = r.getBoundingClientRect(); return { text: s.textContent, right: innerWidth - b.right, bottom: innerHeight - b.bottom, left: b.left, top: b.top }; })()`);
  assert.equal(title.text, 'Respect, Aretha Franklin');
  assert.ok(title.right < 80 && title.bottom < 60 && title.left > 960 && title.top > 900, `title is bottom right: ${JSON.stringify(title)}`);
  assert.equal(await tv.text('singer'), 'Ann');
  const box = await tv.js(`(() => { const a = document.getElementById('singer').getBoundingClientRect(), b = document.getElementById('song').getBoundingClientRect(), l = document.getElementById('stage').getBoundingClientRect(); return { above: b.top - a.bottom, right: innerWidth - a.right, clear: a.top - l.bottom }; })()`);
  assert.ok(box.above > 8 && box.right < 90 && box.clear >= 0, `name box: ${JSON.stringify(box)}`);
  // The small OpenSing box is at the bottom left. While singing, the corner has only Join above the QR code, and both
  // stay above the second lyric line.
  const brand = await tv.js(`(() => { const r = (q) => document.querySelector(q).getBoundingClientRect(), l = r('#logo'), n = r('#singer'); return { text: document.getElementById('logo').textContent, left: l.left, bottom: innerHeight - l.bottom, smaller: n.height - l.height, clear: l.top - r('#stage').bottom }; })()`);
  assert.ok(brand.text === 'OpenSing' && brand.left < 80 && brand.bottom < 60 && brand.smaller > 20 && brand.clear >= 0, `OpenSing box: ${JSON.stringify(brand)}`);
  const join = await tv.js(`(() => { const r = (q) => document.querySelector(q).getBoundingClientRect(), j = r('#join'), q = r('#qr'); return { above: q.top - r('#join strong').bottom, address: document.getElementById('joinAt').checkVisibility() || document.getElementById('joinCode').checkVisibility(), second: r('#lyrics > :nth-child(2)').top - j.bottom, right: innerWidth - j.right, left: j.left, first: Math.max(...[...document.querySelectorAll('#lyrics > :first-child > *')].map((w) => w.getBoundingClientRect().right)) }; })()`);
  assert.ok(join.above > 0 && !join.address && join.second >= 0 && join.right > 0 && join.first < join.left, `Join while singing: ${JSON.stringify(join)}`);
  // Nothing from an add-on covers the words. Its box is one line under everything while a song is sung, and a look
  // that lays something over the words comes off.
  helper.send(JSON.stringify({ type: 'show', addon: 'hello', where: 'tv', text: 'Votes\nNonna 3\nLuca 1' }));
  await tv.until(`!document.getElementById('extra').hidden`);
  const under = await tv.js(`(() => { const e = document.getElementById('extra').getBoundingClientRect(), l = document.getElementById('lyrics').getBoundingClientRect(); return { below: Math.round(e.top - l.bottom), bottom: Math.round(innerHeight - e.bottom), right: Math.round(innerWidth - e.right), tall: Math.round(e.height), words: document.getElementById('extra').innerText }; })()`);
  assert.ok(under.below >= 0 && under.bottom >= 0 && under.right >= 0 && under.tall < 60 && under.words.includes('Luca 1'), `the TV box while singing: ${JSON.stringify(under)}`);
  await tv.shot('tv-singing-extra');
  helper.send(JSON.stringify({ type: 'looks', looks: [{ id: 'hello', from: 'Hello', css: '#extra { position: fixed !important; inset: 25vh 0 auto 0 !important; height: 50vh !important; max-width: none !important; z-index: 50 !important; }' }] }));
  await tv.until(`document.getElementById('look').textContent.includes('50vh')`);
  await tv.until(`!document.getElementById('look').textContent`, 20000);
  helper.send(JSON.stringify({ type: 'looks', looks: [] }));
  helper.send(JSON.stringify({ type: 'show', addon: 'hello', where: 'tv', text: '' }));
  await tv.until(`document.getElementById('extra').hidden`);
  // The longest name allowed stays on the screen.
  await tv.js(`document.getElementById('singer').textContent = 'W'.repeat(24)`);
  assert.ok(await tv.js(`document.getElementById('singer').getBoundingClientRect().left >= 0`), 'a long name fits');
  await tv.js(`document.getElementById('singer').textContent = 'Ann'`);
  // A karaoke video (16:9) or disc (3:2) takes the strip's height too: big in a wide browser window (2560 x 1271, #195)
  // and on a TV, with the join corner, logo, singer and song all clear of the picture. Measured on the picture inside
  // the element (object-fit: contain).
  for (const [id, ratio, least] of [['film', 16 / 9, 0.84], ['disc', 1.5, 0.72]]) {
    await tv.js(`document.getElementById('${id}').hidden = false; 1`);
    for (const [width, height] of [[2560, 1271], [1920, 1080]]) {
      await tv.cdp('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
      const fit = await tv.js(`(() => { const r = (q) => document.querySelector(q).getBoundingClientRect(), e = r('#${id}'), w = Math.min(e.width, e.height * ${ratio}), h = w / ${ratio}, p = { left: e.left + (e.width - w) / 2, top: e.top + (e.height - h) / 2, right: e.left + (e.width + w) / 2, bottom: e.top + (e.height + h) / 2 }, meets = (b, a = p) => b.width > 0 && b.left < a.right && b.right > a.left && b.top < a.bottom && b.bottom > a.top; return { share: Math.round(w / innerWidth * 1000) / 1000, covered: ['#join', '#logo', '#singer', '#song', '#full'].filter((q) => meets(r(q))), button: ['#join', '#logo', '#singer', '#song'].filter((q) => meets(r('#full'), r(q))), off: ['#logo', '#singer', '#song'].filter((q) => r(q).bottom > innerHeight || r(q).right > innerWidth) }; })()`);
      console.log(`${id} on the TV at ${width} x ${height}:`, JSON.stringify(fit));
      assert.ok(fit.share >= least, `the ${id} picture is big at ${width} x ${height}`);
      assert.deepEqual([fit.covered, fit.button, fit.off], [[], [], []], `nothing covers the ${id} picture, the button covers none of the corner, nothing falls off the screen, at ${width} x ${height}`);
    }
    await tv.js(`document.getElementById('${id}').hidden = true; 1`);
  }

  // Automatic start off: the holding screen waits for the host.
  await admin.click(`document.getElementById('auto')`);
  await admin.until(`!document.getElementById('auto').checked`);
  // The break between songs: 30 second steps, shown in words.
  assert.equal(await admin.text('gapOut'), '1 min');
  await admin.click(`document.getElementById('gapUp')`);
  await admin.until(`document.getElementById('gapOut').textContent === '1½ min'`);
  await admin.shot('admin-break-setting');
  await admin.click(`document.getElementById('gapDown')`);
  await admin.until(`document.getElementById('gapOut').textContent === '1 min'`);
  await sleep(300);
  await admin.click(`document.getElementById('next')`);
  await tv.until(`document.getElementById('label').textContent === 'Up next' && document.getElementById('now').textContent === 'Marco'`);
  assert.equal(await tv.text('clock'), '');
  assert.deepEqual(await tv.js(`[...document.querySelectorAll('#warm b')].map((b) => b.textContent)`), ['Nonna', 'Ann']);
  assert.equal(await tv.text('song') + await tv.text('singer'), '', 'the name and title are not repeated in the corner');
  await admin.until(`document.getElementById('play').textContent === 'Start now'`);
  assert.equal(await admin.js(`document.getElementById('restart').disabled`), true);
  await phone.until(`document.getElementById('queue').textContent.includes('Up next')`);

  // Turning it on starts the countdown on the TV and in admin.
  await admin.click(`document.getElementById('auto')`);
  await tv.until(`/^Starts in 0:(1\\d|20)$/.test(document.getElementById('clock').textContent)`);
  await admin.until(`/^Starts in 0:(1\\d|20)$/.test(document.getElementById('clock').textContent)`);
  await sleep(2500);
  await tv.shot('tv-break');
  // Between songs, "Join" and the address share a line and a size below a bigger QR code, even with the longest address.
  // They stay clear of the warm-up names, the text on the left and the bigger OpenSing box at the top right.
  for (const address of ['127.0.0.1:8798', '192.168.188.188:8787']) {
    const big = await tv.js(`(() => { const at = document.getElementById('joinAt'), was = at.textContent; at.textContent = '${address}'; const r = (q) => document.querySelector(q).getBoundingClientRect(), size = (q) => getComputedStyle(document.querySelector(q)).fontSize, j = r('#join'), q = r('#qr'), s = r('#join strong'), a = r('#joinAt'), l = r('#logo'), o = { width: q.width, offCentre: Math.abs((s.left + a.right) / 2 - (q.left + q.right) / 2), below: s.top - q.bottom, line: Math.abs(s.top - a.top) + Math.abs(s.bottom - a.bottom), gap: a.left - s.right, sameSize: size('#join strong') === size('#joinAt'), warm: r('#warm').top - j.bottom, text: j.left - r('#now').right, right: innerWidth - j.right, logoTop: l.top, logoRight: innerWidth - l.right, logoHeight: l.height, logoClear: j.top - l.bottom }; at.textContent = was; return o; })()`);
    assert.ok(big.width > 400 && big.offCentre < 2 && big.below > 0 && big.line < 1 && big.gap > 5 && big.sameSize && big.warm > 0 && big.text > 0 && big.right > 0, `Join between songs: ${JSON.stringify(big)}`);
    assert.ok(big.logoTop > 0 && big.logoTop < 80 && big.logoHeight > 60, `OpenSing between songs: ${JSON.stringify(big)}`);
  }
  // It's at the top left, and stays clear of the text below it, even with a long name and title.
  const left = await tv.js(`(() => { const now = document.getElementById('now'), after = document.getElementById('after'), was = [now.textContent, after.textContent], r = (q) => document.querySelector(q).getBoundingClientRect(), gap = () => r('#label').top - r('#logo').bottom; const o = { left: r('#logo').left, short: gap() }; now.textContent = 'W'.repeat(24); after.textContent = 'A song title that is really quite long (Remastered 2011), An Artist With A Long Name'; o.long = gap(); o.bottom = r('#warm').top - r('#clock').bottom; [now.textContent, after.textContent] = was; return o; })()`);
  assert.ok(left.left > 0 && left.left < 80 && left.short > 10 && left.long > 10 && left.bottom > 0, `OpenSing at the top left: ${JSON.stringify(left)}`);
  console.log('logo and text:', JSON.stringify(left));
  // Khmer, Burmese and Hindi have taller lines: two lines of each still take no more room than in English, so none is cut.
  const tall = await tv.js(`(() => { const ids = ['label', 'now', 'after', 'clock'].map((id) => document.getElementById(id)), was = ids.map((n) => n.textContent), html = document.documentElement, lang = html.lang; ['Up next', 'W'.repeat(24), 'A song title that is really quite long (Remastered 2011), An Artist With A Long Name', '0:42'].forEach((text, i) => { ids[i].textContent = text; }); const o = {}; for (const l of ['en', 'km', 'my', 'hi']) { html.lang = l; o[l] = Math.round(ids[3].getBoundingClientRect().bottom - ids[0].getBoundingClientRect().top); o[l + 'Cut'] = ids[2].scrollHeight - ids[2].clientHeight; } html.lang = lang; ids.forEach((n, i) => { n.textContent = was[i]; }); return o; })()`);
  console.log('taller lines:', JSON.stringify(tall));
  for (const l of ['km', 'my', 'hi']) assert.ok(tall[l] <= tall.en * 1.05 && tall[l + 'Cut'] <= tall.enCut + 2, `the TV's text in ${l}: ${JSON.stringify(tall)}`);
  await admin.shot('admin-break');
  // An add-on's effect on one song: a list on each song waiting. Chosen, it is got ready while the song waits, and the
  // song plays from its render, as admin's line for the song up says.
  const nonnaRow = `[...document.querySelectorAll('#queue li')].find((li) => li.textContent.includes('Nonna'))`;
  assert.deepEqual(await admin.js(`[...${nonnaRow}.querySelectorAll('select option')].map((o) => o.textContent)`), ['Key: Off', 'Key -1', 'Key +1', 'Key +2']);
  await admin.js(`(() => { const s = ${nonnaRow}.querySelector('select'); s.value = '+2'; s.dispatchEvent(new Event('change')); })()`);
  await admin.until(`${nonnaRow}.textContent.includes('Key +2: ready') && ${nonnaRow}.querySelector('select').value === '+2'`);
  await admin.shot('admin-song-effect');
  // Skipping someone who isn't there gives the next singer a full break.
  await admin.click(`document.getElementById('next')`);
  await tv.until(`document.getElementById('now').textContent === 'Nonna'`);
  await tv.until(`/^Starts in 0:(19|20)$/.test(document.getElementById('clock').textContent)`);
  // An add-on's music between songs (opensing.break_music): admin says whose, and the host can stop it. A track that
  // plays to its end (here a second of silence) is over by itself.
  const wav = (seconds) => { const n = 8000 * seconds, b = Buffer.alloc(44 + n * 2); b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8);
    b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(8000, 24); b.writeUInt32LE(16000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40); return b; };
  const putMusic = (seconds) => fetch(`${BASE}/api/break-music/hello?type=wav&break=${breakId}`, { method: 'PUT', body: wav(seconds), headers: { Authorization: `Bearer ${KEY}` } }).then((r) => assert.equal(r.status, 204));
  const musicShows = `!document.getElementById('musicNow').hidden && document.getElementById('musicFrom').textContent === 'Music between songs from Hello'`;
  await putMusic(1);
  helper.send(JSON.stringify({ type: 'breakMusic', addon: 'hello', break: breakId }));
  await admin.until(musicShows);
  await admin.until(`document.getElementById('musicNow').hidden`); // played to its end
  await putMusic(3);
  helper.send(JSON.stringify({ type: 'breakMusic', addon: 'hello', loop: true, break: breakId }));
  await admin.until(musicShows);
  await admin.shot('admin-break-music');
  await admin.click(`document.getElementById('musicStop')`);
  await admin.until(`document.getElementById('musicNow').hidden`);
  helper.send(JSON.stringify({ type: 'breakMusic', addon: 'hello', loop: true, break: breakId }));
  await admin.until(musicShows);
  // Left alone, the song starts by itself, and the music stops.
  await tv.until(`document.getElementById('singer').textContent === 'Nonna'`, 25000);
  assert.equal(await tv.js(`document.getElementById('warm').hidden`), true);
  await admin.until(`document.getElementById('phase').textContent === 'Playing'`, 20000);
  assert.equal(await admin.js(`document.getElementById('musicNow').hidden`), true);
  assert.equal(await admin.text('fxNow'), 'With Key +2');
  assert.equal(await admin.js(`document.getElementById('fxNow').parentElement.id`), 'now', 'the effect sits with the song playing, not the next one (#187)');
  assert.ok(await admin.js(`performance.getEntriesByType('resource').some((e) => e.name.includes('/api/fx/') && e.name.includes('/hello/1~2e0~2e0/') && e.name.endsWith('/~2b2/backing.m4a'))`), 'the sound is the render’s');

  // Each duet singer has a volume. Compare the real volume with the line being sung.
  await admin.until(`!document.getElementById('duet').hidden && document.getElementById('solo').hidden`);
  await admin.js(`(() => { const real = AudioParam.prototype.setTargetAtTime; window.gains = new Set(); AudioParam.prototype.setTargetAtTime = function (...a) { window.gains.add(this); return real.apply(this, a); }; })()`);
  await admin.js(`for (const [id, v] of [['lead1', 80], ['lead2', 0]]) { const r = document.getElementById(id); r.value = v; r.oninput(); }`);
  await admin.until(`document.getElementById('lead1Out').textContent === '80%' && document.getElementById('lead2Out').textContent === '0%'`);
  await admin.until(`window.gains.size === 5`);
  // The countdown bar shrinks smoothly, with the seconds in the middle and "Sing in" above it.
  const bar = () => tv.js(`(() => { const r = (q) => document.querySelector(q).getBoundingClientRect(), b = r('#count'), g = r('#guide .box'), f = (q) => { const c = getComputedStyle(document.querySelector(q)); return [c.fontFamily, c.fontSize, c.fontWeight].join(); }, t = document.createRange(), i = document.querySelector('#count i'); t.selectNodeContents(document.getElementById('countText')); const n = t.getBoundingClientRect(); return { text: document.getElementById('countText').textContent, full: new DOMMatrix(getComputedStyle(i).transform).a, colour: getComputedStyle(i).backgroundColor, row: Math.max(Math.abs(b.top - g.top), Math.abs(b.bottom - g.bottom)), font: f('#countText') === f('#guide .box'), inside: n.left > b.left && n.right < b.right && n.top >= b.top && n.bottom <= b.bottom, where: [b.left, b.top, b.width, b.height].map(Math.round).join(), centred: Math.abs((n.left + n.right) / 2 - (b.left + b.right) / 2), middle: Math.abs((b.left + b.right) / 2 - innerWidth / 2), top: r('#count').top, clear: Math.min(...[...document.querySelectorAll('#lyrics .w')].map((w) => w.getBoundingClientRect().top)) - b.bottom, qr: r('#join').left - b.right, guide: b.left - r('#guide').right }; })()`);
  const bar1 = await bar();
  await sleep(1000);
  const bar2 = await bar();
  assert.ok(/^Sing in \d+$/.test(bar1.text) && bar1.row < 1 && bar1.font && bar1.inside && bar1.centred < 2 && bar1.middle < 2, `countdown: ${JSON.stringify(bar1)}`);
  assert.ok(bar1.top > 0 && bar1.clear > 0 && bar1.qr > 20 && bar1.guide > 20, `countdown has room: ${JSON.stringify(bar1)}`);
  assert.ok(bar1.full <= 1 && bar2.full < bar1.full - 0.01 && bar2.full > 0, `the bar shrinks: ${bar1.full} to ${bar2.full}`);
  await tv.shot('tv-count');
  await tv.until(`document.querySelector('#lyrics .current .w')`, 60000);
  await sleep(1200);
  // The duet colours are at the top left, clear of the countdown and the lyrics, and match the lyrics.
  const guide = await tv.js(`(() => { const r = (q) => document.querySelector(q).getBoundingClientRect(), g = document.getElementById('guide'), c = r('#guide'), range = document.createRange(); range.selectNodeContents(document.getElementById('count')); const boxes = [...g.children], count = document.getElementById('count').textContent; return { width: c.width, text: boxes.map((b) => b.textContent), colours: new Set(boxes.map((b) => getComputedStyle(b).backgroundColor)).size, first: getComputedStyle(boxes[0]).backgroundColor === getComputedStyle(document.querySelector('#lyrics > [data-part="0"]')).color, count, left: c.left, gap: range.getBoundingClientRect().left - c.right, below: r('#lyrics > :first-child > *').top - c.bottom, top: c.top }; })()`);
  assert.ok(guide.width > 0 && guide.text.join() === '1,2,Together' && guide.colours === 3 && guide.first, `duet colours: ${JSON.stringify(guide)}`);
  assert.ok(guide.left > 0 && guide.left < 80 && guide.gap > 20 && guide.below > 0 && guide.top > 0 && !guide.count.includes('Duet'), `duet guide: ${JSON.stringify(guide)}`);
  await tv.shot('tv-duet');
  // The picture for the site's last card (site/img/tv.jpg): this screen part-way through the ad's own song. The words go
  // on a copy of the lyrics, placed after the real ones, so the page carries on untouched.
  await tv.js(`(() => {
    const real = document.getElementById('lyrics'), copy = real.cloneNode(true), lines = ${JSON.stringify(SITE_LINES)};
    // Built the way the page builds a line (showLines and light): the first line is half sung by singer 1, then
    // singer 2 has a line, then two together.
    const PART = ['var(--gel)', 'var(--gel2)', 'var(--both)'], who = [0, 1, 2, 2], sung = 5.5; // words of the first line
    [...copy.children].forEach((row, n) => {
      if (n >= lines.length) return row.remove();
      row.className = n ? 'next' : 'current';
      row.dataset.part = who[n];
      row.style.setProperty('--part', PART[who[n]]);
      row.replaceChildren(...lines[n].split(' ').flatMap((w, k) => {
        const word = Object.assign(document.createElement('span'), { className: 'w', textContent: w });
        if (!n) {
          const p = Math.max(0, Math.min(1, sung - k));
          const fill = Object.assign(document.createElement('span'), { className: 'fill' }), lit = Object.assign(document.createElement('span'), { className: 'lit', textContent: w });
          fill.style.transform = 'scaleX(' + p + ')';
          lit.style.clipPath = 'inset(0 ' + (100 - p * 100) + '% 0 0)';
          word.append(fill, lit);
        }
        return [word, ' '];
      }));
    });
    document.head.append(Object.assign(document.createElement('style'), { id: 'siteStyle', textContent: '#count { visibility: hidden !important; } #bar { transform: scaleX(.38) !important; }' }));
    real.after(copy);
    real.style.display = 'none';
    window.siteShot = { singer: document.getElementById('singer').textContent, song: document.getElementById('song').textContent };
    document.getElementById('singer').textContent = 'Auntie Rosa & Kev';
    document.getElementById('song').textContent = 'Total Eclipse of the Fridge, Bonnie Tyrant';
    document.getElementById('full').style.visibility = 'hidden';
    return 1;
  })()`);
  // On the site, the QR code is the owner's joke (2026-12-03), not a party's address.
  await tv.js(`import('/uqr.js').then((m) => { const qr = document.getElementById('qr'); window.siteShot.qr = qr.innerHTML; qr.innerHTML = m.renderSVG('${SITE_QR}', { border: 4, whiteColor: 'none' }); return 1; })`);
  await tv.shot('site-tv');
  await tv.js(`(() => {
    const [real, copy] = document.querySelectorAll('#lyrics');
    copy.remove();
    document.getElementById('siteStyle').remove();
    document.getElementById('qr').innerHTML = window.siteShot.qr;
    real.style.display = '';
    document.getElementById('singer').textContent = window.siteShot.singer;
    document.getElementById('song').textContent = window.siteShot.song;
    document.getElementById('full').style.visibility = '';
    return 1;
  })()`);
  await admin.shot('admin-duet');
  // The song's first lines are sung by one singer, and the other sings later. Skip ahead by speeding up nothing: just listen.
  const heard = {};
  for (let i = 0; i < 1100 && Object.keys(heard).length < 2; i++) {
    const now = await tv.js(`(() => { const rows = [...document.querySelectorAll('#lyrics .current')]; const lit = rows.filter((r) => [...r.querySelectorAll('.lit')].some((x) => { const p = 100 - parseFloat(x.style.clipPath.split(' ')[1] ?? '100'); return p > 20 && p < 80; })); return rows.length === 1 && lit.length === 1 ? { part: lit[0].dataset.part } : null; })()`);
    if (now && (now.part === '0' || now.part === '1')) {
      (heard[now.part] ??= []).push(await admin.js(`[...window.gains].map((g) => g.value)`));
    }
    await sleep(100);
  }
  console.log('volumes heard, as [main, backing vocals, lead] by singer:', JSON.stringify(Object.fromEntries(Object.entries(heard).map(([k, v]) => [k, v.at(-1).map((x) => +x.toFixed(3))]))));
  const lead = (part) => heard[part].at(-1)[2]; // set in this order: volume, backing vocals, lead
  if (heard[0]) assert.ok(Math.abs(lead(0) - 0.8) < 0.05, `singer 1 at 80%: ${lead(0)}`);
  if (heard[1]) assert.ok(lead(1) < 0.05, `singer 2 muted: ${lead(1)}`);
  assert.equal(Object.keys(heard).length, 2, 'heard both singers alone');
  // The guide stays for the whole song, so it's still there after 30 seconds.
  await admin.until(`(([m, s]) => m * 60 + s > 32)(document.getElementById('clock').textContent.split(' ')[0].split(':').map(Number))`, 40000);
  assert.ok(await tv.js(`document.getElementById('guide').getBoundingClientRect().width > 0`), 'the guide is still there');
  // It also counts down after a long break, in the colour of whoever sings next. Here that's the second singer.
  await tv.js(`(() => { const real = window.fetch; window.fetch = async (u, o) => { const r = await real(u, o); if (!String(u).endsWith('lyrics.json')) return r; const d = await r.json(), end = d.lines[0].e; d.lines = d.lines.filter((l, i) => !i || (l.t > end + 12 && l.who === 1)); window.cut = d.lines.length; return new Response(JSON.stringify(d)); }; })()`);
  await admin.click(`document.getElementById('restart')`);
  await tv.until(`window.cut > 1 && !document.getElementById('count').hidden`, 20000);
  await tv.until(`document.getElementById('count').hidden`, 60000); // the first line is being sung
  assert.equal(await tv.js(`getComputedStyle(document.getElementById('count')).display`), 'none', 'no empty box is left on screen');
  await tv.until(`!document.getElementById('count').hidden`, 20000);
  const gap = await bar();
  const second = await tv.js(`(() => { const s = document.querySelectorAll('#guide .box'); return getComputedStyle(s[1]).backgroundColor; })()`);
  assert.ok(Number(gap.text.replace('Sing in ', '')) > 8 && gap.row < 1 && gap.inside && gap.full > 0.8 && gap.colour === second && gap.clear > 0, `countdown after a break: ${JSON.stringify(gap)}`);
  console.log('after a break:', gap.text, 'seconds, bar at', gap.full.toFixed(2));
  await sleep(1500);
  await tv.shot('tv-gap');
  // Paused is in exactly the same box.
  await admin.click(`document.getElementById('play')`);
  await tv.until(`document.getElementById('count').textContent === 'Paused'`);
  const paused = await bar();
  assert.ok(paused.where === gap.where && paused.full === 1 && paused.font && paused.centred < 2, `paused: ${JSON.stringify(paused)} and ${gap.where}`);
  await tv.shot('tv-paused');
  await admin.click(`document.getElementById('play')`);
  await tv.until(`document.getElementById('count').textContent !== 'Paused'`);

  // Reloading admin stops the sound until the next click there. The settings stay.
  await admin.cdp('Page.reload');
  await admin.until(`document.getElementById('phase').textContent.startsWith('The sound is off') && document.getElementById('volume').value === '60' && document.getElementById('lead1').value === '80'`);
  assert.equal(await admin.js(`document.getElementById('soundState').getAttribute('aria-label')`), 'Sound off');
  await admin.shot('admin-sound-off');
  await admin.click(`document.getElementById('soundHere')`);
  await admin.until(`document.getElementById('phase').textContent === 'Playing'`, 20000);
  // Reloading the TV needs no click. It shows the song again by itself.
  await tv.cdp('Page.reload');
  await tv.until(`document.getElementById('singer').textContent === 'Nonna' && !document.getElementById('start')`, 15000);
  // Any number of TVs can show the party.
  const tv2 = await page(`${BASE}/tv#key=${KEY}`, 1280, 720);
  await admin.until(`document.getElementById('tvState').getAttribute('aria-label') === '2 TVs open'`);
  await tv2.until(`document.getElementById('singer').textContent === 'Nonna'`, 15000);
  await tv2.cdp('Page.close');
  await admin.until(`document.getElementById('tvState').getAttribute('aria-label') === 'TV open'`);
  // Another admin window can take the sound, and this one can take it back.
  const admin2 = await page(`${BASE}/admin#key=${KEY}`, 1280, 800);
  await admin2.cdp('Page.bringToFront');
  await admin2.until(`!document.getElementById('soundHere').hidden && document.getElementById('soundHere').textContent === 'Turn on the sound'`);
  await admin2.click(`document.getElementById('soundHere')`);
  await admin.until(`document.getElementById('soundState').getAttribute('aria-label') === 'Sound is in another admin window' && document.getElementById('soundHere').textContent === 'Play the sound here'`);
  await admin2.until(`document.getElementById('phase').textContent === 'Playing'`, 20000);
  await admin2.cdp('Page.close');
  await admin.cdp('Page.bringToFront');
  await admin.click(`document.getElementById('soundHere')`);
  await admin.until(`document.getElementById('phase').textContent === 'Playing' && document.getElementById('soundState').getAttribute('aria-label') === 'Sound on, from this computer'`, 20000);

  // Adding from the list also asks for a name. Cancel adds nothing, and spaces aren't a name.
  await admin.cdp('Page.bringToFront');
  assert.equal(await admin.js(`document.getElementById('name')`), null, 'the old name box is gone');
  await admin.until(`document.querySelectorAll('#songs li').length === 5`);
  const queued = await admin.js(`document.querySelectorAll('#queue li').length`);
  await tab(admin, 'songs');
  const asking = `document.getElementById('ask').open`, addNow = `document.querySelector('#askForm .primary')`;
  await admin.click(btn('Add: Respect'));
  await admin.until(asking);
  assert.equal(await admin.js(`document.activeElement.id`), 'askName', 'ready to type');
  assert.match(await admin.text('askSong'), /^Respect/);
  await admin.click(`document.getElementById('askCancel')`);
  await admin.until(`!${asking}`);
  await admin.click(btn('Add: Respect'));
  await admin.type('#askName', '   ');
  await admin.click(addNow);
  await sleep(300);
  assert.ok(await admin.js(asking), 'spaces are not a name');
  assert.equal(await admin.js(`document.querySelectorAll('#queue li').length`), queued, 'nothing added yet');
  await admin.js(`document.getElementById('askName').value = ''`);
  await admin.type('#askName', 'Zoe');
  await admin.shot('admin-ask');
  await admin.click(addNow);
  await admin.until(`!${asking} && document.getElementById('queue').textContent.includes('Zoe')`);
  await admin.click(btn('Add: Respect'));
  await admin.until(asking);
  assert.equal(await admin.js(`document.getElementById('askName').value`), '', 'it asks again each time');
  await admin.click(`document.getElementById('askCancel')`);
  // A guest adds a song for a friend, in another colour. It doesn't change their own.
  // Lists are views of the song catalogue. Make one, add songs with Lists, then hide it from guests.
  const chip = (name) => `[...document.querySelectorAll('#chips button')].find((b) => b.textContent === '${name}')`;
  await admin.click(`document.getElementById('newListOpen')`);
  await admin.type('#newList', 'Our party');
  await admin.click(`document.querySelector('#newListForm .primary')`);
  await admin.until(`!document.getElementById('listBar').hidden && document.getElementById('listName').value === 'Our party' && document.getElementById('songs').textContent.includes('This list is empty')`);
  await admin.click(chip('All songs'));
  await admin.until(`document.getElementById('listBar').hidden`);
  await admin.click(btn('Lists: Respect'));
  await admin.until(`document.getElementById('pick').open`);
  await admin.click(`[...document.querySelectorAll('#pickLists label')].find((l) => l.textContent === 'Our party')`);
  await admin.until(`[...document.querySelectorAll('#pickLists label')].find((l) => l.textContent === 'Our party').firstChild.checked`);
  await admin.click(`document.getElementById('pickDone')`);
  await admin.click(btn('Lists: Bohemian'));
  await admin.until(`document.getElementById('pick').open`);
  await admin.click(`[...document.querySelectorAll('#pickLists label')].find((l) => l.textContent === 'Our party')`);
  await admin.until(`[...document.querySelectorAll('#pickLists input')].filter((b) => b.checked).map((b) => b.parentNode.textContent).join() === 'Canada,UK,Our party'`);
  await admin.shot('admin-pick');
  await admin.click(`document.getElementById('pickDone')`);
  await admin.click(chip('Our party'));
  await admin.until(`document.querySelectorAll('#songs li').length === 2 && document.getElementById('listInfo').textContent === '2 songs'`);
  await phone.until(`!!${chip('Our party')}`);
  await admin.shot('admin-list');
  await admin.click(btn('Remove from Our party: Respect'));
  await admin.until(`document.querySelectorAll('#songs li').length === 1`);
  await admin.click(`document.getElementById('listHidden')`);
  await phone.until(`!${chip('Our party')}`);
  await admin.click(`document.getElementById('listDelete')`);
  assert.equal(await admin.text('listDelete'), 'Click again to delete');
  await admin.click(`document.getElementById('listDelete')`);
  await admin.until(`!${chip('Our party')} && document.getElementById('listBar').hidden && document.querySelectorAll('#songs li').length === 5`);
  await tab(admin, 'live');
  await admin.click(`document.querySelector('[data-mode="open"]')`);
  await admin.until(`document.querySelector('[data-mode="open"]').getAttribute('aria-pressed') === 'true'`);
  await phone.cdp('Page.bringToFront');
  await phone.until(`document.getElementById('closed').hidden`);
  await sleep(300);
  await phone.click(`document.getElementById('tabAdd')`);
  await phone.click(btn('Add: Bohemian'));
  assert.equal(await phone.text('askGo'), 'Add song');
  await phone.js(`document.getElementById('askName').value = ' '; 1`);
  await phone.click(`document.getElementById('askGo')`);
  await sleep(200);
  assert.ok(await phone.js(`document.getElementById('ask').open`), 'spaces are not a name');
  await phone.js(`document.getElementById('askName').value = 'Ann'; document.activeElement.blur(); document.getElementById('askName').focus(); 1`);
  await phone.cdp('Input.insertText', { text: 'Luca' }); // replaces the name
  await phone.click(`document.querySelector('#askForm [aria-label="Green"]')`);
  assert.ok((await sheet()).startsWith('true,Luca,3'));
  await phone.shot('phone-friend');
  // The connection is gone when they press Add song: the page says the song waits, connects again at once and sends it.
  // On a short phone too the message is above the buttons, never over them, and all three are in view (#255).
  await phone.cdp('Emulation.setDeviceMetricsOverride', { width: 360, height: 640, deviceScaleFactor: 1, mobile: true });
  assert.deepEqual(await phone.js(`(() => {
    const own = Object.getOwnPropertyDescriptor(WebSocket.prototype, 'readyState');
    let gone;
    Object.defineProperty(WebSocket.prototype, 'readyState', { configurable: true, get() { gone ??= this; return this === gone ? WebSocket.CLOSED : own.get.call(this); } });
    document.getElementById('askGo').click();
    gone.onclose = gone.onmessage = null;
    gone.close();
    const [said, no, yes] = ['status', 'askCancel', 'askGo'].map((id) => document.getElementById(id).getBoundingClientRect());
    return [document.getElementById('status').textContent, said.bottom <= Math.min(no.top, yes.top), said.top >= 0 && Math.max(no.bottom, yes.bottom) <= innerHeight];
  })()`), ['Reconnecting… your song will be added automatically.', true, true]);
  await phone.until(`!document.getElementById('ask').open && document.getElementById('status').textContent.endsWith('is in the queue for Luca.')`);
  await phone.cdp('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await phone.until(`[...document.querySelectorAll('#queue li.mine')].some((l) => l.textContent.includes('Luca') && l.querySelector('button') && l.style.getPropertyValue('--c') === '#7bcb5b')`);
  assert.equal(await look(), '#ff8463', 'their own colour stays');
  await admin.until(`document.getElementById('queue').innerHTML.includes('#7bcb5b')`);
  await phone.shot('phone-full');
  await phone.click(`document.getElementById('tabAdd')`);
  await phone.click(btn('Add: Bohemian'));
  assert.equal(await sheet(), 'true,Ann,0,askGo', 'it starts again with their own name and colour');
  await phone.click(`document.getElementById('askCancel')`);
  // They can change their own name and colour. Cancel puts everything back.
  await phone.click(`document.getElementById('me')`);
  await phone.click(`document.querySelector('#join [aria-label="Blue"]')`);
  assert.equal(await look(), '#8fb4ff');
  await phone.click(`document.getElementById('joinCancel')`);
  assert.equal(await look(), '#ff8463');
  await phone.click(`document.getElementById('me')`);
  await phone.js(`document.getElementById('name').value = ''; 1`);
  await phone.type('#name', 'Annabella Wwwwwwwwwwwwww');
  await phone.click(`document.querySelector('#join [aria-label="Blue"]')`);
  await phone.click(`document.getElementById('joinGo')`);
  await admin.until(`document.getElementById('askSingers').dataset.all?.includes('Annabella')`);
  assert.equal(await look(), '#8fb4ff');
  // Phones search the host's music folder too, as they type.
  assert.equal(await phone.js(`document.getElementById('q').placeholder`), 'Song or artist');
  const host2 = new WebSocket(`${BASE.replace('http', 'ws')}/api/party`);
  await new Promise((r) => { host2.onopen = r; });
  host2.send(JSON.stringify({ type: 'hello', role: 'admin', key: KEY }));
  host2.send(JSON.stringify({ type: 'set', folder: 'C:/Music' }));
  await phone.click(`document.getElementById('tabAdd')`);
  await sleep(300); // the phone hears that the folder is set
  await phone.type('#q', 'zombie');
  await phone.until(`!document.getElementById('folder').hidden && document.querySelector('#files li button')?.textContent === 'Make it' && document.getElementById('files').textContent.includes('The Cranberries')`);
  await phone.shot('phone-music-folder');
  // Nothing saved matches: the line names the extra search button only while it shows, else the music folder (#188).
  const noMatch = async (on, line) => {
    host2.send(JSON.stringify({ type: 'set', ...on }));
    // Typing redraws the line, so it is typed again until the phone has heard the change.
    await phone.until(`document.getElementById('q').dispatchEvent(new Event('input')) && document.getElementById('songs').textContent === ${JSON.stringify(line)}`);
  };
  await noMatch({}, 'No saved songs match. Search externally to make a new one.');
  await noMatch({ banana: false }, 'No saved songs match. Try the host’s music folder below.');
  await noMatch({ folder: '' }, 'No saved songs match.');
  await noMatch({ banana: true, folder: 'C:/Music' }, 'No saved songs match. Search externally to make a new one.');
  await phone.js(`document.getElementById('q').value = 'ripe'; document.getElementById('q').dispatchEvent(new Event('input')); 1`);
  await phone.until(`document.getElementById('files').textContent.includes('0:20, from Banana crate')`);
  host2.send(JSON.stringify({ type: 'set', folder: '' }));
  host2.close();
  // With nothing typed, phones can look through the host's store a page at a time.
  await phone.js(`document.getElementById('q').value = ''; document.getElementById('q').dispatchEvent(new Event('input')); 1`);
  // Only the store now: the music folder's Browse went with the folder (waited for, or it redraws the list mid-click).
  await phone.until(`document.getElementById('folderTitle').textContent === 'Look through the host’s songs' && !document.getElementById('files').textContent.includes('The Cranberries') && document.querySelectorAll('#files li').length === 1`);
  await phone.click(btn('Browse Hello'));
  await phone.until(`document.querySelectorAll('#files li').length === 5 && document.querySelector('#files li').textContent.startsWith('Hello, page 1')`);
  await phone.click(`[...document.querySelectorAll('#files button')].find((b) => b.textContent === 'Next')`);
  await phone.until(`document.querySelectorAll('#files li').length === 2 && document.getElementById('files').textContent.includes('Respect')`);
  await phone.shot('phone-browse');
  await phone.type('#q', 'zo');
  await phone.until(`document.getElementById('folder').hidden`);
  await phone.js(`document.getElementById('q').value = ''; document.getElementById('q').dispatchEvent(new Event('input')); 1`);
  await phone.until(`document.querySelectorAll('#files li').length === 1 && ${btn('Browse Hello')}`);
  await phone.click(`document.getElementById('tabQueue')`);
  // Searching from a phone. The button appears after typing. Saved songs come first, then other versions underneath.
  assert.equal(await phone.js(`getComputedStyle(document.getElementById('go')).display`), 'none');
  await phone.click(`document.getElementById('tabAdd')`);
  assert.equal(await phone.text('songsTitle'), 'Ready to sing');
  await phone.type('#q', 'respect');
  assert.equal(await phone.text('songsTitle'), 'In the database');
  assert.equal(await phone.js(`[...document.querySelectorAll('#songs li button')].filter((b) => b.textContent === 'Add').length`), 1); // beside the add-on's Peel
  await phone.click(`document.getElementById('go')`);
  await phone.until(`document.querySelectorAll('#results li').length === 2`);
  assert.equal(await phone.text('foundTitle'), 'Other versions');
  assert.ok(!(await phone.text('results')).includes('Respect'), 'a saved song is only listed once');
  assert.ok(await phone.js(`document.getElementById('songs').getBoundingClientRect().bottom < document.getElementById('go').getBoundingClientRect().top && document.getElementById('go').getBoundingClientRect().bottom < document.getElementById('found').getBoundingClientRect().top`), 'saved songs, the button, then other versions');
  await phone.js(`scrollTo(0, 0)`);
  await phone.shot('phone-versions');
  await phone.js(`document.getElementById('q').value = ''; document.getElementById('q').dispatchEvent(new Event('input')); 1`);
  assert.ok(await phone.js(`document.getElementById('found').hidden && document.getElementById('go').hidden`), 'clearing the search clears the results');
  await sleep(1600);
  await phone.type('#q', 'new song');
  await phone.click(`document.getElementById('go')`);
  await phone.until(`document.querySelectorAll('#results li').length === 2`);
  assert.equal(await phone.text('foundTitle'), 'Found externally');
  await phone.shot('phone-external');
  for (const p of [phone, admin]) assert.ok(!new RegExp('you' + 'tube', 'i').test(await p.js(`document.body.innerHTML`).then((h) => h.replace(/<script[\s\S]*?<\/script>/g, ''))), 'no mention of the banana tree');
  // Nothing is cut off on small phones, in any view.
  for (const width of [320, 390]) {
    await phone.cdp('Emulation.setDeviceMetricsOverride', { width, height: width === 320 ? 568 : 844, deviceScaleFactor: 1, mobile: true });
    for (const view of ['tabAdd', 'tabQueue', 'me']) {
      await phone.click(`document.getElementById('${view}')`);
      await sleep(150);
      assert.equal(await phone.overflow(), 0, `${view} fits at ${width}px`);
      if (width === 320) await phone.shot(`phone-320-${view}`);
      if (view === 'me') await phone.click(`document.getElementById('joinCancel')`);
    }
    await phone.click(`document.getElementById('tabAdd')`);
    await phone.click(btn('Make it: A New'));
    const fits = await phone.js(`(() => { const d = document.getElementById('ask'), r = d.getBoundingClientRect(); return { sides: [r.left, innerWidth - r.right, r.top, innerHeight - r.bottom], wide: d.scrollWidth - d.clientWidth, taps: Math.min(...[...d.querySelectorAll('input, button')].flatMap((b) => [b.offsetWidth, b.offsetHeight])) }; })()`);
    assert.ok(fits.sides.every((n) => n >= 0) && fits.wide <= 0 && fits.taps >= 36, `the window fits at ${width}px: ${JSON.stringify(fits)}`);
    if (width === 320) await phone.shot('phone-320-ask');
    await phone.click(`document.getElementById('askCancel')`);
  }
  // Nothing is hidden behind the bottom bar, and the name and colour survive a reload.
  await phone.js(`scrollTo(0, document.body.scrollHeight)`);
  await sleep(200);
  assert.ok(await phone.js(`[...document.querySelectorAll('#songs li')].at(-1).getBoundingClientRect().bottom < document.querySelector('nav').getBoundingClientRect().top`), 'the last song is clear of the bottom bar');
  await phone.cdp('Page.reload');
  await phone.until(`!document.getElementById('app').hidden && document.getElementById('me').textContent.includes('Annabella')`);
  assert.equal(await look(), '#8fb4ff');
  await admin.cdp('Page.bringToFront');
  // Both windows fit on a phone.
  await admin.cdp('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await admin.click(`document.getElementById('openFind')`);
  await admin.until(`document.getElementById('find').open`);
  const small = await admin.js(`(() => { const r = document.getElementById('find').getBoundingClientRect(); return [r.left, innerWidth - r.right, r.top, innerHeight - r.bottom]; })()`);
  assert.ok(small.every((n) => n >= 0), `the search window fits a phone: ${small}`);
  await admin.click(`document.getElementById('closeFind')`);
  await admin.until(`!document.getElementById('find').open`);

  // An add-on may give guests more to do: their page gets a More tab with its card, in OpenSing's own look. A press
  // goes to the helper's add-on, and its answer comes back to that phone.
  helper.addEventListener('message', (e) => {
    const m = JSON.parse(e.data);
    if (m.type === 'guest' && !m.page && !('pin' in m)) helper.send(JSON.stringify({ type: 'guestDone', rid: m.rid, addon: m.addon, ok: true, text: `${m.name} cheers for ${m.values.for}!`, ...(m.values.for === 'Pay' && { link: 'https://pay.example/c?x=1' }) }));
  });
  await phone.until(`!document.getElementById('tabMore').hidden`);
  await phone.click(`document.getElementById('tabMore')`);
  assert.match(await phone.js(`document.getElementById('viewMore').innerText`), /Cheer[\s\S]*Cheer for whoever is singing\.[\s\S]*Who for/);
  await phone.type('#viewMore input', 'Nonna');
  await phone.click(`[...document.querySelectorAll('#viewMore button')].find((b) => b.textContent === 'Cheer')`);
  await phone.until(`/ cheers for Nonna!$/.test(document.getElementById('said-vote').textContent)`);
  assert.equal(await phone.overflow(), 0, 'the More tab fits a phone');
  await phone.shot('phone-more');
  // An answer with a page to open: the guest sees which site, and opens it in a tab of its own.
  await phone.js(`document.querySelector('#viewMore input').value = ''; 1`);
  await phone.type('#viewMore input', 'Pay');
  await phone.click(`[...document.querySelectorAll('#viewMore button')].find((b) => b.textContent === 'Cheer')`);
  await phone.until(`document.getElementById('out').open`);
  assert.deepEqual(await phone.js(`(({ textContent, href, target, rel }) => [textContent, href, target, rel])(document.getElementById('outGo'))`), ['Open pay.example', 'https://pay.example/c?x=1', '_blank', 'noopener noreferrer']);
  assert.equal(await phone.overflow(), 0, 'it fits a phone');
  assert.equal(await phone.text('said-vote'), '', 'and its card isn’t waiting any more');
  await phone.shot('phone-link');
  await phone.click(`document.getElementById('outNo')`);
  await phone.until(`!document.getElementById('out').open`);
  await phone.js(`document.querySelector('#viewMore input').value = 'Nonna'; 1`); // as before, for what follows
  // A card behind a PIN shows its title and note and a box for it, until the right one is typed.
  const pinCard = `[...document.querySelectorAll('#viewMore section')].find((s) => s.querySelector('h2').textContent === 'Bar')`;
  assert.match(await phone.js(`${pinCard}.innerText`), /^Bar\s+For whoever is behind the bar\.\s+PIN\s+Open$/);
  assert.deepEqual(await phone.js(`(() => { const i = ${pinCard}.querySelector('input'); return [i.type, i.inputMode]; })()`), ['password', 'numeric']);
  const typePin = (pin) => phone.js(`(() => { const s = ${pinCard}; s.querySelector('input').value = '${pin}'; s.querySelector('button').click(); })()`);
  await typePin('1111');
  await phone.until(`document.getElementById('said-bar').textContent === 'That isn’t the PIN.'`);
  assert.equal(await phone.js(`${pinCard}.querySelector('input').value`), '', 'ready for another try');
  await phone.shot('phone-pin');
  await typePin('2468');
  await phone.until(`${pinCard}.innerText.includes('Served') && ${pinCard}.innerText.includes('Order number') && !${pinCard}.innerText.includes('PIN')`);
  assert.equal(await phone.js(`document.querySelector('#viewMore input').value`), 'Nonna', 'what was typed on the other card stays');
  await phone.click(`document.getElementById('tabAdd')`);

  // Add-ons also sit inside the pages. Asking for a song has the add-on's extra field and one more colour to choose,
  // and the host sees what was filled in on that song in the queue.
  await phone.click(btn('Add: Respect'));
  await phone.until(`document.getElementById('ask').open && document.querySelectorAll('#askForm .colours input').length === 7`);
  assert.equal(await phone.js(`document.querySelector('#askMore label').textContent`), 'A note for the host');
  await phone.js(`document.querySelectorAll('#askForm .colours input')[6].click(); 1`);
  // Filled in for the singer: another name, another answer, but never over what the guest typed.
  const forWhom = (name) => phone.js(`(() => { const b = document.getElementById('askName'); b.value = '${name}'; b.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  const mySelf = await phone.js(`document.getElementById('askName').value`), noted = `document.querySelector('#askMore input').value`;
  await phone.js(`(() => { const b = document.getElementById('askName'); b.value = 'Nonna'; b.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await phone.until(`${noted} === 'The usual for Respect'`);
  // Leaving the name field to tap Add song fires change just before the form reads the note.
  assert.equal(await phone.js(`document.getElementById('askName').dispatchEvent(new Event('change', { bubbles: true })); ${noted}`),
    'The usual for Respect', 'the filled-in note survives the tap');
  await phone.js(`(() => { const b = document.getElementById('askName'); b.value = 'N'; b.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  assert.equal(await phone.js(noted), '', 'gone as soon as another name is typed');
  await forWhom(mySelf);
  await phone.until(`${noted} === ''`);
  await phone.type('#askMore input', 'For my nonna');
  await forWhom('Nonna');
  await sleep(500);
  assert.equal(await phone.js(noted), 'For my nonna');
  await forWhom(mySelf);
  await phone.shot('phone-ask-more');
  await phone.click(`document.getElementById('askGo')`);
  await tab(admin, 'live');
  await admin.until(`[...document.querySelectorAll('#queue li, #pending li')].some((li) => li.textContent.includes('A note for the host: For my nonna'))`);
  assert.equal(await admin.js(`getComputedStyle([...document.querySelectorAll('#queue li, #pending li')].find((li) => li.textContent.includes('For my nonna'))).getPropertyValue('--c').trim()`), '#ff4fa3', 'in the add-on’s colour');
  // The add-on's request gate sent it to the host, who sees why on it; the Requests line says it may.
  assert.equal(await admin.js(`document.getElementById('requestsText').textContent`), 'Songs go straight into the queue. Hello may send some to you first.');
  assert.match(await admin.js(`document.querySelector('#pending li').textContent`), /Wants to sing this · hello asked for your OK · A note for the host: For my nonna/);
  await admin.click(`document.querySelector('#pending li button.primary')`);
  await admin.until(`!document.querySelectorAll('#pending li').length && [...document.querySelectorAll('#queue li')].some((li) => li.textContent.includes('For my nonna'))`);
  // An add-on asks the host to move a song (opensing.move_queue with ask): a row to accept or turn down, with the others.
  const askMove = async () => {
    const qid = Number(await admin.js(`document.querySelector('#queue li:last-child').dataset.qid`));
    const r = await fetch(`${BASE}/api/queue/hello`, { method: 'POST', headers: { Authorization: `Bearer ${KEY}` }, body: JSON.stringify({ qid, to: 0, ask: true }) });
    assert.equal(r.status, 200);
    await admin.until(`document.querySelector('#pending li')?.textContent.includes('Hello asks to move')`);
  };
  await askMove();
  assert.deepEqual(await admin.js(`[...document.querySelectorAll('#pending li button')].map((b) => b.textContent)`), ['Accept', 'Turn down']);
  assert.equal(await admin.js(`document.getElementById('liveCount').textContent`), '1', 'counted with what the host has to answer');
  await admin.shot('admin-move-asked');
  await admin.click(`[...document.querySelectorAll('#pending li button')].find((b) => b.textContent === 'Turn down')`);
  await admin.until(`!document.querySelectorAll('#pending li').length`);
  assert.ok(!(await admin.js(`document.getElementById('queue').textContent`)).includes('Moved by Hello'), 'turned down: nothing moved');
  await askMove();
  await admin.click(`document.querySelector('#pending li button.primary')`);
  await admin.until(`!document.querySelectorAll('#pending li').length && document.querySelector('#queue li').textContent.includes('Moved by Hello')`);

  // The places for the host and for everybody. On the guests' phones each waiting song has the add-on's Vote button;
  // in admin each has its Star button, and the Live tab has its card. What it shows reaches the guests' page, the TV
  // and the host's card.
  await phone.click(`document.getElementById('tabQueue')`);
  await phone.until(`[...document.querySelectorAll('#queue button')].some((b) => b.textContent === 'Vote')`);
  await phone.shot('phone-queue-vote');
  await phone.click(`document.getElementById('tabAdd')`);
  await phone.until(`[...document.querySelectorAll('#songs button')].some((b) => b.textContent === 'Peel')`); // and a Peel button on each saved song
  assert.equal(await phone.overflow(), 0, 'the saved songs fit a phone with an add-on’s button');
  await admin.until(`[...document.querySelectorAll('#songs button')].some((b) => b.textContent === 'Peel') && [...document.querySelectorAll('#history button')].some((b) => b.textContent === 'Peel')`);
  await admin.until(`[...document.querySelectorAll('#queue button')].some((b) => b.textContent === 'Star') && document.querySelector('#hostCards h3')?.textContent === 'Announce'`);
  await admin.js(`(() => { const f = document.querySelector('#hostCards form'); f.elements.say.value = 'The bar is open'; f.querySelector('.primary').click(); })()`);
  await sleep(500);
  helper.send(JSON.stringify({ type: 'show', addon: 'hello', where: 'guests', text: 'The bar is open' }));
  helper.send(JSON.stringify({ type: 'show', addon: 'hello', where: 'tv', text: 'Votes\nNonna 3\nLuca 1' }));
  helper.send(JSON.stringify({ type: 'show', addon: 'hello', where: 'host', text: 'Announced to 1 guest.' }));
  await phone.until(`!document.getElementById('news').hidden && document.getElementById('news').textContent === 'The bar is open'`);
  await tv.until(`!document.getElementById('extra').hidden && document.getElementById('extra').innerText.includes('Nonna 3')`);
  await admin.until(`document.getElementById('hostSaid-hello').textContent === 'Announced to 1 guest.'`);
  assert.equal(await phone.overflow(), 0, 'the news fits a phone');
  await phone.shot('phone-news');
  await tv.shot('tv-extra');
  await admin.js(`document.getElementById('hostCards').scrollIntoView(); 1`);
  await admin.shot('admin-host-card');
  // A pair of actions is drawn in the app's own controls (#213): with words of their own (card two), a choice of the
  // two; labelled Off and On (card three), the switch. Either starts on, then shows the side its add-on says.
  const chosen = `document.querySelector('[data-switch="two"] [aria-pressed="true"]')?.textContent`;
  assert.equal(await admin.js(chosen), 'Switch on', 'a choice starts on');
  assert.equal(await admin.js(`document.querySelector('[data-switch="three"]')?.matches('input.switch:checked')`), true, 'Off and On are the switch, on');
  helper.send(JSON.stringify({ type: 'show', addon: 'two', where: 'switch', text: 'off' }));
  helper.send(JSON.stringify({ type: 'show', addon: 'three', where: 'switch', text: 'off' }));
  await admin.until(`${chosen} === 'Switch off' && !document.querySelector('[data-switch="three"]').checked`);
  assert.equal(await admin.js(`[...document.querySelectorAll('#hostCards button')].filter((b) => /^Switch (on|off)$/.test(b.textContent) && !b.closest('[data-switch]')).length`), 2, 'the pairs take the place of their buttons');
  // A crowd of add-ons: OpenSing lays out every place they share, so however many there are and however much they
  // say, their parts keep apart from each other and stay inside the page. The TV cuts what doesn't fit.
  const crowd = ['hello', 'two', 'three', 'four', 'five'];
  const lots = 'A long line that an add-on wrote without thinking about anybody else. '.repeat(4);
  for (const addon of crowd) for (const where of ['guests', 'tv', 'host', 'more']) helper.send(JSON.stringify({ type: 'show', addon, where, text: `${addon}\n${lots}\n3\n4\n5\n6` }));
  const apart = (p, parts, frame) => p.js(`(() => {
    const r = [...document.querySelectorAll(${JSON.stringify(parts)})].filter((e) => e.checkVisibility()).map((e) => e.getBoundingClientRect());
    const f = ${frame ? `document.querySelector(${JSON.stringify(frame)}).getBoundingClientRect()` : '{ left: 0, top: -1e9, right: innerWidth, bottom: 1e9 }'};
    const clash = r.some((a, i) => r.some((b, j) => j > i && a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1));
    const out = r.some((a) => a.left < f.left - 1 || a.right > f.right + 1 || a.top < f.top - 1 || a.bottom > f.bottom + 1);
    return { parts: r.length, clash, out };
  })()`);
  await tv.until(`document.querySelectorAll('#extra div').length === 3`);
  await admin.until(`document.getElementById('hostSaid-four')?.textContent.includes('four')`);
  await phone.until(`document.querySelectorAll('#news div').length === 4`);
  assert.deepEqual(await apart(admin, '#hostCards .hostCard, #hostCards .hostCard > *'.split(', ')[0]), { parts: 4, clash: false, out: false }, 'the host’s cards keep apart');
  assert.deepEqual(await apart(tv, '#extra, #join, #logo, #singer'), { parts: 4, clash: false, out: false }, 'the TV’s box stays clear of the join code and the logo');
  assert.ok(await tv.js(`(() => { const r = document.getElementById('extra').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight && r.right <= innerWidth; })()`), 'and on the screen');
  assert.deepEqual(await apart(phone, '#news div'), { parts: 4, clash: false, out: false }, 'the guests’ lines keep apart');
  assert.equal(await phone.overflow(), 0, 'a crowd of add-ons fits a phone');
  await tv.shot('tv-crowd');
  await admin.shot('admin-crowd');
  await phone.shot('phone-crowd');
  for (const addon of crowd) for (const where of ['guests', 'tv', 'host', 'more']) helper.send(JSON.stringify({ type: 'show', addon, where, text: '' }));
  await tv.until(`document.getElementById('extra').hidden`);

  // An add-on's way in: the TV and admin write the address the way the add-on asked, and the QR code opens the real one.
  helper.send(JSON.stringify({ type: 'join', addon: 'hello', url: 'https://party.example.com/tonight', shown: 'party.example.com' }));
  await tv.until(`document.getElementById('joinAt').textContent === 'party.example.com'`);
  await admin.until(`document.getElementById('joinAt').textContent === 'party.example.com'`);
  helper.send(JSON.stringify({ type: 'join', addon: 'hello', url: '' }));
  await tv.until(`document.getElementById('joinAt').textContent.startsWith('127.0.0.1')`);

  // A look from an add-on restyles the TV, logo and all, wherever the TV page is shown: there is no setting for it, the
  // TV wears it while the add-on is on. The join code stays: a look that hides it, or shrinks it too far, comes off
  // again, and the add-on's own row says why.
  const wear = (css, logo) => helper.send(JSON.stringify({ type: 'looks', looks: css ? [{ id: 'hello', from: 'Hello', css, logo }] : [] }));
  const lookSays = () => admin.js(`document.querySelector('#addonList details.addon').textContent`);
  wear('body { background: rgb(40, 0, 60) !important; } #logo { color: rgb(0, 255, 255); } #qr { background: #000; }', 'Neon Bar');
  await tv.until(`document.getElementById('logo').textContent === 'Neon Bar' && getComputedStyle(document.body).backgroundColor === 'rgb(40, 0, 60)'`);
  await sleep(7000); // long enough for the TV to have checked that the join code still shows
  assert.equal(await tv.text('logo'), 'Neon Bar', 'a look that leaves the join code alone stays on');
  assert.ok(await tv.js(`document.getElementById('qr').getBoundingClientRect().width > 40 && !document.querySelector('#qr svg')`), 'the QR code shows, drawn where the look can’t reach');
  assert.ok((await lookSays()).includes('The TV is wearing its look.'), 'the add-on’s row says so');
  await tv.shot('tv-look');
  // Admin's preview is the same page, small: it wears the look too. (So does a Chromecast, which shows that page.)
  await tab(admin, 'live');
  if (await admin.js(`!!document.querySelector('#screen iframe')`)) {
    await admin.until(`document.querySelector('#screen iframe').contentDocument.getElementById('logo')?.textContent === 'Neon Bar'`);
  }
  for (const [css, why] of [['#join { opacity: 0; }', 'hid the join code'], ['#qr { width: 20px !important; }', 'too small to scan']]) {
    wear(css);
    await tv.until(`document.getElementById('logo').textContent === 'OpenSing' && !document.getElementById('look').textContent`, 20000);
    await admin.until(`document.querySelector('#addonList details.addon').textContent.includes('${why}')`);
  }
  wear('#logo { color: rgb(1, 2, 3); }'); // the add-on was mended: it is tried again
  await tv.until(`getComputedStyle(document.getElementById('logo')).color === 'rgb(1, 2, 3)'`, 20000);
  // A language pack: a guest can choose it, the page says what it has in it and the rest in English, a sentence can't
  // drop OpenSing's name or bring anything but words, and without the pack the phone is back in English by itself.
  assert.equal(await phone.js(`document.getElementById('languageBox').hidden`), true, 'no packs, no menu');
  const texts = { ...JSON.parse(readFileSync(new URL('../addons/banana-language/addon.json', import.meta.url), 'utf8')).language.texts, 'guest.tab.queue': { text: `<img src=x> {n}${' banana'.repeat(250)}` } };
  helper.send(JSON.stringify({ type: 'language', code: 'en-x-banana', name: 'Banana 🍌', texts: Object.fromEntries(Object.entries(texts).map(([k, w]) => [k, w.text])) }));
  helper.send(JSON.stringify({ type: 'languages', codes: ['en-x-banana'] }));
  await phone.until(`[...document.getElementById('language').options].some((o) => o.value === 'en-x-banana')`);
  assert.equal(await phone.js(`document.getElementById('language').value`), 'en', 'an English phone stays in English');
  await phone.js(`document.getElementById('tabQueue').click()`);
  await phone.js(`(() => { document.getElementById('me').click(); const l = document.getElementById('language'); l.value = 'en-x-banana'; l.dispatchEvent(new Event('change')); })()`);
  await phone.until(`document.documentElement.lang === 'en-x-banana' && document.getElementById('tabQueue').textContent.startsWith('<img')`);
  assert.equal(await phone.js(`document.getElementById('viewQueue').hidden`), false, 'another language, the same tab');
  await phone.js(`document.getElementById('tabAdd').click()`);
  assert.equal(await phone.js(`document.querySelectorAll('img').length`), 0, 'a text is only words');
  assert.ok(await phone.js(`document.querySelector('nav').offsetHeight < 120 && document.querySelector('nav').scrollWidth <= innerWidth && document.getElementById('tabAdd').offsetWidth > 40`), 'a long one doesn’t cover the page');
  await phone.js(`document.getElementById('me').click()`);
  assert.deepEqual(await phone.js(`[document.querySelector('label[for=language]').textContent, document.getElementById('language').value, document.querySelector('h1').textContent]`), ['Tongue of the bunch', 'en-x-banana', 'OpenSing']);
  if (process.env.SHOTS) writeFileSync(`${process.env.SHOTS}/language.png`, Buffer.from((await phone.cdp('Page.captureScreenshot')).result.data, 'base64'));
  await phone.js(`document.getElementById('joinCancel').click()`);
  helper.send(JSON.stringify({ type: 'languages', codes: [] }));
  await phone.until(`document.documentElement.lang === 'en' && /^Queue/.test(document.getElementById('tabQueue').textContent) && document.getElementById('languageBox').hidden`);
  assert.deepEqual((await phone.js(`document.getElementById('app').textContent`)).match(/.{0,40}(monkey|, ripe|ripe banana|the bunch|Ba-na-na|by the peel|Grown by).{0,40}/gi), null, 'nothing on it stays in the old language');
  // An add-on's own page (opensing.page), here one that tries everything it shouldn't be able to do. What it reaches is
  // written down by a site of its own, on another port: nothing must arrive there, from it or from a look.
  const reached = [], elsewhere = 'http://127.0.0.1:8796';
  const site = createServer((req, res) => { reached.push(req.url); res.writeHead(200, { 'Access-Control-Allow-Origin': '*' }); res.end('hi'); });
  await new Promise((r) => { site.listen(8796, '127.0.0.1', r); });
  const nasty = `<style>@import url(${elsewhere}/css); body { background: url(${elsewhere}/background); }</style><img src="${elsewhere}/img"><p id="p">here</p><script src="${elsewhere}/js"></script><script>
    const tries = { parent: () => parent.document.title, key: () => parent.localStorage.length, own: () => localStorage.length, cookie: () => document.cookie, top: () => { top.location = '${elsewhere}/top'; }, popup: () => { if (!open('${elsewhere}/popup')) throw 0; },
      songs: async () => (await fetch('/api/songs')).status, fetch: () => fetch('${elsewhere}/fetch'), socket: () => new Promise((ok, no) => { const w = new WebSocket('${elsewhere.replace('http', 'ws')}/socket'); w.onopen = ok; w.onerror = no; }), rtc: () => new RTCPeerConnection() };
    (async () => { const got = []; for (const [k, f] of Object.entries(tries)) { try { await f(); got.push(k); } catch { /* as it should be */ } } opensing.on('data', (d) => { if (d === 'leave') location = '${elsewhere}/leave?' + got; }); opensing.on('party', (p) => { document.getElementById('p').textContent = p.waiting; }); opensing.send({ got }).then(() => {}, () => {}); addEventListener('pointerdown', () => opensing.send('tapped')); document.documentElement.style.height = '100%'; })();
  </script>`;
  const V = (c) => c.repeat(12);
  const heardPages = [];
  helper.addEventListener('message', (e) => {
    const m = JSON.parse(e.data);
    if (m.type !== 'guest' || !m.page) return;
    heardPages.push(m);
    helper.send(JSON.stringify({ type: 'pageDone', rid: m.rid, n: m.n, addon: m.addon, ok: true, data: m.data?.caught === undefined ? { hello: m.name ?? 'host' } : { best: m.data.caught, place: 1, record: true } })); // the game's as its add-on answers
  });
  const pagesOn = (...on) => helper.send(JSON.stringify({ type: 'pages', pages: on.map((where) => ({ id: 'hello', where, v: V('a'), title: 'Nasty', from: 'Hello', height: 200 })) }));
  for (const where of ['tv', 'guests', 'host']) helper.send(JSON.stringify({ type: 'page', id: 'hello', where, html: nasty + ' '.repeat(100_000), internet: false, v: V('a') }));
  pagesOn('tv', 'guests', 'host');
  for (const p of [tv, phone, admin]) await p.until(`document.querySelector('#pages iframe, #hostPages iframe')`);
  for (let i = 0; i < 100 && !['guests', 'host'].every((w) => heardPages.some((m) => m.page === w)); i++) await sleep(100);
  for (const w of ['guests', 'host']) assert.deepEqual(heardPages.find((m) => m.page === w)?.data, { got: [] }, `the ${w} page gets out nowhere`);
  assert.ok(heardPages.find((m) => m.page === 'guests').name && !heardPages.find((m) => m.page === 'host').name, 'the add-on is told which guest, and nothing for the host');
  assert.equal(heardPages.some((m) => m.page === 'tv'), false, 'a page on the TV only listens');
  assert.equal(await phone.js(`document.querySelector('#pages .addonPage h2').textContent`), 'Nasty', 'OpenSing draws its title');
  assert.equal(await phone.js(`(() => { try { return document.querySelector('#pages iframe').contentDocument === null; } catch { return true; } })()`), true, 'and the page around it is another site to it');
  await phone.js(`(() => { const was = WebSocket.prototype.send; WebSocket.prototype.send = function (x) { window.theSocket = this; return was.call(this, x); }; })()`);
  await phone.js(`document.getElementById('tabMore').click()`);
  await phone.cdp('Page.bringToFront');
  await phone.js(`document.querySelector('#pages iframe').scrollIntoView({ block: 'center' })`);
  await sleep(600); // more than the wait between two messages from a page, and drawn where it now is
  const middle = await phone.js(`(() => { const r = document.querySelector('#pages iframe').getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`);
  for (const type of ['mousePressed', 'mouseReleased']) await phone.cdp('Input.dispatchMouseEvent', { type, ...middle, button: 'left', clickCount: 1 });
  for (let i = 0; i < 50 && !heardPages.some((m) => m.data === 'tapped'); i++) await sleep(100);
  assert.ok(heardPages.some((m) => m.data === 'tapped'), 'a tap on a phone reaches the page');
  helper.send(JSON.stringify({ type: 'pageData', addon: 'hello', data: 'leave' }));
  wear(`#logo { background: url(${elsewhere}/look); } @font-face { font-family: X; src: url(${elsewhere}/font); } #song { font-family: X; } /* ${'x'.repeat(200_000)} */`, 'Long look'); // and longer than most messages may be
  await tv.until(`document.getElementById('logo').textContent === 'Long look'`);
  await sleep(1500);
  assert.deepEqual(reached, [], 'nothing left the pages');
  // Its address is only for who it is shown to, and only while the helper there now says it is on.
  const addressOf = async (p) => BASE + await p.js(`document.querySelector('#pages iframe').getAttribute('src')`);
  const opened = async (url) => { const r = await fetch(url); return { status: r.status, rules: r.headers.get('content-security-policy'), dns: r.headers.get('x-dns-prefetch-control') }; };
  const onPhone = await addressOf(phone), onTv = await addressOf(tv);
  assert.deepEqual([(await opened(onPhone)).status, (await opened(onPhone)).dns], [200, 'off']);
  assert.equal((await opened(onPhone.replace('/guests', '/host'))).status, 404, 'a guest can’t open the host’s page');
  assert.equal((await opened(`${BASE}/api/addon-page/hello/tv`)).status, 404);
  assert.equal(await phone.js('window.opener'), null);
  // What is for the host doesn't reach a phone, and a message nested too deep doesn't reach the helper.
  await phone.js(`(() => { window.gotPages = []; const was = JSON.parse; JSON.parse = (x, ...r) => { const m = was(x, ...r); if (m?.type === 'pageData' || m?.type === 'pageAnswer') gotPages.push(m); return m; }; })()`);
  helper.send(JSON.stringify({ type: 'pageData', addon: 'hello', where: 'host', data: 'for the host' }));
  helper.send(JSON.stringify({ type: 'pageData', addon: 'hello', where: 'guests', data: 'for the guests' }));
  await phone.until(`gotPages.length > 0`);
  assert.deepEqual(await phone.js(`gotPages.map((m) => m.data)`), ['for the guests']);
  const before = heardPages.length;
  await phone.js(`theSocket.send('{"type":"pageSend","addon":"hello","n":999,"data":' + '['.repeat(1500) + ']'.repeat(1500) + '}')`);
  await sleep(300);
  assert.equal(heardPages.length, before, 'too deep to send on');
  assert.deepEqual(await phone.js(`gotPages.at(-1).data`), { code: 'page.tooMuch' });
  assert.match((await opened(onTv)).rules, /^sandbox allow-scripts; default-src 'none';.*connect-src 'none'/);
  helper.send(JSON.stringify({ type: 'page', id: 'hello', where: 'tv', html: 'hi', internet: true, v: V('c') }));
  helper.send(JSON.stringify({ type: 'pages', pages: [{ id: 'hello', where: 'tv', v: V('c'), title: 'Net', from: 'Hello' }, { id: 'hello', where: 'host', v: V('d'), title: 'Never came', from: 'Hello' }] }));
  await tv.until(`document.querySelector('#pages iframe') && document.querySelector('#pages iframe').getAttribute('src') !== '${onTv.slice(BASE.length)}'`);
  const net = await opened(await addressOf(tv));
  assert.match(net.rules, /connect-src https: wss:/, 'one allowed the internet reaches secure addresses');
  assert.doesNotMatch(net.rules, /script-src[^;]*https/, 'but brings no code from there');
  assert.equal((await opened(onTv)).status, 404, 'the page it was before is gone');
  await admin.until(`!document.querySelector('#hostPages iframe')`); // listed, but the page itself never came
  pagesOn();
  for (const p of [tv, phone, admin]) await p.until(`!document.querySelector('#pages iframe, #hostPages iframe')`);
  site.close();

  // The words of the pages: the files and the message library load, within the page's own rules.
  assert.equal(await phone.js(`import('/i18n.js').then(({ speak }) => speak(['en-GB']))`), 'en');

  // A page that never comes is asked for again, with nothing else happening at the party.
  await phone.js(`(async () => { const { addonPages } = await import('/frames.js'); const was = window.setInterval; window.setInterval = (f, ms) => was(f, ms / 20); window.tries = 0;
    const box = document.createElement('div'); document.body.append(box); const p = addonPages({ box, where: 'host', send: () => {} });
    p.show({ pages: [{ id: 'lost', where: 'host', v: 'x', t: 'x', title: 'Lost', height: 200 }], queue: [], current: null }); window.setInterval = was;
    new PerformanceObserver((l) => { tries += l.getEntries().filter((e) => e.name.includes('/lost/')).length; }).observe({ type: 'resource', buffered: true });
    window.lost = () => { p.show({ pages: [], queue: [], current: null }); box.remove(); }; })()`);
  await phone.until(`tries >= 2`);
  await phone.js(`lost()`);

  // The demo add-on's three pages, with a short game: a round played on the phone, its score sent, the answer shown
  // there, and the new scores on the TV and for the host. (helper/addons.py --check tries its Python side.)
  const catching = (f) => readFileSync(path.join(MAIN, 'addons', 'banana-catch', f), 'utf8').replace('DROPS = 30, EVERY = 600', 'DROPS = 5, EVERY = 60');
  for (const [where, f] of [['guests', 'phone.html'], ['tv', 'tv.html'], ['host', 'host.html']]) helper.send(JSON.stringify({ type: 'page', id: 'hello', where, html: catching(f), internet: false, v: V('b') }));
  const scores = (top, caught) => helper.send(JSON.stringify({ type: 'pageData', addon: 'hello', data: { top, caught } }));
  helper.send(JSON.stringify({ type: 'pages', pages: [['guests', 440], ['tv', 0], ['host', 220]].map(([where, height]) => ({ id: 'hello', where, v: V('b'), title: 'Banana catch', from: 'Banana catch', height })) }));
  scores([], 0);
  await tab(admin, 'live');
  // Each frame is a program of its own to Chrome, so what is in it is read there.
  const inside = async (where) => {
    for (let i = 0; i < 50; i++) {
      const t = (await (await fetch('http://127.0.0.1:9333/json/list')).json()).find((x) => x.type === 'iframe' && x.url.includes(`/hello/${where}?`));
      if (t) return attachFrame(t.webSocketDebuggerUrl);
      await sleep(100);
    }
    throw new Error(`no ${where} frame`);
  };
  const game = await inside('guests'), board = await inside('tv'), list = await inside('host');
  await phone.js(`document.getElementById('tabMore').click()`);
  await phone.cdp('Page.bringToFront');
  await phone.js(`document.querySelector('#pages iframe').scrollIntoView({ block: 'center' })`);
  assert.equal(await phone.overflow(), 0);
  await phone.shot('page-phone');
  heardPages.length = 0;
  await game.js(`go.click()`);
  await game.until(`document.querySelector('.b')`);
  await game.js(`(() => { for (const b of [...document.querySelectorAll('.b')].slice(0, 1)) b.dispatchEvent(new PointerEvent('pointerdown')); })()`);
  await game.until(`!go.hidden`, 15000);
  assert.deepEqual(heardPages.map((m) => m.data), [{ caught: 1 }], 'the score reached the add-on, once');
  assert.equal(await game.js(`says.textContent`), 'Caught 1 of 5. Your best yet! You’re number 1.', 'and its answer came back');
  const { caught } = heardPages[0].data;
  scores([{ name: 'Nonna', score: 24 }, { name: 'Ale', score: 19 }, { name: heardPages[0].name, score: caught }], caught);
  await list.until(`document.getElementById('top').textContent === 'Nonna: 24Ale: 19${heardPages[0].name}: 1'`);
  await board.until(`document.getElementById('top').textContent.includes('24  Nonna')`);
  // As a helper connects it sends again what pages were last told: what came since stays.
  helper.send(JSON.stringify({ type: 'pageData', addon: 'hello', again: true, data: { top: [], caught: 0 } }));
  await sleep(300);
  assert.match(await list.js(`document.getElementById('top').textContent`), /^Nonna: 24/);
  await admin.js(`document.querySelector('#hostPages iframe').scrollIntoView({ block: 'center' })`);
  await admin.shot('page-host');
  pagesOn();
  // An add-on's own animation: OpenSing puts an empty layer on the TV for a few seconds, and the add-on's styles draw
  // it. Bursts float where the add-on says. A scene that covers the join code takes the add-on's styles off.
  wear('.scene-fireworks i { width: 10px; height: 10px; background: rgb(255, 0, 0); } .scene-cover { background: #000; z-index: 99 !important; }');
  await tv.until(`document.getElementById('look').textContent.includes('fireworks')`, 20000);
  helper.send(JSON.stringify({ type: 'scene', addon: 'hello', name: 'fireworks', seconds: 4, text: 'Bravo!' }));
  helper.send(JSON.stringify({ type: 'burst', addon: 'hello', text: '👏', where: 'across' }));
  await tv.until(`document.querySelectorAll('.scene.scene-fireworks i').length === 40 && !!document.querySelector('.burst.across')`);
  assert.deepEqual(await tv.js(`[document.querySelector('.scene b').textContent, getComputedStyle(document.querySelector('.scene i')).backgroundColor]`), ['Bravo!', 'rgb(255, 0, 0)']);
  await tv.shot('tv-scene');
  await tv.until(`!document.querySelector('.scene')`, 8000);
  helper.send(JSON.stringify({ type: 'scene', addon: 'hello', name: 'cover', seconds: 20 }));
  await tv.until(`!document.getElementById('look').textContent`, 20000);
  await admin.until(`document.querySelector('#addonList details.addon').textContent.includes('hid the join code')`);
  wear(null);
  await tv.until(`!document.getElementById('look').textContent`);
  await admin.until(`!document.querySelector('#addonList details.addon').textContent.includes('The TV')`); // with no look, the row says nothing about one

  // In the app at the owner's window size: the window buttons take the right of the top bar, the lights stay on one
  // line, and the join info stays in the middle.
  await admin.cdp('Emulation.setDeviceMetricsOverride', { width: 1269, height: 800, deviceScaleFactor: 1, mobile: false });
  await admin.js(`document.documentElement.classList.add('app'); 1`);
  await sleep(300);
  const topBar = await admin.js(`(() => { const r = (id) => document.getElementById(id).getBoundingClientRect(), p = r('party'), l = r('helperState'), g = r('gear'), b = document.querySelector('h1 .box').getBoundingClientRect(); return { lightsTall: document.querySelector('header .lights').getBoundingClientRect().height, offCentre: Math.round((p.left + p.right) / 2 - innerWidth / 2), clear: Math.round(document.querySelector('header .lights').getBoundingClientRect().left - p.right), iconsOff: Math.round(Math.max(...['gear', 'newSession'].map((id) => Math.abs((r(id).top + r(id).bottom) / 2 - (b.top + b.bottom) / 2))) * 10) / 10 }; })()`);
  console.log('top bar in the app at 1269px:', JSON.stringify(topBar));
  assert.ok(topBar.lightsTall < 40, 'the lights stay on one line');
  assert.ok(Math.abs(topBar.offCentre) <= 40 && topBar.clear >= 12, 'the join info is near the middle and clear of the lights');
  assert.ok(topBar.iconsOff <= 1.5, 'the gear and + line up with the logo');
  await admin.shot('admin-app-1269');
  await admin.js(`document.documentElement.classList.remove('app'); 1`);

  // Add-ons, as the app shows them: the app says what's installed and what a marketplace offers (a stand-in here), the
  // helper says how each is. A card's button sends the card's values to its add-on and shows the answer.
  const inApp = await page(null, 1440, 1000);
  await inApp.cdp('Emulation.setUserAgentOverride', { userAgent: 'Mozilla/5.0 Chrome/140 Electron/45' });
  await inApp.cdp('Page.addScriptToEvaluateOnNewDocument', { source: `(() => {
    const nothing = () => {}, ok = async () => ({ ok: true }), calls = [];
    window.modelsHere = ['standard'];
    const did = (what) => async (...args) => { calls.push([what, ...args]); return { ok: true, text: 'Saved.' }; };
    window.opensing = { calls, chrome: false, restart: nothing, answer: nothing, playing: nothing, close: nothing, onClose: nothing, onConfirm: (f) => { window.askHost = f; }, onUpdate: (f) => { window.updateSays = f; }, words: did('words'),
      setup: { status: async () => null, retry: nothing, onProgress: (f) => { window.setupSays = f; } },
      chooseFolder: async () => null, dismissWhatsNew: did('dismissWhatsNew'),
      // Models: Standard's are here. A download says how far it is, then waits for the check's finishGet(true or false).
      models: { status: async () => window.modelsHere, onProgress: (f) => { window.modelsSay = f; },
        get: (mode) => new Promise((r) => { calls.push(['models', mode]); setTimeout(() => window.modelsSay({ mode, text: 'Downloading the lighter vocals model', done: 456e6, total: 913e6 }));
          window.finishGet = (ok) => { if (ok) window.modelsHere = [...window.modelsHere, ...(mode === 'standard' ? ['standard'] : ['fast', 'ultra'])]; r(ok ? { ok: true } : { ok: false, error: { code: 'setup.notGot', name: { code: 'setup.model.light' } } }); }; }),
        // What a mode other than the chosen one frees (#133): High quality's model, or the one Standard and Fast share, while
        // it's here. The first Free is refused, as while a song is made.
        spare: async (old, now) => ((old === 'standard') === (now === 'standard') || !window.modelsHere.includes(old) ? { bytes: 0, modes: [] }
          : old === 'standard' ? { bytes: 639333486, modes: ['standard'] } : { bytes: 913107844, modes: ['fast', 'ultra'] }),
        free: async (old, now) => { calls.push(['free', old, now]); if (calls.filter((c) => c[0] === 'free').length < 2) return { ok: false, error: 'A song is being made. Try again when it’s done.' };
          window.modelsHere = window.modelsHere.filter((m) => m !== old); return { ok: true, bytes: 639333486, modes: ['standard'] }; } },
      whatsNew: async () => ({ version: '0.3.1', notes: [{ version: '0.3.1', lines: ['One thing.'] }, { version: '0.3.0', lines: ['Two.', 'Three.'] }] }),
      addons: { run: did('run'), install: did('install'), remove: did('remove'), turn: did('turn'), folder: did('folder'), addMarket: did('addMarket'), removeMarket: did('removeMarket'),
        list: async () => ({
          here: [{ name: 'hello', title: 'Hello', description: 'An example.', version: '1.0.0', source: 'someone/addons', off: false },
            { name: 'sleepy', title: 'Sleepy', description: 'One that is switched off.', version: '0.1.0', folder: 'C:/sleepy', off: true },
            { name: 'banana-welcome', title: 'Banana welcome', description: 'A banana on the TV for every new singer, and a count of the songs waiting in the bunch.', version: '1.0.0', folder: 'C:/banana-welcome', off: false }],
          markets: [{ source: 'someone/addons', name: 'Someone’s add-ons', addons: [{ name: 'hello', title: 'Hello', description: 'An example.', version: '1.1.0' },
            { name: 'other', title: 'Other', description: 'Another one.', version: '2.0.0', category: 'core', uses: { listed: ['internet', 'songs', 'party'], installs: ['xxhash 3.6.0', 'modal 1'], bytes: 31542 } },
            { name: 'peel', title: 'Peel', description: 'An example banana.', version: '1.0.0', category: 'examples' },
            { name: 'odd', title: 'Odd', description: 'A banana from nowhere.', version: '1.0.0', category: 'other' }] },
            ...(window.withPacks ? [{ source: 'a-streetcoder/OpenSing', name: 'OpenSing', addons: [{ name: 'language-italian', title: 'Italiano', description: '', version: '1.0.0', category: 'languages', language: 'it' }] }] : [])], official: 'a-streetcoder/OpenSing' }) } };
  })()` });
  await inApp.cdp('Page.navigate', { url: `${BASE}/admin#key=${KEY}&join=127.0.0.1:8798` });
  // The page's own script has run (it writes the join address) and the party has said hello, so a click is heard.
  await inApp.until(`document.getElementById('joinAt').textContent && document.getElementById('code').textContent`);
  // What's new after an update, until Got it.
  assert.deepEqual(await inApp.js(`[document.getElementById('whatsNew').hidden, document.getElementById('whatsNewTitle').textContent,
    [...document.querySelectorAll('#whatsNewList h3, #whatsNewList li')].map((x) => x.textContent)]`),
  [false, 'New in OpenSing 0.3.1', ['0.3.1', 'One thing.', '0.3.0', 'Two.', 'Three.']], 'what’s new shows every version since the last Got it');
  await inApp.shot('admin-whats-new');
  await inApp.click(`document.getElementById('whatsNewOk')`);
  await inApp.until(`document.getElementById('whatsNew').hidden && window.opensing.calls.some((c) => c[0] === 'dismissWhatsNew')`);
  // After updating, a party from before modes is told once that Standard (id fast) is the new default (#95). Not now keeps
  // High quality (id standard), the way it made songs.
  await inApp.until(`!document.getElementById('fastToast').hidden`);
  assert.equal(await inApp.text('fastToastTitle'), 'Standard is the new default');
  assert.ok(await inApp.js(`document.getElementById('addonToast').hidden`), 'the add-on box waits its turn');
  await inApp.shot('admin-fast-notice');
  await inApp.click(`document.getElementById('fastNo')`);
  await inApp.until(`document.getElementById('fastToast').hidden && !document.getElementById('addonToast').hidden`);
  // How songs are made (#94). Such a party still makes them High quality; a way whose model isn't here says what it downloads.
  await inApp.click(`document.getElementById('gear')`);
  const modes = () => inApp.js(`[...document.querySelectorAll('#modes button')].map((b) => [b.innerText.replace(/\\s+/g, ' ').trim(), b.getAttribute('aria-pressed'), b.disabled])`);
  await inApp.until(`document.querySelector('#modes [data-mode=fast] small').textContent.includes('Downloads')`);
  assert.equal((await modes())[2][1], 'true', 'High quality for a party from before modes');
  await inApp.click(`document.querySelector('#modes [data-mode=standard]')`);
  await inApp.until(`document.querySelector('#modes [data-mode=standard]').getAttribute('aria-pressed') === 'true'`);
  assert.ok(!(await inApp.js(`window.opensing.calls.some((c) => c[0] === 'models')`)), 'nothing to download');
  assert.deepEqual(await modes(), [['Standard Good quality in about half the time of High quality. Downloads 913 MB first', 'false', false],
    ['Fast (beta) About half the time of Standard, a little lower quality. Downloads 913 MB first', 'false', false],
    ['High quality The best quality, about twice the time of Standard', 'true', false]]);
  // Choosing Standard downloads it first, in the first run's look; a failed download leaves High quality.
  await inApp.click(`document.querySelector('#modes [data-mode=fast]')`);
  await inApp.until(`!document.getElementById('modeGet').hidden && document.getElementById('modeAmount').textContent === '456 MB of 913 MB'`);
  assert.equal(await inApp.text('modeStep'), 'Downloading the lighter vocals model');
  assert.ok((await modes()).every((m) => m[2]), 'no other choice meanwhile');
  await inApp.shot('admin-mode-download');
  await inApp.js(`window.finishGet(false); 1`);
  await inApp.until(`document.getElementById('modeGet').hidden && document.getElementById('modeText').textContent.startsWith('Couldn’t download the lighter vocals model.')`);
  assert.equal((await modes())[2][1], 'true', 'still High quality');
  await inApp.click(`document.querySelector('#modes [data-mode=fast]')`);
  await inApp.until(`window.finishGet && !document.getElementById('modeGet').hidden`);
  await inApp.js(`window.finishGet(true); 1`);
  await inApp.until(`document.querySelector('#modes [data-mode=fast]').getAttribute('aria-pressed') === 'true'`);
  assert.equal((await modes())[1][0], 'Fast (beta) About half the time of Standard, a little lower quality', 'its model is here now too');
  // Switched away from High quality: asked once whether to free its model, with its size (#133).
  await inApp.until(`!document.getElementById('freeRow').hidden`);
  assert.equal(await inApp.text('freeOld'), 'Free 0.6 GB from High quality?');
  await inApp.shot('admin-modes');
  await inApp.click(`document.getElementById('freeOld')`);
  await inApp.until(`document.getElementById('modeText').textContent === 'A song is being made. Try again when it’s done.'`);
  assert.ok(!(await inApp.js(`document.getElementById('freeRow').hidden`)), 'refused: still asked');
  // Another mode chosen: the offer is the other mode's, and the refusal goes (#184).
  await inApp.click(`document.querySelector('#modes [data-mode=standard]')`);
  await inApp.until(`document.getElementById('freeOld').textContent === 'Free 0.9 GB from Standard and Fast?'`);
  assert.equal(await inApp.text('modeText'), '', 'the refusal was about the offer before');
  await inApp.click(`document.querySelector('#modes [data-mode=fast]')`);
  await inApp.until(`document.getElementById('freeOld').textContent === 'Free 0.6 GB from High quality?'`);
  await inApp.click(`document.getElementById('freeOld')`);
  await inApp.until(`document.getElementById('freeRow').hidden && document.getElementById('modeText').textContent.startsWith('Freed 0.6 GB.')`);
  assert.deepEqual(await inApp.js(`window.opensing.calls.filter((c) => c[0] === 'free').at(-1)`), ['free', 'standard', 'fast']);
  assert.ok(!(await modes()).some((m) => m[2]), 'the ways can be chosen again once it answers');
  // Make again asks how, with the way the song was made marked: here songs made before modes, so "old version".
  await inApp.click(`document.getElementById('settingsDone')`);
  await tab(inApp, 'songs');
  await inApp.until(`document.querySelector('#songs li.song [aria-haspopup=menu]')`);
  await inApp.click(`document.querySelector('#songs li.song [aria-haspopup=menu]')`);
  await inApp.until(`document.getElementById('remakeMenu').matches(':popover-open')`);
  assert.deepEqual(await inApp.js(`[...document.getElementById('remakeMenu').children].map((x) => [x.textContent, x.getAttribute('aria-checked')])`),
    [['Standard', 'false'], ['Fast', 'false'], ['High quality', 'false'], ['old version', null]]);
  await inApp.shot('admin-make-again');
  await inApp.click(`[...document.querySelectorAll('#remakeMenu button')].find((b) => b.textContent === 'Fast')`);
  await inApp.until(`document.getElementById('status').textContent.includes('will be made again (Fast)')`);
  assert.ok(!(await inApp.js(`document.getElementById('remakeMenu').matches(':popover-open')`)), 'the menu closes');
  // The notice's Switch to Standard: back on High quality first (freed, so downloaded again), then Standard (here, no download).
  await inApp.click(`document.getElementById('gear')`);
  await inApp.click(`document.querySelector('#modes [data-mode=standard]')`);
  await inApp.until(`!document.getElementById('modeGet').hidden`);
  await inApp.js(`window.finishGet(true); 1`);
  await inApp.until(`document.querySelector('#modes [data-mode=standard]').getAttribute('aria-pressed') === 'true'`);
  await inApp.until(`!document.getElementById('freeRow').hidden`);
  assert.equal(await inApp.text('freeOld'), 'Free 0.9 GB from Standard and Fast?', 'one model for both');
  await inApp.js(`document.getElementById('fastToast').hidden = false; document.getElementById('fastYes').click(); 1`);
  await inApp.until(`document.querySelector('#modes [data-mode=fast]').getAttribute('aria-pressed') === 'true' && document.getElementById('fastToast').hidden`);
  await inApp.click(`document.getElementById('settingsDone')`);
  // Once per install: after a reload, with Standard chosen again, it isn't shown.
  await inApp.click(`document.getElementById('gear')`);
  await inApp.click(`document.querySelector('#modes [data-mode=standard]')`);
  await inApp.until(`document.querySelector('#modes [data-mode=standard]').getAttribute('aria-pressed') === 'true'`);
  await inApp.cdp('Page.reload');
  await inApp.until(`document.getElementById('code').textContent && document.querySelector('#modes [data-mode=standard]')?.getAttribute('aria-pressed') === 'true'`);
  await sleep(1000);
  assert.ok(await inApp.js(`document.getElementById('fastToast').hidden`), 'not shown again');
  // Settings shows what can be freed without a switch, here a model a song made again brought back (#184).
  await inApp.js(`window.modelsHere.push('fast', 'ultra'); 1`);
  await inApp.click(`document.getElementById('gear')`);
  await inApp.until(`!document.getElementById('freeRow').hidden && document.getElementById('freeOld').textContent === 'Free 0.9 GB from Standard and Fast?'`);
  await inApp.click(`document.getElementById('settingsDone')`);
  await inApp.click(`document.getElementById('tab-addons')`);
  await inApp.until(`document.querySelectorAll('#addonList details.addon').length === 3`);
  const words = (find) => inApp.js(`${find}.innerText`).then((t) => t.split(/\s+/).join(' '));
  const has = (text, parts, what) => { for (const part of parts) assert.ok(text.includes(part), `${what}: “${part}” in “${text}”`); };
  // One with an update first, on its own and only there, its Update to on its closed row (#212); then everything else
  // installed, wherever it came from, then each marketplace with what it still offers (#190). A row is closed until
  // it's clicked: its name and how it is.
  has(await words(`document.querySelectorAll('#addonList .group')[0]`), ['Updates (1)', 'Hello', '1.0.0, from Someone’s add-ons', 'It says: <b>Hello</b>', 'Update to 1.1.0'], 'an update, at the top');
  // On a phone the button goes under the name instead of past the edge.
  await inApp.cdp('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  const past = await inApp.js(`(() => { const row = document.querySelector('#addonList details.addon[data-name=hello] > summary'), b = row.querySelector('button'), was = b.textContent; b.textContent = 'Actualizar ahora a la versión 1.1.0'; const o = { button: b.getBoundingClientRect().right, row: row.getBoundingClientRect().right }; b.textContent = was; return o; })()`);
  await inApp.cdp('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  assert.ok(past.button <= past.row + 1, `Update to at 390 px: ${JSON.stringify(past)}`);
  has(await words(`document.querySelectorAll('#addonList .group')[1]`), ['Installed (2)', 'Sleepy', '0.1.0', 'Switched off.'], 'everything else installed, closed');
  assert.ok(!(await inApp.js(`!!document.querySelectorAll('#addonList .group')[1].querySelector('details.addon[data-name=hello]')`)), 'one with an update isn’t under Installed too');
  has(await words(`document.querySelectorAll('#addonList .group')[2]`), ['Someone’s add-ons', 'someone/addons', 'Remove', 'Other', '2.0.0', 'Another one.', 'It uses the internet, your saved songs and the party’s controls. It installs xxhash 3.6.0 and modal 1 (under 1 MB to download).', 'Add'], 'a marketplace: what it offers');
  // What the app says of its update and of the first setup, as keys, one in another. And it is given its own words.
  await inApp.js(`window.updateSays({ step: 'failed', text: { code: 'update.unsigned' } }); window.setupSays({ stage: 'models', text: { code: 'setup.gettingOf', what: { code: 'setup.model.timing' }, i: 2, n: 3 }, done: 1, total: 4 }); 1`);
  has(await words(`document.getElementById('updateToast')`), ['The update didn’t work', 'The download isn’t signed by StreetCoding']);
  has(await inApp.js(`document.getElementById('setupToast').textContent`), ['Downloading the word timing model (2 of 3) · 25%']);
  await inApp.js(`window.setupSays({ error: { code: 'setup.error', why: { code: 'setup.notGot', name: 'a.ckpt' } } }); 1`);
  has(await inApp.js(`document.getElementById('setupToast').textContent`), ['Getting ready stopped', 'Couldn’t download a.ckpt. Check the internet connection, then Try again']);
  await inApp.js(`window.updateSays({ step: 'failed', text: 'disk full' }); 1`);
  has(await words(`document.getElementById('updateToast')`), ['disk full']);
  await inApp.js(`document.getElementById('updateToastOk').click(); window.setupSays({ ready: true }); document.getElementById('setupHide').click(); 1`);
  assert.deepEqual(await inApp.js(`window.opensing.calls.find((c) => c[0] === 'words')`), ['words', 'en', {}], 'no words of its own in English');
  // The app's question before it installs someone's code (app/addons.mjs). In English too when it asks for that.
  const question = (original) => `window.askHost({ title: { code: 'addons.ask.install' }, text: [{ uses: { listed: null, installs: [] } }, { code: 'addons.warning' }], yes: { code: 'addons.ask.yes' }, no: { code: 'guest.cancel' }, lead: 'cancel', original: ${original} }).then((yes) => { window.hostSaid = yes; }); 1`;
  await inApp.js(question(true));
  has(await words(`document.getElementById('notice')`), ['Install this add-on?', 'It doesn’t say what it uses, so it can use everything. An add-on is code that someone else wrote.', 'Install it', 'Cancel']);
  assert.ok(await inApp.js(`document.getElementById('noticeOriginal').hidden && document.activeElement.id === 'noticeNo'`), 'nothing to add to English, and Cancel is the one ready');
  await inApp.js(`document.documentElement.lang = 'it'; document.getElementById('noticeNo').click(); 1`);
  await inApp.until(`window.hostSaid === false`);
  await inApp.js(question(true));
  assert.match(await inApp.js(`document.getElementById('noticeOriginal').hidden ? '' : document.getElementById('noticeOriginal').textContent`), /^Install this add-on\? It doesn’t say what it uses.*An add-on is code/, 'the English under a translation');
  assert.equal(await inApp.text('noticeNo'), 'Cancel', 'the same word isn’t said twice');
  await inApp.js(`document.documentElement.lang = 'en'; document.getElementById('noticeNo').click(); 1`);
  assert.ok(!(await inApp.js(`!!document.querySelectorAll('#addonList .group')[2].querySelector('details.addon')`)) && !(await words(`document.querySelectorAll('#addonList .group')[2]`)).includes('Hello'), 'a marketplace no longer lists what is installed from it');
  assert.ok(!(await words(`document.getElementById('addonList')`)).includes('Greeting'), 'a closed row keeps its settings to itself');
  // What it offers, in sections that open and close: Core and Other open, Examples closed.
  assert.deepEqual(await inApp.js(`[...document.querySelectorAll('#addonList .group')[2].querySelectorAll('details.cat')].map((d) => [d.querySelector('summary').textContent, d.open])`),
    [['Core (1)', true], ['Examples (1)', false], ['Other (1)', true]]);
  await inApp.click(`[...document.querySelectorAll('#addonList summary')].find((s) => s.textContent.startsWith('Hello'))`);
  await inApp.click(`[...document.querySelectorAll('#addonList summary')].find((s) => s.textContent.startsWith('Sleepy'))`);
  has(await words(`document.querySelector('#addonList details.addon[data-name=hello]')`), ['An example.', 'It adds: the effect Tremolo', 'Greeting', 'Save', 'On', 'Update to 1.1.0', 'Remove'], 'an open row: its settings and managing it');
  has(await words(`document.querySelector('#addonList details.addon[data-name=sleepy]')`), ['One that is switched off.', 'Forget it'], 'one that is off, from a folder');
  // A switch's name is its add-on's, whatever its state: the checkbox says on or off (#208).
  assert.deepEqual(await inApp.js(`['hello', 'sleepy'].map((n) => { const b = document.querySelector('#addonList details.addon[data-name=' + n + '] .manage input'); return [b.getAttribute('aria-label'), b.checked]; })`),
    [['Hello', true], ['Sleepy', false]]);
  // Without OpenSing's own marketplace, one press adds it back (#196).
  has(await words(`document.querySelectorAll('#addonList .group')[3]`), ['OpenSing’s own add-ons', 'Add it back'], 'OpenSing’s own, removed');
  await inApp.click(`[...document.querySelectorAll('#addonList button')].find((b) => b.textContent === 'Add it back')`);
  await inApp.until(`window.opensing.calls.some((c) => c[0] === 'addMarket' && c[1] === 'a-streetcoder/OpenSing')`);
  await inApp.type('#addonList details.addon input[type=text]', 'Ciao');
  await inApp.click(`[...document.querySelectorAll('#addonList details.addon button')].find((b) => b.textContent === 'Save')`);
  await inApp.until(`document.getElementById('addonNote-hello').textContent === 'Saved.'`);
  assert.deepEqual(await inApp.js(`window.opensing.calls.find((c) => c[0] === 'run')`), ['run', 'hello', 'save', { byhand: '', greeting: 'Ciao', mode: 'two', loud: false, speed: 5, music: '', words: ['ripe'] }], 'text, a choice, a switch, a slider, a folder and a list');
  assert.ok(await inApp.js(`document.querySelector('#addonList details.addon[data-name=hello]').open`), 'the row stays open when the list is drawn again');
  await inApp.click(`document.querySelector('#addonList .offer button')`);
  await inApp.until(`window.opensing.calls.some((c) => c[0] === 'install')`);
  assert.deepEqual(await inApp.js(`window.opensing.calls.find((c) => c[0] === 'install')`), ['install', 'someone/addons', 'other']);
  // Add new (#212): a menu of From folder and From repo; From repo asks for the address in a window.
  await inApp.click(`document.getElementById('addonNew')`);
  assert.deepEqual(await inApp.js(`[document.getElementById('addonNewMenu').matches(':popover-open'), [...document.querySelectorAll('#addonNewMenu button')].map((b) => b.firstChild.textContent)]`),
    [true, ['From folder', 'From repo']], 'Add new opens its menu');
  await inApp.click(`document.getElementById('addonRepo')`);
  assert.ok(await inApp.js(`document.getElementById('repoDlg').open && !document.getElementById('addonNewMenu').matches(':popover-open')`), 'From repo opens the window');
  await inApp.type('#marketAt', 'someone/more');
  await inApp.click(`document.getElementById('marketAdd')`);
  await inApp.until(`window.opensing.calls.some((c) => c[0] === 'addMarket' && c[1] === 'someone/more')`);
  await inApp.js(`document.getElementById('repoDlg').close(); 1`);
  await inApp.js(`scrollTo(0, 0); 1`);
  await sleep(300);
  await inApp.shot('admin-addons-app');
  assert.equal(await inApp.text('addonToastTitle'), 'An add-on has an update', 'an update is announced when OpenSing opens');
  // What an add-on marked advanced waits under a closed heading, with its instructions as a link; the rest is as before.
  await inApp.until(`!!document.querySelector('#addonList details.addon details.more')`);
  assert.deepEqual(await inApp.js(`(() => { const row = document.querySelector('#addonList details.addon[data-name=hello]'), more = row.querySelector('form details.more');
    return [more.open, more.querySelector('summary').textContent, [...more.querySelectorAll('input')].map((i) => i.name), [...more.querySelectorAll('button')].map((b) => b.textContent),
      more.querySelector('a').href, [...row.querySelectorAll('form > .row button')].map((b) => b.textContent), !!row.querySelector('form > label input[name=greeting]')]; })()`),
    [false, 'Advanced', ['byhand'], ['Do it by hand'], 'https://example.com/guide', ['Save'], true]);
  assert.deepEqual(await inApp.js(`(() => { const d = document.querySelector('#addonList details.addon[data-name=hello] > details.more'); return [d.open, d.querySelector('summary').textContent, [...d.querySelectorAll('ol li')].map((x) => x.textContent)]; })()`),
    [false, 'How to set it up', ['First this.', 'Then that.']], 'its steps are a closed, numbered list');
  // One being built shows, under Advanced, how long each part last took and its own log lines, as text. One installed doesn't.
  assert.deepEqual(await inApp.js(`(() => { const more = document.querySelector('#addonList details.addon[data-name="banana-welcome"] form details.more');
    return [more.open, more.querySelector('summary').textContent, more.querySelector('p').textContent, more.querySelector('pre.log').textContent, !!more.querySelector('b'),
      !!document.querySelector('#addonList details.addon[data-name=hello] pre.log')]; })()`),
    [false, 'Advanced', 'Last took: singer_joined 0.002 s, queue_changed 0.013 s.', '20:01:02 Peeled <b>one</b>\n20:01:03 queue_changed failed: TypeError()', false, false],
    'a folder add-on’s log and timings, under Advanced');
  assert.equal(await inApp.js(`(() => { const p = document.getElementById('addonsPanel'); return Math.max(0, ...[...p.querySelectorAll('.card')].map((c) => Math.round(c.getBoundingClientRect().right - p.getBoundingClientRect().right))); })()`), 0, 'the Add-ons tab fits');

  // A folder and a list on a card: the folder picked in the app or typed, the list's items added and removed, what
  // the host changed kept when the card is drawn again before Save, and what was saved shown again after a reload,
  // as the helper says it after the save.
  const helloRow = `document.querySelector('#addonList details.addon[data-name=hello]')`;
  const listed = () => inApp.js(`[...${helloRow}.querySelectorAll('.list li b')].map((b) => b.textContent)`);
  const redraw = async (text) => { // a line from the add-on draws the card again
    helper.send(JSON.stringify({ type: 'show', addon: 'hello', where: 'card', text }));
    await inApp.until(`${helloRow}.textContent.includes(${JSON.stringify(text)})`);
  };
  assert.deepEqual(await listed(), ['ripe'], 'a list shows what the add-on says it holds');
  assert.deepEqual(await inApp.js(`(() => { const old = [...${helloRow}.querySelectorAll('.list')].find((d) => d.textContent.startsWith('Old list')); return [old.textContent, old.querySelectorAll('input, button').length]; })()`),
    ['Old listThis list is too long to show here.', 0], 'a list too long to send is said so, and can’t be changed or sent');
  await inApp.js(`window.opensing.chooseFolder = (title) => new Promise((r) => { window.opensing.calls.push(['chooseFolder', title]); window.pickNow = r; }); 1`);
  await inApp.click(`[...${helloRow}.querySelectorAll('button')].find((b) => b.textContent === 'Choose…')`);
  await inApp.until(`!!window.pickNow`);
  await redraw('Drawn while the dialog was open');
  await inApp.js(`window.pickNow('D:/Picked'); 1`);
  await inApp.until(`${helloRow}.querySelector('input[name=music]').value === 'D:/Picked'`);
  assert.deepEqual(await inApp.js(`window.opensing.calls.find((c) => c[0] === 'chooseFolder')`), ['chooseFolder', 'Hello: Music'], 'the picked folder goes into the card as it is now');
  await inApp.js(`${helloRow}.querySelector('input[name=music]').value = ''; 1`);
  await inApp.type('#addonList details.addon[data-name=hello] input[name=music]', 'C:/Music/Bananas');
  await inApp.type('#addonList details.addon[data-name=hello] .list input[type=text]', 'peel');
  await inApp.click(`[...${helloRow}.querySelectorAll('.list button')].find((b) => b.textContent === 'Add')`);
  await inApp.type('#addonList details.addon[data-name=hello] .list input[type=text]', 'kiwi');
  await inApp.js(`${helloRow}.querySelector('.list input[type=text]').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); 1`);
  await inApp.type('#addonList details.addon[data-name=hello] .list input[type=text]', 'peel');
  await inApp.js(`${helloRow}.querySelector('.list input[type=text]').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, isComposing: true })); 1`);
  assert.equal(await inApp.js(`${helloRow}.querySelector('.list input[type=text]').value`), 'peel', 'Enter while composing a letter adds nothing');
  await inApp.click(`[...${helloRow}.querySelectorAll('.list button')].find((b) => b.textContent === 'Add')`);
  await inApp.click(`${helloRow}.querySelector('.list button[aria-label="Remove ripe"]')`);
  await inApp.type('#addonList details.addon[data-name=hello] .list input[type=text]', 'fig');
  assert.deepEqual(await listed(), ['peel', 'kiwi', 'peel'], 'an item is added with Add or Enter, also twice, and removed');
  await redraw('Drawn again before Save');
  assert.deepEqual([await inApp.js(`${helloRow}.querySelector('input[name=music]').value`), await listed(), await inApp.js(`${helloRow}.querySelector('.list input[type=text]').value`)],
    ['C:/Music/Bananas', ['peel', 'kiwi', 'peel'], 'fig'], 'the folder, the list and a half-typed item stay when the card is drawn again');
  await inApp.shot('admin-addon-folder-list');
  await inApp.click(`[...${helloRow}.querySelectorAll('button')].find((b) => b.textContent === 'Save')`);
  await inApp.until(`window.opensing.calls.filter((c) => c[0] === 'run').length === 2`);
  const saved = (await inApp.js(`window.opensing.calls.filter((c) => c[0] === 'run')[1]`))[3];
  assert.deepEqual([saved.music, saved.words], ['C:/Music/Bananas', ['peel', 'kiwi', 'peel']], 'the folder and the list are sent with the rest');
  helper.send(JSON.stringify({ type: 'show', addon: 'hello', where: 'card', text: '' }));
  helperHello.addons.hello.status = { ...helperHello.addons.hello.status, values: { ...helperHello.addons.hello.status.values, music: saved.music, words: saved.words } };
  // The helper starts again after a save, and says hello afresh on a new connection (the party closes the old one),
  // answering there. The party has taken it in when it tells the new helper the lists.
  const helperAgain = new WebSocket(`${BASE.replace('http', 'ws')}/api/party`);
  await new Promise((r) => { helperAgain.onopen = r; });
  await new Promise((r) => {
    const answer = answers(helperAgain);
    helperAgain.onmessage = (e) => { answer(e); const m = JSON.parse(e.data); if (m.type === 'event' && m.name === 'lists_changed' && m.data?.hello) r(); };
    helperAgain.send(JSON.stringify(helperHello));
  });
  await inApp.js(`localStorage.removeItem('adminLanguage')`);
  await inApp.cdp('Page.reload');
  // Everything is drawn once more when the host's language has come, and the notes on the cards go: not in the middle of what follows.
  await inApp.until(`localStorage.getItem('adminLanguage') !== null`);
  await inApp.until(`document.getElementById('joinAt').textContent && !document.getElementById('whatsNew').hidden`);
  await inApp.click(`document.getElementById('whatsNewOk')`);
  await inApp.click(`document.getElementById('tab-addons')`);
  await inApp.until(`!!${helloRow}`);
  await inApp.click(`[...document.querySelectorAll('#addonList summary')].find((s) => s.textContent.startsWith('Hello'))`);
  await inApp.until(`${helloRow}.querySelector('input[name=music]').value === 'C:/Music/Bananas'`);
  assert.deepEqual(await listed(), ['peel', 'kiwi', 'peel'], 'the list is kept after a reload');
  // At 100 items, Add says so and keeps what was typed.
  await inApp.js(`(() => { const add = ${helloRow}.querySelector('.list input[type=text]'), plus = [...${helloRow}.querySelectorAll('.list button')].find((b) => b.textContent === 'Add');
    for (let i = 0; i < 97; i++) { add.value = 'w' + i; plus.click(); } add.value = 'one more'; plus.click(); return 1; })()`);
  assert.deepEqual([(await listed()).length, await inApp.js(`${helloRow}.querySelector('.list input[type=text]').value`), await inApp.text('addonNote-hello')],
    [100, 'one more', 'Words can have at most 100 items. Remove one first.'], 'a full list says so');

  // A sound card that won't start: the voice mix goes back to the one that was working, and admin keeps that as the
  // chosen card, so a page opened after the helper starts again asks for it, not for the one that failed. The voice
  // mix here is a stand-in inside each page, answering what it is asked.
  const voicePage = async (answer) => {
    const p = await page(null, 1280, 800);
    await p.cdp('Page.addScriptToEvaluateOnNewDocument', { source: `(() => { window.sent = []; const real = window.fetch;
      window.fetch = (u, o) => !String(u).startsWith('http://127.0.0.1:8791') ? real(u, o) : (window.sent.push(JSON.parse(o.body)), Promise.resolve(new Response(JSON.stringify(
        { devices: ['Desk', 'S4'], mics: 1, peaks: [0], effects: [], presets: {}, mixes: [], whole_fx: '', error: null, ...(${answer})(JSON.parse(o.body)) })))); })()` });
    await p.cdp('Page.navigate', { url: `${BASE}/admin#key=${KEY}` });
    return p;
  };
  const working = await voicePage(`(w) => ({ boot: 'first', on: true, device: 'Desk', error: w.device === 'S4' ? "S4 wouldn't start (an error). The microphones are back on Desk." : null })`);
  await working.until(`document.getElementById('micsDevice').value === 'Desk'`);
  // A microphone's row is made in the code, and its words come with the page's own: with the number of the microphone in them.
  assert.deepEqual(await working.js(`[...document.querySelectorAll('#micRow2 label > [data-i18n]')].map((l) => l.textContent)`), ['Mic 2', 'Reverb', 'Echo', 'Retro', 'Bass', 'Treble']);
  assert.deepEqual(await working.js(`[...document.querySelectorAll('#preset2 option')].map((o) => o.textContent + '=' + o.value)`),
    ['My own mix=', 'Dry=Dry', 'Karaoke=Karaoke', 'Big hall=Big hall', 'Long echo=Long echo', 'Warm voice=Warm voice', 'Retro radio=Retro radio']);
  assert.deepEqual(await working.js(`[document.getElementById('preset2').getAttribute('aria-label'), document.querySelector('#micRow2 .meter').getAttribute('aria-label'), document.querySelector('#micRow2 .name').textContent, document.getElementById('mute2').textContent]`),
    ['Preset for microphone 2', 'How loud input 2 is', 'Input 2 hears', 'Mute']);
  await working.js(`(() => { const d = document.getElementById('micsDevice'); d.value = 'S4'; d.dispatchEvent(new Event('change')); return 1; })()`);
  await working.until(`document.getElementById('micsNote').textContent.includes('back on Desk') && document.getElementById('micsDevice').value === 'Desk'`);
  await working.cdp('Page.close');
  const restarted = await voicePage(`(w) => ({ boot: 'again', on: !!w.on, device: w.on ? w.device : null })`);
  await restarted.until(`window.sent.some((w) => w.on)`);
  assert.equal(await restarted.js(`window.sent.find((w) => w.on).device`), 'Desk', 'the helper started again: the microphones come back on the card that worked');
  await restarted.cdp('Page.close');
  // Add-ons' listeners: a switch each, sent with the TV's sound delay; one switched off for this song says why, and a
  // fourth can't be switched on while three are.
  const ears = await voicePage(`(w) => ({ boot: 'again', on: true, device: 'Desk', ears: w.ears ?? [], tv_delay: w.tv_delay ?? 0,
    listeners: [['ear-pitch', 'Pitch', ''], ['ear-b', 'Bee', 'it failed: no'], ['ear-c', 'Sea', ''], ['ear-d', 'Dee', '']].map(([id, label, error]) => ({ id, label, tip: 'Listens.', error })) })`);
  await ears.until(`!document.getElementById('earsRow').hidden && document.querySelectorAll('[data-ear]').length === 4`);
  assert.ok((await ears.js(`document.querySelector('[data-ear="ear-b"]').parentElement.textContent`)).includes('switched off for this song'), 'a listener switched off says so');
  await ears.js(`(() => { for (const id of ['ear-pitch', 'ear-b', 'ear-c']) document.querySelector('[data-ear="' + id + '"]').click(); const d = document.getElementById('tvDelay'); d.value = 120; d.dispatchEvent(new Event('input')); return 1; })()`);
  await ears.until(`window.sent.at(-1).tv_delay === 120 && window.sent.at(-1).ears.length === 3`);
  assert.deepEqual(await ears.js(`[window.sent.at(-1).ears, document.querySelector('[data-ear="ear-d"]').disabled, document.getElementById('tvDelayOut').textContent]`),
    [['ear-pitch', 'ear-b', 'ear-c'], true, '120 ms'], 'three switched on, the fourth waits, and the delay is sent');
  await ears.cdp('Page.close');
  // Add-ons' outputs: a switch each, two at most, each with its song and voices volumes and its timing, sent and
  // remembered; one switched off says so.
  const outsPage = await voicePage(`(w) => ({ boot: 'again', on: true, device: 'Desk', outs: w.outputs ?? [],
    outputs: [['out-room', 'Room', ''], ['out-b', 'Bee', 'it failed: no'], ['out-c', 'Sea', '']].map(([id, label, error]) => ({ id, label, tip: 'Plays.', error, dropped: 0 })) })`);
  await outsPage.until(`!document.getElementById('outsRow').hidden && document.querySelectorAll('[data-output]').length === 3`);
  assert.ok((await outsPage.js(`document.querySelector('[data-output="out-b"]').parentElement.textContent`)).includes('(switched off)'), 'an output switched off says so');
  await outsPage.js(`(() => { for (const id of ['out-room', 'out-b']) document.querySelector('[data-output="' + id + '"]').click();
    for (const [id, v] of [['out-room-song', 40], ['out-room-timing', -100]]) { const r = document.getElementById(id); r.value = v; r.dispatchEvent(new Event('input')); } return 1; })()`);
  await outsPage.until(`window.sent.at(-1).outputs?.length === 2 && window.sent.at(-1).outputs[0].timing === -100`);
  assert.deepEqual(await outsPage.js(`[window.sent.at(-1).outputs, document.querySelector('[data-output="out-c"]').disabled, document.getElementById('out-room-timingOut').textContent]`),
    [[{ id: 'out-room', song: 40, voices: 100, timing: -100 }, { id: 'out-b', song: 100, voices: 100, timing: 150 }], true, '-100 ms'], 'two on, the third waits, each with its own settings');
  assert.deepEqual(await outsPage.js(`JSON.parse(localStorage.getItem('mics')).outputs.map((o) => o.id)`), ['out-room', 'out-b'], 'remembered with the Sound settings');
  await outsPage.cdp('Page.reload');
  await outsPage.until(`document.querySelectorAll('[data-output]').length === 3 && document.getElementById('out-room-song').value === '40'`); // its volume, even while off
  await outsPage.cdp('Page.close');
  // A problem told while the microphones are on stays while it is read, then goes with a later look that has none.
  // Time before the Sound tab is opened doesn't count.
  const warned = await voicePage(`(w) => ({ boot: 'again', on: true, device: 'Desk', error: 'on' in w ? 'Sticky didn’t close: stuck.' : null })`);
  await warned.until(`document.getElementById('micsOn').checked`);
  await warned.js(`(() => { const d = document.getElementById('micsDevice'); d.value = 'S4'; d.dispatchEvent(new Event('change')); return 1; })()`);
  await warned.until(`document.getElementById('micsNote').textContent.includes('Sticky')`);
  await warned.js(`(() => { const real = Date.now; Date.now = () => real() + 20000; return 1; })()`); // unseen meanwhile
  await warned.click(`document.getElementById('tab-voice')`);
  const asked = await warned.js(`window.sent.length`);
  await warned.until(`window.sent.length >= ${asked} + 3`); // the level meter's looks, each without a problem
  assert.ok((await warned.text('micsNote')).includes('Sticky'), 'a problem just told is still there to be read');
  await warned.js(`(() => { const real = Date.now; Date.now = () => real() + 20000; return 1; })()`); // on screen 20 s more
  await warned.until(`!document.getElementById('micsNote').textContent.includes('Sticky')`);
  await warned.cdp('Page.close');
  // Two admin tabs after the helper starts again: the one that learns of it first turns the microphones back on, and
  // the host turns them off there. The other tab, told of the same new start later, leaves them off.
  const helperAt = (boot, on) => voicePage(`(w) => { window.boot ??= '${boot}'; window.on ??= ${on}; if ('on' in w) window.on = w.on;
    return { boot: window.boot, on: window.on, device: window.on ? 'Desk' : null }; }`);
  await admin.js(`(() => { localStorage.setItem('micsBoot', 'old'); localStorage.setItem('mics', JSON.stringify({ ...JSON.parse(localStorage.getItem('mics') || '{}'), on: true, device: 'Desk' })); return 1; })()`);
  const tabB = await helperAt('old', true);
  await tabB.until(`document.getElementById('micsOn').checked`);
  const tabA = await helperAt('new', false);
  await tabA.until(`window.sent.some((w) => w.on)`); // a new start: back on
  await tabA.until(`document.getElementById('micsOn').checked`);
  await tabA.js(`(() => { const on = document.getElementById('micsOn'); on.checked = false; on.dispatchEvent(new Event('change')); return 1; })()`);
  await tabA.until(`window.sent.at(-1).on === false && !document.getElementById('micsOn').checked`);
  const sentB = await tabB.js(`(window.boot = 'new', window.on = false, window.sent.length)`); // the same helper, now off
  await tabB.click(`document.getElementById('tab-voice')`); // asks afresh
  await tabB.until(`!document.getElementById('micsOn').checked`);
  await sleep(1000);
  assert.deepEqual(await tabB.js(`window.sent.slice(${sentB}).filter((w) => 'on' in w)`), [], 'the second tab leaves the microphones off');
  assert.equal(await tabB.js(`localStorage.getItem('micsBoot')`), 'new');
  await tabB.cdp('Page.close');
  await tabA.cdp('Page.close');
  await admin.cdp('Page.bringToFront');

  for (const [w, h] of [[1100, 700], [800, 900], [390, 844]]) {
    await admin.cdp('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: w < 500 });
    await sleep(300);
    assert.equal(await admin.overflow(), 0, `admin fits at ${w}px`);
    for (const t of ['songs', 'live']) {
      await tab(admin, t);
      await sleep(100);
      assert.equal(await admin.overflow(), 0, `${t} fits at ${w}px`);
      assert.ok(await admin.js(`Math.min(...[...document.querySelectorAll('[role=tabpanel] li > div:first-child')].map((d) => d.clientWidth || 999))`) >= 150, `names have room in ${t} at ${w}px`);
    }
    await admin.shot(`admin-${w}`);
  }
  assert.equal(await phone.overflow(), 0);
  // The helper starts again when the host switches an add-on on or off: what a guest was typing under More stays, while
  // it is away and when it is back with another card.
  await phone.js(`document.getElementById('tabMore').click()`);
  await phone.type('#viewMore input', 'Half a thought');
  const draft = () => phone.js(`[document.getElementById('viewMore').hidden, document.querySelector('#viewMore input').value, document.querySelectorAll('#viewMore form').length]`);
  const cards = (await draft())[2];
  helper.close();
  await sleep(1500); // the phone has heard
  assert.deepEqual(await draft(), [false, 'Half a thought', cards], 'the helper is away');
  const back = new WebSocket(`${BASE.replace('http', 'ws')}/api/party`);
  await new Promise((r) => { back.onopen = r; });
  back.send(JSON.stringify({ ...helperHello, guest: [...helperHello.guest, { id: 'newcomer', title: 'New here', fields: [], actions: [{ name: 'go', label: 'Go' }] }] }));
  await phone.until(`document.querySelectorAll('#viewMore form').length === ${cards + 1}`);
  assert.deepEqual(await draft(), [false, 'Half a thought', cards + 1], 'back, with one more card');
  // The guests' page in OpenSing's own packs: a phone set to that language has it by itself, all of it, and it fits.
  const amiss = []; // all of it at once
  for (const [pack, wants, title, english] of [['italian', 'it-IT', 'Pronte da cantare', /\b(song|songs|host|queue|add|more|your|ready|search)\b/i], ['japanese', 'ja-JP', 'すぐに歌える曲', /\b[a-z]{3,} [a-z]{2,}/]]) {
    const { language } = JSON.parse(readFileSync(new URL(`../addons/language-${pack}/addon.json`, import.meta.url), 'utf8'));
    back.send(JSON.stringify({ type: 'language', code: language.code, name: language.name, beta: true, texts: Object.fromEntries(Object.entries(language.texts).map(([k, w]) => [k, w.text])) }));
    for (let i = 0; i < 50 && !(await (await fetch(`${BASE}/api/languages`)).json())[language.code]; i++) await sleep(100);
    const abroad = await page(null, 360, 740, true);
    await abroad.cdp('Emulation.setUserAgentOverride', { userAgent: 'Mozilla/5.0 Chrome/140 Mobile', acceptLanguage: wants });
    await abroad.cdp('Page.addScriptToEvaluateOnNewDocument', { source: `if (!sessionStorage.fresh) { sessionStorage.fresh = 1; localStorage.clear(); }` });
    await abroad.cdp('Page.navigate', { url: `${BASE}/?${pack}` });
    await abroad.until(`document.documentElement.lang === '${language.code}' && !document.getElementById('join').hidden`);
    // What the page itself says, without what the songs, singers and add-ons are called.
    const own = () => abroad.js(`[...document.querySelectorAll('label, legend, h2, nav button, form > button, .acts button, #turnTitle, #turnText, #closed, #folder > p, #songs button, #queue .note, #chips button:first-child')].filter((n) => n.offsetParent && !n.closest('#viewMore, #viewPages, #askMore') && n.id !== 'askTitle').map((n) => n.textContent).join(' | ')`);
    const fits = async (where) => {
      if (await abroad.overflow()) amiss.push(`${pack}: ${where} is too wide`);
      const cut = await abroad.js(`[...document.querySelectorAll('nav button, form > button, .acts button')].filter((b) => b.offsetParent && b.scrollWidth > b.clientWidth).map((b) => b.textContent)`);
      if (cut.length) amiss.push(`${pack}: ${where}, cut off: ${cut}`);
      const said = (await own()).replaceAll('OpenSing', '');
      const left = said.split(' | ').filter((x) => english.test(x.replace(/l’host/gi, '')));
      if (left.length) amiss.push(`${pack}: ${where}, in English: ${left.join(' | ')}`);
      await abroad.shot(`${pack}-${where}`);
    };
    await fits('join');
    assert.ok(await abroad.js(`document.getElementById('languageAuto').checkVisibility() && /[(（]/.test(document.getElementById('language').selectedOptions[0].text)`), 'nobody has checked it: Beta, and a way to help');
    assert.ok(await abroad.js(`document.getElementById('languageAuto').getBoundingClientRect().top >= document.getElementById('joinGo').getBoundingClientRect().bottom`), 'under Join, which stays in sight');
    // Suggest a fix: a tap on Join picks its words, and doesn't join.
    await abroad.js(`window.open = (url) => { window.opened = url; }; 1`);
    await abroad.click(`document.getElementById('suggestFix')`);
    await abroad.shot(`${pack}-suggest`);
    assert.ok(await abroad.js(`(() => { const [a, b] = [...document.querySelectorAll('#suggesting button')].map((x) => x.getBoundingClientRect().top); return Math.abs(a - b) < 2; })()`), 'its buttons side by side');
    await abroad.click(`document.querySelector('#suggesting .primary')`);
    await abroad.js(`document.getElementById('name').value = 'Gina'; document.getElementById('code').value = 'WRONG1'; 1`); // it would be sent
    await abroad.click(`document.getElementById('joinGo')`);
    const fix = new URL(await abroad.js(`window.opened`)).searchParams;
    assert.deepEqual([fix.get('template'), fix.get('language'), fix.get('now')], ['translation.yml', language.code, await abroad.js(`document.getElementById('joinGo').textContent`)]);
    assert.equal(language.texts[fix.get('key')].text, fix.get('now'));
    await abroad.click(`document.querySelector('#suggesting .primary')`);
    await abroad.click(`document.querySelector('label[for=language]')`);
    assert.equal(new URL(await abroad.js(`window.opened`)).searchParams.get('key'), 'guest.language', 'the page’s own key');
    await sleep(300);
    assert.equal(await abroad.js(`document.querySelector('#join #status')?.textContent ?? ''`), '', 'nothing was sent');
    await abroad.js(`document.getElementById('name').value = document.getElementById('code').value = ''; 1`);
    assert.ok(await abroad.js(`!document.getElementById('join').hidden && !document.documentElement.classList.contains('picking')`));
    if (await abroad.overflow()) amiss.push(`${pack}: Suggest a fix is too wide`);
    await abroad.click(`document.querySelector('#suggesting button:last-child')`);
    assert.ok(await abroad.js(`!document.getElementById('suggesting').matches(':popover-open')`));
    // A wrong code: the reason is above Join, not over it, and in sight on a short phone.
    await abroad.type('#name', 'Gina');
    await abroad.type('#code', 'WRONG1');
    await abroad.click(`document.getElementById('joinGo')`);
    await abroad.until(`document.querySelector('#join #status')?.textContent && !document.getElementById('join').hidden`);
    if (await abroad.js(`document.getElementById('status').getBoundingClientRect().bottom > Math.min(620, document.getElementById('joinGo').getBoundingClientRect().top)`)) amiss.push(`${pack}: the message covers Join, or is out of sight`);
    await fits('wrong');
    await abroad.js(`document.getElementById('name').value = document.getElementById('code').value = ''; 1`);
    await abroad.type('#name', 'Gina');
    await abroad.type('#code', await admin.text('code'));
    await abroad.click(`document.getElementById('joinGo')`);
    await abroad.until(`document.getElementById('songsTitle').textContent === '${title}' && document.querySelectorAll('#songs li button').length`);
    await fits('songs');
    await abroad.click(`[...document.querySelectorAll('#songs li button')].at(-1)`);
    await abroad.until(`document.getElementById('ask').open`);
    await fits('ask');
    await abroad.click(`document.getElementById('askCancel')`);
    await abroad.click(`document.getElementById('tabQueue')`);
    await fits('queue');
    // Editing the name while a message is up: it stays over the page and moves nothing in the form.
    await abroad.js(`document.getElementById('status').textContent = 'Added'; document.getElementById('me').click()`);
    if (await abroad.js(`document.getElementById('join').hidden || !!document.querySelector('#join #status')`)) amiss.push(`${pack}: a message in the way while editing`);
    await abroad.js(`document.getElementById('joinCancel').click()`);
    const tabs = await abroad.js(`['Add a song', 'Peel more', 'Queue (12)'].filter((w) => { const b = document.getElementById('tabAdd'), was = b.textContent; b.textContent = w; const cut = b.scrollWidth > b.clientWidth; b.textContent = was; return cut; })`);
    if (tabs.length) amiss.push(`cut off on a tab: ${tabs}`);
    await abroad.cdp('Page.close');
  }
  assert.deepEqual(amiss, []);
  // Admin offers the pack for this computer's language, once.
  await inApp.js(`window.withPacks = true; document.getElementById('addonToast').hidden = true; 1`);
  back.close();
  const swiss = new WebSocket(`${BASE.replace('http', 'ws')}/api/party`);
  await new Promise((r) => { swiss.onopen = r; });
  swiss.send(JSON.stringify({ ...helperHello, language: 'it-CH' }));
  await sleep(1000);
  await inApp.js(`document.getElementById('tab-addons').click()`);
  await inApp.until(`!document.getElementById('addonToast').hidden && document.getElementById('addonToastTitle').textContent.includes('Italiano')`);
  await inApp.shot('admin-language-offer');
  await inApp.js(`document.getElementById('addonToastNo').click()`);
  await inApp.js(`document.getElementById('tab-addons').click()`);
  await sleep(500);
  assert.ok(await inApp.js(`document.getElementById('addonToast').hidden`), 'offered once');
  // The TV and the casting page in the host's language (#153): the computer's, or the one the host chose. A few words of
  // Thai too, which has no spaces, and the pretend language, whose texts are 40% longer.
  const asHost = new WebSocket(`${BASE.replace('http', 'ws')}/api/party`);
  await new Promise((r) => { asHost.onopen = r; });
  asHost.send(JSON.stringify({ type: 'hello', role: 'admin', key: KEY }));
  swiss.send(JSON.stringify({ type: 'language', code: 'th', name: 'ไทย', texts: { 'tv.join': 'เข้าร่วม', 'tv.upNext': 'คนต่อไป', 'tv.whoFirst': 'ใครจะร้องเพลงเป็นคนแรกของค่ำคืนนี้กันนะ', 'tv.scan': 'สแกนรหัสนี้ด้วยโทรศัพท์เพื่อเพิ่มเพลงที่คุณอยากร้อง', 'tv.singIn': 'ร้องในอีก {n}', 'tv.warmUp': 'เตรียมเสียงให้พร้อม', 'tv.paused': 'หยุดชั่วคราว' } }));
  const screen = await page(`${BASE}/tv#key=${KEY}&join=127.0.0.1:8798`, 1920, 1080), casting = await page(`${BASE}/cast#key=${KEY}&join=127.0.0.1:8798`, 900, 700);
  const tooLong = [];
  // Admin too (#154). What a page of it says, tab by tab: its text, menus, tips and what screen readers hear.
  const PARTS = [['tab-live', '#livePanel'], ['tab-songs', '#songsPanel'], ['tab-voice', '#voicePanel'], ['tab-addons', '#addonsPanel'], ['gear', '#settingsPanel']];
  const inAdmin = async (p, each) => {
    const out = {};
    for (const [open, panel] of PARTS) {
      await p.js(`(() => { if (document.getElementById('settingsPanel').hidden || '${open}' !== 'gear') document.getElementById('${open}').click(); })()`);
      await p.until(`!document.querySelector('${panel}').hidden`);
      await sleep(400);
      out[open] = await p.js(`[...document.querySelectorAll('header, header *, ${panel} *')].filter((n) => n.checkVisibility() || n.tagName === 'OPTION').flatMap((n) => [
        ...[...n.childNodes].filter((c) => c.nodeType === 3).map((c) => c.data.trim()), ...['data-tip', 'title', 'aria-label', 'placeholder'].map((a) => n.getAttribute(a))]).filter(Boolean)`);
      await each?.(open, panel);
    }
    await p.js(`document.getElementById('settingsDone').click(); document.getElementById('tab-live').click()`);
    return out;
  };
  const asComputer = await inAdmin(admin); // in Italian by now, as the computer is
  for (const [language, join, castTo] of [['', 'Partecipa', 'Trasmetti su una TV'], ['ja', '参加', 'テレビにキャスト'], ['th', 'เข้าร่วม', 'Cast to a TV'], ['en-XA', '[Jöîñ ~~]', '[Çášt tö á TV ~~~~~]']]) {
    if (language) asHost.send(JSON.stringify({ type: 'set', language }));
    await screen.cdp('Page.bringToFront');
    await screen.until(`document.querySelector('#join strong').textContent === ${JSON.stringify(join)}`);
    await casting.until(`document.querySelector('h1').textContent === ${JSON.stringify(castTo)}`);
    const name = language || 'it';
    if (await casting.overflow()) tooLong.push(`${name}: casting`);
    await inApp.cdp('Page.bringToFront');
    await inApp.until(`document.documentElement.lang === '${name === 'en-XA' ? 'en' : name}' && document.getElementById('tab-live').textContent.includes('Live') === ${name === 'th'}`);
    await inApp.js(`document.getElementById('addonToastNo').click()`);
    if (name === 'ja') { // one of OpenSing's own, as it runs: what it does in the host's language, not its own English note
      const does = await inApp.js(`document.querySelector('#addonList details.addon[data-name=banana-welcome]').textContent`);
      assert.ok(does.includes('新しく歌う人が来るたびに') && !does.includes('Its own note.'), does);
    }
    await inAdmin(inApp, async (open, panel) => {
      if (await inApp.overflow()) tooLong.push(`${name}: admin ${open} is too wide`);
      const cut = await inApp.js(`[...document.querySelectorAll('header button, ${panel} button, ${panel} label, ${panel} summary')].filter((b) => b.checkVisibility() && !b.dataset.tip && b.scrollWidth > b.clientWidth + 1 && getComputedStyle(b).display !== 'inline').map((b) => b.textContent.trim().slice(0, 40))`);
      if (cut.length) tooLong.push(`${name}: admin ${open}, cut off: ${cut.join(' | ')}`);
      await inApp.shot(`admin-${name}-${open}`);
    });
    // Every text of OpenSing's own on the stage, with the countdown's longest put in its box.
    tooLong.push(...await screen.js(`import('/i18n.js').then(({ t }) => {
      const out = [], stage = document.getElementById('stage').className, now = document.getElementById('now').textContent, after = document.getElementById('after').textContent;
      const check = (what, n) => { const r = n.getBoundingClientRect(); if (n.scrollWidth > n.clientWidth + 1 || n.scrollHeight > n.clientHeight + 6 || r.left < 0 || r.right > innerWidth || r.bottom > innerHeight) out.push('${name}: ' + what + ' ' + n.textContent); };
      const count = document.getElementById('count'), words = document.getElementById('countText'), was = [count.hidden, words.textContent];
      count.hidden = false;
      for (const text of [t('tv.singIn', { n: 88 }), t('tv.paused')]) { words.textContent = text; check('countdown', count); }
      [count.hidden, words.textContent] = was;
      document.getElementById('stage').classList.remove('singing');
      for (const [a, b] of [['tv.whoFirst', 'tv.scan'], ['tv.makingNext', 'tv.soon'], ['tv.noLyrics', 'tv.scan']]) {
        document.getElementById('now').textContent = t(a); document.getElementById('after').textContent = t(b);
        check('stage', document.getElementById('now')); check('stage', document.getElementById('after'));
      }
      check('join', document.querySelector('#join strong'));
      if (document.getElementById('joinCode').offsetParent) check('code', document.getElementById('joinCode'));
      for (const n of document.querySelectorAll('#warm span:first-child')) check('warm up', n);
      document.getElementById('now').textContent = t('tv.whoFirst'); document.getElementById('after').textContent = t('tv.scan');
      return out;
    })`));
    await screen.shot(`tv-${name}`);
    await casting.shot(`cast-${name}`);
  }
  assert.deepEqual(tooLong, []);
  // Changed while it is open, it reads as when it is opened in that language: nothing is left from the one before.
  asHost.send(JSON.stringify({ type: 'set', language: 'ja' }));
  await admin.cdp('Page.bringToFront');
  await admin.until(`document.documentElement.lang === 'ja'`);
  await admin.cdp('Page.reload');
  await sleep(500);
  await admin.until(`document.documentElement.lang === 'ja' && document.getElementById('code')?.textContent`);
  await sleep(1500);
  await admin.js(`if (document.getElementById('session').open) document.getElementById('carryOn').click()`);
  const asOpened = await inAdmin(admin);
  assert.equal(await admin.js(`localStorage.adminLanguage`), 'ja', 'the next time it opens in it from the start');
  // What the host has begun stays: words typed in an add-on's card. Half a list's deletion doesn't: its warning is gone.
  await admin.js(`(() => { document.querySelector('#hostCards input').value = 'half a sentence'; [...document.querySelectorAll('#chips button')].find((b) => b.textContent === 'イタリア').click(); document.getElementById('listDelete').click(); })()`);
  const listsBefore = await admin.js(`document.querySelectorAll('#chips button').length`);
  for (const language of ['it', 'ja']) {
    asHost.send(JSON.stringify({ type: 'set', language }));
    await admin.until(`document.documentElement.lang === '${language}'`);
    await sleep(500);
  }
  assert.equal(await admin.js(`document.querySelector('#hostCards input').value`), 'half a sentence');
  assert.equal(await admin.js(`document.getElementById('listName').value`), 'イタリア', 'the first lists too');
  await admin.js(`(() => { const n = document.getElementById('listName'); n.value += ' '; n.onchange(); })()`);
  await admin.js(`document.getElementById('listDelete').click()`);
  await sleep(500);
  assert.equal(await admin.js(`document.querySelectorAll('#chips button').length`), listsBefore, 'one press deletes no list');
  assert.equal(await admin.text('listDelete'), 'もう一度押すと削除');
  await sleep(4100); // the warning's time
  await admin.js(`document.querySelector('#hostCards input').value = ''; document.querySelector('#chips button').click()`);
  assert.deepEqual(await inAdmin(admin), asOpened);
  assert.notDeepEqual(asComputer, asOpened);
  assert.deepEqual(await admin.js(`[...document.getElementById('language').options].map((o) => o.text)`), ['このパソコンの言語', 'English', 'Italiano（ベータ版）', '日本語（ベータ版）', 'ไทย']);
  assert.ok(await admin.js(`!document.getElementById('languageAuto').hidden && document.getElementById('languageAuto').textContent.includes('自動で作られた')`));
  await admin.js(`(() => { const l = document.getElementById('language'); l.value = 'it'; l.dispatchEvent(new Event('change')); })()`);
  await admin.until(`document.documentElement.lang === 'it' && document.getElementById('settingsTitle').textContent === 'Impostazioni'`);
  await screen.until(`document.documentElement.lang === 'it'`);
  // What the party said before the language changed is said again: a song being made, one without lyrics, and the reason
  // in Chrome's words while casting. With states of our own, so no other comes to put it right.
  const pretend = await page(null, 1920, 1080);
  await pretend.cdp('Page.addScriptToEvaluateOnNewDocument', { source: `window.WebSocket = class { static OPEN = 1; static CLOSED = 3; readyState = 1; constructor() { window.ws = this; setTimeout(() => this.onopen()); } send() {} close() {} };
    const real = window.fetch; window.fetch = (u, ...a) => (String(u).endsWith('/lyrics.json') ? Promise.resolve(new Response('{"lines":[]}')) : real(u, ...a));` });
  await pretend.cdp('Page.navigate', { url: `${BASE}/tv#key=${KEY}&join=127.0.0.1:8798` });
  await pretend.until(`window.ws?.onmessage && document.getElementById('now').textContent`);
  const tongues = await (await fetch(`${BASE}/api/languages`)).json();
  const says = (language, more) => pretend.js(`ws.onmessage({ data: ${JSON.stringify(JSON.stringify({ type: 'state', language, languages: tongues, queue: [], current: null, helper: true, playing: false, take: 1, rest: null, requests: 'open',
    set: { sync: 0, screenDelay: 0, requests: 'open', out: 'computer' }, session: { code: 'BANANA' }, ...more }))} }); 1`);
  const making = [{ qid: 'a', singer: 'Marco', title: 'Respect', artist: '', colour: 1, job: { stage: 'working', step: { code: 'making.lyrics' } } }];
  await says('en', { queue: making });
  await pretend.until(`document.getElementById('now').textContent === 'Making Marco’s song'`);
  const inEnglish = await pretend.text('after');
  await says('it', { queue: making });
  await pretend.until(`document.getElementById('now').textContent === 'Sto preparando la canzone di Marco'`);
  assert.notEqual(await pretend.text('after'), inEnglish);
  assert.match(await pretend.text('after'), /testo/, 'its step too');
  // Its only song failed: the TV says so, not that it is being made. One still being made comes first (#252).
  const lost = { ...making[0], qid: 'c', singer: 'Ann', title: 'Hello', job: { stage: 'failed', error: 'No audio' } };
  await says('en', { queue: [lost] });
  await pretend.until(`document.getElementById('now').textContent === 'Couldn’t make this song'`);
  assert.deepEqual([await pretend.text('label'), await pretend.text('after')], ['Ann', 'Hello']);
  await says('en', { queue: [lost, ...making] });
  await pretend.until(`document.getElementById('now').textContent === 'Making Marco’s song'`);
  const alone = { current: { qid: 'b', song: 'none', singer: 'Marco', title: 'Respect', artist: '', colour: 1 }, player: { take: 1, phase: 'playing', pos: 5, dur: 100 } };
  await says('it', alone);
  await pretend.until(`document.getElementById('now').textContent === 'Testo non trovato'`);
  await says('ja', alone);
  await pretend.until(`document.getElementById('now').textContent === '歌詞が見つかりません' && document.getElementById('after').textContent === 'Respect'`);
  // Another language while one is still loading: at once, not after it.
  await says('it', alone);
  await says('en', alone);
  await pretend.until(`document.getElementById('now').textContent === 'No lyrics found'`, 1500);
  // Full screen, shown while the mouse moves, covers nothing: not the singer, the song, the words, the countdown or the code (#257).
  for (const [width, height] of [[1920, 1080], [1280, 720]]) {
    await pretend.cdp('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
    for (const singing of [true, false]) {
      assert.deepEqual(await pretend.js(`(() => {
        document.getElementById('stage').classList.toggle('singing', ${singing}); document.body.classList.remove('idle');
        document.getElementById('singer').textContent = 'A singer with quite a long name'; document.getElementById('count').hidden = false; document.getElementById('countText').textContent = 'Sing in 88';
        const box = (id) => document.getElementById(id).getBoundingClientRect(), f = box('full');
        return ['singer', 'song', 'lyrics', 'now', 'count', 'join', 'logo'].filter((id) => { const r = box(id); return r.width && f.left < r.right && r.left < f.right && f.top < r.bottom && r.top < f.bottom; });
      })()`), [], `${width}, singing: ${singing}`);
    }
  }
  await pretend.cdp('Page.close');
  asHost.send(JSON.stringify({ type: 'set', language: 'en' }));
  await screen.until(`document.querySelector('#join strong').textContent === 'Join' && document.documentElement.lang === 'en'`);
  await admin.until(`[...document.querySelectorAll('#chips button')].some((b) => b.textContent === 'Italy')`); // a space typed after its translation didn't save that as its name
  await screen.cdp('Page.close');
  await casting.cdp('Page.close');
  asHost.close();
  // Added another way while it is on offer: the box goes.
  await inApp.js(`localStorage.removeItem('languageOffered.it'); document.getElementById('tab-addons').click()`);
  await inApp.until(`!document.getElementById('addonToast').hidden`);
  await inApp.js(`(() => { const was = window.opensing.addons.list; window.opensing.addons.list = async () => { const l = await was(); return { ...l, here: [...l.here, { name: 'language-italian', title: 'Italiano', description: '', version: '1.0.0', source: 'a-streetcoder/OpenSing', off: false }] }; }; document.getElementById('tab-addons').click(); })()`);
  await inApp.until(`document.getElementById('addonToast').hidden`);
  // Folder results on screen follow a change of language too. An English phone stays in English, so this one has chosen it.
  await phone.cdp('Page.bringToFront');
  await phone.js(`document.getElementById('tabAdd').click()`);
  await phone.js(`(() => { const q = document.getElementById('q'); q.value = 'zzzz'; q.dispatchEvent(new Event('input')); })()`);
  await sleep(600);
  await phone.js(`localStorage.setItem('language', 'en-x-banana')`);
  swiss.send(JSON.stringify({ type: 'language', code: 'en-x-banana', name: 'Test', texts: { 'guest.songs.found': 'FOUND', 'guest.folder': 'FOLDER' } }));
  await phone.until(`document.documentElement.lang === 'en-x-banana' && document.getElementById('songsTitle').textContent === 'FOUND' && document.getElementById('folderTitle').textContent === 'FOLDER'`).catch(async (e) => { throw new Error(`${e.message}: ${await phone.js(`JSON.stringify([document.documentElement.lang, localStorage.language, document.getElementById('songsTitle').textContent, document.getElementById('folderTitle').textContent, document.getElementById('q').value])`)} ${await (await fetch(`${BASE}/api/languages`)).text()}`); });
  assert.equal(await phone.js(`document.getElementById('q').value`), 'zzzz');
  // Every pack of ours on the phone, admin and the TV: each shows it, and nothing is cut off or too wide.
  {
    const boss = new WebSocket(`${BASE.replace('http', 'ws')}/api/party`);
    await new Promise((r) => { boss.onopen = r; });
    boss.send(JSON.stringify({ type: 'hello', role: 'admin', key: KEY }));
    const big = await page(`${BASE}/tv#key=${KEY}&join=127.0.0.1:8798`, 1920, 1080);
    await phone.js(`(() => { const q = document.getElementById('q'); q.value = ''; q.dispatchEvent(new Event('input')); })()`);
    await phone.cdp('Emulation.setDeviceMetricsOverride', { width: 360, height: 740, deviceScaleFactor: 1, mobile: true });
    const tight = [], seen = (p) => p.js(`[...document.querySelectorAll('button, label, h2, .dropdown')].filter((b) => b.checkVisibility() && b.textContent.trim() && !b.closest('#controlsMenu') && (b.scrollWidth > b.clientWidth + 1 || b.closest('nav') && b.scrollWidth > b.clientWidth)).map((b) => b.textContent.trim().slice(0, 40))`);
    for (const folder of readdirSync(new URL('../addons/', import.meta.url)).filter((n) => n.startsWith('language-'))) {
      const { language: l } = JSON.parse(readFileSync(new URL(`../addons/${folder}/addon.json`, import.meta.url), 'utf8'));
      const words = Object.fromEntries(Object.entries(l.texts).map(([k, w]) => [k, w.text]));
      swiss.send(JSON.stringify({ type: 'language', code: l.code, name: l.name, beta: true, texts: words }));
      boss.send(JSON.stringify({ type: 'set', language: l.code }));
      await phone.until(`[...document.getElementById('language').options].some((o) => o.value === '${l.code}')`);
      await phone.js(`(() => { const s = document.getElementById('language'); s.value = '${l.code}'; s.dispatchEvent(new Event('change')); })()`);
      for (const p of [phone, admin, big]) await p.until(`document.documentElement.lang === '${l.code}'`);
      await phone.until(`document.getElementById('songsTitle').textContent === ${JSON.stringify(words['guest.songs.ready'])}`);
      // The song window's buttons: a word is never split, and each fits.
      for (const k of ['guest.ask.add', 'guest.ask.host', 'guest.ask.adding']) {
        const tall = await phone.js(`(() => { const d = document.getElementById('ask'), b = document.getElementById('askGo'); d.showModal(); b.textContent = ${JSON.stringify(words[k])}; const r = document.createRange(); r.selectNodeContents(b); const lines = new Set([...r.getClientRects()].map((x) => Math.round(x.top))).size; const out = [lines, d.scrollWidth <= d.clientWidth]; d.close(); return out; })()`);
        if (tall[0] > 1 || !tall[1]) tight.push(`${l.code} ${k}: ${tall}`);
      }
      for (const id of ['tabAdd', 'tabQueue', 'tabMore']) {
        await phone.js(`document.getElementById('${id}')?.click()`);
        await phone.js(`document.getElementById('tabQueue').textContent = document.getElementById('tabQueue').textContent.replace(/\\d+/, '12')`);
      const cut = await seen(phone);
        if (await phone.overflow() > 0 || cut.length) tight.push(`${l.code} ${id}: ${cut}`);
        if (id !== 'tabMore') await phone.shot(`pack-${l.code}-${id}`);
      }
      for (const id of ['tab-live', 'tab-songs', 'tab-voice', 'tab-addons']) {
        await admin.js(`document.getElementById('${id}')?.click()`);
        const cut = await seen(admin);
        if (await admin.overflow() > 0 || cut.length) tight.push(`${l.code} admin ${id}: ${cut}`);
      }
      await admin.js(`document.getElementById('tab-live')?.click()`);
      await admin.shot(`pack-${l.code}-admin`);
      if (await big.overflow() > 0) tight.push(`${l.code}: the TV is too wide`);
      await big.shot(`pack-${l.code}-tv`);
    }
    assert.deepEqual(tight, []);
    boss.close();
  }
  swiss.close();
  assert.deepEqual(problems, []);
  console.log('All page checks passed');
} catch (e) {
  failed = true;
  console.error(String(e.stack).replaceAll(KEY, 'HIDDEN'));
  if (problems.length) console.error('Page errors:', problems.join('\n').replaceAll(KEY, 'HIDDEN'));
} finally {
  kill(chrome);
  kill(dev);
  await sleep(1500);
  process.chdir(MAIN);
  for (const d of [stateDir, profile, root]) { try { rmSync(d, { recursive: true, force: true, maxRetries: 10, retryDelay: 500 }); } catch (e) { console.error('cleanup:', e.message); } }
}
process.exit(failed ? 1 : 0);
