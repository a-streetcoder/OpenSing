// The only way in from the network. Wrangler listens on this computer only, and this relay passes every request and
// WebSocket on to it with the real address of the device that sent it in CF-Connecting-IP. Without it, a phone could
// send that header itself and claim to be this computer, which may use the host key (src/index.js, isLocal).
import http from 'node:http';
import net from 'node:net';

const address = (socket) => (socket.remoteAddress ?? '').replace(/^::ffff:/, '');

// Headers as received, minus any CF-Connecting-IP the device sent, plus the real one. Through the door for add-ons'
// ways in (as), every visitor is marked as from outside, whatever brought them here.
function headers(req, as) {
  const out = [];
  for (let i = 0; i < req.rawHeaders.length; i += 2) {
    if (req.rawHeaders[i].toLowerCase() !== 'cf-connecting-ip') out.push([req.rawHeaders[i], req.rawHeaders[i + 1]]);
  }
  // An add-on's way in may say which of its guests this is (X-OpenSing-Guest: their address, or anything that tells
  // them apart), so that one guest's wrong guesses at the party's code don't count against the others.
  const guest = String(req.headers['x-opensing-guest'] ?? '').replace(/[^\w.:-]/g, '').slice(0, 60);
  out.push(['CF-Connecting-IP', as ? `${as}${guest ? `:${guest}` : ''}` : address(req.socket)]);
  return out;
}

export function relay({ host, port, inner, as }) {
  const server = http.createServer((req, res) => {
    // Through the door for add-ons' ways in there are only guests, so the host's pages aren't even served.
    if (as && /^\/(admin|tv|cast)(\.html)?([/?#]|$)/i.test(req.url)) { res.writeHead(404); return res.end('Not found'); }
    const up = http.request({ host: '127.0.0.1', port: inner, method: req.method, path: req.url, headers: headers(req, as) }, (r) => {
      res.writeHead(r.statusCode, r.rawHeaders);
      r.pipe(res);
    });
    up.on('error', () => { if (!res.headersSent) res.writeHead(502); res.end(); });
    req.pipe(up);
  });
  // WebSockets: send the upgrade request on with the real address, then join the two connections.
  server.on('upgrade', (req, socket, head) => {
    const up = net.connect(inner, '127.0.0.1', () => {
      up.write(`${req.method} ${req.url} HTTP/1.1\r\n${headers(req, as).map(([k, v]) => `${k}: ${v}`).join('\r\n')}\r\n\r\n`);
      if (head.length) up.write(head);
      socket.pipe(up).pipe(socket);
    });
    const end = () => { up.destroy(); socket.destroy(); };
    up.on('error', end);
    socket.on('error', end);
    up.on('close', end);
    socket.on('close', end);
  });
  return new Promise((ok, no) => { server.once('error', no); server.listen(port, host, () => ok(server)); });
}

// Calls deaf() once Wrangler stops answering on its port (start.mjs; here so the kill test runs the same check). Its
// runtime (workerd) can die alone, killed by another program's clean-up or an antivirus, and Wrangler then stays up
// but deaf: refused, or started again and left hanging (#179). Any answer counts, however slow. It tells dead from
// busy (a computer making a song can be slow to answer, and a needless restart can repeat the helper's work):
// - dead: refused or cut off, or no answer just after a connection kept open to it closed (the runtime went, even if
//   Wrangler started another straight away). Twice running: deaf, within seconds.
// - busy: no answer in time (timeout), and nothing else wrong. Deaf only after nothing for `busy` ms.
// Asked every `every` ms, and again soon after a miss. The times can be changed for the checks (test/watch.test.js).
export function watch(inner, deaf, { every = 2000, timeout = 5000, busy = 25_000 } = {}) {
  let heard = Date.now(), misses = 0, suspect = false, asking = false, held = null, timer;
  const next = (ms) => { clearTimeout(timer); timer = setTimeout(ask, ms); timer.unref(); };
  // Asked on at each check, as the runtime closes a connection left idle for 15 s. Its answers count however late
  // they come, so a server that is slow but alive is never deaf for being slower than the timeout.
  const hold = () => {
    held = net.connect(inner, '127.0.0.1');
    held.unref();
    held.on('data', () => { heard = Date.now(); });
    held.on('error', () => {});
    held.on('close', () => { held = null; suspect = true; if (!asking) next(0); });
  };
  const ask = async () => {
    asking = true;
    held?.write('HEAD / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n');
    try {
      // Just after the kept connection closed, a short wait: a live server answers at once.
      await (await fetch(`http://127.0.0.1:${inner}/`, { signal: AbortSignal.timeout(suspect ? timeout / 2 : timeout) })).body?.cancel();
      heard = Date.now();
      misses = 0;
      suspect = false;
      if (!held) hold();
    } catch (e) {
      if (suspect || e.name !== 'TimeoutError') misses++;
      if (misses >= 2 || Date.now() - heard >= busy) {
        held?.removeAllListeners('close').destroy();
        return deaf();
      }
    } finally {
      asking = false;
    }
    next(misses ? 500 : every);
  };
  hold(); // from the start: it is called once the server answers
  next(every);
}
