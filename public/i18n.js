// The words of the pages, in the reader's language. English is in i18n/en.json, and nowhere else; every other language
// is a language pack, an add-on, which the party gives to the pages (/api/languages). docs/translating.md says how the
// texts work.
// The messages are ICU MessageFormat: "{n, plural, one {# song} other {# songs}}".
import { IntlMessageFormat } from './intl-messageformat.js';

export const ENGLISH = 'English'; // as it calls itself, so the same in every language
const PRETEND = 'en-XA'; // English with accents, 40% longer: shows text that isn't in the catalog, and what doesn't fit
const file = async (name) => {
  const r = await fetch(new URL(name, import.meta.url));
  if (!r.ok) throw new Error(`${name}: ${r.status}`);
  return r.json();
};

let english = null, words = {}, code = 'en', asked = 0;
export let languages = {}; // the packs there are: { it: { name: 'Italiano', stamp } }
const made = new Map(); // the messages used so far, ready to fill in

// Which of the languages there are suits someone who wants these, best first. The writing matters more than the
// country: zh-TW reads zh-Hant, pt-PT reads pt-BR.
export function suits(wanted, have) {
  const kind = (c) => { try { const l = new Intl.Locale(c).maximize(); return `${l.language}-${l.script}`; } catch { return ''; } };
  for (const w of wanted) {
    const found = have.includes(w) ? w : have.find((h) => kind(w) && kind(h) === kind(w));
    if (found) return found;
  }
  return 'en';
}

const ACCENTS = Object.fromEntries([...'aAcCeEiInNoOsSuUyYzZ'].map((c, i) => [c, [...'áÅçÇéÉîÎñÑöÖšŠüÜýÝžŽ'][i]]));
const longer = (parts) => parts.map((p) => {
  if (p.type === 0) return { ...p, value: p.value.replace(/[a-z]/gi, (c) => ACCENTS[c] ?? c) }; // 0: plain text
  if (p.options) return { ...p, options: Object.fromEntries(Object.entries(p.options).map(([k, o]) => [k, { ...o, value: longer(o.value) }])) };
  return p;
});

// Loads the language that suits these best (codes, best first) and puts it on the page. Returns its code. A language
// that can't be loaded leaves the page in English. Asked again before it is done, only the last one counts.
export async function speak(wanted) {
  const turn = ++asked;
  let next = PRETEND, theirs = {};
  while (!english) { // without it a page has no words at all, so it is asked for until it comes
    try { english = await file('./i18n/en.json'); } catch { await new Promise((r) => { setTimeout(r, 2000); }); }
  }
  try {
    const packs = await file('/api/languages');
    if (wanted[0] !== PRETEND) next = suits(wanted, ['en', ...Object.keys(packs)]);
    if (next !== 'en' && next !== PRETEND) theirs = await file(`/api/languages/${next}`);
    if (turn === asked) languages = packs; // only once all of it came
  } catch (e) {
    console.warn('No translation:', e.message);
    next = 'en';
    if (turn === asked) languages = {}; // so a page sees it isn't as the party says, and tries again
  }
  if (turn !== asked) return code;
  [words, code] = [theirs, next];
  made.clear();
  document.documentElement.lang = code === PRETEND ? 'en' : code;
  translate(document);
  return code;
}

// For a page in the host's language (admin, the TV, casting): call what this returns with every state. It speaks again
// when the host's language or its pack changes, and then calls redraw: not for another language's pack. A pack that
// couldn't be had is asked for again.
export function hostSpeaks(redraw) {
  let state, asked, retry;
  const keepUp = async () => {
    const packs = state.languages ?? {}, theirs = suits([state.language], ['en', ...Object.keys(packs)]), want = `${state.language} ${theirs} ${packs[theirs]?.stamp}`;
    if (want === asked) return;
    asked = want;
    clearTimeout(retry);
    await speak([state.language]);
    if (want !== asked) return; // another was asked for meanwhile
    if (languages[theirs]?.stamp !== packs[theirs]?.stamp) retry = setTimeout(() => { asked = ''; keepUp(); }, 3000);
    redraw();
  };
  return (now) => { state = now; keepUp(); };
}

const inEnglish = (key) => new IntlMessageFormat(english[key].text, 'en', undefined, { ignoreTag: true });
function message(key) {
  if (made.has(key)) return made.get(key);
  let m;
  try {
    if (code === PRETEND) m = new IntlMessageFormat(longer(inEnglish(key).getAst()), 'en');
    else if (Object.hasOwn(words, key)) m = new IntlMessageFormat(words[key], code, undefined, { ignoreTag: true });
  } catch (e) { console.warn(`${code} ${key}: ${e.message}`); }
  m ??= inEnglish(key);
  made.set(key, m);
  return m;
}

