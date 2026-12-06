"""Party link: an OpenSing add-on. Guests join from anywhere through a Cloudflare Worker on the host's own account.

A Worker can't reach a computer at home, so this computer connects out to the Worker (one WebSocket, opened with a
pass only the host and the Worker know) and the Worker sends every guest's web request and WebSocket back through
it. This file answers them from OpenSing's door for add-ons, keeping the Host header the guest used.
The Worker is worker.js (its project is the worker folder). The card's "Deploy to Cloudflare" opens Cloudflare's own
deploy page for it; "Set it up with the token" does the same with an API token, used once and not kept. README.md is
the guide.
"""
import asyncio
import base64
import hashlib
import hmac
import http.client
import json
import os
import secrets as random
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

HOST_PATH = "/_opensing/host"     # the same two paths as in worker.js
CHECK_PATH = "/_opensing/check"
PROVE_PATH = "/_opensing/prove"
CONNECT_PORT = 38788              # where the Worker's "Connect it to OpenSing" link leads, on this computer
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


BUTTON = "https://deploy.workers.cloudflare.com/?url=https://github.com/a-streetcoder/OpenSing/tree/main/addons/party-link/worker"
CLOUDFLARE = os.environ.get("OPENSING_CLOUDFLARE_API", "https://api.cloudflare.com/client/v4")   # another address only in tests


