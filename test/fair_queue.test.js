import assert from 'node:assert/strict';
import fs from 'node:fs';
import { registerHooks } from 'node:module';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import test from 'node:test';

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === 'cloudflare:workers') return { url: 'node:cloudflare-workers-stub', shortCircuit: true };
    return nextResolve(specifier, context);
  },
  load(url, context, nextLoad) {
    if (url === 'node:cloudflare-workers-stub') {
      return { format: 'module', shortCircuit: true, source: 'export class DurableObject { constructor(ctx, env) { this.ctx = ctx; this.env = env; } }' };
    }
    if (url.endsWith('.json')) {
      const data = fs.readFileSync(new URL(url).pathname.replace(/^\/([A-Za-z]:)/, '$1'), 'utf8');
      const parsed = JSON.parse(data);
      const skip = new Set(['private', 'public', 'protected', 'default', 'class', 'export', 'import', 'package']);
      const named = parsed && typeof parsed === 'object' && !Array.isArray(parsed)
        ? Object.entries(parsed).filter(([k]) => /^[A-Za-z_$][\w$]*$/.test(k) && !skip.has(k)).map(([k, v]) => `export const ${k} = ${JSON.stringify(v)};`).join('\n')
        : '';
      return { format: 'module', shortCircuit: true, source: `export default ${data};\n${named}` };
    }
    return nextLoad(url, context);
  },
});

const { Party } = await import('../src/index.js');
const { ordered } = await import('../src/turns.js');

function createD1() {
  const db = new DatabaseSync(':memory:');
  for (const f of fs.readdirSync(path.resolve('migrations')).filter((x) => x.endsWith('.sql')).sort()) {
    db.exec(fs.readFileSync(path.join('migrations', f), 'utf8'));
  }
  return {
    prepare(sql) {
      let params = [];
      const stmt = {
        bind(...args) { params = args; return stmt; },
        async first() { return db.prepare(sql).get(...params) ?? null; },
        async all() { return { results: db.prepare(sql).all(...params) }; },
        async run() { return db.prepare(sql).run(...params); },
      };
      return stmt;
    },
  };
}

test('newcomer in active round goes ahead of current singer second song in that same round', async () => {
  const kv = new Map(), sockets = [];
  let pendingInit = Promise.resolve();
  const env = { DB: createD1(), AUDIO: { delete: async () => {} } };
  const party = new Party({
    storage: { kv: { get: (k) => kv.get(k), put: (k, v) => kv.set(k, v) }, setAlarm: async () => {}, deleteAlarm: async () => {} },
    blockConcurrencyWhile(fn) { pendingInit = Promise.resolve().then(fn); return pendingInit; },
    waitUntil() {},
    getWebSockets: () => sockets,
  }, env);
  await pendingInit;

  for (let i = 1; i <= 4; i++) {
    await env.DB.prepare('INSERT INTO songs (id, title, artist, duration, lyrics, stats) VALUES (?, ?, ?, 180, ?, ?)')
      .bind(`fFair00000${i}`, `Song ${i}`, `Artist ${i}`, 'cdg', '{}').run();
  }
  const admin = { readyState: 1, serializeAttachment() {}, deserializeAttachment: () => ({ role: 'admin' }), send() {}, close() {} };
  const sendAdmin = (m) => party.admin(admin, admin.deserializeAttachment(), m);

  await sendAdmin({ type: 'add', id: 'fFair000001', name: 'Alice' });
  await sendAdmin({ type: 'add', id: 'fFair000002', name: 'Bob' });
  await sendAdmin({ type: 'add', id: 'fFair000003', name: 'Alice' }); // r2
  await sendAdmin({ type: 'add', id: 'fFair000004', name: 'Bob' });   // r2
  party.s.current = ordered(party.s.queue)[0];
  party.s.queue = ordered(party.s.queue).slice(1);
  party.advance(true); // Bob(r1) is now current
  party.advance(true); // Alice(r2) is now current; Bob(r2) is in queue
  await sendAdmin({ type: 'add', id: 'fFair000001', name: 'Alice' }); // r3
  // Move Alice's r3 song to index 0 (beside Bob(r2)) so it joins active round 2 while Alice(r2) is singing.
  await sendAdmin({ type: 'move', qid: ordered(party.s.queue).at(-1).qid, to: 0 });
  assert.equal(ordered(party.s.queue)[0].round, 2);

  // Newcomer Dana joins in round 2 -> goes ahead of Alice's moved second song in round 2.
  await sendAdmin({ type: 'add', id: 'fFair000004', name: 'Dana' });
  const qView = ordered(party.s.queue);
  const danaIdx = qView.findIndex((q) => party.s.singers[q.gid].name === 'Dana');
  const aliceIdx = qView.findIndex((q) => party.s.singers[q.gid].name === 'Alice');
  assert.ok(danaIdx >= 0 && danaIdx < aliceIdx);
});
