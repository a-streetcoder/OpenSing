// OpenSing's own marketplace: the add-ons in this folder, listed in addons.json at the top of the repo, which is
// what the app reads (docs/addons.md, Publishing). Run after changing an add-on:  node addons/market.mjs
// With --check it only says whether the list is up to date (npm run check does that).
// Fingerprints are of the files with Unix line endings, which is how git keeps them.
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import path from 'node:path';

const here = import.meta.dirname, out = path.join(here, '../addons.json');
// An add-on with a Worker keeps it as a project of its own (worker/), which Cloudflare's deploy button needs, and a
// copy beside addon.py, which is what the app downloads. This keeps the copy the same.
for (const name of readdirSync(here)) {
  const from = path.join(here, name, 'worker/worker.js'), to = path.join(here, name, 'worker.js');
  if (!existsSync(from)) continue;
  const same = existsSync(to) && readFileSync(to, 'utf8').replaceAll('\r\n', '\n') === readFileSync(from, 'utf8').replaceAll('\r\n', '\n');
  if (!same && process.argv.includes('--check')) throw new Error(`${name}/worker.js is not the same as worker/worker.js: run node addons/market.mjs`);
  if (!same) writeFileSync(to, readFileSync(from));
}
const list = readdirSync(here).filter((name) => statSync(path.join(here, name)).isDirectory()).map((name) => {
  const files = Object.fromEntries(readdirSync(path.join(here, name)).filter((f) => statSync(path.join(here, name, f)).isFile() && f !== 'README.md')
    .map((f) => [f, createHash('sha256').update(readFileSync(path.join(here, name, f), 'utf8').replaceAll('\r\n', '\n')).digest('hex')]));
  const about = JSON.parse(readFileSync(path.join(here, name, 'addon.json'), 'utf8'));
  if (about.pack === true && readdirSync(path.join(here, name)).join() !== 'addon.json') throw new Error(`${name} is a pack, so addon.json must be its only file`);
  // Every one of ours has its section in the marketplace card (docs/addons.md, "category").
  if (!['core', 'examples'].includes(about.category)) throw new Error(`${name}/addon.json needs a "category": "core" or "examples"`);
  // A pack says so in the list: an app older than packs skips it, as it has no addon.py.
  return { name: about.name, title: about.title, description: about.description, version: about.version, category: about.category, ...(about.pack === true && { pack: true }), path: `addons/${name}`, files };
});
// Libraries ("libraries", #165): each needs a ready-made build on Windows and the Mac, or it isn't listed. uv answers
// that for both platforms from this computer (helper/libraries.py check). Not with --check, which runs offline.
if (!process.argv.includes('--check')) {
  const python = path.join(here, '../helper/.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  for (const name of readdirSync(here).filter((n) => existsSync(path.join(here, n, 'addon.json')))) {
    if (!JSON.parse(readFileSync(path.join(here, name, 'addon.json'), 'utf8')).libraries) continue;
    const r = spawnSync(python, [path.join(here, '../helper/libraries.py'), 'check', path.join(here, name)], { encoding: 'utf8' });
    if (r.status !== 0) throw new Error(`${name}: its libraries can't be installed on both platforms: ${(r.stderr || r.stdout || r.error?.message || '').trim()}`);
    console.log(`${name} libraries: ${r.stdout.trim().replaceAll('\n', '; ')}`);
  }
}
const text = `${JSON.stringify({ name: 'OpenSing', addons: list }, null, 2)}\n`;
if (process.argv.includes('--check')) {
  if (readFileSync(out, 'utf8').replaceAll('\r\n', '\n') !== text) throw new Error('addons.json is out of date: run node addons/market.mjs');
  console.log('The marketplace list is up to date');
} else {
  writeFileSync(out, text);
  console.log(list.map((a) => `${a.name} ${a.version}: ${Object.keys(a.files).join(', ')}`).join('\n'));
}
