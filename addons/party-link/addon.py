"""Party link: an OpenSing add-on. Guests join from anywhere through a Cloudflare Worker on the host's own account.

A Worker can't reach a computer at home, so this computer connects out to the Worker (one WebSocket, opened with a
pass only the host and the Worker know) and the Worker sends every guest's web request and WebSocket back through
it. This file answers them from OpenSing's door for add-ons, keeping the Host header the guest used.
The Worker and how to deploy it: worker/README.md, which comes with this add-on's source.
"""
import asyncio
import base64
import http.client
import json
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

HOST_PATH = "/_opensing/host"     # the same two paths as in worker.js
CHECK_PATH = "/_opensing/check"
PIECE = 256 * 1024                # bytes of an answer sent to the Worker at a time
REPLACED = 4001                   # the Worker's close code for "another computer attached as the host"


class Refused(Exception):
    """The Worker answered, and said no."""


async def tunnel(worker, secret, door, closed, opened=lambda: None):
    """Attach to the Worker as the host's computer and serve guests from `door` until the connection ends or
    closed() is true. Returns the close code. `worker` and `door` are http(s) addresses."""
    import websockets   # here, not at the top: the helper has it (addon.json's needs), `try` may not

    target = urlsplit(door)
    loop = asyncio.get_running_loop()
    sockets = {}   # id -> the queue of what a guest's WebSocket sent
    flows = {}     # id -> [semaphore the Worker's acks release, cancelled?]
    tasks = set()

    try:
        ws = await websockets.connect("ws" + worker.rstrip("/")[4:] + HOST_PATH, max_size=8 << 20,
                                      additional_headers={"Authorization": f"Bearer {secret}"})
    except websockets.InvalidStatus as e:
        raise Refused(e.response.status_code) from None

    def send_from_thread(what):
        asyncio.run_coroutine_threadsafe(ws.send(what), loop).result(60)

    def answer(m, flow):   # in a thread: one web request, from the door, back to the Worker in pieces
        ident, prefix = m["id"], m["id"].to_bytes(4, "big")
        conn = http.client.HTTPConnection(target.hostname, target.port, timeout=60)
        try:
            body = base64.b64decode(m["body"])
            conn.putrequest(m["method"], m["url"], skip_host=True, skip_accept_encoding=True)
            conn.putheader("Host", m["host"])   # what the guest used: OpenSing compares it with Origin
            for key, value in m["headers"]:
                conn.putheader(key, value)
            if body or m["method"] in ("POST", "PUT", "PATCH"):
                conn.putheader("Content-Length", str(len(body)))
            conn.endheaders(body)
            reply = conn.getresponse()
            send_from_thread(json.dumps({"t": "res", "id": ident, "status": reply.status, "headers": reply.getheaders()}))
            while piece := reply.read(PIECE):
                send_from_thread(prefix + piece)
                if not flow[0].acquire(timeout=60) or flow[1]:   # the next piece only once the guest took this one
                    raise ConnectionError("the guest stopped reading")
            send_from_thread(json.dumps({"t": "end", "id": ident}))
        except Exception:
            try:
                send_from_thread(json.dumps({"t": "fail", "id": ident}))
            except Exception:
                pass
        finally:
            conn.close()
            flows.pop(ident, None)

    async def guest_socket(m, queue):   # one guest's WebSocket, carried to the door and back
        ident, prefix = m["id"], m["id"].to_bytes(4, "big")
        code, reason = 1011, ""
        headers = [(k, v) for k, v in m["headers"] if k != "sec-websocket-protocol"]
        asked = [p.strip() for k, v in m["headers"] if k == "sec-websocket-protocol" for p in v.split(",")]
        try:
            # The address is the guest's (so Host is theirs); host= and port= are where it really connects.
            inner = await websockets.connect(f"ws://{m['host']}{m['url']}", host=target.hostname, port=target.port,
                                             proxy=None, max_size=8 << 20, user_agent_header=None,
                                             additional_headers=headers, subprotocols=asked or None)
        except Exception as e:   # the door refused it (OpenSing does when Origin and Host differ), or isn't there
            sockets.pop(ident, None)
            status = e.response.status_code if isinstance(e, websockets.InvalidStatus) else 502
            return await ws.send(json.dumps({"t": "ws-fail", "id": ident, "status": status}))
        try:
            await ws.send(json.dumps({"t": "ws-ok", "id": ident, "protocol": inner.subprotocol}))
            async with inner:
                async def up():
                    while (item := await queue.get()) is not None:
                        await inner.send(item)

                async def down():
                    async for message in inner:
                        await ws.send(json.dumps({"t": "ws-msg", "id": ident, "data": message})
                                      if isinstance(message, str) else prefix + message)

                both = [asyncio.create_task(up()), asyncio.create_task(down())]
                await asyncio.wait(both, return_when=asyncio.FIRST_COMPLETED)
                for task in both:
                    task.cancel()
            code, reason = inner.close_code or 1000, inner.close_reason or ""
        except Exception:
            pass   # the door went away: the guest's socket closes with 1011
        finally:
            sockets.pop(ident, None)
            try:
                await ws.send(json.dumps({"t": "ws-close", "id": ident, "code": code, "reason": reason}))
            except Exception:
                pass

    async def watch():
        while not closed():
            await asyncio.sleep(0.5)
        await ws.close()

    def start(coroutine):
        task = asyncio.create_task(coroutine)
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    start(watch())
    opened()
    try:
        async for message in ws:
            if isinstance(message, bytes):
                if queue := sockets.get(int.from_bytes(message[:4], "big")):
                    queue.put_nowait(message[4:])
                continue
            m = json.loads(message)
            kind, ident = m["t"], m["id"]
            if kind == "req":
                flow = flows[ident] = [threading.Semaphore(0), False]
                start(asyncio.to_thread(answer, m, flow))
            elif kind == "ack" and ident in flows:
                flows[ident][0].release()
            elif kind == "cancel" and ident in flows:
                flows[ident][1] = True
                flows[ident][0].release()
            elif kind == "ws-open":
                sockets[ident] = asyncio.Queue()
                start(guest_socket(m, sockets[ident]))
            elif kind == "ws-msg" and ident in sockets:
                sockets[ident].put_nowait(m["data"])
            elif kind == "ws-close" and ident in sockets:
                sockets[ident].put_nowait(None)
    except websockets.ConnectionClosed:
        pass
    finally:
        for flow in list(flows.values()):   # let the threads that are waiting for an ack go
            flow[1] = True
            flow[0].release()
        for task in list(tasks):
            task.cancel()
        await ws.close()
    return ws.close_code


