// What's new after an update (app/changes.mjs): which versions' notes admin shows.
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { newer, problems, readSeen, seenAtStart, unseen, writeSeen } from '../app/changes.mjs';
import { readFileSync } from 'node:fs';

const changes = { '0.2.5': { lines: ['old'] }, '0.3.0': { lines: ['a'] }, '0.3.1': { lines: ['b'], thanks: ['someone, for b'] }, '0.4.0': { lines: ['not out yet'] } };
const versions = (current, seen) => unseen(changes, current, seen).map((n) => n.version);
assert.ok(newer('v0.10.0', '0.9.9') && !newer('0.3.0', '0.3.0'));
assert.deepEqual(versions('0.3.0', seenAtStart(null, false, '0.3.0')), [], 'a fresh install');
assert.deepEqual(versions('0.3.0', seenAtStart(null, true, '0.3.0')), ['0.3.0'], 'an update from a version that kept no record');
assert.deepEqual(versions('0.3.1', seenAtStart(null, true, '0.3.1')), ['0.3.1', '0.3.0'], 'and a second update without Got it');
assert.deepEqual(versions('0.3.0', seenAtStart('0.3.0', true, '0.3.0')), [], 'dismissed');
assert.deepEqual(versions('0.3.0', '0.2.5'), ['0.3.0'], 'an update');
assert.deepEqual(versions('0.3.1', '0.2.5'), ['0.3.1', '0.3.0'], 'skipped versions, newest first');
assert.deepEqual(unseen(changes, '0.3.1', '0.3.0'), [{ version: '0.3.1', lines: ['b'], thanks: ['someone, for b'] }]);
assert.deepEqual(unseen(changes, '0.3.0', '0.2.5')[0].thanks, [], 'no thanks is an empty list');
// The real notes keep the shape (RELEASING.md), and this version has its own.
const real = JSON.parse(readFileSync(new URL('../public/changes.json', import.meta.url), 'utf8'));
assert.deepEqual(problems(real), []);
const { version } = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8'));
assert.ok(real[version], `public/changes.json has no notes for ${version}`);
assert.equal(problems({ '0.3': ['old shape'], '1.0.0': { lines: [], extra: 1 } }).length, 6, 'a wrong shape is caught');
// The record, in a data folder whose helper folder isn't made yet.
const dir = mkdtempSync(path.join(os.tmpdir(), 'opensing-seen-')), file = path.join(dir, 'helper/seen-version.txt');
try {
  assert.equal(readSeen(file), null);
  writeSeen(file, '0.3.0');
  assert.equal(readSeen(file), '0.3.0');
} finally { rmSync(dir, { recursive: true, force: true }); }
console.log('What’s new check passed');
