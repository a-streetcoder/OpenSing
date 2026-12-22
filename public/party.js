// Shared by the phone, admin and TV pages.
import { builtIn, said, t } from './i18n.js';

export const GELS = [
  { get name() { return t('colour.coral'); }, c: '#ff8463', deep: '#5a1a10', pale: '#ffe3da' },
  { get name() { return t('colour.turquoise'); }, c: '#38c7d4', deep: '#06414a', pale: '#d8f7fa' },
  { get name() { return t('colour.amber'); }, c: '#f5b82e', deep: '#4b3300', pale: '#fff0c9' },
  { get name() { return t('colour.green'); }, c: '#7bcb5b', deep: '#1d4415', pale: '#e2f8d8' },
  { get name() { return t('colour.pink'); }, c: '#f28bc0', deep: '#561037', pale: '#ffe0f0' },
  { get name() { return t('colour.blue'); }, c: '#8fb4ff', deep: '#15306e', pale: '#e2ebff' },
];

// Add-ons may bring more colours (the party's state lists them, in an order that never changes). They join the list
// here, on every page, so a singer's colour means the same everywhere. True if any were new.
export function moreGels(list) {
  let grew = false;
  for (const g of list ?? []) if (!GELS.slice(6).some((x) => x.name === g.name)) { GELS.push(g); grew = true; }
  return grew;
}

// The second singer in a duet is blue or amber, whichever is easier to tell apart, including for colour-blind guests.
export const second = (colour) => GELS[[5, 2, 5, 5, 2, 2][colour] ?? 5].c;

// A duet's singers, and when they change: [[seconds, [0], [1] or [0, 1]], ...]. Each change lasts until the next one.
// ponytail: both voices are in one recording, so this goes line by line and can't separate lines they sing together.
// Make a recording for each singer if that's ever needed.
export function voices(lines) {
  const from = (l) => Math.max(0, l.t - 0.1); // just before the first word
  const times = [...new Set(lines.flatMap((l) => [from(l), l.e]))].sort((a, b) => a - b);
  return times.flatMap((time) => {
    const now = lines.filter((l) => from(l) <= time && time < l.e);
    // A line that's shared (2) or has no label counts as both.
    return now.length ? [[time, [0, 1].filter((n) => now.some((l) => l.who !== 1 - n))]] : [];
  });
}

// The lead tracks' volumes (0 to 1) at pos seconds into the song, as the TV plays them. Not a duet (no parts): the lead
// at its slider. A duet goes line by line: the lead at the slider of whoever sings, or where both sing and the song has
// a track for each (split), those two at their sliders and the lead silent. The helper's voice mix does the same for
// outputs (song_gains); test/duet-gains.json checks both.
export function leadGains(parts, split, set, pos) {
  if (!parts.length) return { lead: set.lead / 100, lead1: 0, lead2: 0 };
  const who = parts[Math.max(0, parts.filter(([t]) => t <= pos).length - 1)][1];
  if (split && who.length > 1) return { lead: 0, lead1: set.lead1 / 100, lead2: set.lead2 / 100 };
  return { lead: Math.max(...who.map((n) => set[`lead${n + 1}`])) / 100, lead1: 0, lead2: 0 };
}

export const $ = (id) => document.getElementById(id);

// Saved in this browser. In a private window it may only last until reload.
export const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* not saved */ } },
};

export function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (text != null) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}

export function button(text, onclick, label) {
  const b = el('button', text);
  b.type = 'button';
  b.onclick = onclick;
  if (label) b.setAttribute('aria-label', label);
  return b;
}

export const mins = (s) => `${Math.floor(Math.round(s) / 60)}:${String(Math.round(s) % 60).padStart(2, '0')}`;

// The host key and join address arrive after #, so they never reach the server's logs. They're then removed from
// the address bar. This browser remembers the key, so it's only needed once. The join address can change each time
// OpenSing starts, so only this window and the TV window that admin opens keep it.
export function hostLink() {
  const link = new URLSearchParams(location.hash.slice(1));
  if (link.get('key')) store.set('hostKey', link.get('key'));
  if (link.get('join')) sessionStorage.setItem('join', link.get('join'));
  if (link.size) history.replaceState(null, '', location.pathname);
  // fresh: the app has just opened, so admin asks whether to carry on the last session. Not after a reload.
  return { key: link.get('key') || store.get('hostKey') || '', joinAt: sessionStorage.getItem('join') || location.host, fresh: link.get('fresh') === '1' };
}

// Connects with the host key, asking for it first if needed.
export function unlock(form, key, start) {
  const ask = () => { form.hidden = false; form.querySelector('input').focus(); };
  form.onsubmit = (e) => {
    e.preventDefault();
    const input = form.querySelector('input');
    store.set('hostKey', input.value.trim());
    input.value = '';
    location.reload();
  };
  if (key) start(); else ask();
  return () => { store.set('hostKey', ''); ask(); }; // call this if the key is refused
}