def check(address, secret):
    """Ask the Worker whether this pass is the one it has. Raises the words for the host if not."""
    request = urllib.request.Request(address + CHECK_PATH, headers={"Authorization": f"Bearer {secret}", "User-Agent": "opensing-party-link"})
    try:
        urllib.request.urlopen(request, timeout=15).close()
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return ("The Worker answered, but its pass is different. Type the same pass you gave "
                    "`wrangler secret put HOST_SECRET` (24 characters or more).")
        return f"Something answered at that address, but not the party link Worker (it said {e.code})."
    except OSError as e:
        return f"Couldn't reach that address ({getattr(e, 'reason', e)}). Check it, and that the Worker is deployed."
    return ""


def clean(address):
    """'party.example.workers.dev/' -> 'https://party.example.workers.dev', or '' if it isn't an address."""
    address = address.strip().rstrip("/")
    if address and "//" not in address:
        address = "https://" + address
    parts = urlsplit(address)
    local = parts.hostname in ("127.0.0.1", "localhost")   # plain http only for trying it on this computer
    if not parts.hostname or parts.path or parts.query or parts.scheme not in (("http", "https") if local else ("https",)):
        return ""
    return address


def setup(opensing):
    live = {"text": "", "paused": False}   # this load's state: the thread writes it, the cards read it

    def saved_pass():
        try:
            return opensing.secrets.get("pass") or ""
        except Exception as e:   # no keychain to ask (seen under `try`): the same as no pass
            opensing.log(f"Party link: the keychain didn't answer ({type(e).__name__}).")
            return ""

    def configured():
        return opensing.settings.get("address", ""), saved_pass()

    def say(text):
        if text == live["text"]:
            return
        live["text"] = text
        opensing.log(f"Party link: {text}")
        try:
            opensing.show("host", text)
        except Exception:
            pass

    # --- Its card, in the Add-ons tab: where the Worker is, and the pass.
    def save(values):
        address = clean(values.get("address", ""))
        if not address:
            raise opensing.Problem("Type your Worker's address, like https://my-party.my-name.workers.dev")
        secret = values.get("pass", "").strip() or saved_pass()
        if len(secret) < 24:
            raise opensing.Problem("Type the pass you gave the Worker (wrangler secret put HOST_SECRET). It is 24 characters or more.")
        if problem := check(address, secret):
            raise opensing.Problem(problem)
        opensing.secrets.set("pass", secret)
        opensing.settings.set("address", address)
        return f"The Worker accepted the pass. Guests can now join from anywhere at {address.split('//')[1]} while OpenSing is open."

    def forget(values):
        opensing.settings.set("address", "")
        opensing.secrets.delete("pass")
        return "Forgotten. Guests join on your Wi-Fi only."

    def status():
        address, secret = configured()
        if not (address and secret):
            return {"text": "Not set up: guests join on your Wi-Fi only.", "values": {"address": address}, "hide": ["forget"]}
        return {"text": live["text"] or f"Set up for {address.split('//')[1]}.", "values": {"address": address}}

    opensing.card(
        note="This opens your party beyond your Wi-Fi: anyone on the internet who has the address below and the party's "
             "code can join as a guest. How: this computer keeps a connection open to a Cloudflare Worker on your own "
             "Cloudflare account, and the Worker passes guests through it to OpenSing's door for guests from outside "
             "(admin and the host's controls can't be reached that way). Deploy the Worker once (the README in its `worker` folder says how), "
             "then type its address and the pass you gave it. The TV then shows that address and its QR code opens it.",
        fields=[{"name": "address", "label": "Worker's address", "placeholder": "https://my-party.my-name.workers.dev"},
                {"name": "pass", "label": "Pass (HOST_SECRET)", "kind": "secret"}],
        actions=[{"name": "save", "label": "Save and check", "run": save, "primary": True},
                 {"name": "forget", "label": "Turn off and forget", "run": forget}],
        status=status,
    )

    # --- The connection itself: a thread started at "ready", for as long as this load of the add-on lives.
    def keep_open():
        address, secret = configured()
        if not (opensing.door and address and secret):
            return
        shown = address.split("//")[1]

        def opened():
            opensing.join_address(address, shown=shown)   # the QR code opens it; the TV writes `shown`
            say(f"Guests can join from anywhere at {shown}.")

        wait = 2
        while not opensing.closed:
            if live["paused"]:
                time.sleep(0.5)
                continue
            began, code = time.monotonic(), None
            try:
                code = asyncio.run(tunnel(address, secret, opensing.door, lambda: opensing.closed or live["paused"], opened))
                why = "Another computer connected to the Worker with this pass" if code == REPLACED else "The link to the Worker dropped"
            except Refused as e:
                why = ("The Worker refused the pass: save it again on the Party link card" if e.args[0] == 401
                       else f"The Worker's address answered {e.args[0]}")
            except Exception as e:
                why = f"Couldn't reach the Worker ({type(e).__name__})"
            if opensing.closed:
                return   # switched off or loaded again: OpenSing drops the address itself
            opensing.join_address("")   # the TV goes back to the Wi-Fi address rather than show a dead one
            if live["paused"]:
                say("Closed by you: guests join on your Wi-Fi only.")
                continue
            # Straight back after a drop that followed a good while connected; otherwise slower each time, and slowest
            # where hurrying would do harm (a wrong pass, or two computers pushing each other off).
            wait = 60 if code == REPLACED or why.startswith("The Worker refused") else 2 if time.monotonic() - began > 60 else min(wait * 2, 60)
            say(f"{why}. Guests join on your Wi-Fi for now; trying again in {wait} seconds.")
            until = time.monotonic() + wait
            while time.monotonic() < until and not opensing.closed and not live["paused"]:
                time.sleep(0.5)

    opensing.on("ready", lambda: threading.Thread(target=keep_open, daemon=True).start())

    # --- For the host during the party (the Live tab, and their phone): see the link, close it, open it again.
    def close_link(values):
        live["paused"] = True
        return "Closing it. Guests from outside are disconnected; the TV shows your Wi-Fi address."

    def open_link(values):
        if not all(configured()):
            raise opensing.Problem("Set it up first: the Add-ons tab on your computer, Party link.")
        live["paused"] = False
        return "Opening it again."

    opensing.host_card("Party link", note="Guests from outside your Wi-Fi come in through your Cloudflare Worker.",
                       actions=[{"name": "close", "label": "Wi-Fi only", "run": close_link},
                                {"name": "open", "label": "Open to anywhere", "run": open_link, "primary": True}])
