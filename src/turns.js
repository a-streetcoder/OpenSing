// Fair turns: one song per singer per round. A newcomer joins the current round.
export const roundFor = (nowRound, lastRound = 0) => Math.max(nowRound, lastRound + 1);
// Within a round, songs keep the queue's own order, so the host can change it.
export const ordered = (queue) => [...queue].sort((a, b) => a.round - b.round);
// Songs still being made keep their place; the first ready one plays.
export const nextReady = (queue, jobs) => ordered(queue).find((q) => !jobs[q.song] || jobs[q.song].remake);

// The host moves a song. It joins the round it lands in, so new requests still get fair turns around it.
export function move(queue, qid, to) {
  const list = ordered(queue);
  const from = list.findIndex((q) => q.qid === qid);
  if (from < 0 || !Number.isInteger(to)) return list;
  const [q] = list.splice(from, 1);
  const at = Math.max(0, Math.min(to, list.length));
  list.splice(at, 0, { ...q, round: (list[at - 1] ?? list[at] ?? q).round });
  return list;
}

// Two songs change places (an add-on's opensing.swap_queue), each taking the other's round, so a second turn moved
// forward doesn't jump a newcomer's first.
export function swap(queue, a, b) {
  const list = ordered(queue), i = list.findIndex((q) => q.qid === a), j = list.findIndex((q) => q.qid === b);
  if (i < 0 || j < 0 || i === j) return list;
  [list[i], list[j]] = [{ ...list[j], round: list[i].round }, { ...list[i], round: list[j].round }];
  return list;
}
