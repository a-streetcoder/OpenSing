// What's new after an update: which versions' notes (public/changes.json) the host hasn't seen yet.

// Whether version a (v1.2.3) is newer than b.
export const newer = (a, b) => {
  const [x, y] = [a, b].map((v) => v.replace(/^v/, '').split('.').map(Number));
  for (let i = 0; i < 3; i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0);
  return false;
};

// changes is { version: [lines] }, current this version, seen the last one the host said Got it to. seen null is an
// update from a version that kept no record (0.2.5 and older): only this version's notes. Newest first; none is [].
export const unseen = (changes, current, seen) => Object.keys(changes)
  .filter((v) => !newer(v, current) && (seen ? newer(v, seen) : v === current))
  .sort((a, b) => (newer(a, b) ? -1 : 1))
  .map((version) => ({ version, lines: changes[version] }));
