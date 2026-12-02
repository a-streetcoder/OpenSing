import test from 'node:test';
import assert from 'node:assert/strict';
import { roundFor, ordered, nextReady, move } from '../src/turns.js';
import { voices } from '../public/party.js';

test('a newcomer sings before anyone gets a second turn', () => {
  const last = {};
  const q = [];
  for (const s of ['A', 'A', 'B', 'B', 'C']) {
    last[s] = roundFor(1, last[s]);
    q.push({ qid: q.length + 1, s, round: last[s] });
  }
  assert.equal(ordered(q).map((x) => x.s).join(''), 'ABCAB');
  assert.equal(roundFor(5), 5);
});

test('songs being made are passed over but keep their place', () => {
  const q = [
    { qid: 1, round: 1, song: 'making' },
    { qid: 2, round: 1, song: 'ready' },
  ];
  assert.equal(nextReady(q, { making: {} }).song, 'ready');
  assert.equal(nextReady(q, {}).song, 'making');
  assert.equal(nextReady([q[0]], { making: {} }), undefined);
});

test('a moved song joins the round it lands in, so turns stay fair', () => {
  const q = [1, 1, 2, 2].map((round, i) => ({ qid: i + 1, round }));
  const show = (list) => ordered(list).map((x) => `${x.qid}r${x.round}`).join(' ');
  assert.equal(show(move(q, 4, 0)), '4r1 1r1 2r1 3r2');
  assert.equal(show(move(q, 1, 3)), '2r1 3r2 4r2 1r2');
  assert.equal(show([...move(q, 4, 0), { qid: 5, round: 1 }]), '4r1 1r1 2r1 5r1 3r2');
  assert.equal(show(move(q, 1, 99)), '2r1 3r2 4r2 1r2');
  assert.equal(show(move(q, 9, 0)), show(q));
});

test('a duet’s volume follows who is singing', () => {
  const lines = [{ t: 1, e: 3, who: 0 }, { t: 3, e: 5, who: 1 }, { t: 4, e: 6, who: 0 }, { t: 8, e: 9, who: 2 }, { t: 10, e: 11 }];
  const at = (time) => voices(lines).filter(([t]) => t <= time).at(-1)[1];
  assert.deepEqual([1, 3.1, 4.5, 5.5, 7, 8.5, 10.5].map(at), [[0], [1], [0, 1], [0], [0], [0, 1], [0, 1]]);
});
