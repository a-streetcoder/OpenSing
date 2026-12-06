// OpenSing party link: the public side. One Durable Object holds the WebSocket the host's computer opened
// (the add-on, after proving it knows HOST_SECRET) and carries every guest's web request and WebSocket through it.
//
// Host connection, text frames (JSON) both ways, binary frames = 4-byte id + bytes:
//   to host:   {t:"req",id,method,url,host,headers,body}  {t:"ack",id}  {t:"cancel",id}
//              {t:"ws-open",id,url,host,headers}  {t:"ws-msg",id,data}  {t:"ws-close",id,code}   binary: a guest's binary message
//   from host: {t:"res",id,status,headers}  {t:"end",id}  {t:"fail",id}
//              {t:"ws-ok",id,protocol}  {t:"ws-fail",id,status}  {t:"ws-msg",id,data}  {t:"ws-close",id,code,reason}   binary: a piece of a response's body, or a binary message for a guest
import { DurableObject } from "cloudflare:workers";

const HOST_PATH = "/_opensing/host";    // the add-on attaches here
const CHECK_PATH = "/_opensing/check";  // the add-on's Save button asks here whether the pass is right
const PROVE_PATH = "/_opensing/prove";  // the add-on asks here whether this Worker has its pass, without sending it
const CONNECT = "http://127.0.0.1:38788/";   // where the add-on listens, on the host's own computer, after Deploy to Cloudflare
const MAX_BODY = 1 << 20;        // bytes a guest may send in one request
const MAX_MESSAGE = 256 * 1024;  // bytes (or characters) in one guest WebSocket message
const MAX_GUESTS = 200;          // guest WebSockets open at once
const MAX_PENDING = 100;         // guest requests in flight at once
const FIRST_BYTE_MS = 30000;     // how long the host's computer has to start answering
const REPLACED = 4001;           // close code: another computer attached as the host
// Not forwarded to OpenSing. `host` travels separately; the host's computer makes its own WebSocket handshake.
const DROP = new Set(["host", "connection", "upgrade", "keep-alive", "transfer-encoding", "te", "content-length", "accept-encoding",
  "authorization", "sec-websocket-key", "sec-websocket-version", "sec-websocket-extensions"]);
const DROP_BACK = new Set(["connection", "keep-alive", "transfer-encoding"]);

const page = (status, text) => new Response(
  `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>OpenSing</title>` +
  `<body style="font:1.2rem system-ui;margin:3rem 1.5rem;text-align:center"><p>${text}</p>`,
  { status, headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "retry-after": "10" } });

async function isHost(request, env) {
  const secret = env.HOST_SECRET || "", given = (request.headers.get("authorization") || "").replace(/^Bearer /, "");
  if (secret.length < 24) return false;   // never open with no secret, or a weak one
  const enc = new TextEncoder();
  const [a, b] = await Promise.all([secret, given].map((s) => crypto.subtle.digest("SHA-256", enc.encode(s))));
  return crypto.subtle.timingSafeEqual(a, b);
}

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (path === PROVE_PATH) {
      // Proof that this Worker holds the pass, tied to this address so that it can't be passed on by another one:
      // HMAC-SHA256(pass, "opensing-prove:<nonce>:<this host>"). The pass itself never travels.
      const url = new URL(request.url), nonce = url.searchParams.get("nonce") || "", secret = env.HOST_SECRET || "";
      if (secret.length < 24 || !/^[0-9a-f]{32,64}$/.test(nonce)) return new Response("no\n", { status: 400 });
      const enc = new TextEncoder();
      const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
      const sig = await crypto.subtle.sign("HMAC", key, enc.encode(`opensing-prove:${nonce}:${url.host}`));
      return new Response([...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, "0")).join(""), { headers: { "cache-control": "no-store" } });
    }
    if (path === HOST_PATH || path === CHECK_PATH) {
      if (!(await isHost(request, env))) return new Response("Wrong pass.\n", { status: 401 });
      if (path === CHECK_PATH) return new Response("ok\n");
    }
    return env.PARTY.get(env.PARTY.idFromName("party")).fetch(request);
  },
};

