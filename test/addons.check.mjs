// Checks the app's side of add-ons (app/addons.mjs) without the app: loading one from a folder, switching it off and
// on, one of its card's buttons run by the helper's Python, and forgetting it.  node test/addons.check.mjs
// With OPENSING_TEST_MARKET=owner/repo it also adds that marketplace and installs and removes its first add-on.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { python } from '../runtime-paths.mjs';
import { addons, isAdminFrame, needsNewer, PERMISSIONS, uses } from '../app/addons.mjs';
import { inEnglish } from '../app/words.mjs';

const root = path.join(import.meta.dirname, '..'), data = mkdtempSync(path.join(os.tmpdir(), 'opensing-addons-'));
const handlers = {}, asked = [];
const runPython = (args, input) => new Promise((done) => {
  const p = spawn(python, args, { cwd: root, env: { ...process.env, OPENSING_DATA: data, PYTHONIOENCODING: 'utf-8' } });
  let out = '';
  for (const s of [p.stdout, p.stderr]) s.on('data', (d) => { out += d; });
  p.on('exit', (code) => done({ ok: code === 0, text: out.trim().split('\n').filter(Boolean).at(-1) ?? '' }));
  p.stdin.end(input ?? '');
});
const example = path.join(root, 'examples/addons/hello');
let folder = example, said = '', also, agree = true;
addons({ data, root, ipcMain: { handle: (name, fn) => { handlers[name] = fn; } }, mine: (e) => e === 'app', runPython, note: () => {},
  confirm: async (title, words, yes, no, lead, original) => { asked.push(inEnglish(title)); said = words; also = original; return agree; }, chooseFolder: async () => folder });
const ask = async (name, ...args) => {
  const r = await handlers[name]('app', ...args);
  return r?.text ? { ...r, text: inEnglish(r.text) } : r;
};
const state = () => JSON.parse(readFileSync(path.join(data, 'helper/addons.json'), 'utf8'));

