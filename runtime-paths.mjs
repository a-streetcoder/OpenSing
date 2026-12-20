// Where Python and ffmpeg are, and where OpenSing keeps its data. Installed, the tools are in runtime/
// (installer/runtime.mjs) and the data is in the user's own app data folder, so updating or removing the app leaves
// the songs, packages and models alone. For development, both stay in this folder, with the helper's own Python
// (helper/.venv) and ffmpeg from the PATH. Importing this puts runtime/ first on the PATH, and tells the
// helper where the data is (OPENSING_DATA), for everything started from here. Node is the app's own: Electron's,
// run as Node (app/main.mjs), or whichever node started start.mjs in development.
import { existsSync, readdirSync, rmSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const bundled = path.join(import.meta.dirname, 'runtime'), win = process.platform === 'win32';
export const installed = existsSync(bundled);
export const data = !installed ? import.meta.dirname
  : win ? path.join(process.env.LOCALAPPDATA, 'OpenSing') : path.join(os.homedir(), 'Library/Application Support/OpenSing');
// The bundled Python, which makes the packages' own Python (a venv in the data folder) on the first run.
export const basePython = path.join(bundled, 'python', win ? 'python.exe' : 'bin/python3');
export const python = path.join(installed ? path.join(data, 'python') : path.join(import.meta.dirname, 'helper/.venv'),
  win ? 'Scripts/python.exe' : 'bin/python');
if (installed) {
  process.env.OPENSING_DATA = data;
  // Nothing is written inside the app once it is installed: a signed Mac app must stay as it was signed. Python's
  // compiled files go with the data, and the server doesn't fetch and save Cloudflare's location details.
  process.env.PYTHONPYCACHEPREFIX = path.join(data, 'helper/.tmp/pycache');
  process.env.CLOUDFLARE_CF_FETCH_ENABLED = 'false';
  process.env.PATH = [path.join(bundled, 'ffmpeg'), path.dirname(python),
    process.env.PATH].join(path.delimiter);
}
// Wrangler keeps a local log of every request (.wrangler/state/v3/observability) with no size limit, and nothing
// here reads it, so it is off.
process.env.X_LOCAL_OBSERVABILITY = 'false';

// Leftovers of earlier runs, deleted when OpenSing starts (start.mjs), before its server is: the temporary folder
// each server makes (miniflare-<32 hex>), which a hard stop leaves behind, and the request log of versions that kept
// one. Nothing else in .wrangler: the songs and the party are there.
export function tidy(dir = data) {
  const tmp = path.join(dir, 'helper/.tmp');
  const old = existsSync(tmp) ? readdirSync(tmp).filter((f) => /^miniflare-[0-9a-f]{32}$/.test(f)).map((f) => path.join(tmp, f)) : [];
  for (const f of [...old, path.join(dir, '.wrangler/state/v3/observability')]) {
    try { rmSync(f, { recursive: true, force: true }); } catch { /* in use by another copy: the next start tries again */ }
  }
}
