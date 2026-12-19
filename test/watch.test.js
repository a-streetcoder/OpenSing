// relay.mjs watch, against servers on this computer that answer slowly, hang, refuse, or die and come back deaf, with
// its times shortened: every 100 ms, a 400 ms timeout, deaf after 2.5 s of no answer while only slow.
import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { watch } from '../relay.mjs';

const times = { every: 100, timeout: 400, busy: 2500 };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// A server answering after `delay` ms, or never (Infinity). Its sockets are tracked so it can be killed outright.
async function server(delay, port = 0) {
  const sockets = new Set();
  const s = http.createServer((req, res) => { if (delay < Infinity) setTimeout(() => res.end('ok'), delay); });
  s.on('connection', (c) => { sockets.add(c); c.on('close', () => sockets.delete(c)); });
  await new Promise((r) => s.listen(port, '127.0.0.1', r));
  s.kill = () => new Promise((r) => { s.close(r); for (const c of sockets) c.destroy(); });
  return s;
}
// When deaf() was called, in ms from the start, or null within `ms`.
async function deafAfter(port, ms, during) {
  const t0 = Date.now();
  let at = null;
  watch(port, () => { at = Date.now() - t0; }, times);
  await during?.();
  while (at === null && Date.now() - t0 < ms) await sleep(20);
  return at;
}

test('a slow server is left alone, however long it stays slow', async () => {
  const s = await server(300); // slower than it is asked, within the timeout
  assert.equal(await deafAfter(s.address().port, 3000), null);
  await s.kill();
});

test('so is one slower than the timeout, as its late answers still count', async () => {
  const s = await server(600); // every answer after the 400 ms timeout, for longer than the busy time
  assert.equal(await deafAfter(s.address().port, 4000), null);
  await s.kill();
});

test('one that hangs is deaf, but only once it has been silent for the busy time', async () => {
  const s = await server(Infinity);
  const at = await deafAfter(s.address().port, 5000);
  assert.ok(at >= 2500 && at < 3500, `deaf after ${at} ms`);
  await s.kill();
});

test('nothing listening is deaf within a few tries', async () => {
  const s = await server(0), port = s.address().port;
  await s.kill();
  const at = await deafAfter(port, 3000);
  assert.ok(at !== null && at < 1000, `deaf after ${at} ms`);
});

// After it has answered, or before the first check: the watch holds a connection to it from the start.
for (const after of [300, 30]) {
  test(`a server that dies ${after} ms in and comes back deaf on the same port is noticed before the busy time`, async () => {
    const s = await server(0), port = s.address().port;
    let again;
    const at = await deafAfter(port, 4000, async () => {
      await sleep(after);
      await s.kill();
      again = await server(Infinity, port); // started again straight away, and deaf
    });
    assert.ok(at !== null && at < 2000, `deaf after ${at} ms`);
    await again.kill();
  });
}
