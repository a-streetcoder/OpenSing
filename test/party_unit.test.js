import assert from 'node:assert/strict';
import fs from 'node:fs';
import { registerHooks } from 'node:module';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { DatabaseSync } from 'node:sqlite';
import test from 'node:test';

// Stub cloudflare:workers DurableObject and JSON imports so src/index.js runs directly in Node.
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === 'cloudflare:workers') {
      return { url: 'node:cloudflare-workers-stub', shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
  load(url, context, nextLoad) {
    if (url === 'node:cloudflare-workers-stub') {
      return {
        format: 'module',
        shortCircuit: true,
        source: 'export class DurableObject { constructor(ctx, env) { this.ctx = ctx; this.env = env; } }',
      };
    }
    if (url.endsWith('.json')) {
      const filePath = new URL(url).pathname.replace(/^\/([A-Za-z]:)/, '$1');
      const data = fs.readFileSync(filePath, 'utf8');
      const parsed = JSON.parse(data);
      const skip = new Set(['private', 'public', 'protected', 'default', 'class', 'export', 'import', 'package', 'interface', 'implements', 'static', 'yield', 'await', 'enum']);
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
const { matching, versions } = await import('../public/party.js');

function createD1() {
  const db = new DatabaseSync(':memory:');
  const migDir = path.resolve('migrations');
  for (const file of fs.readdirSync(migDir).filter((f) => f.endsWith('.sql')).sort()) {
    db.exec(fs.readFileSync(path.join(migDir, file), 'utf8'));
  }
  return {
    raw: db,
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

function createSocket(attachment = {}) {
  let att = { ...attachment };
  const sent = [];
  const closed = [];
  return {
    readyState: 1,
    sent,
    closed,
    serializeAttachment(next) { att = next; },
    deserializeAttachment() { return att; },
    send(raw) { sent.push(JSON.parse(raw)); },
    close(code, reason) { closed.push({ code, reason }); },
    last(type) { return [...sent].reverse().find((m) => m.type === type); },
  };
}

async function createParty(seedState = null) {
  const kv = new Map();
  if (seedState) kv.set('state', seedState);
  const sockets = [];
  let pendingInit = Promise.resolve();
  const ctx = {
    storage: {
      kv: {
        get: (k) => kv.get(k),
        put: (k, v) => kv.set(k, v),
      },
      setAlarm: async () => {},
      deleteAlarm: async () => {},
    },
    blockConcurrencyWhile(fn) {
      pendingInit = Promise.resolve().then(fn);
      return pendingInit;
    },
    waitUntil() {},
    getWebSockets: () => sockets,
    acceptWebSocket(ws) { sockets.push(ws); },
  };
  const env = { DB: createD1(), AUDIO: { delete: async () => {} } };
  const party = new Party(ctx, env);
  await pendingInit;
  return { party, env, sockets, kv };
}

async function insertSong(env, id, title, artist, lyrics = 'cdg', duration = 180, stats = '{}') {
  await env.DB.prepare('INSERT INTO songs (id, title, artist, duration, lyrics, stats) VALUES (?, ?, ?, ?, ?, ?)').bind(id, title, artist, duration, lyrics, stats).run();
}

test('hello allows guest join and reconnects with same gid', async () => {
  const { party, sockets } = await createParty();
  const code = party.s.session.code;

  const ws1 = createSocket({ ip: '1.1.1.1' });
  sockets.push(ws1);
  await party.hello(ws1, { role: 'guest', gid: 'guest-aaaaaaaaaaaa0001', name: 'Bill', code });
  assert.equal(ws1.closed.length, 0);
  assert.equal(party.s.singers['guest-aaaaaaaaaaaa0001']?.name, 'Bill');

  // Same guest reconnecting with same gid succeeds and preserves singer entry.
  const ws1b = createSocket({ ip: '1.1.1.1' });
  sockets.push(ws1b);
  await party.hello(ws1b, { role: 'guest', gid: 'guest-aaaaaaaaaaaa0001', name: 'Bill', code });
  assert.equal(ws1b.closed.length, 0);
  assert.equal(party.s.singers['guest-aaaaaaaaaaaa0001']?.name, 'Bill');
});

test('wrong session code refuses guest and locks out after repeated failures', async () => {
  const { party, sockets } = await createParty();
  for (let i = 0; i < 6; i++) {
    const ws = createSocket({ ip: '9.9.9.9' });
    sockets.push(ws);
    await party.hello(ws, { role: 'guest', gid: `guest-wrong000000000${i}`, name: `User${i}`, code: 'WRONG' });
    assert.equal(ws.closed[0]?.code, 4002);
  }
  const locked = createSocket({ ip: '9.9.9.9' });
  sockets.push(locked);
  await party.hello(locked, { role: 'guest', gid: 'guest-wrong0000000099', name: 'ValidUser', code: party.s.session.code });
  assert.equal(locked.closed[0]?.code, 4002);
  assert.match(locked.last('refused')?.text ?? '', /Too many wrong codes/i);
});

test('move reorders queue and editList manages custom lists', async () => {
  const { party, env, sockets } = await createParty();
  await insertSong(env, 'fMove000001', 'First Song', 'Artist A', 'cdg', 180);
  await insertSong(env, 'fMove000002', 'Second Song', 'Artist B', 'cdg', 180);
  await insertSong(env, 'fMove000003', 'Third Song', 'Artist C', 'cdg', 180);
  const admin = createSocket({ role: 'admin' });
  sockets.push(admin);
  const sendAdmin = (m) => party.admin(admin, admin.deserializeAttachment(), m);

  await sendAdmin({ type: 'add', id: 'fMove000001', name: 'Bill' });
  await sendAdmin({ type: 'add', id: 'fMove000002', name: 'Sam' });
  await sendAdmin({ type: 'add', id: 'fMove000003', name: 'Joe' });
  // Current song is First Song; move Third Song to index 0 ahead of Second Song.
  const thirdQid = party.s.queue.find((x) => x.title === 'Third Song').qid;
  await sendAdmin({ type: 'move', qid: thirdQid, to: 0 });
  const q = ordered(party.s.queue);
  assert.equal(q[0].qid, thirdQid);
  assert.equal(q[0].title, 'Third Song');

  // Custom list lifecycle.
  await sendAdmin({ type: 'list', op: 'create', name: 'Party Hits', song: 'fMove000001' });
  const created = party.s.lists.at(-1);
  assert.equal(created.name, 'Party Hits');
  assert.deepEqual(created.songs, ['fMove000001']);
  await sendAdmin({ type: 'list', op: 'rename', id: created.id, name: 'Late Night' });
  assert.equal(created.name, 'Late Night');
  await sendAdmin({ type: 'list', op: 'hide', id: created.id, hidden: true });
  assert.equal(created.hidden, true);
  await sendAdmin({ type: 'list', op: 'delete', id: created.id });
  assert.equal(party.s.lists.some((l) => l.id === created.id), false);
});

test('inline scripts in public HTML pages have valid JavaScript syntax', () => {
  for (const page of ['public/admin.html', 'public/index.html', 'public/tv.html', 'public/cast.html']) {
    if (!fs.existsSync(page)) continue;
    const html = fs.readFileSync(page, 'utf8');
    const scripts = [...html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/gi)].map((m) => m[1]);
    for (const s of scripts) {
      execFileSync(process.execPath, ['--input-type=module', '--check'], { input: s, stdio: 'pipe' });
    }
  }
});

test('guest request flow: ask mode, approve, decline, MAX_WAITING, and ownership', async () => {
  const { party, env, sockets } = await createParty();
  for (let i = 1; i <= 6; i++) {
    await insertSong(env, `fReq000000${i}`, `Song ${i}`, `Artist ${i}`, 'cdg', 180);
  }
  const admin = createSocket({ role: 'admin' });
  const g1 = createSocket({ ip: '1.1.1.1' });
  const g2 = createSocket({ ip: '2.2.2.2' });
  sockets.push(admin, g1, g2);
  const code = party.s.session.code;

  await party.hello(g1, { role: 'guest', gid: 'guest-req11111111111', name: 'Alice', code });
  await party.hello(g2, { role: 'guest', gid: 'guest-req22222222222', name: 'Bob', code });
  const sendAdmin = (m) => party.admin(admin, admin.deserializeAttachment(), m);
  const sendG1 = (m) => party.guest(g1, g1.deserializeAttachment(), m);
  const sendG2 = (m) => party.guest(g2, g2.deserializeAttachment(), m);

  // Set requests to 'ask'.
  await sendAdmin({ type: 'set', requests: 'ask' });
  await sendG1({ type: 'add', id: 'fReq0000001' });
  await sendG1({ type: 'add', id: 'fReq0000002' });
  assert.equal(party.s.pending.length, 2);
  assert.equal(party.s.queue.length, 0);

  // Approve first, decline second.
  await sendAdmin({ type: 'approve', qid: party.s.pending[0].qid });
  assert.equal(party.s.queue.length, 1);
  assert.equal(party.s.pending.length, 1);
  await sendAdmin({ type: 'decline', qid: party.s.pending[0].qid });
  assert.equal(party.s.pending.length, 0);

  // Add 4 more to hit MAX_WAITING = 5, then 6th is rejected.
  for (let i = 2; i <= 5; i++) await sendG1({ type: 'add', id: `fReq000000${i}` });
  assert.equal(party.s.queue.length + party.s.pending.length, 5);
  await sendG1({ type: 'add', id: 'fReq0000006' });
  assert.match(g1.last('error')?.text ?? '', /up to 5 songs/i);

  // Bob cannot remove Alice's song; Alice can.
  const aliceQid = party.s.queue[0].qid;
  await sendG2({ type: 'remove', qid: aliceQid });
  assert.equal(party.s.queue.some((q) => q.qid === aliceQid), true);
  await sendG1({ type: 'remove', qid: aliceQid });
  assert.equal(party.s.queue.some((q) => q.qid === aliceQid), false);
});

test('set validates ranges/choices and remote admin cannot change restricted settings', async () => {
  const { party, sockets } = await createParty();
  const admin = createSocket({ role: 'admin' });
  const remoteAdmin = createSocket({ role: 'admin', remote: true });
  sockets.push(admin, remoteAdmin);

  await party.admin(admin, admin.deserializeAttachment(), {
    type: 'set',
    volume: 999,
    gap: -10,
    requests: 'invalid_choice',
    folder: 'C:\\Music\nC:\\Music\nD:\\More',
  });
  assert.equal(party.s.set.volume, 100);
  assert.equal(party.s.set.gap, 0);
  assert.equal(party.s.set.requests, 'open');
  assert.equal(party.s.set.folder, 'C:\\Music\nD:\\More');

  // Remote admin can adjust volume/requests, but not folder.
  await party.admin(remoteAdmin, remoteAdmin.deserializeAttachment(), {
    type: 'set',
    volume: 75,
    folder: 'Z:\\Blocked',
    requests: 'closed',
  });
  assert.equal(party.s.set.volume, 75);
  assert.equal(party.s.set.folder, 'C:\\Music\nD:\\More');
  assert.equal(party.s.set.requests, 'closed');
});

test('make and unmake manage wishes and skip already-saved songs', async () => {
  const { party, env, sockets } = await createParty();
  await insertSong(env, 'fSavedWish1', 'Already Saved', 'Artist', 'cdg', 180);
  const admin = createSocket({ role: 'admin' });
  sockets.push(admin);
  const sendAdmin = (m) => party.admin(admin, admin.deserializeAttachment(), m);

  await sendAdmin({
    type: 'make',
    items: [
      { id: 'fSavedWish1', title: 'Already Saved', artist: 'Artist' },
      { id: 'ytWish00001', title: 'New Wish', artist: 'Someone' },
    ],
  });
  assert.equal(party.s.wishes.length, 1);
  assert.equal(party.s.wishes[0].song, 'ytWish00001');
  assert.equal(party.s.jobs['ytWish00001']?.stage, 'waiting');

  await sendAdmin({ type: 'unmake', id: 'ytWish00001' });
  assert.equal(party.s.wishes.length, 0);
});

test('fair queue scenarios: stacking, newcomers, same-round current, settle on remove, and late return', async () => {
  const { party, env, sockets } = await createParty();
  for (let i = 1; i <= 10; i++) {
    await insertSong(env, `fFair0000${String(i).padStart(2, '0')}`, `Song ${i}`, `Artist ${i}`, 'cdg', 180);
  }
  const admin = createSocket({ role: 'admin' });
  sockets.push(admin);
  const sendAdmin = (m) => party.admin(admin, admin.deserializeAttachment(), m);
  const namesInQueue = () => ordered(party.s.queue).map((q) => `${party.s.singers[q.gid].name}(r${q.round})`);

  // Scenario 1: Alice stacks 3 songs (first starts singing), then newcomer Bob joins ahead of Alice's r2 & r3.
  await sendAdmin({ type: 'add', id: 'fFair000001', name: 'Alice' });
  party.s.current = party.s.queue.shift(); // Alice r1 is now singing
  await sendAdmin({ type: 'add', id: 'fFair000002', name: 'Alice' });
  await sendAdmin({ type: 'add', id: 'fFair000003', name: 'Alice' });
  await sendAdmin({ type: 'add', id: 'fFair000004', name: 'Bob' });
  assert.deepEqual(namesInQueue(), ['Bob(r1)', 'Alice(r2)', 'Alice(r3)']);

  // Scenario 2 & 3: Bob stacks r2 & r3; Alice's earlier r2 & r3 stay ahead of Bob's r2 & r3 by round & seq.
  await sendAdmin({ type: 'add', id: 'fFair000005', name: 'Bob' });
  await sendAdmin({ type: 'add', id: 'fFair000006', name: 'Bob' });
  assert.deepEqual(namesInQueue(), ['Bob(r1)', 'Alice(r2)', 'Bob(r2)', 'Alice(r3)', 'Bob(r3)']);

  // Advance so Bob(r1) is current, then Charlie joins with 2 songs -> Charlie gets r1 (ahead of r2!) then r2 (after Alice & Bob's r2).
  party.advance(true);
  assert.equal(party.s.singers[party.s.current.gid].name, 'Bob');
  await sendAdmin({ type: 'add', id: 'fFair000007', name: 'Charlie' });
  await sendAdmin({ type: 'add', id: 'fFair000008', name: 'Charlie' });
  assert.deepEqual(namesInQueue(), ['Charlie(r1)', 'Alice(r2)', 'Bob(r2)', 'Charlie(r2)', 'Alice(r3)', 'Bob(r3)']);

  // Scenario 4: A moved song joins the round it lands in (round 2) and keeps its moved order ahead of later additions in that round.
  party.advance(true); // Charlie(r1) is current
  const charlieR2 = ordered(party.s.queue).find((q) => party.s.singers[q.gid].name === 'Charlie').qid;
  await sendAdmin({ type: 'move', qid: charlieR2, to: 0 });
  assert.equal(ordered(party.s.queue)[0].round, 2);
  party.advance(true); // Charlie(r2) is current
  await sendAdmin({ type: 'add', id: 'fFair000009', name: 'Charlie' }); // r3
  await sendAdmin({ type: 'move', qid: ordered(party.s.queue).at(-1).qid, to: 0 });
  assert.equal(ordered(party.s.queue)[0].round, 2);
  await sendAdmin({ type: 'add', id: 'fFair000010', name: 'Dana' });
  const qView = ordered(party.s.queue);
  const danaIdx = qView.findIndex((q) => party.s.singers[q.gid].name === 'Dana');
  const aliceR3Idx = qView.findIndex((q) => party.s.singers[q.gid].name === 'Alice' && q.round === 3);
  assert.ok(danaIdx >= 0 && danaIdx < aliceR3Idx, `Expected Dana(r2) before Alice(r3), got ${namesInQueue().join(', ')}`);

  // Scenario 5: Removing a singer's queued song settles their `last` round so re-adding doesn't skip a round.
  const aliceR3 = party.s.queue.find((q) => party.s.singers[q.gid].name === 'Alice' && q.round === 3);
  await sendAdmin({ type: 'remove', qid: aliceR3.qid });
  const aliceGid = aliceR3.gid;
  assert.equal(party.s.singers[aliceGid].last, 2);
  await sendAdmin({ type: 'add', id: 'fFair000001', name: 'Alice' });
  const aliceReadded = party.s.queue.findLast((q) => q.gid === aliceGid);
  assert.equal(aliceReadded.round, 3);

  // Scenario 6: Singer who hasn't sung since round 1 returns in round 5 -> joins round 5, not round 2.
  party.s.current.round = 5;
  await sendAdmin({ type: 'add', id: 'fFair000002', name: 'Latecomer' });
  const late = party.s.queue.findLast((q) => q.gid === party.s.singers[q.gid] && party.s.singers[q.gid].name === 'Latecomer')
    ?? party.s.queue.findLast((q) => party.s.singers[q.gid].name === 'Latecomer');
  assert.equal(late.round, 5);
});

test('party.js matching and versions filter by title and artist', () => {
  const songs = [
    { id: '1', title: 'Café Racer', artist: 'Artist A' },
    { id: '2', title: 'Midnight', artist: 'Artist B' },
  ];
  assert.deepEqual(matching(songs, 'cafe').map((s) => s.id), ['1']);
  assert.deepEqual(matching(songs, 'artist b').map((s) => s.id), ['2']);
  const ext = versions(songs, 'cafe', [{ id: '1' }, { id: '3' }]);
  assert.equal(ext.title, 'Other versions');
  assert.deepEqual(ext.items, [{ id: '3' }]);
});
