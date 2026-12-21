// Add-ons, the app's side: where they come from, and installing, updating, switching off and removing them.
// docs/addons.md is the guide; helper/addons.py loads and runs them.
//
// An add-on is a folder with addon.json and addon.py. A pack is one with only addon.json, saying "pack": true: data,
// no code, so it installs without the warning about someone else's code. Installed ones live in the data folder (helper/addons/<name>),
// never the install folder, so updating OpenSing leaves them alone. helper/addons.json records the marketplaces the
// host added, what is installed and from where, which are switched off, and folders loaded straight from disk.
//
// A marketplace is a list of add-ons that someone publishes: an addons.json in a GitHub repo ("owner/repo") or at any
// https address. It names each add-on's files with their SHA-256, and a file that doesn't match is refused.
// OpenSing's own (the addons folder of its repo) is there from the start and can be removed like any other; the
// host adds the others they trust.
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { newer } from './changes.mjs';

const NAME = /^[a-z0-9][a-z0-9-]{0,39}$/, FILE = /^\w[\w.-]{0,59}$/, SHA = /^[0-9a-f]{64}$/;
const REPO = /^[\w.-]{1,60}\/[\w.-]{1,100}$/;
// What pip may be asked for: a package, with extras and a version, and nothing that could be an option.
const NEED = /^[A-Za-z0-9][\w.-]{0,60}(\[[\w,.-]{1,60}\])?((==|>=|<=|~=)[\w.*]{1,30})?$/;
const text = (v, n) => (typeof v === 'string' ? v.replace(/\s+/g, ' ').trim().slice(0, n) : '');
// A marketplace's sections, in the card's order; anything else in "category", or none, is "other".
const CATEGORIES = ['core', 'examples'];
const WARNING = 'An add-on is code that someone else wrote. It runs on this computer with the same access as OpenSing, to your '
  + 'files and the internet, and nobody at OpenSing has checked it. Only go on if you trust who made it.';

// Whether a frame may open the folder dialog for a card's folder field: only admin itself, on the address the app
// loaded it from (adminOrigin, '' until then). Not whatever page the window shows now, which may be elsewhere.
export function isAdminFrame(frameUrl, adminOrigin) {
  try {
    const u = new URL(frameUrl), at = new URL(adminOrigin); // port 80 has no port in an origin
    return at.protocol === 'http:' && at.hostname === '127.0.0.1' && u.origin === at.origin && u.pathname === '/admin';
  } catch { return false; }
}

// "opensing" in addon.json: the oldest OpenSing an add-on works with, as X.Y.Z. Why this one can't take it, or ''.
// The helper checks it the same way when it loads one (helper/addons.py, needs_newer).
export function needsNewer(about, version) {
  if (!Object.hasOwn(about, 'opensing')) return '';
  const v = about.opensing;
  if (typeof v !== 'string' || !/^\d+\.\d+\.\d+$/.test(v)) return 'Its "opensing" must be a version like 0.2.6.';
  return newer(v, version) ? `It needs OpenSing ${v} or newer. Update OpenSing to use it.` : '';
}

