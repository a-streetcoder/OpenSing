import test from 'node:test';
import assert from 'node:assert/strict';
import { roundFor, ordered, nextReady, move, swap } from '../src/turns.js';
import { readFileSync } from 'node:fs';
import { voices, leadGains } from '../public/party.js';
import { cdg } from '../public/cdg.js';

test('the TV sets a duet’s lead volumes line by line, as the voice mix does for outputs (test/duet-gains.json)', () => {
  const { set, songs } = JSON.parse(readFileSync(new URL('./duet-gains.json', import.meta.url), 'utf8'));
  for (const { lines, cases } of songs) {
    const parts = lines.some((l) => l.who !== undefined) ? voices(lines) : []; // as player.js does
    for (const { pos, split, ...want } of cases) assert.deepEqual(leadGains(parts, split, set, pos), want, `at ${pos} s${split ? ', split' : ''}`);
  }
});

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
  assert.equal(nextReady(q, { making: { remake: true } }).song, 'making');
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

test('two swapped songs trade places and rounds', () => {
  const q = [1, 1, 2, 2].map((round, i) => ({ qid: i + 1, round }));
  const show = (list) => ordered(list).map((x) => `${x.qid}r${x.round}`).join(' ');
  assert.equal(show(swap(q, 1, 4)), '4r1 2r1 3r2 1r2');
  assert.equal(show(swap(q, 4, 1)), '4r1 2r1 3r2 1r2', 'either way round');
  assert.equal(show(swap(q, 2, 3)), '1r1 3r1 2r2 4r2');
  assert.equal(show(swap(q, 3, 4)), '1r1 2r1 4r2 3r2', 'the rounds stay where they were');
  assert.equal(show([...swap(q, 1, 4), { qid: 5, round: 1 }]), '4r1 2r1 5r1 3r2 1r2', 'new requests still get fair turns');
  assert.equal(show(swap(q, 1, 9)), show(q));
  assert.equal(show(swap(q, 2, 2)), show(q));
});

test('a duet’s volume follows who is singing', () => {
  const lines = [{ t: 1, e: 3, who: 0 }, { t: 3, e: 5, who: 1 }, { t: 4, e: 6, who: 0 }, { t: 8, e: 9, who: 2 }, { t: 10, e: 11 }];
  const at = (time) => voices(lines).filter(([t]) => t <= time).at(-1)[1];
  assert.deepEqual([1, 3.1, 4.5, 5.5, 7, 8.5, 10.5].map(at), [[0], [1], [0, 1], [0], [0], [0, 1], [0, 1]]);
});

// One CD+G instruction: 24 bytes, with its 16 bytes of data from the fifth.
const packet = (what, data) => { const p = new Uint8Array(24); p[0] = 9; p[1] = what; p.set(data, 4); return p; };
const join = (...ps) => { const all = new Uint8Array(ps.length * 24); ps.forEach((p, i) => all.set(p, i * 24)); return all; };

test('a CD+G file paints its colours, tiles and scrolls at the right moment', () => {
  const colours = packet(30, [0x3c, 0x00, 0x03, 0x30, 0x00, 0x0f]); // 0 red, 1 green, 2 blue
  const blue = packet(1, [2, 0]); // the whole screen in colour 2
  const tile = packet(6, [0, 1, 1, 2, 0x20, ...Array(11).fill(0)]); // row 1, column 2: its first pixel is colour 1
  const flip = packet(38, [0, 1, 1, 2, 0x20, ...Array(11).fill(0)]); // the same again, XORed: 1 ^ 1 = 0
  const right = packet(20, [2, 0x10, 0]); // one tile to the right, the gap in colour 2
  const g = cdg(join(colours, blue, tile, flip, right));
  const pixel = (image, x, y) => [...image.subarray((y * 300 + x) * 4, (y * 300 + x) * 4 + 3)];
  const at = (n) => g.at(n / 300 + 0.001);
  assert.deepEqual(pixel(at(2), 150, 100), [0, 0, 255], 'blue everywhere');
  assert.equal(at(2), null, 'nothing new: no picture');
  let image = at(3);
  assert.deepEqual(pixel(image, 12, 12), [0, 255, 0], 'the tile’s first pixel is green');
  assert.deepEqual(pixel(image, 13, 12), [255, 0, 0], 'and the rest of it red');
  assert.deepEqual(pixel(at(4), 12, 12), [255, 0, 0], 'XOR with the same colour turns it off');
  image = at(5);
  assert.deepEqual(pixel(image, 18, 12), [255, 0, 0], 'the tile moved a tile to the right');
  assert.deepEqual(pixel(image, 0, 100), [0, 0, 255], 'and the gap is blue');
  assert.deepEqual(pixel(at(3), 12, 12), [0, 255, 0], 'going back paints it again from the start');
});
