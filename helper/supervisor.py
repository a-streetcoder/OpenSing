"""Each code add-on in its own program (#164), with the add-on API unchanged.

The helper keeps, for each add-on, the same Addon object as before (addons.py): its parts are registered on it and the
helper calls them as always. What differs is who registers them: the add-on's addon.py runs in a program of its own
(addon_host.py), and every opensing call it makes comes here and is made on that object; a function it hands over
(a source's search, an event handler) is kept there and called across. So a crash, a hang or a stray import in an
add-on can't take the helper down: its program is started again, or switched off with the reason on its card.

The conversation is JSON lines on the program's stdin and stdout, either side asking the other; each question has an
id and is answered on a thread, so a part that calls back (a progress line) works. Only plain data crosses: text,
numbers, lists, dicts, paths, bytes, and functions or generators as handles. Nothing is unpickled.

The host key stays here. An add-on's opensing.server and opensing.auth lead to a broker in the helper that answers the
two requests add-ons may make (docs/addons.md, OpenSing on this computer) and nothing else.
"""
import base64
import itertools
import json
import os
import queue
import sys
import threading
import time
import types
from pathlib import Path

# Only what an add-on's program needs is imported here; the helper's side imports the rest where it uses it, so each
# add-on's program stays small (#164: about 20 MB each).

HERE = Path(__file__).resolve().parent
SETUP_SECONDS = 60  # an add-on's setup that takes longer is stopped, with that on its card
PING_EVERY, PING_WAIT = 5, 15  # a program that doesn't answer for PING_WAIT seconds is stopped and started again
RESTARTS, WINDOW = 3, 600  # this many stops within WINDOW seconds switch the add-on off until OpenSing starts again
# A call into an add-on that gives no sign of life (a progress line, an opensing call) for this many seconds is stuck:
# its program is stopped and started again. By what the function was handed to; None: no limit (making a song can
# be silent for long). A stuck call isn't caught by PING_WAIT, as its program still answers.
QUIET = {"maker": None, "step": None, "source": 600, "store": 600, "finish": 600, "card": 600, "host_card": 600,
         "format": 120, "lyrics": 120}
IDLE = 60  # an add-on that says "sleeps" in addon.json has its program stopped after this many seconds unused (#241)
QUIET_DEFAULT = 60  # events, buttons, gates, labels: quick by nature


def warn(*args):
    import logging
    logging.warning(*args)


class Words(str):
    """A text of the add-on's i18n/ folder in its own program: its English here, and its key and values (given) for the
    helper, which has the folder's texts (make.Theirs)."""

    def __new__(cls, text, *given):
        self = super().__new__(cls, text)
        self.given = list(given)
        return self


class Problem(Exception):
    """opensing.Problem in an add-on's program: a text to show as it is. The helper sets this to addons.Problem."""


class Gone(Exception):
    """The other program stopped, or the function asked for isn't there any more."""


class Failed(Exception):
    """What a call raised on the other side, with its kind's name (Problem keeps being a Problem)."""

    def __init__(self, kind, text):
        super().__init__(text)
        self.kind = kind


