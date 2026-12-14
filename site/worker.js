// opensing.app: the files are served by Cloudflare as they are; this only runs for paths that aren't a file.
// POST /e counts one thing a visitor did (no cookies, no addresses, nothing that tells visitors apart).
const EVENTS = new Set(['sound', 'watched-25', 'watched-50', 'watched-75', 'watched-100', 'download-windows', 'download-mac', 'github', 'cast']);

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === '/e' && request.method === 'POST') {
      const name = (await request.text()).slice(0, 40);
      if (EVENTS.has(name)) env.EVENTS?.writeDataPoint({ indexes: [name], blobs: [name, request.cf?.country ?? ''] });
      return new Response(null, { status: 204 });
    }
    return env.ASSETS.fetch(request);
  },
};
