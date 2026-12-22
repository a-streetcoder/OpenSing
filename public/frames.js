// An add-on's own page (helper/addons.py: opensing.page), in a frame it can't get out of. The server sends it with
// rules of its own (src/index.js, addonPage): no address of ours, so nothing stored here is in its reach, no link to
// the page around it, and no internet unless the add-on asked for it. It and this page talk in messages only: what is
// given here is all it knows of the party. OpenSing draws the title around it.
import { said, t } from './i18n.js';

const GAP = 500; // ms between two messages from one page
const PATIENCE = 20_000; // and how long it waits for an answer

// A page that opened this one could be sent messages by the frames in it: it is let go of.
window.opener = null;

// What a page is told about the party: what everybody at it can see.
const song = (q) => q && { title: q.title, artist: q.artist, singer: q.singer };
const told = (state, me) => ({ now: song(state.current) ?? null, playing: !!state.current && state.rest == null, next: state.queue.slice(0, 5).map(song), waiting: state.queue.length, ...(me && { me }) });

// box: where the frames go. where: whose pages these are. wrap(page, frame): what OpenSing draws around one.
export function addonPages({ box, where, send, wrap = (page, frame) => frame }) {
  const all = new Map(); // by add-on: { v, frame, node, ready, again, sent }
  const news = new Map(); // by add-on: what it last sent its pages
  const asked = new Map(); // by a number of ours: { p, n, timer }, a page's message waiting for its answer
  let party = null, drawn = '', count = 0;
  const post = (p, message) => p.ready && p.frame.contentWindow?.postMessage(message, '*'); // its address is no address, so none can be named
  const answer = (id, ok, data) => {
    const a = asked.get(id);
    if (!a) return;
    clearTimeout(a.timer);
    asked.delete(id);
    post(a.p, { type: 'answer', n: a.n, ok, data });
  };
  addEventListener('message', ({ source, data: m }) => {
    const [addon, p] = [...all].find(([, x]) => x.frame.contentWindow === source) ?? [];
    if (!p || !m || typeof m !== 'object') return;
    if (m.opensing === 'ready') {
      p.ready = true;
      clearInterval(p.again);
      post(p, { type: 'party', value: party });
      if (news.has(addon)) post(p, { type: 'data', value: news.get(addon) });
    } else if (m.opensing === 'send' && Number.isInteger(m.n)) {
      const no = (text) => post(p, { type: 'answer', n: m.n, ok: false, data: text });
      const now = Date.now();
      if (where === 'tv') return no(t('page.tvSends'));
      if (now - p.sent < GAP) return no(t('page.soon'));
      let size = Infinity;
      try { size = JSON.stringify(m.data ?? null).length; } catch { /* not something that can be sent */ }
      if (size > 4000) return no(t('page.tooMuch'));
      p.sent = now;
      const id = ++count;
      asked.set(id, { p, n: m.n, timer: setTimeout(() => answer(id, false, t('page.noAnswer')), PATIENCE) });
      if (send({ type: 'pageSend', addon, n: id, data: m.data ?? null }) === false) answer(id, false, t('page.offline'));
    }
  });
  return {
    // Every state from the party. A page is loaded again only when it changed itself, so a game isn't lost. A state
    // without a list of pages (the helper is starting) leaves them as they are.
    show(state, me) {
      const pages = state.pages?.filter((x) => x.where === where);
      if (pages) for (const [id, p] of all) if (!pages.some((x) => x.id === id && x.v === p.v)) {
        p.node.remove();
        clearInterval(p.again);
        all.delete(id);
        news.delete(id); // what the page before was told: its own comes after this
        for (const [n, a] of asked) if (a.p === p) { clearTimeout(a.timer); asked.delete(n); }
      }
      for (const page of pages ?? []) {
        const here = all.get(page.id);
        if (here) { // its title may be said in another language now
          here.frame.title = page.title;
          const title = here.node.querySelector?.('.pageTitle');
          if (title) title.textContent = page.title;
          continue;
        }
        const frame = document.createElement('iframe');
        frame.setAttribute('sandbox', 'allow-scripts');
        frame.title = page.title;
        frame.src = `/api/addon-page/${page.id}/${where}?t=${page.t}`;
        if (where !== 'tv') frame.style.height = `${page.height}px`;
        const node = wrap(page, frame);
        // One that never comes (asked for just as the helper went) is asked for again until it does.
        const again = setInterval(() => { frame.src = frame.src; }, 10_000);
        all.set(page.id, { v: page.v, frame, node, ready: false, again, sent: 0 });
        box.append(node);
      }
      box.hidden = !all.size;
      party = told(state, me);
      const now = JSON.stringify(party);
      if (now !== drawn) for (const p of all.values()) post(p, { type: 'party', value: party });
      drawn = now;
      return all.size;
    },
    // What else the party says about pages. Returns whether it was that.
    heard(m) {
      if (m.type === 'pageAnswer') { answer(m.n, m.ok, m.ok ? m.data : said(m.data)); return true; }
      if (m.type !== 'pageData') return false;
      if (m.where !== where) return true; // admin hears the TV's too: its preview is the TV page, connected as admin
      news.set(m.addon, m.data);
      if (all.has(m.addon)) post(all.get(m.addon), { type: 'data', value: m.data });
      return true;
    },
  };
}
