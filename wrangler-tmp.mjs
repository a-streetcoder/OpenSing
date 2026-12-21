import { mkdtempSync } from 'node:fs';
import path from 'node:path';

// Wrangler passes --import to its CLI child. Use that child's PID for the scratch folder Miniflare actually uses.
// TMPDIR takes precedence on POSIX, while Windows uses TEMP or TMP.
const root = process.env.OPENSING_WRANGLER_TMP;
if (root) {
  const tmp = mkdtempSync(path.join(root, `opensing-wrangler-${process.pid}-`));
  process.env.TMPDIR = process.env.TEMP = process.env.TMP = tmp;
}
