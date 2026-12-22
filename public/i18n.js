// The words of the pages, in the reader's language. English is in i18n/en.json, and nowhere else; each other language
// is a file beside it, named by its code (languages.json lists them). docs/translating.md says how the files work.
// The messages are ICU MessageFormat: "{n, plural, one {# song} other {# songs}}".
import { IntlMessageFormat } from './intl-messageformat.js';

const PRETEND = 'en-XA'; // English with accents, 40% longer: shows text that isn't in the catalog, and what doesn't fit
const file = async (name) => {
  const r = await fetch(new URL(`./i18n/${name}.json`, import.meta.url));
  if (!r.ok) throw new Error(`${name}: ${r.status}`);
  return r.json();
};

let english = {}, words = {}, code = 'en';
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
function pretend(text) {
  const parts = longer(new IntlMessageFormat(text, 'en', undefined, { ignoreTag: true }).getAst());
  return [{ type: 0, value: '[' }, ...parts, { type: 0, value: ` ${'~'.repeat(Math.ceil(text.length * 0.4))}]` }];
}

// Loads the language that suits these best (codes, best first) and puts it on the page. Returns its code. A language
// that can't be loaded leaves the page in English.
export async function speak(wanted) {
  if (!Object.keys(english).length) english = await file('en');
  const next = wanted[0] === PRETEND ? PRETEND : suits(wanted, Object.keys(await file('languages')));
  let theirs = {};
  if (next !== 'en' && next !== PRETEND) {
    try { theirs = await file(next); } catch (e) { console.warn('No translation:', e.message); return speak(['en']); }
  }
  [words, code] = [theirs, next];
  made.clear();
  document.documentElement.lang = code === PRETEND ? 'en' : code;
  translate(document);
  return code;
}

const inEnglish = (key) => new IntlMessageFormat(english[key].text, 'en', undefined, { ignoreTag: true });
function message(key) {
  if (made.has(key)) return made.get(key);
  let m;
  try {
    if (code === PRETEND) m = new IntlMessageFormat(pretend(english[key].text), 'en');
    else if (words[key]) m = new IntlMessageFormat(words[key].text, code, undefined, { ignoreTag: true });
  } catch (e) { console.warn(`${code} ${key}: ${e.message}`); }
  m ??= inEnglish(key);
  made.set(key, m);
  return m;
}

// The text for a key, with its values filled in. In English if the language hasn't got it, or its message is broken.
export function t(key, values) {
  if (!Object.hasOwn(english, key)) { console.warn(`No text for ${key}`); return key; }
  try { return String(message(key).format(values)); } catch { /* a translation asking for a value there isn't */ }
  try { return String(inEnglish(key).format(values)); } catch (e) { console.warn(`${key}: ${e.message}`); return key; }
}

// What is written in the page itself: <p data-i18n="key">, and the attributes a reader sees or hears.
const PLACES = { 'data-i18n-placeholder': 'placeholder', 'data-i18n-aria': 'aria-label', 'data-i18n-tip': 'data-tip' };
export function translate(root) {
  for (const n of root.querySelectorAll('[data-i18n]')) n.textContent = t(n.dataset.i18n);
  for (const [from, to] of Object.entries(PLACES)) for (const n of root.querySelectorAll(`[${from}]`)) n.setAttribute(to, t(n.getAttribute(from)));
}