// A text of an add-on's own i18n/ folder (opensing.text): { code, en, ...values }, with its English for a language without
// it. most, lines: how many characters and lines there is room for.
const itsWords = ({ code: key, en, most, lines, ...values }) => {
  const fit = (text) => Array.from(text).slice(0, most).join('').split('\n').slice(0, lines).join('\n');
  for (const [text, lang] of [[words[key], code], [en, 'en']]) {
    if (typeof text !== 'string') continue;
    const id = `${lang} ${text}`;
    try {
      if (!made.has(id)) made.set(id, new IntlMessageFormat(text, lang, undefined, { ignoreTag: true }));
      const m = code === PRETEND ? new IntlMessageFormat(longer(made.get(id).getAst()), 'en') : made.get(id);
      return fit(String(m.format(values)));
    } catch (e) { console.warn(`${lang} ${key}: ${e.message}`); }
  }
  return fit(en);
};

// What came from the party, with a message of OpenSing's own ({ code, ...values }) said in words. The rest is as it was.
export const said = (v) => (typeof v?.en === 'string' && /^addon\./.test(v.code) ? itsWords(v) : typeof v?.code === 'string' && english && Object.hasOwn(english, v.code)
  ? t(v.code, Object.fromEntries(Object.entries(v).map(([k, x]) => [k, k === 'code' ? x : said(x)]))) : v);

// The text for a key, with its values filled in. In English if the language hasn't got it, or its message is broken.
export function t(key, values) {
  if (!english || !Object.hasOwn(english, key)) { console.warn(`No text for ${key}`); return key; }
  try {
    const said = String(message(key).format(values));
    if (code === PRETEND) return `[${said} ${'~'.repeat(Math.ceil(said.length * 0.4))}]`;
    // OpenSing keeps its name: a translation that comes out without it isn't used.
    if (said.includes('OpenSing') || !english[key].text.includes('OpenSing')) return said;
  } catch { /* a translation asking for a value there isn't */ }
  try { return String(inEnglish(key).format(values)); } catch (e) { console.warn(`${key}: ${e.message}`); return key; }
}

// What comes with OpenSing as English and is known by it: the first song lists (list.*) and what its add-ons do
// (market.*). Anything else, such as a list with a name of the host's, stays as it is.
export const builtIn = (kind, text) => {
  const key = english && Object.keys(english).find((k) => k.startsWith(`${kind}.`) && english[k].text === text);
  return key ? t(key) : text;
};

// One of OpenSing's sentences, as it is written, for someone to better.
export const sentence = (key) => (english && Object.hasOwn(english, key) ? { language: code, key, english: english[key].text, now: words[key] ?? english[key].text } : null);
// The one some words on the page are, whatever its values: the one with the most words of its own. Most of them must be
// its own, so a song called "Bella di notte" isn't "{x} di {y}". Long words, and a pack's with endless forms, are left.
export function whose(text) {
  const letters = (x) => x.replace(/\P{L}/gu, '').length, ways = (parts) => parts.reduce((all, p) => {
    const next = p.options ? Object.values(p.options).flatMap((o) => ways(o.value)) : [p.type === 0 ? { re: p.value.replace(/[\\^$.*+?()[\]{}|/]/g, '\\$&').replace(/\s+/g, '\\s+'), own: letters(p.value), holes: 0 } : { re: '.+?', own: 0, holes: 1 }];
    if (all.length * next.length > 60) throw new Error('too many forms');
    return all.flatMap((a) => next.map((n) => ({ re: a.re + n.re, own: a.own + n.own, holes: a.holes + n.holes })));
  }, [{ re: '', own: 0, holes: 0 }]);
  let best = null;
  if (text.length > 700) return best;
  for (const key of english ? Object.keys(english) : []) {
    let all;
    try { all = ways(message(key).getAst()); } catch { continue; }
    for (const { re, own, holes } of all) if (own > (best?.own ?? 0) && holes < 5 && own * 2 >= letters(text) && new RegExp(`^\\s*${re}\\s*$`, 'su').test(text)) best = { own, key };
  }
  return best && sentence(best.key);
}

// This language's texts for the app itself, as they are written (app/words.mjs).
export const appWords = () => Object.fromEntries(Object.entries(words).filter(([key]) => key.startsWith('app.')));

// The same in English, whatever the page speaks: beside a translation that isn't to be relied on.
export const original = (key, values) => String(inEnglish(key).format(values));

// What is written in the page itself: <p data-i18n="key">, and the attributes a reader sees or hears.
// Its values come from the same element: data-n="2" is the {n}.
export const PLACES = { 'data-i18n-placeholder': 'placeholder', 'data-i18n-aria': 'aria-label', 'data-i18n-tip': 'data-tip', 'data-i18n-title': 'title', 'data-i18n-alt': 'alt' };
export function translate(root) {
  for (const n of root.querySelectorAll('[data-i18n]')) n.textContent = t(n.dataset.i18n, n.dataset);
  for (const [from, to] of Object.entries(PLACES)) for (const n of root.querySelectorAll(`[${from}]`)) n.setAttribute(to, t(n.getAttribute(from), n.dataset));
}
