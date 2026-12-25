// Runs the real Worker locally with its own temporary storage: npm run check
import assert from 'node:assert/strict';
import { spawn, execFileSync } from 'node:child_process';
import { readFileSync, rmSync } from 'node:fs';
import { networkInterfaces } from 'node:os';
import { relay } from '../relay.mjs';

const PORT = 8799;
const BASE = `http://127.0.0.1:${PORT}`;
const STATE = 'helper/.tmp/check-state';
const KEY = readFileSync('.dev.vars', 'utf8').match(/^HOST_KEY=(.+)$/m)[1].trim();
const WRANGLER = 'node_modules/wrangler/bin/wrangler.js';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// The public id add-ons are given for a guest (src/index.js), and a queue as add-ons are told it.
const guestId = (gid) => { let h = 5381; for (const c of gid) h = ((h * 33) ^ c.charCodeAt(0)) >>> 0; return `g${h.toString(36)}`; };
const asTold = (queue) => queue.map(({ qid, song, title, artist, singer }) => ({ qid, song, title, artist, singer }));

rmSync(STATE, { recursive: true, force: true });
execFileSync(process.execPath, [WRANGLER, 'd1', 'migrations', 'apply', 'opensing', '--local', '--persist-to', STATE], {
  env: { ...process.env, CI: '1' },
});
let dev = spawn(
  process.execPath,
  [WRANGLER, 'dev', '--ip', '127.0.0.1', '--port', String(PORT), '--inspector-port', '9239', '--persist-to', STATE, '--var', 'BREAK_SECONDS:2', '--var', 'FX_CLEANUP_FAILS:echoechoech'],
  { stdio: 'ignore' },
);

// from: pretend to be another device on the Wi-Fi. base: connect somewhere else, such as through the relay.
async function client(hello, { from, base = BASE } = {}) {
  const ws = new WebSocket(`${base.replace('http', 'ws')}/api/party`, from ? { headers: { 'CF-Connecting-IP': from } } : undefined);
  const c = { ws, log: [], state: null, send: (m) => ws.send(JSON.stringify(m)) };
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    c.log.push(m);
    if (m.type === 'state') c.state = m;
  };
  ws.onclose = (e) => {
    c.closed = e.code;
  };
  await new Promise((ok, no) => {
    ws.onopen = ok;
    ws.onerror = () => no(new Error('WebSocket failed to open'));
  });
  if (hello) c.send({ type: 'hello', ...hello });
  return c;
}

async function until(test, what) {
  for (let i = 0; i < 100; i++) {
    if (await test()) return; // a condition may need to ask the server
    await sleep(50);
  }
  assert.fail(`timed out: ${what}`);
}

