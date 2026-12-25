import { DurableObject } from 'cloudflare:workers';
import { roundFor, ordered, nextReady, move, swap } from './turns.js';
import CHARTS from './lists.json';
import { version as VERSION } from '../package.json';

const ID = /^[\w-]{11}$/;
const FOLDER_BROWSE = '-folder'; // the music folder among the stores to browse (helper/library.py BROWSE_ID)
const FILES = {
  'backing.m4a': 'audio/mp4',
  'lead.m4a': 'audio/mp4',
  'lead1.m4a': 'audio/mp4',
  'lead2.m4a': 'audio/mp4',
  'bvox.m4a': 'audio/mp4', // backing vocals; older songs and some duets don't have it
  'lyrics.json': 'application/json',
  'video.mp4': 'video/mp4', // a karaoke video's picture, without its sound
  'graphics.cdg': 'application/octet-stream', // a karaoke disc's own lyric pictures (CD+G), for a song added from one
  original: 'application/octet-stream',
  upload: 'application/octet-stream',
  'words.txt': 'text/plain; charset=utf-8', // the words a song came with (a file type's), for Make again
};
const MAX_WORDS = 2000 * (500 * 4 + 1); // bytes in a words.txt: 2,000 lines of 500 characters (helper.py WORDS_BYTES)
// Music an add-on plays between songs (opensing.break_music): the kinds it may be, and how big (helper/addons.py MUSIC_MOST).
const MUSIC = { mp3: 'audio/mpeg', m4a: 'audio/mp4', ogg: 'audio/ogg', wav: 'audio/wav', flac: 'audio/flac' };
const MAX_MUSIC = 50 * 1024 * 1024;
// An add-on's effect on one song (opensing.song_effect): the files of a render, kept at
// songs/<id>/fx/<add-on>/<version>/<audio revision>/<choice>/ (the revision goes up each time the song's audio is replaced).
// done is written last, so a render with it is whole and can be used again.
const FX_FILES = { 'backing.m4a': 'audio/mp4', 'lead.m4a': 'audio/mp4', 'bvox.m4a': 'audio/mp4', 'lead1.m4a': 'audio/mp4', 'lead2.m4a': 'audio/mp4', done: 'text/plain' };
// A label made safe for a path: letters and digits stay, every other byte of it is ~ and two hex digits ("+2" is ~2b2).
const pathSafe = (s) => [...new TextEncoder().encode(s)].map((b) => (/[A-Za-z0-9]/.test(String.fromCharCode(b)) ? String.fromCharCode(b) : `~${b.toString(16).padStart(2, '0')}`)).join('') || '~';
// Text cleaned as clean() does, but cut by code point, as the helper cuts it (addons.py), so both agree on a label.
const cleanPoints = (v, n) => Array.from(clean(v, 1000)).slice(0, n).join('').trimEnd();
const COLOURS = 6;
const MAX_WAITING = 5; // per guest
const GATE_MS = 3000; // how long add-ons' request gates have to answer, before the request goes to the host (helper/addons.py GATE_SECONDS)
const MAX_WISHES = 500;
const MAX_LISTS = 50;
const MAX_LIST_SONGS = 500;
const MAX_HISTORY = 50; // songs sung, skipped or removed, newest first
// What the host can change. Numbers are [lowest, highest], and lists are the allowed choices.
// lead is for one singer. lead1 and lead2 are for the two singers in a duet.
// gap is the break between songs in seconds, when they start automatically. screenDelay shows the words on TV pages
// that much later or earlier, in ms, for a TV that shows the picture late, like a Chromecast.
const RANGES = { lead: [0, 100], lead1: [0, 100], lead2: [0, 100], bvox: [0, 100], volume: [0, 100], sync: [-500, 500], gap: [0, 600], screenDelay: [0, 3000] };
// How songs are made (helper/make.py MODES, #94): the default for every new song. Fast for a new install.
const MODES = ['standard', 'fast', 'ultra'];
const isLanguage = (c) => typeof c === 'string' && /^[a-zA-Z0-9]{2,8}(-[a-zA-Z0-9]{1,8}){0,3}$/.test(c); // its code: it, zh-Hans, pt-BR
const CHOICES = { requests: ['open', 'ask', 'closed'], auto: [true, false], hold: [true, false], out: ['computer', 'tv'], maker: ['computer'], banana: [true, false], mode: MODES };
const DEFAULTS = { lead: 15, lead1: 15, lead2: 15, bvox: 100, volume: 100, sync: 0, gap: 60, screenDelay: 0, requests: 'open', auto: true, hold: false, out: 'computer', maker: 'computer', folder: '', language: '', banana: false, mode: 'fast' };
// OpenSing turns the host's own audio files into karaoke songs. Searching elsewhere (the banana) is a secret: hidden
// everywhere until the host unlocks it in Settings, and only there if the helper has the add-on.
const PHASES = ['locked', 'idle', 'loading', 'playing', 'paused', 'error'];
// What the helper's add-ons say about themselves, for their cards in Settings (helper/addons.py report): passed on
// to admin as it is, unless it's too much. Admin shows it as text only.
const addons = (all) => {
  try { return all && typeof all === 'object' && JSON.stringify(all).length < 40_000 ? all : {}; } catch { return {}; }
};
// A choice an add-on offers: what it is told, and the words people see, which may be in any language. One that is only
// words is both.
const choices = (all, most, long, words = clean) => {
  const seen = new Set();
  return (Array.isArray(all) ? all : []).slice(0, most).map((c) => {
    const value = words(typeof c === 'string' ? c : c?.value, typeof c === 'string' ? long : Math.max(long, 30));
    return { value, label: typeof c?.label === 'object' ? theirs(c.label, long) || words(value, long) : words(typeof c === 'string' ? c : c?.label, long) || words(value, long) };
  }).filter((c) => c.value && !seen.has(c.value) && seen.add(c.value));
};
// What add-ons put on the guests' phones (helper/addons.py: opensing.guest_card): a title, a note, a few fields and
// buttons each. Only text gets through, and little of it. most: a phone has room for four, the host's Live tab for more.
const guestCards = (cards, most = 4) => (Array.isArray(cards) ? cards : []).slice(0, most).filter((c) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(c?.id)).map((c) => ({
  id: c.id, ...(typeof c.pin === 'string' && c.pin && { pin: c.pin.slice(0, 64) }), title: theirs(c.title, 40) || c.id, note: theirs(c.note, 300), ...(['on', 'off'].includes(c.on) && { on: c.on }), // on: a host card's switch, as its add-on last said
  fields: (Array.isArray(c.fields) ? c.fields : []).slice(0, 6).filter((f) => /^[a-z0-9_-]{1,30}$/i.test(f?.name)).map((f) => ({
    name: f.name, label: theirs(f.label, 60) || f.name, placeholder: theirs(f.placeholder, 60), kind: f.kind === 'choice' ? 'choice' : 'text',
    options: choices(f.options, 12, 60) })),
  actions: (Array.isArray(c.actions) ? c.actions : []).slice(0, 4).filter((a) => /^[a-z0-9-]{1,30}$/.test(a?.name)).map((a) => ({ name: a.name, label: theirs(a.label, 30) || (['on', 'off'].includes(a.switch) ? '' : a.name), primary: a.primary === true, ...(['on', 'off'].includes(a.switch) ? { switch: a.switch, active: a.active === true } : {}) })),
}));
// A card with a PIN (pin: a mark of which one it has now, never the PIN) shows its title and note only, until this
// guest has typed it (singers[gid].opened).
const isOpen = (c, singer) => !c.pin || singer?.opened?.[c.id] === c.pin;
// A guest as add-ons know them: an id that is theirs for the whole party (not the key their phone holds), so "one vote
// each" can be counted even when two guests share a name.
const guestId = (gid) => { let h = 5381; for (const c of String(gid)) h = ((h * 33) ^ c.charCodeAt(0)) >>> 0; return `g${h.toString(36)}`; };
const clean = (v, n) => (typeof v === 'string' ? v.replace(/\s+/g, ' ').trim().slice(0, n) : '');
// Words for people from the helper or the player: an add-on's are text; OpenSing's own are a key of
// public/i18n/en.json with its values, { code, ... }, as the party's own are, and each page says them in its language.
// Why the TV took an add-on's look off (tv.html checkLook).
const LOOK_OFF = { hid: { code: 'look.hid' }, small: { code: 'look.small' }, covered: { code: 'look.covered' }, tiny: { code: 'look.tiny' } };
// One of an add-on's own (opensing.text) brings its English, and goes with the most characters there is room for.
const isTheirs = (v) => typeof v?.code === 'string' && /^addon\.[a-z0-9-]{1,40}\.[\w.]{1,60}$/.test(v.code) && typeof v.en === 'string' && !!v.en;
const theirs = (v, n) => (v && typeof v === 'object' && !isTheirs(v) ? '' : said(v, n)); // where only an add-on speaks: never a sentence of OpenSing's
const said = (v, n) => {
  if (!v || typeof v !== 'object') return clean(v, n);
  const its = isTheirs(v);
  if (!its && (typeof v.code !== 'string' || !/^[a-zA-Z0-9.]{1,60}$/.test(v.code))) return '';
  const values = Object.entries(v).filter(([k, x]) => !['code', 'en', 'most', 'lines'].includes(k) && /^\w{1,20}$/.test(k) && (typeof x === 'string' || Number.isFinite(x) || isTheirs(x))).slice(0, 5);
  return { code: v.code, ...(its && { en: v.en.slice(0, 500), most: n }), ...Object.fromEntries(values.map(([k, x]) => [k, typeof x === 'number' ? x : said(x, 150)])) };
};
// A saved song's names, however they came: made here, from a store, or changed by an add-on (opensing.update_song).
const names = (title, artist) => ({ title: clean(title, 150), artist: clean(artist, 100) });
// A colour someone chose, or undefined.
const chosen = (v, more = 0) => (Number.isInteger(v) && v >= 0 && v < COLOURS + more ? v : undefined); // more: colours add-ons brought
// A session's code: what the host chose, as capitals and digits. Guests may type it in any case, with spaces.
const CODE = /^[A-Z0-9]{4,12}$/;
const codeOf = (v) => (typeof v === 'string' ? v.toUpperCase().replace(/[^A-Z0-9]/g, '') : '');
// Suggested codes skip letters and digits that look alike (0 and O, 1 and I).
const newCode = () => [...crypto.getRandomValues(new Uint8Array(6))].map((b) => 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'[b % 32]).join('');
// Guests can see and remove songs they're singing (gid) and songs they added for someone else (by).
const belongs = (q, gid) => !!gid && (q.gid === gid || q.by === gid);

// An add-on's own page (opensing.page), as its frame gets it. The rules go with it, so they hold however it is opened:
// no address of its own (so nothing this site stores is in its reach), and nothing loaded or reached but what it brings.
// An add-on allowed the internet reaches secure addresses elsewhere, for data and pictures.
// The script before it is all it has to talk with: opensing.on("party" | "data", f) and opensing.send(data).
const PAGE_ID = /^[a-z0-9][a-z0-9-]{0,39}$/;
const PAGE_WHERE = ['tv', 'guests', 'host'];
// What a page and its add-on may say to each other: JSON, not long, and not nested so deep that reading it fails.
const flat = (v, room = 20) => typeof v !== 'object' || v === null || (room > 0 && Object.values(v).every((x) => flat(x, room - 1)));
const pageSays = (v) => flat(v) && JSON.stringify(v).length <= 4000;
const PAGE_SENDS = 60; // messages a phone's add-on pages may send in BURST_MS, apart from the guest's own
const pageRules = (net) => `sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:${net ? ' https:' : ''}; font-src data:${net ? ' https:' : ''}; media-src data: blob:${net ? ' https:' : ''}; connect-src ${net ? 'https: wss:' : "'none'"}; form-action 'none'; base-uri 'none'; frame-ancestors 'self'`;
const PAGE_START = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><style>:root { color-scheme: dark; } body { margin: 0; color: #eef5f2; font: 16px/1.4 "Segoe UI", system-ui, sans-serif; }</style><script>
(() => {
  for (const x of ['RTCPeerConnection', 'webkitRTCPeerConnection']) delete window[x]; // calls between browsers aren't held by the rules
  const told = { party: [], data: [] }, last = {}, waiting = {};
  let n = 0;
  addEventListener('message', ({ source, data: m }) => {
    if (source !== parent || !m) return;
    if (m.type === 'answer') { waiting[m.n]?.[m.ok ? 0 : 1](m.ok ? m.data : new Error(m.data)); delete waiting[m.n]; }
    else if (told[m.type]) { last[m.type] = m.value; for (const f of told[m.type]) f(m.value); }
  });
  window.opensing = {
    on(what, f) { told[what].push(f); if (what in last) f(last[what]); },
    send: (data) => new Promise((ok, no) => { waiting[++n] = [ok, no]; parent.postMessage({ opensing: 'send', n, data }, '*'); }),
  };
  parent.postMessage({ opensing: 'ready' }, '*');
})();
</script>
`;

// Where a request came from. The relay in front (relay.mjs) sets this to the device's real address, so it can be
// trusted: only this computer may use the host key, even if another device has it.
const LOOPBACK = new Set(['127.0.0.1', '::1']);
// Someone who came in through the door for add-ons' ways in (start.mjs, relay.mjs): a guest from beyond the Wi-Fi. They
// can be a guest and nothing else: not admin, not even with the password for admin on another device, and not a TV.
const outside = (ip) => String(ip ?? '').startsWith('outside');
const fromHere = (request) => LOOPBACK.has(request.headers.get('CF-Connecting-IP'));
const TRIES = 5; // wrong codes allowed from one device...
const TRIES_MS = 10 * 60_000; // ...in this long
const BURST = 30; // messages a guest's page may send...
const BURST_MS = 10_000; // ...in this long

// Admin on another device (the host's phone): off until the host turns it on in Settings and sets a password of
// their own. It only gets the live controls below; the host key itself still only works on this computer.
const REMOTE_TYPES = new Set(['search', 'next', 'play', 'restart', 'moreTime', 'seek', 'set', 'move', 'remove', 'add', 'again', 'approve', 'decline', 'files', 'hostPress', 'songPress', 'stopMusic', 'answerMove', 'fx']);
const REMOTE_SET = new Set(['type', 'volume', 'lead', 'lead1', 'lead2', 'bvox', 'sync', 'gap', 'screenDelay', 'requests', 'auto']);
// ponytail: one salted SHA-256, because it's only reachable on the host's Wi-Fi and wrong tries are limited per device.
// Use PBKDF2 if this password is ever accepted from the internet.
const digest = async (salt, password) => [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`${salt}:${password}`)))].map((b) => b.toString(16).padStart(2, '0')).join('');

async function isHost(env, key) {
  if (!env.HOST_KEY || typeof key !== 'string') return false;
  const hash = (s) => crypto.subtle.digest('SHA-256', new TextEncoder().encode(s));
  return crypto.subtle.timingSafeEqual(await hash(key), await hash(env.HOST_KEY));
}

// Keep each D1 read small while returning the whole list. The id breaks ties between recordings of the same song.
async function readSongs(db, columns) {
  const pageSize = 250, songs = [];
  let last;
  for (;;) {
    const after = last ? 'WHERE (artist, title, id) > (?, ?, ?)' : '';
    const query = db.prepare(`SELECT ${columns} FROM songs ${after} ORDER BY artist, title, id LIMIT ${pageSize}`);
    const { results } = await (last ? query.bind(last.artist, last.title, last.id) : query).all();
    songs.push(...results);
    if (results.length < pageSize) return songs;
    last = results.at(-1);
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname === '/api/party') {
      if (request.headers.get('Upgrade') !== 'websocket') return new Response('Expected WebSocket', { status: 426 });
      // Browsers always send Origin on a WebSocket. Refuse other sites; the helper sends none.
      const origin = request.headers.get('Origin');
      // The same host is enough: through an add-on's way in the page may be https while this server is plain http.
      const from = (() => { try { return new URL(origin).host; } catch { return ''; } })();
      if (origin && from !== url.host) return new Response('Wrong origin', { status: 403 });
      // ponytail: one party. Use a room code as the name when several hosts need it.
      return env.PARTY.getByName('main').fetch(request);
    }

    if (url.pathname === '/api/pause-on-launch' && request.method === 'POST') {
      const key = request.headers.get('Authorization')?.replace(/^Bearer /, '');
      if (!fromHere(request) || !(await isHost(env, key))) return new Response('Unauthorized', { status: 401 });
      await env.PARTY.getByName('main').pauseOnLaunch();
      return Response.json({ ok: true });
    }

    if (url.pathname === '/api/songs' && request.method === 'GET') {
      // For the host, and for guests with this session's code.
      const key = request.headers.get('Authorization')?.replace(/^Bearer /, '');
      const party = env.PARTY.getByName('main'), ip = request.headers.get('CF-Connecting-IP');
      const host = fromHere(request) ? await isHost(env, key) : !outside(ip) && (await party.remoteOk(key, ip));
      if (!host && !(await party.codeOk(request.headers.get('X-Session-Code'), ip))) {
        return new Response('Session code needed', { status: 401 });
      }
      // ?full=1, for the host (and so for add-ons): also when each was made, and how.
      // For the host, each song also says whether it was made the old way: by an earlier generation of song making
      // than the helper's now (helper/make.py MAKER). Songs made before that was written down count as old, unless
      // they wrote their models down, which only the newest of them did. Karaoke files and videos aren't made at all.
      const full = host && url.searchParams.get('full') === '1';
      const results = await readSongs(env.DB, `id, title, artist, duration, lyrics${host ? ', made_at, stats' : ''}`);
      if (!host) return Response.json(results);
      const now = await party.makerNow();
      return Response.json(results.map(({ made_at, stats: text, ...r }) => {
        let stats = {};
        try { stats = JSON.parse(text); } catch { /* none */ }
        const old = !!now && !['cdg', 'video'].includes(r.lyrics) && !(stats.maker >= now) && !(stats.maker === undefined && stats.models);
        const duet = stats.duet === true; // make.py's checks: the singers were told apart
        // How it was made (#94): its mode, or 'old' if it was made before modes. None for a karaoke file or video, or a
        // song an add-on separated (no models of ours). Only with its models: prototype songs had a mode of another kind.
        const mode = ['cdg', 'video'].includes(r.lyrics) || stats.models?.length === 0 ? undefined
          : MODES.includes(stats.mode) && Array.isArray(stats.models) ? stats.mode : 'old';
        return full ? { ...r, made_at, stats, old, ...(duet && { duet }), ...(mode && { mode }) }
          : { ...r, ...(old && { old }), ...(duet && { duet }), ...(mode && { mode }) };
      }));
    }

    // opensing.update_song(): the helper changes a saved song's names. 404: no such song; 400: no title once cleaned.
    const named = url.pathname.match(/^\/api\/songs\/([\w-]{11})$/);
    if (named && request.method === 'POST') {
      const key = request.headers.get('Authorization')?.replace(/^Bearer /, '');
      if (!fromHere(request) || !(await isHost(env, key))) return new Response('Unauthorized', { status: 401 });
      const body = await request.json().catch(() => ({}));
      const status = await env.PARTY.getByName('main').rename(named[1], body?.title, body?.artist);
      return new Response(null, { status });
    }

    // opensing.move_queue() / swap_queue(): an add-on of the helper's moves songs waiting, or asks the host to.
    // 200 with a line for its log; 403: no such add-on is on; 404: no such song waiting; 400: no such place.
    const moving = url.pathname.match(/^\/api\/queue\/([a-z0-9][a-z0-9-]{0,39})$/);
    if (moving && request.method === 'POST') {
      const key = request.headers.get('Authorization')?.replace(/^Bearer /, '');
      if (!fromHere(request) || !(await isHost(env, key))) return new Response('Unauthorized', { status: 401 });
      const body = await request.json().catch(() => ({}));
      const { status, line } = await env.PARTY.getByName('main').moveFor(moving[1], body ?? {});
      return status === 200 ? Response.json({ line }) : new Response(null, { status });
    }

    // opensing.page(): an add-on's own page, for the frame it is shown in (public/frames.js). No key: it holds nothing
    // of the party, and guests' phones ask for it too.
    // Its address has a word only the pages it is for are told (?t=), so a guest can't open the host's.
    const page = url.pathname.match(/^\/api\/addon-page\/([a-z0-9][a-z0-9-]{0,39})\/(tv|guests|host)$/);
    if (page) {
      if (request.method !== 'GET') return new Response('Method not allowed', { status: 405 });
      const got = await env.PARTY.getByName('main').addonPage(page[1], page[2], url.searchParams.get('t'));
      if (!got) return new Response('Not found', { status: 404 });
      return new Response(PAGE_START + got.html, { headers: { 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': pageRules(got.internet), 'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff', 'X-DNS-Prefetch-Control': 'off' } });
    }

    // The languages of the host's language packs, and one's texts. For anyone: a guest reads them before joining.
    const language = url.pathname.match(/^\/api\/languages(?:\/([a-zA-Z0-9-]{2,40}))?$/);
    if (language) {
      if (request.method !== 'GET') return new Response('Method not allowed', { status: 405 });
      const got = await env.PARTY.getByName('main').languages(language[1]);
      return got ? Response.json(got, { headers: { 'Cache-Control': 'no-store' } }) : new Response('Not found', { status: 404 });
    }

    // opensing.break_music(): the helper puts in an add-on's music, one file per add-on, replaced each time. The page
    // playing the sound gets it as it gets a song's audio: from this computer, with the host key.
    const music = url.pathname.match(/^\/api\/break-music\/([a-z0-9][a-z0-9-]{0,39})$/);
    if (music) {
      if (!fromHere(request)) return new Response('Only from the host’s computer', { status: 403 });
      const key = request.headers.get('Authorization')?.replace(/^Bearer /, '');
      if (!(await isHost(env, key))) return new Response('Host key needed', { status: 401 });
      const path = `addons/${music[1]}/break-music`;
      if (request.method === 'PUT') {
        const type = MUSIC[url.searchParams.get('type')], size = request.headers.get('Content-Length');
        if (!type) return new Response('Not music OpenSing plays', { status: 415 });
        // For the break on now only: a slow upload from one that has ended mustn't replace what this one plays.
        const brk = await env.PARTY.getByName('main').breakOn();
        if (brk === null || url.searchParams.get('break') !== String(brk)) return new Response('Not between songs', { status: 409 });
        if (!request.body || !(size !== null && Number(size) <= MAX_MUSIC)) return new Response('Too big', { status: 413 });
        await env.AUDIO.put(path, request.body, { httpMetadata: { contentType: type } });
        return new Response(null, { status: 204 });
      }
      if (request.method === 'GET') {
        const object = await env.AUDIO.get(path);
        if (!object) return new Response('Not found', { status: 404 });
        return new Response(object.body, { headers: { 'Content-Type': object.httpMetadata?.contentType ?? 'application/octet-stream', 'Cache-Control': 'private, no-store' } });
      }
      return new Response('Method not allowed', { status: 405 });
    }

    // opensing.song_effect(): the helper puts in a song's tracks with an add-on's effect on them (<add-on>/<version>/<revision>/<choice>,
    // as the party named them), and the page playing the sound gets them as it gets a song's audio.
    const fx = url.pathname.match(/^\/api\/fx\/([\w-]{11})\/([a-z0-9][a-z0-9-]{0,39}\/[A-Za-z0-9~]{1,240}\/\d{1,9}\/[A-Za-z0-9~]{1,360})\/([\w.]+)$/);
    if (fx) {
      if (!Object.hasOwn(FX_FILES, fx[3])) return new Response('Not found', { status: 404 });
      if (!fromHere(request)) return new Response('Only from the host’s computer', { status: 403 });
      const key = request.headers.get('Authorization')?.replace(/^Bearer /, '');
      if (!(await isHost(env, key))) return new Response('Host key needed', { status: 401 });
      const path = `songs/${fx[1]}/fx/${fx[2]}/${fx[3]}`;
      if (request.method === 'PUT') {
        if (!request.body) return new Response('Empty file', { status: 400 });
        await env.AUDIO.put(path, request.body, { httpMetadata: { contentType: FX_FILES[fx[3]] } });
        return new Response(null, { status: 204 });
      }
      if (request.method === 'GET') {
        const object = await env.AUDIO.get(path);
        if (!object) return new Response('Not found', { status: 404 });
        return new Response(object.body, { headers: { 'Content-Type': FX_FILES[fx[3]], 'Cache-Control': 'private, no-store' } });
      }
      return new Response('Method not allowed', { status: 405 });
    }

    const file = url.pathname.match(/^\/api\/files\/([^/]+)\/([^/]+)$/);
    if (file) {
      const [, id, name] = file;
      if (!ID.test(id) || !Object.hasOwn(FILES, name)) return new Response('Not found', { status: 404 });
      if (!fromHere(request)) return new Response('Only from the host’s computer', { status: 403 });
      const key = request.headers.get('Authorization')?.replace(/^Bearer /, '');
      if (!(await isHost(env, key))) return new Response('Host key needed', { status: 401 });
      const path = `songs/${id}/${name}`;
      if (request.method === 'PUT') {
        if (!request.body) return new Response('Empty file', { status: 400 });
        const size = request.headers.get('Content-Length');
        if (name === 'words.txt' && !(size !== null && Number(size) <= MAX_WORDS)) return new Response('Too big', { status: 413 });
        await env.AUDIO.put(path, request.body, { httpMetadata: { contentType: FILES[name] } });
        return new Response(null, { status: 204 });
      }
      if (request.method === 'DELETE') {
        await env.AUDIO.delete(path);
        return new Response(null, { status: 204 });
      }
      if (request.method === 'GET') {
        const object = await env.AUDIO.get(path);
        if (!object) return new Response('Not found', { status: 404 });
        return new Response(object.body, {
          headers: {
            'Content-Type': FILES[name],
            'Cache-Control': 'private, no-store',
            ...(object.httpEtag && { ETag: object.httpEtag }),
          },
        });
      }
      return new Response('Method not allowed', { status: 405 });
    }
    return new Response('Not found', { status: 404 });
  },
};

// Seconds spent so far, not a time of day, because the pages' clocks can be wrong.
const jobView = (job) => job && { stage: job.stage, step: job.step, at: job.step?.code, error: job.error, here: job.here, duet: job.duet, mode: job.mode, took: job.stage === 'working' && job.started ? (Date.now() - job.started) / 1000 : undefined };

export class Party extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    // jobs holds only songs that aren't ready: { stage: waiting|working|failed, step, error, upload }
    // pending: requests the host hasn't answered. wishes: songs to make and save without anyone singing them.
    // take goes up each time a song should start from the beginning, so the TV knows when to load it.
    // rest: the current song hasn't started yet. It starts at { until }, or when the host says if that's null.
    // between: a break, from a song ending until the next one starts: { id, stopped (the host stopped music in it), next (the qid add-ons were told is up next) }.
    // music: an add-on's, playing in it.
    // gating: guests' requests waiting for add-ons' request gates, each until a time; then they go to the host (alarm).
    // proposals: moves add-ons asked the host for (opensing.move_queue with ask): { pid, addon, qid, to } or { ..., with }.
    this.s = {
      seq: 0, current: null, queue: [], singers: {}, jobs: {}, pending: [], wishes: [], playing: false, take: 0, rest: null, resumePos: 0,
      ...ctx.storage.kv.get('state'),
    };
    this.lastPosSave = 0;
    // A party from before modes keeps Standard, the models it has, until the host chooses: admin tells it once that
    // Fast is the new default (#95).
    const before = ctx.storage.kv.get('state') && !this.s.set?.mode;
    if (before) this.s.fastNotice = true;
    this.s.set = { ...DEFAULTS, ...(before && { mode: 'standard' }), ...this.s.set };
    this.s.history ??= [];
    // The session guests join with its code. When requests are closed, only guests who have already joined get back in.
    this.s.session ??= { code: newCode(), started: Date.now() };
    // Song lists that admin and guests can filter by. The first ones are the country charts.
    this.s.lists ??= Object.entries(CHARTS).map(([name, songs], n) => ({ id: `chart${n}`, name, songs, hidden: false }));
  }

  // For the song list, which guests may only load with the code. Wrong codes count towards the device's limit.
  codeOk(code, ip) {
    if (this.blocked(ip)) return false;
    const ok = codeOf(code) === this.s.session.code;
    if (!ok) this.wrong(ip);
    return ok;
  }

  // The id of the break between songs on now, or null.
  breakOn() {
    return this.s.between?.id ?? null;
  }

  // The generation of song making the helper has now; the last one known while the helper is off.
  makerNow() {
    return this.s.maker ?? 0;
  }

  // The password for admin on another device. Wrong ones count towards the device's limit, like wrong codes.
  async remoteOk(password, ip) {
    const r = this.s.remote;
    if (!r?.on || typeof password !== 'string' || !password || this.blocked(ip)) return false;
    const text = new TextEncoder();
    const ok = crypto.subtle.timingSafeEqual(text.encode(await digest(r.salt, password)), text.encode(r.hash));
    if (!ok) this.wrong(ip);
    return ok;
  }

  // Wrong codes from each device in the last TRIES_MS. After TRIES of them, it waits until the oldest is that old.
  // ponytail: kept in memory, so restarting OpenSing forgets them; store them if that ever matters.
  wrong(ip) {
    this.tries ??= new Map();
    this.tries.set(ip, [...(this.tries.get(ip) ?? []), Date.now()]);
  }
  blocked(ip) {
    const recent = (this.tries?.get(ip) ?? []).filter((t) => Date.now() - t < TRIES_MS);
    this.tries?.set(ip, recent);
    return recent.length >= TRIES ? Math.ceil((recent[0] + TRIES_MS - Date.now()) / 60_000) : 0;
  }

  async fetch(request) {
    const [client, server] = Object.values(new WebSocketPair());
    this.ctx.acceptWebSocket(server);
    // Kept with the connection until it says who it is.
    server.serializeAttachment({ ip: request.headers.get('CF-Connecting-IP') ?? '', here: fromHere(request) });
    return new Response(null, { status: 101, webSocket: client });
  }

  // ---- who is connected ----
  // What is known about a connection. A connection can carry only a little with it, and what the helper says about
  // itself and its add-ons can be a lot, so that is kept in storage ('machine') and joined on here.
  who(ws) {
    const me = ws.deserializeAttachment();
    return me?.role === 'helper' ? { ...me, machine: (this.machine ??= this.ctx.storage.kv.get('machine') ?? {}) } : me;
  }

  // What the helper's add-ons bring to admin. It stays a while after the helper goes: after a save on an add-on's card, or a
  // lost connection, it is back within seconds, and the cards shouldn't come and go meanwhile. (A guest's page keeps its own.)
  brought() {
    return this.helper() || this.cardTimer != null ? (this.machine ??= this.ctx.storage.kv.get('machine') ?? {}) : null;
  }

  byRole(role) {
    return this.ctx.getWebSockets().filter((w) => w.readyState === WebSocket.OPEN && this.who(w)?.role === role);
  }

  helper() {
    return this.byRole('helper')[0];
  }

  send(ws, msg) {
    try {
      ws?.send(JSON.stringify(msg));
    } catch {
      // It has just disconnected; its close event updates everyone.
    }
  }

  view(q, gid) {
    const job = this.s.jobs[q.song];
    const singer = this.s.singers[q.gid];
    return {
      qid: q.qid,
      song: q.song,
      title: q.title,
      artist: q.artist,
      singer: singer.name,
      colour: q.colour ?? singer.colour,
      mine: belongs(q, gid),
      ...(this.s.labels?.[q.qid] && { labels: Object.values(this.s.labels[q.qid]) }), // a few words from add-ons: "3 votes"
      ...(q.notes && (!gid || belongs(q, gid)) && { notes: q.notes }), // what was filled in with the request: for the host, and whoever asked
      ...(q.why && !gid && { why: q.why }), // why an add-on's request gate sent it to the host: for them
      ...(q.moved && !gid && { moved: q.moved }), // which add-on moved it in the queue: for them too
      // An add-on's effect the host chose for it (making, ready or failed, and why), and where its audio is: for the
      // host and the page playing the sound. missed: one that wasn't ready when the song came up, so it plays as it is.
      ...(q.fx && !gid && { fx: { addon: q.fx.addon, choice: q.fx.choice, state: q.fx.state, key: q.fx.key, ...(q.fx.error && { error: q.fx.error }) } }),
      ...(q.missed && !gid && { missed: q.missed }),
      you: !!gid && q.gid === gid,
      // A saved song being made again is ready to sing as it is: only its line among the songs being made says so.
      job: jobView(job?.remake ? undefined : job),
    };
  }

  // What the TV is doing. It only reports changes, so work out how far the song has got since then.
  player() {
    const tv = this.byRole('tv')[0];
    if (!tv) return null;
    const { at, ...p } = this.who(tv).player ?? { phase: 'locked' };
    return p.phase === 'playing' ? { ...p, pos: p.pos + (Date.now() - at) / 1000 } : p;
  }

  broadcast() {
    const { current, pending, wishes, jobs, singers, set, playing, take, rest } = this.s;
    const list = ordered(this.s.queue);
    const helper = !!this.helper();
    const external = set.banana && !!this.helper() && !!this.who(this.helper()).machine?.search;
    // Seconds left, not a time of day, because the pages' clocks can be wrong.
    const wait = rest && { left: rest.until && Math.max(0, (rest.until - Date.now()) / 1000) };
    for (const ws of [...this.byRole('guest'), ...this.byRole('tv'), ...this.byRole('screen'), ...this.byRole('admin')]) {
      const { role, gid } = this.who(ws);
      const msg = {
        type: 'state',
        helper,
        requests: set.requests,
        external,
        folder: helper && (!!set.folder || !!this.who(this.helper()).machine?.stores), // there is a music folder, or an add-on's store, to search
        rest: wait,
        gels: this.s.gels ?? [], // colours beyond OpenSing's six
        current: current && this.view(current, gid),
        queue: list.map((q) => this.view(q, gid)),
      };
      if (role === 'admin' || role === 'guest') msg.lists = [...this.s.lists, ...this.packs().lists.map((l) => ({ ...l, hidden: !!this.s.packHidden?.[l.id] }))].filter((l) => role === 'admin' || (!l.hidden && l.songs.length));
      if (role === 'screen') msg.player = this.player();
      // Add-ons' own pages, as this helper said them. While none has, there is no list: pages already open stay, so a
      // game outlives the helper starting again, but none is opened that may be switched off by now.
      msg.languages = this.languages(); // so a page changes when the host adds or removes one
      if (this.pagesOn()) msg.pages = this.s.pages.filter((p) => this.sees(role, p.where));
      if (role === 'guest') {
        msg.pending = pending.filter((q) => belongs(q, gid)).map((q) => this.view(q, gid));
        msg.colour = singers[gid].colour;
        msg.sessionStarted = this.s.session.started; // a phone that missed the new session (offline) can tell its old request apart
        msg.extras = ((helper && this.who(this.helper()).machine?.guest) || []).map(({ pin, ...c }) => isOpen({ ...c, pin }, singers[gid]) ? { ...c, shown: this.s.shown?.more?.[c.id] ?? '' }
          : { id: c.id, title: c.title, note: c.note, fields: [], actions: [], shown: '', locked: true }); // more to do, from the helper's add-ons, with the words each is showing
        msg.nowButtons = this.nowShown();
        msg.queueButtons = (helper && this.who(this.helper()).machine?.queue) || []; // a button on each song in the queue
        msg.songButtons = ((helper && this.who(this.helper()).machine?.songButtons) || []).filter((b) => b.guests); // and on each saved song, where the add-on lets guests
        msg.news = Object.values(this.s.shown?.guests ?? {}); // a line from each add-on that has something to tell everyone
        msg.requestFields = (helper && this.who(this.helper()).machine?.request) || []; // more to fill in with a request
        msg.browse = this.browsable(); // the music folder and stores, whose songs can be looked through a page at a time
      } else Object.assign(msg, { language: set.language || (this.machine ?? this.ctx.storage.kv.get('machine'))?.language || 'en', // the host's choice, or the computer's
        set, playing, take, resumePos: this.s.resumePos ?? 0, session: this.s.session, lookStamp: this.s.lookStamp ?? 0, join: this.s.join?.url ?? '', joinShown: this.s.join?.shown ?? '', tvBox: Object.values(this.s.shown?.tv ?? {}), music: this.s.music ?? null });
      if (role === 'admin') {
        msg.pending = pending.map((q) => this.view(q));
        // Moves add-ons ask the host to accept, each on the song it would move.
        msg.proposals = (this.s.proposals ?? []).filter((p) => list.some((q) => q.qid === p.qid)).map((p) => ({ ...this.view(list.find((q) => q.qid === p.qid)),
          pid: p.pid, addon: p.addon, swap: p.with !== undefined, words: this.moveSaid(p) }));
        msg.wishes = wishes.map((w) => ({ ...w, job: jobView(jobs[w.song]) }));
        msg.singers = [...new Set(Object.values(singers).map((x) => x.name))];
        msg.player = this.player();
        msg.screens = this.byRole('screen').length;
        msg.phones = new Set(this.byRole('guest').map((x) => this.who(x).gid)).size; // guests' phones connected now; two tabs of one guest count once
        msg.casts = this.byRole('screen').filter((x) => this.who(x).cast).length;
        msg.machine = this.brought() && { ...this.brought(), browse: this.browsable() };
        msg.version = VERSION;
        msg.fastNotice = !!this.s.fastNotice;
        const machine = this.brought();
        msg.hostCards = (machine?.host ?? []).map((c) => ({ ...c, shown: this.s.shown?.host?.[c.id] ?? '', on: this.s.shown?.switch?.[c.id] ?? c.on })); // add-ons' cards for the host, a switch on the side its add-on said
        msg.hostButtons = machine?.hostButtons ?? [];
        msg.effects = machine?.effects ?? []; // add-ons' effects on one song, a choice on each song waiting
        msg.songButtons = machine?.songButtons ?? [];
        msg.cardWords = this.s.shown?.card ?? {}; // words an add-on put on its own row in the Add-ons tab
        msg.look = this.s.look ?? null; // which add-on's look the TV wears, and why it was taken off if it was
        msg.limited = !!this.who(ws).remote; // admin on another device: the live controls only
        msg.remote = { on: !!this.s.remote?.on, set: !!this.s.remote?.hash };
        msg.history = this.s.history.map((h) => ({ hid: h.hid, song: h.song, title: h.title, artist: h.artist, how: h.how, at: h.at, singer: singers[h.gid]?.name ?? '', colour: h.colour ?? singers[h.gid]?.colour }));
      }
      this.send(ws, msg);
    }
  }

  // Save first, then give the helper its next song and tell everyone.
  commit() {
    const { jobs, queue, wishes, set } = this.s;
    // A song has started once it plays for the first time: after the break before it, if there is one.
    if (this.s.current && this.s.playing && this.s.started !== this.s.current.qid) {
      this.s.started = this.s.current.qid;
      if (this.s.between) this.endBreak(this.entry(this.s.current));
      this.tell('song_started', this.entry(this.s.current));
    }
    this.nextChanged();
    // Every change to the queue comes through here (added, removed, moved, started), so add-ons hear of it from one
    // place: the songs waiting, in order, as the guests see them, without anyone's id. Labels and making progress are
    // left out, so an add-on that labels songs when the queue changes doesn't hear its own labels as a change.
    const waiting = ordered(queue).map((q) => { const { qid, song, title, artist, singer } = this.view(q); return { qid, song, title, artist, singer }; });
    const told = JSON.stringify(waiting);
    if (told !== this.toldQueue) {
      this.toldQueue = told; // kept in memory only: after the party wakes from sleep add-ons may hear the same queue again
      this.tell('queue_changed', waiting);
    }
    // A move asked for a song that has left the queue (sung, removed, a new party) is dropped unanswered: nothing changes.
    const here = new Set(queue.map((q) => q.qid));
    for (const p of this.s.proposals ?? []) if (!here.has(p.qid) || (p.with !== undefined && !here.has(p.with))) this.answered(p, false, 'left the queue');
    const wanted = new Set([...queue, ...wishes].map((q) => q.song));
    for (const id of Object.keys(jobs)) {
      if (!wanted.has(id) && jobs[id].stage !== 'working') delete jobs[id];
    }
    const helper = this.helper();
    let next;
    if (helper && !Object.values(jobs).some((j) => j.stage === 'working')) {
      // Songs people are waiting to sing come first.
      const waiting = (q) => jobs[q.song]?.stage === 'waiting';
      next = ordered(queue).find(waiting) ?? (set.hold ? undefined : wishes.find(waiting));
      if (next) Object.assign(jobs[next.song], { stage: 'working', step: { code: 'making.starting' }, started: Date.now() });
    }
    let where = 'computer';
    if (next) {
      // An add-on's maker: the one the host chose, or the one they sent this song to with Try again. One that isn't
      // there, or says it isn't ready, leaves the song to this computer.
      const wanted = jobs[next.song].maker ?? set.maker;
      if (this.who(helper).machine?.makers?.some((x) => x.id === wanted && x.ready)) where = wanted;
    }
    // An add-on's effect on a song waiting (opensing.song_effect): one render at a time goes to the helper, as songs to
    // make do, and a song still being made waits for it (one being made again is playable, and is rendered again once made).
    let fx;
    if (helper && !queue.some((q) => q.fx?.working)) {
      fx = ordered(queue).find((q) => q.fx?.state === 'making' && (!jobs[q.song] || jobs[q.song].remake));
      if (fx) fx.fx.working = true;
    }
    clearTimeout(this.posTimer);
    this.posTimer = null;
    this.ctx.storage.kv.put('state', this.s);
    if (fx) this.send(helper, { type: 'fx', qid: fx.qid, song: fx.song, title: fx.title, artist: fx.artist, addon: fx.fx.addon, choice: fx.fx.choice, key: fx.fx.key });
    if (next) {
      this.send(helper, {
        type: 'job',
        id: next.song,
        title: next.title,
        artist: next.artist,
        upload: !!jobs[next.song].upload,
        remake: !!jobs[next.song].remake,
        ...(typeof jobs[next.song].duet === 'boolean' && { duet: jobs[next.song].duet }),
        mode: jobs[next.song].mode ?? set.mode, // the one chosen for a Make again, else the host's default
        folder: set.folder, // a song from the music folder is made from its file there
        where,
      });
    }
    this.broadcast();
  }

  async webSocketMessage(ws, raw) {
    // The helper's may be long once it has said hello with the host key: a TV look or a page with pictures in it
    // (300,000 characters, some of which JSON writes as two or six).
    if (typeof raw !== 'string' || raw.length > (this.who(ws)?.role === 'helper' ? 2_000_000 : 32_000)) return;
    let m;
    try {
      m = JSON.parse(raw);
    } catch {
      return;
    }
    if (!m || typeof m !== 'object') return;
    const me = this.who(ws);
    if (!me?.role) {
      if (m.type === 'hello') await this.hello(ws, m);
      return;
    }
    if (m.type === 'pageSend') return this.fromPage(ws, me, m);
    // A guest's page sends a few messages a minute. Far more means something is wrong, so slow it down.
    if (me.role === 'guest') {
      this.burst ??= new WeakMap();
      const b = this.burst.get(ws);
      const now = Date.now(), n = b && now - b.start < BURST_MS ? b.n + 1 : 1;
      this.burst.set(ws, { start: n === 1 ? now : b.start, n });
      if (n === BURST + 1) this.send(ws, { type: 'error', text: { code: 'guest.tooFast' } });
      if (n > BURST) return;
    }
    if (me.role === 'guest') await this.guest(ws, me, m);
    else if (me.role === 'tv') this.tv(ws, me, m);
    else if (me.role === 'admin') await this.admin(ws, me, m);
    else if (me.role === 'helper') await this.fromHelper(m);
    else if (me.role === 'screen') this.screen(ws, m);
  }

  async hello(ws, m) {
    if (m.role === 'guest') {
      const gid = clean(m.gid, 64);
      const name = clean(m.name, 24);
      if (gid.length < 16 || !name) return this.send(ws, { type: 'error', text: { code: 'guest.noName' } });
      const known = this.s.singers[gid];
      // 4002 tells the page not to try again by itself: the guest needs to do something first.
      const refuse = (text) => { this.send(ws, { type: 'refused', text }); ws.close(4002, 'Not let in'); };
      const { ip } = this.who(ws), wait = this.blocked(ip);
      if (wait) return refuse({ code: 'guest.blocked', n: wait });
      const code = codeOf(m.code);
      if (code !== this.s.session.code) {
        if (code) this.wrong(ip);
        return refuse(code ? { code: 'guest.wrongCode' } : { code: 'guest.noCode' });
      }
      if (this.s.set.requests === 'closed' && !known) return refuse({ code: 'guest.closedJoin' });
      const colour = chosen(m.colour, this.s.gels?.length) ?? known?.colour ?? this.nextColour();
      this.s.singers[gid] = { last: 0, ...known, colour, name };
      if (!known) this.tell('singer_joined', { singer: name, singer_id: guestId(gid) }); // a phone coming back isn't new
      ws.serializeAttachment({ ...this.who(ws), role: 'guest', gid });
      this.commit();
      return this.pageNews(ws, 'guest');
    }
    // tv is the page that plays the sound, which is admin. A screen is a TV page, which only shows the words.
    if (!['tv', 'screen', 'admin', 'helper'].includes(m.role)) return;
    // Only this computer, with the key: or admin on another device, with the host's own password, if that's on.
    // The same answer either way, so a guess learns nothing.
    const { here, ip } = this.who(ws);
    const remote = !here && !outside(ip) && m.role === 'admin' && (await this.remoteOk(m.key, ip));
    if (!remote && (!here || !(await isHost(this.env, m.key)))) {
      this.send(ws, { type: 'denied' });
      ws.close(4001, 'Wrong host key');
      return;
    }
    // Two players would play over each other, and two helpers would make the same song. The newest one wins.
    if (m.role === 'tv' || m.role === 'helper') {
      for (const old of this.byRole(m.role)) {
        old.serializeAttachment({ role: 'replaced' });
        old.close(4000, 'Replaced by a newer one');
      }
    }
    if (m.role === 'helper') {
      clearTimeout(this.cardTimer);
      this.cardTimer = null;
      // Anything the helper isn't still making goes back to waiting.
      for (const [id, job] of Object.entries(this.s.jobs)) {
        if (job.stage === 'working' && id !== m.busy) job.stage = 'waiting';
      }
    }
    // A TV page being cast says so, so admin can show it and stop it from anywhere, even after the page that cast it closed.
    ws.serializeAttachment({ ...ws.deserializeAttachment(), role: m.role, remote, cast: m.role === 'screen' && m.cast === true });
    if (m.role === 'helper') {
      // What the helper can make songs with: its graphics card. And what each of its
      // add-ons (helper/addons.py) says about itself and brings.
      if (Number.isInteger(m.maker) && m.maker !== this.s.maker) { this.s.maker = m.maker; this.ctx.storage.kv.put('state', this.s); } // kept, so it is known while the helper is off
      this.machine = { gpu: said(m.gpu, 80), language: isLanguage(m.language) ? m.language : '', search: clean(m.search, 40), stores: m.stores === true, addons: addons(m.addons),
        // Stores that can be browsed a page at a time, in Add song with nothing typed.
        browse: (Array.isArray(m.browse) ? m.browse : []).slice(0, 10).filter((b) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(b?.id)).map((b) => ({ id: b.id, title: clean(b.title, 60) || b.id })),
        guest: guestCards(m.guest),
        // Buttons on the song being sung, on the guests' phones: a few choices from an add-on, such as a rating.
        now: (Array.isArray(m.now) ? m.now : []).slice(0, 100).filter((b) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(b?.id)).map((b) => ({ id: b.id, title: theirs(b.title, 40),
          labels: choices(b.labels, 12, 12, cleanPoints) })),
        // For the host: a card from each add-on on the Live tab, and a button on each song in the queue.
        host: guestCards(m.host, 100),
        hostButtons: (Array.isArray(m.hostButtons) ? m.hostButtons : []).slice(0, 3).filter((b) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(b?.id)).map((b) => ({ id: b.id, label: theirs(b.label, 20) || b.id })),
        // A button on each song in the guests' queue, one for each add-on that wants one.
        queue: (Array.isArray(m.queue) ? m.queue : []).slice(0, 3).filter((b) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(b?.id)).map((b) => ({ id: b.id, label: theirs(b.label, 20) || b.id })),
        // A button on each saved song, for the host, and for guests too where the add-on says so.
        songButtons: (Array.isArray(m.songButtons) ? m.songButtons : []).slice(0, 3).filter((b) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(b?.id)).map((b) => ({ id: b.id, label: theirs(b.label, 20) || b.id, guests: b.guests === true })),
        // More to fill in when someone asks for a song, as fields like a card's.
        request: guestCards([{ id: 'request', fields: (Array.isArray(m.request) ? m.request : []).map((f) => ({ ...f, name: String(f?.name ?? '').replace('.', '--') })) }])[0].fields
          .map((f) => ({ ...f, name: f.name.replace('--', '.') })).map((f) => ({ ...f, ...(m.request.some((x) => x?.name === f.name && x.fill === true) && { fill: true }) })), // fill: its add-on may fill it in
        // Add-ons with a request gate: each guest's request waits for their answer (opensing.request_gate).
        gates: (Array.isArray(m.gates) ? m.gates : []).filter((g) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(g)).slice(0, 20),
        // Effects on one song (opensing.song_effect), each a choice for the host on every song waiting: up to three add-ons'.
        effects: (Array.isArray(m.effects) ? m.effects : []).slice(0, 3).filter((e) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(e?.id)).map((e) => ({ id: e.id, label: (typeof e.label === 'object' ? theirs(e.label, 20) : cleanPoints(e.label, 20)) || e.id,
          version: cleanPoints(e.version, 20), choices: choices(e.choices, 6, 8, cleanPoints) })).filter((e) => e.choices.length),
        makers: Array.isArray(m.makers) ? m.makers.slice(0, 10).filter((x) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(x?.id)).map((x) => ({ id: x.id, label: theirs(x.label, 30) || x.id, ready: x.ready !== false, why: said(x.why, 120) })) : [] };
      this.ctx.storage.kv.put('machine', this.machine);
      // Requests the last helper's gates were deciding won't be answered now: the host decides them.
      for (const g of [...(this.s.gating ?? [])]) this.gated(g, 'host', { code: 'gate.restarted', names: this.titled(g.gates) });
      // A party that began while no helper was there: its add-ons start afresh, before they hear of a song in it, and what they told their pages of
      // the last one is not taken ('pageData').
      this.newParty = (this.s.toldSession ?? this.s.session.started) !== this.s.session.started;
      if (this.newParty) this.tell('party_started', {});
      this.s.toldSession = this.s.session.started;
      // A helper that starts in the middle of a song is told who is singing, so its add-ons know too.
      if (this.s.current && this.s.playing) this.send(ws, { type: 'event', name: 'song_started', data: this.entry(this.s.current) });
      if (this.s.current && this.clock?.take === this.s.take) this.clockTo(ws); // and where the TV is in it (tellClock)
      // Which break is on (null: none), so break_music works; and that it's a break, so an add-on can put music on:
      // not when some is on, or the host stopped it in this break.
      this.send(ws, { type: 'break', id: this.s.between?.id ?? null });
      if (this.s.between && !this.s.music && !this.s.between.stopped) {
        this.s.between.next = this.upNext()?.qid ?? null;
        this.send(ws, { type: 'event', name: 'break_started', data: this.breakNow() });
      } else this.nextChanged(); // its music plays on, or was stopped: only told of another song up next
      for (const addon of this.toReload ?? []) this.send(ws, { type: 'reload', addon });
      this.toReload = null;
      this.toldQueue = null; // and what is in the queue, by commit() below
      this.send(ws, { type: 'event', name: 'lists_changed', data: { lists: this.ownLists(), hello: true } });
      // Words an add-on is showing stay only while that add-on is there.
      if (this.s.join && !Object.hasOwn(this.machine.addons, this.s.join.addon)) this.s.join = null; // its way in went with it
      if (this.s.music && !Object.hasOwn(this.machine.addons, this.s.music.addon)) this.s.music = null; // and its music
      for (const where of Object.values(this.s.shown ?? {})) for (const addon of Object.keys(where)) if (!Object.hasOwn(this.machine.addons, addon)) delete where[addon];
      this.s.proposals = (this.s.proposals ?? []).filter((p) => Object.hasOwn(this.machine.addons, p.addon)); // and the moves it asked for
      // Effects on songs waiting: one whose add-on or choice is gone is dropped, one from a newer version of its add-on is
      // made again, and a render under way goes back to waiting: this helper is asked for it afresh (commit).
      for (const q of this.s.queue) {
        const e = q.fx && this.machine.effects.find((x) => x.id === q.fx.addon);
        if (!q.fx) continue;
        if (!e?.choices.some((c) => c.value === q.fx.choice)) delete q.fx;
        else if (e.version !== q.fx.version) q.fx = this.newFx(e, q.fx.choice, q.song);
        else delete q.fx.working;
      }
      for (const [qid, by] of Object.entries(this.s.labels ?? {})) { // and its labels on songs
        for (const addon of Object.keys(by)) if (!Object.hasOwn(this.machine.addons, addon)) delete by[addon];
        if (!Object.keys(by).length) delete this.s.labels[qid];
      }
      // The hello says where each switch and each add-on's buttons on the song stand now: it wins over the last helper's.
      if (this.s.shown) delete this.s.shown.switch;
      for (const b of Array.isArray(m.now) ? m.now : []) if (this.machine.now.some((x) => x.id === b.id) && typeof b.on === 'boolean') this.s.nowOff = { ...this.s.nowOff, [b.id]: !b.on };
      // Colours add-ons bring are kept for good, in the order they came: singers and songs remember a colour by its
      // place in the list, so one mustn't move or go when its add-on does.
      const hex = (v) => typeof v === 'string' && /^#[0-9a-f]{6}$/i.test(v);
      for (const c of (Array.isArray(m.colours) ? m.colours : []).slice(0, 12)) {
        const name = clean(c?.name, 24);
        this.s.gels ??= [];
        if (name && hex(c.c) && hex(c.deep) && hex(c.pale) && this.s.gels.length < 12 && !this.s.gels.some((g) => g.name === name)) this.s.gels.push({ name, c: c.c, deep: c.deep, pale: c.pale });
      }
    }
    this.commit();
    this.pageNews(ws, m.role);
  }

  // Whether the helper connected now has said which pages its add-ons have: an older list may hold one since removed.
  pagesOn() {
    const helper = this.helper();
    return !!helper && this.who(helper).machine?.pages === true;
  }

  // Whose pages a connection shows. Admin has the TV's too, in its preview.
  sees(role, where) {
    return role === 'guest' ? where === 'guests' : where === 'tv' || (where === 'host' && role === 'admin');
  }

  addonPage(id, where, t) {
    const page = this.pagesOn() && this.s.pages.find((p) => p.id === id && p.where === where && p.t === t);
    return (page && this.ctx.storage.kv.get(`page:${id}:${where}`)) || null;
  }

  // The language packs there are, { it: { name, stamp, beta: not checked by a person yet } }, or the texts of one. Kept while the helper is away.
  languages(code) {
    const all = (this.tongues ??= this.ctx.storage.kv.get('languages') ?? {});
    return code === undefined ? all : Object.hasOwn(all, code) ? this.ctx.storage.kv.get(`language:${code}`) : null;
  }

  // What each add-on last sent its pages, for a connection that has just come (or come back).
  pageNews(ws, role) {
    for (const [addon, by] of Object.entries(this.pagesOn() ? this.ctx.storage.kv.get('pageData') ?? {} : {})) {
      for (const [where, data] of Object.entries(by)) if (this.sees(role, where)) this.send(ws, { type: 'pageData', addon, where, data });
    }
  }

  // An add-on's own page sends its add-on something, through the page around it. The answer comes back to it alone (pageDone).
  fromPage(ws, me, m) {
    const where = { guest: 'guests', admin: 'host' }[me.role];
    if (!Number.isInteger(m.n) || !this.s.pages?.some((p) => p.id === m.addon && p.where === where)) return;
    if (me.role === 'guest' && !this.s.singers[me.gid]) return;
    const no = (data) => this.send(ws, { type: 'pageAnswer', addon: m.addon, n: m.n, ok: false, data });
    this.pageSent ??= new WeakMap();
    const b = this.pageSent.get(ws), now = Date.now(), n = b && now - b.start < BURST_MS ? b.n + 1 : 1;
    this.pageSent.set(ws, { start: n === 1 ? now : b.start, n });
    if (n > PAGE_SENDS * 2) return; // not even an answer
    if (n > PAGE_SENDS) return no({ code: 'page.tooFast' });
    if (!this.pagesOn()) return no({ code: 'page.off' });
    if (!pageSays(m.data ?? null)) return no({ code: 'page.tooMuch' });
    const pid = me.pid ?? crypto.randomUUID();
    if (!me.pid) ws.serializeAttachment({ ...me, pid });
    this.send(this.helper(), { type: 'guest', rid: pid, n: m.n, addon: m.addon, page: where, data: m.data ?? null, ...(me.role === 'guest' && { name: this.s.singers[me.gid].name, id: guestId(me.gid) }) });
  }

  search(ws, me, m) {
    const q = clean(m.q, 120);
    if (q.length < 2) return;
    if (Date.now() - (me.searched ?? 0) < 1500) {
      return this.send(ws, { type: 'results', items: [], error: { code: 'search.wait' } });
    }
    const helper = this.helper();
    if (!this.s.set.banana) return; // the secret is locked, so there's no such search
    if (!helper) {
      return this.send(ws, { type: 'results', items: [], error: { code: 'search.off' } });
    }
    const rid = crypto.randomUUID();
    ws.serializeAttachment({ ...me, searched: Date.now(), rid });
    this.send(helper, { type: 'search', rid, q });
  }

  // Add song, on admin and phones, searches the music folder as people type. Only each page's newest search is answered.
  // With nothing typed, a store that can be browsed sends its songs a page at a time (browse: its add-on, page from 0).
  // One page at a time for each page that asks (bid): a newer one waits for its answer, and only the newest is asked.
  // The music folder can be browsed as a store is, once one is chosen: its id can't be an add-on's name.
  browsable() {
    const machine = this.helper() && this.who(this.helper()).machine;
    if (!machine) return [];
    return [...(this.s.set.folder ? [{ id: FOLDER_BROWSE, title: { code: 'files.title' } }] : []), ...(machine.browse ?? [])];
  }

  files(ws, me, m) {
    const q = clean(m.q, 120), helper = this.helper(), machine = helper && this.who(helper).machine;
    if (m.browse !== undefined) {
      if (!this.browsable().some((b) => b.id === m.browse) || !Number.isInteger(m.page) || m.page < 0 || m.page > 9999) return;
      // ponytail: a helper that never answers frees the page after 30 s; the one waiting then is forgotten
      if (me.bid && Date.now() - me.bat < 30_000) return ws.serializeAttachment({ ...me, fid: null, bnext: { browse: m.browse, page: m.page } });
    } else if (q.length < 2 || !helper || !(this.s.set.folder || machine?.stores)) return; // nowhere to look
    const fid = crypto.randomUUID();
    ws.serializeAttachment({ ...me, fid, bnext: null, ...(m.browse !== undefined && { bid: fid, bat: Date.now() }) }); // a search drops the page waiting too
    this.send(helper, m.browse !== undefined ? { type: 'files', rid: fid, browse: m.browse, page: m.page, ...(m.browse === FOLDER_BROWSE && { folder: this.s.set.folder }) } : { type: 'files', rid: fid, q, folder: this.s.set.folder });
  }

  // The song's saved names if we have it, or the ones sent with the request.
  async song(id, sent) {
    if (typeof id !== 'string' || !ID.test(id)) return null;
    const row = await this.env.DB.prepare('SELECT title, artist FROM songs WHERE id = ?').bind(id).first();
    const title = row?.title ?? clean(sent.title, 150);
    return title ? { song: id, title, artist: row?.artist ?? clean(sent.artist, 100), saved: !!row } : null;
  }

  nextColour() {
    return Object.keys(this.s.singers).length % COLOURS;
  }

  // Finds the singer with this name, or adds someone without a phone.
  // ponytail: singers are matched by name, so two people with the same name can count as one here.
  singer(name, colour, add = true) {
    const { singers } = this.s;
    let gid = Object.keys(singers).find((id) => singers[id].name.toLowerCase() === name.toLowerCase());
    if (!gid && add) {
      gid = `host-${crypto.randomUUID()}`;
      singers[gid] = { last: 0, colour: colour ?? this.nextColour(), name };
      this.tell('singer_joined', { singer: name, singer_id: guestId(gid) });
    }
    return gid;
  }

  // by is the guest who added the song. colour is only for this song.
  enqueue(gid, { song, title, artist, saved }, { by, colour, notes } = {}) {
    const singer = this.s.singers[gid];
    singer.last = roundFor(this.s.current?.round ?? this.lowestRound(), singer.last);
    this.s.queue.push({ qid: ++this.s.seq, gid, by, colour, notes, song, title, artist, round: singer.last });
    if (!saved) this.s.jobs[song] ??= { stage: 'waiting' };
    this.resume();
    this.commit();
  }

  // With automatic start on, a song that becomes ready while nothing is up gets its break and starts. The party's
  // first song still waits for the host.
  resume() {
    if (!this.s.current && this.s.set.auto && this.s.started && nextReady(this.s.queue, this.s.jobs)) this.advance(false);
  }

  async guest(ws, me, m) {
    const { s } = this;
    if (m.type === 'hello') { // they've changed their name or colour
      await this.hello(ws, { ...m, role: 'guest', gid: me.gid, code: this.s.session.code }); // they're already in
    } else if (m.type === 'search') {
      this.search(ws, me, m);
    } else if (m.type === 'files') {
      this.files(ws, me, m);
    } else if (m.type === 'nowButton') { // a choice on the song being sung now (a rating, say): its add-on answers this guest
      const helper = this.helper(), q = s.current, mine = this.nowShown().find((b) => b.id === m.addon);
      if (!q || !mine?.labels.some((l) => l.value === m.choice)) return;
      const xid = crypto.randomUUID();
      ws.serializeAttachment({ ...me, xid });
      this.send(helper, { type: 'guest', rid: xid, addon: m.addon, now: true, choice: m.choice, name: s.singers[me.gid]?.name ?? '', id: guestId(me.gid), entry: this.entry(q) });
    } else if (m.type === 'queueButton') { // an add-on's button on a song in the queue: its add-on answers this guest
      const helper = this.helper(), q = s.queue.find((x) => x.qid === m.qid);
      if (!q || !helper || !this.who(helper).machine?.queue?.some((b) => b.id === m.addon)) return;
      const xid = crypto.randomUUID();
      ws.serializeAttachment({ ...me, xid });
      this.send(helper, { type: 'guest', rid: xid, addon: m.addon, name: s.singers[me.gid]?.name ?? '', id: guestId(me.gid),
        entry: this.entry(q) });
    } else if (m.type === 'songPress') {
      await this.songPress(ws, me, m, true);
    } else if (m.type === 'extra') { // a button on an add-on's card: the helper's add-on answers, and only this guest hears
      const helper = this.helper(), card = helper && this.who(helper).machine?.guest?.find((c) => c.id === m.addon);
      if (card && !isOpen(card, s.singers[me.gid])) return this.send(ws, { type: 'extra', addon: card.id, ok: false, text: { code: 'guest.pin.again' } });
      if (!card?.actions.some((a) => a.name === m.action)) return this.send(ws, { type: 'extra', addon: clean(m.addon, 40), ok: false, text: { code: 'addon.gone' } });
      const values = Object.fromEntries(card.fields.map((f) => [f.name, clean(m.values?.[f.name], 300)]));
      const xid = crypto.randomUUID();
      ws.serializeAttachment({ ...me, xid });
      this.send(helper, { type: 'guest', rid: xid, addon: card.id, action: m.action, values, name: s.singers[me.gid]?.name ?? '', id: guestId(me.gid) });
    } else if (m.type === 'pin') { // the PIN of an add-on's card, checked in the helper; so many wrong ones from one device, as for the party's code
      const helper = this.helper(), card = helper && this.who(helper).machine?.guest?.find((c) => c.id === m.addon);
      const no = (text) => this.send(ws, { type: 'extra', addon: clean(m.addon, 40), ok: false, text });
      if (!card?.pin) return no({ code: 'addon.gone' });
      const from = `pin ${card.id} ${me.ip}`, wait = this.blocked(from);
      if (wait) return no({ code: 'guest.blocked', n: wait });
      this.wrong(from); // counted as it is sent, so many at once don't slip through; forgotten when it's right
      const pinId = crypto.randomUUID(); // not xid: a button pressed meanwhile must not lose this answer
      ws.serializeAttachment({ ...me, pinId });
      this.send(helper, { type: 'guest', rid: pinId, addon: card.id, pin: clean(m.pin, 20), name: s.singers[me.gid]?.name ?? '', id: guestId(me.gid) });
    } else if (m.type === 'fill') { // the form for a song is open: what add-ons fill in for its singer
      const helper = this.helper();
      if (!Number.isInteger(m.n) || !this.who(helper ?? ws).machine?.request?.some((f) => f.fill)) return;
      const lid = crypto.randomUUID();
      ws.serializeAttachment({ ...me, lid }); // before the wait: the newest question is the one answered
      const found = await this.song(m.id, m), own = this.s.singers[me.gid]?.name;
      if (!found || !own || this.who(ws)?.lid !== lid) return;
      this.send(helper, { type: 'fill', rid: lid, n: m.n, request: { song: found.song, title: found.title, artist: found.artist, singer: clean(m.name, 24) || own }, guest: { name: own, id: guestId(me.gid) } });
    } else if (m.type === 'add') {
      // rid: the phone's id for this request. It sends it again after a reconnect until it hears back, so one already
      // taken only gets its answer again, or nothing while add-ons still decide (the answer comes then) (#179). Kept
      // with the state (replied), so this holds after a crash too. Without one, the request is taken as it is.
      // Checked after the wait for the song, as another message can come in meanwhile; nothing waits from here on.
      const started = s.session.started;
      const found = await this.song(m.id, m);
      if (!found || s.session.started !== started) return; // a new session began meanwhile: this phone is gone from it
      const rid = typeof m.rid === 'string' && /^[\w-]{1,40}$/.test(m.rid) ? m.rid : null;
      const had = rid && s.singers[me.gid].rids?.find((r) => r.id === rid);
      if (had) return had.reply && this.send(ws, { ...had.reply, rid });
      // Not kept: nothing was taken, so a resend is decided again.
      const refuse = (text) => this.send(ws, { type: 'error', text, ...(rid && { rid }) });
      if (s.set.requests === 'closed') return refuse({ code: 'guest.closed' });
      if ([...s.queue, ...s.pending, ...(s.gating ?? [])].filter((q) => (q.by ?? q.gid) === me.gid).length >= MAX_WAITING) {
        return refuse({ code: 'guest.full', n: MAX_WAITING });
      }
      // Their own name always means them, even if someone else has the same name.
      const own = s.singers[me.gid].name, name = clean(m.name, 24) || own, colour = chosen(m.colour, s.gels?.length);
      // Someone new is added only once their request is let in or sent to the host (admit).
      const gid = name.toLowerCase() === own.toLowerCase() ? me.gid : this.singer(name, colour, false);
      // What they filled in for the fields add-ons added to the request, kept with it and told to those add-ons.
      const helper = this.helper(), fields = (helper && this.who(helper).machine?.request) || [];
      const filled = fields.map((f) => [f, clean(m.notes?.[f.name], 200)]).filter(([, text]) => text);
      // The host reads a choice's words; its add-on is told the value.
      const notes = filled.length ? filled.map(([f, text]) => ({ label: f.label, text: f.options.find((o) => o.value === text)?.label ?? text })) : undefined;
      const request = { song: found.song, title: found.title, artist: found.artist, singer: gid ? s.singers[gid].name : name, by: own, notes: Object.fromEntries(filled.map(([f, text]) => [f.name, text])) };
      // ask: whether the host wanted to approve requests when this one came, kept while add-ons decide.
      const q = { qid: ++s.seq, gid, name, by: me.gid, colour, notes, song: found.song, title: found.title, artist: found.artist, ask: s.set.requests === 'ask', rid };
      this.replied([], me.gid, rid, null); // taken, no answer yet: kept with the request, as every way on from here commits
      // The gates the helper last said it has (kept while it is off): with none connected to answer, the host decides.
      const gates = (this.machine ??= this.ctx.storage.kv.get('machine') ?? {}).gates ?? [];
      if (gates.length && !helper) return this.admit(q, found.saved, request, 'host', { code: 'gate.off' });
      if (!gates.length) return this.admit(q, found.saved, request, 'in');
      // Add-ons' party rules decide first. The request waits in the state with a time limit, so it is answered even if
      // the party sleeps meanwhile (alarm), and the guest hears once the answer is known.
      this.send(helper, { type: 'gate', rid: q.qid, gates, request, party: this.gateParty() });
      s.gating = [...(s.gating ?? []), { ...q, saved: found.saved, request, gates, until: Date.now() + GATE_MS }];
      this.wake();
      this.commit();
    } else if (m.type === 'remove') {
      const mine = (q) => q.qid === m.qid && belongs(q, me.gid);
      if (!this.answer(mine)) this.drop(mine);
    }
  }

  // A guest's request, once add-ons' request gates have answered (or there were none): let in, sent to the host (why: for
  // them, on it), or turned down (why: for the guest). The host's Ask first sends to them what got in.
  admit({ name: named, ask: strict, rid, ...q }, saved, request, answer, why = '') {
    const { s } = this, helper = this.helper();
    const phones = this.byRole('guest').filter((w) => this.who(w).gid === q.by);
    if (answer === 'no') {
      this.replied(phones, q.by, rid, { type: 'error', text: why });
      return this.commit();
    }
    q.gid ??= this.singer(named, q.colour); // someone new joins now
    const ask = answer === 'host' || strict || s.set.requests === 'ask', name = s.singers[q.gid].name;
    if (helper) this.send(helper, { type: 'requested', request });
    this.replied(phones, q.by, rid, { type: 'added', title: q.title, name, ask });
    if (!ask) return this.enqueue(q.gid, { song: q.song, title: q.title, artist: q.artist, saved }, q);
    s.pending.push({ ...q, ...(answer === 'host' && (Array.isArray(why) ? why.length : why) && { why }) });
    this.commit();
  }

  // The add-ons whose buttons are on the guests' phones: three at most, and what is hidden takes no place.
  nowShown() {
    const helper = this.helper();
    return ((helper && this.who(helper).machine?.now) || []).filter((b) => !this.s.nowOff?.[b.id]).slice(0, 3);
  }

  // The answer to a guest's request (reply; null while add-ons decide), sent to their phones with its id. Requests with
  // an id (rid) keep their answer with the singer, so a phone that missed it and sends the request again gets the same
  // one (#179). The last 20 per guest, shared by all their tabs (a request answered, then 20 more before its resend
  // comes, is past what a party sees), and gone with the singers at a new session. Bounded, as it is in the state.
  replied(phones, gid, rid, reply) {
    if (reply) for (const w of phones) this.send(w, { ...reply, ...(rid && { rid }) });
    const singer = this.s.singers[gid];
    if (rid && singer) singer.rids = [...(singer.rids ?? []).filter((r) => r.id !== rid), { id: rid, reply }].slice(-20);
  }

  // A request the gates have answered, or that ran out of time.
  gated(g, answer, why) {
    this.s.gating = this.s.gating.filter((x) => x !== g);
    const { saved, request, gates, until, ...q } = g;
    this.admit(q, saved, request, answer, why);
  }

  // What a request gate decides from: the songs waiting, the one being sung, the last ones played, the requests waiting
  // for the host, and the ones still being decided. Names, not anyone's id.
  gateParty() {
    const song = (q) => ({ song: q.song, title: q.title, artist: q.artist, singer: this.s.singers[q.gid]?.name ?? '' });
    return { queue: ordered(this.s.queue).map(song), now: this.s.current && song(this.s.current), waiting: this.s.pending.map(song),
      deciding: (this.s.gating ?? []).map((g) => ({ ...song(g), singer: g.request.singer })),
      history: this.s.history.slice(0, 50).map((h) => ({ ...song(h), how: h.how, at: Math.round(h.at / 1000) })) };
  }

  // An add-on's button on a saved song: the host's press, or a guest's where the add-on lets guests. Its add-on answers.
  async songPress(ws, me, m, guest) {
    const helper = this.helper(), b = helper && this.who(helper).machine?.songButtons?.find((x) => x.id === m.addon);
    if (!b || (guest && !b.guests) || typeof m.id !== 'string' || !ID.test(m.id)) return;
    const row = await this.env.DB.prepare('SELECT title, artist FROM songs WHERE id = ?').bind(m.id).first();
    if (!row) return this.send(ws, { type: 'extra', addon: b.id, ok: false, text: { code: 'songs.gone' }, toast: true }); // deleted since
    const xid = crypto.randomUUID();
    ws.serializeAttachment({ ...me, xid });
    this.send(helper, { type: 'guest', rid: xid, addon: b.id, song: { id: m.id, title: row.title, artist: row.artist },
      ...(guest ? { name: this.s.singers[me.gid]?.name ?? '', id: guestId(me.gid) } : { host: true }) });
  }

  // A saved song's names changed: the songs in the queue, the requests, the songs to make and the ones played take them,
  // packs are matched again, and the pages reload the songs.
  async renamed(id, title, artist) {
    await this.matchPacks();
    for (const q of [...this.s.queue, this.s.current, ...this.s.pending, ...this.s.wishes, ...this.s.history]) if (q?.song === id) Object.assign(q, { title, artist });
    for (const w of [...this.byRole('guest'), ...this.byRole('admin')]) this.send(w, { type: 'catalogue' });
  }

  // opensing.update_song(), through /api/songs/<id>: the HTTP status to answer with.
  async rename(id, ...given) {
    const { title, artist } = names(...given);
    if (!title) return 400;
    const { meta } = await this.env.DB.prepare('UPDATE songs SET title = ?, artist = ? WHERE id = ?').bind(title, artist, id).run();
    if (!meta.changes) return 404;
    await this.renamed(id, title, artist);
    this.commit();
    return 204;
  }

  // opensing.move_queue() / swap_queue(), through /api/queue/<add-on>: { qid, to } or { qid, with }, and ask. Only an
  // add-on the helper said it has (one switched off isn't loaded) moves songs waiting, in the order guests see.
  // Direct: done now, and the song (and the add-on's row in the Add-ons tab) says which add-on moved it. ask: the host
  // accepts or turns it down in admin; one open move per song per add-on, the newest replacing the last. It keeps the
  // place the song had (from), so an accepted move is as many places from where the song is then: "up one" stays up
  // one when songs ahead have left. The answer goes to that add-on (move_answered).
  moveFor(addon, b) {
    const { s } = this, helper = this.helper(), list = ordered(s.queue), at = (qid) => list.findIndex((q) => q.qid === qid);
    if (!helper || !Object.hasOwn(this.who(helper).machine?.addons ?? {}, addon)) return { status: 403 };
    const swapping = b.with !== undefined;
    if (at(b.qid) < 0 || (swapping && at(b.with) < 0)) return { status: 404 };
    if (swapping ? b.with === b.qid : !(Number.isInteger(b.to) && b.to >= 0 && b.to < list.length)) return { status: 400 };
    const p = { addon, qid: b.qid, ...(swapping ? { with: b.with } : { to: b.to, from: at(b.qid) }) };
    if (b.ask === true) {
      // ponytail: the 20 newest open moves are kept; an add-on asking more often than the host answers loses its oldest
      s.proposals = [...(s.proposals ?? []).filter((x) => !(x.addon === addon && x.qid === p.qid)), { pid: ++s.seq, ...p }].slice(-20);
      this.commit();
      return { status: 200, line: `Asked the host to ${swapping ? 'swap' : 'move'} ${this.moveWords(p)}` };
    }
    if (!swapping && at(b.qid) === b.to) return { status: 200, line: `${list[b.to].title} is at place ${b.to + 1} already` };
    return { status: 200, line: this.moveNow(p) };
  }

  // Where a move takes its song now: as many places from where it is as when it was asked for, within the queue.
  aim({ qid, to, from }) {
    const list = ordered(this.s.queue), now = list.findIndex((q) => q.qid === qid);
    return Math.max(0, Math.min(list.length - 1, now + to - (from ?? now)));
  }

  // Add-ons by the titles the helper last gave them, for words the host or guests read: "Banana votes, quiz".
  titled(ids) {
    const { addons } = (this.machine ??= this.ctx.storage.kv.get('machine') ?? {});
    return ids.map((id) => clean(addons?.[id]?.title, 40) || id).join(', ');
  }

  // A move, with the places as the queue has them now (1 is next up): "Hello (Ann) from place 3 to 2". In English, for
  // the add-on's log.
  moveWords(p) {
    const { song, other, from, to } = this.moveSaid(p);
    return other === undefined ? `${song} from place ${from} to ${to}` : `${song} and ${other}, places ${from} and ${to}`;
  }

  // The same for people: asked for, or done.
  moveSaid(p, done) {
    const list = ordered(this.s.queue), at = (id) => list.findIndex((q) => q.qid === id);
    const name = (i) => `${list[i]?.title} (${this.s.singers[list[i]?.gid]?.name ?? ''})`, a = at(p.qid), b = at(p.with);
    return p.with === undefined ? { code: done ? 'queue.moved' : 'queue.move', song: name(a), from: a + 1, to: this.aim(p) + 1 } : { code: done ? 'queue.swapped' : 'queue.swap', song: name(a), other: name(b), from: a + 1, to: b + 1 };
  }

  // Moves songs for an add-on: one joins the round it lands in, as the host's own move does; two swapped trade places and
  // rounds. The songs, and the add-on's row in the Add-ons tab, say which add-on moved them. Returns that line.
  moveNow(p) {
    const { s } = this, { addon, qid, with: other } = p, line = `${other === undefined ? 'Moved' : 'Swapped'} ${this.moveWords(p)}`, words = this.moveSaid(p, true);
    s.queue = other === undefined ? move(s.queue, qid, this.aim(p)) : swap(s.queue, qid, other);
    for (const q of s.queue) if (q.qid === qid || q.qid === other) { q.moved = { code: 'queue.movedBy', names: this.titled([addon]) }; this.settle(q.gid); }
    s.shown ??= {};
    s.shown.card = { ...s.shown.card, [addon]: words };
    this.commit();
    return line;
  }

  // A move an add-on asked for is over: accepted, turned down, or dropped. Only that add-on is told.
  // to: the place it went to, when that isn't the one asked for (songs ahead left meanwhile).
  answered(p, accepted, why, to = p.to) {
    this.s.proposals = (this.s.proposals ?? []).filter((x) => x !== p);
    const helper = this.helper();
    if (helper) this.send(helper, { type: 'event', name: 'move_answered', addon: p.addon,
      data: { qid: p.qid, ...(p.with !== undefined ? { with: p.with } : { to }), accepted, why } });
  }

  // Takes a request off the waiting list and returns it.
  answer(match) {
    const gone = this.s.pending.find(match);
    if (gone) {
      this.s.pending = this.s.pending.filter((q) => q !== gone);
      this.commit();
    }
    return gone;
  }

  // With nothing playing, a newcomer joins the earliest round still waiting.
  lowestRound() {
    return this.s.queue.length ? ordered(this.s.queue)[0].round : 1;
  }

  // After a removal, the singer's next song can use the freed turn.
  drop(match) {
    const gone = this.s.queue.find(match);
    if (!gone) return;
    this.remember(gone, 'removed');
    this.s.queue = this.s.queue.filter((q) => q !== gone);
    this.settle(gone.gid);
    this.commit();
  }

  settle(gid) {
    const rounds = [...this.s.queue, this.s.current].filter((q) => q?.gid === gid).map((q) => q.round);
    this.s.singers[gid].last = Math.max(0, ...rounds);
  }

  // A song as add-ons are told of it.
  entry(q) {
    // singer_id: the id of whoever is singing, the same one a guest has when they press something, so an add-on can
    // tell that a guest is the singer (no voting for yourself) even when two people share a name.
    return { qid: q.qid, song: q.song, title: q.title, artist: q.artist, singer: this.s.singers[q.gid]?.name ?? '', singer_id: guestId(q.gid) };
  }

  // An add-on's effect (machine.effects) with one of its choices, on a song waiting: to be made, under its R2 key, which
  // names the song's audio revision, so a render of audio since replaced is never asked for or accepted again.
  newFx(e, choice, song) {
    return { addon: e.id, choice, version: e.version, key: `${e.id}/${pathSafe(e.version)}/${this.s.audioRev?.[song] ?? 0}/${pathSafe(choice)}`, state: 'making' };
  }

  // A song's audio was replaced (made again, a store's copy) or it was deleted: a new revision, and the songs waiting
  // with an effect on it are rendered again under it. Renders of older revisions are cleaned up after (pruneFx).
  newAudio(id) {
    this.s.audioRev = { ...this.s.audioRev, [id]: (this.s.audioRev?.[id] ?? 0) + 1 };
    for (const q of this.s.queue) if (q.song === id && q.fx) q.fx = this.newFx({ id: q.fx.addon, version: q.fx.version }, q.fx.choice, id);
  }

  // Best effort: removes a song's renders that can't be asked for any more, those of a revision older than its audio's
  // as this cleanup starts (one that runs late never touches a newer one's), but never the one the song up now plays, so
  // a TV that loads it again still can. A failure is logged, and what is left goes at the song's next cleanup (its audio
  // replaced, it ending, it deleted: deleting raises the revision too).
  async pruneFx(id) {
    const rev = this.s.audioRev?.[id] ?? 0, up = this.s.current?.song === id && this.s.current.fx && `songs/${id}/fx/${this.s.current.fx.key}/`;
    try {
      if (this.env.FX_CLEANUP_FAILS === id) throw new Error('made to fail by test/party.check.mjs');
      for (let cursor; ;) {
        const page = await this.env.AUDIO.list({ prefix: `songs/${id}/fx/`, cursor });
        const old = page.objects.map((o) => o.key).filter((k) => Number(k.split('/')[5]) < rev && !(up && k.startsWith(up)));
        if (old.length) await this.env.AUDIO.delete(old);
        if (!page.truncated) return;
        cursor = page.cursor;
      }
    } catch (e) {
      console.warn(`Couldn't clean up the effects on ${id}: ${e}`);
    }
  }

  // A song is no longer up (it ended, was skipped, or a new party began): the render it played may be of audio replaced
  // meanwhile, kept only for it, and can go now.
  ended(was) {
    if (was?.fx && was.fx.key.split('/')[2] !== String(this.s.audioRev?.[was.song] ?? 0)) this.ctx.waitUntil(this.pruneFx(was.song));
  }

  // Takes a saved song out of the library for good: its row and its files. Not while it is in the queue or playing.
  // told: the host did it, so add-ons hear of it (a store passes it on); a store doing it itself is not told back.
  async forget(id, told) {
    const { s } = this;
    if ([s.current, ...s.queue, ...s.pending, ...(s.gating ?? [])].some((q) => q?.song === id)) return false;
    const row = await this.env.DB.prepare('SELECT title, artist FROM songs WHERE id = ?').bind(id).first();
    if (!row) return false;
    await this.env.DB.prepare('DELETE FROM songs WHERE id = ?').bind(id).run();
    await this.env.AUDIO.delete(Object.keys(FILES).map((name) => `songs/${id}/${name}`));
    this.newAudio(id); // a render still under way lands where nobody looks
    delete s.jobs[id];
    s.wishes = s.wishes.filter((w) => w.song !== id);
    await this.matchPacks();
    for (const w of [...this.byRole('guest'), ...this.byRole('admin')]) this.send(w, { type: 'catalogue' });
    if (told) this.tell('song_removed', { id, title: row.title, artist: row.artist });
    this.commit();
    await this.pruneFx(id);
    return true;
  }

  // Packs' song lists name songs by title and artist, so they work with anyone's library. They are matched to the
  // songs here when the helper sends them (after its hello) and whenever a song is saved or deleted, and shown after
  // the host's lists. A list's id is "pack-", its pack's name and its place in the pack, so it stays the same when
  // other packs come and go. The host can hide one from guests (s.packHidden), and nothing else.
  packs() {
    return (this.packed ??= this.ctx.storage.kv.get('packs') ?? { named: [], lists: [] });
  }

  async matchPacks() {
    const p = this.packs(), key = (x) => String(x ?? '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');
    if (!p.named.length) return;
    let songs;
    try { // the same songs the pages load (/api/songs)
      songs = await readSongs(this.env.DB, 'id, title, artist');
    } catch { return; } // the lists stay as they were
    const by = new Map(); // a song by its title, and by its title and artist
    for (const s of songs) for (const k of [key(s.title), `${key(s.title)}|${key(s.artist)}`]) {
      const ids = by.get(k);
      if (ids) ids.push(s.id);
      else by.set(k, [s.id]);
    }
    p.lists = p.named.map((l) => ({ id: l.id, name: l.name,
      songs: [...new Set(l.songs.flatMap((x) => by.get(x.artist ? `${key(x.title)}|${key(x.artist)}` : key(x.title)) ?? []))].slice(0, MAX_LIST_SONGS) }));
    this.ctx.storage.kv.put('packs', p);
  }

  // The lists the host made (not the built-in charts), as add-ons are told them and may set them.
  ownLists() {
    return this.s.lists.filter((l) => !l.id.startsWith('chart')).map((l) => ({ name: l.name, songs: l.songs, hidden: l.hidden }));
  }

  // Tells the helper's add-ons that something happened at the party (helper/addons.py: opensing.on).
  tell(name, data) {
    const helper = this.helper();
    if (!helper) return;
    if (name === 'party_started') this.s.toldSession = this.s.session.started; // hello() tells a helper that missed it
    this.send(helper, { type: 'event', name, data });
  }

  // So admin can put a song back after a mistake.
  remember(q, how) {
    const { gid, colour, song, title, artist } = q;
    this.s.history.unshift({ hid: ++this.s.seq, gid, colour, song, title, artist, how, at: Date.now() });
    this.s.history.length = Math.min(this.s.history.length, MAX_HISTORY);
  }

  // Moves on to the first song that's ready, and either starts it or shows the holding screen first.
  advance(start) {
    const ended = !!this.s.current, was = this.s.current;
    // A song that never started (the host chose Next singer during the break) was skipped.
    if (this.s.current) {
      this.tell('song_ended', { ...this.entry(this.s.current), how: this.s.rest ? 'skipped' : 'sung' });
      this.remember(this.s.current, this.s.rest ? 'skipped' : 'sung');
    }
    const pick = nextReady(this.s.queue, this.s.jobs);
    // Its effect is settled now and never changes while it is up, so a TV that loads it again hears the same: one that
    // isn't ready is dropped, and the song plays as it is (admin says so).
    if (pick?.fx?.state === 'ready') delete pick.fx.working;
    else if (pick?.fx) {
      pick.missed = { addon: pick.fx.addon, choice: pick.fx.choice, failed: pick.fx.state === 'failed' };
      delete pick.fx;
    }
    this.s.current = pick ?? null;
    this.s.queue = this.s.queue.filter((q) => q !== pick);
    this.ended(was);
    this.s.playing = !!pick && start;
    this.s.take++;
    this.s.rest = null;
    this.s.resumePos = 0;
    this.lastPos = null;
    if (pick && !start) this.rest();
    // A song ended or was skipped: a break, until the next song starts (commit) or a new party. Skipping the song up
    // next, or the countdown changing, is the same break.
    if (ended && !this.s.between) {
      this.s.between = { id: ++this.s.seq, stopped: false, next: pick?.qid ?? null };
      this.tell('break_started', this.breakNow());
    }
    this.commit();
  }

  // The song up next: the one waiting to start or, when the last one ready was skipped, the first ready since.
  upNext() {
    return this.s.current ?? nextReady(this.s.queue, this.s.jobs) ?? null;
  }

  // Another song is up next in the same break, as the host skipped the one add-ons were told of. While the helper is
  // off they can't be told: at its hello, then.
  nextChanged() {
    const next = this.upNext()?.qid ?? null;
    if (!this.s.between || this.s.between.next === next || !this.helper()) return;
    this.s.between.next = next;
    this.tell('break_changed', this.breakNow());
  }

  // The break as add-ons are told of it: its id, the song up next, if one is, and the seconds left, if it starts by itself.
  breakNow() {
    const until = this.s.rest?.until;
    return { id: this.s.between.id, next: this.upNext() && this.entry(this.upNext()), seconds: until ? Math.max(0, Math.round((until - Date.now()) / 1000)) : null };
  }

  // next: the song starting, or null for a new party. An add-on's music stops with the break.
  endBreak(next) {
    this.s.between = null;
    this.s.music = null;
    this.tell('break_ended', { next });
  }

  rest() {
    const until = this.s.set.auto ? Date.now() + (Number(this.env.BREAK_SECONDS) || this.s.set.gap) * 1000 : null;
    this.s.rest = { until };
    this.wake();
  }

  // The party's one alarm: at the end of the break's countdown, or when the first request waiting for add-ons' gates runs
  // out of time, whichever comes first.
  wake() {
    const at = Math.min(this.s.rest?.until || Infinity, ...(this.s.gating ?? []).map((g) => g.until));
    if (at < Infinity) this.ctx.storage.setAlarm(at);
    else this.ctx.waitUntil(this.ctx.storage.deleteAlarm());
  }

  // The break may have been skipped, stopped or started again since this alarm was set, and requests answered.
  alarm() {
    for (const g of (this.s.gating ?? []).filter((x) => x.until <= Date.now())) this.gated(g, 'host', { code: 'gate.late', names: this.titled(g.gates) });
    const until = this.s.rest?.until;
    if (until && Date.now() >= until) this.play({ qid: this.s.current.qid, on: true });
    this.wake();
  }

  pauseOnLaunch() {
    if (this.s.current) {
      this.s.playing = false;
      this.s.started = null; // add-ons started again with the app: they hear song_started when it carries on
      this.s.take++;
      this.lastPos = null;
      if (this.s.rest?.until) {
        this.s.rest = { until: null };
        this.wake();
      }
      this.commit();
    }
  }

  savePos(pos, { flush = false, trailing = false } = {}) {
    this.s.resumePos = Math.max(0, Number.isFinite(pos) ? pos : 0);
    if (flush || Date.now() - this.lastPosSave >= 5000) {
      clearTimeout(this.posTimer);
      this.posTimer = null;
      this.lastPosSave = Date.now();
      this.ctx.storage.kv.put('state', this.s);
    } else if (trailing && !this.posTimer) {
      this.posTimer = setTimeout(() => {
        this.posTimer = null;
        this.lastPosSave = Date.now();
        this.ctx.storage.kv.put('state', this.s);
      }, 1000);
    }
  }

  play(m) {
    if (!this.s.current || m.qid !== this.s.current.qid) return;
    if (!m.on && this.s.playing) {
      const tv = this.byRole('tv')[0], raw = tv && this.who(tv).player;
      const measured = this.lastPos?.take === this.s.take ? this.lastPos.pos
        : (raw && raw.take === this.s.take && (raw.phase === 'playing' || raw.phase === 'paused') && Number.isFinite(raw.pos) ? raw.pos : null);
      if (measured !== null) this.s.resumePos = Math.max(0, measured);
    }
    this.s.playing = !!m.on;
    if (m.on) this.s.rest = null;
    this.commit();
  }

  // The TV page. A look is how an add-on of the helper's restyles it (helper/addons.py: opensing.tv_look): there is no
  // setting for it, the TV simply wears the look while that add-on is on. The page asks for it, and says so if it had
  // to take it off because the join code no longer showed. It stays off until the add-on changes.
  screen(ws, m) {
    const look = this.ctx.storage.kv.get('look');
    if (m.type === 'look') {
      const on = look && !this.s.look?.problem;
      this.send(ws, { type: 'look', id: on ? look.id : '', css: on ? look.css : '', logo: on ? look.logo : '' });
    } else if (m.type === 'lookRefused' && look && m.id === look.id && this.s.look && !this.s.look.problem) {
      this.s.look.problem = LOOK_OFF[m.why] ?? LOOK_OFF.hid;
      this.s.lookStamp = Date.now();
      this.commit();
    }
  }

  // Where the TV is in the song, for the helper's voice mix (add-ons' listeners, effects that follow the song): its
  // position and the moment it measured it (at: the TV's own Date.now(), so Wi-Fi's delay doesn't count), moved onto this
  // computer's clock. The TV's clock may be set differently, so the smallest gap between its time and the time its
  // reports arrive, over its last 20, is taken as the difference: the Wi-Fi only ever adds to it. With no time from the
  // TV (an older page), the moment it arrived. Kept in memory, for a helper that connects during the song.
  tellClock(ws, playing, pos, at) {
    const now = Date.now(), q = this.s.current;
    if (this.skew?.ws !== ws) this.skew = { ws, gaps: [], odd: null };
    if (Number.isFinite(at)) {
      // A gap more than 2 s from the one in use is either one report held up on the Wi-Fi (left out) or the TV's clock
      // set again: once two reports in a row agree on the new gap, the history starts afresh from them, rather than
      // mapping by the old difference for up to 19 more reports.
      const gap = now - at, odd = this.skew.gaps.length && Math.abs(gap - Math.min(...this.skew.gaps)) > 2000;
      if (!odd) this.skew = { ...this.skew, gaps: [...this.skew.gaps.slice(-19), gap], odd: null };
      else if (this.skew.odd !== null && Math.abs(gap - this.skew.odd) <= 2000) this.skew = { ...this.skew, gaps: [this.skew.odd, gap], odd: null };
      else this.skew.odd = gap;
    }
    const when = Number.isFinite(at) ? at + Math.min(...this.skew.gaps) : now;
    const fade = this.clock?.take === this.s.take ? this.clock.fade ?? null : null; // where the host ended this take early (admin's next), song seconds
    this.clock = { type: 'clock', take: this.s.take, qid: q.qid, song: q.song, fx: q.fx?.state === 'ready' ? q.fx.key : null, playing, pos: Number.isFinite(pos) ? pos : 0, at: when, fade };
    const helper = this.helper();
    if (helper) this.clockTo(helper);
  }

  // The clock as the helper gets it: with the TV's track sliders (an output plays the song as the TV does) and when it was
  // sent, by this Worker's clock, so a helper on another computer can move it onto its own (helper.py, Helper.here).
  clockTo(ws) {
    const { lead, lead1, lead2, bvox } = this.s.set;
    this.send(ws, { ...this.clock, vol: { lead, lead1, lead2, bvox }, sent: Date.now() });
  }

  tv(ws, me, m) {
    if (m.type === 'player' && PHASES.includes(m.phase)) {
      const time = (v, low = 0) => (Number.isFinite(v) ? Math.max(low, v) : 0);
      // Just before a song starts, its position is a little below 0.
      const player = { phase: m.phase, take: m.take, pos: time(m.pos, -5), dur: time(m.dur), duet: m.duet === true, bvox: m.bvox === true, error: said(m.error, 200), at: Date.now() };
      const wasPhase = me.player?.phase;
      ws.serializeAttachment({ ...me, player });
      if (this.s.current && m.take === this.s.take && (m.phase === 'playing' || m.phase === 'paused')) {
        this.lastPos = { take: m.take, pos: Math.max(0, player.pos) };
        // Every measured position counts, in arrival order, so an older heartbeat can't undo a seek it answers.
        this.savePos(player.pos, m.phase !== 'paused' ? {} : wasPhase !== 'paused' ? { flush: true } : { trailing: true });
      }
      if (this.s.current && m.take === this.s.take) this.tellClock(ws, m.phase === 'playing', player.pos, m.at);
      this.broadcast();
    } else if (m.type === 'pos' && this.s.current && m.take === this.s.take && Number.isFinite(m.pos)) {
      // Silent position heartbeat for mid-song restart recovery: don't broadcast or snap the TV clock.
      this.lastPos = { take: m.take, pos: Math.max(0, m.pos) };
      this.savePos(m.pos);
      this.tellClock(ws, me.player?.phase === 'playing', m.pos, m.at);
    } else if (m.type === 'fading' && this.s.current && m.take === this.s.take && Number.isFinite(m.pos) && this.clock?.take === m.take && this.clock.fade == null) {
      // The TV began the host's early end at its own song position (after any seek): the helper's outputs fade from
      // there, in song time, so a pause mid-fade pauses it too (tellClock keeps it for the rest of this take).
      this.clock = { ...this.clock, fade: Math.max(0, m.pos) };
      if (this.helper()) this.clockTo(this.helper());
    } else if (m.type === 'ended') {
      // The take stops a repeated message from skipping the next song.
      if (this.s.current && m.take === this.s.take) this.advance(false);
    } else if (m.type === 'musicEnded' && m.stamp === this.s.music?.stamp) { // an add-on's music played to its end, or couldn't play
      this.s.music = null;
      this.commit();
    }
  }

  async admin(ws, me, m) {
    if (m.type === 'hostPress') { // the host pressed an add-on's button: on a song in the queue, or on its card
      const helper = this.helper(), machine = helper && this.who(helper).machine;
      const q = this.s.queue.find((x) => x.qid === m.qid), card = machine?.host?.find((c) => c.id === m.addon);
      const xid = crypto.randomUUID();
      if (q && machine?.hostButtons?.some((b) => b.id === m.addon)) {
        ws.serializeAttachment({ ...me, xid });
        this.send(helper, { type: 'guest', rid: xid, addon: m.addon, host: true, entry: this.entry(q) });
      } else if (m.qid === undefined && card?.actions.some((a) => a.name === m.action)) {
        ws.serializeAttachment({ ...me, xid });
        this.send(helper, { type: 'guest', rid: xid, addon: card.id, host: true, action: m.action, values: Object.fromEntries(card.fields.map((f) => [f.name, clean(m.values?.[f.name], 300)])) });
      }
      return;
    }
    if (m.type === 'songPress') return this.songPress(ws, me, m, false);
    if (m.type === 'look') return this.screen(ws, { type: 'look' }); // the TV preview in admin wears the look too
    const { s } = this;
    if (me.remote) {
      if (!REMOTE_TYPES.has(m.type)) return;
      if (m.type === 'set') m = Object.fromEntries(Object.entries(m).filter(([k]) => REMOTE_SET.has(k)));
    }
    if (m.type === 'search') {
      this.search(ws, me, m);
    } else if (m.type === 'next') {
      // "from" stops a double click or a second admin page from skipping two songs.
      // The first song starts at once. After that, there's a break between songs.
      if ((s.current?.qid ?? null) !== (m.from ?? null)) return;
      // The TV fades the song out, then says it has ended. If it isn't playing, there's nothing to fade.
      const tv = this.byRole('tv')[0], player = tv && this.who(tv).player;
      if (m.fade && s.playing && player?.phase === 'playing' && player.take === s.take) {
        this.send(tv, { type: 'fade', take: s.take }); // it says where it began (fading): the helper's outputs follow
      } else this.advance(!s.current);
    } else if (m.type === 'play') {
      this.play(m);
    } else if (m.type === 'moreTime' && s.rest?.until && m.take === s.take) {
      s.rest.until = Math.min(Date.now() + 600_000, Math.max(Date.now(), s.rest.until) + 30_000); // a break is 10 minutes at most
      this.wake();
      this.commit();
    } else if (m.type === 'newSession') {
      // A fresh queue, singers, requests and played list, with the host's code. Songs, lists and settings stay.
      const code = codeOf(m.code);
      if (!CODE.test(code)) return;
      // Closed requests would keep everyone out of the new session, so they open again.
      if (s.set.requests === 'closed') s.set.requests = 'open';
      if (s.between) this.endBreak(null);
      const was = s.current;
      Object.assign(s, { session: { code, started: Date.now() }, current: null, queue: [], pending: [], gating: [], singers: {}, history: [], playing: false, rest: null, resumePos: 0,
        labels: {}, shown: s.shown?.switch ? { switch: s.shown.switch } : {}, started: null }); // what add-ons were showing belonged to the last party; their switches stay as they are
      this.ctx.storage.kv.put('pageData', {}); // and so did what they told their pages
      this.tell('party_started', {}); // so add-ons can start afresh too: scores, votes
      this.ended(was);
      s.take++;
      this.lastPos = null;
      // Phones from the last session must not add to this one. 4003 tells them to ask for the new code.
      for (const w of this.byRole('guest')) {
        w.serializeAttachment({ role: 'ended' });
        w.close(4003, 'New session');
      }
      this.commit();
    } else if (m.type === 'restart') {
      if (!s.current || m.qid !== s.current.qid) return;
      s.playing = true;
      s.rest = null;
      s.resumePos = 0;
      s.take++;
      this.lastPos = null;
      this.commit();
    } else if (m.type === 'seek' && s.current && !s.rest && m.take === s.take && Number.isFinite(m.pos)) { // no seeking into a song that hasn't started
      const pos = Math.max(0, m.pos);
      this.lastPos = { take: s.take, pos };
      this.savePos(pos, { trailing: true });
      for (const x of this.byRole('tv')) this.send(x, { type: 'seek', take: s.take, pos });
    } else if (m.type === 'set') {
      const { auto, gap } = s.set;
      for (const [k, [low, high]] of Object.entries(RANGES)) {
        if (Number.isFinite(m[k])) s.set[k] = Math.max(low, Math.min(high, Math.round(m[k])));
      }
      if (m.language === '' || isLanguage(m.language)) s.set.language = m.language; // '': the computer's
      for (const [k, allowed] of Object.entries(CHOICES)) if (allowed.includes(m[k])) s.set[k] = m[k];
      // Songs can also be made wherever an add-on of the helper's makes them.
      if (this.helper() && this.who(this.helper()).machine?.makers?.some((x) => x.id === m.maker && x.ready)) s.set.maker = m.maker;
      // The music folders on the helper's computer, one per line, chosen in the app. Only the helper reads them.
      // A path too long to be one is left out whole, never cut short, and so is any folder past the 20th.
      if (typeof m.folder === 'string') s.set.folder = [...new Set(m.folder.split(/\r?\n/).map((f) => f.trim()).filter((f) => f && f.length <= 400))].slice(0, 20).join('\n');
      if (s.rest && (s.set.auto !== auto || s.set.gap !== gap)) this.rest(); // starts, stops or restarts the countdown
      // A track slider moved: the helper's outputs follow it now, not at the TV's next report.
      if (['lead', 'lead1', 'lead2', 'bvox'].some((k) => Number.isFinite(m[k])) && s.current && this.clock?.take === s.take && this.helper()) this.clockTo(this.helper());
      this.commit();
    } else if (m.type === 'move') {
      const q = s.queue.find((x) => x.qid === m.qid);
      if (!q) return;
      s.queue = move(s.queue, m.qid, m.to);
      this.settle(q.gid);
      this.commit();
    } else if (m.type === 'remove') {
      this.drop((q) => q.qid === m.qid);
    } else if (m.type === 'add') {
      const name = clean(m.name, 24);
      const found = name && (await this.song(m.id, m));
      if (!found) return;
      const gid = this.singer(name);
      this.send(ws, { type: 'added', title: found.title, name: s.singers[gid].name });
      this.enqueue(gid, found);
    } else if (m.type === 'remote') {
      // Admin on another device: its password, and on or off. A new password or turning it off sends those devices away.
      const password = typeof m.password === 'string' ? m.password : '';
      if (password && (password.length < 6 || password.length > 100)) return;
      if (password) {
        const salt = crypto.randomUUID();
        s.remote = { on: !!s.remote?.on, salt, hash: await digest(salt, password) };
      }
      if (typeof m.on === 'boolean') s.remote = { ...s.remote, on: m.on && !!s.remote?.hash };
      if (password || !s.remote?.on) {
        for (const w of this.byRole('admin')) {
          if (!this.who(w).remote) continue;
          this.send(w, { type: 'denied' });
          w.serializeAttachment({ role: 'replaced' });
          w.close(4001, 'Wrong host key');
        }
      }
      this.commit();
    } else if (m.type === 'stopMusic') { // the host stops an add-on's music between songs, for the rest of this break
      s.music = null;
      if (s.between) s.between.stopped = true;
      this.commit();
    } else if (m.type === 'fx') { // the host chose an add-on's effect for a song waiting, or Off (no choice): it replaces the last
      const q = s.queue.find((x) => x.qid === m.qid), helper = this.helper();
      const e = helper && this.who(helper).machine?.effects?.find((x) => x.id === m.addon);
      if (!q) return;
      if (m.choice === null || m.choice === undefined) delete q.fx;
      else if (e?.choices.some((c) => c.value === m.choice)) q.fx = this.newFx(e, m.choice, q.song);
      else return;
      this.commit();
    } else if (m.type === 'answerMove') { // the host accepts or turns down a move an add-on asked for
      const p = (s.proposals ?? []).find((x) => x.pid === m.pid);
      if (!p) return this.send(ws, { type: 'note', text: { code: 'host.moveGone' } });
      if (m.yes !== true) {
        this.answered(p, false, 'turned down');
        return this.commit();
      }
      s.proposals = s.proposals.filter((x) => x !== p);
      const to = p.with === undefined ? this.aim(p) : undefined;
      if (to !== undefined && ordered(s.queue).findIndex((q) => q.qid === p.qid) === to) { // there already: nothing to move
        this.answered(p, true, 'already there', to);
        return this.commit();
      }
      this.moveNow(p); // as many places from where it is now
      this.answered(p, true, 'accepted', to); // after its queue_changed
    } else if (m.type === 'uncast') {
      for (const x of this.byRole('screen')) if (this.who(x).cast) this.send(x, { type: 'uncast' });
    } else if (m.type === 'again') {
      // Back to the end of the queue, for the same singer.
      const h = s.history.find((x) => x.hid === m.hid);
      const found = h && s.singers[h.gid] && (await this.song(h.song, h));
      // Another click may have put the song back while we looked it up, or a new party may have begun.
      const at = s.history.indexOf(h);
      if (!found || at < 0) return;
      s.history.splice(at, 1);
      this.enqueue(h.gid, found, h);
    } else if (m.type === 'approve') {
      // The song looked up first, then taken off the waiting list and queued in one go, so a crash between can't lose it.
      const q = s.pending.find((x) => x.qid === m.qid);
      const found = q && (await this.song(q.song, q));
      if (found && this.answer((x) => x === q)) this.enqueue(q.gid, found, q);
    } else if (m.type === 'decline') {
      this.answer((q) => q.qid === m.qid);
    } else if (m.type === 'make' && Array.isArray(m.items)) {
      const { results } = await this.env.DB.prepare('SELECT id FROM songs').all();
      const have = new Set([...results.map((r) => r.id), ...s.wishes.map((w) => w.song)]);
      for (const x of m.items) {
        const title = clean(x?.title, 150);
        if (typeof x?.id !== 'string' || !ID.test(x.id) || !title || have.has(x.id) || s.wishes.length >= MAX_WISHES) continue;
        have.add(x.id);
        s.wishes.push({ song: x.id, title, artist: clean(x.artist, 100) });
        s.jobs[x.id] ??= { stage: 'waiting' };
      }
      this.commit();
    } else if (m.type === 'unmake') {
      s.wishes = s.wishes.filter((w) => w.song !== m.id);
      this.commit();
    } else if (m.type === 'list') {
      this.editList(m);
    } else if (m.type === 'files') {
      this.files(ws, me, m);
    } else if (m.type === 'fastNotice') { // admin has shown it: once per install
      delete s.fastNotice;
      this.commit();
    } else if (m.type === 'reloadHelper') {
      // After the app changed an add-on: the helper looks again and says hello again.
      const helper = this.helper(), addon = typeof m.addon === 'string' && clean(m.addon, 40); // or at that one only
      if (helper) this.send(helper, { type: 'reload', ...(addon && { addon }) });
      else if (addon) (this.toReload ??= new Set()).add(addon); // it is away for another one's save: told when it is back
    } else if (m.type === 'deleteSong' && typeof m.id === 'string' && ID.test(m.id)) {
      if (!(await this.forget(m.id, true))) this.send(ws, { type: 'note', text: { code: 'host.inQueue' } });
    } else if (m.type === 'remake' && typeof m.id === 'string' && ID.test(m.id) && !s.jobs[m.id]) {
      // Made again from its original recording, with what this OpenSing makes songs with now. It stays playable meanwhile.
      const row = await this.env.DB.prepare('SELECT title, artist, stats FROM songs WHERE id = ?').bind(m.id).first();
      if (!row) return;
      let was = {};
      try { was = JSON.parse(row.stats || '{}'); } catch { /* none */ }
      // What the host chose last time, duet or single singer, holds until they choose again. A duet this computer
      // found by itself isn't a choice: it is looked for again.
      const duet = typeof m.duet === 'boolean' ? m.duet : was.forced_duet;
      // The way chosen in its Make again menu. Duet or single singer keeps the way it was made, if it has one.
      const mode = [m.mode, Array.isArray(was.models) && was.mode].find((x) => MODES.includes(x));
      s.wishes = [...s.wishes.filter((w) => w.song !== m.id), { song: m.id, title: row.title, artist: row.artist }];
      s.jobs[m.id] = { stage: 'waiting', remake: true, ...(typeof duet === 'boolean' && { duet }), ...(mode && { mode }) };
      this.commit();
    } else if (m.type === 'setLineVoices' && typeof m.id === 'string' && ID.test(m.id)) {
      const refuse = (error) => this.send(ws, { type: 'lineVoicesSaved', id: m.id, ok: false, error, ...(Number.isInteger(m.seq) && { seq: m.seq }) });
      if (s.jobs[m.id] && s.jobs[m.id].stage !== 'failed') return refuse({ code: 'lines.making' });
      if (typeof m.etag !== 'string' || !m.etag) return refuse({ code: 'lines.noVersion' });
      if (!Array.isArray(m.changes) || m.changes.some((c) => !Number.isInteger(c?.i) || c.i < 0 || (c.who !== 0 && c.who !== 1 && c.who !== 2))) {
        return refuse({ code: 'lines.badChoice' });
      }
      if (!m.changes.length) return this.send(ws, { type: 'lineVoicesSaved', id: m.id, ok: true, ...(Number.isInteger(m.seq) && { seq: m.seq }) });
      const obj = await this.env.AUDIO.get(`songs/${m.id}/lyrics.json`);
      if (!obj) return refuse({ code: 'lines.noFile' });
      if (obj.httpEtag !== m.etag && obj.etag !== m.etag) return refuse({ code: 'lines.changed' });
      let data;
      try { data = JSON.parse(await obj.text()); } catch { return refuse({ code: 'lines.badFile' }); }
      if (!Array.isArray(data?.lines)) return refuse({ code: 'lines.none' });
      if (m.changes.some((c) => c.i >= data.lines.length)) return refuse({ code: 'lines.changed' });
      const lines = data.lines.map((l) => ({ ...l }));
      for (const { i, who } of m.changes) lines[i].who = who;
      data.lines = lines;
      const saved = await this.env.AUDIO.put(`songs/${m.id}/lyrics.json`, JSON.stringify(data), {
        onlyIf: { etagMatches: obj.etag },
        httpMetadata: { contentType: 'application/json' },
      });
      if (!saved) return refuse({ code: 'lines.raced' });
      this.send(ws, { type: 'lineVoicesSaved', id: m.id, ok: true, ...(Number.isInteger(m.seq) && { seq: m.seq }) });
      // The TV and the player take it at once if it's the song they have (#216): its colours and its voices' mix.
      // Admin's TV preview is the TV page connected as admin, so admins are told too.
      const who = lines.map((l) => l.who ?? null);
      for (const x of [...this.byRole('tv'), ...this.byRole('screen'), ...this.byRole('admin')]) this.send(x, { type: 'lineVoices', id: m.id, who });
    } else if (m.type === 'retry' && Object.hasOwn(s.jobs, m.id) && s.jobs[m.id].stage === 'failed') {
      // maker: Try again, somewhere an add-on makes songs. A Make again is tried again as one, from what was saved,
      // unless the host uploads its audio instead.
      // The host's choice of duet or not is kept too.
      const { remake, duet, mode } = s.jobs[m.id];
      s.jobs[m.id] = { stage: 'waiting', upload: !!m.upload, ...(remake && !m.upload && { remake: true }), ...(typeof duet === 'boolean' && { duet }), ...(mode && { mode }), ...(typeof m.maker === 'string' && { maker: clean(m.maker, 40) }) };
      this.commit();
    }
  }

  // Lists only change from admin. Songs are saved by ID, so a list can include songs that aren't made yet.
  editList(m) {
    const { s } = this, name = clean(m.name, 40), song = typeof m.song === 'string' && ID.test(m.song) ? m.song : null;
    if (m.op === 'hide' && this.packs().lists.some((l) => l.id === m.id)) { // a pack's list: the host may only hide it from guests
      s.packHidden = { ...s.packHidden, [m.id]: m.hidden === true };
      return this.commit();
    }
    const list = s.lists.find((l) => l.id === m.id);
    if (m.op === 'create') {
      if (!name || s.lists.length >= MAX_LISTS) return;
      s.lists.push({ id: `list${++s.seq}`, name, songs: song ? [song] : [], hidden: false });
    } else if (!list) {
      return;
    } else if (m.op === 'rename' && name) {
      list.name = name;
    } else if (m.op === 'hide') {
      list.hidden = m.hidden === true;
    } else if (m.op === 'delete') {
      s.lists = s.lists.filter((l) => l !== list);
    } else if (m.op === 'move' && Number.isInteger(m.to) && m.to >= 0 && m.to < s.lists.length) {
      s.lists = s.lists.filter((l) => l !== list);
      s.lists.splice(m.to, 0, list);
    } else if (m.op === 'add' && song && !list.songs.includes(song) && list.songs.length < MAX_LIST_SONGS) {
      list.songs.push(song);
    } else if (m.op === 'remove' && song) {
      list.songs = list.songs.filter((x) => x !== song);
    } else return;
    this.commit();
    this.tell('lists_changed', { lists: this.ownLists() }); // for add-ons that keep the lists somewhere else too
  }

  async fromHelper(m) {
    if (m.type === 'files' && m.browse) { // a store's page: the page that asked may ask for the one it wants now
      const ws = [...this.byRole('guest'), ...this.byRole('admin')].find((w) => this.who(w).bid === m.rid);
      if (!ws) return;
      const me = this.who(ws), next = me.bnext;
      ws.serializeAttachment({ ...me, bid: null, bnext: null });
      if (next) this.files(ws, this.who(ws), next);
      if (me.fid !== m.rid) return; // they moved on since
    }
    if (m.type === 'files') {
      const ws = [...this.byRole('guest'), ...this.byRole('admin')].find((w) => this.who(w).fid === m.rid);
      if (!ws) return; // they have typed again since, or gone
      const items = Array.isArray(m.items) ? m.items.filter((i) => ID.test(i?.id)).slice(0, m.browse ? 50 : 20)
        .map((i) => ({ id: i.id, title: clean(i.title, 150), artist: clean(i.artist, 100), duration: Number(i.duration) || 0, kind: i.kind === 'audio' ? undefined : clean(i.kind, 30) || undefined, store: clean(i.store, 60) || undefined })) : null;
      // How far the helper has got reading the music folder: while it says, the page asks again for what it shows.
      const reading = said(m.reading, 120) || undefined;
      if (m.browse) return this.send(ws, { type: 'files', browse: clean(m.browse, 40), page: Number.isInteger(m.page) ? m.page : 0, items: items ?? [], more: m.more === true, error: said(m.error, 200) || undefined, reading });
      // Admin is told which music folders can't be found. Guests never see the host's paths.
      const missing = this.who(ws)?.role === 'admin' && Array.isArray(m.missing) ? m.missing.slice(0, 20).map((f) => clean(f, 400)) : undefined;
      return this.send(ws, { type: 'files', q: clean(m.q, 120), items, missing, reading });
    }
    if (m.type === 'results') {
      const ws = [...this.byRole('guest'), ...this.byRole('admin')].find((w) => this.who(w).rid === m.rid);
      const items = (Array.isArray(m.items) ? m.items : []).filter((i) => ID.test(i?.id)).slice(0, 8);
      return this.send(ws, { type: 'results', items, error: said(m.error, 200) || undefined });
    }
    if (m.type === 'gated') { // add-ons' request gates answered: an answer it doesn't know sends the request to the host
      const g = (this.s.gating ?? []).find((x) => x.qid === m.rid), reason = theirs(m.reason, 200);
      if (!g) return; // too late: it went to the host already
      if (Date.now() > g.until) return this.gated(g, 'host', { code: 'gate.late', names: this.titled(g.gates) }); // and the alarm hasn't come yet
      if (m.answer === 'no' && reason) return this.gated(g, 'no', reason);
      return this.gated(g, m.answer === 'in' ? 'in' : 'host', m.answer === 'in' || m.answer === 'host' ? (Array.isArray(m.note) ? m.note : [m.note]).slice(0, 5).map((x) => said(x, 200)).filter(Boolean) : { code: 'gate.odd', names: this.titled(g.gates) });
    }
    if (m.type === 'filled') {
      const ws = this.byRole('guest').find((w) => this.who(w).lid === m.rid), fields = this.who(this.helper())?.machine?.request ?? [];
      const values = fields.filter((f) => f.fill).map((f) => [f.name, clean(m.values?.[f.name], 200), f]).filter(([, v, f]) => v && (f.kind !== 'choice' || f.options.some((o) => o.value === v)));
      return ws && this.send(ws, { type: 'filled', n: m.n, values: Object.fromEntries(values) });
    }
    if (m.type === 'lock') { // an add-on's card has another PIN, or none, now
      const card = this.who(this.helper())?.machine?.guest?.find((c) => c.id === m.addon);
      if (!card || typeof m.pin !== 'string') return;
      if (m.pin) card.pin = m.pin.slice(0, 64);
      else delete card.pin;
      this.ctx.storage.kv.put('machine', this.machine);
      return this.commit();
    }
    if (m.type === 'guestDone') {
      if (typeof m.rid !== 'string') return; // it would match a phone that asked nothing
      if (m.pin === true) {
        const ws = this.byRole('guest').find((w) => this.who(w).pinId === m.rid);
        if (!ws) return;
        const { gid, ip } = this.who(ws), singer = this.s.singers[gid];
        if (m.ok !== true || typeof m.opened !== 'string' || !singer) return this.send(ws, { type: 'extra', addon: clean(m.addon, 40), ok: false, text: { code: 'guest.pin.wrong' } });
        this.tries?.delete(`pin ${m.addon} ${ip}`);
        singer.opened = { ...singer.opened, [m.addon]: m.opened };
        return this.commit(); // the card comes with the state, open
      }
      const ws = [...this.byRole('guest'), ...this.byRole('admin')].find((w) => this.who(w).xid === m.rid);
      return ws && this.send(ws, { type: 'extra', addon: clean(m.addon, 40), ok: m.ok === true, text: said(m.text, 300), toast: m.toast === true,
        ...(this.who(ws).role === 'guest' && typeof m.link === 'string' && m.link.length <= 2000 && /^https:\/\/[^\s@\\/?#]+([/?#][^\s\\]*)?$/.test(m.link) && URL.canParse(m.link) && { link: m.link }) }); // a page for this guest alone to open
    }
    if (m.type === 'pageDone') { // an add-on's answer to its page
      const ws = [...this.byRole('guest'), ...this.byRole('admin')].find((w) => this.who(w).pid === m.rid);
      return ws && this.send(ws, { type: 'pageAnswer', addon: m.addon, n: m.n, ok: m.ok === true, data: m.ok === true ? m.data ?? null : said(m.data, 300) });
    }
    if (m.type === 'page') { // an add-on's own page, one message each because they are big; which of them are on comes after ('pages')
      if (PAGE_ID.test(m.id) && PAGE_WHERE.includes(m.where) && typeof m.html === 'string' && m.html.length <= 300_000) this.ctx.storage.kv.put(`page:${m.id}:${m.where}`, { html: m.html, internet: m.internet === true, v: m.v });
      return;
    }
    if (m.type === 'pages') {
      const was = this.s.pages ?? [];
      this.s.pages = (Array.isArray(m.pages) ? m.pages : []).slice(0, 24).filter((p) => PAGE_ID.test(p?.id) && PAGE_WHERE.includes(p.where) && /^[0-9a-f]{12}$/.test(p.v)
          && this.ctx.storage.kv.get(`page:${p.id}:${p.where}`)?.v === p.v) // only one that came, as it is now
        .map((p) => ({ id: p.id, where: p.where, v: p.v, t: was.find((x) => x.id === p.id && x.where === p.where && x.v === p.v)?.t ?? crypto.randomUUID(), title: theirs(p.title, 40) || p.id, from: clean(p.from, 60) || p.id, height: Math.max(120, Math.min(600, Math.round(+p.height) || 320)) }));
      const on = new Set(this.s.pages.map((p) => `page:${p.id}:${p.where}`));
      for (const [k] of [...this.ctx.storage.kv.list({ prefix: 'page:' })]) if (!on.has(k)) this.ctx.storage.kv.delete(k);
      this.ctx.storage.kv.put('pageData', {}); // the helper sends what each add-on last said after this
      this.machine = { ...(this.machine ?? this.ctx.storage.kv.get('machine') ?? {}), pages: true };
      this.ctx.storage.kv.put('machine', this.machine);
      return this.commit();
    }
    if (m.type === 'pageData') { // opensing.page_send(): to its pages open now, and kept for one that opens later
      const to = PAGE_WHERE.filter((w) => (m.where == null || m.where === w) && this.s.pages?.some((p) => p.id === m.addon && p.where === w));
      const data = m.data ?? null;
      if (!to.length || !pageSays(data)) return;
      const all = this.ctx.storage.kv.get('pageData') ?? {};
      // again: sent as the helper connects, what the page was last told. Something newer may have come first.
      if (m.again && (this.newParty || to.every((w) => all[m.addon]?.[w] !== undefined))) return;
      this.ctx.storage.kv.put('pageData', { ...all, [m.addon]: { ...all[m.addon], ...Object.fromEntries(to.map((w) => [w, data])) } });
      for (const role of ['screen', 'admin', 'guest']) for (const ws of this.byRole(role)) for (const where of to) if (this.sees(role, where)) this.send(ws, { type: 'pageData', addon: m.addon, where, data });
      return;
    }
    if (m.type === 'join') { // an add-on's way in: where guests join, in place of this computer's own address
      const addon = clean(m.addon, 40), url = clean(m.url, 200);
      if (!/^[a-z0-9][a-z0-9-]{0,39}$/.test(addon)) return;
      const ok = /^https?:\/\/[^\s/?#]+[^\s]*$/i.test(url);
      // shown: the words to display for it, if the add-on wants other than the address itself.
      this.s.join = ok ? { addon, url: url.replace(/\/+$/, ''), shown: clean(m.shown, 60) } : this.s.join?.addon === addon ? null : this.s.join;
      return this.commit();
    }
    // A language pack's texts (helper/addons.py, language), kept apart from the party's state because they are long.
    // The stamp changes with them, and a page loads them again.
    if (m.type === 'language' && isLanguage(m.code) && !/^en(-xa)?$/i.test(m.code) && m.texts && typeof m.texts === 'object') {
      const texts = Object.fromEntries(Object.entries(m.texts).filter(([k, w]) => /^(addon\.[a-z0-9-]{1,40}|[a-z]\w*)(\.\w+)+$/.test(k) && typeof w === 'string' && w && w.length <= 2000).slice(0, 3000));
      const had = this.languages(), name = clean(m.name, 40) || m.code, key = `language:${m.code}`, beta = m.beta === true;
      if (had[m.code]?.name === name && !!had[m.code].beta === beta && JSON.stringify(this.ctx.storage.kv.get(key)) === JSON.stringify(texts)) return;
      if (!had[m.code] && Object.keys(had).length >= 40) return;
      this.ctx.storage.kv.put(key, texts);
      this.tongues = { ...had, [m.code]: { name, stamp: Date.now(), ...(beta && { beta }) } };
      this.ctx.storage.kv.put('languages', this.tongues);
      return this.commit();
    }
    if (m.type === 'languages' && Array.isArray(m.codes)) { // all there are now: the others' packs are gone or off
      const gone = Object.keys(this.languages()).filter((c) => !m.codes.includes(c));
      if (!gone.length) return;
      for (const c of gone) this.ctx.storage.kv.delete(`language:${c}`);
      this.tongues = Object.fromEntries(Object.entries(this.tongues).filter(([c]) => !gone.includes(c)));
      this.ctx.storage.kv.put('languages', this.tongues);
      return this.commit();
    }
    if (m.type === 'packLists' && Array.isArray(m.lists)) { // packs' song lists, sent after hello (matchPacks)
      const n = new Map(); // each pack's lists so far (any name, even "constructor")
      this.packs().named = m.lists.filter((l) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(l?.pack) && clean(l.name, 40)).map((l) => ({
        id: `pack-${l.pack}-${n.set(l.pack, (n.get(l.pack) ?? -1) + 1).get(l.pack)}`, name: clean(l.name, 40), songs: (Array.isArray(l.songs) ? l.songs : []).slice(0, MAX_LIST_SONGS)
          .map((x) => ({ title: clean(x?.title, 150), artist: clean(x?.artist, 100) })).filter((x) => x.title) }));
      this.packs().lists = this.packs().lists.filter((l) => this.packs().named.some((x) => x.id === l.id)); // a pack's going takes its lists at once
      this.ctx.storage.kv.put('packs', this.packs());
      await this.matchPacks();
      return this.commit();
    }
    if (m.type === 'removeSong') return typeof m.id === 'string' && ID.test(m.id) ? this.forget(m.id, false) : null; // opensing.remove()
    if (m.type === 'setLists' && Array.isArray(m.lists)) { // opensing.set_lists(): the host's own lists, replaced; the charts stay
      const own = m.lists.slice(0, MAX_LISTS).map((l) => ({ id: `list${++this.s.seq}`, name: clean(l?.name, 40),
        songs: (Array.isArray(l?.songs) ? l.songs : []).filter((x) => typeof x === 'string' && ID.test(x)).slice(0, MAX_LIST_SONGS), hidden: l?.hidden === true })).filter((l) => l.name);
      const chosen = new Map(this.s.lists.map((l) => [l.name, l.id]));
      for (const l of own) if (chosen.has(l.name) && !chosen.get(l.name).startsWith('chart')) l.id = chosen.get(l.name); // the same list keeps its id, so a page showing it stays on it
      this.s.lists = [...this.s.lists.filter((l) => l.id.startsWith('chart')), ...own].slice(0, MAX_LISTS);
      return this.commit();
    }
    if (m.type === 'burst') { // something an add-on floats up the TV. It isn't kept: only the screens open now see it
      const now = Date.now();
      this.bursts = (this.bursts ?? []).filter((t) => now - t < 1000);
      const text = clean(m.text, 8);
      if (!text || this.bursts.length >= 12) return; // a dozen a second is plenty: the rest are dropped
      this.bursts.push(now);
      const where = ['left', 'across'].includes(m.where) ? m.where : 'right';
      // (admin too: its preview of the TV is the same page, connected as admin)
      for (const ws of [...this.byRole('tv'), ...this.byRole('screen'), ...this.byRole('admin'), ...(m.phones === true ? this.byRole('guest') : [])]) this.send(ws, { type: 'burst', text, by: clean(m.by, 14), where });
      return;
    }
    if (m.type === 'scene') { // an animation of an add-on's own on the TV for a few seconds; its styles draw it
      const now = Date.now(), name = clean(m.name, 40);
      if (!/^[a-z0-9][a-z0-9-]{0,39}$/.test(name) || now - (this.lastScene ?? 0) < 500) return;
      this.lastScene = now;
      for (const ws of [...this.byRole('tv'), ...this.byRole('screen'), ...this.byRole('admin')]) this.send(ws, { type: 'scene', name, seconds: Math.max(1, Math.min(30, +m.seconds || 5)), text: theirs(m.text, 60), solid: m.solid === true });
      return;
    }
    if (m.type === 'breakMusic') { // opensing.break_music(): an add-on's music in this break, on the page playing the sound
      const addon = clean(m.addon, 40);
      if (!/^[a-z0-9][a-z0-9-]{0,39}$/.test(addon)) return;
      if (m.stop === true) { // its own music only
        if (this.s.music?.addon !== addon) return;
        this.s.music = null;
      } else if (this.s.between && m.break === this.s.between.id) this.s.music = { addon, loop: m.loop === true, stamp: ++this.s.seq }; // the latest wins
      else return; // not in a break, or for one that has ended (a slow upload)
      return this.commit();
    }
    if (m.type === 'fxDone') { // an effect rendered, or why not: only for the choice the song waiting still has
      const q = this.s.queue.find((x) => x.qid === m.qid);
      if (!q?.fx || q.fx.state !== 'making' || q.fx.addon !== m.addon || q.fx.choice !== m.choice || q.fx.key !== m.key) return;
      q.fx = { ...q.fx, state: m.ok === true ? 'ready' : 'failed', ...(m.ok !== true && { error: said(m.error, 120) || { code: 'effect.failed' } }) };
      delete q.fx.working;
      return this.commit();
    }
    if (m.type === 'nowOn') { // an add-on shows or hides its choices on the song being sung
      const addon = clean(m.addon, 40);
      this.s.nowOff = { ...this.s.nowOff, [addon]: m.on === false };
      return this.commit();
    }
    if (m.type === 'show') { // an add-on's words for everybody: the guests, the TV, or the host's card
      const addon = clean(m.addon, 40), most = ['host', 'more'].includes(m.where) ? 1000 : 300;
      const text = typeof m.text === 'string' ? m.text.replace(/[^\S\n]+/g, ' ').trim().slice(0, most) : theirs(m.text, most);
      if (!['guests', 'tv', 'host', 'more', 'card', 'switch'].includes(m.where) || !/^[a-z0-9][a-z0-9-]{0,39}$/.test(addon)) return;
      if (m.where === 'switch' && !['on', 'off', ''].includes(text)) return; // which side of its card's switch is on
      this.s.shown ??= {};
      this.s.shown[m.where] ??= {};
      // The TV has room for six lines, the host's and the guests' cards for twenty; the rest are one line.
      const lines = { tv: 6, host: 20, more: 20 }[m.where];
      if (text) this.s.shown[m.where][addon] = typeof text === 'object' ? { ...text, lines: lines ?? 1 } : lines ? text.split('\n').slice(0, lines).join('\n') : text.replace(/\n/g, ' ');
      else delete this.s.shown[m.where][addon];
      return this.commit();
    }
    if (m.type === 'label') { // an add-on's few words on a song in the queue, until that song leaves it
      const here = new Set([...this.s.queue, ...this.s.pending, this.s.current].filter(Boolean).map((q) => String(q.qid)));
      const labels = Object.fromEntries(Object.entries(this.s.labels ?? {}).filter(([qid]) => here.has(qid)));
      const addon = clean(m.addon, 40), text = theirs(m.text, 30);
      if (here.has(String(m.qid)) && /^[a-z0-9][a-z0-9-]{0,39}$/.test(addon)) {
        labels[m.qid] = { ...labels[m.qid], [addon]: text };
        if (!text) delete labels[m.qid][addon];
        if (!Object.keys(labels[m.qid]).length) delete labels[m.qid];
      }
      this.s.labels = labels;
      return this.commit();
    }
    if (m.type === 'looks') { // its add-ons' looks for the TV. The first is worn; it is kept apart from the party's state because it is big
      const first = (Array.isArray(m.looks) ? m.looks : []).find((x) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(x?.id) && typeof x.css === 'string' && x.css.length <= 1_000_000);
      const was = this.ctx.storage.kv.get('look');
      if (first) this.ctx.storage.kv.put('look', { id: first.id, css: first.css, logo: clean(first.logo, 60) });
      else this.ctx.storage.kv.delete('look');
      // One the TV took off is tried again only once it has changed.
      const same = first && was && was.id === first.id && was.css === first.css && this.s.look?.problem;
      this.s.look = first ? { id: first.id, from: clean(first.from, 60) || first.id, problem: same ? this.s.look.problem : '' } : null;
      this.s.lookStamp = Date.now(); // the TV asks again, so a look changed while it's on shows at once
      return this.commit();
    }
    if (typeof m.id !== 'string' || !ID.test(m.id)) return;
    const job = this.s.jobs[m.id];
    if (m.type === 'progress' && job) {
      job.step = said(m.step, 60);
    } else if (m.type === 'failed' && job) {
      this.s.jobs[m.id] = { stage: 'failed', error: said(m.error, 200), ...(job.remake && { remake: true }), ...(typeof job.duet === 'boolean' && { duet: job.duet }), ...(job.mode && { mode: job.mode }), ...(m.here === true && { here: true }) };
    } else if (m.type === 'done') {
      // A Make again or a timing recheck keeps the names the song has now: an add-on may have changed them meanwhile
      // (opensing.update_song). A new song, and a store's copy replacing one (opensing.keep), bring their own.
      const kept = job || m.stats?.rechecked === true ? await this.env.DB.prepare('SELECT title, artist FROM songs WHERE id = ?').bind(m.id).first() : null;
      const { title, artist } = kept ?? names(m.title, m.artist);
      // One that a store brought says when it was made; one made here was made now.
      const made = typeof m.made_at === 'string' && /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(m.made_at) ? m.made_at : null;
      // The host's choice is kept with the song, for the next Make again (true: a duet, false: one singer). A duet that
      // couldn't be split isn't kept, so the next Make again looks again. An update with no job (a timing recheck, a
      // store) keeps what was chosen before.
      let chose = job?.duet === false || (job?.duet === true && m.stats?.duet === true) ? job.duet : undefined;
      if (!job) {
        const old = await this.env.DB.prepare('SELECT stats FROM songs WHERE id = ?').bind(m.id).first();
        try { chose = JSON.parse(old?.stats || '{}').forced_duet; } catch { /* none */ }
      }
      const savedStats = { ...(m.stats ?? {}), forced_duet: typeof chose === 'boolean' ? chose : undefined }; // undefined isn't saved
      await this.env.DB.prepare(
        `INSERT OR REPLACE INTO songs (id, title, artist, duration, lyrics, stats, made_at) VALUES (?, ?, ?, ?, ?, ?, ${made ? '?' : 'CURRENT_TIMESTAMP'})`,
      )
        .bind(...[m.id, title, artist, Number(m.duration) || 0, clean(m.lyrics, 20) || 'none', JSON.stringify(savedStats)], ...(made ? [made] : []))
        .run();
      await this.renamed(m.id, title, artist);
      // Its audio is new, unless only its timing was checked again (timingOnly, from the helper's recheck alone): the songs
      // waiting with an effect on it are rendered again, under a new revision. The old renders go after (below).
      if (m.timingOnly !== true) this.newAudio(m.id);
      // The host asked for a duet, this computer tried (credited_duet), but couldn't tell the singers apart.
      if (job?.duet === true && savedStats.credited_duet && savedStats.duet !== true) {
        for (const w of this.byRole('admin')) this.send(w, { type: 'note', text: { code: 'host.noDuet', title } });
      }
      // Made without words because none were found (stats.lines counts the words found but not placed). A Make again
      // looks them up under the names saved, so the fix is the file's tags and adding it again.
      if (job && m.lyrics === 'none' && !m.stats?.lines) {
        for (const w of this.byRole('admin')) this.send(w, { type: 'note', text: { code: 'host.noWords', title } });
      }
      delete this.s.jobs[m.id];
      this.s.wishes = this.s.wishes.filter((w) => w.song !== m.id);
      this.resume();
    } else return;
    this.commit();
    if (m.type === 'done' && m.timingOnly !== true) await this.pruneFx(m.id); // after the song is saved and its job is done
  }

  webSocketClose(ws) {
    try { ws.close(); } catch { /* closed already */ } // answers the goodbye: the helper waits up to 10 s for it before it comes back (opensing.refresh)
    const me = this.who(ws);
    if (me?.role === 'tv' && me.player?.take === this.s.take && this.s.current && (me.player.phase === 'playing' || me.player.phase === 'paused')) {
      const pos = this.lastPos?.take === this.s.take ? this.lastPos.pos : me.player.pos;
      this.savePos(pos, { flush: true });
    }
    // The TV whose clock the voice mix follows went away: its clock stops where it had got to (tellClock).
    if (me?.role === 'tv' && this.skew?.ws === ws && this.clock?.playing) {
      const now = Date.now(), helper = this.helper();
      this.clock = { ...this.clock, playing: false, pos: this.clock.pos + (now - this.clock.at) / 1000, at: now };
      if (helper) this.clockTo(helper);
    }
    if (me?.role === 'helper') {
      // Keep the cards for 20 seconds. A reconnect cancels this particular disconnect's broadcast.
      this.cardTimer = setTimeout(() => {
        this.cardTimer = null;
        this.broadcast();
      }, 20_000);
    }
    // Requests its add-ons' gates were deciding won't be answered: the host decides them.
    if (me?.role === 'helper') for (const g of [...(this.s.gating ?? [])]) this.gated(g, 'host', { code: 'gate.left', names: this.titled(g.gates) });
    this.broadcast();
  }

  webSocketError() {
    this.broadcast();
  }
}
