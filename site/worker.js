// opensing.app: the files are served by Cloudflare as they are; this only runs for the videos (run_worker_first in
// wrangler.jsonc) and for paths that aren't a file.
// POST /e counts one thing a visitor did (no cookies, no addresses, nothing that tells visitors apart).
// Cloudflare's own file serving ignores Range and sends the whole video for every request, so each loop, seek or
// Safari's byte probes downloaded it all again. The videos come through here and get the part asked for.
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
    return env.ASSETS.fetch(request);
  },
};