export function addons({ data, root, ipcMain, mine, confirm, runPython, chooseFolder, note, progress, official }) {
  const dir = path.join(data, 'helper/addons'), file = path.join(data, 'helper/addons.json');
  let version = JSON.parse(readFileSync(path.join(root, 'package.json'), 'utf8')).version;
  // A development copy (a git checkout) is the next version, so an add-on made for it installs (the helper does the same).
  if (existsSync(path.join(root, '.git'))) version = version.replace(/\d+$/, (n) => String(Number(n) + 1));
  const read = () => {
    let s = {};
    try { s = JSON.parse(readFileSync(file, 'utf8')); } catch { /* none yet */ }
    return { sources: official ? [official] : [], installed: {}, off: [], local: [], ...s };
  };
  const write = (s) => { mkdirSync(path.dirname(file), { recursive: true }); writeFileSync(file, JSON.stringify(s, null, 1)); };
  const about = (folder) => {
    try {
      const a = JSON.parse(readFileSync(path.join(folder, 'addon.json'), 'utf8'));
      return NAME.test(a.name) ? { name: a.name, title: text(a.title, 60) || a.name, description: text(a.description, 300), version: text(a.version, 20), needs: a.needs, libraries: a.libraries, pack: a.pack === true, ...(Object.hasOwn(a, 'opensing') && { opensing: a.opensing }) } : null;
    } catch { return null; }
  };

  // A marketplace's list, asked for at most every five minutes.
  const lists = new Map();
  const address = (source) => (REPO.test(source) ? `https://raw.githubusercontent.com/${source}/HEAD/addons.json` : source);
  async function market(source, fresh) {
    const had = lists.get(source);
    if (had && !fresh && Date.now() - had.at < 300_000) return had;
    const url = address(source);
    if (!/^https:\/\//.test(url)) throw new Error('That isn’t a marketplace. It looks like owner/repo on GitHub, or an https address of an addons.json.');
    const r = await fetch(url, { headers: { 'User-Agent': 'OpenSing' } }).catch(() => null);
    if (!r) throw new Error('Couldn’t reach that marketplace. Check the internet connection.');
    if (r.status === 404) throw new Error(REPO.test(source) ? 'That repo has no add-on list. It needs an addons.json at its top, and to exist and be public.' : 'There is no add-on list at that address.');
    if (!r.ok) throw new Error('Couldn’t read that marketplace just now. Try again in a minute.');
    const list = await r.json().catch(() => null);
    if (!Array.isArray(list?.addons)) throw new Error('That address has no list of add-ons.');
    const found = { at: Date.now(), base: new URL('.', url).href, name: text(list.name, 60) || source,
      addons: list.addons.slice(0, 100).filter((a) => NAME.test(a?.name) && a.files && typeof a.files === 'object'
        && Object.entries(a.files).every(([f, sha]) => FILE.test(f) && SHA.test(sha)) && SHA.test(a.files['addon.json'] ?? '')
        && (a.pack === true ? Object.keys(a.files).length === 1 : SHA.test(a.files['addon.py'] ?? ''))) // a pack is its addon.json alone
        .map((a) => ({ name: a.name, title: text(a.title, 60) || a.name, description: text(a.description, 300), version: text(a.version, 20),
          category: CATEGORIES.includes(text(a.category, 20).toLowerCase()) ? text(a.category, 20).toLowerCase() : 'other', path: text(a.path, 100).replace(/^\/+|\/+$/g, ''), files: a.files, pack: a.pack === true })) };
    lists.set(source, found);
    return found;
  }

  // Downloads one add-on from a marketplace, each file checked against the list, then swaps it in whole.
  // One install of an add-on at a time: two at once share the folder being filled, and the second deleted what the
  // first had just put in place (a second press of Install while pip was still running).
  const installing = new Set();
  // ask: warn about code before installing it, unless the list (the same one it is checked against) says it's a pack.
  async function install(source, name, ask) {
    if (installing.has(name)) throw new Error('It’s still being installed. Give it a moment.');
    installing.add(name);
    try { return await installOne(source, name, ask); } finally { installing.delete(name); }
  }
  async function installOne(source, name, ask) {
    const entry = (await market(source, true)).addons.find((a) => a.name === name);
    if (!entry || /(^|\/)\.\.(\/|$)/.test(entry.path)) throw new Error('That marketplace no longer has that add-on.');
    if (ask && !entry.pack && !(await confirm('Install this add-on?', WARNING, 'Install it', 'Cancel'))) return cancelled;
    const base = lists.get(source).base + (entry.path ? `${entry.path}/` : '');
    const fresh = path.join(dir, `.${name}.new`);
    rmSync(fresh, { recursive: true, force: true });
    mkdirSync(fresh, { recursive: true });
    try {
      for (const [f, sha] of Object.entries(entry.files).slice(0, 30)) {
        const r = await fetch(base + f, { headers: { 'User-Agent': 'OpenSing' } }).catch(() => null);
        if (!r?.ok) throw new Error('Couldn’t download it. Check the internet connection and try again.');
        const bytes = Buffer.from(await r.arrayBuffer());
        if (bytes.length > 5_000_000 || createHash('sha256').update(bytes).digest('hex') !== sha) throw new Error('The download didn’t match its marketplace’s list, so it wasn’t installed.');
        writeFileSync(path.join(fresh, f), bytes);
      }
      const made = about(fresh);
      if (made?.name !== name || made.pack !== entry.pack) throw new Error('That add-on’s files don’t say what it is, so it wasn’t installed.');
      if (needsNewer(made, version)) throw new Error(needsNewer(made, version));
      const needs = made.pack ? [] : [made.needs ?? []].flat(); // a pack runs nothing, pip included
      if (!needs.every((n) => typeof n === 'string' && NEED.test(n))) throw new Error('That add-on asks for something OpenSing won’t install for it.');
      if (needs.length) {
        const r = await runPython(['-m', 'pip', 'install', '--upgrade', ...needs]);
        if (!r.ok) throw new Error('Couldn’t install what the add-on needs. Check the internet connection and try again.');
      }
      await libraries(fresh, made);
      rmSync(path.join(dir, name), { recursive: true, force: true });
      renameSync(fresh, path.join(dir, name));
      const s = read();
      s.installed[name] = { version: made.version, source, ...(made.pack && { pack: true }) };
      s.off = s.off.filter((n) => n !== name);
      write(s);
    } finally { rmSync(fresh, { recursive: true, force: true }); }
  }

  // An add-on's own libraries (#165, helper/libraries.py): into helper/addon-libs/<name>, afresh, with uv. Offline from
  // the wheels/ beside its addon.json when it has them.
  async function libraries(folder, made) {
    if (made.pack || !made.libraries) return;
    const r = await runPython([path.join(root, 'helper/libraries.py'), 'install', folder]);
    if (!r.ok) throw new Error(r.text || 'Couldn’t install its libraries. Check the internet connection and try again.');
  }
  // Each install is a folder of its own (<name>@<when>). One its program still uses (Windows) is left for the helper
  // to delete when it starts (libraries.py, tidy).
  const forgetLibraries = (name) => {
    const libs = path.join(data, 'helper/addon-libs');
    for (const f of existsSync(libs) ? readdirSync(libs) : []) {
      if (f.split('@')[0] === name) try { rmSync(path.join(libs, f), { recursive: true, force: true }); } catch { /* in use */ }
    }
  };

  // Everything the Add-ons tab shows: what's here, and what each marketplace offers.
  async function list() {
    const s = read();
    const here = [
      ...Object.entries(s.installed).map(([name, i]) => ({ ...about(path.join(dir, name)), name, source: i.source, version: i.version })),
      ...s.local.map((folder) => ({ ...about(folder), folder })).filter((a) => a.name),
    ].map((a) => ({ name: a.name, title: a.title || a.name, description: a.description || '', version: a.version || '', source: a.source, folder: a.folder, off: s.off.includes(a.name) }));
    const markets = await Promise.all(s.sources.map(async (source) => {
      try {
        const m = await market(source);
        return { source, name: m.name, addons: m.addons.map(({ name, title, description, version, category, pack }) => ({ name, title, description, version, category, pack })) };
      } catch (err) { return { source, name: source, error: err.message, addons: [] }; }
    }));
    return { here, markets, ...(official && { official }) }; // official: so the tab can offer it back once removed
  }

  const done = (work) => async (e, ...args) => {
    if (!mine(e)) return { ok: false };
    try { return (await work(...args)) ?? { ok: true }; } catch (err) { note(`\nAdd-ons: ${err.message}\n`); return { ok: false, text: err.message }; }
  };
  const cancelled = { ok: false, text: 'Nothing was changed.' };
  ipcMain.handle('addons-list', (e) => (mine(e) ? list().catch(() => ({ here: [], markets: [] })) : null));
  ipcMain.handle('addons-market-add', done(async (source, sure) => {
    source = String(source).trim().replace(/^https:\/\/github\.com\/([\w.-]+\/[\w.-]+?)(\.git)?\/?$/, '$1');
    const s = read();
    if (s.sources.includes(source)) return;
    const m = await market(source, true);
    if (!m.addons.length) throw new Error('That list has no add-on this version of OpenSing can use, so it wasn’t added.');
    // OpenSing's own, added back: the warning about someone else's code would be wrong for it (as when installing).
    if (!sure && source !== official && !(await confirm(`Add the marketplace “${m.name}”?`, `Its add-ons will be offered in the Add-ons tab. ${WARNING}`, 'Add it', 'Cancel'))) return cancelled;
    write({ ...read(), sources: [...s.sources, source] });
  }));
  ipcMain.handle('addons-market-remove', done((source) => { const s = read(); write({ ...s, sources: s.sources.filter((x) => x !== source) }); }));
  ipcMain.handle('addons-install', done(async (source, name) => {
    const s = read();
    if (!s.sources.includes(source) || !NAME.test(name)) throw new Error('That marketplace isn’t one of yours.');
    // OpenSing's own are ours, so the warning about someone else's code would be wrong for them. Nor is it needed
    // for a pack, which runs nothing, or to update code the host already said yes to, from this same marketplace.
    const had = Object.hasOwn(s.installed, name) ? s.installed[name] : null;
    return install(source, name, source !== official && !(had?.source === source && !had.pack));
  }));
  ipcMain.handle('addons-remove', done((name) => {
    const s = read(), local = s.local.find((folder) => about(folder)?.name === name);
    if (local) s.local = s.local.filter((folder) => folder !== local); // a folder being built is only forgotten, never deleted
    else if (NAME.test(name) && Object.hasOwn(s.installed, name)) { rmSync(path.join(dir, name), { recursive: true, force: true }); delete s.installed[name]; }
    s.off = s.off.filter((n) => n !== name);
    if (NAME.test(name)) forgetLibraries(name);
    write(s);
  }));
  ipcMain.handle('addons-switch', done((name, on) => {
    const s = read();
    if (!NAME.test(name)) return;
    write({ ...s, off: on ? s.off.filter((n) => n !== name) : [...new Set([...s.off, name])] });
  }));
  // For someone building an add-on: it's loaded from where it is, so a change shows the next time the helper starts.
  ipcMain.handle('addons-folder', done(async () => {
    const folder = await chooseFolder('Choose an add-on’s folder');
    if (!folder) return cancelled;
    const a = about(folder);
    if (!a || !(a.pack || existsSync(path.join(folder, 'addon.py')))) throw new Error('That folder isn’t an add-on: it needs an addon.json with a name, and an addon.py (or "pack": true).');
    await libraries(folder, a);
    const s = read();
    if (!s.local.includes(folder)) write({ ...s, local: [...s.local, folder] });
  }));
  // A button on an add-on's card. The card's values go on stdin, never on the command line; the answer is the last
  // line the add-on prints.
  ipcMain.handle('addons-run', (e, name, action, values) => (mine(e) && NAME.test(name) && /^[a-z0-9-]{1,30}$/.test(action)
    ? runPython([path.join(root, 'helper/addons.py'), 'run', name, action], `${JSON.stringify(values ?? {})}\n`, (line) => {
      // What it says on the way, for work that takes minutes: shown under the add-on's card as it comes.
      try { const said = JSON.parse(line); if (typeof said?.progress === 'string') progress?.(name, said); } catch { /* its answer, or other output */ }
    }) : { ok: false }));

  // Before add-ons were folders, one could be added as a single file (helper/addon/banana.py). Whoever has that gets
  // its marketplace and the add-on as it is now, once, and the old file goes.
  return async function migrate() {
    const old = path.join(data, 'helper/addon/banana.py'), source = 'almoretti/robinsing-builds';
    if (!existsSync(old) || read().installed.banana) return;
    const s = read();
    if (!s.sources.includes(source)) write({ ...s, sources: [...s.sources, source] });
    await install(source, 'banana');
    rmSync(old, { force: true });
  };
}
