"""Connects this PC to the party: makes one song at a time, here or on Modal, and searches YouTube if the add-on is installed.

Save the Modal key (once):  python helper.py --modal-key   (the app's Settings does this with --stdin)
Remove it:                  python helper.py --modal-key-remove"""
import asyncio
import importlib.util
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time

import requests
import websockets

import addons
import library
import make

# Songs come from the host's own files. An add-on (addons.py) may bring another place to search.
NO_SEARCH = "There's nowhere else to search. Add songs from audio files instead"

# Modal (requirements-modal.txt) makes songs on its graphics cards. Its key is kept encrypted by the operating system
# (Windows Credential Manager, the Mac's Keychain) and only ever used here, never sent to the server or the pages.
KEYRING = "OpenSing Modal"
TOKEN = ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET")


def modal_key():
    if not (importlib.util.find_spec("modal") and importlib.util.find_spec("keyring")):
        return False
    import keyring
    token = {name: keyring.get_password(KEYRING, name) for name in TOKEN}
    if not all(token.values()):
        for name in TOKEN:  # removed since the helper started
            os.environ.pop(name, None)
        return False
    os.environ.update(token)
    return True


def save_modal_key():
    import getpass
    import keyring
    if "--modal-key-remove" in sys.argv:
        for name in TOKEN:
            try:
                keyring.delete_password(KEYRING, name)
            except keyring.errors.PasswordDeleteError:
                pass
        MODAL_DEPLOYED.unlink(missing_ok=True)
        return print("Removed the Modal key.")
    for name in TOKEN:
        # --stdin: the app sends both lines, so the key is never on a command line or typed in a terminal.
        value = sys.stdin.readline() if "--stdin" in sys.argv else getpass.getpass(f"{name} (from modal.com, Settings > API tokens): ")
        if not value.strip():
            return f"{name} is empty"
        keyring.set_password(KEYRING, name, value.strip())
    modal_key()
    # The app shows these lines as a progress bar (preload.cjs onModalSetup); the last line is the answer.
    error = deploy_modal(lambda u: print(json.dumps(u), flush=True))
    if error:
        return error
    print("Modal is ready.")


MODAL_DEPLOYED = make.TMP / "modal-deployed"


def modal_version():
    """Changes whenever an update changes what runs on Modal."""
    import hashlib
    h = hashlib.sha256()
    for name in ("modal_make.py", "make.py", "firstrun.py", "requirements.txt"):
        h.update((make.HERE / name).read_bytes())
    return h.hexdigest()[:16]