class Link:
    """One end of the conversation. serve(do, data) answers the other side's questions."""

    def __init__(self, reader, writer, serve, name=""):
        self.reader, self.writer, self.serve, self.name = reader, writer, serve, name
        self.ids = itertools.count(1)
        self.waiting = {}  # question id -> [threading.Event, answer]
        self.mine = {}  # handle -> a function or generator of this side's, handed to the other
        self.handle_of = {}  # id(function) -> its handle, so one function handed over twice is one handle
        self.write_lock = threading.Lock()
        self.inbox = None  # a queue while the asking thread answers questions itself (setup: see Program.start)
        self.closed = False
        self.local = threading.local()  # on a thread answering a question: its id (serving), and for what (method)
        self.heard = {}  # question id -> when the other side last did something while answering it
        self.limits = False  # the helper's side: calls into the add-on get QUIET limits
        self.words = None  # the helper's side: makes a text of the add-on's i18n/ folder from its key and values
        self.stuck = None  # the helper's side: called with the reason when a call is stuck
        self.owner = None  # the helper's side: the Program, when it may be asleep and is woken by a call
        threading.Thread(target=self._read, daemon=True, name=f"addon-{name}-read").start()

    # What crosses: plain data, and handles for functions and generators.
    def encode(self, value, scope=None):
        if isinstance(value, str) and hasattr(value, "given"):
            return {"$s": [str(value), *value.given]}
        if value is None or isinstance(value, (bool, int, float, str)):
            return value
        if isinstance(value, Path):
            return {"$p": str(value)}
        if isinstance(value, (bytes, bytearray)):
            return {"$b": base64.b64encode(bytes(value)).decode()}
        if isinstance(value, (list, set, frozenset)):
            return [self.encode(v, scope) for v in value]
        if isinstance(value, tuple):
            return {"$t": [self.encode(v, scope) for v in value]}
        if isinstance(value, dict):
            if all(isinstance(k, str) and not k.startswith("$") for k in value):
                return {k: self.encode(v, scope) for k, v in value.items()}
            return {"$d": [[self.encode(k, scope), self.encode(v, scope)] for k, v in value.items()]}
        if isinstance(value, types.GeneratorType):
            return {"$g": self._keep(value, scope, reuse=False)}
        if callable(value):
            return {"$f": self._keep(value, scope), "s": signature_of(value)}
        if hasattr(value, "tolist"):  # a numpy array or number
            return self.encode(value.tolist(), scope)
        raise TypeError(f"{type(value).__name__} can't be passed between OpenSing and an add-on")

    def decode(self, value):
        if isinstance(value, list):
            return [self.decode(v) for v in value]
        if not isinstance(value, dict):
            return value
        if "$f" in value and set(value) <= {"$f", "s"}:
            return self._remote(value["$f"], value.get("s"))
        if len(value) == 1:
            (k, v), = value.items()
            if k == "$p":
                return Path(v)
            if k == "$s":
                return self.words(v[1], **v[2]) if self.words else Words(*v)
            if k == "$b":
                return base64.b64decode(v)
            if k == "$t":
                return tuple(self.decode(x) for x in v)
            if k == "$d":
                return {self.decode(a): self.decode(b) for a, b in v}
            if k == "$f":
                return self._remote(v)
            if k == "$g":
                return self._remote_items(v, self._limit())
        return {k: self.decode(v) for k, v in value.items()}

    def _keep(self, thing, scope, reuse=True):
        if reuse and id(thing) in self.handle_of and self.mine.get(self.handle_of[id(thing)]) is thing:
            return self.handle_of[id(thing)]
        handle = f"h{next(self.ids)}"
        self.mine[handle] = thing
        if reuse:
            self.handle_of[id(thing)] = handle
        if scope is not None:
            scope.append(handle)
        return handle

    def drop(self, handles):
        for h in handles:
            thing = self.mine.pop(h, None)
            if thing is not None and self.handle_of.get(id(thing)) == h:
                del self.handle_of[id(thing)]

    def _limit(self):
        """The quiet limit for a function handed over now: by the opensing method it was handed to."""
        method = getattr(self.local, "method", None)
        return (method, QUIET.get(method, QUIET_DEFAULT)) if self.limits else (method, None)

    def _remote(self, handle, sig=None):
        limit = self._limit()
        made = self.owner.made_in(getattr(self.local, "raw", None)) if self.owner else None

        def remote(*args, **kwargs):
            data = {"h": handle, "args": args, "kw": kwargs}
            return self.owner.ask("invoke", data, made, quiet=limit) if self.owner else self.ask("invoke", data, quiet=limit)
        remote.__name__ = remote.__qualname__ = f"addon_{self.name}_{handle}"
        if sig is not None:  # the helper reads some parts' parameters (a card action that takes progress or not)
            import inspect
            remote.__signature__ = inspect.Signature([inspect.Parameter(n, k, **({"default": None} if d else {}))
                                                      for n, k, d in sig])
        return remote

    def _remote_items(self, handle, limit=(None, None)):
        if self.owner:  # half read, they are only in its program: it stays awake until they end
            self.owner.hold(1)
        try:
            while True:
                got = self.ask("next", {"h": handle}, quiet=limit)
                if isinstance(got, dict) and got.get("$stop"):
                    return got.get("value")
                yield got
        finally:
            if not self.closed:
                try:
                    self.ask("close", {"h": handle}, wait=False)
                except Gone:
                    pass
            if self.owner:
                self.owner.hold(-1)

    # Asking and answering.
    def ask(self, do, data, wait=True, timeout=None, keep=False, quiet=(None, None)):
        """keep: the functions in data stay callable after the answer (an add-on's registrations); else they are
        let go then (a progress function handed to one call). quiet: (what it was handed to, seconds) for a call
        that is stuck once the other side does nothing for it for that long."""
        if self.closed:
            raise Gone(f"The {self.name} add-on's program has stopped")
        qid = next(self.ids)
        scope = None if keep else []
        message = {"id": qid, "do": do, "data": self.encode(data, scope)}
        if getattr(self.local, "serving", None) is not None:  # asked while answering: a sign of life for that
            message["in"] = self.local.serving
        slot = [threading.Event(), None]
        if wait:
            self.waiting[qid] = slot
        self._send(message)
        if not wait:
            return None
        try:
            began = time.monotonic()
            while not slot[0].is_set():
                if self.inbox is not None:  # this thread answers the other side's questions meanwhile (setup)
                    try:
                        self._answer(self.inbox.get(timeout=0.05))
                    except queue.Empty:
                        pass
                else:
                    slot[0].wait(0.5)
                if self.closed and not slot[0].is_set():
                    raise Gone(f"The {self.name} add-on's program has stopped")
                if timeout and time.monotonic() - began > timeout:
                    raise TimeoutError(do)
                if quiet[1] and time.monotonic() - self.heard.get(qid, began) > quiet[1]:
                    why = f"its {quiet[0] or 'part'} gave no sign of life for {quiet[1]} s"
                    if self.stuck:
                        self.stuck(why)
                    raise Gone(f"The {self.name} add-on: {why}, so its program was started again")
        finally:
            self.waiting.pop(qid, None)
            self.heard.pop(qid, None)
            self.drop(scope or ())
        answer = slot[1]
        if "err" in answer:
            err = answer["err"]
            raise failure(err.get("kind", "Exception"), self.decode(err["words"]) if err.get("words") else err.get("text", ""))
        return self.decode(answer.get("ok"))

    def _send(self, message):
        line = (json.dumps(message, ensure_ascii=False, allow_nan=True) + "\n").encode("utf-8")
        with self.write_lock:
            try:
                self.writer.write(line)
                self.writer.flush()
            except (OSError, ValueError) as e:
                self.close()
                raise Gone(f"The {self.name} add-on's program has stopped") from e

    def _read(self):
        try:
            for line in self.reader:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if "in" in message:
                    self.heard[message["in"]] = time.monotonic()
                if "re" in message:
                    slot = self.waiting.get(message["re"])
                    if slot:
                        slot[1] = message
                        slot[0].set()
                elif self.inbox is not None:
                    self.inbox.put(message)
                elif message.get("do") == "ping":
                    self._reply(message["id"], "pong")
                else:
                    threading.Thread(target=self._answer, args=(message,), daemon=True).start()
        except (OSError, ValueError):
            pass
        self.close()

    def _answer(self, message):
        qid, do = message.get("id"), message.get("do")
        self.local.serving = qid
        raw = message.get("data")
        self.local.raw, self.local.unasked = raw, "in" not in message  # unasked: by itself, not while answering
        self.local.method = raw.get("path", "").partition(".")[0] if do == "call" and isinstance(raw, dict) else None
        try:
            data = self.decode(raw)
            if do == "invoke":
                thing = self.mine.get(data["h"])
                if thing is None:
                    raise Gone("That function isn't there any more")
                out = thing(*data.get("args", ()), **data.get("kw", {}))
                if hasattr(out, "__await__"):
                    import asyncio
                    out = asyncio.run(_awaited(out))
            elif do == "next":
                items = self.mine.get(data["h"])
                if items is None:
                    raise Gone("Those items aren't there any more")
                try:
                    out = next(items)
                except StopIteration as stop:
                    self.drop([data["h"]])
                    out = {"$stop": True, "value": stop.value}
            elif do == "close":
                items = self.mine.get(data["h"])
                self.drop([data["h"]])
                if items is not None:
                    items.close()
                out = None
            elif do == "ping":
                out = "pong"
            else:
                out = self.serve(do, data)
            self._reply(qid, out)
        except Exception as e:
            kind = getattr(e, "kind", None) or type(e).__name__
            try:
                words = {"words": self.encode(e.args[0])} if e.args and hasattr(e.args[0], "given") else {}
                self._send({"re": qid, "err": {"kind": kind, "text": str(e)[:2000], **words}})
            except Gone:
                pass  # the other side stopped while this was answered (a reload): no one is left to tell
        finally:
            self.local.raw = None

    def _reply(self, qid, out):
        try:
            encoded = self.encode(out)
        except TypeError as e:
            self._send({"re": qid, "err": {"kind": "TypeError", "text": str(e)}})
            return
        self._send({"re": qid, "ok": encoded})

    def close(self):
        if self.closed:
            return
        self.closed = True
        for slot in list(self.waiting.values()):
            slot[0].set()
            if slot[1] is None:
                slot[1] = {"err": {"kind": "Gone", "text": f"The {self.name} add-on's program has stopped"}}