export class Party extends DurableObject {
  pending = new Map();   // id -> a guest's web request waiting for, or receiving, its answer

  host() { return this.ctx.getWebSockets("host").find((ws) => ws.readyState === WebSocket.OPEN); }
  guest(id) { return this.ctx.getWebSockets("g:" + id).find((ws) => ws.readyState === WebSocket.OPEN); }

  newId() {
    for (;;) {
      const id = crypto.getRandomValues(new Uint32Array(1))[0];
      if (!this.pending.has(id) && !this.ctx.getWebSockets("g:" + id).length) return id;
    }
  }

  // The host went away (or was replaced): nothing a guest has open can carry on.
  dropEverything(code, why) {
    for (const ws of this.ctx.getWebSockets("host")) if (ws.readyState === WebSocket.OPEN) ws.close(code, why);
    for (const ws of this.ctx.getWebSockets("guest")) if (ws.readyState === WebSocket.OPEN) ws.close(1012, why);
    for (const [id, p] of this.pending) this.fail(id, p);
  }

  fail(id, p) {
    this.pending.delete(id);
    clearTimeout(p.timer);
    if (p.writer) p.writer.abort("The host went away").catch(() => {});
    else p.resolve(null);
  }

  async fetch(request) {
    const url = new URL(request.url);
    const upgrade = (request.headers.get("upgrade") || "").toLowerCase() === "websocket";

    if (url.pathname === HOST_PATH) {   // the Worker above has already checked the pass
      if (!upgrade) return new Response("Expected a WebSocket.\n", { status: 426 });
      this.dropEverything(REPLACED, "Another computer connected as the host");
      const pair = new WebSocketPair();
      this.ctx.acceptWebSocket(pair[1], ["host"]);
      return new Response(null, { status: 101, webSocket: pair[0] });
    }

    const host = this.host();
    if (!host) {
      // Whoever just deployed this sees the same page: one click tells OpenSing on their computer where this Worker is.
      const here = new URL(request.url).origin;
      return page(503, "The party isn't open right now. Ask the host, then try again.</p>" +
        `<p style="font-size:.9rem;margin-top:3rem">Are you the host, and have you just put this here? <a href="${CONNECT}?address=${encodeURIComponent(here)}">Connect it to OpenSing on this computer</a>.`);
    }
    const headers = [...request.headers].filter(([k]) => !DROP.has(k));
    const where = { url: url.pathname + url.search, host: url.host, headers };

    if (upgrade) {
      if (this.ctx.getWebSockets("guest").length >= MAX_GUESTS) return page(503, "The party is full. Try again in a moment.");
      // Ask OpenSing first, and open the guest's socket only if it opened its own: a refusal stays a refusal.
      const id = this.newId(), verdict = await this.ask(host, id, { t: "ws-open", id, ...where }, {});
      if (verdict?.t !== "ws-ok") {
        if (!verdict) try { host.send(JSON.stringify({ t: "ws-close", id, code: 1001 })); } catch {}
        return page(verdict ? 403 : 504, verdict ? "OpenSing refused that connection." : "The host's computer didn't answer. Try again.");
      }
      const pair = new WebSocketPair();
      this.ctx.acceptWebSocket(pair[1], ["guest", "g:" + id]);
      pair[1].serializeAttachment(id);
      return new Response(null, { status: 101, webSocket: pair[0], headers: verdict.protocol ? { "sec-websocket-protocol": verdict.protocol } : {} });
    }

    if (this.pending.size >= MAX_PENDING) return page(503, "The party is busy. Try again in a moment.");
    if (Number(request.headers.get("content-length") || 0) > MAX_BODY) {
      await request.body?.pipeTo(new WritableStream());   // read and drop it: answering before the upload ends loses the answer (seen under wrangler dev)
      return page(413, "That is too big to send.");
    }
    // ponytail: a body with no Content-Length is read whole before it is measured (Cloudflare's own cap applies first).
    const body = request.body ? new Uint8Array(await request.arrayBuffer()) : new Uint8Array();
    if (body.length > MAX_BODY) return page(413, "That is too big to send.");

    const id = this.newId();
    const answer = await this.ask(host, id, { t: "req", id, method: request.method, ...where, body: toBase64(body) }, { method: request.method });
    if (!answer) {
      try { host.send(JSON.stringify({ t: "cancel", id })); } catch {}
      return page(504, "The host's computer didn't answer. Try again.");
    }
    return answer;
  }