let failed = false;
try {
  for (let i = 0; ; i++) {
    try {
      if ((await fetch(`${BASE}/api/songs`, { headers: { Authorization: `Bearer ${KEY}` } })).ok) break;
    } catch {
      // still starting
    }
    if (i > 80) throw new Error('The Worker did not start');
    await sleep(500);
  }
  const A = 'aaaaaaaaaaa';
  const B = 'bbbbbbbbbbb';
  const auth = { Authorization: `Bearer ${KEY}` };

  // Files need the host key.
  const file = `${BASE}/api/files/${A}/backing.m4a`;
  assert.equal((await fetch(file)).status, 401);
  assert.equal((await fetch(file, { method: 'PUT', body: 'x', headers: { Authorization: 'Bearer wrong' } })).status, 401);
  assert.equal((await fetch(file, { method: 'PUT', body: 'sound', headers: auth })).status, 204);
  assert.equal(await (await fetch(file, { headers: auth })).text(), 'sound');
  assert.equal((await fetch(`${BASE}/api/files/${A}/other.txt`, { headers: auth })).status, 404);
  assert.equal((await fetch(`${BASE}/api/files/${A}/lead1.m4a`, { headers: auth })).status, 404);
  assert.equal((await fetch(`${BASE}/api/files/${A}/lead2.m4a`, { headers: auth })).status, 404);
  // A song's saved words have a size limit.
  const words = `${BASE}/api/files/${A}/words.txt`;
  assert.equal((await fetch(words, { method: 'PUT', body: 'Sing a line', headers: auth })).status, 204);
  assert.equal((await fetch(words, { method: 'PUT', body: 'x'.repeat(2000 * 2001 + 1), headers: auth })).status, 413);
  assert.equal(await (await fetch(words, { headers: auth })).text(), 'Sing a line');

  // Other sites can't connect, nor can a TV with the wrong key.
  const evil = await fetch(`${BASE}/api/party`, { headers: { Upgrade: 'websocket', Origin: 'https://evil.example' } }).catch(() => null);
  assert.ok(!evil || evil.status === 403 || evil.status === 426);
  const bad = await client({ role: 'tv', key: 'wrong' });
  await until(() => bad.log.some((m) => m.type === 'denied'), 'wrong key refused');
  const silent = await client();
  silent.send({ type: 'next', from: null });

  // Guests need the session's code. It's made the first time, and the host sees it.
  const host = await client({ role: 'admin', key: KEY });
  await until(() => host.state, 'the host sees the session');
  let CODE = host.state.session.code;
  assert.match(CODE, /^[A-Z0-9]{6}$/);
  assert.equal((await fetch(`${BASE}/api/songs`)).status, 401, 'the song list needs the code');
  assert.equal((await fetch(`${BASE}/api/songs`, { headers: { 'X-Session-Code': 'WRONG1' } })).status, 401);
  assert.equal((await fetch(`${BASE}/api/songs`, { headers: { 'X-Session-Code': CODE.toLowerCase() } })).status, 200, 'any case works');
  // The party answers a goodbye: the helper waits for that before it comes back (opensing.refresh).
  const leaving = new WebSocket(`${BASE.replace('http', 'ws')}/api/party`);
  await new Promise((r) => { leaving.onopen = r; });
  const left = new Promise((r) => { leaving.onclose = (e) => r(e.wasClean); });
  leaving.close();
  assert.equal(await Promise.race([left, sleep(2000)]), true, 'closed at once, by both sides');
  const noCode = await client({ role: 'guest', gid: 'eve-eve-eve-eve-1', name: 'Eve' });
  const wrong = await client({ role: 'guest', gid: 'eve-eve-eve-eve-1', name: 'Eve', code: 'WRONG1' });
  await until(() => noCode.closed === 4002 && wrong.closed === 4002, 'no code or a wrong one is refused');
  assert.deepEqual(wrong.log.find((m) => m.type === 'refused').text, { code: 'guest.wrongCode' });
  assert.ok(!host.state.singers.includes('Eve'), 'refused guests aren’t singers');
  host.ws.close();

  const ann = await client({ role: 'guest', gid: 'ann-ann-ann-ann-1', name: 'Ann', code: ` ${CODE.slice(0, 3).toLowerCase()} ${CODE.slice(3)}` });
  const bob = await client({ role: 'guest', gid: 'bob-bob-bob-bob-1', name: 'Bob', code: CODE });
  const tv = await client({ role: 'tv', key: KEY });
  const admin = await client({ role: 'admin', key: KEY });
  await until(() => ann.state && bob.state && tv.state && admin.state, 'first state');
  const badAdmin = await client({ role: 'admin', key: 'wrong' });
  await until(() => badAdmin.log.some((m) => m.type === 'denied'), 'wrong admin key refused');
  assert.equal(silent.log.length, 0);

  // Admin sees how many phones are connected, before anyone asks for a song (#185): not the TV, admin, the
  // refused or the silent, and a second tab of the same guest counts once. A phone leaving: Kim, near the end.
  assert.equal(admin.state.phones, 2, 'Ann and Bob are connected');
  assert.ok(!('phones' in ann.state), 'only admin is told');
  const ann2 = await client({ role: 'guest', gid: 'ann-ann-ann-ann-1', name: 'Ann', code: CODE });
  await until(() => ann2.state, 'Ann opened a second tab');
  await sleep(200); // admin hears of it in the same broadcast
  assert.equal(admin.state.phones, 2, 'Ann counted once');
  ann2.ws.close();

  // Songs wait while there's no helper, and turns are fair.
  ann.send({ type: 'add', id: A, title: 'One', artist: 'X' });
  ann.send({ type: 'add', id: B, title: 'Two', artist: 'X' });
  await until(() => tv.state.queue.length === 2, 'Ann added two');
  bob.send({ type: 'add', id: B, title: 'Two', artist: 'X' });
  await until(() => tv.state.queue.length === 3, 'Bob added one');
  assert.deepEqual(tv.state.queue.map((q) => q.singer), ['Ann', 'Bob', 'Ann']);
  assert.ok(!JSON.stringify(bob.state).includes('ann-ann'), 'guest IDs stay private');
  ann.send({ type: 'add', id: '../../secret', title: 'Bad', artist: '' });
  bob.send({ type: 'remove', qid: tv.state.queue[0].qid });
  for (const type of ['next', 'set', 'make', 'approve']) bob.send({ type, from: null, requests: 'closed', items: [{ id: A, title: 'x' }] });

  // The helper gets one job at a time and keeps it after reconnecting.
  let helper = await client({ role: 'helper', key: KEY, busy: null });
  const jobs = () => helper.log.filter((m) => m.type === 'job').map((m) => m.id);
  await until(() => jobs().length === 1, 'first job');
  assert.deepEqual(jobs(), [A]);
  assert.equal(tv.state.queue.length, 3, 'a guest cannot remove others, skip or add a bad ID');
  assert.equal(tv.state.current, null);
  assert.equal(tv.state.requests, 'open');
  assert.ok(!('wishes' in bob.state) && !('singers' in bob.state), 'guests only get what they need');
  helper.ws.close();
  await until(() => tv.state.helper === false, 'helper shown as off');
  helper = await client({ role: 'helper', key: KEY, busy: A });
  await until(() => tv.state.helper === true, 'helper shown as on');
  await sleep(200);
  assert.deepEqual(jobs(), []);

  // Searching elsewhere is the host's secret: while it's locked, nobody sees it and the server ignores a search.
  assert.equal(ann.state.external, false, 'external search is hidden while locked');
  ann.send({ type: 'search', q: 'hello' });
  await sleep(200);
  assert.ok(!helper.log.some((m) => m.type === 'search'), 'a locked search never reaches the helper');
  admin.send({ type: 'set', banana: true });
  await until(() => admin.state.set.banana === true, 'unlocked');
  assert.equal(ann.state.external, false, 'still hidden: this helper has no add-on');

  // Search results go only to the guest who asked.
  ann.send({ type: 'search', q: 'hello' });
  await until(() => helper.log.some((m) => m.type === 'search'), 'search reached the helper');
  const { rid } = helper.log.find((m) => m.type === 'search');
  helper.send({ type: 'results', rid, items: [{ id: A, title: 'One' }, { id: 'bad' }] });
  await until(() => ann.log.some((m) => m.type === 'results'), 'results');
  assert.equal(ann.log.find((m) => m.type === 'results').items.length, 1);
  assert.ok(!bob.log.some((m) => m.type === 'results'));
  admin.send({ type: 'set', banana: false });
  await until(() => admin.state.set.banana === false, 'locked again');

  // A failed song keeps its place, a ready one plays, and retrying works.
  helper.send({ type: 'failed', id: A, error: 'No audio' });
  await until(() => jobs().includes(B), 'second job');
  helper.send({ type: 'done', id: B, title: 'Two!', artist: 'Y', duration: 10, lyrics: 'aligned', stats: {} });
  await until(() => tv.state.queue[1].job === undefined, 'song B ready');
  assert.equal(tv.state.queue[0].job.error, 'No audio');
  assert.equal((await (await fetch(`${BASE}/api/songs`, { headers: { Authorization: `Bearer ${KEY}` } })).json())[0].title, 'Two!');
  admin.send({ type: 'next', from: null });
  admin.send({ type: 'next', from: null }); // a double click
  await until(() => tv.state.current, 'playing');
  await sleep(200);
  assert.equal(tv.state.current.singer, 'Bob');
  assert.deepEqual(tv.state.queue.map((q) => q.title), ['One', 'Two!']);
  admin.send({ type: 'retry', id: A, upload: true });
  await until(() => jobs().includes(A), 'retry');
  assert.equal(helper.log.findLast((m) => m.type === 'job').upload, true);

  // A newer helper takes over from the old one.
  const helperHello = { role: 'helper', key: KEY, busy: null, gpu: 'Test card', language: 'it-IT', maker: 2,
    addons: { hello: { title: 'Hello', status: { text: 'Hi' } }, quiz: { title: 'Quiz' } },
    hostButtons: [{ id: 'quiz', label: 'Star' }], host: [{ id: 'quiz', title: 'Announce', note: 'Tell everyone.', fields: [{ name: 'say', label: 'What' }], actions: [{ name: 'go', label: 'Announce', primary: true }] }, ...['h1', 'h2', 'h3', 'h4'].map((id) => ({ id, title: id }))], makers: [{ id: 'far-away', label: 'Far away' }, { id: 'Bad Id', label: 'x' }, { id: 'asleep', label: 'Asleep', ready: false, why: 'Paste your key first' }],
    now: [{ id: 'quiz', title: 'Rate', labels: ['1', { value: '2', label: 'Due' }, '3', { value: '3', label: 'again' }, { label: 'no value' }] }, ...['b2', 'b3', 'b4'].map((id) => ({ id, title: id, labels: ['ok', 'Sounds good now'] }))],
    request: [{ name: 'extras.note', label: 'A note for the host' }, { name: 'extras.mood', label: 'Mood', kind: 'choice', fill: true, options: ['calm', { value: 'wild', label: 'Scatenato' }] }], colours: [{ name: 'Hot pink', c: '#ff4fa3', deep: '#3a0a22', pale: '#ffe6f2' }, { name: 'Bad', c: 'red' }],
    queue: [{ id: 'votes', label: 'Vote' }], browse: [{ id: 'quiz', title: 'Quiz' }, { id: 'Bad Id', title: 'x' }], songButtons: [{ id: 'quiz', label: 'Peel' }, { id: 'votes', label: 'Like', guests: true }, { id: 'Bad Id', label: 'x' }],
    guest: [{ id: 'vote', title: 'Cheer', note: 'Cheer for a singer.', fields: [{ name: 'for', label: 'Who' }], actions: [{ name: 'cheer', label: 'Cheer', primary: true, run: 'no' }] },
      { id: 'bar', pin: 'mark-1', title: 'Bar', note: 'For the bar.', fields: [{ name: 'n', label: 'Order' }], actions: [{ name: 'served', label: 'Served' }] }],
    effects: [{ id: 'quiz', label: '  Key  ', version: '1.0.0', choices: ['+1', ' -1 ', '', '+1', '123456789', 'a', 'seventh'] }, { id: 'Bad Id', label: 'x', choices: ['x'] }, { id: 'votes', label: 'None', choices: [] }] };
  const newer = await client(helperHello);
  // The helper connects again, as after a restart: newer stays the helper, its log going on with what it hears now.
  const rehello = async (more = {}) => {
    const hellos = newer.log.filter((m) => m.name === 'lists_changed' && m.data?.hello).length, again = await client();
    again.log = newer.log;
    Object.assign(newer, { ws: again.ws, send: again.send });
    again.send({ type: 'hello', ...helperHello, ...more });
    await until(() => newer.log.filter((m) => m.name === 'lists_changed' && m.data?.hello).length > hellos, 'the helper is back');
  };
  await until(() => helper.closed === 4000, 'old helper replaced');
  await until(() => newer.log.some((m) => m.type === 'job' && m.id === A), 'job handed over');
  const heard = (name) => newer.log.filter((m) => m.type === 'event' && m.name === name).map((m) => m.data);
  assert.deepEqual(heard('queue_changed'), [asTold(tv.state.queue)], 'a helper that connects hears the queue as it is');

  assert.equal(newer.log.findLast((m) => m.type === 'job').where, 'computer', 'songs are made on this computer unless the host chose otherwise');
  await until(() => admin.state.machine?.gpu === 'Test card', 'admin sees the helper’s machine');
  assert.deepEqual(admin.state.machine.addons, { hello: { title: 'Hello', status: { text: 'Hi' } }, quiz: { title: 'Quiz' } }, 'and what its add-ons say');
  assert.ok(!('machine' in tv.state), 'only admin sees the helper’s machine');
  newer.send({ type: 'failed', id: A, error: 'Out of memory' });
  await until(() => admin.state.queue.find((q) => q.song === A)?.job?.stage === 'failed', 'failed on this computer');
  admin.send({ type: 'retry', id: A });
  await until(() => newer.log.filter((m) => m.type === 'job').length === 2, 'Try again');
  // An add-on of the helper's may give guests more to do. A guest's page gets its description, a press goes to the
  // helper with their name and only the fields the card has, and the answer comes back to that guest alone.
  await until(() => ann.state.extras?.[0]?.title === 'Cheer', 'guests see the card');
  assert.deepEqual(ann.state.extras[0].actions, [{ name: 'cheer', label: 'Cheer', primary: true }], 'only what a page needs to draw it');
  assert.ok(!('extras' in tv.state) && !('extras' in admin.state), 'only guests get it');
  ann.send({ type: 'extra', addon: 'vote', action: 'cheer', values: { for: '  Bob  ', sneaky: 'x' } });
  await until(() => newer.log.some((m) => m.type === 'guest'), 'the helper is asked');
  const press = newer.log.find((m) => m.type === 'guest');
  assert.deepEqual([press.addon, press.action, press.values, press.name], ['vote', 'cheer', { for: 'Bob' }, 'Ann']);
  newer.send({ type: 'guestDone', rid: press.rid, addon: 'vote', ok: true, text: 'Ann cheers for Bob' });
  await until(() => ann.log.some((m) => m.type === 'extra'), 'the guest hears back');
  assert.deepEqual(ann.log.find((m) => m.type === 'extra'), { type: 'extra', addon: 'vote', ok: true, text: 'Ann cheers for Bob', toast: false });
  assert.ok(!bob.log.some((m) => m.type === 'extra'), 'nobody else does');
  ann.send({ type: 'extra', addon: 'vote', action: 'no-such-button', values: {} });
  await until(() => ann.log.filter((m) => m.type === 'extra').length === 2, 'a button that isn’t there');
  assert.equal(ann.log.findLast((m) => m.type === 'extra').ok, false);
  // A card behind a PIN: until a guest types it, their page gets its title and note and nothing else, and no press
  // reaches its add-on. Right, it opens for that guest alone; another PIN closes it. Five wrong ones and a phone waits.
  newer.send({ type: 'show', where: 'more', addon: 'bar', text: '1. A split for Bob' });
  const shut = { id: 'bar', title: 'Bar', note: 'For the bar.', fields: [], actions: [], shown: '', locked: true };
  const bar = (who) => who.state.extras.find((c) => c.id === 'bar'), asks = () => newer.log.filter((m) => m.type === 'guest' && m.addon === 'bar');
  const typePin = async (who, pin, opened) => {
    const n = asks().length, heard = who.log.filter((m) => m.type === 'extra').length;
    who.send({ type: 'pin', addon: 'bar', pin });
    await until(() => asks().length > n, 'the helper checks the PIN');
    assert.deepEqual([asks().at(-1).pin, asks().at(-1).action], [pin, undefined]);
    newer.send({ type: 'guestDone', rid: asks().at(-1).rid, addon: 'bar', pin: true, ok: !!opened, opened });
    if (!opened) await until(() => who.log.filter((m) => m.type === 'extra').length > heard, 'and says it is wrong');
  };
  await until(() => bar(ann), 'the card is there');
  assert.deepEqual([bar(ann), bar(bob)], [shut, shut]);
  ann.send({ type: 'extra', addon: 'bar', action: 'served', values: { n: '1' } });
  await until(() => ann.log.findLast((m) => m.type === 'extra').text?.code === 'guest.pin.again', 'closed: a press is refused');
  assert.equal(asks().length, 0, 'and its add-on hears nothing');
  await typePin(ann, '1111', '');
  assert.deepEqual([ann.log.findLast((m) => m.type === 'extra').text, bar(ann)], [{ code: 'guest.pin.wrong' }, shut]);
  await typePin(ann, '2468', 'mark-1');
  await until(() => bar(ann).shown === '1. A split for Bob', 'open, with what its add-on shows');
  assert.deepEqual([bar(ann).actions[0].name, bar(ann).fields[0].name, 'pin' in bar(ann), 'locked' in bar(ann)], ['served', 'n', false, false]);
  assert.deepEqual(bar(bob), shut, 'for this guest only');
  await typePin(ann, '2468', 'mark-0');
  await until(() => bar(ann).locked, 'a PIN from before it changed doesn’t open it');
  // The PIN changed (opensing.refresh): this guest's card closes at once, and without one it is open to everybody.
  await typePin(ann, '2468', 'mark-1');
  await until(() => !bar(ann).locked, 'open again');
  newer.send({ type: 'lock', addon: 'bar', pin: 'mark-2' });
  await until(() => bar(ann).locked, 'another PIN closes it');
  newer.send({ type: 'lock', addon: 'bar', pin: '' });
  await until(() => !bar(bob).locked && !bar(ann).locked, 'no PIN: open');
  newer.send({ type: 'lock', addon: 'bar', pin: 'mark-1' });
  await until(() => bar(bob).locked, 'and closed again');
  // A press on another card while the PIN is checked doesn't lose its answer. A closed card doesn't say which buttons it has.
  bob.send({ type: 'pin', addon: 'bar', pin: '2468' });
  await until(() => asks().at(-1).name === 'Bob', 'Bob types it');
  const his = asks().at(-1);
  bob.send({ type: 'extra', addon: 'bar', action: 'no-such-button', values: {} });
  await until(() => bob.log.findLast((m) => m.type === 'extra')?.text?.code === 'guest.pin.again', 'the same answer as for one it has');
  bob.send({ type: 'extra', addon: 'vote', action: 'cheer', values: { for: 'Ann' } });
  await until(() => newer.log.some((m) => m.type === 'guest' && m.addon === 'vote' && m.name === 'Bob'), 'he presses the other card');
  newer.send({ type: 'guestDone', rid: his.rid, addon: 'bar', pin: true, ok: true, opened: 'mark-1' });
  await until(() => !bar(bob).locked, 'and it still opens');
  for (let i = 0; i < 5; i++) await typePin(bob, `000${i}`, '');
  bob.send({ type: 'pin', addon: 'bar', pin: '2468' });
  await until(() => bob.log.findLast((m) => m.type === 'extra').text.code === 'guest.blocked', 'five wrong ones: this device waits');
  // A store browsed a page at a time, from guests' phones and admin: only a store the helper has, and a page from 0.
  // The page goes to whoever asked, cleaned and at most 50 songs; an answer to a page they've moved on from is dropped.
  assert.deepEqual(ann.state.browse, [{ id: 'quiz', title: 'Quiz' }], 'guests see the stores to browse, only real ones');
  assert.deepEqual(admin.state.machine.browse, ann.state.browse, 'and so does admin');
  const browsed = () => newer.log.filter((m) => m.type === 'files' && m.browse);
  for (const bad of [{ browse: 'nope', page: 0 }, { browse: 'quiz', page: -1 }, { browse: 'quiz', page: 1.5 }, { browse: 'quiz' }]) ann.send({ type: 'files', ...bad });
  ann.send({ type: 'files', browse: 'quiz', page: 0 });
  await until(() => browsed().length, 'the helper is asked for a page');
  assert.deepEqual(browsed().map(({ browse, page, q }) => [browse, page, q]), [['quiz', 0, undefined]], 'only a store it has, and a whole page from 0');
  // While a page is being fetched, newer ones wait and only the newest is asked for, once it answers.
  for (const p of [3, 2, 1]) ann.send({ type: 'files', browse: 'quiz', page: p });
  await sleep(200);
  assert.equal(browsed().length, 1, 'one page at a time for each page that asks');
  newer.send({ type: 'files', rid: browsed()[0].rid, browse: 'quiz', page: 0, items: [{ id: B, title: 'Late' }], more: true });
  await until(() => browsed().length === 2, 'the newest page waiting is asked for');
  assert.equal(browsed()[1].page, 1);
  newer.send({ type: 'files', rid: browsed()[1].rid, browse: 'quiz', page: 1, more: 'yes', error: '  It  was busy ',
    items: [{ id: 'short', title: 'x' }, ...Array(60).fill({ id: B, title: ' Two  words ', artist: 'x', duration: 3, kind: 'audio' })] });
  await until(() => ann.log.some((m) => m.type === 'files'), 'the guest gets the page');
  const page = ann.log.filter((m) => m.type === 'files');
  assert.deepEqual([page.length, page[0].browse, page[0].page, page[0].more, page[0].error, page[0].items.length], [1, 'quiz', 1, false, 'It was busy', 50], 'the newest page only, cleaned');
  assert.deepEqual(page[0].items[0], { id: B, title: 'Two words', artist: 'x', duration: 3 });
  assert.ok(!bob.log.some((m) => m.type === 'files'), 'nobody else gets it');
  // With a music folder chosen, it can be browsed as a store is, first; the helper is told which folder.
  // The TV and admin speak the host's choice, or else the computer's language; a guest's phone picks its own.
  assert.equal(admin.state.language, 'it-IT', 'the computer’s, as the helper said it');
  admin.send({ type: 'set', language: 'zh-Hant' });
  await until(() => admin.state.language === 'zh-Hant' && tv.state.language === 'zh-Hant', 'the host’s choice, on the TV too');
  assert.equal(bob.state.language, undefined);
  admin.send({ type: 'set', language: '<b>' });
  admin.send({ type: 'set', language: ['it'] });
  admin.send({ type: 'set', language: 'fil' });
  await until(() => admin.state.language === 'fil', 'the next choice');
  assert.deepEqual([...new Set(admin.log.filter((m) => m.type === 'state' && m.language).map((m) => m.language))].filter((l) => !['en', 'it-IT', 'zh-Hant', 'fil'].includes(l)), [], 'nothing that isn’t a language');
  admin.send({ type: 'set', language: '' });
  await until(() => admin.state.language === 'it-IT', 'back to the computer’s');
  admin.send({ type: 'set', folder: 'C:\\Music' });
  await until(() => ann.state.browse.length === 2, 'the music folder joins the stores to browse');
  assert.deepEqual(ann.state.browse[0], { id: '-folder', title: { code: 'files.title' } });
  assert.deepEqual(admin.state.machine.browse, ann.state.browse, 'on admin too');
  ann.send({ type: 'files', browse: '-folder', page: 2 });
  await until(() => browsed().length === 3, 'the helper is asked for a page of the folder');
  assert.deepEqual([browsed()[2].browse, browsed()[2].page, browsed()[2].folder], ['-folder', 2, 'C:\\Music']);
  newer.send({ type: 'files', rid: browsed()[2].rid, browse: '-folder', page: 2, items: [{ id: B, title: 'Mine' }], reading: 'Reading your music folder' });
  await until(() => ann.log.filter((m) => m.type === 'files').length === 2, 'the guest gets the folder’s page');
  assert.equal(ann.log.findLast((m) => m.type === 'files').reading, 'Reading your music folder', 'and that it is still being read');
  // How far a big folder's reading has got goes with a search's songs too: pages ask again while it does.
  const searched = () => newer.log.filter((m) => m.type === 'files' && m.q);
  for (const who of [admin, ann]) {
    const before = searched().length;
    who.send({ type: 'files', q: 'love' });
    await until(() => searched().length > before, 'the helper is asked to search');
    newer.send({ type: 'files', rid: searched().at(-1).rid, q: 'love', items: [], missing: [], reading: 'Reading your music: 5 of 9 new files' });
    await until(() => who.log.some((m) => m.type === 'files' && m.q === 'love'), 'the answer comes back');
  }
  assert.equal(admin.log.findLast((m) => m.type === 'files' && m.q === 'love').reading, 'Reading your music: 5 of 9 new files');
  assert.equal(ann.log.findLast((m) => m.type === 'files' && m.q === 'love').reading, 'Reading your music: 5 of 9 new files', 'to guests too');
  assert.equal(ann.log.findLast((m) => m.type === 'files' && m.q === 'love').missing, undefined, 'but not the folders');
  admin.send({ type: 'set', folder: '' });
  await until(() => ann.state.browse.length === 1, 'and leaves with it');
  // Add-ons can also sit inside the pages: more to fill in when asking for a song, and more colours to choose.
  assert.deepEqual(ann.state.requestFields.map((f) => [f.name, f.label]), [['extras.note', 'A note for the host'], ['extras.mood', 'Mood']], 'guests see the extra field');
  assert.deepEqual(tv.state.gels, [{ name: 'Hot pink', c: '#ff4fa3', deep: '#3a0a22', pale: '#ffe6f2' }], 'every page gets the extra colours, and only real ones');
  // Its add-on may fill one in: asked with the singer and song as this party has them, and only a real choice is passed on.
  assert.deepEqual(ann.state.requestFields.map((f) => f.fill), [undefined, true]);
  ann.send({ type: 'fill', n: 7, id: B, title: 'Not its name', name: 'Nonna' });
  await until(() => newer.log.some((m) => m.type === 'fill'), 'the helper is asked');
  const blank = newer.log.find((m) => m.type === 'fill');
  assert.deepEqual([blank.n, blank.request.song, blank.request.title === 'Not its name', blank.request.singer, blank.guest.name], [7, B, false, 'Nonna', 'Ann']);
  newer.send({ type: 'filled', rid: blank.rid, n: 7, values: { 'extras.mood': 'wild', 'extras.note': 'not one that is filled in', 'other.x': 'y' } });
  await until(() => ann.log.some((m) => m.type === 'filled'), 'and the phone hears');
  assert.deepEqual(ann.log.find((m) => m.type === 'filled'), { type: 'filled', n: 7, values: { 'extras.mood': 'wild' } });
  assert.ok(!bob.log.some((m) => m.type === 'filled'), 'nobody else does');
  newer.send({ type: 'filled', rid: blank.rid, n: 7, values: { 'extras.mood': 'furious' } });
  await until(() => ann.log.filter((m) => m.type === 'filled').length === 2, 'an answer with no such choice');
  assert.deepEqual(ann.log.findLast((m) => m.type === 'filled').values, {});
  const logged = newer.log.length;
  ann.send({ type: 'add', id: B, name: 'Ann', colour: 6, notes: { 'extras.note': '  for Bob  ', 'extras.mood': 'wild', 'other.thing': 'x' } });
  await until(() => admin.state.queue.some((q) => q.notes), 'the request is in the queue with what was filled in');
  const noted = admin.state.queue.find((q) => q.notes);
  assert.deepEqual([noted.notes, noted.colour], [[{ label: 'A note for the host', text: 'for Bob' }, { label: 'Mood', text: 'Scatenato' }], 6], 'the host sees the note, and the new colour was taken');
  assert.deepEqual(ann.state.queue.find((q) => q.qid === noted.qid).notes, noted.notes, 'whoever noted sees it too');
  assert.ok(!bob.state.queue.find((q) => q.qid === noted.qid).notes, 'other guests don’t');
  const told = newer.log.slice(logged).find((m) => m.type === 'requested');
  assert.deepEqual([told.request.singer, told.request.notes], ['Ann', { 'extras.note': 'for Bob', 'extras.mood': 'wild' }], 'the helper’s add-ons are told');
  admin.send({ type: 'remove', qid: noted.qid });
  await until(() => !admin.state.queue.some((q) => q.qid === noted.qid), 'taken out again');
  // Voting on who sings next: an add-on's button on each song in the guests' queue, and a label it puts on a song.
  // The host sees the label and moves the song if they like: the order stays theirs.
  assert.deepEqual(ann.state.queueButtons, [{ id: 'votes', label: 'Vote' }], 'guests get the button');
  ann.send({ type: 'add', id: B, name: 'Ann' });
  await until(() => admin.state.queue.some((q) => q.song === B), 'a song to vote for');
  const wanted = admin.state.queue.find((q) => q.song === B);
  const pressesBefore = newer.log.filter((m) => m.type === 'guest').length;
  bob.send({ type: 'queueButton', addon: 'votes', qid: wanted.qid });
  await until(() => newer.log.filter((m) => m.type === 'guest').length > pressesBefore, 'the add-on is asked');
  const vote = newer.log.findLast((m) => m.type === 'guest');
  const { singer_id: annId, ...votedFor } = vote.entry;
  assert.deepEqual([vote.addon, vote.name, votedFor], ['votes', 'Bob', { qid: wanted.qid, song: B, title: wanted.title, artist: wanted.artist, singer: 'Ann' }]);
  assert.ok(/^g[0-9a-z]+$/.test(annId) && annId !== vote.id, 'with the singer’s id, which isn’t the voter’s');
  newer.send({ type: 'label', addon: 'votes', qid: wanted.qid, text: '1 vote' });
  newer.send({ type: 'label', addon: 'votes', qid: 999999, text: 'nowhere' });
  newer.send({ type: 'guestDone', rid: vote.rid, addon: 'votes', ok: true, text: 'Voted for Ann', toast: true });
  await until(() => admin.state.queue.find((q) => q.qid === wanted.qid)?.labels?.[0] === '1 vote', 'the host sees the votes on that song');
  assert.deepEqual(bob.state.queue.find((q) => q.qid === wanted.qid).labels, ['1 vote'], 'and so do the guests');
  await until(() => bob.log.some((m) => m.type === 'extra' && m.toast && m.text === 'Voted for Ann'), 'whoever voted is told');
  // An add-on's own words come as a key with their English, and go to every page with how long they may be.
  const ripe = { code: 'addon.banana-votes.label.votes', en: '{n} ripe', n: 3 };
  newer.send({ type: 'label', addon: 'votes', qid: wanted.qid, text: { ...ripe, most: 9999, bad: { x: 1 } } });
  await until(() => bob.state.queue.find((q) => q.qid === wanted.qid)?.labels?.[0]?.n === 3, 'the label, as its key');
  assert.deepEqual(bob.state.queue.find((q) => q.qid === wanted.qid).labels, [{ ...ripe, most: 30 }]);
  newer.send({ type: 'show', addon: 'quiz', where: 'guests', text: { ...ripe, who: { ...ripe, code: 'addon.votes.who' } } });
  await until(() => ann.state.news[0]?.who?.most === 150, 'one inside another');
  assert.deepEqual([ann.state.news[0].most, ann.state.news[0].lines], [300, 1]);
  newer.send({ type: 'show', addon: 'quiz', where: 'guests', text: { code: 'addons.warning' } });
  await until(() => ann.state.news.length === 0, 'an add-on can’t say a sentence of OpenSing’s own');
  newer.send({ type: 'label', addon: 'votes', qid: wanted.qid, text: { ...ripe, code: 'addon.<b>.x' } });
  await until(() => !bob.state.queue.find((q) => q.qid === wanted.qid)?.labels?.[0], 'one that isn’t right is none');
  newer.send({ type: 'label', addon: 'votes', qid: wanted.qid, text: '1 vote' });
  await until(() => admin.state.queue.find((q) => q.qid === wanted.qid)?.labels?.[0] === '1 vote', 'the plain one again');
  const order = admin.state.queue.map((q) => q.qid);
  admin.send({ type: 'move', qid: wanted.qid, to: 0 });
  await until(() => admin.state.queue[0].qid === wanted.qid, 'the host moves it up');
  assert.deepEqual(admin.state.queue[0].labels, ['1 vote'], 'its label goes with it');
  admin.send({ type: 'remove', qid: wanted.qid });
  await until(() => !admin.state.queue.some((q) => q.qid === wanted.qid), 'taken out again');
  assert.ok(order.length > 0);
  // For the host: an add-on's button on each song in the queue, its card on the Live tab, and words it shows to
  // everybody: a line for the guests, a box on the TV, words on its card.
  assert.deepEqual([admin.state.hostButtons, admin.state.hostCards[0].title, admin.state.hostCards[0].shown], [[{ id: 'quiz', label: 'Star' }], 'Announce', '']);
  assert.equal(admin.state.hostCards.length, 5, 'more than four cards all show (#243)');
  assert.ok(!('hostCards' in ann.state) && !('hostButtons' in tv.state), 'only the host gets them');
  const row = admin.state.queue[0], hostBefore = newer.log.filter((m) => m.type === 'guest').length;
  admin.send({ type: 'hostPress', addon: 'quiz', qid: row.qid });
  await until(() => newer.log.filter((m) => m.type === 'guest').length === hostBefore + 1, 'a button on a song');
  const star = newer.log.findLast((m) => m.type === 'guest');
  assert.deepEqual([star.host, star.entry.qid, star.entry.title], [true, row.qid, row.title]);
  newer.send({ type: 'guestDone', rid: star.rid, addon: 'quiz', ok: true, text: 'Starred', toast: true });
  await until(() => admin.log.some((m) => m.type === 'extra' && m.text === 'Starred'), 'the host is told');
  admin.send({ type: 'hostPress', addon: 'quiz', action: 'go', values: { say: '  The bar is open  ', other: 'x' } });
  await until(() => newer.log.filter((m) => m.type === 'guest').length === hostBefore + 2, 'a button on its card');
  const go = newer.log.findLast((m) => m.type === 'guest');
  assert.deepEqual([go.host, go.action, go.values], [true, 'go', { say: 'The bar is open' }]);
  admin.send({ type: 'hostPress', addon: 'quiz', action: 'no-such', values: {} });
  ann.send({ type: 'hostPress', addon: 'quiz', action: 'go', values: { say: 'I am a guest' } });
  newer.send({ type: 'show', addon: 'quiz', where: 'guests', text: 'The bar is open' });
  newer.send({ type: 'show', addon: 'quiz', where: 'tv', text: 'Ann 3\nBob 2\n3\n4\n5\n6\n7' });
  newer.send({ type: 'show', addon: 'quiz', where: 'host', text: 'Announced.' });
  newer.send({ type: 'show', addon: 'quiz', where: 'everywhere', text: 'no' });
  await until(() => admin.state.hostCards[0].shown === 'Announced.', 'words on the host’s card');
  assert.deepEqual([ann.state.news, bob.state.news], [['The bar is open'], ['The bar is open']], 'a line for every guest');
  assert.deepEqual(tv.state.tvBox, ['Ann 3\nBob 2\n3\n4\n5\n6'], 'a box on the TV, six lines at most');
  assert.equal(newer.log.filter((m) => m.type === 'guest').length, hostBefore + 2, 'a guest can’t press the host’s buttons, and a button that isn’t there does nothing');
  newer.send({ type: 'show', addon: 'quiz', where: 'guests', text: '' });
  await until(() => ann.state.news.length === 0, 'taken away again');
  // An add-on's effect on one song (opensing.song_effect): the host's choice on a song waiting, kept on it as
  // { addon, choice, state, key }, for the host and the page playing the sound only. The helper is handed one render
  // at a time, as it is songs to make, and a song still being made waits for it.
  assert.deepEqual(admin.state.effects, [{ id: 'quiz', label: 'Key', version: '1.0.0', choices: ['+1', '-1', '12345678', 'a'].map((c) => ({ value: c, label: c })) }], 'only real effects, cleaned');
  assert.ok(!('effects' in ann.state) && !('effects' in tv.state), 'only the host gets the choices');
  const renders = () => newer.log.filter((m) => m.type === 'fx'), rendersBefore = renders().length;
  const fxKnown = new Set(admin.state.queue.map((q) => q.qid)), fxAdded = () => admin.state.queue.filter((q) => !fxKnown.has(q.qid)).map((q) => q.qid);
  admin.send({ type: 'add', id: B, name: 'Ann' });
  admin.send({ type: 'add', id: B, name: 'Bob' });
  await until(() => fxAdded().length === 2, 'two songs to change');
  const [kip, lux] = fxAdded(), unmade = admin.state.queue.find((q) => q.song === A).qid;
  const fxOf = (qid) => admin.state.queue.find((q) => q.qid === qid)?.fx;
  for (const bad of [{ qid: kip, addon: 'quiz', choice: '+9' }, { qid: kip, addon: 'nope', choice: '+1' }, { qid: 999999, addon: 'quiz', choice: '+1' }, { qid: tv.state.current.qid, addon: 'quiz', choice: '+1' }]) admin.send({ type: 'fx', ...bad });
  ann.send({ type: 'fx', qid: kip, addon: 'quiz', choice: '+1' }); // not a guest's
  admin.send({ type: 'fx', qid: unmade, addon: 'quiz', choice: 'a' }); // still being made: it waits
  await until(() => fxOf(unmade), 'kept on a song still being made');
  await sleep(200);
  assert.equal(renders().length, rendersBefore, 'which isn’t rendered yet');
  assert.ok(!fxOf(kip) && !tv.state.current.fx, 'nothing else was taken: no such choice or add-on, not a guest’s, not the song up now');
  admin.send({ type: 'fx', qid: kip, addon: 'quiz', choice: '+1' });
  admin.send({ type: 'fx', qid: lux, addon: 'quiz', choice: '-1' });
  await until(() => fxOf(kip) && fxOf(lux), 'kept on the songs');
  assert.deepEqual(fxOf(kip), { addon: 'quiz', choice: '+1', state: 'making', key: fxOf(kip).key }, 'kept');
  assert.match(fxOf(kip).key, /^quiz\/1~2e0~2e0\/\d+\/~2b1$/, 'its R2 key: the add-on, its version, the song’s audio revision and the choice, made safe');
  assert.equal(tv.state.queue.find((q) => q.qid === kip).fx.key, fxOf(kip).key, 'the page playing the sound sees it');
  assert.ok(!('fx' in ann.state.queue.find((q) => q.qid === kip)), 'guests don’t');
  await until(() => renders().length === rendersBefore + 1, 'the helper is firstAsk for one');
  await sleep(200);
  const firstAsk = renders().at(-1), fxSpare = firstAsk.qid === kip ? lux : kip;
  assert.equal(renders().length, rendersBefore + 1, 'one at a time');
  assert.deepEqual([firstAsk.song, firstAsk.addon, firstAsk.key, firstAsk.title], [B, 'quiz', fxOf(firstAsk.qid).key, 'Two!']);
  // A helper that starts again is firstAsk again for the render it was making, so none is left getting ready for ever.
  await rehello({ busy: A });
  await until(() => renders().length === rendersBefore + 2, 'firstAsk again after a restart');
  assert.deepEqual(renders().at(-1), firstAsk);
  // Only an answer for the choice the song still has counts: one for another choice or song is dropped.
  newer.send({ type: 'fxDone', qid: firstAsk.qid, addon: 'quiz', choice: 'a', key: firstAsk.key, ok: true });
  newer.send({ type: 'fxDone', qid: 999999, addon: 'quiz', choice: firstAsk.choice, key: firstAsk.key, ok: true });
  await sleep(200);
  assert.equal(fxOf(firstAsk.qid).state, 'making');
  newer.send({ type: 'fxDone', qid: firstAsk.qid, addon: 'quiz', choice: firstAsk.choice, key: firstAsk.key, ok: true });
  await until(() => fxOf(firstAsk.qid).state === 'ready', 'ready');
  await until(() => renders().length === rendersBefore + 3 && renders().at(-1).qid === fxSpare, 'then the next song is firstAsk for');
  newer.send({ type: 'fxDone', qid: fxSpare, addon: 'quiz', choice: renders().at(-1).choice, key: renders().at(-1).key, ok: false, error: `  Not   today ${'!'.repeat(200)}` });
  await until(() => fxOf(fxSpare).state === 'failed', 'failed, with why');
  assert.equal(fxOf(fxSpare).error, `Not today ${'!'.repeat(110)}`);
  // Another choice replaces the last and is rendered afresh; Off takes it away.
  admin.send({ type: 'fx', qid: fxSpare, addon: 'quiz', choice: '12345678' });
  await until(() => renders().length === rendersBefore + 4, 'a new choice is rendered');
  assert.deepEqual([fxOf(fxSpare).state, renders().at(-1).key], ['making', fxOf(firstAsk.qid).key.replace('~2b1', '12345678').replace('~2d1', '12345678')]);
  admin.send({ type: 'fx', qid: fxSpare, choice: null });
  admin.send({ type: 'fx', qid: unmade, choice: null });
  await until(() => !fxOf(fxSpare) && !fxOf(unmade), 'Off');
  // The helper puts a render in beside the song, and the page playing the sound gets it as it gets a song's audio.
  const fxAt = `${BASE}/api/fx/${B}/${firstAsk.key}`;
  assert.equal((await fetch(`${fxAt}/backing.m4a`, { method: 'PUT', body: 'x' })).status, 401, 'only the host');
  assert.equal((await fetch(`${fxAt}/backing.m4a`, { headers: { ...auth, 'CF-Connecting-IP': '10.0.0.5' } })).status, 403, 'from this computer');
  assert.equal((await fetch(`${fxAt}/lyrics.json`, { method: 'PUT', body: 'x', headers: auth })).status, 404, 'only its tracks');
  assert.equal((await fetch(`${BASE}/api/fx/${B}/Quiz/1/0/x/backing.m4a`, { headers: auth })).status, 404, 'only an add-on’s name');
  for (const [name, body] of [['backing.m4a', 'higher'], ['done', 'done']]) assert.equal((await fetch(`${fxAt}/${name}`, { method: 'PUT', body, headers: auth })).status, 204);
  const heardFx = await fetch(`${fxAt}/backing.m4a`, { headers: auth });
  assert.deepEqual([heardFx.headers.get('Content-Type'), await heardFx.text()], ['audio/mp4', 'higher']);
  // When the song's audio is replaced, a song waiting with an effect on it is rendered again, under a new revision of
  // its audio, and the old renders go.
  const revOf = (key) => Number(key.split('/')[2]), oldKey = fxOf(firstAsk.qid).key;
  newer.send({ type: 'done', id: B, title: 'Two!', artist: 'Y', duration: 10, lyrics: 'aligned', stats: {} });
  await until(() => fxOf(firstAsk.qid).state === 'making', 'to be rendered again');
  assert.equal(revOf(fxOf(firstAsk.qid).key), revOf(oldKey) + 1, 'under a new revision');
  await until(async () => (await fetch(`${fxAt}/done`, { headers: auth })).status === 404, 'the old render is gone');
  await until(() => renders().length === rendersBefore + 5 && renders().at(-1).key === fxOf(firstAsk.qid).key, 'and the helper is asked for the new one');
  // A render of the old audio still under way then can't be taken for the new: its files land where nobody asks, and
  // its answer is refused.
  for (const name of ['backing.m4a', 'done']) await fetch(`${fxAt}/${name}`, { method: 'PUT', body: 'late', headers: auth });
  newer.send({ type: 'fxDone', qid: firstAsk.qid, addon: 'quiz', choice: firstAsk.choice, key: oldKey, ok: true });
  await sleep(200);
  assert.equal(fxOf(firstAsk.qid).state, 'making', 'a late answer is refused');
  assert.equal((await fetch(`${BASE}/api/fx/${B}/${fxOf(firstAsk.qid).key}/done`, { headers: auth })).status, 404, 'and a late upload isn’t the new render');
  // Only the helper's timing recheck leaves the audio as it was; a store's copy brings new audio even if its details
  // say it was rechecked once.
  const revNow = revOf(fxOf(firstAsk.qid).key);
  newer.send({ type: 'done', id: B, title: 'Two!', artist: 'Y', duration: 10, lyrics: 'aligned', stats: { rechecked: true }, timingOnly: true });
  await sleep(300);
  assert.equal(revOf(fxOf(firstAsk.qid).key), revNow, 'a timing recheck keeps the render');
  newer.send({ type: 'done', id: B, title: 'Two!', artist: 'Y', duration: 10, lyrics: 'aligned', stats: { rechecked: true } });
  await until(() => revOf(fxOf(firstAsk.qid).key) === revNow + 1, 'a store’s copy doesn’t');
  // A cleanup removes only revisions older than the song's audio as it starts: one running late leaves a newer one's files.
  const atRev = (rev) => `${BASE}/api/fx/${B}/${fxOf(firstAsk.qid).key.split('/').with(2, String(rev)).join('/')}/done`;
  for (const rev of [revNow, revNow + 9]) assert.equal((await fetch(atRev(rev), { method: 'PUT', body: 'done', headers: auth })).status, 204);
  newer.send({ type: 'done', id: B, title: 'Two!', artist: 'Y', duration: 10, lyrics: 'aligned', stats: {} });
  await until(async () => (await fetch(atRev(revNow), { headers: auth })).status === 404, 'an older revision goes');
  assert.equal((await fetch(atRev(revNow + 9), { headers: auth })).status, 200, 'a newer one stays');
  // A cleanup that fails (made to, for this song) is only logged: the song is saved, its job is over, and the next render goes out.
  const ECHO = 'echoechoech', echo = () => admin.state.queue.find((q) => q.song === ECHO);
  admin.send({ type: 'add', id: ECHO, title: 'Echo', name: 'Ann' });
  await until(() => echo()?.job, 'a song to make');
  admin.send({ type: 'fx', qid: echo().qid, addon: 'quiz', choice: '+1' });
  await until(() => echo().fx, 'with an effect, waiting for it to be made');
  newer.send({ type: 'fxDone', qid: firstAsk.qid, addon: 'quiz', choice: firstAsk.choice, key: fxOf(firstAsk.qid).key, ok: true }); // so no render is under way
  const echoAsks = renders().length;
  newer.send({ type: 'done', id: ECHO, title: 'Echo', artist: '', duration: 10, lyrics: 'aligned', stats: {} });
  await until(() => echo() && !echo().job && renders().length > echoAsks && renders().at(-1).song === ECHO, 'made, and its effect is rendered');
  admin.send({ type: 'remove', qid: echo().qid });
  // So do a deleted song's.
  const GONE = 'fffffffffff';
  newer.send({ type: 'done', id: GONE, title: 'Gone', artist: 'Soon', duration: 10, lyrics: 'aligned', stats: {} });
  await until(async () => (await (await fetch(`${BASE}/api/songs`, { headers: auth })).json()).some((x) => x.id === GONE), 'a song to delete');
  assert.equal((await fetch(`${BASE}/api/fx/${GONE}/quiz/1/0/x/done`, { method: 'PUT', body: 'done', headers: auth })).status, 204);
  assert.equal((await fetch(`${BASE}/api/fx/${GONE}/quiz/1/0/${'~F0~9F~8D~8C'.repeat(30)}/done`, { method: 'PUT', body: 'done', headers: auth })).status, 204, 'the longest choice, thirty emoji, has a place too');
  admin.send({ type: 'deleteSong', id: GONE });
  await until(async () => (await fetch(`${BASE}/api/fx/${GONE}/quiz/1/0/x/done`, { headers: auth })).status === 404, 'a deleted song’s renders go with it');
  // A helper whose add-on is gone drops its effect from the songs waiting; with it back, the host chooses again.
  await rehello({ busy: A, effects: [] });
  await until(() => !fxOf(firstAsk.qid) && admin.state.effects.length === 0, 'dropped with its add-on');
  await rehello({ busy: A });
  for (const qid of [kip, lux]) admin.send({ type: 'remove', qid });
  await until(() => !admin.state.queue.some((q) => [kip, lux].includes(q.qid)), 'taken out again');
  // It may be a page for that guest to open: https only, and never the host's.
  for (const [link, fine] of [['https://pay.example/x?y=1', true], ['https://bank.example@evil.example/', false]]) {
    const before = bob.log.filter((m) => m.type === 'extra').length, asked = newer.log.filter((m) => m.type === 'guest').length;
    bob.send({ type: 'extra', addon: 'vote', action: 'cheer', values: { for: 'Ann' } });
    await until(() => newer.log.filter((m) => m.type === 'guest').length > asked, 'asked again');
    newer.send({ type: 'guestDone', rid: newer.log.filter((m) => m.type === 'guest').at(-1).rid, addon: 'vote', ok: true, text: 'Pay', link });
    await until(() => bob.log.filter((m) => m.type === 'extra').length > before, 'an answer with a link');
    assert.equal(bob.log.filter((m) => m.type === 'extra').at(-1).link, fine ? link : undefined, String(link));
  }
  assert.ok(!ann.log.some((m) => m.link), 'only the guest who pressed');
  // A save on one add-on's card: only that one is named to the helper, which says hello again. The cards in admin stay meanwhile.
  admin.send({ type: 'reloadHelper', addon: 'vote' });
  await until(() => newer.log.findLast((m) => m.type === 'reload')?.addon === 'vote', 'the helper is told which');
  const hostStates = admin.log.length;
  newer.ws.close();
  await until(() => admin.state.helper === false, 'the helper is away');
  admin.send({ type: 'reloadHelper', addon: 'quiz' }); // another save, just then
  await rehello({ busy: A });
  await until(() => admin.state.helper, 'and back');
  await until(() => newer.log.findLast((m) => m.type === 'reload')?.addon === 'quiz', 'told when it is back');
  assert.ok(admin.log.slice(hostStates).every((m) => m.type !== 'state' || (m.machine?.addons.quiz && m.hostCards.length)), 'the host’s cards stay');
  // An add-on's button on each saved song: the host's on every one, a guest's only where the add-on lets them. A press
  // reaches the helper with the song as it is saved.
  assert.deepEqual(admin.state.songButtons, [{ id: 'quiz', label: 'Peel', guests: false }, { id: 'votes', label: 'Like', guests: true }]);
  assert.deepEqual(ann.state.songButtons, [{ id: 'votes', label: 'Like', guests: true }], 'guests get only those meant for them');
  const songBefore = newer.log.filter((m) => m.type === 'guest').length;
  admin.send({ type: 'songPress', addon: 'quiz', id: B });
  await until(() => newer.log.filter((m) => m.type === 'guest').length === songBefore + 1, 'the host’s press on a saved song');
  const peel = newer.log.findLast((m) => m.type === 'guest');
  assert.deepEqual([peel.addon, peel.host, peel.song], ['quiz', true, { id: B, title: 'Two!', artist: 'Y' }]);
  ann.send({ type: 'songPress', addon: 'quiz', id: B }); // not for guests
  admin.send({ type: 'songPress', addon: 'quiz', id: 'ccccccccccc' }); // not a saved song: the host is told
  await until(() => admin.log.some((m) => m.type === 'extra' && m.toast && !m.ok && m.text.code === 'songs.gone'), 'a song deleted since');
  admin.send({ type: 'songPress', addon: 'hello', id: B }); // no such button
  ann.send({ type: 'songPress', addon: 'votes', id: B });
  await until(() => newer.log.filter((m) => m.type === 'guest').length === songBefore + 2, 'a guest’s press where it is allowed');
  const liked = newer.log.findLast((m) => m.type === 'guest');
  assert.deepEqual([liked.addon, liked.host, liked.name, liked.song.id], ['votes', undefined, 'Ann', B]);
  // opensing.update_song: the helper changes a saved song's names, cleaned as a made song's are.
  const rename = (id, body, headers = auth) => fetch(`${BASE}/api/songs/${id}`, { method: 'POST', headers, body: JSON.stringify(body) }).then((r) => r.status);
  assert.equal(await rename(B, { title: 'x' }, {}), 401, 'only the host');
  assert.equal(await rename(B, { title: ' \n ' }), 400, 'a title is needed');
  assert.equal(await rename('ccccccccccc', { title: 'x' }), 404, 'only a saved song');
  const catalogues = admin.log.filter((m) => m.type === 'catalogue').length;
  assert.equal(await rename(B, { title: `  Two \n  again ${'!'.repeat(200)}`, artist: 7 }), 204);
  const renamed = (await (await fetch(`${BASE}/api/songs`, { headers: auth })).json()).find((x) => x.id === B);
  assert.deepEqual([renamed.title, renamed.artist], [`Two again ${'!'.repeat(140)}`, ''], 'cleaned and cut as a made song is');
  await until(() => tv.state.current.title === renamed.title, 'the song being sung takes the new name');
  assert.ok(admin.log.filter((m) => m.type === 'catalogue').length > catalogues, 'the pages load the songs again');
  const playedB = () => admin.state.history.filter((h) => h.song === B);
  assert.ok(playedB().length && playedB().every((h) => h.title === renamed.title), 'and so do the songs played and removed');
  // A timing recheck (or a Make again) that ends after the rename keeps the new names; a store's copy brings its own.
  newer.send({ type: 'done', id: B, title: 'Two!', artist: 'Y', duration: 10, lyrics: 'aligned', stats: { rechecked: true } });
  await sleep(300);
  assert.equal((await (await fetch(`${BASE}/api/songs`, { headers: auth })).json()).find((x) => x.id === B).title, renamed.title, 'a recheck doesn’t put the old name back');
  newer.send({ type: 'done', id: B, title: 'Two!', artist: 'Y', duration: 10, lyrics: 'aligned', stats: {} });
  await until(() => tv.state.current.title === 'Two!', 'a store’s copy brings its names, and so it is back');
  // The song being sung: add-ons are told when it starts and ends, and guests get an add-on's choices on it.
  const singingNow = admin.state.current;
  assert.ok(newer.log.some((m) => m.type === 'event' && m.name === 'song_started'), 'add-ons were told a song started');
  assert.deepEqual(Object.keys(newer.log.findLast((m) => m.type === 'event' && m.name === 'song_started').data), ['qid', 'song', 'title', 'artist', 'singer', 'singer_id']);
  assert.deepEqual(ann.state.nowButtons.slice(0, 1), [{ id: 'quiz', title: 'Rate', labels: [{ value: '1', label: '1' }, { value: '2', label: 'Due' }, { value: '3', label: '3' }] }]);
  const rated = newer.log.filter((m) => m.type === 'guest').length;
  ann.send({ type: 'nowButton', addon: 'quiz', choice: '2' });
  ann.send({ type: 'nowButton', addon: 'quiz', choice: '9' });
  ann.send({ type: 'nowButton', addon: 'b4', choice: 'ok' }); // a fourth add-on's, which no phone shows
  assert.equal(ann.state.nowButtons[1].labels[1].value, 'Sounds good', 'cut as the helper cuts it');
  await until(() => newer.log.filter((m) => m.type === 'guest').length === rated + 1, 'a rating reaches the add-on, and a choice it never offered doesn’t');
  const rating = newer.log.findLast((m) => m.type === 'guest');
  assert.deepEqual([rating.now, rating.choice, rating.name, rating.entry.qid, /^g[0-9a-z]+$/.test(rating.id)], [true, '2', 'Ann', singingNow.qid, true], 'with who chose, and an id that is theirs');
  bob.send({ type: 'nowButton', addon: 'quiz', choice: '1' });
  await until(() => newer.log.filter((m) => m.type === 'guest').length === rated + 2, 'another guest');
  assert.notEqual(newer.log.findLast((m) => m.type === 'guest').id, rating.id, 'has another id');
  // Words an add-on keeps on the guests' card and on its own row in the Add-ons tab, with their lines.
  newer.send({ type: 'show', addon: 'vote', where: 'more', text: 'Ann 5\nBob 3' });
  newer.send({ type: 'show', addon: 'quiz', where: 'card', text: '2 songs rated' });
  await until(() => ann.state.extras[0].shown === 'Ann 5\nBob 3' && admin.state.cardWords.quiz === '2 songs rated', 'shown where each belongs');
  // Something an add-on floats up the TV reaches the screens at once, a dozen a second at most, and is never kept.
  for (let i = 0; i < 40; i++) newer.send({ type: 'burst', addon: 'quiz', text: '🔥', by: 'Ann' });
  await until(() => tv.log.some((m) => m.type === 'burst'), 'the TV gets it');
  await sleep(300);
  const floated = tv.log.filter((m) => m.type === 'burst');
  assert.deepEqual([floated[0].text, floated[0].by, floated.length <= 12, ann.log.some((m) => m.type === 'burst')], ['🔥', 'Ann', true, false], 'to screens only, and not a flood');
  // It can go to the phones too, and an add-on's own scene goes to the screens.
  await sleep(1100);
  newer.send({ type: 'burst', addon: 'quiz', text: '👏', where: 'across', phones: true });
  newer.send({ type: 'scene', addon: 'quiz', name: 'fireworks', seconds: 99, text: 'Bravo' });
  await until(() => ann.log.some((m) => m.type === 'burst' && m.where === 'across'), 'a guest gets it');
  await until(() => tv.log.some((m) => m.type === 'scene'), 'the TV gets the scene');
  assert.deepEqual(tv.log.find((m) => m.type === 'scene'), { type: 'scene', name: 'fireworks', seconds: 30, text: 'Bravo', solid: false });
  assert.ok(admin.log.some((m) => m.type === 'scene') && admin.log.some((m) => m.type === 'burst'), 'admin gets them too, for its preview of the TV');
  // The TV takes off an add-on's look that covers something, and the host is told what.
  newer.send({ type: 'looks', looks: [{ id: 'quiz', from: 'Quiz', css: 'b { color: red }' }] });
  await until(() => admin.state.look?.id === 'quiz', 'a look');
  const wall = await client({ role: 'screen', key: KEY });
  wall.send({ type: 'lookRefused', id: 'quiz', why: 'covered' });
  await until(() => admin.state.look.problem?.code === 'look.covered', 'taken off, and why');
  newer.send({ type: 'looks', looks: [] });
  await until(() => !admin.state.look, 'and gone');
  wall.ws.close();
  // An add-on can hide its choices on the song being sung: the host's off switch.
  newer.send({ type: 'nowOn', addon: 'quiz', on: false });
  const barsNow = () => ann.state.nowButtons.map((b) => b.id).join();
  await until(() => barsNow() === 'b2,b3,b4', 'hidden, and the next add-on’s take its place');
  newer.send({ type: 'nowOn', addon: 'quiz', on: true });
  await until(() => barsNow() === 'quiz,b2,b3', 'and back: three add-ons’ at once');
  // A saved song can be made again and deleted, and add-ons are in on both: a store passes them on to other computers.
  const KEEP = 'kkkkkkkkkkk', songsNow = async () => (await fetch(`${BASE}/api/songs?full=1`, { headers: { Authorization: `Bearer ${KEY}` } })).json();
  newer.send({ type: 'done', id: KEEP, title: 'Kept', artist: 'Store', duration: 10, lyrics: 'aligned', stats: { models: ['old.ckpt'] }, made_at: '2026-01-02 03:04:05' });
  await until(async () => (await songsNow()).some((x) => x.id === KEEP), 'a song a store brought is saved');
  const kept = (await songsNow()).find((x) => x.id === KEEP);
  assert.deepEqual([kept.made_at, kept.stats.models], ['2026-01-02 03:04:05', ['old.ckpt']], 'with when it was made, and how');
  assert.ok(!('made_at' in (await (await fetch(`${BASE}/api/songs`, { headers: { Authorization: `Bearer ${KEY}` } })).json())[0]), 'the plain list stays plain');
  // Which songs were made the old way: by an earlier generation of song making than the helper's now. The host's list says so.
  const plain = async () => (await fetch(`${BASE}/api/songs`, { headers: { Authorization: `Bearer ${KEY}` } })).json();
  newer.send({ type: 'done', id: 'nnnnnnnnnnn', title: 'New', artist: 'Store', duration: 10, lyrics: 'aligned', stats: { maker: 2 } });
  newer.send({ type: 'done', id: 'ooooooooooo', title: 'Old', artist: 'Store', duration: 10, lyrics: 'aligned', stats: { seconds: {} } });
  newer.send({ type: 'done', id: 'ccccccccccc', title: 'Disc', artist: 'Store', duration: 10, lyrics: 'cdg', stats: {} });
  newer.send({ type: 'done', id: 'uuuuuuuuuuu', title: 'Quick', artist: 'Store', duration: 10, lyrics: 'aligned', stats: { models: ['a', 'b'], mode: 'ultra' } });
  newer.send({ type: 'done', id: 'ppppppppppp', title: 'Prototype', artist: 'Store', duration: 10, lyrics: 'aligned', stats: { mode: 'fast' } });
  newer.send({ type: 'done', id: 'aaaaaaaaaa0', title: 'Elsewhere', artist: 'Store', duration: 10, lyrics: 'aligned', stats: { models: [], mode: 'fast' } });
  await until(async () => { const l = await plain(); return ['ccccccccccc', 'uuuuuuuuuuu', 'aaaaaaaaaa0', 'ppppppppppp'].every((id) => l.some((x) => x.id === id)); }, 'five more');
  // How each was made (#94): its mode, 'old' from before modes, nothing for a karaoke file or a song an add-on separated.
  const modes = Object.fromEntries((await plain()).map((x) => [x.id, x.mode]));
  assert.deepEqual([modes[KEEP], modes.nnnnnnnnnnn, modes.ccccccccccc, modes.uuuuuuuuuuu, modes.aaaaaaaaaa0, modes.ppppppppppp], ['old', 'old', undefined, 'ultra', undefined, 'old']);
  const olds = Object.fromEntries((await plain()).map((x) => [x.id, !!x.old]));
  assert.deepEqual([olds[KEEP], olds.nnnnnnnnnnn, olds.ccccccccccc], [false, false, false], 'one that wrote its models down, one of this generation, and a karaoke disc are not old');
  assert.equal(olds.ooooooooooo, true, 'one made before any of that was written down is');
  assert.equal((await songsNow()).find((x) => x.id === 'ooooooooooo').old, true, 'and add-ons are told the same');
  for (const id of ['nnnnnnnnnnn', 'ccccccccccc', 'ooooooooooo', 'uuuuuuuuuuu', 'aaaaaaaaaa0', 'ppppppppppp']) newer.send({ type: 'removeSong', id });
  await until(async () => !(await plain()).some((x) => x.id === 'ccccccccccc'), 'tidied');
  admin.send({ type: 'remake', id: KEEP, duet: true, mode: 'standard' });
  await until(() => admin.state.wishes.some((w) => w.song === KEEP && w.job), 'Make again puts the song in line to be made');
  // Added to the queue meanwhile, it is ready to sing as it is: being made again doesn't hold its turn.
  admin.send({ type: 'add', id: KEEP, name: 'Ann' });
  await until(() => admin.state.queue.some((q) => q.song === KEEP), 'queued');
  assert.equal(admin.state.queue.find((q) => q.song === KEEP).job, undefined, 'and not shown as waiting to be made');
  admin.send({ type: 'remove', qid: admin.state.queue.find((q) => q.song === KEEP).qid });
  await until(() => !admin.state.queue.some((q) => q.song === KEEP), 'taken out again');
  // It is handed to the helper in its turn, marked as one to make again (when nothing else is being made).
  const turn = newer.log.findLast((m) => m.type === 'job' && m.id === KEEP);
  if (turn) assert.deepEqual([turn.remake, turn.mode], [true, 'standard'], 'made again the way chosen');
  // One that fails is tried again as a Make again, so it is still ready to sing meanwhile, with the host's duet choice.
  newer.send({ type: 'failed', id: KEEP, error: 'Down' });
  await until(() => admin.state.wishes.find((w) => w.song === KEEP)?.job?.stage === 'failed', 'a Make again failed');
  admin.send({ type: 'retry', id: KEEP });
  await until(() => admin.state.wishes.find((w) => w.song === KEEP)?.job?.stage !== 'failed', 'tried again');
  admin.send({ type: 'add', id: KEEP, name: 'Ann' });
  await until(() => admin.state.queue.some((q) => q.song === KEEP), 'queued again');
  assert.equal(admin.state.queue.find((q) => q.song === KEEP).job, undefined, 'Try again keeps it a Make again');
  admin.send({ type: 'remove', qid: admin.state.queue.find((q) => q.song === KEEP).qid });
  await until(() => !admin.state.queue.some((q) => q.song === KEEP), 'taken out once more');
  assert.equal(admin.state.wishes.find((w) => w.song === KEEP).job.duet, true, 'and the host asked for it as a duet, which is kept');
  assert.equal(admin.state.wishes.find((w) => w.song === KEEP).job.mode, 'standard', 'and the way it is made');
  newer.send({ type: 'done', id: KEEP, title: 'Kept', artist: 'Store', duration: 10, lyrics: 'aligned', stats: { models: ['new.ckpt'], duet: true } });
  await until(async () => (await songsNow()).find((x) => x.id === KEEP)?.stats.models[0] === 'new.ckpt', 'and the new one replaces it');
  assert.notEqual((await songsNow()).find((x) => x.id === KEEP).made_at, '2026-01-02 03:04:05', 'made now');
  const chosen = async () => (await songsNow()).find((x) => x.id === KEEP).stats.forced_duet;
  assert.equal(await chosen(), true, 'the host’s duet choice is kept with the song');
  await until(() => !admin.state.wishes.some((w) => w.song === KEEP && w.job), 'no longer being made');
  // An update with no job (a timing recheck) keeps the choice.
  newer.send({ type: 'done', id: KEEP, title: 'Kept', artist: 'Store', duration: 10, lyrics: 'aligned', stats: { models: ['re.ckpt'], duet: true } });
  await until(async () => (await songsNow()).find((x) => x.id === KEEP)?.stats.models[0] === 're.ckpt', 'rechecked');
  assert.equal(await chosen(), true, 'a recheck keeps the host’s choice');
  // A plain Make again remembers it, rather than looking for two singers afresh.
  admin.send({ type: 'remake', id: KEEP });
  await until(() => admin.state.wishes.find((w) => w.song === KEEP)?.job, 'made again once more');
  assert.equal(admin.state.wishes.find((w) => w.song === KEEP).job.duet, true, 'still as a duet');
  // This time the two singers can't be told apart: the choice isn't kept, so the next Make again looks afresh.
  newer.send({ type: 'done', id: KEEP, title: 'Kept', artist: 'Store', duration: 10, lyrics: 'aligned', stats: { models: ['new.ckpt'], credited_duet: true } });
  await until(() => !admin.state.wishes.some((w) => w.song === KEEP && w.job), 'done again');
  assert.equal(await chosen(), undefined, 'a duet that couldn’t be split isn’t kept as the choice');
  // Made without words because none were found: the host is told, and what to do (#186).
  admin.send({ type: 'remake', id: KEEP });
  await until(() => admin.state.wishes.find((w) => w.song === KEEP)?.job, 'made again, to find no words');
  newer.send({ type: 'done', id: KEEP, title: 'Kept', artist: 'Store', duration: 10, lyrics: 'none', stats: {} });
  await until(() => admin.log.some((m) => m.type === 'note' && m.text.code === 'host.noWords' && m.text.title === 'Kept'), 'the host is told its words weren’t found');
  admin.send({ type: 'deleteSong', id: KEEP });
  await until(() => newer.log.some((m) => m.type === 'event' && m.name === 'song_removed' && m.data.id === KEEP), 'add-ons are told a song was deleted');
  assert.ok(!(await songsNow()).some((x) => x.id === KEEP), 'and it is gone from the library');
  newer.send({ type: 'done', id: KEEP, title: 'Kept', artist: 'Store', duration: 10, lyrics: 'aligned', stats: {} });
  await until(async () => (await songsNow()).some((x) => x.id === KEEP), 'back');
  const removals = newer.log.filter((m) => m.type === 'event' && m.name === 'song_removed').length;
  newer.send({ type: 'removeSong', id: KEEP }); // a store removing one itself isn't told back
  await until(async () => !(await songsNow()).some((x) => x.id === KEEP), 'a store can remove a song');
  assert.equal(newer.log.filter((m) => m.type === 'event' && m.name === 'song_removed').length, removals);
  // The host's own lists reach add-ons when they change, and an add-on can set them. The charts are left alone.
  const charts = admin.state.lists.filter((l) => l.id.startsWith('chart')).length;
  admin.send({ type: 'list', op: 'create', name: 'For add-ons', song: A });
  await until(() => newer.log.findLast((m) => m.type === 'event' && m.name === 'lists_changed')?.data.lists.some((l) => l.name === 'For add-ons' && l.songs[0] === A), 'lists_changed');
  newer.send({ type: 'setLists', lists: [{ name: 'From the store', songs: [A, B, '../x'], hidden: true }, { name: '' }] });
  await until(() => admin.state.lists.some((l) => l.name === 'From the store'), 'an add-on sets the lists');
  assert.deepEqual([admin.state.lists.filter((l) => l.id.startsWith('chart')).length, admin.state.lists.filter((l) => !l.id.startsWith('chart')).map((l) => [l.name, l.songs, l.hidden])],
    [charts, [['From the store', [A, B], true]]], 'the host’s lists are replaced, cleaned, and the charts stay');
  newer.send({ type: 'setLists', lists: [] });
  await until(() => admin.state.lists.length === charts, 'and can be emptied');

  // An add-on may bring guests in another way than this Wi-Fi: it says where they join, and the TV and admin show it.
  newer.send({ type: 'join', addon: 'quiz', url: 'https://party.example.com/', shown: 'party.example.com tonight' });
  await until(() => tv.state.join === 'https://party.example.com', 'the TV shows the add-on’s address');
  assert.equal(tv.state.joinShown, 'party.example.com tonight', 'written the way the add-on asked');
  assert.equal(admin.state.join, 'https://party.example.com');
  assert.ok(!('join' in ann.state), 'guests are already in');
  newer.send({ type: 'join', addon: 'hello', url: 'javascript:alert(1)' });
  newer.send({ type: 'join', addon: 'hello', url: '' });
  await sleep(200);
  assert.equal(tv.state.join, 'https://party.example.com', 'only a web address is taken, and only its own add-on takes it back');
  newer.send({ type: 'join', addon: 'quiz', url: '' });
  await until(() => tv.state.join === '', 'back to this computer’s own address');
  // An add-on of the helper's may make songs somewhere else: the host can choose it, and the next song goes there.
  assert.deepEqual(admin.state.machine.makers, [{ id: 'far-away', label: 'Far away', ready: true, why: '' }, { id: 'asleep', label: 'Asleep', ready: false, why: 'Paste your key first' }], 'admin sees the helper’s other makers, and which can be used');
  admin.send({ type: 'set', maker: 'asleep' });
  admin.send({ type: 'set', maker: 'somewhere-unknown' });
  admin.send({ type: 'set', maker: 'far-away' });
  await until(() => admin.state.set.maker === 'far-away', 'an add-on’s maker is chosen, and no other name is taken');
  newer.send({ type: 'failed', id: A, error: 'It was down' });
  await until(() => admin.state.queue.find((q) => q.song === A)?.job?.stage === 'failed', 'failed again');
  admin.send({ type: 'retry', id: A });
  await until(() => newer.log.filter((m) => m.type === 'job').length === 3, 'tried again');
  assert.equal(newer.log.findLast((m) => m.type === 'job').where, 'far-away', 'the job says where to make it');
  admin.send({ type: 'set', maker: 'computer' });
  await until(() => admin.state.set.maker === 'computer', 'back to this computer');

  // The host controls playback, and admin sees what the TV is doing.
  const { take, current } = tv.state;
  assert.equal(tv.state.playing, true);
  // Where the TV is in the song also reaches the helper, for its voice mix, on this computer's clock: a TV whose own clock
  // is a minute fast is moved back by the smallest gap between its times and their arrival, leaving only the Wi-Fi's delay.
  const clocks = () => newer.log.filter((m) => m.type === 'clock'), clocked = clocks().length, sentAt = Date.now();
  tv.send({ type: 'player', phase: 'playing', take, pos: 5, at: sentAt + 60000, dur: 10 });
  await until(() => admin.state.player?.phase === 'playing' && admin.state.player.pos >= 5, 'admin sees the TV');
  await until(() => clocks().length > clocked, 'the helper hears the clock');
  assert.deepEqual((({ take: t, qid, song, playing, pos, fx }) => ({ t, qid, song, playing, pos, fx }))(clocks().at(-1)), { t: take, qid: current.qid, song: current.song, playing: true, pos: 5, fx: null });
  assert.ok(Math.abs(clocks().at(-1).at - sentAt) < 1000, 'on this computer’s clock, not the TV’s');
  // With the TV's track sliders, so an output plays the song as the TV does, and when the Worker sent it.
  assert.deepEqual([clocks().at(-1).vol, clocks().at(-1).fade], [{ lead: tv.state.set.lead, lead1: tv.state.set.lead1, lead2: tv.state.set.lead2, bvox: tv.state.set.bvox }, null]);
  assert.ok(Math.abs(clocks().at(-1).sent - Date.now()) < 1000, 'sent by the Worker’s clock');
  admin.send({ type: 'set', bvox: 37 });
  await until(() => clocks().at(-1).vol.bvox === 37, 'a slider moved reaches the helper at once');
  admin.send({ type: 'set', bvox: 100 });
  await until(() => clocks().at(-1).vol.bvox === 100, 'and back');
  tv.send({ type: 'pos', take, pos: 7, at: Date.now() + 60000 });
  tv.send({ type: 'pos', take: take - 1, pos: 99, at: Date.now() });
  await until(() => clocks().at(-1).pos === 7, 'a heartbeat too');
  // One report held up 5 s on the Wi-Fi keeps the difference: it is mapped to when it was sent.
  const heldUp = Date.now();
  tv.send({ type: 'pos', take, pos: 8, at: heldUp + 60000 - 5000 });
  await until(() => clocks().at(-1).pos === 8, 'a late report');
  assert.ok(Math.abs(clocks().at(-1).at - (heldUp - 5000)) < 1000, `a late report keeps the difference: ${clocks().at(-1).at - heldUp} ms`);
  // The TV's clock set back two minutes: once two reports in a row agree, the difference is worked out afresh, not
  // after 19 more reports.
  tv.send({ type: 'pos', take, pos: 9, at: Date.now() - 60000 });
  await until(() => clocks().at(-1).pos === 9, 'the first after the TV’s clock moved');
  const setBack = Date.now();
  tv.send({ type: 'pos', take, pos: 10, at: setBack - 60000 });
  await until(() => clocks().at(-1).pos === 10, 'the second');
  assert.ok(Math.abs(clocks().at(-1).at - setBack) < 1000, `still on this computer’s clock: ${clocks().at(-1).at - setBack} ms out`);
  tv.send({ type: 'pos', take, pos: 7, at: Date.now() - 60000 });
  await sleep(200);
  assert.ok(clocks().every((c) => c.pos !== 99), 'not an older take’s');
  await rehello();
  const helloLog = newer.log.slice(newer.log.findLastIndex((m) => m.name === 'song_started'));
  assert.equal(helloLog.find((m) => m.type === 'clock')?.pos, 7, 'a helper that connects during the song gets the latest clock with song_started');
  admin.send({ type: 'play', on: false, qid: current.qid });
  await until(() => tv.state.playing === false, 'paused');
  admin.send({ type: 'restart', qid: current.qid });
  await until(() => tv.state.playing && tv.state.take === take + 1, 'restarted');
  admin.send({ type: 'set', lead: 500, lead2: -5, volume: 40, sync: 'x', requests: 'nonsense', auto: false });
  await until(() => tv.state.set.volume === 40, 'settings reach the TV');
  assert.deepEqual(tv.state.set, { lead: 100, lead1: 15, lead2: 0, bvox: 100, volume: 40, sync: 0, gap: 60, screenDelay: 0, requests: 'open', auto: false, hold: false, out: 'computer', maker: 'computer', folder: '', language: '', banana: false, mode: 'fast' });

  // Only admin controls playback, not the TV. The break between songs stays between 0 and 10 minutes.
  tv.send({ type: 'play', qid: tv.state.current.qid, on: false });
  admin.send({ type: 'set', gap: 9999 });
  await until(() => tv.state.set.gap === 600, 'longest break');
  assert.equal(tv.state.playing, true, 'the TV can’t pause');
  // The sound plays on the computer or on the TV, nowhere else.
  // How new songs are made: Fast for a new party, one of the three, nothing else.
  assert.equal(admin.state.set.mode, 'fast');
  assert.equal(admin.state.fastNotice, false, 'a new party isn’t told Fast is new');
  admin.send({ type: 'set', mode: 'best' });
  admin.send({ type: 'set', mode: 'ultra' });
  await until(() => admin.state.set.mode === 'ultra', 'a mode chosen');
  admin.send({ type: 'set', mode: 'fast' });
  admin.send({ type: 'set', out: 'phone' });
  admin.send({ type: 'set', out: 'tv' });
  await until(() => tv.state.set.out === 'tv', 'sound on the TV');
  admin.send({ type: 'set', out: 'computer' });
  await until(() => tv.state.set.out === 'computer', 'sound back on the computer');
  admin.send({ type: 'set', gap: 60 });
  await until(() => tv.state.set.gap === 60, 'break back to 1 minute');

  // With automatic start off, the next singer waits. A repeated "ended" message doesn't skip anyone.
  const ended = { type: 'ended', take: tv.state.take };
  tv.send({ ...ended, take });
  tv.send(ended);
  tv.send(ended);
  await until(() => tv.state.current?.singer === 'Ann', 'next singer is up');
  await sleep(200);
  assert.equal(tv.state.current.title, 'Two!');
  assert.equal(tv.state.playing, false);
  assert.deepEqual(bob.state.rest, { left: null });
  // Add-ons are told a break began, with the song up next; no seconds, as the host starts it.
  await until(() => heard('break_started').length, 'a break');
  assert.deepEqual(heard('break_started').map((b) => [b.next.qid, b.next.title, b.seconds]), [[tv.state.current.qid, 'Two!', null]]);
  // A helper that connects during the break is told of it again, with the same id: no music is on, none was stopped.
  await rehello();
  await until(() => heard('break_started').length === 2, 'told again');
  assert.equal(heard('break_started')[1].id, heard('break_started')[0].id);
  assert.deepEqual(newer.log.findLast((m) => m.type === 'break'), { type: 'break', id: heard('break_started')[0].id }, 'and which break it is');
  // Turning it on starts the countdown, and the song then starts by itself.
  admin.send({ type: 'set', auto: true });
  await until(() => tv.state.rest?.left > 0 && tv.state.rest.left <= 2, 'countdown');
  assert.equal(tv.state.playing, false);
  const resting = tv.state.take;
  await until(() => tv.state.playing && !tv.state.rest, 'started after the break');
  assert.equal(tv.state.take, resting);
  assert.deepEqual([new Set(heard('break_started').map((b) => b.id)).size, heard('break_ended')], [1, [{ next: heard('song_started').at(-1) }]], 'one break, over as the song starts');
  assert.ok(newer.log.findIndex((m) => m.name === 'break_ended') < newer.log.findLastIndex((m) => m.name === 'song_started'));

  // Requests can need approval or be closed. Each guest sees only their own.
  admin.send({ type: 'set', requests: 'ask' });
  await until(() => bob.state.requests === 'ask', 'requests need approval');
  bob.send({ type: 'add', id: B });
  bob.send({ type: 'add', id: B });
  bob.send({ type: 'add', id: B });
  await until(() => admin.state.pending.length === 3, 'requests wait for the host');
  assert.equal(admin.state.queue.length, 1);
  assert.equal(bob.state.pending.length, 3);
  assert.equal(ann.state.pending.length, 0);
  const [yes, no, mine] = admin.state.pending.map((q) => q.qid);
  ann.send({ type: 'remove', qid: yes });
  admin.send({ type: 'approve', qid: yes });
  admin.send({ type: 'approve', qid: yes }); // a double click
  admin.send({ type: 'decline', qid: no });
  bob.send({ type: 'remove', qid: mine });
  await until(() => admin.state.pending.length === 0 && admin.state.queue.length === 2, 'requests answered');
  admin.send({ type: 'set', requests: 'closed' });
  await until(() => bob.state.requests === 'closed', 'requests closed');
  bob.send({ type: 'add', id: B });
  await until(() => bob.log.some((m) => m.type === 'error' && m.text.code === 'guest.closed'), 'closed requests refused');

  // The host can add a song for someone without a phone, and move songs.
  const joinedBefore = heard('singer_joined').length;
  admin.send({ type: 'add', id: B, name: 'Nonna' });
  admin.send({ type: 'add', id: B, name: 'BOB' });
  await until(() => admin.state.queue.length === 4, 'host added two');
  assert.deepEqual(admin.state.singers, ['Ann', 'Bob', 'Nonna']);
  const last = admin.state.queue[3];
  admin.send({ type: 'move', qid: last.qid, to: 0 });
  await until(() => tv.state.queue[0].qid === last.qid, 'moved to the top');
  // Add-ons hear of a name the host added (Bob was here already), and of every change to the queue: the songs
  // waiting, in order, as guests see them, without anyone's id.
  await until(() => heard('queue_changed').at(-1)?.[0]?.qid === last.qid, 'add-ons hear of the move');
  assert.deepEqual(heard('queue_changed').at(-1), asTold(tv.state.queue));
  assert.deepEqual(heard('singer_joined').slice(joinedBefore).map((s) => s.singer), ['Nonna'], 'a new name joins, a known one doesn’t');
  assert.match(heard('singer_joined').at(-1).singer_id, /^g[0-9a-z]+$/);

  // Songs made just to be saved come after songs people are waiting for, and can be put on hold.
  const [C, D, E] = ['ccccccccccc', 'ddddddddddd', 'eeeeeeeeeee'];
  const given = () => newer.log.filter((m) => m.type === 'job').map((m) => m.id);
  admin.send({ type: 'make', items: [{ id: C, title: 'Three' }, { id: C, title: 'Again' }, { id: B, title: 'Saved' }, { id: 'bad', title: 'Bad' }, null] });
  await until(() => admin.state.wishes.length === 1, 'one song to make');
  admin.send({ type: 'add', id: D, title: 'Four', name: 'Nonna' });
  await until(() => admin.state.queue.length === 5, 'a queued song to make');
  newer.send({ type: 'failed', id: A, error: 'No audio' });
  await until(() => given().includes(D), 'the queue goes first');
  assert.ok(!given().includes(C));
  // Making progress and an add-on's label aren't changes to the queue, so add-ons aren't told of them.
  const queues = heard('queue_changed').length, four = admin.state.queue.find((q) => q.song === D);
  newer.send({ type: 'progress', id: D, step: { code: 'making.own', addon: '  Peel  er ', nested: { no: 1 } } }); // OpenSing's own words come as a key and values
  newer.send({ type: 'label', addon: 'votes', qid: four.qid, text: '2 votes' });
  await until(() => { const q = admin.state.queue.find((x) => x.qid === four.qid); return q?.job?.step?.code === 'making.own' && q.job.at === 'making.own' && q.job.step.addon === 'Peel er' && !q.job.step.nested && q.labels?.includes('2 votes'); }, 'progress and a label');
  newer.send({ type: 'label', addon: 'votes', qid: four.qid, text: '' });
  await until(() => !admin.state.queue.find((x) => x.qid === four.qid).labels, 'the label taken off');
  assert.equal(heard('queue_changed').length, queues, 'no queue_changed for progress or labels');
  admin.send({ type: 'set', hold: true });
  await until(() => admin.state.set.hold, 'on hold');
  newer.send({ type: 'done', id: D, title: 'Four', artist: '', duration: 10, lyrics: 'aligned' });
  await until(() => admin.state.queue.every((q) => q.song !== D || !q.job), 'song D ready');
  await sleep(200);
  assert.ok(!given().includes(C), 'nothing is made while on hold');
  admin.send({ type: 'set', hold: false });
  await until(() => given().includes(C), 'then the saved-song list');
  newer.send({ type: 'done', id: C, title: 'Three', artist: '', duration: 10, lyrics: 'aligned' });
  await until(() => admin.state.wishes.length === 0, 'made and off the list');
  admin.send({ type: 'make', items: [{ id: E, title: 'Five' }] });
  await until(() => given().includes(E), 'another song');
  newer.send({ type: 'failed', id: E, error: 'No audio' });
  await until(() => admin.state.wishes[0]?.job?.stage === 'failed', 'a failed song stays listed');
  admin.send({ type: 'unmake', id: E });
  await until(() => admin.state.wishes.length === 0, 'and can be removed');

  // "Next singer" gives the next singer a break too. The host can start early, or turn the countdown off.
  const breaks = heard('break_started').length;
  newer.send({ type: 'breakMusic', addon: 'quiz' }); // music only in a break
  admin.send({ type: 'next', from: admin.state.current.qid });
  await until(() => tv.state.rest?.left > 0 && !tv.state.playing, 'a break after skipping');
  await until(() => heard('break_started').length === breaks + 1, 'add-ons are told');
  assert.ok(heard('break_started').at(-1).seconds > 0 && heard('break_started').at(-1).seconds <= 2, 'with the seconds left');
  const brk = heard('break_started').at(-1).id;
  assert.ok(brk > heard('break_started')[0].id, 'a new break, a new id');
  newer.send({ type: 'breakMusic', addon: 'quiz', break: heard('break_started')[0].id }); // for the last break: a slow upload
  assert.equal(tv.state.music, null, 'music sent before the break isn’t played');
  // +30s adds half a minute, but never makes the break end more than 10 minutes from now.
  admin.send({ type: 'moreTime', take: tv.state.take });
  await until(() => tv.state.rest?.left > 30, '30 seconds more');
  for (let i = 0; i < 25; i++) admin.send({ type: 'moreTime', take: tv.state.take });
  await until(() => tv.state.rest?.left > 590, 'up to 10 minutes');
  await sleep(200);
  assert.ok(tv.state.rest.left <= 600);
  assert.equal(tv.state.music, null, 'music for another break isn’t played');
  // opensing.break_music: the helper puts an add-on's music in, only with the host key from this computer, and the
  // page playing the sound gets it as it gets a song's audio.
  const tune = `${BASE}/api/break-music/quiz`;
  assert.equal((await fetch(`${tune}?type=wav`, { method: 'PUT', body: 'RIFF' })).status, 401, 'only the host');
  assert.equal((await fetch(`${tune}?type=exe`, { method: 'PUT', body: 'RIFF', headers: auth })).status, 415, 'only music');
  assert.equal((await fetch(`${BASE}/api/break-music/Bad`, { method: 'PUT', body: 'RIFF', headers: auth })).status, 404);
  assert.equal((await fetch(`${tune}?type=wav`, { method: 'PUT', body: 'RIFF', headers: auth })).status, 409, 'only for a break');
  assert.equal((await fetch(`${tune}?type=wav&break=${heard('break_started')[0].id}`, { method: 'PUT', body: 'RIFF', headers: auth })).status, 409, 'for the break on now');
  assert.equal((await fetch(`${tune}?type=wav&break=${brk}`, { method: 'PUT', body: 'RIFF', headers: auth })).status, 204);
  assert.equal((await fetch(tune)).status, 401, 'as a song’s audio, it needs the host key');
  assert.equal((await fetch(tune, { headers: { ...auth, 'CF-Connecting-IP': '10.0.0.5' } })).status, 403, 'from this computer');
  const got = await fetch(tune, { headers: auth });
  assert.deepEqual([got.headers.get('Content-Type'), await got.text()], ['audio/wav', 'RIFF']);
  newer.send({ type: 'breakMusic', addon: 'quiz', loop: true, break: brk });
  await until(() => tv.state.music?.addon === 'quiz' && admin.state.music?.loop === true, 'the music reaches the TV and admin');
  newer.send({ type: 'breakMusic', addon: 'votes', break: brk });
  await until(() => tv.state.music?.addon === 'votes' && tv.state.music.loop === false, 'the latest add-on wins');
  newer.send({ type: 'breakMusic', addon: 'quiz', stop: true }); // not quiz's to stop now
  tv.send({ type: 'musicEnded', stamp: -1 });
  await sleep(200);
  assert.equal(tv.state.music?.addon, 'votes');
  tv.send({ type: 'musicEnded', stamp: tv.state.music.stamp }); // played to its end
  await until(() => tv.state.music === null, 'over');
  newer.send({ type: 'breakMusic', addon: 'votes', break: brk });
  await until(() => tv.state.music, 'again');
  admin.send({ type: 'stopMusic' });
  await until(() => tv.state.music === null, 'the host stops it');
  newer.send({ type: 'breakMusic', addon: 'quiz', break: brk });
  await until(() => tv.state.music, 'and again');
  // A helper that connects again isn't told of the break while music plays, nor once the host has stopped it in it.
  await rehello();
  await sleep(300);
  assert.equal(heard('break_started').length, breaks + 1, 'not while music plays');
  assert.equal(tv.state.music?.addon, 'quiz', 'which plays on');
  admin.send({ type: 'stopMusic' });
  await until(() => tv.state.music === null, 'stopped');
  await rehello();
  await sleep(300);
  assert.equal(heard('break_started').length, breaks + 1, 'nor after the host stopped it');
  assert.deepEqual(newer.log.findLast((m) => m.type === 'break'), { type: 'break', id: brk }, 'but it is told which break is on, for break_music');
  newer.send({ type: 'breakMusic', addon: 'quiz', break: brk });
  await until(() => tv.state.music, 'an add-on may still play some');
  admin.send({ type: 'set', auto: false });
  await until(() => tv.state.rest?.left === null, 'the countdown stops');
  await sleep(2500);
  assert.equal(tv.state.playing, false, 'an old countdown doesn’t start the song');
  assert.equal(heard('break_started').length, breaks + 1, 'more time and a stopped countdown are the same break');
  // Skipping the song up next is the same break too, but add-ons are told which song it is now (#249).
  assert.equal(heard('break_changed').length, 0, 'the same song so far');
  const skipped = tv.state.current.qid;
  admin.send({ type: 'add', id: B, name: 'Bob' });
  await until(() => tv.state.queue.some((q) => !q.job), 'another after it');
  admin.send({ type: 'next', from: skipped });
  await until(() => heard('break_changed').length === 1 && tv.state.current?.qid !== skipped, 'told of the new song');
  assert.deepEqual([heard('break_changed')[0].id, heard('break_changed')[0].next.qid, heard('break_started').length], [brk, tv.state.current.qid, breaks + 1]);
  // Skipped while the helper is off, in a break whose music was stopped: told when it is back, once.
  const upSecond = tv.state.current.qid;
  admin.send({ type: 'add', id: B, name: 'Ann' });
  await until(() => tv.state.queue.some((q) => !q.job), 'one more after it');
  admin.send({ type: 'stopMusic' });
  await until(() => tv.state.music === null, 'stopped again');
  newer.ws.close();
  await until(() => !admin.state.helper, 'the helper is off');
  admin.send({ type: 'next', from: upSecond });
  await until(() => tv.state.current && tv.state.current.qid !== upSecond, 'skipped meanwhile');
  await rehello();
  await until(() => heard('break_changed').at(-1)?.next?.qid === tv.state.current.qid, 'told once it is back');
  assert.equal(heard('break_started').length, breaks + 1, 'and the break isn’t started again');
  admin.send({ type: 'play', on: true, qid: tv.state.current.qid });
  await until(() => tv.state.playing && tv.state.rest === null, 'started by the host');
  await until(() => tv.state.music === null && heard('break_ended').at(-1)?.next?.qid === tv.state.current.qid, 'the break and its music end as the song starts');
  assert.equal((await fetch(`${tune}?type=wav&break=${brk}`, { method: 'PUT', body: 'late', headers: auth })).status, 409, 'an upload that ends after its break is refused');
  assert.equal(await (await fetch(tune, { headers: auth })).text(), 'RIFF', 'and leaves the file as it was');
  await rehello();
  assert.deepEqual(newer.log.findLast((m) => m.type === 'break'), { type: 'break', id: null }, 'no break: a helper is told so');

  // "End song early" asks a TV that's playing to fade out. The song stays up until the TV says it has ended.
  const { take: fading, current: { qid } } = tv.state;
  tv.send({ type: 'player', phase: 'playing', take: fading });
  await until(() => admin.state.player?.phase === 'playing', 'the TV is playing');
  tv.send({ type: 'pos', take: fading, pos: 2 }); // the last report says 2 s; the TV has since been moved to 40 s
  await until(() => newer.log.findLast((m) => m.type === 'clock')?.pos === 2, 'the TV is 2 s in');
  admin.send({ type: 'next', from: qid, fade: true });
  await until(() => tv.log.some((m) => m.type === 'fade' && m.take === fading), 'the TV is asked to fade');
  assert.equal(tv.state.current.qid, qid);
  assert.equal(newer.log.findLast((m) => m.type === 'clock').fade, null, 'not until the TV says where it began');
  // The helper's outputs fade with it from where the TV says it began (song time, so a pause mid-fade pauses it), and
  // the clock keeps saying it for the rest of the take. Only the first counts.
  tv.send({ type: 'fading', take: fading, pos: 40.5 });
  await until(() => Number.isFinite(newer.log.findLast((m) => m.type === 'clock')?.fade), 'the helper hears where the fade began');
  const faded = newer.log.findLast((m) => m.type === 'clock').fade;
  assert.equal(faded, 40.5);
  tv.send({ type: 'fading', take: fading, pos: 50 });
  tv.send({ type: 'pos', take: fading, pos: 3, at: Date.now() });
  await until(() => newer.log.findLast((m) => m.type === 'clock')?.pos === 3, 'a heartbeat during the fade');
  assert.equal(newer.log.findLast((m) => m.type === 'clock').fade, faded, 'still fading');
  // If the TV isn't playing, the song ends straight away.
  tv.send({ type: 'player', phase: 'error', take: fading });
  await until(() => admin.state.player?.phase === 'error', 'the TV has stopped');
  admin.send({ type: 'next', from: qid, fade: true });
  await until(() => tv.state.current?.qid !== qid, 'ended without the TV');

  // Guests choose a colour, can add songs for other people, and can pick a colour for one song.
  admin.send({ type: 'set', requests: 'open' });
  const cat = await client({ role: 'guest', gid: 'cat-cat-cat-cat-1', name: 'Cat', colour: 4, code: CODE });
  const dan = await client({ role: 'guest', gid: 'dan-dan-dan-dan-1', name: 'Dan', colour: 99, code: CODE });
  await until(() => cat.state?.requests === 'open' && dan.state, 'two more guests');
  assert.equal(cat.state.colour, 4);
  assert.ok(dan.state.colour >= 0 && dan.state.colour < 6, 'a colour that doesn’t exist is ignored');
  const added = async (who, m) => {
    const before = new Set(admin.state.queue.map((q) => q.qid));
    who.send({ type: 'add', id: B, ...m });
    await until(() => admin.state.queue.some((q) => !before.has(q.qid)), `added ${JSON.stringify(m)}`);
    return admin.state.queue.find((q) => !before.has(q.qid));
  };
  const seen = (who, q) => who.state.queue.find((x) => x.qid === q.qid);
  const own = await added(cat, {}); // a page from before names and colours
  assert.deepEqual([own.singer, own.colour], ['Cat', 4]);
  const red = await added(cat, { name: ' cat ', colour: 0 });
  assert.deepEqual([red.singer, red.colour], ['Cat', 0]);
  assert.equal(seen(admin, own).colour, 4, 'the colour is only for that song');
  const friend = await added(cat, { name: 'Luca', colour: 3 });
  assert.deepEqual([friend.singer, friend.colour], ['Luca', 3]);
  assert.deepEqual([seen(cat, friend).mine, seen(cat, friend).you], [true, false]);
  assert.equal(seen(dan, friend).mine, false);
  const forDan = await added(cat, { name: 'DAN', colour: -1 });
  assert.deepEqual([forDan.singer, forDan.colour], ['Dan', dan.state.colour], 'an existing singer keeps their name and colour');
  assert.deepEqual([seen(dan, forDan).mine, seen(dan, forDan).you], [true, true]);
  // Dan's second song waits for a later round, after Luca's first.
  const danTwo = await added(dan, {});
  const place = (q) => admin.state.queue.findIndex((x) => x.qid === q.qid);
  assert.ok(place(friend) < place(danTwo) && place(forDan) < place(danTwo), 'turns follow the singer, not the phone');
  // Songs for other people count towards the limit of the phone that added them.
  await added(cat, { name: 'Luca' });
  cat.send({ type: 'add', id: B, name: 'Someone new' });
  await until(() => cat.log.some((m) => m.type === 'error' && m.text.code === 'guest.full' && m.text.n === 5), 'the limit is for each phone');
  assert.ok(!admin.state.singers.includes('Someone new'));
  // The singer and whoever added the song can remove it. Nobody else can.
  dan.send({ type: 'remove', qid: friend.qid });
  dan.send({ type: 'remove', qid: forDan.qid });
  await until(() => place(forDan) < 0, 'the singer removed it');
  assert.ok(place(friend) >= 0, 'another guest can’t');
  cat.send({ type: 'remove', qid: friend.qid });
  await until(() => place(friend) < 0, 'whoever added it removed it');
  // Removed songs are kept, so admin can put one back for the same singer.
  const gone = admin.state.history.find((h) => h.how === 'removed' && h.title === friend.title && h.singer === friend.singer);
  assert.ok(gone, 'a removed song is in the history');
  const before = new Set(admin.state.queue.map((q) => q.qid));
  // Repeated clicks before the song lookup finishes must take the same history entry only once.
  for (let i = 0; i < 4; i++) admin.send({ type: 'again', hid: gone.hid });
  await until(() => !admin.state.history.some((h) => h.hid === gone.hid), 'put back');
  const back = admin.state.queue.find((q) => !before.has(q.qid));
  assert.deepEqual([back.singer, back.title, back.colour], [friend.singer, friend.title, friend.colour]);
  admin.send({ type: 'remove', qid: back.qid });
  await until(() => place(back) < 0, 'removed again');
  assert.ok(admin.state.queue.every((q) => before.has(q.qid)), 'Put back added only one turn for that history entry');
  assert.ok(!('history' in dan.state), 'guests don’t see the history');
  // The name and colour are kept while the host decides.
  admin.send({ type: 'set', requests: 'ask' });
  await until(() => cat.state.requests === 'ask', 'asking first');
  cat.send({ type: 'add', id: B, name: 'Mia', colour: 5 });
  await until(() => cat.state.pending.length === 1 && admin.state.pending.length === 1, 'asked for a friend');
  assert.equal(dan.state.pending.length, 0);
  const [{ qid: asked }] = admin.state.pending;
  admin.send({ type: 'approve', qid: asked });
  await until(() => admin.state.queue.some((q) => q.singer === 'Mia'), 'approved');
  const mia = admin.state.queue.find((q) => q.singer === 'Mia');
  assert.equal(mia.colour, 5);
  assert.equal(seen(cat, mia).mine, true);
  // Changing your name and colour keeps your songs. You can't take over someone else's ID.
  cat.send({ type: 'hello', gid: 'dan-dan-dan-dan-1', name: 'Kate', colour: 2 });
  await until(() => cat.state.colour === 2 && seen(cat, own)?.singer === 'Kate', 'changed name and colour');
  assert.equal(seen(cat, own).you, true);
  assert.equal(seen(dan, danTwo).singer, 'Dan');

  // A request gate (opensing.request_gate): with one among the helper's add-ons, a guest's request waits for its answer.
  await rehello({ gates: ['bouncer', 'Bad Id'] });
  admin.send({ type: 'set', requests: 'open' });
  await until(() => dan.state.requests === 'open', 'open again');
  const eve = await client({ role: 'guest', gid: 'eve-eve-eve-eve-1', name: 'Eve', code: CODE });
  await until(() => eve.state, 'a guest with nothing waiting');
  const gate = async (who, m = {}) => {
    const asked = newer.log.filter((x) => x.type === 'gate').length, told = who.log.length;
    who.send({ type: 'add', id: B, ...m });
    await until(() => newer.log.filter((x) => x.type === 'gate').length > asked, 'the helper is asked');
    await sleep(100);
    assert.ok(!who.log.slice(told).some((x) => x.type === 'added'), 'the guest hears only once it is decided');
    return { ...newer.log.filter((x) => x.type === 'gate').at(-1), heard: () => who.log.slice(told) };
  };
  const answer = (g, a) => newer.send({ type: 'gated', rid: g.rid, ...a });
  const requestedBefore = newer.log.filter((x) => x.type === 'requested').length;
  let g = await gate(eve, { name: 'Eve' });
  assert.deepEqual(g.request, { song: B, title: 'Two!', artist: 'Y', singer: 'Eve', by: 'Eve', notes: {} }); // its saved names
  assert.deepEqual(g.party.queue, asTold(admin.state.queue).map(({ qid, ...q }) => q), 'it decides from the queue, as add-ons are told it');
  assert.ok(Array.isArray(g.party.history) && Array.isArray(g.party.waiting) && 'now' in g.party && g.party.history.every((h) => h.at < 1e11), 'with the history, at in seconds');
  assert.equal(newer.log.filter((x) => x.type === 'requested').length, requestedBefore, 'song_requested waits for the answer');
  answer(g, { answer: 'in' });
  await until(() => g.heard().some((x) => x.type === 'added' && x.ask === false), 'let in');
  assert.ok(admin.state.queue.some((q) => q.singer === 'Eve'));
  assert.equal(newer.log.filter((x) => x.type === 'requested').length, requestedBefore + 1, 'and song_requested goes out');
  g = await gate(eve);
  answer(g, { answer: 'no', reason: '  Already   sung tonight!  ' });
  await until(() => g.heard().some((x) => x.type === 'error' && x.text === 'Already sung tonight!'), 'turned down, with the add-on’s reason');
  assert.ok(!g.heard().some((x) => x.type === 'added') && admin.state.pending.length === 0, 'nothing waits');
  assert.equal(newer.log.filter((x) => x.type === 'requested').length, requestedBefore + 1, 'and no song_requested');
  g = await gate(eve, { name: 'Zoe' }); // someone new joins only once their request is let in or sent to the host
  assert.equal(g.request.singer, 'Zoe');
  answer(g, { answer: 'no', reason: 'Not tonight' });
  await until(() => g.heard().some((x) => x.type === 'error' && x.text === 'Not tonight'), 'turned down');
  assert.ok(!admin.state.singers.includes('Zoe') && !heard('singer_joined').some((x) => x.singer === 'Zoe'), 'Zoe never joined');
  g = await gate(eve);
  answer(g, { answer: 'host', note: [{ code: 'gate.asked', names: 'bouncer' }, ' its own  words '] });
  await until(() => admin.state.pending.some((q) => q.why?.[0]?.names === 'bouncer' && q.why[1] === 'its own words'), 'sent to the host, saying why');
  await until(() => eve.state.pending.length === 1, 'the guest sees it waiting');
  assert.ok(g.heard().some((x) => x.type === 'added' && x.ask === true) && !('why' in eve.state.pending[0]), 'for the host, without the host’s note');
  answer(g, { answer: 'in' });
  await sleep(200);
  assert.equal(eve.log.filter((x) => x.type === 'added').length, 2, 'a second answer to the same request is ignored');
  g = await gate(eve);
  answer(g, { answer: 'no', reason: '' });
  await until(() => admin.state.pending.some((q) => q.why?.code === 'gate.odd'), 'a no without a reason goes to the host');
  for (const q of admin.state.pending) admin.send({ type: 'decline', qid: q.qid });
  await until(() => !admin.state.pending.length, 'declined');
  // With a request id (#179): a resend while the gate decides gets nothing and isn't asked about again; the real
  // answer comes with the id, and a resend after it gets that same answer, a refusal too.
  g = await gate(eve, { rid: 'eve-gate-1' });
  const gatesAsked = newer.log.filter((x) => x.type === 'gate').length;
  eve.send({ type: 'add', id: B, rid: 'eve-gate-1' });
  await sleep(200);
  assert.ok(!g.heard().some((x) => x.type === 'added' || x.type === 'error'), 'nothing while it is decided');
  answer(g, { answer: 'no', reason: 'Not this one' });
  await until(() => g.heard().some((x) => x.type === 'error' && x.text === 'Not this one' && x.rid === 'eve-gate-1'), 'the real answer, with its id');
  const eveTold = eve.log.length;
  eve.send({ type: 'add', id: B, rid: 'eve-gate-1' });
  await until(() => eve.log.slice(eveTold).some((x) => x.type === 'error' && x.text === 'Not this one' && x.rid === 'eve-gate-1'), 'a resend gets the same answer');
  assert.equal(newer.log.filter((x) => x.type === 'gate').length, gatesAsked, 'and the gate was asked once');
  assert.ok(!admin.state.pending.length && !admin.state.queue.some((q) => q.singer === 'Eve' && q.qid === g.rid), 'nothing added');
  // The host's Ask first only makes it stricter: what a gate lets in still goes to the host.
  admin.send({ type: 'set', requests: 'ask' });
  await until(() => eve.state.requests === 'ask', 'asking first');
  g = await gate(eve);
  answer(g, { answer: 'in' });
  await until(() => admin.state.pending.length === 1 && !admin.state.pending[0].why, 'in, but the host asked to decide');
  // What the host wanted when the request came counts: closing requests meanwhile doesn't let an "in" skip them.
  g = await gate(eve);
  admin.send({ type: 'set', requests: 'closed' });
  await until(() => eve.state.requests === 'closed', 'closed');
  answer(g, { answer: 'in' });
  await until(() => admin.state.pending.some((q) => q.qid === g.rid), 'still the host’s to approve');
  admin.send({ type: 'decline', qid: g.rid });
  admin.send({ type: 'set', requests: 'ask' });
  await until(() => admin.state.pending.length === 1 && eve.state.requests === 'ask', 'asking again');
  // No answer in time, or a helper that goes away: the request goes to the host, never lost, and they see why.
  g = await gate(eve);
  await until(() => admin.state.pending.some((q) => q.why?.code === 'gate.late' && q.why.names === 'bouncer'), 'out of time');
  answer(g, { answer: 'in' });
  await sleep(200);
  assert.equal(admin.state.pending.length, 2, 'a late answer changes nothing');
  // Requests waiting for a gate count toward the guest's limit: Eve has a song in the queue, two for the host, two deciding.
  // And a gate sees the requests still being decided, so two at once can't both slip past it.
  await gate(eve);
  const second = await gate(eve);
  assert.deepEqual(second.party.deciding, [{ song: B, title: 'Two!', artist: 'Y', singer: 'Eve' }]);
  eve.send({ type: 'add', id: B });
  await until(() => eve.log.some((x) => x.type === 'error' && x.text.code === 'guest.full'), 'the limit counts it');
  newer.ws.close();
  await until(() => admin.state.pending.some((q) => q.why?.code === 'gate.left' && q.why.names === 'bouncer'), 'the helper went away');
  // With the helper away, its gates can't check a request: the host decides it.
  await until(() => { // they come one by one
    for (const q of admin.state.pending) admin.send({ type: 'decline', qid: q.qid });
    return !admin.state.pending.length;
  }, 'declined');
  eve.send({ type: 'add', id: B });
  await until(() => admin.state.pending.some((q) => q.why?.code === 'gate.off'), 'no helper to run the gates');
  await rehello({ gates: ['bouncer'] });
  for (const q of admin.state.pending) admin.send({ type: 'decline', qid: q.qid });
  await until(() => !admin.state.pending.length, 'declined');
  g = await gate(eve);
  await rehello(); // and without gates from now on
  await until(() => admin.state.pending.some((q) => q.why?.code === 'gate.restarted' && q.why.names === 'bouncer'), 'the helper started again');
  for (const q of admin.state.pending) admin.send({ type: 'decline', qid: q.qid });
  admin.send({ type: 'remove', qid: admin.state.queue.find((q) => q.singer === 'Eve').qid });
  await until(() => !admin.state.pending.length && !admin.state.queue.some((q) => q.singer === 'Eve'), 'Eve’s songs gone');
  eve.ws.close();

  // An add-on moves songs waiting (opensing.move_queue, swap_queue), straight away or once the host accepts.
  const hostAdd = async (name) => {
    const was = new Set(admin.state.queue.map((q) => q.qid));
    admin.send({ type: 'add', id: B, name });
    await until(() => admin.state.queue.some((q) => !was.has(q.qid)), `a song for ${name}`);
    return admin.state.queue.find((q) => !was.has(q.qid)).qid;
  };
  const mo1 = await hostAdd('Mo'), ned1 = await hostAdd('Ned'), mo2 = await hostAdd('Mo'), ned2 = await hostAdd('Ned');
  const inLine = () => admin.state.queue.map((q) => q.qid);
  const moveIt = (addon, body, headers = auth) => fetch(`${BASE}/api/queue/${addon}`, { method: 'POST', headers, body: JSON.stringify(body) });
  assert.equal((await moveIt('quiz', { qid: mo2, to: 0 }, {})).status, 401, 'only the helper');
  assert.equal((await moveIt('nobody', { qid: mo2, to: 0 })).status, 403, 'only an add-on the helper has');
  assert.equal((await moveIt('quiz', { qid: 99999, to: 0 })).status, 404, 'only a song waiting');
  assert.equal((await moveIt('quiz', { qid: mo2, to: inLine().length })).status, 400, 'only a place the queue has');
  assert.equal((await moveIt('quiz', { qid: mo2, to: -1 })).status, 400);
  assert.equal((await moveIt('quiz', { qid: mo2, with: mo2 })).status, 400, 'a song can’t swap with itself');
  // Straight away, as the host's own move: Mo's next song comes in the round after where Mo2 landed, as Ned's does
  // after the host moved Ned2 there (else Mo3 would come after Ned3).
  let prior = inLine(), mark = newer.log.length;
  let moved = await moveIt('quiz', { qid: mo2, to: 0 });
  assert.equal(moved.status, 200);
  assert.match((await moved.json()).line, new RegExp(`^Moved .+ \\(Mo\\) from place ${prior.indexOf(mo2) + 1} to 1$`), 'a line for its log');
  await until(() => inLine()[0] === mo2, 'moved to the top');
  assert.deepEqual(inLine(), [mo2, ...prior.filter((x) => x !== mo2)]);
  assert.deepEqual(admin.state.queue[0].moved, { code: 'queue.movedBy', names: 'Quiz' }, 'the host sees which add-on moved it');
  assert.ok(admin.state.cardWords.quiz.code === 'queue.moved' && admin.state.cardWords.quiz.song.endsWith(' (Mo)') && admin.state.cardWords.quiz.to === 1, 'and on its row in the Add-ons tab');
  assert.ok(!('moved' in dan.state.queue[0]), 'guests don’t');
  assert.ok(newer.log.slice(mark).some((m) => m.name === 'queue_changed') && !newer.log.slice(mark).some((m) => m.name === 'move_answered'), 'add-ons hear the queue, and nothing is answered');
  admin.send({ type: 'move', qid: ned2, to: 1 });
  await until(() => inLine()[1] === ned2, 'the host moved Ned2 after it');
  const mo3 = await hostAdd('Mo'), ned3 = await hostAdd('Ned');
  assert.equal(inLine().indexOf(ned3), inLine().indexOf(mo3) + 1, 'the same turns either way');
  // Asking the host first: nothing changes until they answer, in admin. One open move per song per add-on.
  prior = inLine();
  const answers = () => newer.log.filter((m) => m.name === 'move_answered');
  const askedMove = await moveIt('quiz', { qid: ned1, to: 1, ask: true });
  assert.match((await askedMove.json()).line, new RegExp(`^Asked the host to move .+ \\(Ned\\) from place ${prior.indexOf(ned1) + 1} to 2$`));
  await moveIt('quiz', { qid: ned1, to: 0, ask: true }); // replaces the last
  await moveIt('hello', { qid: ned1, to: 3, ask: true });
  await until(() => admin.state.proposals?.length === 2, 'two moves to answer');
  assert.deepEqual(admin.state.proposals.map((p) => [p.addon, p.qid, p.swap, p.words]), [['quiz', ned1, false, { code: 'queue.move', song: 'Two! (Ned)', from: prior.indexOf(ned1) + 1, to: 1 }],
    ['hello', ned1, false, { code: 'queue.move', song: 'Two! (Ned)', from: prior.indexOf(ned1) + 1, to: 4 }]]);
  assert.deepEqual(inLine(), prior, 'nothing moved yet');
  assert.ok(!('proposals' in dan.state), 'guests don’t see them');
  admin.send({ type: 'answerMove', pid: admin.state.proposals[1].pid, yes: false });
  await until(() => answers().length === 1, 'the add-on hears it was turned down');
  assert.deepEqual([answers()[0].addon, answers()[0].data], ['hello', { qid: ned1, to: 3, accepted: false, why: 'turned down' }]);
  assert.deepEqual(inLine(), prior, 'turned down: nothing changes');
  mark = newer.log.length;
  admin.send({ type: 'answerMove', pid: admin.state.proposals[0].pid, yes: true });
  await until(() => answers().length === 2 && inLine()[0] === ned1, 'accepted');
  assert.deepEqual([answers()[1].addon, answers()[1].data], ['quiz', { qid: ned1, to: 0, accepted: true, why: 'accepted' }]);
  const after = newer.log.slice(mark);
  assert.ok(after.findIndex((m) => m.name === 'queue_changed') < after.findIndex((m) => m.name === 'move_answered'), 'after the queue it changed');
  assert.deepEqual(admin.state.queue[0].moved, { code: 'queue.movedBy', names: 'Quiz' });
  assert.ok(admin.state.cardWords.quiz.code === 'queue.moved' && admin.state.cardWords.quiz.song === 'Two! (Ned)' && admin.state.cardWords.quiz.to === 1, 'an accepted move is on its row too');
  assert.equal(admin.state.proposals.length, 0);
  // A swap, asked for and accepted: the two change places.
  prior = inLine();
  await moveIt('quiz', { qid: mo1, with: ned3, ask: true });
  await until(() => admin.state.proposals.length === 1, 'a swap to answer');
  assert.deepEqual([admin.state.proposals[0].swap, admin.state.proposals[0].words], [true, { code: 'queue.swap', song: 'Two! (Mo)', other: 'Two! (Ned)', from: prior.indexOf(mo1) + 1, to: prior.indexOf(ned3) + 1 }]);
  admin.send({ type: 'answerMove', pid: admin.state.proposals[0].pid, yes: true });
  await until(() => answers().length === 3, 'swapped');
  assert.deepEqual(inLine(), prior.map((x) => (x === mo1 ? ned3 : x === ned3 ? mo1 : x)));
  // An accepted move is as many places from where the song is then: songs ahead that left meanwhile can't turn "up
  // one" into a move down. One that would now leave it where it is moves nothing.
  const qa = await hostAdd('Qa'), qb = await hostAdd('Qb'), qc = await hostAdd('Qc');
  await moveIt('quiz', { qid: qc, to: inLine().indexOf(qc) - 1, ask: true });
  await until(() => admin.state.proposals.length === 1, 'up one, to answer');
  admin.send({ type: 'remove', qid: qa });
  admin.send({ type: 'remove', qid: qb });
  await until(() => !inLine().includes(qa) && !inLine().includes(qb), 'two songs ahead left');
  const qcAt = inLine().indexOf(qc);
  assert.deepEqual([admin.state.proposals[0].words.from, admin.state.proposals[0].words.to], [qcAt + 1, qcAt], 'admin shows the move from where it is now');
  admin.send({ type: 'answerMove', pid: admin.state.proposals[0].pid, yes: true });
  await until(() => answers().length === 4, 'accepted');
  assert.equal(inLine().indexOf(qc), qcAt - 1, 'up one from where it was then');
  assert.deepEqual(answers()[3].data, { qid: qc, to: qcAt - 1, accepted: true, why: 'accepted' });
  await moveIt('quiz', { qid: qc, to: inLine().indexOf(qc) - 1, ask: true });
  await until(() => admin.state.proposals.length === 1, 'up one again');
  admin.send({ type: 'move', qid: qc, to: 0 });
  await until(() => inLine()[0] === qc, 'the host put it first');
  const movedBefore = admin.state.queue[0].moved;
  admin.send({ type: 'answerMove', pid: admin.state.proposals[0].pid, yes: true });
  await until(() => answers().length === 5, 'answered');
  assert.deepEqual(answers()[4].data, { qid: qc, to: 0, accepted: true, why: 'already there' });
  assert.deepEqual(admin.state.queue[0].moved, movedBefore, 'nothing moved, nothing said');
  admin.send({ type: 'remove', qid: qc });
  // Left unanswered while the song leaves the queue: dropped, nothing changes, and the add-on hears so. An answer
  // that comes after says so to the host.
  await moveIt('quiz', { qid: mo3, to: 0, ask: true });
  await until(() => admin.state.proposals.length === 1, 'a move to answer');
  const stale = admin.state.proposals[0].pid;
  admin.send({ type: 'remove', qid: mo3 });
  await until(() => answers().length === 6, 'dropped');
  assert.deepEqual(answers()[5].data, { qid: mo3, to: 0, accepted: false, why: 'left the queue' });
  assert.equal(admin.state.proposals.length, 0);
  admin.send({ type: 'answerMove', pid: stale, yes: true });
  await until(() => admin.log.some((m) => m.type === 'note' && m.text.code === 'host.moveGone'), 'an answer too late');
  // An add-on switched off (the helper starts again without it) can't move songs, and its open moves go.
  await moveIt('quiz', { qid: mo1, to: 0, ask: true });
  await until(() => admin.state.proposals.length === 1, 'a move to answer');
  newer.send({ type: 'label', addon: 'quiz', qid: mo1, text: '3 ripe' });
  await until(() => admin.state.queue.find((q) => q.qid === mo1).labels?.includes('3 ripe'), 'a label from it');
  await rehello({ addons: { hello: { title: 'Hello' } } });
  await until(() => admin.state.proposals.length === 0, 'its moves went with it');
  assert.ok(!admin.state.queue.find((q) => q.qid === mo1).labels, 'and its labels');
  assert.equal((await moveIt('quiz', { qid: mo1, to: 0 })).status, 403);
  await rehello();
  for (const qid of [mo1, ned1, mo2, ned2, ned3]) admin.send({ type: 'remove', qid });
  await until(() => !admin.state.queue.some((q) => ['Mo', 'Ned'].includes(q.singer)), 'their songs gone');

  // Lists: admin edits them, guests see the ones that aren't hidden, the TV gets none.
  const listed = (c) => c.state.lists?.map((l) => l.name);
  assert.equal(admin.state.lists.length, 4, 'the starting lists');
  assert.equal(tv.state.lists, undefined);
  cat.send({ type: 'list', op: 'create', name: 'Guest list' });
  admin.send({ type: 'list', op: 'create', name: '  Ours  ', song: A });
  await until(() => listed(admin).includes('Ours'), 'list created');
  assert.ok(!listed(admin).includes('Guest list'), 'guests can’t edit lists');
  const ours = admin.state.lists.at(-1);
  assert.deepEqual(ours.songs, [A]);
  for (const song of [B, B, '../x']) admin.send({ type: 'list', op: 'add', id: ours.id, song });
  admin.send({ type: 'list', op: 'move', id: ours.id, to: 0 });
  admin.send({ type: 'list', op: 'rename', id: ours.id, name: 'Mine' });
  await until(() => admin.state.lists[0].name === 'Mine', 'moved and renamed');
  assert.deepEqual(admin.state.lists[0].songs, [A, B], 'no repeats or bad IDs');
  admin.send({ type: 'list', op: 'hide', id: ours.id, hidden: true });
  await until(() => !listed(cat).includes('Mine'), 'hidden from guests');
  assert.ok(listed(admin).includes('Mine'));
  admin.send({ type: 'list', op: 'remove', id: ours.id, song: A });
  admin.send({ type: 'list', op: 'delete', id: admin.state.lists[1].id });
  await until(() => admin.state.lists.length === 4 && admin.state.lists[0].songs.length === 1, 'song removed and a list deleted');

  // TV pages are screens: any number, counted in admin. They see the player but can't control anything.
  const screen1 = await client({ role: 'screen', key: KEY });
  const screen2 = await client({ role: 'screen', key: KEY, cast: true });
  await until(() => admin.state.screens === 2 && screen1.state && screen2.state, 'two screens');
  assert.equal(admin.state.casts, 1, 'admin knows which TV page is cast');
  screen1.send({ type: 'uncast' });
  admin.send({ type: 'uncast' });
  await until(() => screen2.log.some((m) => m.type === 'uncast'), 'stop casting reaches the cast page');
  assert.ok(!screen1.log.some((m) => m.type === 'uncast'), 'only the cast page is asked, and a screen can’t ask');
  assert.ok('player' in screen1.state && !('lists' in screen1.state), 'screens get the player, not the lists');
  screen1.send({ type: 'set', volume: 1 });
  screen1.send({ type: 'next', from: admin.state.current?.qid ?? null });
  screen2.ws.close();
  await until(() => admin.state.screens === 1, 'a screen closed');
  assert.notEqual(admin.state.set.volume, 1, 'a screen can’t change settings');
  assert.equal(screen1.closed, undefined, 'a new screen doesn’t replace the old one');
  screen1.ws.close();

  // Closed requests let back only guests who joined. A new session has the host's code, a fresh queue, opens requests
  // again, and sends guests away.
  admin.send({ type: 'set', requests: 'closed' });
  await until(() => admin.state.set.requests === 'closed' && tv.state.set.requests === 'closed', 'closed');
  assert.equal(cat.state.session, undefined, 'guests don’t get the session');
  const joinedSoFar = heard('singer_joined').length;
  const late = await client({ role: 'guest', gid: 'fay-fay-fay-fay-1', name: 'Fay', code: CODE });
  await until(() => late.closed === 4002, 'a new guest can’t join while requests are closed');
  assert.deepEqual(late.log.find((m) => m.type === 'refused').text, { code: 'guest.closedJoin' });
  cat.ws.close();
  const catAgain = await client({ role: 'guest', gid: 'cat-cat-cat-cat-1', name: 'Cat', code: CODE });
  await until(() => catAgain.state, 'a guest who joined gets back in');
  admin.send({ type: 'newSession', code: 'ab' });
  admin.send({ type: 'newSession', code: 'x'.repeat(13) });
  await sleep(300);
  assert.equal(admin.state.session.code, CODE, 'a code must be 4 to 12 letters or numbers');
  const lastStarted = admin.state.session.started;
  assert.equal(catAgain.state.sessionStarted, lastStarted, 'guests know when their session started, to drop a request from the last one');
  admin.send({ type: 'newSession', code: 'sing night 2' });
  await until(() => newer.log.some((m) => m.type === 'event' && m.name === 'party_started'), 'add-ons are told a new party began');
  await until(() => admin.state.session.code === 'SINGNIGHT2', 'new session');
  assert.deepEqual([admin.state.set.requests, admin.state.queue.length, admin.state.current, admin.state.singers.length, admin.state.history.length, admin.state.pending.length],
    ['open', 0, null, 0, 0, 0], 'a new session starts empty, with requests open');
  assert.ok(admin.state.session.started >= lastStarted);
  assert.ok(admin.state.lists.length > 0, 'lists stay');
  await until(() => catAgain.closed === 4003 && dan.closed === 4003, 'guests from the last session are sent away');
  const old = await client({ role: 'guest', gid: 'dan-dan-dan-dan-1', name: 'Dan', code: CODE });
  await until(() => old.closed === 4002, 'the old code no longer works');
  CODE = 'SINGNIGHT2';
  const gus = await client({ role: 'guest', gid: 'gus-gus-gus-gus-1', name: 'Gus', code: 'singnight2' });
  await until(() => gus.state && admin.state.singers.includes('Gus'), 'the new code works');
  assert.equal(gus.state.sessionStarted, admin.state.session.started);
  await until(() => heard('singer_joined').at(-1)?.singer === 'Gus', 'add-ons hear Gus join');
  assert.deepEqual(heard('singer_joined').slice(joinedSoFar), [{ singer: 'Gus', singer_id: guestId('gus-gus-gus-gus-1') }], 'Cat coming back, or Fay kept out, isn’t a new singer');
  assert.deepEqual(heard('queue_changed').at(-1), [], 'the new party’s queue is empty');
  gus.ws.close();

  // The host key only works from this computer, even if another device has it.
  const lan = { 'CF-Connecting-IP': '10.0.0.5' };
  const far = await client({ role: 'admin', key: KEY }, { from: '10.0.0.5' });
  const farTv = await client({ role: 'tv', key: KEY }, { from: '10.0.0.5' });
  await until(() => far.closed === 4001 && farTv.closed === 4001, 'host roles refused from another device');
  assert.equal((await fetch(file, { headers: { ...auth, ...lan } })).status, 403, 'files only from this computer');
  assert.equal((await fetch(`${BASE}/api/songs`, { headers: { ...auth, ...lan } })).status, 401, 'the key alone doesn’t open the song list there');
  assert.equal((await fetch(`${BASE}/api/songs`, { headers: { ...lan, 'X-Session-Code': CODE } })).status, 200, 'the code does');

  // After 5 wrong codes, a device waits, even with the right code. Other devices aren't affected.
  const guess = { 'CF-Connecting-IP': '10.0.0.6' };
  for (let i = 0; i < 3; i++) assert.equal((await fetch(`${BASE}/api/songs`, { headers: { ...guess, 'X-Session-Code': `GUESS${i}` } })).status, 401);
  for (let i = 3; i < 5; i++) {
    const g = await client({ role: 'guest', gid: 'guess-guess-guess-1', name: 'G', code: `GUESS${i}` }, { from: '10.0.0.6' });
    await until(() => g.closed === 4002, 'wrong code');
  }
  const right = await client({ role: 'guest', gid: 'guess-guess-guess-1', name: 'G', code: CODE }, { from: '10.0.0.6' });
  await until(() => right.closed === 4002, 'blocked after 5 wrong codes');
  assert.deepEqual(right.log.find((m) => m.type === 'refused').text, { code: 'guest.blocked', n: 10 });
  assert.equal((await fetch(`${BASE}/api/songs`, { headers: { ...guess, 'X-Session-Code': CODE } })).status, 401, 'the song list too');
  const other = await client({ role: 'guest', gid: 'other-other-other-1', name: 'O', code: CODE }, { from: '10.0.0.7' });
  await until(() => other.state, 'another device still joins');

  // Admin on another device: off until the host sets a password and turns it on, and then only the live controls.
  const phone = { from: '10.0.0.8' }, PASS = 'party-phone';
  admin.send({ type: 'remote', password: 'short' });
  admin.send({ type: 'remote', on: true });
  await until(() => admin.state.remote && !admin.state.remote.on && !admin.state.remote.set, 'no password, so it stays off');
  admin.send({ type: 'remote', password: PASS });
  await until(() => admin.state.remote.set && !admin.state.remote.on, 'a password alone doesn’t turn it on');
  const early = await client({ role: 'admin', key: PASS }, phone);
  await until(() => early.closed === 4001, 'refused while it’s off');
  admin.send({ type: 'remote', on: true });
  await until(() => admin.state.remote.on, 'on');
  const wrongPass = await client({ role: 'admin', key: 'not-the-password' }, phone);
  await until(() => wrongPass.closed === 4001, 'a wrong password is refused');
  const pad = await client({ role: 'admin', key: PASS }, phone);
  await until(() => pad.state?.limited === true, 'the phone opens admin with the password');
  assert.equal(admin.state.limited, false, 'this computer’s admin isn’t limited');
  const padTv = await client({ role: 'tv', key: PASS }, phone);
  const hereWithPass = await client({ role: 'admin', key: PASS });
  await until(() => padTv.closed === 4001 && hereWithPass.closed === 4001, 'the password only opens admin, and only from another device');
  const padAuth = { Authorization: `Bearer ${PASS}`, 'CF-Connecting-IP': '10.0.0.8' };
  assert.equal((await fetch(`${BASE}/api/songs`, { headers: padAuth })).status, 200, 'the phone gets the song list');
  assert.equal((await fetch(file, { headers: padAuth })).status, 403, 'but never the sound files');
  const wasSet = { ...admin.state.set }, wasCode = admin.state.session.code;
  pad.send({ type: 'set', volume: wasSet.volume === 37 ? 38 : 37, out: wasSet.out === 'tv' ? 'computer' : 'tv', banana: !wasSet.banana, folder: 'C:\\elsewhere' });
  await until(() => admin.state.set.volume !== wasSet.volume, 'the phone changes the volume');
  assert.deepEqual([admin.state.set.out, admin.state.set.banana, admin.state.set.folder], [wasSet.out, wasSet.banana, wasSet.folder], 'but not the settings');
  pad.send({ type: 'files', browse: 'quiz', page: 2 });
  await until(() => browsed().at(-1).page === 2, 'the phone browses a store too');
  // The phone answers the moves add-ons ask for, too.
  const padSong = await hostAdd('Pia');
  await moveIt('quiz', { qid: padSong, to: 0, ask: true });
  await until(() => pad.state.proposals?.length === 1, 'the phone sees the move');
  pad.send({ type: 'answerMove', pid: pad.state.proposals[0].pid, yes: false });
  await until(() => !admin.state.proposals.length && answers().at(-1).data.qid === padSong, 'and turns it down');
  admin.send({ type: 'remove', qid: padSong });
  pad.send({ type: 'newSession', code: 'PHONE1' });
  pad.send({ type: 'remote', password: 'taken-over' });
  admin.send({ type: 'set', volume: wasSet.volume });
  await until(() => admin.state.set.volume === wasSet.volume, 'volume back');
  assert.equal(admin.state.session.code, wasCode, 'the phone can’t start a new session');
  const still = await client({ role: 'admin', key: PASS }, phone);
  await until(() => still.state?.limited, 'or change the password');
  admin.send({ type: 'remote', on: false });
  await until(() => pad.closed === 4001 && still.closed === 4001 && !admin.state.remote.on, 'turning it off sends the phone away');

  // A page sending far too much is slowed down.
  for (let i = 0; i < 40; i++) other.send({ type: 'search', q: 'x' });
  await until(() => other.log.some((m) => m.type === 'error' && m.text.code === 'guest.tooFast'), 'too fast');
  assert.equal(other.log.filter((m) => m.text?.code === 'guest.tooFast').length, 1, 'said once');
  other.ws.close();

  // Through the relay, a device can't claim to be this computer: the relay puts in its real address.
  const lanAddress = Object.values(networkInterfaces()).flat().find((a) => a.family === 'IPv4' && !a.internal)?.address;
  if (lanAddress) {
    const r = await relay({ host: '0.0.0.0', port: PORT + 1, inner: PORT });
    const via = `http://${lanAddress}:${PORT + 1}`;
    const fake = await fetch(`${via}/api/songs`, { headers: { ...auth, 'CF-Connecting-IP': '127.0.0.1' } });
    assert.equal(fake.status, 401, 'a fake address is replaced');
    assert.equal((await fetch(`${via}/api/songs`, { headers: { 'X-Session-Code': CODE } })).status, 200, 'pages and the song list pass through');
    const sneak = await client({ role: 'admin', key: KEY }, { base: via, from: '127.0.0.1' });
    await until(() => sneak.closed === 4001, 'no host roles through the relay from another address');
    const viaGuest = await client({ role: 'guest', gid: 'relay-relay-relay-1', name: 'R', code: CODE }, { base: via });
    await until(() => viaGuest.state, 'guests connect through the relay');
    viaGuest.ws.close();
    // The door for add-ons' ways in: whoever comes through it can be a guest and nothing else, even from this computer,
    // with the host's key, or with the password for admin on another device.
    const door = await relay({ host: '127.0.0.1', port: PORT + 2, inner: PORT, as: 'outside' });
    const through = `http://127.0.0.1:${PORT + 2}`;
    assert.equal((await fetch(`${through}/api/songs`, { headers: auth })).status, 401, 'the host’s key opens nothing through the door');
    assert.equal((await fetch(`${through}/api/songs`, { headers: { 'X-Session-Code': CODE } })).status, 200, 'the party’s code does');
    const doorAdmin = await client({ role: 'admin', key: KEY }, { base: through });
    await until(() => doorAdmin.closed === 4001, 'no admin through the door');
    admin.send({ type: 'remote', password: PASS });
    admin.send({ type: 'remote', on: true });
    await until(() => admin.state.remote.on, 'admin on another device is on');
    const doorPhone = await client({ role: 'admin', key: PASS }, { base: through });
    await until(() => doorPhone.closed === 4001, 'not with the password for admin on another device either');
    assert.equal((await fetch(`${through}/api/songs`, { headers: { Authorization: `Bearer ${PASS}` } })).status, 401, 'nor the song list with it');
    admin.send({ type: 'remote', on: false });
    const doorGuest = await client({ role: 'guest', gid: 'door-door-door-door1', name: 'D', code: CODE }, { base: through });
    await until(() => doorGuest.state, 'a guest with the code comes in through the door');
    doorGuest.ws.close();
    door.closeAllConnections();
    door.close();
    const here = await client({ role: 'admin', key: KEY }, { base: `http://127.0.0.1:${PORT + 1}` });
    await until(() => here.state, 'this computer still gets in through the relay');
    here.ws.close();
    r.close();
  } else console.log('No network address, so the relay check was skipped.');

  // With automatic start on, a song that becomes ready while nothing is up starts after its break: when it finishes
  // being made, or when it's added to an empty queue. The party's first song still waits for the host.
  const late3 = 'lllllllllll';
  admin.send({ type: 'set', auto: true, requests: 'open' });
  admin.send({ type: 'add', id: B, name: 'Hal' });
  await until(() => admin.state.queue.some((q) => q.song === B), 'a ready song is waiting');
  await sleep(2500);
  assert.equal(admin.state.current, null, 'the first song waits for the host');
  admin.send({ type: 'next', from: null });
  await until(() => tv.state.playing, 'the host starts the first song');
  admin.send({ type: 'add', id: late3, title: 'Three', name: 'Hal' });
  await until(() => admin.state.queue.some((q) => q.song === late3 && q.job), 'the next song is being made');
  tv.send({ type: 'ended', take: tv.state.take });
  await until(() => admin.state.current === null, 'nothing is ready, so nothing is up');
  newer.send({ type: 'done', id: late3, title: 'Three', artist: 'Z', duration: 10, lyrics: 'aligned', stats: {} });
  await until(() => tv.state.current?.title === 'Three' && tv.state.playing, 'it starts once it’s made');
  tv.send({ type: 'ended', take: tv.state.take });
  await until(() => admin.state.current === null && !admin.state.queue.length, 'the queue is empty');
  admin.send({ type: 'add', id: B, name: 'Hal' });
  await until(() => tv.state.current?.title === 'Two!' && tv.state.playing, 'a ready song added now starts too');

  // A long queue reaches add-ons whole: a helper that connects hears all of it, and a change at its end is a change.
  const already = admin.state.queue.length, long = '🍌'.repeat(75);
  for (let i = 0; i < 150; i++) admin.send({ type: 'add', id: 'zzzzzzzzzzz', title: long, artist: long, name: 'Nonna' });
  await until(() => admin.state.queue.length === already + 150, '150 songs added');
  const fresh = await client({ role: 'helper', key: KEY, busy: null });
  const toFresh = () => fresh.log.filter((m) => m.type === 'event' && m.name === 'queue_changed').map((m) => m.data);
  await until(() => toFresh().length, 'a new helper hears the queue');
  assert.ok(Buffer.byteLength(JSON.stringify(toFresh()[0])) > 64_000, 'more than a helper used to take in one message');
  assert.deepEqual(toFresh()[0], asTold(admin.state.queue), 'all of it');
  const end = toFresh()[0].at(-1).qid;
  admin.send({ type: 'remove', qid: end });
  await until(() => toFresh().length === 2, 'a change at its end is told');
  assert.deepEqual(toFresh()[1], toFresh()[0].filter((q) => q.qid !== end));
  fresh.ws.close();

  // A pack's song lists come after the helper's hello, in a message of their own. They name songs by title and
  // artist, so they match whatever this library holds, after the host's own lists, for admin and guests alike. They
  // follow the library, keep their ids as other packs come and go, and the host may only hide one from guests.
  const packed = await client({ role: 'helper', key: KEY, busy: null });
  // Language packs: words only, for anyone to read before joining, kept while the helper is away. Never English.
  const tongue = async (code = '') => { const r = await fetch(`${BASE}/api/languages${code}`); return r.ok ? r.json() : r.status; };
  packed.send({ type: 'language', code: 'it', name: 'Italiano', texts: { 'a.b': 'Ciao', 'a.c': 7, bad: 'x', 'a.d': 'x'.repeat(2001) } });
  for (const code of ['en', 'EN-xa', '../x', 7]) packed.send({ type: 'language', code, name: 'No', texts: { 'a.b': 'No' } });
  packed.send({ type: 'language', code: 'toString', name: '', texts: { 'a.b': 'x' } });
  await until(async () => Object.hasOwn(await tongue(), 'toString'), 'the languages');
  const spoken = await tongue();
  assert.deepEqual([Object.keys(spoken), spoken.it.name], [['it', 'toString'], 'Italiano']);
  assert.deepEqual([await tongue('/it'), await tongue('/valueOf'), await tongue('/fr')], [{ 'a.b': 'Ciao' }, 404, 404]);
  assert.equal((await fetch(`${BASE}/api/languages`, { method: 'PUT', body: '{}' })).status, 405);
  packed.send({ type: 'language', code: 'it', name: 'Italiano', texts: { 'a.b': 'Ciao' } });
  packed.send({ type: 'languages', codes: ['it'] });
  await until(async () => !Object.hasOwn(await tongue(), 'toString'), 'one pack gone');
  assert.deepEqual([await tongue(), await tongue('/toString')], [{ it: spoken.it }, 404], 'the same texts again change nothing');
  packed.send({ type: 'language', code: 'it', name: 'Italiano', beta: true, texts: { 'a.b': 'Ciao' } });
  await until(async () => (await tongue()).it.beta === true, 'only Beta changed');
  packed.send({ type: 'language', code: 'it', name: 'Italiano', texts: { 'a.b': 'Ciao' } });
  await until(async () => (await tongue()).it.beta === undefined, 'checked by a person');
  packed.send({ type: 'languages', codes: [] });
  await until(async () => !Object.keys(await tongue()).length, 'all gone');
  const fruit = { pack: 'fruit', name: 'Bananas', songs: [{ title: 'two', artist: 'y' }, { title: 'Three' }, { title: 'Ripe', artist: 'Q' }, { title: 'Two!', artist: 'Nobody' }] };
  const spare = { pack: 'other', name: 'Spare', songs: [{ title: 'Three', artist: 'Z' }] };
  const odd = [1, 2].map((n) => ({ pack: 'constructor', name: `Odd ${n}`, songs: [{ title: 'Three' }] })); // a name every object has
  packed.send({ type: 'packLists', lists: [fruit, spare, ...odd, { pack: 'Bad Name', name: 'x', songs: [{ title: 'Three' }] }] });
  const packList = (c, id) => c.state.lists?.find((l) => l.id === id);
  const pat = await client({ role: 'guest', gid: 'pat-pat-pat-pat-1', name: 'Pat', code: admin.state.session.code });
  await until(() => packList(admin, 'pack-fruit-0')?.songs.length === 3 && pat.state && packList(pat, 'pack-fruit-0'), 'the pack’s list is shown');
  assert.deepEqual([packList(admin, 'pack-fruit-0').songs, packList(admin, 'pack-other-0').songs, admin.state.lists.slice(-4).map((l) => l.id)],
    [[B, C, late3], [late3], ['pack-fruit-0', 'pack-other-0', 'pack-constructor-0', 'pack-constructor-1']], 'matched by title and artist, last, and only from a pack with a real name');
  packed.send({ type: 'done', id: 'rrrrrrrrrrr', title: 'Ripe', artist: 'Q', duration: 10, lyrics: 'aligned', stats: {} });
  await until(() => packList(admin, 'pack-fruit-0').songs.includes('rrrrrrrrrrr'), 'a new song that matches joins it');
  admin.send({ type: 'list', op: 'rename', id: 'pack-fruit-0', name: 'Mine now' });
  admin.send({ type: 'list', op: 'delete', id: 'pack-fruit-0' });
  admin.send({ type: 'list', op: 'hide', id: 'pack-fruit-0', hidden: true });
  await until(() => packList(admin, 'pack-fruit-0').hidden && !packList(pat, 'pack-fruit-0'), 'hidden from guests');
  assert.equal(packList(admin, 'pack-fruit-0').name, 'Bananas', 'but not renamed or deleted');
  admin.send({ type: 'list', op: 'hide', id: 'pack-fruit-0', hidden: false });
  await until(() => packList(pat, 'pack-fruit-0'), 'shown again');
  packed.send({ type: 'packLists', lists: [spare] });
  await until(() => !packList(admin, 'pack-fruit-0') && packList(admin, 'pack-other-0'), 'a pack switched off takes its lists, and the others keep their ids');
  packed.send({ type: 'packLists', lists: [] });
  await until(() => !admin.state.lists.some((l) => l.id.startsWith('pack-')), 'gone with its pack');
  packed.ws.close();
  pat.ws.close();

  // Duet line voices: guests and limited remote admins cannot edit; full admin updates only changed lines with matching etag.
  const seededLyrics = {
    lines: [
      { t: 1, e: 3, who: 0, words: [{ w: 'Hello', t: 1, e: 2 }, { w: 'world', t: 2, e: 3 }] },
      { t: 4, e: 6, words: [{ w: 'Sing', t: 4, e: 5 }, { w: 'along', t: 5, e: 6 }] },
    ],
  };
  assert.equal((await fetch(`${BASE}/api/files/${A}/lyrics.json`, { method: 'PUT', body: JSON.stringify(seededLyrics), headers: auth })).status, 204);
  const lyricsRes = await fetch(`${BASE}/api/files/${A}/lyrics.json`, { headers: auth });
  assert.equal(lyricsRes.status, 200);
  const lyricsEtag = lyricsRes.headers.get('ETag');
  assert.ok(lyricsEtag, 'lyrics.json returns an ETag');
  admin.send({ type: 'remote', password: PASS });
  admin.send({ type: 'remote', on: true });
  await until(() => admin.state.remote.on, 'remote admin on for duet check');
  const duetRemote = await client({ role: 'admin', key: PASS }, phone);
  const duetGuest = await client({ role: 'guest', gid: 'duet-guest-guest-1', name: 'G', code: admin.state.session.code });
  await until(() => duetRemote.state?.limited && duetGuest.state, 'remote admin and guest connected');
  duetGuest.send({ type: 'setLineVoices', id: A, etag: lyricsEtag, changes: [{ i: 0, who: 1 }] });
  duetRemote.send({ type: 'setLineVoices', id: A, etag: lyricsEtag, changes: [{ i: 0, who: 1 }] });
  await sleep(200);
  assert.deepEqual(await (await fetch(`${BASE}/api/files/${A}/lyrics.json`, { headers: auth })).json(), seededLyrics, 'guest and limited remote admin cannot change lyrics');
  const savedBefore = admin.log.filter((m) => m.type === 'lineVoicesSaved').length;
  admin.send({ type: 'setLineVoices', id: A, etag: '"wrong-etag"', changes: [{ i: 0, who: 1 }] });
  await until(() => admin.log.filter((m) => m.type === 'lineVoicesSaved').length > savedBefore, 'wrong etag refused');
  const refusedSave = admin.log.filter((m) => m.type === 'lineVoicesSaved').at(-1);
  assert.equal(refusedSave.ok, false);
  assert.ok(refusedSave.error, 'refusal includes a reason');
  admin.send({ type: 'setLineVoices', id: A, etag: lyricsEtag, changes: [{ i: 0, who: 1 }] });
  await until(() => admin.log.filter((m) => m.type === 'lineVoicesSaved').length > savedBefore + 1, 'full admin save confirmed');
  assert.equal(admin.log.filter((m) => m.type === 'lineVoicesSaved').at(-1).ok, true);
  // The TV and the player are told at once (#216), with every line's voice; guests aren't.
  await until(() => tv.log.some((m) => m.type === 'lineVoices' && m.id === A), 'the TV told at once');
  assert.deepEqual(tv.log.findLast((m) => m.type === 'lineVoices').who, seededLyrics.lines.map((l, i) => (i === 0 ? 1 : l.who ?? null)));
  assert.ok(!duetGuest.log.some((m) => m.type === 'lineVoices'), 'guests aren’t told');
  assert.ok(admin.log.some((m) => m.type === 'lineVoices' && m.id === A), 'admin’s TV preview, which connects as admin, is told too');
  const updatedLyrics = await (await fetch(`${BASE}/api/files/${A}/lyrics.json`, { headers: auth })).json();
  assert.equal(updatedLyrics.lines[0].who, 1, 'changed line updated');
  assert.equal('who' in updatedLyrics.lines[1], false, 'untouched line keeps no voice');
  assert.deepEqual(updatedLyrics.lines.map(({ t, e, words }) => ({ t, e, words })), seededLyrics.lines.map(({ t, e, words }) => ({ t, e, words })), 'words and timings preserved');
  duetGuest.ws.close();
  duetRemote.ws.close();
  admin.send({ type: 'remote', on: false });
  await until(() => !admin.state.remote.on, 'remote admin off');

  // When a song comes up, its effect is settled and never changes while it is up, so a page that loads it again hears
  // the same: a ready one plays, and one that isn't ready is dropped, the song playing as it is (admin says so).
  const fxHelper = await client({ ...helperHello, busy: null }); // the last helper has gone
  await until(() => admin.state.helper && admin.state.effects.length, 'a helper with an effect');
  const effectAsks = () => fxHelper.log.filter((m) => m.type === 'fx');
  for (const name of ['Pia', 'Quin']) admin.send({ type: 'add', id: B, name });
  await until(() => ['Pia', 'Quin'].every((n) => admin.state.queue.some((q) => q.singer === n)), 'two more songs');
  const [pia, quin] = ['Pia', 'Quin'].map((n) => admin.state.queue.find((q) => q.singer === n).qid), asksBefore = effectAsks().length;
  admin.send({ type: 'fx', qid: pia, addon: 'quiz', choice: '+1' });
  await until(() => effectAsks().length === asksBefore + 1, 'rendered');
  const piaFx = effectAsks().at(-1);
  fxHelper.send({ type: 'fxDone', qid: pia, addon: 'quiz', choice: '+1', key: piaFx.key, ok: true });
  await until(() => admin.state.queue.find((q) => q.qid === pia).fx.state === 'ready', 'ready before it comes up');
  admin.send({ type: 'fx', qid: quin, addon: 'quiz', choice: '-1' });
  admin.send({ type: 'move', qid: pia, to: 0 });
  await until(() => admin.state.queue[0].qid === pia && effectAsks().length === asksBefore + 2, 'up next, and the other one being rendered');
  admin.send({ type: 'next', from: admin.state.current?.qid ?? null });
  await until(() => admin.state.current?.qid === pia, 'it comes up');
  assert.deepEqual(admin.state.current.fx, { addon: 'quiz', choice: '+1', state: 'ready', key: piaFx.key }, 'with its effect');
  // Its audio replaced meanwhile, its render stays until it ends, so a TV that loads it again still can.
  const piaAt = `${BASE}/api/fx/${B}/${piaFx.key}/backing.m4a`;
  assert.equal((await fetch(piaAt, { method: 'PUT', body: 'higher', headers: auth })).status, 204);
  fxHelper.send({ type: 'done', id: B, title: 'Two!', artist: 'Y', duration: 10, lyrics: 'aligned', stats: {} });
  await until(() => effectAsks().length === asksBefore + 3, 'the song waiting is rendered again');
  await sleep(300);
  assert.deepEqual([admin.state.current.fx.key, (await fetch(piaAt, { headers: auth })).status], [piaFx.key, 200], 'the song up keeps its render');
  admin.send({ type: 'fx', qid: pia, addon: 'quiz', choice: '-1' }); // not on the song up now
  admin.send({ type: 'move', qid: quin, to: 0 });
  await until(() => admin.state.queue[0].qid === quin, 'next up');
  assert.equal(admin.state.current.fx.choice, '+1', 'which stays as it was');
  admin.send({ type: 'next', from: pia });
  await until(() => admin.state.current?.qid === quin, 'the next comes up before its render is ready');
  fxHelper.send({ type: 'fxDone', qid: quin, addon: 'quiz', choice: '-1', key: effectAsks().at(-1).key, ok: true }); // too late
  await sleep(200);
  assert.deepEqual([admin.state.current.fx, admin.state.current.missed], [undefined, { addon: 'quiz', choice: '-1', failed: false }], 'so it plays as it is');
  await until(async () => (await fetch(piaAt, { headers: auth })).status === 404, 'the render of the old audio goes once its song has ended');
  // So does one whose song a new party takes off.
  fxHelper.send({ type: 'fxDone', qid: quin, addon: 'quiz', choice: '-1', key: effectAsks().at(-1).key, ok: true });
  admin.send({ type: 'add', id: B, name: 'Rae' });
  await until(() => admin.state.queue.some((q) => q.singer === 'Rae'), 'one more song');
  const rae = admin.state.queue.find((q) => q.singer === 'Rae').qid, raeAsks = effectAsks().length;
  admin.send({ type: 'fx', qid: rae, addon: 'quiz', choice: 'a' });
  await until(() => effectAsks().length > raeAsks && effectAsks().at(-1).qid === rae, 'rendered');
  const raeFx = effectAsks().at(-1), raeAt = `${BASE}/api/fx/${B}/${raeFx.key}/backing.m4a`;
  assert.equal((await fetch(raeAt, { method: 'PUT', body: 'higher', headers: auth })).status, 204);
  fxHelper.send({ type: 'fxDone', qid: rae, addon: 'quiz', choice: 'a', key: raeFx.key, ok: true });
  await until(() => admin.state.queue.find((q) => q.qid === rae)?.fx?.state === 'ready', 'ready');
  admin.send({ type: 'move', qid: rae, to: 0 });
  await until(() => admin.state.queue[0].qid === rae, 'up next');
  admin.send({ type: 'next', from: quin });
  await until(() => admin.state.current?.qid === rae && admin.state.current.fx?.key === raeFx.key, 'it comes up with its effect');
  fxHelper.send({ type: 'done', id: B, title: 'Two!', artist: 'Y', duration: 10, lyrics: 'aligned', stats: {} });
  await sleep(300);
  assert.equal((await fetch(raeAt, { headers: auth })).status, 200, 'kept while it is up');
  admin.send({ type: 'newSession', code: 'FXPARTY' });
  await until(() => admin.state.session.code === 'FXPARTY' && !admin.state.current, 'a new party');
  await until(async () => (await fetch(raeAt, { headers: auth })).status === 404, 'and the render of the old audio goes');
  admin.send({ type: 'add', id: B, name: 'Ann' }); // the checks below expect a song up, as before the new party
  await until(() => admin.state.queue.length, 'queued in the new party');
  admin.send({ type: 'next', from: null });
  await until(() => admin.state.current, 'and up');
  fxHelper.ws.close();
  await until(() => !admin.state.helper, 'that helper gone');

  // A newer TV page takes over from the old one.
  const tv2 = await client({ role: 'tv', key: KEY });
  await until(() => tv.closed === 4000 && tv2.state, 'old TV replaced');
  await until(() => admin.state.player?.phase === 'locked', 'the new TV needs a click');
  tv2.ws.close();
  await until(() => admin.state.player === null, 'TV shown as closed');

  // A song playing at 30 s comes back paused at 30 s on a new take via pause-on-launch, and an ordinary state message doesn't pause a playing song.
  if (!admin.state.current) {
    admin.send({ type: 'add', id: B, name: 'Ann' });
    await until(() => admin.state.current, 'song ready for resume check');
  }
  admin.send({ type: 'play', qid: admin.state.current.qid, on: true });
  await until(() => admin.state.playing, 'song playing before restart');
  const savedQid = admin.state.current.qid;
  const savedTake = admin.state.take;
  const tv3 = await client({ role: 'tv', key: KEY });
  await until(() => tv3.state, 'tv3 connected');
  const clockHelper = await client({ role: 'helper', key: KEY, busy: null }); // hears the voice mix's clock
  tv3.send({ type: 'player', phase: 'playing', take: savedTake, pos: 30, at: Date.now(), dur: 180 });
  await until(() => admin.state.player?.pos >= 30, 'playing at 30 s');
  tv3.send({ type: 'pos', take: savedTake, pos: 30, at: Date.now() });
  await until(() => clockHelper.log.some((m) => m.type === 'clock' && m.playing), 'the helper follows tv3');
  tv3.ws.close();
  await until(() => admin.state.player === null, 'tv3 closed and flushed 30 s');
  // The TV playing the sound went away: the clock stops where it had got to, rather than running on for ever.
  await until(() => clockHelper.log.findLast((m) => m.type === 'clock')?.playing === false, 'its clock stops');
  const stopped = clockHelper.log.findLast((m) => m.type === 'clock');
  assert.ok(stopped.playing === false && stopped.pos >= 30 && stopped.pos < 32, JSON.stringify(stopped));
  clockHelper.ws.close();
  // A phone sends a request again after a reconnect until it hears back. Its request id means it is added once, also
  // when the resend comes after a restart (#179). Requests without an id are taken as before (above).
  const kims = (st) => [...st.queue, ...st.pending].filter((q) => q.singer === 'Kim').length;
  const kim = await client({ role: 'guest', gid: 'kim-kim-kim-kim-1', name: 'Kim', code: admin.state.session.code });
  await until(() => kim.state, 'Kim joined');
  kim.send({ type: 'add', id: B, title: 'Two', artist: 'X', rid: 'kim-req-1' });
  kim.send({ type: 'add', id: B, title: 'Two', artist: 'X', rid: 'kim-req-1' });
  await until(() => kim.log.filter((m) => m.type === 'added').length === 2 && kims(admin.state), 'both answered');
  await sleep(300);
  assert.equal(kims(admin.state), 1, 'a resent request is added once');
  kim.ws.close();
  admin.ws.close();
  const oldStopped = new Promise((r) => dev.once('exit', r));
  if (process.platform === 'win32') execFileSync('taskkill', ['/PID', String(dev.pid), '/T', '/F'], { stdio: 'ignore' });
  else dev.kill();
  await oldStopped;
  // Seed the saved catalogue before reopening it. Equal artist/title pairs must survive page boundaries.
  execFileSync(process.execPath, [WRANGLER, 'd1', 'execute', 'opensing', '--local', '--persist-to', STATE,
    '--command', `WITH RECURSIVE sequence(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM sequence WHERE n < 3251)
      INSERT INTO songs (id, title, artist, duration, lyrics, stats)
      SELECT printf('%011d', n), CASE WHEN n = 3251 THEN 'Tail recording' ELSE 'Repeated title' END,
        'ZZZ test artist', 10, 'cdg', '{}' FROM sequence`], { env: { ...process.env, CI: '1' } });
  let newExited = false;
  dev = spawn(
    process.execPath,
    [WRANGLER, 'dev', '--ip', '127.0.0.1', '--port', String(PORT), '--inspector-port', '9239', '--persist-to', STATE, '--var', 'BREAK_SECONDS:2'],
    { stdio: 'ignore' },
  );
  dev.once('exit', (code) => { newExited = code ?? 1; });
  for (let i = 0; ; i++) {
    if (newExited !== false) assert.fail(`restarted server exited early (${newExited})`);
    try {
      if ((await fetch(`${BASE}/api/songs`, { headers: auth })).ok) break;
    } catch {
      // still starting
    }
    if (i > 200) assert.fail('restarted server did not answer');
    await sleep(100);
  }
  const paused = await fetch(`${BASE}/api/pause-on-launch`, { method: 'POST', headers: auth });
  assert.equal(paused.status, 200, 'pause-on-launch succeeds');
  // A song already paused also gets a new take on launch.
  const pausedAgain = await fetch(`${BASE}/api/pause-on-launch`, { method: 'POST', headers: auth });
  assert.equal(pausedAgain.status, 200, 'pause-on-launch on paused song succeeds');
  const admin2 = await client({ role: 'admin', key: KEY });
  await until(() => admin2.state, 'admin reconnected after restart');
  const kim2 = await client({ role: 'guest', gid: 'kim-kim-kim-kim-1', name: 'Kim', code: admin2.state.session.code });
  await until(() => kim2.state, 'Kim back after the restart');
  kim2.send({ type: 'add', id: B, title: 'Two', artist: 'X', rid: 'kim-req-1' });
  await until(() => kim2.log.some((m) => m.type === 'added'), 'the resend after the restart is answered');
  await sleep(300);
  assert.equal(kims(admin2.state), 1, 'and not added again');
  assert.equal(admin2.state.phones, 1, 'Kim’s phone is connected');
  kim2.ws.close();
  await until(() => admin2.state.phones === 0, 'admin sees Kim’s phone leave (#185)');
  assert.equal(admin2.state.current?.qid, savedQid, 'same song after restart');
  assert.equal(admin2.state.playing, false, 'playing song comes back paused after pause-on-launch');
  assert.equal(admin2.state.take, savedTake + 2, 'pause-on-launch bumps take for both playing and paused songs');
  assert.ok(admin2.state.resumePos >= 30 && admin2.state.resumePos < 32, 'comes back at 30 s without wall-clock drift');
  admin2.send({ type: 'play', qid: admin2.state.current.qid, on: true });
  await until(() => admin2.state.playing, 'song playing after resume');
  const tv4 = await client({ role: 'tv', key: KEY });
  await until(() => tv4.state, 'tv4 connected');
  tv4.send({ type: 'player', phase: 'playing', take: admin2.state.take, pos: 36, dur: 180 });
  await until(() => admin2.state.player?.pos >= 36, 'played past 35 s');
  admin2.send({ type: 'play', qid: admin2.state.current.qid, on: false });
  await until(() => !admin2.state.playing && admin2.state.resumePos >= 35, 'pausing after 35 s saves the new position');
  admin2.send({ type: 'play', qid: admin2.state.current.qid, on: true });
  await until(() => admin2.state.playing, 'resumed from after 35 s');
  tv4.ws.close();
  const h2 = await client({ role: 'helper', key: KEY });
  await until(() => admin2.state.helper, 'helper connected');
  admin2.send({ type: 'set', gap: 45 });
  await until(() => admin2.state.set.gap === 45, 'ordinary state message processed');
  assert.equal(admin2.state.playing, true, 'an ordinary state message does not pause a playing song');

  const seedIds = Array.from({ length: 3251 }, (_, i) => String(i + 1).padStart(11, '0'));
  for (const [headers, full] of [[auth, true], [{ 'X-Session-Code': admin2.state.session.code }, false]]) {
    const response = await fetch(`${BASE}/api/songs?full=1`, { headers });
    assert.equal(response.status, 200);
    const seeded = (await response.json()).filter((song) => song.artist === 'ZZZ test artist');
    assert.equal(seeded.length, seedIds.length, 'the complete saved catalogue is returned');
    assert.deepEqual(seeded.map((song) => song.id), seedIds, 'equal titles keep their order without gaps or duplicates');
    assert.ok(seeded.every((song) => ('stats' in song) === full && ('made_at' in song) === full),
      'only the host receives preparation metadata');
  }
  h2.send({ type: 'packLists', lists: [
    { pack: 'large', name: 'Large catalogue', songs: [{ title: 'Tail recording', artist: 'ZZZ test artist' }] },
  ] });
  await until(() => admin2.state.lists.some((list) => list.id === 'pack-large-0'), 'the large catalogue pack is shown');
  assert.deepEqual(admin2.state.lists.find((list) => list.id === 'pack-large-0').songs, [seedIds.at(-1)],
    'pack matching reaches songs beyond the old cutoff');
  // An add-on's page, and what it was last told. A party that begins while no helper is there: the next one is told,
  // and what it sends again from the party before is not taken.
  const comes = async (told) => {
    const h = await client({ role: 'helper', key: KEY });
    h.send({ type: 'page', id: 'p', where: 'host', v: 'a'.repeat(12), html: 'hi', internet: false });
    h.send({ type: 'pages', pages: [{ id: 'p', where: 'host', v: 'a'.repeat(12), title: 'P', from: 'P' }] });
    h.send({ type: 'pageData', addon: 'p', where: 'host', again: true, data: told });
    await until(() => admin2.state.pages?.length === 1, 'the page is on');
    await new Promise((r) => setTimeout(r, 200));
    return h;
  };
  const toPages = () => admin2.log.filter((m) => m.type === 'pageData').map((m) => m.data);
  h2.ws.close();
  await until(() => !admin2.state.helper, 'helper gone');
  const h3 = await comes('first');
  assert.deepEqual(toPages(), ['first'], 'what it was told before the helper came');
  h3.ws.close();
  await until(() => !admin2.state.helper, 'helper gone again');
  assert.equal(admin2.state.pages, undefined, 'without a helper there is no word on pages');
  admin2.send({ type: 'newSession', code: 'WHILEAWAY' });
  await until(() => admin2.state.session.code === 'WHILEAWAY', 'a new party');
  admin2.send({ type: 'add', id: B, title: 'Two', artist: 'X', name: 'Ann' });
  await until(() => admin2.state.current || admin2.state.queue.length, 'a song in it');
  if (!admin2.state.current) admin2.send({ type: 'next' });
  await until(() => admin2.state.current, 'and up');
  admin2.send({ type: 'play', qid: admin2.state.current.qid, on: true });
  await until(() => admin2.state.playing, 'and playing');
  const h4 = await comes('old scores');
  assert.deepEqual(h4.log.filter((m) => m.type === 'event' && ['party_started', 'song_started'].includes(m.name)).map((m) => m.name), ['party_started', 'song_started'], 'a helper that missed it is told a new party began, before the song in it');
  assert.deepEqual(toPages(), ['first'], 'and nothing of the last party comes back');
  h4.ws.close();
  const h5 = await comes('now');
  assert.equal(h5.log.some((m) => m.type === 'event' && m.name === 'party_started'), false, 'told once');
  assert.deepEqual(toPages(), ['first', 'now']);
  // One that doesn't come back takes what its add-ons bring off admin, after 20 s and with nobody touching anything.
  h5.ws.close();
  await until(() => !admin2.state.helper, 'gone for good');
  assert.ok(admin2.state.machine, 'at first its cards stay');
  const afterDisconnect = admin2.log.length;
  await sleep(15_000);
  assert.ok(admin2.state.machine);
  await until(() => !admin2.state.machine, 'then they go');
  assert.deepEqual(admin2.log.slice(afterDisconnect).filter((m) => m.type === 'state').map((m) => !!m.machine),
    [false], 'earlier disconnects leave no timers broadcasting stale cards');
  admin2.ws.close();

  console.log('All party checks passed');
} catch (e) {
  failed = true;
  console.error(e);
} finally {
  // Stop Wrangler and the Worker process it started.
  if (process.platform === 'win32') execFileSync('taskkill', ['/PID', String(dev.pid), '/T', '/F'], { stdio: 'ignore' });
  else dev.kill();
  await sleep(500);
  rmSync(STATE, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 });
}
process.exit(failed ? 1 : 0);
