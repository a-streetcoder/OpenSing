// The app's own sentences. Admin shows them in the host's language, so they go there as a key of public/i18n/en.json
// with its values ({ code, ...values }), as the server's and the helper's do. In the log they are in English.
import { readFileSync } from 'node:fs';

const english = JSON.parse(readFileSync(new URL('../public/i18n/en.json', import.meta.url), 'utf8'));
export const inEnglish = (v) => (typeof v?.code === 'string' ? english[v.code].text.replace(/\{(\w+)\}/g, (_, k) => inEnglish(v[k])) : String(v));

// What stopped something the host asked for: said is what admin shows.
export class Stopped extends Error {
  constructor(said) { super(inEnglish(said)); this.said = said; }
}

// What a Python script of OpenSing's printed: one of these sentences if it is one, else as it is.
export const known = (text, keys) => {
  const code = keys.find((k) => english[k].text === text);
  return code ? { code } : text;
};