def signature_of(function):
    """[[name, kind, has a default]] for each parameter, or None when it can't be told."""
    import inspect
    try:
        return [[p.name, int(p.kind), p.default is not p.empty] for p in inspect.signature(function).parameters.values()]
    except (TypeError, ValueError):
        return None


_kinds = {}


def failure(kind, text):
    """What a call raised on the other side, as an exception of the same name: a Problem stays addons.Problem, so it
    is shown as the add-on wrote it; another, say KeyError, is a Failed called KeyError, for the logs and the cards."""
    if kind in ("Problem", "SongError"):  # addons.Problem is make.SongError
        return Problem(text)
    if kind == "Gone":
        return Gone(text)
    if kind not in _kinds:
        _kinds[kind] = type(kind if kind.isidentifier() else "Failed", (Failed,), {})
    return _kinds[kind](kind, text)


async def _awaited(out):
    return await out


def no_internet(refuse):
    """From here on, this program reaches only this computer: refuse(), which raises, is called before any other
    address is looked up or connected to. For an add-on without the "internet" permission (#166). Python's own audit
    events, which can't be taken off again. It stops an add-on that plays fair, not one that means harm: another
    program it starts, or compiled code, isn't seen."""
    import ipaddress

    def here(host):
        host = host.decode("ascii", "replace") if isinstance(host, (bytes, bytearray)) else host
        if not host or host.lower() == "localhost":
            return True
        try:
            at = ipaddress.ip_address(host.split("%")[0])
        except ValueError:
            return False
        return at.is_loopback or at.is_unspecified

    def windows_asyncio():
        """asyncio on Windows connects without an audit event, so its two calls are held here. Seen when its loop
        starts, which connects a pair of sockets, so an add-on that doesn't use asyncio doesn't load it."""
        loop = sys.modules.get("asyncio.windows_events")
        if not loop or hasattr(loop.IocpProactor, "held"):
            return
        loop.IocpProactor.held = True
        for name, at in (("connect", 1), ("sendto", 3)):  # connect(conn, address), sendto(conn, buf, flags, addr)
            def held(self, *args, real=getattr(loop.IocpProactor, name), at=at):
                if len(args) > at and isinstance(args[at], tuple) and not here(args[at][0]):
                    refuse()
                return real(self, *args)
            setattr(loop.IocpProactor, name, held)

    def hook(event, args):
        if event == "socket.connect":
            windows_asyncio()
        if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
            host = args[1][0] if isinstance(args[1], tuple) else None  # a path is a socket of this computer's
        elif event in ("socket.getaddrinfo", "socket.gethostbyname"):
            host = args[0]
        else:
            return
        if not here(host):
            refuse()
    sys.addaudithook(hook)


