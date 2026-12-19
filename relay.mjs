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
// but deaf: refused, or started again and left hanging (#179). Any answer counts. Asked every 2 s, and again half a
// second after a silence (refused, or nothing in 2 s); two in a row mean deaf, 3-7 s after it went. Not one slow
// answer, which a computer busy making a song may give.
export function watch(inner, deaf) {
  let silent = 0;
  const ask = async () => {
    try {
      await (await fetch(`http://127.0.0.1:${inner}/`, { signal: AbortSignal.timeout(2000) })).body?.cancel();
      silent = 0;
    } catch {
      if (++silent >= 2) return deaf();
    }
    setTimeout(ask, silent ? 500 : 2000).unref();
  };
  setTimeout(ask, 2000).unref();
}
