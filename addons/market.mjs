// OpenSing's own marketplace: the add-ons in this folder, listed in addons.json at the top of the repo, which is
// what the app reads (docs/addons.md, Publishing). Run after changing an add-on:  node addons/market.mjs
// With --check it only says whether the list is up to date (npm run check does that).
// Fingerprints are of the files with Unix line endings, which is how git keeps them.
import { createHash } from 'node:crypto';
import { readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import path from 'node:path';

const here = import.meta.dirname, out = path.join(here, '../addons.json');
const list = readdirSync(here).filter((name) => statSync(path.join(here, name)).isDirectory()).map((name) => {
  const files = Object.fromEntries(readdirSync(path.join(here, name)).filter((f) => statSync(path.join(here, name, f)).isFile() && f !== 'README.md')
    .map((f) => [f, createHash('sha256').update(readFileSync(path.join(here, name, f), 'utf8').replaceAll('\r\n', '\n')).digest('hex')]));
  const about = JSON.parse(readFileSync(path.join(here, name, 'addon.json'), 'utf8'));
  return { name: about.name, title: about.title, description: about.description, version: about.version, path: `addons/${name}`, files };
});
const text = `${JSON.stringify({ name: 'OpenSing', addons: list }, null, 2)}\n`;
if (process.argv.includes('--check')) {
  if (readFileSync(out, 'utf8').replaceAll('\r\n', '\n') !== text) throw new Error('addons.json is out of date: run node addons/market.mjs');
  console.log('The marketplace list is up to date');
} else {
  writeFileSync(out, text);
  console.log(list.map((a) => `${a.name} ${a.version}: ${Object.keys(a.files).join(', ')}`).join('\n'));
}
