// What's new after an update (app/changes.mjs): which versions' notes admin shows.
import assert from 'node:assert/strict';
import { unseen } from '../app/changes.mjs';

const changes = { '0.2.5': ['old'], '0.3.0': ['a'], '0.3.1': ['b'], '0.4.0': ['not out yet'] };
const versions = (current, seen) => unseen(changes, current, seen).map((n) => n.version);
// A fresh install never asks (main.mjs saves its version), so seen is set and equal: nothing.
assert.deepEqual(versions('0.3.0', '0.3.0'), [], 'dismissed, or a fresh install');
assert.deepEqual(versions('0.3.0', '0.2.5'), ['0.3.0'], 'an update');
assert.deepEqual(versions('0.3.0', null), ['0.3.0'], 'an update from a version that kept no record');
assert.deepEqual(versions('0.3.1', '0.2.5'), ['0.3.1', '0.3.0'], 'skipped versions, newest first');
assert.deepEqual(unseen(changes, '0.3.1', '0.3.0'), [{ version: '0.3.1', lines: ['b'] }]);
console.log('What’s new check passed');
