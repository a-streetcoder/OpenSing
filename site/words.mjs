// The words of the site in the reader's language: which language that is, and how a text goes into a page. Used by the
// build (build.mjs, which writes the English) and by the Worker (worker.js, which puts in the others).
// In a page: data-i18n="key" for an element's text, data-i18n-aria, -placeholder and -content for its attributes;
// data-v='{"title":"Fireworks"}' for the {values} ("@key": another text); data-a="url url" for the texts' links.
export const ATTRS = { 'data-i18n-aria': 'aria-label', 'data-i18n-placeholder': 'placeholder', 'data-i18n-content': 'content' };

const plain = (text, values, words) => text.replace(/\{(\w+)\}/g, (all, k) => { const v = values?.[k]; return v === undefined ? all : v[0] === '@' ? words[v.slice(1)] ?? '' : v; });
const safe = (s) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);

// For an attribute (as it is), and for an element: only <b>, <em> and <a> in a text are tags, all else is shown as written.
export const attr = (key, values, words) => plain(words[key], values, words);
export function html(key, values, links, words, base = '') {
  let n = 0;
  const urls = links ? links.split(' ') : [];
  return safe(plain(words[key], values, words)).replace(/&lt;(\/?(?:b|em|a))&gt;/g, (_, tag) => (tag === 'a' ? `<a href="${safe(local(urls[n++] ?? '', base))}">` : `<${tag}>`));
}

// A link inside the site, in the same language. The marketing page is in English only.
export const local = (url, base) => (base && /^\/(?!\/)/.test(url) && !/^\/(marketing|e)(\/|$)/.test(url) ? base + url : url);

// --- Which language. The one chosen before; else the browser's, if it isn't just English; else the country's.
// Only countries where one language is nearly everyone's and English isn't an everyday choice.
const COUNTRY = { it: 'IT SM VA', ja: 'JP', ko: 'KR', 'zh-Hans': 'CN', 'zh-Hant': 'TW HK MO', vi: 'VN', es: 'ES MX AR CO CL PE VE EC GT CU BO DO HN PY SV NI CR PA UY', 'pt-BR': 'BR PT AO MZ', th: 'TH', id: 'ID',
  de: 'DE AT LI', fr: 'FR MC', ru: 'RU BY', fi: 'FI', pl: 'PL', nl: 'NL', tr: 'TR', km: 'KH', my: 'MM', mn: 'MN' };
const kind = (c) => { try { const l = new Intl.Locale(c).maximize(); return `${l.language}-${l.script}`; } catch { return ''; } };

export function choose({ chosen, accept, country, have }) {
  if (chosen === 'en' || have.includes(chosen)) return chosen;
  if (!accept) return 'en'; // a search engine or a link preview, not a person
  const wanted = accept.split(',').map((x) => { const [c, q] = x.trim().split(/;\s*q=/); return { c, q: q === undefined ? 1 : +q }; }).filter((x) => x.q > 0 && x.c !== '*').sort((a, b) => b.q - a.q);
  const first = wanted[0]?.c ?? 'en';
  // en and en-US are what a browser says when nobody chose: then where it is decides. en-GB or en-IN was meant.
  if (/^en(-US)?$/i.test(first)) return have.find((c) => COUNTRY[c]?.split(' ').includes(country)) ?? 'en';
  for (const { c } of wanted) {
    if (/^en\b/i.test(c)) return 'en';
    const found = have.find((h) => kind(h) === kind(c)); // the writing counts, not the country: zh-TW reads zh-Hant
    if (found) return found;
  }
  return 'en';
}
