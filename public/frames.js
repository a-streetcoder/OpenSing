// An add-on's own page (helper/addons.py: opensing.page), in a frame it can't get out of. The server sends it with
// rules of its own (src/index.js, addonPage): no address of ours, so nothing stored here is in its reach, no link to
// the page around it, and no internet unless the add-on asked for it. It and this page talk in messages only: what is
// given here is all it knows of the party. OpenSing draws the title around it.
const GAP = 500; // ms between two messages from one page, so a busy game can't use up its guest's own

// What a page is told about the party: what everybody at it can see.
const song = (q) => q && { title: q.title, artist: q.artist, singer: q.singer };
const told = (state, me) => ({ now: song(state.current) ?? null, playing: !!state.current && state.rest == null, next: state.queue.slice(0, 5).map(song), waiting: state.queue.length, ...(me && { me }) });

// box: where the frames go. where: whose pages these are. wrap(page, frame): what OpenSing draws around one.
export function addonPages({ box, where, send, wrap = (page, frame) => frame }) {
  const all = new Map(); // by add-on: { v, frame, node, ready, asked, sent }
  let party = null, drawn = '';
  const post = (p, message) => p.ready && p.frame.contentWindow?.postMessage(message, '*'); // its address is no address, so none can be named
  addEventListener('message', ({ source, data: m }) => {
    const [addon, p] = [...all].find(([, x]) => x.frame.contentWindow === source) ?? [];
    if (!p || !m || typeof m !== 'object') return;
    const now = Date.now();
    if (m.opensing === 'ready') {
      p.ready = true;
      post(p, { type: 'party', value: party });
      if (now - p.asked > 2000) { p.asked = now; send({ type: 'pageReady', addon }); } // what the add-on last sent its pages
    } else if (m.opensing === 'send' && Number.isInteger(m.n)) {
      const no = (text) => post(p, { type: 'answer', n: m.n, ok: false, data: text });
      let size = Infinity;
      try { size = JSON.stringify(m.data ?? null).length; } catch { /* not something that can be sent */ }
      if (where === 'tv') return no('A page on the TV can’t send.');
      if (size > 4000) return no('Too much to send.');
      if (now - p.sent < GAP) return no('Too fast. Wait half a second.');
      p.sent = now;
      if (send({ type: 'pageSend', addon, n: m.n, data: m.data ?? null }) === false) no('Not connected.');
    }
  });
  return {
    // Every state from the party. A page is loaded again only when it changed itself, so a game isn't lost.
    show(state, me) {
      const pages = (state.pages ?? []).filter((x) => x.where === where);
      for (const [id, p] of all) if (!pages.some((x) => x.id === id && x.v === p.v)) { p.node.remove(); all.delete(id); }
      for (const page of pages) {
        if (all.has(page.id)) continue;
        const frame = document.createElement('iframe');
        frame.setAttribute('sandbox', 'allow-scripts');
        frame.title = page.title;
        frame.src = `/api/addon-page/${page.id}/${where}?v=${page.v}`;
        if (where !== 'tv') frame.style.height = `${page.height}px`;
        const node = wrap(page, frame);
        all.set(page.id, { v: page.v, frame, node, ready: false, asked: 0, sent: 0 });
        box.append(node);
      }
      box.hidden = !pages.length;
      party = told(state, me);
      const now = JSON.stringify(party);
      if (now !== drawn) for (const p of all.values()) post(p, { type: 'party', value: party });
      drawn = now;
      return pages.length;
    },
    // What else the party says about pages. Returns whether it was for one.
    heard(m) {
      const p = all.get(m.addon);
      if (m.type === 'pageData') { if (p) post(p, { type: 'data', value: m.data }); return true; }
      if (m.type === 'pageAnswer') { if (p) post(p, { type: 'answer', n: m.n, ok: m.ok, data: m.data }); return true; }
      return false;
    },
  };
}