def cloudflare(token, method, path, body=None, kind="application/json"):
    """One call to Cloudflare's API with the host's token. Returns its result, or raises OSError with Cloudflare's words."""
    data = json.dumps(body).encode() if kind == "application/json" and body is not None else body
    request = urllib.request.Request(CLOUDFLARE + path, data=data, method=method,
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": kind, "User-Agent": "opensing-party-link"})
    try:
        with urllib.request.urlopen(request, timeout=60) as reply:
            return json.load(reply).get("result")
    except urllib.error.HTTPError as e:
        try:
            said = "; ".join(x.get("message", "") for x in json.load(e).get("errors", []))
        except ValueError:
            said = ""
        raise OSError(f"{e.code} {said}".strip()) from None


def upload(token, account, name, code, secret, first):
    """Put the Worker on the account: its code, its one Durable Object and the pass, as a secret of the Worker's."""
    about = {"main_module": "worker.js", "compatibility_date": "2026-06-01",
             "bindings": [{"type": "durable_object_namespace", "name": "PARTY", "class_name": "Party"},
                          {"type": "secret_text", "name": "HOST_SECRET", "text": secret}]}
    if first:
        about["migrations"] = {"new_tag": "v1", "new_sqlite_classes": ["Party"]}
    edge = "opensing" + random.token_hex(12)
    body = b"".join([
        f'--{edge}\r\nContent-Disposition: form-data; name="metadata"\r\nContent-Type: application/json\r\n\r\n'.encode(), json.dumps(about).encode(),
        f'\r\n--{edge}\r\nContent-Disposition: form-data; name="worker.js"; filename="worker.js"\r\nContent-Type: application/javascript+module\r\n\r\n'.encode(), code,
        f"\r\n--{edge}--\r\n".encode()])
    return cloudflare(token, "PUT", f"/accounts/{account}/workers/scripts/{name}", body, f"multipart/form-data; boundary={edge}")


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


def proves(address, secret):
    """Does the Worker at this address hold our pass? Asked without sending the pass, and tied to the address, so an
    address that only passes the question on to the real Worker fails."""
    nonce = random.token_hex(16)
    try:
        request = urllib.request.Request(f"{address}{PROVE_PATH}?nonce={nonce}", headers={"User-Agent": "opensing-party-link"})
        with urllib.request.urlopen(request, timeout=15) as reply:
            said = reply.read(200).decode("ascii", "replace").strip()
    except (OSError, ValueError, http.client.HTTPException):
        return False
    wanted = hmac.new(secret.encode(), f"opensing-prove:{nonce}:{urlsplit(address).netloc}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(said, wanted)


def wait_for_worker(secret, seconds, progress):
    """After Deploy to Cloudflare: wait on this computer for the new Worker's "Connect it to OpenSing" link to be
    pressed in the host's browser, and return the Worker's address once it has proved it holds the pass. None if
    nobody came in time, or another program has the port."""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.parse import parse_qs
    found = []

    class Door(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            address = clean(parse_qs(urlsplit(self.path).query).get("address", [""])[0])
            ok = bool(address) and proves(address, secret)
            if ok:
                found.append(address)
            text = ("Connected. OpenSing now knows where your Worker is: you can close this tab." if ok else
                    "That isn't a Worker with OpenSing's pass, so nothing was changed. Type its address on the Party link card instead.")
            body = f'<!doctype html><meta charset="utf-8"><title>OpenSing</title><body style="font:1.2rem system-ui;margin:3rem 1.5rem;text-align:center"><p>{text}</p>'.encode()
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    try:
        server = HTTPServer(("127.0.0.1", CONNECT_PORT), Door)
    except OSError:
        return None
    server.timeout = 2
    until = time.time() + seconds
    with server:
        while not found and time.time() < until:
            progress("Waiting for you at Cloudflare. When it has deployed, open the Worker's address and press Connect it to OpenSing",
                     done=int(seconds - (until - time.time())), total=int(seconds))
            server.handle_request()
    return found[0] if found else None


def clean(address):
    """'party.example.workers.dev/' -> 'https://party.example.workers.dev', or '' if it isn't an address."""
    address = address.strip().rstrip("/")
    if address and "//" not in address:
        address = "https://" + address
    try:
        parts = urlsplit(address)
        parts.port   # one that isn't a number is no address
    except ValueError:
        return ""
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
        opensing.settings.set("deploying", False)
        return f"The Worker accepted the pass. Guests can now join from anywhere at {address.split('//')[1]} while OpenSing is open."

    # --- Cloudflare's own "Deploy to Cloudflare" page does the work: the host signs in there and presses Deploy.
    def button(values, progress):
        secret = saved_pass() if len(saved_pass()) >= 24 else random.token_hex(32)
        opensing.secrets.set("pass", secret)
        copy = ["clip"] if sys.platform == "win32" else ["pbcopy"] if sys.platform == "darwin" else ["xclip", "-selection", "clipboard"]
        try:
            subprocess.run(copy, input=secret.encode(), check=True, timeout=10)
            where = "It is on your clipboard: paste it there"
        except (OSError, subprocess.SubprocessError):
            where = f"It is {secret}"
        if not os.environ.get("OPENSING_NO_BROWSER"):
            import webbrowser
            webbrowser.open(BUTTON)
        opensing.settings.set("deploying", True)   # until an address is saved, the card keeps saying what is left to do
        progress(f"Cloudflare has opened in your browser. When it asks for HOST_SECRET, give it your pass. {where}. Then press Deploy")
        time.sleep(4)   # long enough to read that before the waiting line replaces it
        # The new Worker's own page has a link that tells this computer where it is, so nothing has to be typed.
        address = wait_for_worker(secret, float(os.environ.get("OPENSING_CONNECT_WAIT", 900)), progress)
        if not address:
            return (f"At Cloudflare, give HOST_SECRET your pass ({where[0].lower()}{where[1:]}) and press Deploy. Then type the address it "
                    "gives you (it ends in workers.dev) under Advanced and press Save and check.")
        opensing.settings.set("address", address)
        opensing.settings.set("deploying", False)
        return f"Connected. Guests can now join from anywhere at {address.split('//')[1]} while OpenSing is open."

    # --- The same, done for the host: with an API token of theirs, the Worker is put on their account and connected.
    def deploy(values, progress):
        token = values.get("token", "").strip()
        if not token:
            raise opensing.Problem("Paste a Cloudflare API token first (under Advanced). Make one at dash.cloudflare.com: My Profile, API Tokens, "
                                   "Create Token, with the template \"Edit Cloudflare Workers\". It is used once and not kept.")
        try:
            progress("Asking Cloudflare which account this is")
            accounts = cloudflare(token, "GET", "/accounts") or []
            wanted = values.get("account", "").strip().lower()
            mine = [a for a in accounts if wanted in (a["id"], a["name"].lower())] if wanted else accounts
            if len(mine) != 1:
                names = ", ".join(a["name"] for a in accounts) or "none"
                raise opensing.Problem(f"That token reaches these accounts: {names}. Type the name of the one to use in the Account box."
                                       if accounts else "That token reaches no account. Make it with the template \"Edit Cloudflare Workers\".")
            account = mine[0]["id"]
            progress("Finding your workers.dev address")
            try:
                sub = (cloudflare(token, "GET", f"/accounts/{account}/workers/subdomain") or {}).get("subdomain")
            except OSError:
                sub = None
            if not sub:   # an account that has never had a Worker has no address yet: it gets one
                sub = cloudflare(token, "PUT", f"/accounts/{account}/workers/subdomain", {"subdomain": "sing-" + random.token_hex(4)})["subdomain"]
            name = opensing.settings.get("worker", "") or "opensing-party-" + random.token_hex(3)   # hard to guess, and the same one next time
            secret = saved_pass() if len(saved_pass()) >= 24 else random.token_hex(32)
            code = (opensing.folder / "worker.js").read_bytes()
            progress("Putting the Worker on your Cloudflare account")
            try:
                upload(token, account, name, code, secret, first=not opensing.settings.get("worker", ""))
            except OSError:   # it is there already (or isn't, after all): the other way round
                upload(token, account, name, code, secret, first=bool(opensing.settings.get("worker", "")))
            opensing.settings.set("worker", name)
            cloudflare(token, "POST", f"/accounts/{account}/workers/scripts/{name}/subdomain", {"enabled": True, "previews_enabled": False})
        except OSError as e:
            raise opensing.Problem(f"Cloudflare said no ({e}). Check the token: it needs the template \"Edit Cloudflare Workers\".") from None
        address = f"https://{name}.{sub}.workers.dev"
        opensing.secrets.set("pass", secret)
        opensing.settings.set("address", address)
        opensing.settings.set("deploying", False)
        problem = "It hasn't answered yet."
        for tries in range(18):   # a new address takes up to a minute or two to answer everywhere
            progress("Waiting for the new address to answer", done=tries, total=18)
            if not (problem := check(address, secret)):
                return f"Done. Guests can now join from anywhere at {address.split('//')[1]} while OpenSing is open. The token wasn't kept: you can delete it at Cloudflare."
            time.sleep(5)
        return f"The Worker is on your account at {address.split('//')[1]}, but it hasn't answered yet ({problem}) Press Save and check in a minute."

    def forget(values):
        opensing.settings.set("address", "")
        opensing.settings.set("deploying", False)
        opensing.secrets.delete("pass")
        return "Forgotten. Guests join on your Wi-Fi only."

    def status():
        address, secret = configured()
        if opensing.settings.get("deploying", False):   # Deploy to Cloudflare was pressed, and no address has been saved since
            using = f" Until then the link still uses {address.split('//')[1]}." if address else ""
            return {"text": "One step left: type the address Cloudflare gave your Worker (it ends in workers.dev) under Advanced "
                            f"and press Save and check.{using}", "values": {"address": address}}
        if not (address and secret):
            return {"text": "Not set up: guests join on your Wi-Fi only.", "values": {"address": address}, "hide": ["forget"]}
        return {"text": live["text"] or f"Set up for {address.split('//')[1]}.", "values": {"address": address}}

    opensing.card(
        note="Guests join from anywhere, not only on your Wi-Fi: anyone who has the address and the party's code can join "
             "as a guest (admin and the host's controls can't be reached that way). It runs through a small program on "
             "your own Cloudflare account. A free account is enough, and the address is free. Press Deploy with "
             "Cloudflare: your browser opens Cloudflare, which sets it up (it keeps a copy of the program in your GitHub "
             "or GitLab account). When it has finished, open the address it gives you and press Connect it to OpenSing.",
        guide="https://github.com/a-streetcoder/OpenSing/tree/main/addons/party-link#readme",
        fields=[{"name": "address", "label": "The Worker's address", "placeholder": "https://opensing-party.my-name.workers.dev", "advanced": True},
                {"name": "pass", "label": "Its pass, HOST_SECRET (leave empty to keep the one OpenSing made)", "kind": "secret", "advanced": True},
                {"name": "token", "label": "Or, without GitHub: a Cloudflare API token", "kind": "secret", "advanced": True},
                {"name": "account", "label": "Account, if that token reaches several", "placeholder": "Its name at Cloudflare", "advanced": True}],
        actions=[{"name": "button", "label": "Deploy with Cloudflare", "run": button, "primary": True},
                 {"name": "save", "label": "Save and check", "run": save, "advanced": True},
                 {"name": "deploy", "label": "Set it up with the token", "run": deploy, "advanced": True},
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
