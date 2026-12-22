// The app's own sentences. Admin shows them in the host's language, so they go there as a key of public/i18n/en.json
// with its values ({ code, ...values }), as the server's and the helper's do. In the log they are in English.
import { readFileSync, writeFileSync } from 'node:fs';

const english = JSON.parse(readFileSync(new URL('../public/i18n/en.json', import.meta.url), 'utf8'));
const fill = (v, words) => (typeof v?.code === 'string' && english[v.code] ? (words[v.code] ?? english[v.code].text).replace(/\{(\w+)\}/g, (_, k) => fill(v[k], words)) : String(v));
export const inEnglish = (v) => fill(v, {});

// What the app says outside admin (the start screen, the computer's own messages) is app.* in en.json. Admin hands over
// the host's language's, and they are kept in a file for the next start. One that couldn't be filled in, or lost
// OpenSing's name, is left out, and so said in English.
let host = { lang: 'en', texts: {}, sure: true }; // sure: no translation of someone else's was here
const holes = (text) => (text.match(/\{\w*\}?|\}/g) ?? []).sort().join();
const good = (said) => ({ sure: said?.sure === true, lang: /^[\w-]{2,20}$/.test(said?.lang ?? '') ? said.lang : 'en', texts: Object.fromEntries(Object.entries(said?.texts ?? {}).filter(([k, text]) =>
  k.startsWith('app.') && Object.hasOwn(english, k) && typeof text === 'string' && text.trim() && text.length <= 2000
  && holes(text) === holes(english[k].text) && (text.includes('OpenSing') || !english[k].text.includes('OpenSing')))) });
export function readWords(file) {
  try { host = good(JSON.parse(readFileSync(file, 'utf8'))); } catch { host = good({ sure: true }); } // none yet: English
}
export function keepWords(file, said) {
  host = good(said);
  writeFileSync(file, JSON.stringify(host));
}
export const hostLang = () => host.lang;
export const inHosts = (v) => fill(v, host.texts);
// A question that allows something: in English too beside a translation of someone else's, which could turn it round.
export const question = (v) => (host.sure || inHosts(v) === inEnglish(v) ? inHosts(v) : `${inHosts(v)} (${inEnglish(v)})`);

// What stopped something the host asked for: said is what admin shows.
export class Stopped extends Error {
  constructor(said) { super(inEnglish(said)); this.said = said; }
}

// A text of an add-on's own i18n/ folder, printed by its card's button (helper/make.py, sent): { code, en, ...values }.
export const own = (v) => typeof v?.en === 'string' && /^addon\./.test(v.code);
export const itsWords = (text) => {
  if (!text?.startsWith?.('opensing-said:')) return undefined;
  try { const v = JSON.parse(text.slice(14)); return own(v) ? v : undefined; } catch { return undefined; }
};

// What a Python script of OpenSing's printed: one of these sentences if it is one, else as it is.
export const known = (text, keys) => {
  const code = keys.find((k) => english[k].text === text);
  return code ? { code } : text;
};
