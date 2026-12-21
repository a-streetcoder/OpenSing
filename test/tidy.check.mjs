// What start.mjs deletes when OpenSing starts (runtime-paths.mjs tidy): old temporary folders and the request log,
// never the songs or the party.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { tidy } from '../runtime-paths.mjs';

assert.equal(process.env.X_LOCAL_OBSERVABILITY, 'false', 'the request log is off');
const dir = mkdtempSync(path.join(os.tmpdir(), 'opensing-tidy-'));
const at = (f) => path.join(dir, f);
const put = (f) => { mkdirSync(path.dirname(at(f)), { recursive: true }); writeFileSync(at(f), 'x'); };
const kept = ['helper/.tmp/app.log', 'helper/.tmp/miniflare-notes/a', 'helper/.tmp/yt-dlp/a',
  `helper/.tmp/opensing-wrangler-${process.pid}-Abc123/miniflare/cache.sqlite`,
  '.wrangler/state/v3/d1/a.sqlite', '.wrangler/state/v3/do/a.sqlite', '.wrangler/state/v3/r2/a', '.wrangler/tmp/a'];
try {
  mkdirSync(at('helper/.tmp'), { recursive: true });
  const finished = spawnSync(process.execPath, [
    '--import', new URL('../wrangler-tmp.mjs', import.meta.url).href,
    '-e', "console.log(require('node:os').tmpdir())",
  ], { env: { ...process.env, OPENSING_WRANGLER_TMP: at('helper/.tmp'), TMPDIR: dir }, encoding: 'utf8' });
  assert.equal(finished.status, 0, finished.stderr);
  const scratch = finished.stdout.trim();
  assert.equal(path.dirname(scratch), at('helper/.tmp'), 'Wrangler scratch stays inside the app data');
  assert.ok(path.basename(scratch).startsWith(`opensing-wrangler-${finished.pid}-`), 'scratch is marked with the owning PID');
  // A finished copy's folder, a folder from before 0.2.8 (no owner in its name), and the old request log.
  const gone = [path.relative(dir, scratch), 'helper/.tmp/miniflare-0003dafb1ece62a3216fc2a1dfe4297a', '.wrangler/state/v3/observability'];
  for (const f of [...gone.map((g) => `${g}/inner/a.sqlite`), ...kept]) put(f);
  tidy(dir);
  for (const f of gone) assert.ok(!existsSync(at(f)), `deleted: ${f}`);
  for (const f of kept) assert.ok(existsSync(at(f)), `kept: ${f}`);
  tidy(path.join(dir, 'nothing-here')); // a first start, before any folder exists
} finally {
  rmSync(dir, { recursive: true, force: true });
}
console.log('tidy: ok');
