// What's new after an update: which versions' notes (public/changes.json) the host hasn't seen yet.
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';

// Whether version a (v1.2.3) is newer than b.
export const newer = (a, b) => {
  const [x, y] = [a, b].map((v) => v.replace(/^v/, '').split('.').map(Number));
  for (let i = 0; i < 3; i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0);
  return false;
};

// changes is { version: { lines: [...], thanks: [...] } } (the shape RELEASING.md and test/changes.check.mjs keep),
// current this version, seen the last one the host said Got it to. Newest first; none is [].
export const unseen = (changes, current, seen) => Object.keys(changes)
  .filter((v) => !newer(v, current) && newer(v, seen))
  .sort((a, b) => (newer(a, b) ? -1 : 1))
  .map((version) => ({ version, lines: changes[version].lines, thanks: changes[version].thanks ?? [] }));

// What is wrong with the notes' shape, as lines; [] when it is right. Each version (0.2.6) has lines, a list of short
// sentences for a host, and may have thanks, a list of "name, for what they did" for the release's contributors.
export const problems = (changes) => Object.entries(changes).flatMap(([v, n]) => {
  const list = (x) => Array.isArray(x) && x.length > 0 && x.every((l) => typeof l === 'string' && l.trim() && l.length <= 200);
  return [
    ...(/^\d+\.\d+\.\d+$/.test(v) ? [] : [`"${v}" is not a version like 0.2.6`]),
    ...(n && typeof n === 'object' && !Array.isArray(n) ? [] : [`${v}: must be { "lines": [...], "thanks": [...] }`]),
    ...(n && list(n.lines) ? [] : [`${v}: "lines" must be a list of sentences, each up to 200 characters`]),
    ...(!n || n.thanks === undefined || list(n.thanks) ? [] : [`${v}: "thanks", when there, must be a list of "name, for what they did"`]),
    ...Object.keys(n || {}).filter((k) => !['lines', 'thanks'].includes(k)).map((k) => `${v}: "${k}" is not part of the notes`),
  ];
});

// The record of the last version the host said Got it to: a file with the version in it. null when there's none.
export const readSeen = (file) => { try { return readFileSync(file, 'utf8').trim() || null; } catch { return null; } };
export const writeSeen = (file, version) => { mkdirSync(path.dirname(file), { recursive: true }); writeFileSync(file, version); };

// What to count as seen when the app starts. With no record, a fresh install (no helper's Python yet) has seen this
// version, so it shows nothing and starts the record. One with the Python came from 0.2.5 or older, the releases with
// no record, and stays so until Got it: updating twice without it still shows both.
export const seenAtStart = (record, hasPython, current) => record ?? (hasPython ? '0.2.5' : current);