  // Send the host's computer a question and wait for its first answer: null if none comes in time or the host goes.
  ask(host, id, message, entry) {
    return new Promise((resolve) => {
      const timer = setTimeout(() => { this.pending.delete(id); resolve(null); }, FIRST_BYTE_MS);
      this.pending.set(id, { ...entry, resolve, timer });
      try { host.send(JSON.stringify(message)); } catch { this.fail(id, this.pending.get(id)); }
    });
  }

  webSocketMessage(ws, data) {
    if (this.ctx.getTags(ws).includes("host")) return this.fromHost(ws, data);
    const id = ws.deserializeAttachment(), host = this.host();
    if (!host) return ws.close(1012, "The party isn't open right now");
    if ((typeof data === "string" ? data.length : data.byteLength) > MAX_MESSAGE) return ws.close(1009, "Too big");
    host.send(typeof data === "string" ? JSON.stringify({ t: "ws-msg", id, data }) : withId(id, data));
  }

  fromHost(host, data) {
    if (typeof data !== "string") {
      const id = new DataView(data).getUint32(0), bytes = new Uint8Array(data, 4), p = this.pending.get(id);
      if (!p) return this.guest(id)?.send(bytes);
      if (!p.writer) return;
      // The ack is what lets the host's computer send the next piece: a slow phone slows the reading down, not this object's memory up.
      p.writer.write(bytes).then(
        () => { try { host.send(JSON.stringify({ t: "ack", id })); } catch {} },
        () => { this.pending.delete(id); try { host.send(JSON.stringify({ t: "cancel", id })); } catch {} });
      return;
    }
    const m = JSON.parse(data), p = this.pending.get(m.id);
    if (m.t === "ws-msg") this.guest(m.id)?.send(m.data);
    else if (m.t === "ws-close") this.guest(m.id)?.close(sendable(m.code), String(m.reason || "").slice(0, 100));
    else if (!p) return;
    else if (m.t === "ws-ok" || m.t === "ws-fail") {
      this.pending.delete(m.id);
      clearTimeout(p.timer);
      p.resolve(m);
    } else if (m.t === "res" && !p.writer) {
      clearTimeout(p.timer);
      const headers = new Headers();
      for (const [k, v] of m.headers) if (!DROP_BACK.has(k.toLowerCase())) headers.append(k, v);
      if (p.method === "HEAD" || [204, 205, 304].includes(m.status)) {
        this.pending.delete(m.id);
        return p.resolve(new Response(null, { status: m.status, headers }));
      }
      const length = headers.get("content-length");
      const { readable, writable } = length === null ? new TransformStream() : new FixedLengthStream(Number(length));
      p.writer = writable.getWriter();
      p.resolve(new Response(readable, { status: m.status, headers }));
    } else if (m.t === "end" && p.writer) {
      this.pending.delete(m.id);
      p.writer.close().catch(() => {});
    } else if (m.t === "fail") this.fail(m.id, p);
  }

  webSocketClose(ws, code, reason) {
    if (this.ctx.getTags(ws).includes("host")) {
      if (!this.host()) this.dropEverything(1012, "The host's computer disconnected");
    } else {
      try { this.host()?.send(JSON.stringify({ t: "ws-close", id: ws.deserializeAttachment(), code })); } catch {}
    }
    try { ws.close(sendable(code), reason); } catch {}
  }

  webSocketError(ws) { this.webSocketClose(ws, 1011, ""); }
}

const sendable = (code) => (code === 1000 || (code >= 3000 && code <= 4999) ? code : 1011);

function withId(id, data) {
  const out = new Uint8Array(4 + data.byteLength);
  new DataView(out.buffer).setUint32(0, id);
  out.set(new Uint8Array(data), 4);
  return out;
}

function toBase64(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}