try {
  // The folder dialog answers admin only, on the address the app loaded it from.
  const at = 'http://127.0.0.1:8787';
  for (const [url, origin, want] of [[`${at}/admin#key=x`, at, true], [`${at}/admin`, at, true], [`${at}/tv`, at, false], [`${at}/`, at, false],
    ['http://127.0.0.1:9999/admin', at, false], ['http://localhost:8787/admin', at, false], ['https://example.com/admin', at, false],
    ['not a url', at, false], [undefined, at, false], [`${at}/admin`, '', false],
    ['http://127.0.0.1/admin', new URL('http://127.0.0.1:80/admin#key=x').origin, true], ['http://127.0.0.1:8787/admin', 'http://127.0.0.1', false]]) assert.equal(isAdminFrame(url, origin), want, `${url} on ${origin}`);
  // The helper's side (helper/addons.py --check), with OpenSing's own add-ons that it tries.
  const own = await runPython(['helper/addons.py', '--check', '--quick']); // --quick: without timing effects, which can fail on a busy computer
  assert.ok(own.ok, `helper/addons.py --check: ${own.text}`);
  assert.deepEqual(await handlers['addons-list']('a stranger'), null, 'only the app’s own window may ask');
  assert.deepEqual(await ask('addons-list'), { here: [], markets: [] });
  folder = root;
  assert.match((await ask('addons-folder')).text, /isn’t an add-on/, 'a folder without addon.json is refused');
  folder = example;
  assert.deepEqual(await ask('addons-folder'), { ok: true });
  const [hello] = (await ask('addons-list')).here;
  assert.deepEqual([hello.name, hello.title, hello.version, hello.folder, hello.off], ['hello', 'Hello', '1.0.0', example, false]);
  assert.deepEqual(await ask('addons-run', 'hello', 'save', { greeting: 'Ciao' }), { ok: true, text: 'Saved.' }, 'a card’s button, run by the helper');
  assert.equal(JSON.parse(readFileSync(path.join(data, 'helper/addon-settings/hello.json'), 'utf8')).greeting, 'Ciao');
  assert.deepEqual(await ask('addons-run', 'hello', 'save', { greeting: '' }), { ok: false, text: 'Type a greeting first.' }, 'its own words when it refuses');
  assert.equal((await ask('addons-run', 'hello', '--help', {})).ok, false, 'an action is a plain word');
  await ask('addons-switch', 'hello', false);
  assert.equal((await ask('addons-list')).here[0].off, true);
  assert.equal((await ask('addons-run', 'hello', 'save', { greeting: 'x' })).ok, false, 'switched off, it does nothing');
  await ask('addons-switch', 'hello', true);
  await ask('addons-remove', 'hello');
  assert.deepEqual(state().local, []);
  assert.ok(existsSync(path.join(example, 'addon.py')), 'forgetting a folder never deletes it');
  for (const bad of ['not a marketplace', 'http://example.com/addons.json', 'https://example.com/nothing-here.json']) {
    assert.equal((await ask('addons-market-add', bad)).ok, false, `${bad} is refused`);
  }
  assert.deepEqual(state().sources, []);

  // A pack: addon.json alone. It loads from a folder with no addon.py, and installs from a marketplace without the
  // warning about code, its fingerprint still checked. One made for a newer OpenSing says so. (A marketplace served here.)
  const packJson = JSON.stringify({ name: 'fruit', title: 'Fruit', version: '1.0.0', api: 1, pack: true, presets: { Ripe: { rev: 30 } } });
  folder = mkdtempSync(path.join(os.tmpdir(), 'opensing-pack-'));
  writeFileSync(path.join(folder, 'addon.json'), packJson);
  assert.deepEqual(await ask('addons-folder'), { ok: true }, 'a pack needs no addon.py');
  await ask('addons-remove', 'fruit');
  rmSync(folder, { recursive: true });
  // Served here: marketplace A with two packs, a "pack" with code in it, an add-on with code named like something every
  // object has, and one that turns from a pack into code; marketplace B with that code add-on too.
  const A = 'https://market.example/addons.json', B = 'https://other.example/addons.json', sha = (t) => createHash('sha256').update(t).digest('hex');
  const later = JSON.stringify({ name: 'later', version: '1.0.0', api: 1, pack: true, opensing: '99.0.0' });
  const code = (name) => ({ 'addon.json': JSON.stringify({ name, version: '1.0.0', api: 1 }), 'addon.py': 'def setup(o):\n    pass\n', 'i18n/it.json': '{}' });
  const flipPack = { 'addon.json': JSON.stringify({ name: 'flip', version: '1.0.0', api: 1, pack: true }) };
  let served = packJson, flipped = false, wants; // wants: the "permissions" of the add-on called asker, as served now
  const asker = () => ({ 'addon.json': JSON.stringify({ name: 'asker', version: '1.0.0', api: 1, ...(wants && { permissions: wants }) }), 'addon.py': 'def setup(o):\n    pass\n' });
  const offer = (name, files, pack) => ({ name, version: '1.0.0', path: name, ...(pack && { pack: true }), files: Object.fromEntries(Object.entries(files).map(([f, t]) => [f, sha(t)])) });
  const realFetch = globalThis.fetch;
  globalThis.fetch = async (url) => {
    const flip = flipped ? code('flip') : flipPack;
    const files = {
      [A]: JSON.stringify({ name: 'A', addons: [{ ...offer('fruit', { 'addon.json': packJson }, true), category: 'core' }, { ...offer('later', { 'addon.json': later }, true), category: ' Examples ' },
        offer('sneaky', { 'addon.json': packJson, 'addon.py': 'x' }, true), { ...offer('constructor', code('constructor')), category: 'bananas' }, { ...offer('flip', flip, !flipped), category: ['core'] }, ...(wants ? [{ ...offer('asker', asker()), permissions: wants }] : [])] }),
      [B]: JSON.stringify({ name: 'B', addons: [offer('constructor', code('constructor'))] }),
      ...Object.fromEntries(Object.entries(asker()).map(([f, t]) => [`https://market.example/asker/${f}`, t])),
      'https://market.example/fruit/addon.json': served, 'https://market.example/later/addon.json': later,
      ...Object.fromEntries(Object.entries(code('constructor')).flatMap(([f, t]) => [[`https://market.example/constructor/${f}`, t], [`https://other.example/constructor/${f}`, t]])),
      ...Object.fromEntries(Object.entries(flip).map(([f, t]) => [`https://market.example/flip/${f}`, t])) };
    return url in files ? new Response(files[url]) : new Response('', { status: 404 });
  };
  try {
    assert.deepEqual(await ask('addons-market-add', A, true), { ok: true });
    assert.equal((await ask('addons-market-add', A)).text, 'You already have that marketplace.');
    assert.deepEqual((await ask('addons-list')).markets[0].addons.map((a) => a.name), ['fruit', 'later', 'constructor', 'flip'], 'a pack with code in it isn’t offered');
    assert.deepEqual((await ask('addons-list')).markets[0].addons.map((a) => a.category), ['core', 'examples', 'other', 'other'], 'a category is known, cleaned, or Other');
    served = packJson.replace('Ripe', 'Rotten');
    assert.match((await ask('addons-install', A, 'fruit')).text, /didn’t match/, 'a pack’s fingerprint is still checked');
    served = packJson;
    assert.deepEqual(await ask('addons-install', A, 'fruit'), { ok: true });
    assert.deepEqual([asked, state().installed.fruit], [[], { version: '1.0.0', source: A, pack: true }], 'no warning about code for a pack');
    assert.equal((await ask('addons-install', A, 'later')).text, 'It needs OpenSing 99.0.0 or newer. Update OpenSing to use it.', 'one for a newer OpenSing says so');
    // The warning about code: for a first install, even one named "constructor"; not for its update from the same
    // marketplace; again when another marketplace offers it; and for a pack that has become code since it was listed.
    assert.deepEqual(await ask('addons-install', A, 'constructor'), { ok: true });
    assert.deepEqual(await ask('addons-install', A, 'constructor'), { ok: true });
    assert.equal(asked.length, 1, 'asked once: a first install, and not its update');
    assert.equal(readFileSync(path.join(data, 'helper/addons/constructor/i18n/it.json'), 'utf8'), '{}', 'its own words come with it');
    assert.deepEqual(await ask('addons-market-add', B, true), { ok: true });
    assert.deepEqual((await ask('addons-list')).markets.find((m) => m.source === B).addons.map((a) => a.category), ['other'], 'a list without categories: everything under Other');
    const official = JSON.parse(readFileSync(path.join(root, 'addons.json'), 'utf8')).addons;
    assert.deepEqual(official.filter((a) => !['core', 'languages', 'examples'].includes(a.category)).map((a) => a.name), [], 'the official list has a category for each');
    assert.deepEqual(await ask('addons-install', B, 'constructor'), { ok: true });
    assert.equal(asked.length, 2, 'asked again for code from another marketplace');
    flipped = true; // the Add-ons tab still lists it as a pack
    assert.deepEqual(await ask('addons-install', A, 'flip'), { ok: true });
    assert.deepEqual([asked.length, state().installed.flip], [3, { version: '1.0.0', source: A }], 'asked: it is code now');
    // Permissions (#166): the question says what it uses, and No installs nothing. An update is asked about again only
    // when it wants more, and one asking for something unknown isn't installed.
    assert.deepEqual(said, [{ uses: { listed: null, installs: [] } }, { code: 'addons.warning' }], 'one without the field');
    asked.length = 0; wants = ['internet'];
    agree = false;
    assert.equal((await ask('addons-install', A, 'asker')).ok, false);
    assert.ok(!existsSync(path.join(data, 'helper/addons/asker')) && !state().installed.asker, 'No: nothing is installed');
    agree = true;
    assert.deepEqual(await ask('addons-install', A, 'asker'), { ok: true });
    const internet = { listed: ['internet'], installs: [] };
    assert.deepEqual([said, also], [[{ uses: internet }, { code: 'addons.warning.listed' }], false]);
    assert.deepEqual((await ask('addons-list')).here.find((a) => a.name === 'asker').uses, internet);
    assert.deepEqual((await ask('addons-list')).markets[0].addons.find((a) => a.name === 'asker').uses, internet);
    await ask('addons-install', A, 'asker');
    assert.equal(asked.length, 2, 'the same permissions: the update isn’t asked about');
    wants = ['internet', 'songs'];
    agree = false;
    assert.equal((await ask('addons-install', A, 'asker')).ok, false);
    assert.deepEqual([asked.at(-1), (await ask('addons-list')).here.find((a) => a.name === 'asker').uses], ['This update asks for more. Install it?', internet], 'No to an update keeps the one here');
    agree = true; wants = ['bananas'];
    assert.match((await ask('addons-install', A, 'asker')).text, /a permission this OpenSing doesn’t know/);
    wants = undefined;
    assert.deepEqual(uses({ permissions: ['party', 'internet'], libraries: ['xxhash==3.6.0'], needs: 'modal==1' }, 31542), { listed: ['internet', 'party'], installs: ['xxhash 3.6.0', 'modal 1'], bytes: 31542 });
    assert.equal(uses({ pack: true }), null);
    const theirs = await runPython(['-c', 'import sys, json; sys.path.insert(0, "helper"); import addons; print(json.dumps(list(addons.PERMISSIONS)))']);
    assert.deepEqual(JSON.parse(theirs.text), PERMISSIONS, 'the helper has the same permissions');
    // With someone else's language pack here, the question is in English too.
    mkdirSync(path.join(data, 'helper/addons/fruit'), { recursive: true });
    writeFileSync(path.join(data, 'helper/addons/fruit/addon.json'), JSON.stringify({ name: 'fruit', pack: true, language: { code: 'it' } }));
    wants = ['internet', 'songs'];
    await ask('addons-install', A, 'asker');
    assert.equal(also, true);
    wants = undefined;
    for (const name of ['asker', 'fruit', 'constructor', 'flip']) await ask('addons-remove', name);
    for (const m of [A, B]) await ask('addons-market-remove', m);
    asked.length = 0;
    // OpenSing's own marketplace (A stands in for it), removed: the list says which it is, so the tab can offer it
    // back, and adding it back doesn't ask with the warning written for other people's (#196).
    const mineHandlers = {}, mineData = mkdtempSync(path.join(os.tmpdir(), 'opensing-official-'));
    try {
      addons({ data: mineData, root, ipcMain: { handle: (name, fn) => { mineHandlers[name] = fn; } }, mine: (e) => e === 'app', runPython, note: () => {},
        official: A, confirm: async (title) => { asked.push(title); return true; }, chooseFolder: async () => null });
      const mineAsk = (name, ...args) => mineHandlers[name]('app', ...args);
      await mineAsk('addons-market-remove', A);
      assert.deepEqual([(await mineAsk('addons-list')).markets, (await mineAsk('addons-list')).official], [[], A], 'removed, and the list says which is OpenSing’s own');
      assert.deepEqual(await mineAsk('addons-market-add', A), { ok: true });
      assert.deepEqual([asked, (await mineAsk('addons-list')).markets.map((m) => m.source)], [[], [A]], 'added back without the warning');
      assert.deepEqual(await mineAsk('addons-market-add', B), { ok: true });
      assert.equal(asked.length, 1, 'someone else’s still asks');
      asked.length = 0;
    } finally { rmSync(mineData, { recursive: true, force: true }); }
  } finally { globalThis.fetch = realFetch; }
  // The "opensing" field: the same cases as the helper's (helper/addons.py --check).
  const versions = JSON.parse(readFileSync(path.join(root, 'test/opensing-versions.json'), 'utf8'));
  for (const [v, want] of versions.cases) {
    const said = inEnglish(needsNewer({ opensing: v }, versions.version));
    assert.equal(said, { '': '', newer: `It needs OpenSing ${v} or newer. Update OpenSing to use it.`, bad: 'Its "opensing" must be a version like 0.2.6.' }[want], String(v));
  }
  assert.equal(needsNewer({}, versions.version), '');

  const market = process.env.OPENSING_TEST_MARKET;
  if (market) {
    assert.deepEqual(await ask('addons-market-add', market), { ok: true });
    const offered = (await ask('addons-list')).markets[0].addons;
    const pick = offered.find((a) => a.name === process.env.OPENSING_TEST_ADDON) ?? offered[0];
    assert.equal((await ask('addons-install', 'someone/else', pick.name)).ok, false, 'only from a marketplace the host added');
    assert.deepEqual(await ask('addons-install', market, pick.name), { ok: true });
    assert.deepEqual(asked.length, pick.pack ? 1 : 2, 'it asked before adding the marketplace and before installing code');
    assert.ok(existsSync(path.join(data, 'helper/addons', pick.name, pick.pack ? 'addon.json' : 'addon.py')));
    assert.deepEqual(state().installed[pick.name], { version: pick.version, source: market, ...(pick.pack && { pack: true }) });
    assert.equal((await ask('addons-run', pick.name, 'no-such-button', {})).text, 'That add-on can’t do that'.replace('’', "'"), 'the helper loads it');
    await ask('addons-remove', pick.name);
    assert.ok(!existsSync(path.join(data, 'helper/addons', pick.name)) && !state().installed[pick.name]);
    console.log(`installed and removed ${pick.name} ${pick.version} from ${offered.length} offered`);
  }
  // The door for add-ons' ways in: whoever comes through it is from outside, whatever they claim and wherever the
  // connection was made from (here, this very computer).
  const http = await import('node:http');
  const { relay } = await import('../relay.mjs');
  const inner = http.createServer((req, res) => res.end(req.headers['cf-connecting-ip'])).listen(0, '127.0.0.1');
  await new Promise((ok) => inner.once('listening', ok));
  const [door, usual] = await Promise.all([relay({ host: '127.0.0.1', port: 0, inner: inner.address().port, as: 'outside' }), relay({ host: '127.0.0.1', port: 0, inner: inner.address().port })]);
  const seen = (server) => fetch(`http://127.0.0.1:${server.address().port}/`, { headers: { 'CF-Connecting-IP': '127.0.0.1' } }).then((r) => r.text());
  assert.deepEqual([await seen(door), await seen(usual)], ['outside', '127.0.0.1'], 'through the door, never this computer');
  const named = await fetch(`http://127.0.0.1:${door.address().port}/`, { headers: { 'X-OpenSing-Guest': '203.0.113.9 <b>' } }).then((r) => r.text());
  assert.equal(named, 'outside:203.0.113.9b', 'and the add-on may say which guest, to tell them apart');
  const got = (server, page) => fetch(`http://127.0.0.1:${server.address().port}${page}`).then((r) => r.status);
  assert.deepEqual([await got(door, '/admin'), await got(door, '/tv?preview'), await got(door, '/cast.html'), await got(door, '/'), await got(usual, '/admin')], [404, 404, 404, 200, 200], 'the host’s pages aren’t served through the door');
  for (const s of [door, usual, inner]) { s.closeAllConnections(); s.close(); }
  console.log('All add-on checks passed');
} finally {
  rmSync(data, { recursive: true, force: true });
}
