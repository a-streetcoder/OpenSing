// opensing.app: the files are served by Cloudflare as they are; this only runs for the pages and the videos
// (run_worker_first in wrangler.jsonc) and for paths that aren't a file.
// The pages are in English; /it/ and /it/add-ons/ are the same files with the Italian words put in (words.mjs says how, and
// which language someone gets who asks for no language in particular). i18n/ has the words, words/ what the build made of them.
// POST /e counts one thing a visitor did (no cookies, no addresses, nothing that tells visitors apart).
// Cloudflare's own file serving ignores Range and sends the whole video for every request, so each loop, seek or
// Safari's byte probes downloaded it all again. The videos come through here and get the part asked for.
import { ATTRS, attr, choose, html, local } from './words.mjs';
import LANGUAGES from './words/languages.json';

const KEEP = 'public, max-age=86400, stale-while-revalidate=604800'; // as _headers, which doesn't apply to Worker responses

async function video(request, env) {
  const asked = request.headers.get('Range');
  const plain = new Request(request);
  plain.headers.delete('Range');
  const res = await env.ASSETS.fetch(plain);
  if (res.status !== 200) return res; // 304 when the browser's copy is current
  const headers = new Headers(res.headers);
  headers.set('Accept-Ranges', 'bytes');
  headers.set('Cache-Control', KEEP);
  const m = /^bytes=(\d*)-(\d*)$/.exec(asked ?? '');
  if (!m || (!m[1] && !m[2])) return new Response(res.body, { headers });
  const body = await res.arrayBuffer(), size = body.byteLength;
  const start = m[1] ? Number(m[1]) : Math.max(0, size - Number(m[2]));
  const end = m[1] && m[2] ? Math.min(Number(m[2]), size - 1) : size - 1;
  if (start >= size || start > end) return new Response(null, { status: 416, headers: { 'Content-Range': `bytes */${size}` } });
  headers.set('Content-Range', `bytes ${start}-${end}/${size}`);
  headers.set('Content-Length', String(end - start + 1));
  return new Response(request.method === 'HEAD' ? null : body.slice(start, end + 1), { status: 206, headers });
}

const HAVE = Object.keys(LANGUAGES), known = new Map();
async function wordsOf(code, env) {
  if (!known.has(code)) {
    const r = await env.ASSETS.fetch(`https://assets.local/words/${code}.json`);
    if (!r.ok) throw new Error(`words/${code}.json: ${r.status}`);
    known.set(code, await r.json());
  }
  return known.get(code);
}

// A page in one of the languages. path: the page's own, without the language.
async function page(request, env, url, code, path) {
  const base = code === 'en' ? '' : `/${code}`, plain = new Request(new URL(path + url.search, url), request);
  for (const h of ['If-None-Match', 'If-Modified-Since']) plain.headers.delete(h); // the file may be the same and its words new
  const res = await env.ASSETS.fetch(plain);
  if (res.status >= 300 && res.status < 400 && res.headers.get('Location')) return new Response(null, { status: res.status, headers: { Location: local(res.headers.get('Location'), base) } });
  if (!res.headers.get('Content-Type')?.includes('text/html')) return res;
  const headers = new Headers(res.headers), here = (c) => `https://opensing.app${c === 'en' ? '' : `/${c}`}${path}`;
  headers.delete('ETag');
  headers.set('Vary', 'Accept-Language, Cookie');
  headers.set('Content-Language', code);
  let out = new HTMLRewriter().on('link[rel="canonical"]', { element(e) {
    e.setAttribute('href', here(code));
    e.after([...['en', ...HAVE].map((c) => [c, here(c)]), ['x-default', here('en')]].map(([c, u]) => `<link rel="alternate" hreflang="${c}" href="${u}">`).join(''), { html: true });
  } });
  if (code !== 'en') {
    const words = await wordsOf(code, env), values = (e) => JSON.parse(e.getAttribute('data-v')?.replaceAll('&quot;', '"').replaceAll('&amp;', '&') ?? '{}');
    out = out.on('html', { element(e) { e.setAttribute('lang', code); } })
      .on('meta[property="og:url"]', { element(e) { e.setAttribute('content', here(code)); } })
      .on('a[href]', { element(e) { e.setAttribute('href', local(e.getAttribute('href'), base)); } })
      .on(`option[value="${code}"]`, { element(e) { e.setAttribute('selected', ''); } })
      .on('[data-translated]', { element(e) { e.removeAttribute('hidden'); } })
      .on('[data-i18n]', { element(e) { const key = e.getAttribute('data-i18n'); if (words[key]) e.setInnerContent(html(key, values(e), e.getAttribute('data-a'), words, base), { html: true }); } });
    for (const [from, to] of Object.entries(ATTRS)) out = out.on(`[${from}]`, { element(e) { const key = e.getAttribute(from); if (words[key]) e.setAttribute(to, attr(key, values(e), words)); } });
  }
  return out.transform(new Response(res.body, { status: res.status, headers }));
}

const EVENTS = new Set(['sound', 'watched-25', 'watched-50', 'watched-75', 'watched-100', 'download-windows', 'download-mac', 'github', 'marketing']);

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === '/e' && request.method === 'POST') {
      const name = (await request.text()).slice(0, 40);
      if (EVENTS.has(name)) env.EVENTS?.writeDataPoint({ indexes: [name], blobs: [name, request.cf?.country ?? ''] });
      return new Response(null, { status: 204 });
    }
    if (url.pathname.endsWith('.mp4')) return video(request, env);
    if (request.method !== 'GET' && request.method !== 'HEAD') return env.ASSETS.fetch(request);
    const [, code, rest] = /^\/([a-z]{2,3}(?:-[A-Za-z]{2,4})?)(\/.*)?$/.exec(url.pathname) ?? [];
    if (HAVE.includes(code)) return rest ? page(request, env, url, code, rest) : Response.redirect(new URL(`/${code}/${url.search}`, url), 301);
    if (!/^\/(add-ons(\/.*)?)?$/.test(url.pathname) || url.pathname.endsWith('.css')) return env.ASSETS.fetch(request);
    const mine = choose({ chosen: /(?:^|;\s*)lang=([\w-]+)/.exec(request.headers.get('Cookie') ?? '')?.[1], accept: request.headers.get('Accept-Language'), country: request.cf?.country, have: HAVE });
    if (mine !== 'en') return new Response(null, { status: 302, headers: { Location: `/${mine}${url.pathname}${url.search}`, Vary: 'Accept-Language, Cookie', 'Cache-Control': 'private, no-store' } });
    return page(request, env, url, 'en', url.pathname);
  },
};
