// OpenSing's own marketplace, as a new install meets it: the list read from GitHub, every add-on downloaded with its
// fingerprints checked, what each asks pip for really installed (into a Python of its own, made for this check and
// thrown away), and each one loaded by the helper's own tool.  npm run market
// It needs the internet, and tests what is PUBLISHED: push first. Another marketplace: OPENSING_MARKET=owner/repo.
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdtempSync, readFileSync, readdirSync, rmSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { python } from '../runtime-paths.mjs';
import { addons } from '../app/addons.mjs';

const SOURCE = process.env.OPENSING_MARKET || 'a-streetcoder/OpenSing', win = process.platform === 'win32';
const root = path.join(import.meta.dirname, '..'), data = mkdtempSync(path.join(os.tmpdir(), 'opensing-market-'));
const own = path.join(data, 'python', win ? 'Scripts/python.exe' : 'bin/python');
const handlers = {}, asked = [], pip = [];
const run = (args, input) => new Promise((done) => {
  const p = spawn(own, args, { cwd: root, env: { ...process.env, OPENSING_DATA: data, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' } });
  let out = '';
  for (const s of [p.stdout, p.stderr]) s.on('data', (d) => { out += d; });
  p.on('exit', (code) => done({ ok: code === 0, text: out.trim() }));
  p.stdin.end(input ?? '');
});
try {
  // A Python with nothing in it, so "pip installed what the add-on needs" is shown, not assumed.
  assert.equal(spawnSync(python, ['-m', 'venv', path.join(data, 'python')], { stdio: 'inherit' }).status, 0, 'a Python of its own');
  addons({ data, root, ipcMain: { handle: (name, fn) => { handlers[name] = fn; } }, mine: (e) => e === 'app', note: () => {}, official: SOURCE,
    runPython: async (args) => { if (args[1] === 'pip') pip.push(args.slice(4).join(' ')); return run(args); },
    confirm: async (title) => { asked.push(title); return true; }, chooseFolder: async () => null });
  const ask = (name, ...args) => handlers[name]('app', ...args);

  const market = (await ask('addons-list')).markets[0];
  assert.ok(!market.error, `the list was read from ${SOURCE}: ${market.error}`);
  assert.ok(market.addons.length > 0, 'it offers add-ons');
  console.log(`${market.name} (${SOURCE}) on ${process.platform} ${process.arch}: ${market.addons.length} add-ons`);
  const published = await (await fetch(/^https:/.test(SOURCE) ? SOURCE : `https://raw.githubusercontent.com/${SOURCE}/HEAD/addons.json`)).json();
  for (const a of market.addons) {
    const r = await ask('addons-install', SOURCE, a.name);
    assert.deepEqual(r, { ok: true }, `${a.name} installs: ${r.text}`);
    const folder = path.join(data, 'helper/addons', a.name), want = published.addons.find((x) => x.name === a.name).files;
    assert.deepEqual(readdirSync(folder).sort(), Object.keys(want).sort(), `${a.name} has exactly its files`);
    for (const [f, sha] of Object.entries(want)) assert.equal(createHash('sha256').update(readFileSync(path.join(folder, f))).digest('hex'), sha, `${a.name}/${f} is what the list says`);
    // What it needs can be imported by the Python it was installed into.
    const needs = [JSON.parse(readFileSync(path.join(folder, 'addon.json'), 'utf8')).needs ?? []].flat();
    for (const need of needs) {
      const shown = await run(['-m', 'pip', 'show', need.replace(/[\[<>=~!].*$/, '')]);
      assert.ok(shown.ok, `${a.name} needs ${need}, and pip put it there`);
    }
    const tried = await run([path.join(root, 'helper/addons.py'), 'try', folder]);
    assert.ok(tried.ok && tried.text.includes(`${a.version} loaded`), `${a.name} loads: ${tried.text.slice(0, 300)}`);
    console.log(`  ${a.name} ${a.version}: installed${needs.length ? ` (with ${needs.join(', ')})` : ''}, loaded`);
  }
  assert.deepEqual(asked, [], 'OpenSing’s own add-ons install without the warning about someone else’s code');
  const here = (await ask('addons-list')).here;
  assert.equal(here.length, market.addons.length);
  await ask('addons-remove', market.addons[0].name);
  assert.equal((await ask('addons-list')).here.length, market.addons.length - 1, 'one can be removed again');
  console.log('All marketplace checks passed');
} finally {
  rmSync(data, { recursive: true, force: true, maxRetries: 5, retryDelay: 500 });
}