// Ignores capitals, accents and apostrophes, so "perche" finds "perché".
const plain = (s) => s.normalize('NFD').replace(/[\p{M}'’]/gu, '').toLowerCase();

// The songs with every word in their title or artist. Accents and capitals don't matter.
export function matching(songs, text) {
  const words = plain(text).split(/\s+/).filter(Boolean);
  return songs.filter((s) => words.every((w) => plain(`${s.title} ${s.artist}`).includes(w)));
}

// External search results, without the saved songs already listed above them.
export function versions(songs, text, items) {
  const hits = matching(songs, text);
  return {
    title: hits.length ? t('songs.others') : t('songs.external'),
    none: hits.length ? t('songs.others.none') : t('songs.external.none'),
    items: items.filter((x) => !hits.some((s) => s.id === x.id)),
  };
}

// The saved songs, filtered by the chosen list. If there's a search box, they're also filtered as you type.
// The lists come with the party's updates, so call setLists with each one.
// auth: the headers that let this page load the songs (the host key, or a guest's session code).
// none(text, first): what to say when no saved song matches (first: none saved yet), and what to try. Only name a
// button the page shows.
export const listName = (l) => (l.id.startsWith('chart') ? builtIn('list', l.name) : l.name); // a chart keeps its id when the host renames it
export function songList({ input, chips, list, row, failed, auth, none: noSongs }) {
  const all = { songs: [], lists: [], chosen: '', show, load, setLists, choose };
  let sig = '';
  function choose(id) {
    all.chosen = id;
    show();
  }
  function show() {
    const text = input?.value.trim() ?? '';
    const picked = all.lists.find((l) => l.id === all.chosen);
    const from = !text && picked ? picked.songs.map((id) => all.songs.find((s) => s.id === id)).filter(Boolean) : all.songs;
    const hits = matching(from, text);
    chips.hidden = !!text || !all.lists.length;
    chips.replaceChildren(...[{ id: '', name: t('songs.all') }, ...all.lists].map((l) => {
      const b = button(listName(l), () => { choose(l.id); chips.querySelector('[aria-pressed="true"]').focus(); });
      b.setAttribute('aria-pressed', l.id === (picked?.id ?? ''));
      return b;
    }));
    const none = picked && !text ? (picked.songs.length ? t('songs.list.waiting')
      : picked.id.startsWith('pack-') ? t('songs.list.pack') : t('songs.list.empty'))
      : noSongs(text, !all.songs.length);
    list.replaceChildren(...(hits.length ? hits.map(row) : [el('li', none, 'note')]));
  }
  // Only redraws when the lists have changed, because party updates arrive often.
  function setLists(lists = []) {
    const next = JSON.stringify(lists);
    if (next === sig) return;
    sig = next;
    all.lists = lists;
    if (!lists.some((l) => l.id === all.chosen)) all.chosen = ''; // the list chosen is gone
    show();
  }
  async function load() {
    try {
      const songs = await fetch('/api/songs', { headers: auth() });
      if (!songs.ok) throw new Error();
      all.songs = (await songs.json()).sort((a, b) => a.title.localeCompare(b.title));
      show();
    } catch { failed(t('songs.broken')); }
  }
  input?.addEventListener('input', show);
  return all;
}

export function status(q) {
  if (!q.job) return t('job.ready');
  if (q.job.stage === 'failed') return q.job.error || t('job.failed');
  if (q.job.stage === 'working') return q.job.step || t('job.working');
  return t('job.waiting');
}

// Stays connected, and says hello again after every reconnect.
export function connect(hello, onMessage, onLink) {
  let ws, closed = false, timer = null;
  let wait = 500, lost = null, state = '';
  const open = () => {
    clearTimeout(timer);
    timer = null;
    ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/party`);
    ws.onopen = () => {
      wait = 500;
      lost = null;
      ws.send(JSON.stringify({ type: 'hello', ...hello() }));
      onLink(true);
    };
    // OpenSing's own messages come as { code, ... }: said here, so a page only sees words. What an add-on and its own
    // page tell each other ('pageData', 'pageAnswer') is theirs, and stays as it is.
    ws.onmessage = ({ data }) => {
      if (data.startsWith('{"type":"state"')) state = data;
      onMessage(data.startsWith('{"type":"page') ? JSON.parse(data) : JSON.parse(data, (_, v) => said(v)));
    };
    ws.onclose = (e) => {
      // Wrong host key, another page took over, a guest not let in, or a new session started: this connection is
      // finished, so waking the phone or getting back online mustn't open it again either.
      if ([4000, 4001, 4002, 4003].includes(e.code)) end();
      onLink(false, e.code);
      if (closed) return;
      clearTimeout(timer);
      // The server is on the local network, and a restart is back within seconds (#179): every second at most for the
      // first 20 s, then every few. Spread out, so a room of phones that lost it together don't all come back at once.
      lost ??= Date.now();
      timer = setTimeout(open, wait * (0.5 + Math.random() / 2));
      wait = Math.min(wait * 2, Date.now() - lost < 20_000 ? 1000 : 4000);
    };
  };
  // A phone that slept or lost its signal may be waiting seconds for the next try: try again now.
  // Only once the old socket has closed: one that is open or still connecting (a slow phone) is left alone, and so is
  // one that is closing, because its close may be "another page took over", which ends this connection for good.
  const reconnect = () => {
    if (closed || ws.readyState !== WebSocket.CLOSED) return;
    wait = 500;
    open();
  };
  const onWake = () => { if (document.visibilityState === 'visible') reconnect(); };
  const end = () => {
    closed = true;
    clearTimeout(timer);
    document.removeEventListener('visibilitychange', onWake);
    removeEventListener('online', reconnect);
  };
  document.addEventListener('visibilitychange', onWake);
  addEventListener('online', reconnect);
  open();
  return {
    send(msg) {
      if (ws.readyState !== WebSocket.OPEN) return false;
      ws.send(JSON.stringify(msg));
      return true;
    },
    reconnect,
    again(take = onMessage) { if (state) take(JSON.parse(state, (_, v) => said(v))); }, // the last state once more: the page's language changed
    close() {
      end();
      ws.close();
    },
  };
}