def deploy_modal(report):
    """Puts the song maker on the host's Modal account and gets its models ready there. report gets each update as
    {"text", "done", "total"}. Returns a message if it failed."""
    target = make.HERE / "modal_make.py"
    for args, text in ((["deploy", target], "Putting the song maker on your Modal account. The first time takes a few minutes"),
                       (["run", f"{target}::prepare"], "Getting the models ready on Modal")):
        report({"text": text})
        # UTF-8: on Windows, Modal's tool stops when it prints a tick into a pipe that isn't.
        p = subprocess.Popen([sys.executable, "-m", "modal", *map(str, args)], cwd=make.HERE.parent, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                             env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        tail = []
        for line in p.stdout:
            tail = (tail + [line.rstrip()])[-10:]
            if line.startswith('{"stage"'):  # firstrun's progress, from Modal
                u = json.loads(line)
                report({"text": u["text"].replace("Downloading", "Downloading on Modal:", 1), "done": u.get("done"), "total": u.get("total")})
        if p.wait():
            logging.warning("modal %s failed:\n%s", args[0], "\n".join(tail))
            return f"Modal {args[0]} failed. Check the key and try again"
    MODAL_DEPLOYED.parent.mkdir(parents=True, exist_ok=True)
    MODAL_DEPLOYED.write_text(modal_version())


def graphics_card():
    import torch
    if torch.cuda.is_available():
        return torch.cuda.get_device_name(0)
    if torch.backends.mps.is_available():  # a Mac with Apple silicon: its chip's own GPU
        chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
        return f"{chip or 'Apple'} GPU"
    return "No NVIDIA graphics card"

SERVER = os.environ.get("OPENSING_URL", "http://127.0.0.1:8787").rstrip("/")
PARTS = ("backing.m4a", "lead.m4a", "lyrics.json")
OPTIONAL = ("bvox.m4a",)  # backing vocals: songs made before they had their own track, and some duets, don't have one


def host_key():
    key = os.environ.get("HOST_KEY")
    if not key:
        for line in (make.DATA.parent / ".dev.vars").read_text(encoding="utf-8").splitlines():
            if line.startswith("HOST_KEY="):
                key = line.split("=", 1)[1].strip()
    if not key:
        raise SystemExit("HOST_KEY is missing from .dev.vars")
    return key


KEY = None if any(a.startswith("--modal-key") for a in sys.argv) else host_key()
AUTH = {"Authorization": f"Bearer {KEY}"}


def put(song, name, path):
    with open(path, "rb") as f:
        r = requests.put(f"{SERVER}/api/files/{song}/{name}", data=f, timeout=120, headers=AUTH)
    r.raise_for_status()


def get(song, name, path):
    with requests.get(f"{SERVER}/api/files/{song}/{name}", stream=True, timeout=120, headers=AUTH) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            for block in r.iter_content(1 << 20):
                f.write(block)
    return path


_saved = {"at": 0.0, "ids": set()}


def saved_songs():
    """The ids of the songs on this computer, asked for at most every 20 seconds."""
    if time.time() - _saved["at"] > 20:
        r = requests.get(f"{SERVER}/api/songs", headers=AUTH, timeout=30)
        r.raise_for_status()
        _saved.update(at=time.time(), ids={s["id"] for s in r.json()})
    return _saved["ids"]


def run_job(job, progress):
    """Runs in a thread. Returns the message to send when it finishes."""
    song = job["id"]
    folder = make.WORK / song
    try:
        if not make.VIDEO_ID.fullmatch(song):
            raise make.SongError("That isn't a valid song ID")
        shutil.rmtree(folder, ignore_errors=True)  # leftovers from an earlier try
        folder.mkdir(parents=True)
        local = library.path_of(job.get("folder"), song)
        ready = addons.fetch(song, folder, progress)  # an add-on may keep it made already
        kind = local and library.FORMATS.get(local.suffix.lower())
        if not ready and kind:  # a kind of file an add-on reads: it hands over a finished song
            ready = kind["read"](local, folder, progress)
            if addons.faults_in_song(ready, folder):
                logging.warning("%s files: %s", kind["name"], "; ".join(addons.faults_in_song(ready, folder)))
                raise make.SongError(f"That {kind['name']} file couldn't be read")
        if ready:
            for name in ready.pop("files"):
                put(song, name, folder / name)
            return {"type": "done", "id": song, **ready}
        progress("Getting the audio")
        if local:  # a song from the music folder: made from the file itself, which is only read
            original, info = local, None
        elif job.get("upload"):
            original, info = get(song, "upload", folder / "upload.bin"), None
        elif addons.sources():
            original, info = addons.sources()[0]["get"](song, folder)
        else:
            raise make.SongError(NO_SEARCH)
        names = {"title": job.get("title", ""), "artist": job.get("artist", "")}
        disc = library.pair(local, folder) if local else None
        if local and local.suffix.lower() in library.VIDEO:
            done = karaoke_video(folder, progress, original, **names)
            put(song, "video.mp4", folder / "video.mp4")
        elif disc:
            done = karaoke_disc(folder, progress, *disc, **names)
            put(song, "graphics.cdg", disc[1])
        elif job.get("where") == "modal":
            done = on_modal(folder, progress, original, info, **names)
        elif job.get("where") in addons.makers():  # somewhere an add-on makes songs
            maker = addons.makers()[job["where"]]
            done = {"original": str(original), **maker["make"](folder, progress, original, info, **names)}
            if not all((folder / name).is_file() for name in PARTS):
                raise make.SongError(f"{maker['label']} didn't hand back a whole song")
        else:
            done = make.make(folder, progress, original, info, **names)
        # Add-ons' last steps, on the finished files, before they are saved.
        addons.finish(folder, {"id": song, "file": str(local) if local else None, **{k: done.get(k) for k in ("title", "artist", "duration", "lyrics")}})
        for name in PARTS:
            put(song, name, folder / name)
        for name in OPTIONAL:
            if (folder / name).exists():
                put(song, name, folder / name)
            else:  # a song made again may have had one before
                requests.delete(f"{SERVER}/api/files/{song}/{name}", timeout=60, headers=AUTH).raise_for_status()
        put(song, "original", done.pop("original"))
        return {"type": "done", "id": song, **done}
    except make.SongError as e:
        return {"type": "failed", "id": song, "error": str(e)}
    except Exception as e:  # one bad song must not stop the helper
        logging.exception("Making %s failed", song)
        text = "Modal couldn't make it. The helper window has the details" if job.get("where") == "modal" \
            else "The graphics card ran out of memory. Close other apps and try again" if "out of memory" in str(e).lower() \
            else "Something went wrong. The helper window has the details"
        make.free_gpu()
        return {"type": "failed", "id": song, "error": text}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def karaoke_video(folder, progress, original, title, artist):
    """A karaoke video the host already has: the words are in its picture. Its sound is saved as the backing track
    and its picture, without sound, for the TV to show in time with it."""
    progress("Saving the song")
    tags = library.read_tags(original)
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(original)],
                           capture_output=True, text=True, encoding="utf-8").stdout.strip()
    if not tags or not tags["duration"] or not probe:
        raise make.SongError("That video couldn't be read")
    # ponytail: only H.264 is taken, as it is. Convert other kinds here if hosts turn up with them (the Windows
    # FFmpeg we ship can't write H.264, so it would mean VP9, which is slow).
    if probe != "h264":
        raise make.SongError(f"That video is {probe.upper()}, which the TV page can't show. Convert it to MP4 (H.264) first")
    make.ffmpeg("-i", original, "-an", "-c:v", "copy", "-movflags", "+faststart", folder / "video.mp4")
    make.ffmpeg("-i", original, "-vn", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", folder / "backing.m4a")
    make.ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", tags["duration"], "-c:a", "aac", "-b:a", "32k", folder / "lead.m4a")  # see karaoke_disc
    (folder / "lyrics.json").write_text(json.dumps({"lines": [], "video": True}), encoding="utf-8")
    return {"title": title or tags["title"], "artist": artist or tags["artist"], "duration": tags["duration"], "lyrics": "video",
            "original": str(folder / "backing.m4a"), "stats": {"kind": "video", "seconds": {}}}


def karaoke_disc(folder, progress, original, disc, title, artist):
    """A karaoke song the host already has (MP3+G): music without the singer, and a .cdg file of lyric pictures.
    Nothing is separated or timed. The music is saved as the backing track, and the TV draws the pictures."""
    progress("Saving the song")
    tags = library.read_tags(original)
    if tags and original.stem == "disc":  # unpacked from a zip: the zip had the names
        tags.update(title="", artist="")
    if not tags or not tags["duration"]:
        raise make.SongError("That audio file couldn't be read")
    make.ffmpeg("-i", original, "-vn", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", folder / "backing.m4a")
    # ponytail: the player wants a lead track for every song, so this one gets a silent one. Make the lead optional
    # in player.js if more kinds of song arrive without a singer.
    make.ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", tags["duration"], "-c:a", "aac", "-b:a", "32k", folder / "lead.m4a")
    (folder / "lyrics.json").write_text(json.dumps({"lines": [], "graphics": True}), encoding="utf-8")
    return {"title": title or tags["title"], "artist": artist or tags["artist"], "duration": tags["duration"], "lyrics": "cdg",
            "original": str(original), "stats": {"kind": "cdg", "seconds": {}}}


def modal_up_to_date(progress):
    """After an OpenSing update that changed what runs on Modal, puts the new version there before the next song."""
    if MODAL_DEPLOYED.exists() and MODAL_DEPLOYED.read_text() == modal_version():
        return
    progress("Updating the song maker on Modal. This happens once after an update")
    error = deploy_modal(lambda u: None)
    if error:
        raise make.SongError(error)


def on_modal(folder, progress, original, info, title, artist):
    """Makes the song on Modal (modal_make.py) and saves what comes back in folder, as make.make would."""
    import modal
    modal_up_to_date(progress)
    progress("Sending to Modal")
    make_song = modal.Function.from_name("opensing-make", "make_song")
    for m in make_song.remote_gen(original.read_bytes(), original.suffix, info, title, artist):
        if m[0] == "progress":
            progress(m[1])
        elif m[0] == "done":
            for name, data in m[2].items():
                if name in PARTS + OPTIONAL:
                    (folder / name).write_bytes(data)
            return {**m[1], "original": str(original)}
        elif m[0] == "failed":
            raise make.SongError(m[1])
        else:
            raise RuntimeError(f"On Modal: {m[1]}")
    raise RuntimeError("Modal stopped without an answer")


def recheck(song):
    """Runs in a thread. Times a saved song again if it was last checked with older timing rules.

    Returns the message to send if its timing is better now, or None. Songs with singer colours are left alone,
    because new lines would lose them."""
    folder = make.WORK / f"recheck-{song['id']}"
    try:
        details = next((x["details"] for x in addons.sources() if x["details"]), None)
        if not make.VIDEO_ID.fullmatch(song["id"]) or not details:  # rechecking needs the song's details from its source
            return None
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        saved = get(song["id"], "lyrics.json", folder / "lyrics.json")
        old = json.loads(saved.read_text(encoding="utf-8"))
        if old.get("timing", 1) >= make.TIMING or any("who" in line for line in old["lines"]):
            return None
        for name in ("lead.m4a", "backing.m4a"):
            get(song["id"], name, folder / name)
        try:
            get(song["id"], "bvox.m4a", folder / "bvox.m4a")
        except requests.HTTPError as e:
            if e.response.status_code != 404:
                raise
            (folder / "bvox.m4a").unlink(missing_ok=True)
        better = make.recheck(folder, song["duration"], details(song["id"]))
        if better:
            backups = make.WORK / "timing-backups"
            backups.mkdir(exist_ok=True)
            shutil.copyfile(saved, backups / f"{song['id']}-{time.time_ns()}.json")
        # Even if nothing is better, remember that it's been checked.
        new = {**old, "timing": make.TIMING, **({"lines": better[0]} if better else {})}
        saved.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
        put(song["id"], "lyrics.json", saved)
        print(f"Rechecked {song['title']}: {'better timing saved' if better else 'no better timing found'}", flush=True)
        if better:
            return {"type": "done", **{k: song[k] for k in ("id", "title", "artist", "duration")},
                    "lyrics": better[1], "stats": {**better[2], "rechecked": True}}
    except Exception as e:  # it's tried again the next time the helper starts
        logging.warning("Couldn't recheck %s: %s", song["id"], e)
        make.free_gpu()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class Helper:
    def __init__(self):
        self.card = asyncio.Lock()  # one song at a time on the graphics card. Whoever asks first goes first
        self.rechecking = False
        self.ws = None
        self.busy = None
        self.step = None
        self.unsent = None  # a result that finished while we were offline
        self.tasks = set()

    async def send(self, msg):
        try:
            await self.ws.send(json.dumps(msg))
            return True
        except (AttributeError, websockets.ConnectionClosed):
            return False

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def search(self, m):
        try:
            if not addons.sources():
                raise make.SongError(NO_SEARCH)
            found = await asyncio.to_thread(addons.sources()[0]["search"], str(m["q"]))
            items, error = (found["items"], found.get("note", "")) if isinstance(found, dict) else (found, "")
            error = error if items else "Nothing found. Try adding the artist's name."
        except make.SongError as e:
            items, error = [], f"{e}."
        except Exception as e:
            logging.warning("Search failed: %s", e)
            items, error = [], "That search isn't working right now. Try again soon."
        await self.send({"type": "results", "rid": m["rid"], "items": items, "error": error})

    async def guest(self, m):
        who = {"name": str(m.get("name") or ""), "id": str(m.get("id") or "")}
        if m.get("now"):  # a choice on the song being sung
            ok, text = await asyncio.to_thread(addons.now_run, str(m.get("addon")), m.get("entry") or {}, who, str(m.get("choice")))
        elif m.get("host"):  # the host's own press: a button on a song, or on an add-on's card on the Live tab
            ok, text = await asyncio.to_thread(addons.host_run, str(m.get("addon")), str(m.get("action")), m.get("values") or {}, m.get("entry"))
        elif m.get("entry"):  # a button on a song in the queue
            ok, text = await asyncio.to_thread(addons.queue_run, str(m.get("addon")), m["entry"], who)
        else:  # a button on an add-on's card
            ok, text = await asyncio.to_thread(addons.guest_run, str(m.get("addon")), str(m.get("action")), m.get("values") or {}, who)
        await self.send({"type": "guestDone", "rid": m["rid"], "addon": m.get("addon"), "ok": ok, "text": text, "toast": bool(m.get("entry") or m.get("host") or m.get("now"))})

    async def files(self, m):
        """Admin's Add song, as the host types: songs in the music folder, found by their tags."""
        try:
            items = await asyncio.to_thread(library.search, str(m["folder"]), str(m["q"]))
            # Then what add-ons' stores have, without the songs this computer has already.
            more = await asyncio.to_thread(addons.find, str(m["q"]))
            if more:
                have = await asyncio.to_thread(saved_songs)
                items = (items + [x for x in more if x.get("id") not in have])[:20]
        except Exception as e:  # a folder that's gone or can't be read
            logging.warning("Couldn't search the music folder: %s", e)
            items = None
        await self.send({"type": "files", "rid": m["rid"], "q": m["q"], "items": items})

    async def job(self, m):
        loop = asyncio.get_running_loop()
        started = time.perf_counter()
        print(f"Making {m.get('title')}", flush=True)

        def progress(step):
            self.step = step
            asyncio.run_coroutine_threadsafe(self.send({"type": "progress", "id": m["id"], "step": step}), loop)

        async with self.card:
            result = await asyncio.to_thread(run_job, m, progress)
        print(f"  {result['type']} after {time.perf_counter() - started:.0f} s {result.get('error', '')}", flush=True)
        # Stay "busy" until the result is sent, so a reconnect doesn't make the server start this song again.
        self.unsent = result
        if await self.send(result) and self.unsent is result:
            self.unsent = self.busy = None
        if result["type"] == "done":  # its files are with the server by now, so add-ons can read them
            song = {k: result.get(k) for k in ("id", "title", "artist", "duration", "lyrics")}
            self.spawn(asyncio.to_thread(addons.emit, "song_made", song))

    async def recheck(self):
        """Once each time the helper starts. A new song waits for one recheck at most, because they take turns."""
        try:
            r = await asyncio.to_thread(requests.get, f"{SERVER}/api/songs", headers=AUTH, timeout=30)
            r.raise_for_status()
            songs = [s for s in r.json() if s["lyrics"] == "check"]
        except (requests.RequestException, ValueError) as e:
            return logging.warning("Couldn't get the songs to recheck: %s", e)
        for song in songs:
            async with self.card:
                result = await asyncio.to_thread(recheck, song)
            while result and not await self.send(result):
                await asyncio.sleep(5)

    async def refresh(self):
        """An add-on's files changed (someone is building one): load the add-ons again, as they are now, and say
        hello again so admin shows the news. Nothing restarts, and a song being made carries on."""
        await asyncio.to_thread(addons.reload)
        make.OWN_LYRICS, library.FORMATS = addons.lyrics, addons.formats()
        addons.ready(SERVER, AUTH)
        print(f"Add-ons loaded again: {', '.join(addons.loaded) or 'none'}", flush=True)
        if self.ws:
            await self.ws.close()

    def watch(self, loop):
        seen = addons.signature()
        while True:
            time.sleep(1)
            now = addons.signature()
            if now != seen:
                seen = now
                asyncio.run_coroutine_threadsafe(self.refresh(), loop)

    async def run(self):
        global MODAL
        loop = asyncio.get_running_loop()
        threading.Thread(target=self.watch, args=(loop,), daemon=True).start()
        self.refreshed = 0

        def outbox(message):  # what add-ons send the party: labels, words to show, a way in
            if message.get("type") != "refresh":
                return asyncio.run_coroutine_threadsafe(self.send(message), loop)
            # opensing.refresh(): say hello again, so every card's status and every maker's readiness is asked afresh
            if time.time() - self.refreshed > 3 and self.ws:
                self.refreshed = time.time()
                asyncio.run_coroutine_threadsafe(self.ws.close(), loop)
        addons.outbox = outbox
        url = SERVER.replace("http", "ws", 1) + "/api/party"
        wait = 1
        while True:
            try:
                async with websockets.connect(url, max_size=64_000) as ws:
                    await ws.send(json.dumps({"type": "hello", "role": "helper", "key": KEY, "busy": self.busy,
                                              "gpu": GPU, "modal": MODAL, "search": "on" if addons.sources() else "", "stores": addons.stores(),
                                              "makers": await asyncio.to_thread(addons.maker_list), "now": addons.now_buttons(),
                                              "guest": addons.guest_cards(), "queue": addons.queue_buttons(),
                                              "hostButtons": addons.host_buttons(), "host": addons.host_cards(),
                                              "request": addons.request_fields(), "colours": addons.colours(),
                                              "addons": await asyncio.to_thread(addons.report)}))
                    self.ws = ws
                    wait = 1
                    await ws.send(json.dumps({"type": "looks", "looks": addons.looks()}))  # what the TV's looks are made of
                    print("Connected to the party", flush=True)
                    if not self.rechecking:
                        self.rechecking = True
                        self.spawn(self.recheck())
                    if self.unsent and await self.send(self.unsent):
                        self.unsent = self.busy = None
                    elif self.busy and self.step:
                        await self.send({"type": "progress", "id": self.busy, "step": self.step})
                    async for raw in ws:
                        m = json.loads(raw)
                        if m["type"] == "search":
                            self.spawn(self.search(m))
                        elif m["type"] == "files":
                            self.spawn(self.files(m))
                        elif m["type"] == "event" and m.get("name") in ("song_started", "song_ended"):  # from the party
                            self.spawn(asyncio.to_thread(addons.emit, m["name"], m.get("data") or {}))
                        elif m["type"] == "event" and m.get("name") == "party_started":
                            self.spawn(asyncio.to_thread(addons.emit, "party_started"))
                        elif m["type"] == "requested":  # a guest asked for a song: add-ons that listen are told
                            self.spawn(asyncio.to_thread(addons.requested, m.get("request") or {}))
                        elif m["type"] == "guest":  # a guest pressed a button on an add-on's card
                            self.spawn(self.guest(m))
                        elif m["type"] == "job" and (not self.busy or self.unsent):
                            # A job that arrives while a result is being sent means the server has that result.
                            self.unsent, self.step, self.busy = None, None, m["id"]
                            self.spawn(self.job(m))
                        elif m["type"] == "reload":  # the app changed an add-on or saved the Modal key
                            if not self.busy:
                                # A fresh helper (start.mjs starts it again) loads the add-ons as they are now, and
                                # what pip just installed for them.
                                raise SystemExit(0)
                            # ponytail: while a song is being made, it only loads new add-ons; a changed or removed one
                            # waits for OpenSing to start again.
                            MODAL = modal_key()
                            addons.load()
                            library.FORMATS = addons.formats()
                            await ws.close()  # says hello again with the news
                        elif m["type"] == "denied":
                            raise SystemExit("The server refused the host key. Check .dev.vars")
                    code = ws.close_code
            except (OSError, websockets.WebSocketException) as e:
                code = None
                logging.warning("Not connected: %s", e)
            self.ws = None
            if code == 4000:
                raise SystemExit("Another helper has taken over, so this one has stopped")
            await asyncio.sleep(wait)
            wait = min(wait * 2, 15)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--modal-key" in sys.argv or "--modal-key-remove" in sys.argv:
        raise SystemExit(save_modal_key())
    GPU, MODAL = graphics_card(), modal_key()
    # The voice mix is its own program, so making a song can't make a voice stutter. It stops when its pipe closes.
    VOICE = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice.py")],
                             stdin=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    print(f"Graphics card: {GPU}. Modal: {'ready' if MODAL else 'not set up'}.", flush=True)
    logging.basicConfig(level=logging.WARNING)
    addons.load()  # optional extras (addons.py); OpenSing ships none
    make.OWN_LYRICS, library.FORMATS = addons.lyrics, addons.formats()
    addons.ready(SERVER, AUTH)
    print(f"Add-ons: {', '.join(addons.loaded) or 'none'}", flush=True)
    try:
        asyncio.run(Helper().run())
    except KeyboardInterrupt:
        pass