# The helper's side.
class Program:
    """The program one add-on runs in, and what it may ask of the helper."""

    def __init__(self, addon, folder, module):
        import addons
        self.addons = addons
        self.addon, self.folder, self.module = addon, Path(folder).resolve(), module  # its program runs elsewhere
        self.stops = []  # when it stopped, for RESTARTS within WINDOW
        self.stopping = False
        self.proc = self.link = None
        self.token = __import__("secrets").token_urlsafe(24)  # its key for the broker
        self.started_ms = self.memory_mb = None
        self.reason = None  # why it was stopped, when the watcher did it
        # An add-on that says "sleeps" (#241): its parts stay on the Addon object while its program is stopped, and a
        # call to one of them starts it again. Its setup then hands over the same functions, under the same handles.
        self.sleeps = addon.sleeps
        self.turn = threading.RLock()  # one at a time decides whether it is awake
        self.using, self.used = 0, 0.0  # calls into it now, and when the last one ended
        self.asleep, self.rested = False, None  # rested: the program that was stopped for it, which _watch lets go
        self.setup = 0  # which setup its parts are from: it goes up when they are others
        self.parts, self.waking = [], None  # what setup registered, as it came; and the same while it wakes: [(raw, name, args, kw)]
        addon._program = self

    def start(self):
        """Starts the program and runs the add-on's setup in it. Raises what setup raised, for its card."""
        import subprocess
        began = time.perf_counter()
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
        # One thread for numpy's maths: it reserves memory for each thread when imported (500 MB here, 17 MB with
        # one), and add-ons do no heavy maths in the helper (live effects run in the voice mix).
        env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1")
        env.pop("HOST_KEY", None)  # the host key isn't the add-on's to have (helper.py reads it from here too)
        python = sys.executable
        if sys.platform == "win32" and getattr(sys, "_base_executable", python) != python:
            # A venv's python.exe on Windows is a launcher that starts the real one: a second process for each
            # add-on. The real one, told the venv's, runs as the venv itself, as the launcher has it do.
            python, env["__PYVENV_LAUNCHER__"] = sys._base_executable, python
        self.proc = subprocess.Popen([python, "-u", str(HERE / "addon_host.py")], cwd=str(HERE),
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.link = Link(self.proc.stdout, self.proc.stdin, self.serve, self.addon.name)
        self.link.limits = True
        self.link.owner = self if self.sleeps else None
        self.used = time.monotonic()
        if self.waking is None:
            self.parts, self.setup = [], self.setup + 1
        self.link.stuck = self._stuck
        self.link.words = self.addon.text
        self.link.inbox = queue.Queue()  # setup's calls are answered on this thread, which holds the add-ons' lock
        try:
            libs = self.addons.libraries.folder(self.addon.name)  # its own libraries (#165), found first there
            said = self.link.ask("setup", {"folder": self.folder, "module": self.module, "attrs": self.attrs(),
                                           "libraries": libs},
                                 timeout=SETUP_SECONDS)
        except TimeoutError:
            self.kill()
            raise self.addons.Problem(self.addons.Said("addons.setupSlow", n=SETUP_SECONDS))
        except Gone:
            self.kill()
            raise RuntimeError(self.addons.Said("addons.setupStopped"))
        except Exception:  # what setup raised, for its card
            self.kill()
            raise
        finally:
            if self.link:
                self.link.inbox = None
        self.started_ms = round((time.perf_counter() - began) * 1000)
        self.memory_mb = said.get("memory_mb") if isinstance(said, dict) else None
        threading.Thread(target=self._watch, args=(self.proc, self.link), daemon=True, name=f"addon-{self.addon.name}-watch").start()
        return self

    def attrs(self):
        a = self.addon
        return {"name": a.name, "title": a.title, "version": a.version, "folder": a.folder, "built": a.built,
                "audio_types": list(a.audio_types), "settings_file": a.settings.file, "party_file": a.party.file, "secrets_service": a.secrets.service,
                "methods": sorted(METHODS), "internet": a.permissions is None or "internet" in a.permissions}

    def serve(self, do, data):
        a = self.addon
        if self.sleeps and self.link.local.unasked:
            self._stay("it does something by itself")
        if do == "attr":
            name = data
            if name in ("server", "auth"):
                self.addons.allow(a, "songs")
                if a.server is None:
                    return None
                address = broker.address()
                return address if name == "server" else {"Authorization": f"Bearer {self.token}"}
            if name in ("error", "closed"):
                return getattr(a, name)
            raise AttributeError(name)
        if do == "internet":  # its program was about to reach it without the permission (no_internet)
            return self.addons.allow(a, "internet")
        if do == "call":
            path, args, kw = data["path"], data.get("args", ()), data.get("kw", {})
            head, _, tail = path.partition(".")
            if head.startswith("_") or (head not in METHODS and head not in ALLOWED):
                raise AttributeError(f"opensing has no {head}")
            if head in PARTS and (self.sleeps or self.waking is not None):
                raw = json.dumps(self.link.local.raw)
                if self.link.inbox is None:  # after setup, so its setup alone can't bring it back
                    self._stay(f"it adds a part ({head}) after its setup")
                elif '"$g"' in raw:  # what it holds can't be compared, and is read once
                    self._stay(f"it gives a part ({head}) as a generator")
                if self.waking is not None:  # it has them already: compared once its setup is done (_wake)
                    self.waking.append((raw, head, args, kw))
                    return None
                self.parts.append(raw)
            target = getattr(a, head)
            if tail:
                if tail not in ALLOWED.get(head, ()):
                    raise AttributeError(f"opensing.{head} has no {tail}")
                target = getattr(target, tail)
            return target(*args, **kw)
        raise ValueError(f"Unknown request {do}")

    def _watch(self, proc, link):
        """Stops it when it stops answering; starts it again when it stops, or switches it off."""
        def pings():
            while proc.poll() is None and not link.closed:
                time.sleep(PING_EVERY)
                if self._rest(proc):
                    return
                try:
                    link.ask("ping", None, timeout=PING_WAIT)
                except TimeoutError:
                    warn("The %s add-on's program stopped answering, so it is stopped", self.addon.title)
                    self.reason = "its program stopped answering"
                    self.kill()
                    return
                except (Gone, Failed):
                    return
        self.reason = None
        threading.Thread(target=pings, daemon=True, name=f"addon-{self.addon.name}-ping").start()
        proc.wait()
        link.close()
        try:
            proc.stdin.close()  # what was still to be written to it is lost: said here, not in the log when Python tidies up
        except (OSError, ValueError):
            pass
        with self.turn:  # not while it is being put to sleep (_rest): stopped for that, or by itself, never both
            if self.stopping or self.addon.closed or self.rested is proc:
                return
        reason = self.reason or f"its program stopped (exit code {proc.returncode})"
        now = time.monotonic()
        self.stops = [t for t in self.stops if now - t < WINDOW] + [now]
        self.addons.forget(self.addon)
        if len(self.stops) >= RESTARTS:
            self.addon.error = self.addons.Said("addons.keepsStopping", n=RESTARTS, minutes=WINDOW // 60, why=reason[:100])
            warn("The %s add-on: %s", self.addon.title, self.addon.error)
            return self._gone()
        warn("The %s add-on: %s; starting it again", self.addon.title, reason)
        time.sleep(min(5, len(self.stops)))
        try:
            with self.addons.loading:
                if self.stopping or self.addon.closed:  # reloaded or switched off meanwhile
                    return
                self.addon.error = ""
                self.start()
            if self.addon.server is not None:  # it was told OpenSing is ready: the new program is told too
                self.addons.tell(self.addon, "ready", ())
        except Exception as e:
            self.addons.forget(self.addon)
            self.addon.error = e.args[0] if e.args and isinstance(e.args[0], self.addons.Said) else str(e)[:200] or type(e).__name__
            warn("The %s add-on didn't start again: %s", self.addon.title, e)
            self._gone()

    # Asleep and awake (#241).
    def made_in(self, raw):
        """Which setup a function handed over now is from."""
        if self.sleeps and not (isinstance(raw, dict) and raw.get("path") in PARTS):
            self._stay("it hands over a function outside its setup")
        return self.setup + (self.waking is not None)  # of parts that change, those it adds as it wakes are the next's

    def ask(self, do, data, made, **how):
        """Link.ask for an add-on that sleeps: its program is started first if it was stopped. made: the setup the
        function is from. Once another has added other parts, its handle may be another function's."""
        with self.turn:
            if self.asleep:
                self._wake()
            if made != self.setup:
                raise Gone(f"The parts of the {self.addon.name} add-on have changed")
            self.using += 1
            link = self.link
        try:
            return link.ask(do, data, **how)
        finally:
            self.hold(-1)

    def hold(self, n):
        with self.turn:
            self.using += n
            self.used = time.monotonic()

    def _stay(self, why):
        if not self.sleeps:
            return
        self.sleeps = False
        warn('The %s add-on says "sleeps", but %s, so its program stays running', self.addon.title, why)

    def _rest(self, proc):
        with self.turn:
            if proc is not self.proc or proc.poll() is not None:  # it stopped by itself: _watch starts it again
                return False
            if not self.sleeps or self.using or self.asleep or time.monotonic() - self.used < IDLE:
                return False
            self.asleep, self.rested = True, self.proc
            self.kill()
            return True

    def wake(self):
        """Before OpenSing asks many add-ons something at once, so they start side by side (addons.hello_parts)."""
        with self.turn:
            if self.asleep:
                self._wake()

    def _wake(self):
        if self.stopping:
            raise Gone(f"The {self.addon.name} add-on's program has stopped")
        self.waking = []
        try:
            self.start()
            now = [raw for raw, *_ in self.waking]
            if now != self.parts or any('"$g"' in raw for raw in now):  # its setup says something else now, say after a setting
                # Added to a copy, then put in place together: nobody finds it without its parts meanwhile.
                import copy
                fresh, reset = copy.copy(self.addon), types.SimpleNamespace()
                self.addons.forget(fresh), self.addons.forget(reset)
                for _, head, args, kw in self.waking:
                    getattr(fresh, head)(*args, **kw)
                self.addon.__dict__.update({k: getattr(fresh, k) for k in vars(reset) if k not in ("_told", "_switch", "_now_on")})  # these it said, not its setup
                self.parts, self.setup = now, self.setup + 1
                if self.addons.outbox:
                    self.addons.outbox({"type": "refresh"})
            self.asleep = False
        except Exception as e:  # its files or libraries went, or what it needs did: as when it doesn't start
            self.kill()
            self.stopping = True
            self.addons.forget(self.addon)
            self.addon.error = e.args[0] if e.args and isinstance(e.args[0], self.addons.Said) else str(e)[:200] or type(e).__name__
            warn("The %s add-on didn't start again: %s", self.addon.title, e)
            self._gone()
            raise
        finally:
            self.waking = None
        if self.stopping:  # stopped for good meanwhile
            self.kill()

    def _gone(self):
        """Switched off by itself: the party is told what is left, so its cards, buttons and pages go."""
        if self.addons.outbox:
            self.addons.outbox({"type": "refresh", "sure": True})

    def _stuck(self, why):
        warn("The %s add-on: %s; its program is started again", self.addon.title, why)
        self.reason = why
        self.kill()

    def kill(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()

    def stop(self):
        """For a reload or a switch-off: no restart."""
        self.stopping = True
        broker.tokens.pop(self.token, None)
        self.kill()


# What an add-on's program may call on its opensing object: every public method of addons.Addon, and these of its
# settings and secrets. Filled in by addons.py once Addon is defined.
METHODS = set()
# Those of them that add a part, which stays while the add-on sleeps. The rest do something each time.
PARTS = {"source", "store", "format", "lyrics", "finish", "maker", "step", "sound_card", "driver", "guest_card", "queue_button",
         "now_buttons", "host_button", "song_button", "host_card", "tv_css", "page", "song_effect", "request_fields", "request_gate",
         "colours", "tv_look", "effect", "mix_effect", "listener", "output", "preset", "on", "card"}
ALLOWED = {"settings": ("get", "set", "all"), "party": ("get", "set", "all"), "secrets": ("get", "set", "delete")}


class Broker:
    """opensing.server for add-ons' programs: GET /api/songs and GET /api/files/<id>/<name>, with the helper's key,
    for a program's own key. Anything else is refused."""

    def __init__(self):
        self.tokens = {}
        self.server = None
        self.lock = threading.Lock()

    def address(self):
        with self.lock:
            if self.server is None:
                import http.server
                self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), broker_handler(http.server))
                self.server.daemon_threads = True
                threading.Thread(target=self.server.serve_forever, daemon=True, name="addon-broker").start()
            return f"http://127.0.0.1:{self.server.server_address[1]}"


broker = Broker()


def broker_handler(http_server):
    """The broker's request handler (http.server is imported only in the helper)."""
    class BrokerHandler(http_server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _refuse(self, code, text):
            body = json.dumps({"error": text}).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            import addons
            import requests
            token = self.headers.get("Authorization", "").removeprefix("Bearer ")
            if not token or not any(p.token == token for p in programs()):
                return self._refuse(401, "Not an add-on's key")
            path = self.path.split("?", 1)[0]
            parts = path.strip("/").split("/")
            if not (path == "/api/songs" or (len(parts) == 4 and parts[:2] == ["api", "files"] and ".." not in parts)):
                return self._refuse(403, "Add-ons can read the songs and their files, nothing else")
            server, auth = addons.where
            if server is None:
                return self._refuse(503, "OpenSing isn't ready yet")
            try:
                with requests.get(server.rstrip("/") + self.path, headers=auth, stream=True, timeout=120) as r:
                    self.send_response(r.status_code)
                    for k in ("Content-Type", "Content-Length", "ETag", "Last-Modified"):
                        if k in r.headers:
                            self.send_header(k, r.headers[k])
                    self.end_headers()
                    for chunk in r.iter_content(1 << 16):
                        self.wfile.write(chunk)
            except requests.RequestException as e:
                self._refuse(502, f"OpenSing didn't answer: {type(e).__name__}")
            except OSError:
                pass  # the add-on stopped reading

    return BrokerHandler


def wake(addons_asked, seconds=8):
    """Starts the programs of these add-ons that are asleep, side by side. Returns those not awake in time."""
    asleep = [(a, threading.Thread(target=quietly, args=(p.wake,), daemon=True)) for a in addons_asked
              if (p := getattr(a, "_program", None)) and p.asleep and not p.stopping]
    for _, t in asleep:
        t.start()
    until = time.monotonic() + seconds  # as addons.answered: a slow one doesn't hold the hello up
    for _, t in asleep:
        t.join(max(0, until - time.monotonic()))
    return [a for a, t in asleep if t.is_alive()]


def quietly(function):
    try:
        function()
    except Exception:
        pass  # said in the log and on its card already


def programs():
    import addons
    return [p for a in list(addons.loaded.values()) if (p := getattr(a, "_program", None)) and not p.stopping]


def check(tmp):
    """For addons.py --check: an add-on in its own program works as it would in the helper; one that crashes or stops
    answering is started again, and after RESTARTS stops it is switched off with the reason on its card; the broker
    answers only an add-on's own key, and only the two reads."""
    global PING_EVERY, PING_WAIT, IDLE
    import addons
    import http.server
    import requests
    folder = Path(tmp) / "supervised" / "sup"
    folder.mkdir(parents=True)
    (folder / "addon.json").write_text('{"name": "sup", "api": 1}')
    (folder / "addon.py").write_text(
        "import ctypes, os, sys, time\n"
        "print('a print goes to the log, not into the conversation')\n"
        "def setup(o):\n"
        "    def say(values, progress):\n"
        "        progress('half', 50)\n"
        "        if values.get('how') == 'refuse':\n"
        "            raise o.Problem('Not today')\n"
        "        if values.get('how') == 'crash':\n"
        "            os._exit(3)\n"
        "        if values.get('how') == 'slow':  # long, but giving signs of life: not stuck\n"
        "            for i in range(6):\n"
        "                time.sleep(0.5)\n"
        "                progress(f'step {i}', i)\n"
        "        if values.get('how') == 'stuck':  # its program still answers, but this call does nothing\n"
        "            time.sleep(60)\n"
        "        if values.get('how') == 'hang':  # holds the lock every Python thread needs: its program stops answering\n"
        "            (ctypes.PyDLL('kernel32').Sleep(60000) if sys.platform == 'win32' else ctypes.PyDLL(None).sleep(60))\n"
        "        o.settings.set('said', values['how'])\n"
        "        o.party.set('said', values['how'])\n"
        "        assert o.settings.file.name == 'sup.json' and 'sup' in o.secrets.service, 'settings.file, secrets.service'\n"
        "        assert hasattr(o, 'card') and not hasattr(o, 'a_part_from_the_future')\n"
        "        return f\"{values['how']} {o.settings.get('said')} {o.helper.name} {o.server is None}\"\n"
        "    o.card('Says', actions=[{'name': 'say', 'label': 'Say', 'run': say}])\n"
        "    o.on('singer_joined', lambda s: o.settings.set('joined', s['singer']))\n"
        "    def items():\n"
        "        yield {'title': 'One'}\n"
        "        yield {'title': 'Two'}\n"
        "    o.source(lambda q: list(items()), lambda song, folder, progress: None)\n")
    was = addons.SUPERVISED, PING_EVERY, PING_WAIT, addons.where, dict(QUIET)
    addons.SUPERVISED, PING_EVERY, PING_WAIT, QUIET["card"] = True, 0.2, 2, 2
    said = []
    try:
        with addons.loading_all():
            a = addons.load_folder(folder)
        assert not a.error and a._program.started_ms and a._card, a.error
        assert addons.run_action(a, "say", {"how": "hi"}, lambda *x: said.append(x)) == "hi hi helper True"
        assert said == [("half", 50)] and a.settings.get("said") == a.party.get("said") == "hi", "a progress line and a setting, both ways"
        try:
            addons.run_action(a, "say", {"how": "refuse"})
            raise AssertionError("a Problem crosses as a Problem")
        except addons.Problem as e:
            assert str(e) == "Not today"
        addons.tell(a, "singer_joined", ({"singer": "Ann"},))
        assert a.settings.get("joined") == "Ann", "an event reaches the add-on, which calls back meanwhile"
        assert [s["title"] for s in a._source["search"]("x")] == ["One", "Two"]

        def again(old, what):
            began = time.monotonic()
            while time.monotonic() - began < 20 and (a._program.proc is old or not a._card):
                time.sleep(0.1)
            assert a._program.proc is not old and a._card and not a.error, f"started again after {what}: {a.error}"
        said.clear()
        assert addons.run_action(a, "say", {"how": "slow"}, lambda *x: said.append(x)) == "slow slow helper True" and len(said) == 7
        for what in ("crash", "hang"):  # each stops it; it is started again, with its parts, and works
            old = a._program.proc
            try:
                addons.run_action(a, "say", {"how": what})
                raise AssertionError(f"a {what} is an error for the caller")
            except Gone:
                pass
            again(old, what)
            assert addons.run_action(a, "say", {"how": "back"}) == "back back helper True"
        told, before, addons.outbox = [], addons.outbox, lambda m: told.append(m["type"])
        try:  # a stuck call, the third stop within WINDOW, switches it off, with the reason on its card
            addons.run_action(a, "say", {"how": "stuck"})
            raise AssertionError("a stuck call is an error for the caller")
        except Gone as e:
            assert "gave no sign of life for 2 s" in str(e), e
        began = time.monotonic()
        while time.monotonic() - began < 10 and not a.error:
            time.sleep(0.1)
        assert a.error.startswith("Switched off") and "card gave no sign of life" in a.error and not a._card, a.error
        while time.monotonic() - began < 10 and "refresh" not in told:
            time.sleep(0.1)
        addons.outbox = before
        assert "refresh" in told, "the party is told, so its cards and pages go"

        # Permissions (#166), in its own program: the internet and the songs, asked for or not. 192.0.2.1 leads nowhere.
        (folder / "addon.py").write_text(
            "import socket\n"
            "def setup(o):\n"
            "    def go(values):\n"
            "        if values['how'] == 'songs':\n"
            "            return str(o.server)\n"
            "        if values['how'] == 'asyncio':\n"
            "            import asyncio\n"
            "            async def reach():\n"
            "                await asyncio.wait_for(asyncio.open_connection('192.0.2.1', 9), 0.2)\n"
            "            try:\n"
            "                asyncio.run(reach())\n"
            "            except OSError:\n"  # a TimeoutError is one
            "                return 'tried'\n"
            "        s = socket.socket()\n"
            "        s.settimeout(0.2)\n"
            "        try:\n"
            "            s.connect(('127.0.0.1' if values['how'] == 'here' else '192.0.2.1', 9))\n"
            "        except OSError:\n"
            "            pass\n"
            "        return 'tried'\n"
            "    o.card('Goes', actions=[{'name': 'go', 'label': 'Go', 'run': go}])\n")
        for asked, how, ok in ((None, "away", True), (["internet"], "away", True), ([], "away", False), ([], "here", True),
                               ([], "asyncio", False), (["internet"], "asyncio", True),
                               ([], "songs", False), (["songs"], "songs", True)):
            (folder / "addon.json").write_text(json.dumps({"name": "sup", "api": 1, **({} if asked is None else {"permissions": asked})}))
            addons.loaded.pop("sup")._program.stop()
            with addons.loading_all():
                a = addons.load_folder(folder)
            assert not a.error, a.error
            try:
                addons.run_action(a, "go", {"how": how})
                assert ok, (asked, how)
            except addons.Problem as e:
                assert not ok and "without saying" in str(e) and a.refused == str(e) and addons.report()["sup"]["refused"]["what"]["code"].startswith("addons.perm."), (asked, how, e)

        # A text of its i18n/ folder crosses both ways as its key and values: a label, an answer and a Problem's.
        (folder / "i18n").mkdir()
        (folder / "i18n/en.json").write_text(json.dumps({"go": {"text": "Go"}, "n": "{n, plural, one {# banana} other {# bananas}} for {who}"}))
        (folder / "addon.py").write_text(
            "def setup(o):\n"
            "    def go(values):\n"
            "        said = o.text('n', n=2, who='Ann')\n"
            "        assert said == '2 bananas for Ann', said\n"
            "        if values.get('no'):\n"
            "            raise o.Problem(said)\n"
            "        return said\n"
            "    o.card('Goes', actions=[{'name': 'go', 'label': o.text('go'), 'run': go}], status=lambda: {'text': o.text('n', n=1, who='Bo')})\n")
        addons.loaded.pop("sup")._program.stop()
        with addons.loading_all():
            a = addons.load_folder(folder)
        assert not a.error, a.error
        bananas = {"code": "addon.sup.n", "en": "{n, plural, one {# banana} other {# bananas}} for {who}"}
        assert addons.make.wire(addons.run_action(a, "go", {})) == {**bananas, "n": 2, "who": "Ann"}
        try:
            raise AssertionError(addons.run_action(a, "go", {"no": 1}))
        except addons.Problem as e:
            assert addons.make.wire(addons.cut(e)) == {**bananas, "n": 2, "who": "Ann"}, e
        card = addons.hello_parts()["addons"]["sup"]
        assert card["actions"][0]["label"] == {"code": "addon.sup.go", "en": "Go"} and card["status"]["text"] == {**bananas, "n": 1, "who": "Bo"}, card

        # The broker: only an add-on's key, only the two reads, with the helper's key in its place.
        heard = []

        class Party(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                heard.append((self.path, self.headers.get("Authorization")))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"[]")
        party = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Party)
        threading.Thread(target=party.serve_forever, daemon=True).start()
        addons.where = (f"http://127.0.0.1:{party.server_address[1]}", {"Authorization": "Bearer host-key"})
        addons.loaded.pop("sup")._program.stop()
        with addons.loading_all():
            b = addons.load_folder(folder)  # a fresh one, as at the next start
        mine = {"Authorization": f"Bearer {b._program.token}"}
        at = broker.address()
        assert requests.get(f"{at}/api/songs", timeout=5).status_code == 401
        assert requests.get(f"{at}/api/songs", headers={"Authorization": "Bearer host-key"}, timeout=5).status_code == 401
        assert requests.get(f"{at}/api/queue", headers=mine, timeout=5).status_code == 403
        assert requests.get(f"{at}/api/files/../x/y", headers=mine, timeout=5).status_code in (403, 404)
        assert requests.get(f"{at}/api/songs", headers=mine, timeout=5).json() == []
        assert requests.get(f"{at}/api/files/AAAAAAAAAAA/lead.wav", headers=mine, timeout=5).ok
        assert heard == [("/api/songs", "Bearer host-key"), ("/api/files/AAAAAAAAAAA/lead.wav", "Bearer host-key")], heard
        b._program.stop()
        assert requests.get(f"{at}/api/songs", headers=mine, timeout=5).status_code == 401, "a stopped add-on's key is no key"
        party.shutdown()

        # An add-on that sleeps (#241): its program stops when unused, its parts stay, and a call starts it again.
        (folder / "addon.json").write_text('{"name": "sup", "api": 1, "sleeps": true}')
        (folder / "addon.py").write_text(
            "import threading, time\n"
            "def setup(o):\n"
            "    said = []\n"
            "    def say(values):\n"
            "        said.append(values['how'])\n"
            "        if values['how'] == 'rename':\n"
            "            o.settings.set('title', 'Another')\n"
            "        if values['how'] == 'alone':\n"
            "            threading.Thread(target=lambda: o.settings.set('alone', 'yes')).start()\n"
            "        return str(len(said))\n"
            "    def items():\n"
            "        for n in range(3):\n"
            "            yield {'title': str(n)}\n"
            "    o.card(o.settings.get('title', 'Says'), actions=[{'name': 'say', 'label': 'Say', 'run': say}], status=lambda: {'text': 'awake'})\n"
            "    o.on('singer_joined', lambda s: o.settings.set('joined', s['singer']))\n"
            "    o.source(lambda q: items(), lambda song, folder, progress: None)\n")
        idle, IDLE, PING_EVERY = IDLE, 0.6, 0.1
        try:
            addons.loaded.pop("sup")._program.stop()
            with addons.loading_all():
                c = addons.load_folder(folder)
            p = c._program

            def sleeping():
                began = time.monotonic()
                while time.monotonic() - began < 10 and not (p.asleep and p.proc.poll() is not None):
                    time.sleep(0.05)
                assert p.asleep and p.proc.poll() is not None and c._card and c._handlers and not c.error, (p.asleep, c.error)
            say = lambda how: addons.run_action(c, "say", {"how": how})
            assert say("one") == "1" and say("two") == "2", "awake, it is one program"
            card = c._card
            sleeping()
            assert say("three") == "1" and c._card is card and len(c._handlers["singer_joined"]) == 1, "a new program, the same parts, once"
            sleeping()
            addons.tell(c, "singer_joined", ({"singer": "Bob"},))
            assert c.settings.get("joined") == "Bob", "an event wakes it"
            sleeping()
            got, calls = [], [threading.Thread(target=lambda: got.append(say("x"))) for _ in range(5)]
            [t.start() for t in calls], [t.join() for t in calls]
            assert sorted(got) == ["1", "2", "3", "4", "5"], "five at once wake one program"
            items = c._source["search"]("x")
            assert next(items)["title"] == "0"
            time.sleep(1.2)
            assert [i["title"] for i in items] == ["1", "2"], "a list half read keeps it awake"
            sleeping()
            assert addons.report()["sup"]["status"]["text"] == "awake"
            say("rename")
            sleeping()
            c._told, old, joined = {"kept": 1}, c._card["actions"][0]["run"], c._handlers["singer_joined"][0]
            try:
                old({"how": "y"})
                raise AssertionError("a function of a part that changed isn't called: its handle may be another's")
            except Gone:
                pass
            assert c._told == {"kept": 1}, "what it said stays"
            try:
                joined({"singer": "Eve"})
                raise AssertionError("nor is one of a part that stayed the same")
            except Gone:
                pass
            assert c.settings.get("joined") == "Bob"
            assert say("y") == "1" and c._card["note"] == "Another" and len(c._handlers["singer_joined"]) == 1, "its setup says something else: that counts"
            say("alone")
            time.sleep(1.5)
            assert not p.asleep and p.proc.poll() is None and c.settings.get("alone") == "yes", "one that works by itself stays"
            code = (folder / "addon.py").read_text()

            def fresh(text):
                (folder / "addon.py").write_text(text)
                addons.loaded.pop("sup")._program.stop()
                with addons.loading_all():
                    return addons.load_folder(folder)
            for text, why in (("def setup(o):\n    o.card('x', actions=({'name': n, 'label': n, 'run': lambda v: 'ok'} for n in 'ab'))\n", "a generator"),
                              ("import threading, time\ndef setup(o):\n    t = threading.Thread(target=lambda: o.settings.get('x'))\n    t.start()\n    time.sleep(0.3)\n    o.card('x')\n", "a thread of setup's")):
                c = fresh(text)
                assert not c._program.sleeps and not c.error, why
            # A part a thread of setup's adds works; and a wake in which one speaks first keeps every part.
            c = fresh("import threading\ndef setup(o):\n    t = threading.Thread(target=lambda: o.card('x', actions=[{'name': 'say', 'label': 'Say', 'run': lambda v: 'ok'}]))\n    t.start(), t.join()\n")
            assert say("") == "ok" and not c._program.sleeps
            c = fresh("import threading\ndef setup(o):\n    if o.settings.get('later'):\n        t = threading.Thread(target=lambda: o.settings.get('x'))\n        t.start(), t.join()\n"
                      "    o.on('singer_joined', print)\n    o.card('x', actions=[{'name': 'say', 'label': 'Say', 'run': lambda v: 'ok'}])\n")
            p = c._program
            sleeping()
            c.settings.set("later", True)
            try:
                say("")  # it finds other parts: this call is refused, the next is to the new ones
            except Gone:
                pass
            assert say("") == "ok" and c._handlers and not p.sleeps and not p.asleep
            # One slow to wake: only the hello, which gave it its time already, doesn't wait for it.
            c = fresh("import time\ndef setup(o):\n    time.sleep(0.7)\n    o.on('singer_joined', print)\n    o.card('x', status=lambda: {'text': 'here'})\n")
            p = c._program
            sleeping()
            assert addons.report()["sup"]["status"]["text"] == "here"
            sleeping()
            late = wake([c], 0.1)
            assert late == [c] and addons.report(late)["sup"]["status"]["text"] != "here"
            assert addons.report()["sup"]["status"]["text"] == "here" and wake([c]) == []
            # Its new settings: it alone starts again, in its place, and the others aren't touched (addons.reload_one).
            c = fresh("def setup(o):\n    o.card('x', status=lambda: {'text': word})\n    word = o.settings.get('word', 'none')\n")
            others = {k: v for k, v in addons.loaded.items() if k != "sup"}
            addons.loaded["last"] = last = addons.Addon(folder, {"name": "last"}, built=True)
            order, before = list(addons.loaded), c._program
            c.settings.set("word", "ripe")
            addons.reload_one("sup")
            c, _ = addons.loaded["sup"], addons.loaded.pop("last")
            assert [*addons.loaded, "last"] == order and not last.closed and all(addons.loaded[k] is v for k, v in others.items())
            assert c._program is not before and before.proc.poll() is not None and addons.report()["sup"]["status"]["text"] == "ripe"
            c = fresh(code)
            p = c._program
            old = p.proc
            old.kill(), old.wait()  # it stops by itself as it is about to sleep: started again, once
            with p.turn:
                p.used = 0
                assert not p._rest(old) and not p.asleep, "one that stopped by itself isn't asleep"
            began = time.monotonic()
            while time.monotonic() - began < 10 and (p.proc is old or not c._card):
                time.sleep(0.02)
            assert p.proc is not old and p.proc.poll() is None and p.setup == 2 and not c.error, "its watcher started it again"
            assert say("w") == "1"
            p.kill()
            time.sleep(0.4)
            p.stop()  # switched off while it waits to start it again
            stopped = p.proc
            time.sleep(2.5)
            assert p.proc is stopped and stopped.poll() is not None, "it stays off"
            c = fresh(code)
            p = c._program
            sleeping()
            (folder / "addon.py").write_text("def setup(o):\n    raise o.Problem('No more')\n")
            try:
                say("z")
                raise AssertionError("one that can't start says so")
            except addons.Problem:
                pass
            assert c.error == "No more" and not c._card
        finally:
            IDLE = idle
    finally:
        addons.SUPERVISED, PING_EVERY, PING_WAIT, addons.where, quiet = was
        QUIET.clear(), QUIET.update(quiet)
        for x in list(addons.loaded.values()):
            if getattr(x, "_program", None):
                x._program.stop()
        addons.loaded.clear()
