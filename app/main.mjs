// The OpenSing app: starts the server and helper (start.mjs), shows admin, and stops everything when it closes.
// Admin is an ordinary web page with no access to files or programs. It can ask the app for a new window, which opens
// in Chrome (the TV window, and the cast page, since Electron can't cast), a restart, to say whether a song is playing,
// and to close once the host has said yes (preload.cjs).
//   npm run app              phones on the same Wi-Fi can join
//   npm run app -- --local   this PC only
import { app, BrowserWindow, dialog, ipcMain, Notification, powerSaveBlocker, shell } from 'electron';
import { spawn, execFileSync } from 'node:child_process';
import { accessSync, appendFileSync, constants, createWriteStream, existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rm, writeFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import path from 'node:path';
import { Readable, Transform } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { basePython, data, installed, python } from '../runtime-paths.mjs';
import { addons, isAdminFrame } from './addons.mjs';
import { newer, readSeen, seenAtStart, unseen, writeSeen } from './changes.mjs';
import { hostLang, inHosts, keepWords, question, readWords, Stopped } from './words.mjs';

const root = path.join(import.meta.dirname, '..');
// Chrome is optional: without it, pages open in the default browser and admin has no Cast to a TV.
const CHROME = (process.platform === 'darwin' ? ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome']
  : [process.env.PROGRAMFILES, process.env['PROGRAMFILES(X86)'], process.env.LOCALAPPDATA]
    .filter(Boolean).map((dir) => path.join(dir, 'Google/Chrome/Application/chrome.exe'))).find((p) => existsSync(p));
const log = path.join(data, 'helper/.tmp/app.log');
// The log is only for finding problems: a line that can't be written (the file is locked by a virus scanner or
// a backup) is skipped, rather than stopping the app.
const note = (text) => { try { appendFileSync(log, text); } catch { /* skipped */ } };
const icon = (ext) => path.join(import.meta.dirname, `icon.${ext}`);
const loading = path.join(import.meta.dirname, 'loading.html');
const FEED = 'a-streetcoder/OpenSing';
const latest = async (repo) => {
  // OPENSING_TEST_FEED is for trying an update before a release: an address that answers like GitHub's. What it offers
  // must still be signed by StreetCoding, as any update must.
  const r = await fetch(process.env.OPENSING_TEST_FEED || `https://api.github.com/repos/${repo}/releases/latest`, { headers: { 'User-Agent': 'OpenSing' } });
  if (!r.ok) throw new Error('Couldn’t reach GitHub. Check the internet connection and try again.');
  return r.json();
};
// The last version whose notes the host said Got it to (What's new, changes.mjs).
const seenFile = path.join(data, 'helper/seen-version.txt');
const wordsFile = path.join(data, 'helper/app-words.json'); // the start screen's in the host's language (words.mjs)

// Runs the helper's Python for Settings and answers with whether it worked and its last line. onLine gets each line
// as it comes, for progress.
const kids = new Set(); // runPython's programs, stopped when OpenSing quits: a download carries on at the next start
function runPython(args, input, onLine) {
  return new Promise((done) => {
    const p = spawn(python, args, { cwd: root, windowsHide: true, env: { ...process.env, PYTHONIOENCODING: 'utf-8' } });
    kids.add(p);
    p.on('exit', () => kids.delete(p));
    let out = '', rest = '';
    for (const s of [p.stdout, p.stderr]) s.on('data', (d) => { out += d; });
    if (onLine) p.stdout.on('data', (d) => { const lines = (rest + d).split('\n'); rest = lines.pop(); lines.forEach(onLine); });
    p.on('error', () => done({ ok: false, text: { code: 'app.noPython' } }));
    p.on('exit', (code) => {
      note(`\n${args.join(' ')}: exit ${code}\n${out.replace(/\b(ak|as)-[A-Za-z0-9]+/g, '$1-HIDDEN')}\n`);
      done({ ok: code === 0, text: out.trim().split('\n').filter(Boolean).at(-1) ?? '' });
    });
    p.stdin.end(input ?? '');
  });
}
app.setAppUserModelId('OpenSing'); // its own taskbar button and icon, not Electron's
// A test copy on another port (OPENSING_PORT) keeps its own settings, so it can run next to the real one.
if (process.env.OPENSING_PORT) app.setPath('userData', `${app.getPath('userData')}-${process.env.OPENSING_PORT}`);
// This run of OpenSing, for the helper and each card's button (helper/addons.py, Secrets): a keychain entry the host
// refused isn't asked for again until the next run. Set here, not inherited: a restart of the app is a new run.
process.env.OPENSING_SESSION = randomUUID();

// Sound here starts without waiting for a click.
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');
// Windows: a window covered by another while it goes from the splash to admin was never painted, and stayed blank
// when uncovered until it was minimised and restored (#193). So Chromium doesn't stop painting covered windows.
if (process.platform === 'win32') app.commandLine.appendSwitch('disable-features', 'CalculateNativeWinOcclusion');

if (process.argv.includes('--make-shortcut') && process.platform === 'darwin') {
  // A Mac has no shortcuts: make a small OpenSing app on the desktop that starts this one, with Node and ffmpeg
  // from wherever they are now on the PATH.
  const out = path.join(app.getPath('desktop'), 'OpenSing.app'), q = (s) => s.replaceAll('\\', '\\\\').replaceAll('"', '\\"');
  const sh = `export PATH='${process.env.PATH}'; cd '${root}' && nohup '${process.execPath}' . > /dev/null 2>&1 &`;
  execFileSync('osacompile', ['-o', out, '-e', `do shell script "${q(sh)}"`]);
  const set = path.join(root, 'helper/.tmp/icon.iconset');
  mkdirSync(set, { recursive: true });
  for (const n of [16, 32, 128, 256, 512]) {
    execFileSync('sips', ['-z', String(n), String(n), icon('png'), '--out', path.join(set, `icon_${n}x${n}.png`)], { stdio: 'ignore' });
    execFileSync('sips', ['-z', String(n * 2), String(n * 2), icon('png'), '--out', path.join(set, `icon_${n}x${n}@2x.png`)], { stdio: 'ignore' });
  }
  execFileSync('iconutil', ['-c', 'icns', set, '-o', path.join(out, 'Contents/Resources/applet.icns')]);
  execFileSync('touch', [out]); // Finder shows the new icon
  console.log('The OpenSing app is on the desktop.');
  process.exit(0);
} else if (process.argv.includes('--make-shortcut')) {
  app.whenReady().then(() => {
    const ok = shell.writeShortcutLink(path.join(app.getPath('desktop'), 'OpenSing.lnk'), {
      target: process.execPath, args: `"${root}"`, cwd: root, description: 'Start an OpenSing party',
      icon: icon('ico'), iconIndex: 0, appUserModelId: 'OpenSing',
    });
    console.log(ok ? 'The OpenSing shortcut is on the desktop.' : 'Couldn’t make the shortcut.');
    app.quit();
  });
} else run();

function openInChrome(url) {
  if (!CHROME) return shell.openExternal(url);
  spawn(CHROME, ['--new-window', url], { detached: true, stdio: 'ignore' }).on('error', () => shell.openExternal(url)).unref();
}

function run() {
  // One copy at a time: opening OpenSing again shows the open window instead of starting a second server.
  if (!app.requestSingleInstanceLock()) return app.quit();
  let server, win, playing = false, closing = false, opened = false, adminOrigin = ''; // where admin was loaded from
  app.on('second-instance', () => { if (win && !win.isDestroyed()) { if (win.isMinimized()) win.restore(); win.focus(); } });
  // start.mjs starts Wrangler and the helper, so stop the whole tree.
  const kill = (p) => {
    if (!p || p.exitCode !== null) return;
    p.stopped = true;
    if (process.platform === 'win32') {
      try { execFileSync('taskkill', ['/PID', String(p.pid), '/T', '/F'], { stdio: 'ignore' }); } catch { /* gone */ }
    } else p.kill();
  };
  const stop = () => { [...kids, server].forEach(kill); };
  app.on('before-quit', stop);
  app.on('window-all-closed', () => app.quit());

  app.whenReady().then(() => {
    win = new BrowserWindow({
      width: 1280, height: 860, minWidth: 420, minHeight: 360, autoHideMenuBar: true, backgroundColor: '#142520', title: 'OpenSing',
      icon: icon('png'),
      // No Windows frame: admin's top bar is the title bar, with the window buttons drawn in its colours on the right.
      titleBarStyle: 'hidden', titleBarOverlay: { color: '#0d1714', symbolColor: '#eef5f2', height: 40 },
      // Keep the sound and its timers running when the window is hidden or behind others.
      webPreferences: { backgroundThrottling: false, preload: path.join(import.meta.dirname, 'preload.cjs'),
        additionalArguments: CHROME ? ['--opensing-chrome'] : [] },
    });
    // Parties are long: keep the computer and screen awake while the app is open.
    powerSaveBlocker.start('prevent-display-sleep');
    // Closing during a song asks first, in admin's own style.
    // ponytail: if admin hangs mid-song, the window won't close; end OpenSing in Task Manager. A timeout if that happens.
    ipcMain.on('playing', (e, on) => { if (e.sender === win.webContents) playing = on; });
    ipcMain.on('close', (e) => { if (e.sender === win.webContents) { closing = true; win.close(); } });
    win.on('close', (e) => {
      if (!playing || closing) return;
      e.preventDefault();
      win.webContents.send('ask-close');
    });
    const call = (fn, ...args) => win.isDestroyed() || win.webContents.executeJavaScript(`${fn}(...${JSON.stringify(args)})`).catch(() => {});
    // The start screen, in the host's language as admin last gave it. What it says besides comes with step, ask and failed.
    const step = (said) => call('step', inHosts(said));
    const startScreen = () => win.loadFile(loading, { query: { lang: hostLang(), starting: inHosts({ code: 'app.starting' }), safe: inHosts({ code: 'app.safe' }), again: inHosts({ code: 'app.again' }) } });
    const fail = async (text, details = '', title = { code: 'app.failed' }) => {
      if (win.isDestroyed()) return;
      await (win.webContents.getURL().startsWith('http') ? startScreen() : first).catch(() => {});
      call('failed', inHosts(title), details || inHosts(text), inHosts({ code: 'app.log', text, where: log }));
    };
    readWords(wordsFile);
    const first = startScreen();
    win.webContents.setWindowOpenHandler(({ url }) => { openInChrome(url); return { action: 'deny' }; });
    win.webContents.on('will-navigate', (e, url) => { if (!url.startsWith('http://127.0.0.1:')) { e.preventDefault(); openInChrome(url); } });

    mkdirSync(path.dirname(log), { recursive: true });
    // The last run's log is kept, since reopening the app is the usual fix and would lose what went wrong.
    try { renameSync(log, log.replace(/\.log$/, '.previous.log')); } catch { /* the first run */ }
    writeFileSync(log, `OpenSing app started ${new Date().toISOString()}\n`);
    const hide = (text) => text.replace(/key=[0-9a-f]+/g, 'key=HIDDEN');
    // What's new (changes.mjs): read before begin() makes the helper's Python, which tells an update from a fresh install.
    const record = readSeen(seenFile);
    let seen = seenAtStart(record, existsSync(python), app.getVersion());
    const dismiss = () => {
      try { writeSeen(seenFile, app.getVersion()); seen = app.getVersion(); } catch (err) { note(`\nWhat's new: ${err.message}\n`); }
    };
    if (!record && seen === app.getVersion()) dismiss(); // a fresh install starts the record
    begin();
    // Settings. Only this window may ask.
    const mine = (e) => e.sender === win.webContents;
    // A question in admin's own style (its notice dialog, through preload.cjs onConfirm): true for yes. With no second
    // answer, a message with one button. lead is the highlighted answer: the safe one, unless it's
    // yes; cancel is the safe one drawn as a Cancel. original: say it in English too, under the translation.
    const confirm = (title, text, yes, no, lead = 'no', original = false) => new Promise((done) => {
      const id = randomUUID();
      const answer = (e, rid, choice) => { if (mine(e) && rid === id) { ipcMain.off('confirm-answer', answer); done(choice); } };
      ipcMain.on('confirm-answer', answer);
      win.webContents.send('confirm', { id, title, text, yes, no, lead, original });
    });
    const chooseFolder = async (title) => {
      const r = await dialog.showOpenDialog(win, { title, properties: ['openDirectory'] });
      return r.canceled ? null : r.filePaths[0];
    };
    ipcMain.handle('whats-new', (e) => {
      if (!mine(e)) return null;
      try {
        const notes = unseen(JSON.parse(readFileSync(path.join(root, 'public/changes.json'), 'utf8')), app.getVersion(), seen);
        return notes.length ? { version: app.getVersion(), notes } : null;
      } catch (err) { note(`\nWhat's new: ${err.message}\n`); return null; }
    });
    ipcMain.handle('whats-new-dismiss', (e) => { if (mine(e)) dismiss(); });
    // Only admin itself, as the app opened it, may ask. A card's caption is one plain line.
    const atAdmin = (e) => mine(e) && isAdminFrame(e.senderFrame?.url, adminOrigin);
    const caption = (t) => (typeof t === 'string' ? t.replace(/[\p{Cc}\p{Cf}]/gu, ' ').replace(/\s+/g, ' ').trim().slice(0, 100) : '');
    ipcMain.handle('choose-folder', (e, title) => (atAdmin(e) ? chooseFolder(caption(title)) : null));
    ipcMain.on('words', (e, said) => { if (atAdmin(e)) try { keepWords(wordsFile, { ...said, sure: !strangers() }); } catch (err) { note(`\nThe start screen's words: ${err.message}\n`); } });
    // Add-ons: Settings lists, installs and removes them (addons.mjs).
    const { migrate: migrateAddons, strangers } = addons({ data, root, ipcMain, mine, confirm, runPython, chooseFolder, note, official: 'a-streetcoder/OpenSing',
      progress: (name, said) => { if (!win.isDestroyed()) win.webContents.send('addon-progress', { name, text: said.progress, done: said.done, total: said.total }); } });
    // How songs are made (#93): the modes whose models are here, and downloading a mode's models with the first run's
    // progress lines. One download at a time: asking for the same mode again waits for it, another mode is turned down.
    // A failed or cut download changes nothing (helper/make.py chosen() keeps using a mode that's here) and carries on
    // where it was next time.
    const firstrun = path.join(root, 'helper/firstrun.py');
    let fetching = null, fetchingMode = null, freeing = null; // freeing: a mode's models being removed (#133), never during a download
    ipcMain.handle('models-status', async (e) => {
      if (!atAdmin(e)) return null;
      try { return JSON.parse((await runPython([firstrun, '--status'])).text).modes; } catch { return null; }
    });
    ipcMain.handle('models-get', async (e, mode) => {
      if (!atAdmin(e) || !/^[a-z]{1,20}$/.test(mode)) return { ok: false };
      // While OpenSing gets ready (#168), a mode asked for (Make again) waits for that, then is got as usual. If that
      // stopped, it is tried here as it would be anyway.
      while (fetching && fetchingMode === null) await fetching;
      if (fetching && mode !== fetchingMode) return { ok: false, error: { code: 'mode.another' } };
      if (freeing) return { ok: false, error: { code: 'mode.removing' } };
      fetchingMode = mode;
      fetching ??= runPython([firstrun, '--mode', mode], '', (line) => {
        try { const said = JSON.parse(line); if (said.text && !win.isDestroyed()) win.webContents.send('models-progress', { mode, ...said }); } catch { /* other output */ }
      }).then((r) => {
        let error;
        try { error = JSON.parse(r.text).error; } catch { /* the last line wasn't ours */ }
        return r.ok ? { ok: true } : { ok: false, error: error ?? { code: 'mode.cut' } };
      }).finally(() => { fetching = null; });
      return fetching;
    });
    // After a switch from one mode to another (#133): the bytes only the old one's models take (spare), and deleting them
    // (free), which firstrun.py refuses while a song is being made. Not during a download: both write its record.
    const modePair = (e, old, now) => atAdmin(e) && /^[a-z]{1,20}$/.test(old) && /^[a-z]{1,20}$/.test(now);
    ipcMain.handle('models-spare', async (e, old, now) => {
      if (!modePair(e, old, now)) return null;
      try { const said = JSON.parse((await runPython([firstrun, '--spare', old, now])).text); return said.error ? null : { bytes: said.bytes, modes: said.modes }; } catch { return null; }
    });
    ipcMain.handle('models-free', async (e, old, now) => {
      if (!modePair(e, old, now)) return { ok: false };
      if (fetching) return { ok: false, error: { code: 'mode.another' } };
      if (freeing) return { ok: false, error: { code: 'mode.removing' } };
      freeing = runPython([firstrun, '--free', old, now]).finally(() => { freeing = null; });
      const r = await freeing;
      try { const said = JSON.parse(r.text); return said.error ? { ok: false, error: said.error } : { ok: true, bytes: said.bytes, modes: said.modes }; } catch { return { ok: false, error: { code: 'mode.notFreed' } }; }
    });
    // Admin's Restart button and the error screen's Start again. Only this window may ask.
    ipcMain.on('restart', async (e) => {
      if (e.sender !== win.webContents) return;
      stop();
      playing = false;
      note(`\nRestarted ${new Date().toISOString()}\n`);
      await startScreen().catch(() => {});
      step({ code: 'app.restarting' });
      begin();
    });

    // First run: install what makes songs here and download the models (helper/firstrun.py), with progress, before
    // anything starts. Later runs only ask whether anything is missing, which takes a moment.
    // The rest of the first run, after the party opened (#168): PyTorch and the models, with progress in admin (a
    // notice, and on a song asked for meanwhile: helper.wait_ready). It holds the one download (fetching), so Settings
    // can't start another. Cut (OpenSing closed, no internet), it carries on from where it was at the next start.
    let setupLast = null; // its latest line, for an admin that opens or reloads meanwhile
    const setupTell = (said) => { setupLast = said; if (!win.isDestroyed()) win.webContents.send('setup-progress', said); };
    function gettingReady() {
      if (fetching) return;
      fetchingMode = null;
      fetching = runPython([firstrun], '', (line) => {
        try { const said = JSON.parse(line); if (said.text) setupTell(said); } catch { /* other output */ }
      }).then((r) => {
        let error;
        try { error = JSON.parse(r.text).error; } catch { /* the last line wasn't ours */ }
        setupTell(r.ok ? { ready: true } : { error: { code: 'setup.error', why: error ?? { code: 'app.setup.stopped' } } });
        return r.ok ? { ok: true } : { ok: false, error };
      }).finally(() => { fetching = null; });
    }
    ipcMain.handle('setup-status', (e) => (atAdmin(e) ? setupLast : null));
    ipcMain.on('setup-retry', (e) => { if (atAdmin(e) && setupLast?.error) gettingReady(); });

    async function begin() {
      // Installed, the packages go in a Python of their own in the data folder, made once from the bundled one.
      if (installed && !existsSync(python)) {
        step({ code: 'app.ready' });
        await new Promise((done) => spawn(basePython, ['-m', 'venv', path.dirname(path.dirname(python))], { windowsHide: true })
          .on('exit', done).on('error', done));
      }
      // Its own path: begin() first runs before the handlers below set theirs.
      const setup = path.join(root, 'helper/firstrun.py');
      const status = await runPython([setup, '--status']);
      let said = {};
      try { said = JSON.parse(status.text); } catch { /* not ours: the setup below says what's wrong */ }
      if (status.ok && said.ready) return start();
      if (!status.ok && !existsSync(python)) return fail({ code: 'app.noPython' });
      // What the party needs is all that's waited for (#168). PyTorch and the models come after it opens.
      if (status.ok && said.base) return start().then(gettingReady);
      call('setup', inHosts({ code: 'app.setup' }), inHosts({ code: 'app.setup.what' }));
      const p = spawn(python, [setup, '--base'], { cwd: root, windowsHide: true, env: { ...process.env, PYTHONIOENCODING: 'utf-8' } });
      server = p; // so closing the app stops it too
      let last = {}, output = '';
      p.stderr.on('data', (d) => { output += d; });
      let rest = '';
      p.stdout.on('data', (d) => {
        const lines = (rest + d).split('\n');
        rest = lines.pop();
        for (const line of lines) {
          note(`${line}\n`);
          try { last = JSON.parse(line); } catch { continue; }
          if (last.text) step(last.text);
        }
      });
      p.on('error', () => fail({ code: 'app.noPython' }));
      p.on('exit', (code) => {
        if (p.stopped) return;
        note(output);
        if (code === 0) return start().then(gettingReady);
        fail({ code: 'app.setup.carryOn', why: last.error ?? { code: 'app.setup.stopped' } },
          output.trim().split('\n').slice(-8).join('\n'), { code: 'app.setup.failed' });
      });
    }

    // A question on the setup screen, answered with one of two buttons: true for the first.
    const ask = (title, text, yes, no) => new Promise((done) => {
      const answer = (e, choice) => { if (mine(e)) { ipcMain.off('answer', answer); done(choice); } };
      ipcMain.on('answer', answer);
      call('ask', ...[title, text, yes, no].map(question));
    });
    // Windows PowerShell cannot load PowerShell 7's modules; strip inherited PSModulePath so it uses its own.
    const powershell = (command) => new Promise((done) => {
      let out = '';
      const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => k.toLowerCase() !== 'psmodulepath'));
      const p = spawn('powershell', ['-NoProfile', '-Command', command], { windowsHide: true, env });
      p.stdout.on('data', (d) => { out += d; });
      p.on('close', () => done(out)).on('error', () => done(out));
    });

    // Windows: phones reach the party through OpenSing.exe (start.mjs runs on it, as Node), so it needs a firewall rule.
    // OpenSing asks the host, in its own words, and adds the rule itself before anything listens, so Windows' own
    // "allow this app" dialog doesn't show. Up to 0.2.6 the rule named the bundled node.exe: a rule called OpenSing for
    // another program counts as none, so an update asks once more. The rule covers every kind of network, public too
    // (the owner's choice, 2026-12-02): Windows calls a new Wi-Fi public until someone changes it, which many home
    // networks are. Guests still need the session's code, and admin only works from this computer. Returns true if the
    // party should stay on this computer: the host chose Not now, or Windows' admin prompt was declined.
    async function firewall() {
      if (!installed || process.platform !== 'win32' || process.argv.includes('--local')) return false;
      // An enabled inbound Allow rule called OpenSing for this very OpenSing.exe, and no Block rule of that name for it
      // (Windows' own, when its dialog was cancelled: a block wins). PowerShell, in UTF-8, rather than netsh, which
      // prints paths in the console's code page and can mangle a user's name in them.
      const has = async () => {
        const rules = (await powershell('[Console]::OutputEncoding = [Text.Encoding]::UTF8; '
          + 'Get-NetFirewallRule -DisplayName OpenSing -ErrorAction SilentlyContinue '
          + "| Where-Object { $_.Direction -eq 'Inbound' -and $_.Enabled -eq 'True' } | ForEach-Object { "
          + '"$($_.Action)|$([Environment]::ExpandEnvironmentVariables(($_ | Get-NetFirewallApplicationFilter).Program))" }'))
          .split(/\r?\n/).map((l) => l.trim().toLowerCase());
        const mine = `|${process.execPath.toLowerCase()}`;
        return rules.includes(`allow${mine}`) && !rules.includes(`block${mine}`);
      };
      if (await has()) return false;
      if (!(await ask({ code: 'app.firewall' }, { code: 'app.firewall.what' }, { code: 'app.firewall.yes' }, { code: 'app.firewall.no' }))) return true;
      step({ code: 'app.firewall.windows' });
      return !(await addRule()) || !(await has());
    }

    async function addRule() {
      // OpenSing's own inbound rules go first, and nothing else: the one up to 0.2.6 made for the bundled node.exe, and
      // any called OpenSing for this program, which includes the Block rule Windows saves when its dialog is cancelled
      // (Windows names it after the program's description, OpenSing).
      const script = path.join(data, 'helper/.tmp/firewall.cmd'), exe = process.execPath;
      writeFileSync(script, ['@chcp 65001 >nul',
        `netsh advfirewall firewall delete rule name="OpenSing" dir=in program="${path.join(root, 'runtime', 'node', 'node.exe')}"`,
        `netsh advfirewall firewall delete rule name="OpenSing" dir=in program="${exe}"`,
        `netsh advfirewall firewall add rule name="OpenSing" description="Lets phones on the same Wi-Fi join the party" dir=in action=allow program="${exe}" profile=any enable=yes`,
      ].join('\r\n'));
      // Declining Windows' prompt makes Start-Process fail, so 'ok' isn't printed.
      return (await powershell(`Start-Process -FilePath '${script.replaceAll("'", "''")}' -Verb RunAs -Wait -WindowStyle Hidden; 'ok'`)).includes('ok');
    }

    // Updates come from the newest GitHub release of this version's repo. The app downloads the installer (Windows) or
    // the disk image (Mac), checks it is signed by StreetCoding, puts it in place and starts again. A Mac app that
    // can't replace itself (still in Downloads, or in a folder it may not write to) opens the release page instead.
    async function checkForUpdate() {
      try {
        // Each update's download is 300 MB and stayed in the temp folder. One still installing is in use, so it stays
        // until the next start.
        const temp = app.getPath('temp');
        for (const f of readdirSync(temp)) if (/^OpenSing-(Setup-.*\.exe|.*-mac\.dmg)$/.test(f)) rm(path.join(temp, f), { force: true }, () => {});
        const release = await latest(FEED);
        if (!newer(release.tag_name, app.getVersion())) return;
        const yes = await confirm({ code: 'update.out', version: release.tag_name.replace(/^v/, '') },
          { code: 'update.out.what' }, { code: 'update.now' }, { code: 'update.later' }, 'yes', strangers());
        if (!yes) return;
        // Admin's update box (#211) says how far it has got from the press until the app closes, and why it stopped.
        const r = await install(release).catch((err) => ({ ok: false, text: err.said ?? err.message }));
        if (!r.ok) updating({ step: 'failed', text: r.text });
      } catch (err) { note(`\nUpdate check: ${err.message}\n`); }
    }

    const updating = (said) => { if (!win.isDestroyed()) win.webContents.send('update-progress', said); };
    // Downloads one of a release's files to the temp folder, with the progress in admin and on the taskbar or Dock.
    async function download(asset) {
      const file = path.join(app.getPath('temp'), asset.name);
      updating({ step: 'download', done: 0, total: asset.size });
      new Notification({ title: inHosts({ code: 'app.update.getting' }), body: inHosts({ code: 'app.update.meanwhile' }) }).show();
      const r = await fetch(asset.browser_download_url);
      if (!r.ok) throw new Stopped({ code: 'update.cut' });
      let got = 0, told = 0;
      const progress = new Transform({ transform(chunk, _, next) {
        got += chunk.length;
        if (!win.isDestroyed()) win.setProgressBar(got / asset.size);
        if (got - told >= asset.size / 100) { told = got; updating({ step: 'download', done: got, total: asset.size }); } // each 1%
        next(null, chunk);
      } });
      await pipeline(Readable.fromWeb(r.body), progress, createWriteStream(file));
      if (!win.isDestroyed()) win.setProgressBar(-1);
      updating({ step: 'check' });
      return file;
    }

    // OpenSing is gone for a while, which looks like a crash without a word first.
    async function goingAway() {
      new Notification({ title: inHosts({ code: 'app.update.going' }), body: inHosts({ code: 'app.update.back' }) }).show();
      await startScreen().catch(() => {});
      step({ code: 'app.update.wait' });
      await new Promise((done) => setTimeout(done, 3000));
      closing = true; // no "a song is playing" question
    }

    // A Mac: the new app comes in a disk image. It must be signed by StreetCoding's Apple Developer ID and notarized,
    // or it isn't installed. A small shell script then waits for this app to close, swaps the app (keeping the old
    // one until the new one is in place) and opens it.
    const run = (cmd, args) => new Promise((done) => {
      let out = '';
      const p = spawn(cmd, args);
      for (const s of [p.stdout, p.stderr]) s.on('data', (d) => { out += d; });
      p.on('exit', (code) => done({ ok: code === 0, out })).on('error', (err) => done({ ok: false, out: err.message }));
    });
    const OURS = 'anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists'
      + ' and certificate leaf[field.1.2.840.113635.100.6.1.13] exists and certificate leaf[subject.OU] = "D37Z4S3883"';
    const SWAP = 'while kill -0 "$1" 2>/dev/null; do sleep 0.5; done; rm -rf "$2.old"; mv "$2" "$2.old" || exit 1; '
      + 'if ditto "$3/OpenSing.app" "$2"; then rm -rf "$2.old"; else rm -rf "$2"; mv "$2.old" "$2"; fi; '
      + 'hdiutil detach "$3" -force; rm -f "$4"; open "$2"';
    async function installMac(release) {
      const bundle = path.resolve(process.execPath, '../../..'), page = () => {
        shell.openExternal(release.html_url);
        return { ok: false, text: { code: 'update.page' } };
      };
      const asset = release.assets.find((a) => /^OpenSing-.*-mac\.dmg$/.test(a.name));
      if (!asset) return { ok: false, text: { code: 'update.noMac' } };
      try { accessSync(path.dirname(bundle), constants.W_OK); } catch { return page(); }
      if (!bundle.endsWith('.app') || bundle.includes('/AppTranslocation/')) return page();
      const file = await download(asset), at = path.join(app.getPath('temp'), 'OpenSing-update');
      await run('hdiutil', ['detach', at, '-force']);
      if (!(await run('hdiutil', ['attach', file, '-nobrowse', '-readonly', '-mountpoint', at])).ok) return { ok: false, text: { code: 'update.notOpened' } };
      const fresh = path.join(at, 'OpenSing.app');
      const signed = await run('codesign', ['--verify', '--deep', '--strict', `-R=${OURS}`, fresh]), trusted = await run('spctl', ['--assess', '--type', 'execute', fresh]);
      if (!signed.ok || !trusted.ok) {
        note(`\nUpdate refused: ${signed.out} ${trusted.out}\n`);
        await run('hdiutil', ['detach', at, '-force']);
        return { ok: false, text: { code: 'update.unsigned' } };
      }
      stop();
      await goingAway();
      spawn('/bin/sh', ['-c', SWAP, 'sh', String(process.pid), bundle, at, file], { detached: true, stdio: 'ignore' }).unref();
      app.quit();
      return { ok: true };
    }

    async function install(release) {
      if (process.platform !== 'win32') return installMac(release);
      const asset = release.assets.find((a) => /^OpenSing-Setup-.*\.exe$/.test(a.name));
      if (!asset) return { ok: false, text: { code: 'update.noWindows' } };
      const file = await download(asset);
      const q = file.replaceAll("'", "''");
      const sig = await powershell(`$s = Get-AuthenticodeSignature -LiteralPath '${q}'; "$($s.Status) $($s.SignerCertificate.Subject)"`);
      if (!/^Valid .*CN=STREETCODING LTD/m.test(sig)) {
        note(`\nUpdate refused, signature: ${sig}\n`);
        return { ok: false, text: { code: 'update.unsigned' } };
      }
      stop(); // the installer replaces the programs, so nothing may be running from the install folder
      // The installer runs with its own progress window, not silently, so there's always something on screen.
      await goingAway();
      spawn(file, ['--updated', '--force-run'], { detached: true, stdio: 'ignore' }).unref();
      app.quit();
      return { ok: true };
    }

    let deafStops = [];
    async function start(carryOn = false) {
    await migrateAddons().catch((err) => note(`
Add-ons, moving the old one: ${err.message}
`));
    const local = await firewall();
    step({ code: local ? 'app.startingLocal' : 'app.starting' });
    // Electron's own Node runs start.mjs (#133). ELECTRON_RUN_AS_NODE stays in the environment, so Wrangler, which
    // starts its program (process.execPath) again with its arguments, gets Node too.
    const p = server = spawn(process.execPath, [path.join(root, 'start.mjs'), '--no-open', ...(carryOn ? ['--carry-on'] : []), ...(local || process.argv.includes('--local') ? ['--local'] : [])],
      { cwd: root, windowsHide: true, env: { ...process.env, ELECTRON_RUN_AS_NODE: '1', OPENSING_LANGUAGE: app.getPreferredSystemLanguages()[0] ?? '' } });
    p.on('error', (err) => fail({ code: 'app.noServer', why: err.message }));
    let output = '';
    for (const stream of [p.stdout, p.stderr]) {
      stream.on('data', (d) => {
        const text = String(d);
        output += text;
        note(hide(text));
        const admin = !win.isDestroyed() && output.match(/http:\/\/127\.0\.0\.1:\d+\/admin#\S+/)?.[0];
        if (admin && !win.webContents.getURL().startsWith('http')) {
          step({ code: 'app.opening' });
          // The first time, admin asks whether to carry on the last session. A restart goes straight back into it.
          adminOrigin = new URL(admin).origin;
          win.loadURL(opened ? admin : `${admin}&fresh=1`);
          if (!opened && installed) win.webContents.once('did-finish-load', checkForUpdate);
          opened = true;
        }
      });
    }
    p.on('exit', (code) => {
      if (p.stopped) return;
      // 75: the server stopped answering (start.mjs). It is started again here, without a word from the host, so a
      // party carries on: admin, the TV and the phones find it again by themselves. Three times in ten minutes means
      // something needs fixing, and then it says so like any other stop.
      const now = Date.now();
      deafStops = deafStops.filter((t) => now - t < 600_000);
      if (code === 75 && deafStops.length < 3) {
        deafStops.push(now);
        note(`
The server stopped answering. Started again ${new Date().toISOString()}
`);
        return start(true);
      }
      // Stay open with the reason, so it can be read, and a button to start again. Closing the window quits.
      fail({ code: 'app.stopped', number: code }, hide(output).trim().split('\n').slice(-12).join('\n'));
    });
    }
  });
}
