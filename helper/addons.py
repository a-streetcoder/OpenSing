"""Add-ons: folders of code that give OpenSing more to do. It ships none, and works without any.
docs/addons.md is the guide for building one; this file is what loads and runs them.

An add-on is a folder with two files:

    addon.json   {"name": "hello", "title": "Hello", "description": "...", "version": "1.0.0", "api": 1}
    addon.py     def setup(opensing): ...

A pack is an add-on with only addon.json: "pack": true, and data instead of code (presets, song lists, sound cards), so nothing of
it runs. "opensing": "0.2.6" in addon.json says the oldest OpenSing it works with; an older one says so on its card.

The app installs add-ons into the data folder (helper/addons/<name>) and keeps helper/addons.json, which says which
are switched off and which folders are loaded straight from disk while someone builds one. The helper loads each
add-on as it starts and calls its setup(opensing) once. There the add-on says what it offers:

    opensing.source(search, get, details=None)   somewhere songs come from
    opensing.store(find, fetch, browse=None)     somewhere finished songs are kept, and browsed a page at a time
    opensing.format(extensions, read, name)      a kind of file in the music folder that OpenSing can then play
    opensing.lyrics(find)                        somewhere a song's words come from, when one is made
    opensing.finish(function)                    a last step when a song is made, before it is saved
    opensing.maker(name, label, make)            somewhere else songs are made: another machine, or a service
    opensing.sound_card(match, inputs, outputs)  how a sound card is laid out: which inputs are microphones
    opensing.driver(name, open, inputs, outputs) a sound device the add-on opens itself, for the voice mix
    opensing.tv_look(css, logo)                  how the TV page looks: everything but the join code
    opensing.guest_card(title, note, fields, actions)  something more for guests to do, on their phones
    opensing.request_fields(fields, fill)        more to fill in when someone asks for a song: a note, a dedication
    opensing.request_gate(decide)                a party rule: each request let in, sent to the host, or turned down
    opensing.colours(colours)                    more colours for singers to choose from
    opensing.queue_button(label, run)            a button on each song in the queue, on the guests' phones
    opensing.label(qid, text)                    a few words on a song in the queue, for the host and the guests
    opensing.move_queue(qid, to, ask)            moves a song waiting in the queue, or asks the host to (move_answered)
    opensing.swap_queue(qid_a, qid_b, ask)       swaps two songs waiting in the queue, or asks the host to
    opensing.host_button(label, run)             a button for the host on each song in the queue, in admin
    opensing.song_button(label, run, guests)     a button on each saved song and each song played, in admin; guests too if asked
    opensing.update_song(id, title, artist)      changes a saved song's title and artist
    opensing.host_card(title, note, fields, actions)  a card for the host on the Live tab, also on their phone
    opensing.page(where, html, title, run, height)  a page of its own, in a sealed frame: on the TV, the phones, or for the host
    opensing.page_send(data)                     something for its own pages: scores, a new round
    opensing.show(where, text)                   words for everybody: "guests", "tv", or "host"
    opensing.burst(text, by)                     something that floats up the TV and fades: a reaction
    opensing.break_music(file, loop)             music on the TV between songs, from a file it brings; None stops it
    opensing.song_effect(label, render, choices)  a choice for the host on each song in the queue: an effect on its audio
    opensing.join_address(url), opensing.door    another way in for guests than this Wi-Fi, which the add-on brings
    opensing.effect(name, label, create, tip)    an effect on the microphones, with a slider of its own
    opensing.mix_effect(name, label, create, tip)  an effect on all the voices together: a limiter, a reverb for everyone
    opensing.listener(name, create, label, tip)  listens to the microphones while a song plays: a pitch score
    opensing.output(name, open, label, tip)      somewhere else the party's sound plays: another room's speakers
    opensing.preset(name, amounts)               a ready-made mix of effects
    opensing.on(event, function)                 ready, song_made, song_requested, song_started, song_ended, singer_joined, queue_changed,
                                                 break_started, break_ended, move_answered
    opensing.now_buttons(labels, run, title)     a few choices on the song being sung, on the guests' phones: a rating
    opensing.step(name, function)                does a step of making a song instead of OpenSing: "credits", "separate", "tracks"
    opensing.helper                              the folder of OpenSing's own helper, for a maker that runs its code elsewhere
    opensing.card(note, fields, actions, status) its card in the Add-ons tab, drawn by the app

One add-on may offer any number of these: they are parts to build with, not kinds of add-on.
    opensing.settings, opensing.secrets          its own saved values, and the computer's keychain
    opensing.party                               saved values that go when a new party begins
    opensing.server, opensing.auth               OpenSing on this computer, once "ready"
    opensing.Problem("words for the host")       raise it when something goes wrong
    opensing.log("for the helper's log")         and, while it is being built, its card

An add-on that fails is switched off for this run, with the reason on its card, and the party carries on.

    python addons.py --check                     tests this file with the example add-on
    python addons.py new <folder> <parts...>     starts an add-on: a working one with the parts you name
    python addons.py try <folder> [...]          tries an add-on from its folder, without the app (docs/addons.md);
                                                 several steps in one go with --then between them
    python addons.py run <name> <action>         what the app runs for a card's button (the card's values on stdin)
"""
import contextlib
import copy
import functools
import hashlib
import hmac
import importlib.util
import inspect
import json
import logging
import os
import re
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path

import library
import libraries
import make
from make import Said, in_english

API = 1  # goes up when an add-on written for this file would no longer work
VERSION = json.loads((Path(__file__).resolve().parent.parent / "package.json").read_text(encoding="utf-8"))["version"]
if (Path(__file__).resolve().parent.parent / ".git").exists():  # a development copy is the next version, so an add-on
    VERSION = ".".join(VERSION.split(".")[:2] + [str(int(VERSION.split(".")[2]) + 1)])  # made for it loads (app too)
ROOT = make.DATA / "addons"
STATE = make.DATA / "addons.json"
NAME = __import__("re").compile(r"[a-z0-9][a-z0-9-]{0,39}")
Problem = make.SongError  # its text is shown to the host or the guest as it is
loaded = {}
loading = threading.RLock()  # held while the add-ons load, so an event sent then waits and reaches them all
busy, held = 0, []  # how deep the loading thread is in load(), and the events add-ons sent from it meanwhile
where = (None, None)  # opensing.server and opensing.auth, once ready(): each add-on loaded after has them at once
SUPERVISED = False  # the helper sets this: each code add-on runs in a program of its own (supervisor.py, #164)
outbox = None  # the helper sets this: a function that sends the party a message, for opensing.label
between = None  # the id of the break between songs that is on, as the party last said (break_started, break_ended): for
                # break_music, which names it so the party can tell music that comes after that break has ended
MUSIC = {".mp3": "mp3", ".m4a": "m4a", ".ogg": "ogg", ".wav": "wav", ".flac": "flac"}  # what break_music plays
MUSIC_MOST = 50 * 1024 * 1024  # bytes, as the server takes them (src/index.js MAX_MUSIC)
deciding = threading.Lock()  # held while calls under way (Addon._deciding, _filling) are looked at or changed
FILL_SECONDS = 2.5  # how long what fills in the request fields has: the guest may be typing meanwhile
GATE_SECONDS = 2.5  # how long the request gates have, all together: the party waits 3 (src/index.js GATE_MS), then
                    # sends the request to the host itself
kept = {}  # for each add-on being built, by name: its recent log lines and how long each part last took. Kept when it
           # is loaded again, so its card still shows what happened before the change


def cut(text, n=None):
    """An add-on's words for people, n characters at most. A text of its i18n/ folder stays whole, as its key: the party
    and the pages cut it. An error's words are what it was given."""
    if isinstance(text, Exception):
        text = text.args[0] if text.args and isinstance(text.args[0], make.Theirs) else str(text)
    return text if isinstance(text, make.Theirs) else str(text).replace(make.FAR, "")[:n]  # FAR: only OpenSing says those


def tidy(text, n):
    """cut, on one line, as the party cleans them (src/index.js clean)."""
    return text if isinstance(text, make.Theirs) else " ".join(str(text).split())[:n].rstrip()


def fields_of(fields, keys=("name", "label", "placeholder", "kind", "options")):
    """Only what a page needs to draw each field or button, with words that are words: a text of the i18n/ folder, or
    plain, never a dict that would pass for one of OpenSing's own sentences. An option that is such a text keeps its
    English as its value."""
    def option(o):
        if isinstance(o, make.Theirs):
            return {"value": tidy(str(o), 60), "label": o}
        return {**o, "label": cut(o["label"])} if isinstance(o, dict) and "label" in o else o
    shape = {"options": lambda v: [option(o) for o in v] if isinstance(v, (list, tuple)) else v, "label": cut, "placeholder": cut}
    return [{k: shape.get(k, lambda v: v)(f[k]) for k in keys if k in f} for f in fields]


def status_of(said):
    """What a card's status() says, its words as fields_of has them. Its values are the add-on's own data, as they are."""
    said = {**said} if isinstance(said, dict) else {"text": said}
    if "text" in said:
        said["text"] = cut(said["text"] or "")
    if isinstance(said.get("labels"), dict):
        said["labels"] = {k: cut(v) for k, v in said["labels"].items()}
    if isinstance(said.get("attention"), dict) and "text" in said["attention"]:
        said["attention"] = {**said["attention"], "text": cut(said["attention"]["text"] or "")}
    return said


def choices_of(given, most, long):
    """Choices for people: each a text, or {"value", "label"}: what the add-on is told, and the words shown, which may be
    in any language. Returns the second kind, each value once, cleaned as the party does (src/index.js cleanPoints)."""
    found = {}
    for c in list(given)[:most]:
        value = tidy(str(c.get("value", "") if isinstance(c, dict) else c), max(long, 30) if isinstance(c, (dict, make.Theirs)) else long)
        if value and value not in found:
            found[value] = {"value": value, "label": tidy(c.get("label") or value, long) if isinstance(c, dict) else tidy(c, long)}
    return list(found.values())


class Settings:
    """A few values the add-on wants kept, in a file of its own in the data folder."""

    turn = __import__("threading").RLock()  # in this program, one reader or writer of settings at a time

    def __init__(self, name, folder="addon-settings"):
        self.file = make.DATA / folder / f"{name}.json"

    def all(self, sure=False):
        # On Windows a file being swapped in by a writer can't be read for an instant. That must never look like
        # "nothing saved": a reader would get defaults, and a writer would save over everything else. So it is tried
        # again for a second, and a writer (sure) gives up rather than write over what it couldn't read.
        import time
        for _ in range(20):
            try:
                with Settings.turn:
                    return json.loads(self.file.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return {}
            except (OSError, ValueError):  # another program (a card's button) is writing it this instant
                time.sleep(0.05)
        if sure:
            raise OSError(f"{self.file.name} can't be read just now")
        return {}

    def get(self, key, default=None):
        return self.all().get(key, default)

    def set(self, key, value):
        # The whole file is read, changed and swapped in, so a reader never sees half a file. Two writers at the same
        # moment (the helper and a card's button) can still lose one of the two changes.
        import time
        self.file.parent.mkdir(parents=True, exist_ok=True)
        fresh = self.file.with_suffix(f".{__import__('os').getpid()}.{__import__('threading').get_ident()}.tmp")
        with Settings.turn:
            fresh.write_text(json.dumps({**self.all(sure=True), key: value}, indent=1), encoding="utf-8")
            for attempt in range(40):
                try:
                    return fresh.replace(self.file)
                except PermissionError:  # another program is reading it this instant
                    time.sleep(0.05)
            fresh.replace(self.file)

    def wipe(self):
        import time
        for _ in range(20):
            try:
                with Settings.turn:
                    return self.file.unlink(missing_ok=True)
            except OSError as e:  # another program (a card's button) is reading it this instant
                why = e
                time.sleep(0.05)
        logging.warning("%s couldn't be deleted: %s", self.file.name, why)


class Secrets:
    """Passwords and passes, kept by the operating system (Windows Credential Manager, the Mac's Keychain)."""
    PART = 1000  # Windows keeps at most 1280 characters under one name, so a long value is kept in parts
    PARTS = 10  # at most, so a pass is up to 10,000 characters, and deleting one tries each part it can have
    trying = None  # only under `try` on a Python without the keychain library: a plain file to keep them in
    used = False
    # Each entry the host wouldn't let OpenSing read (a Mac's Deny) is not asked for again, and counts as not saved,
    # until OpenSing starts again or it is saved again. The add-on's card says so. Kept for the app's session (its
    # OPENSING_SESSION) in a file for each entry, as a card's button runs in a process of its own; without a session,
    # or when its file can't be written, in memory.
    refused = set()
    reading, readers = threading.Lock(), {}  # one read at a time for each entry, so one question answers every caller

    def _file(self, change=None):
        Secrets.used = True
        try:
            kept = json.loads(Secrets.trying.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = {}
        if change:
            change(kept.setdefault(self.service, {}))
            Secrets.trying.write_text(json.dumps(kept), encoding="utf-8")
        return kept.get(self.service, {})

    def __init__(self, addon):
        self.addon, self.service = addon, f"OpenSing add-on: {addon.name}"

    @staticmethod
    def refusals(add=None, drop=None):
        """The (service, key) of each entry refused this session, after adding or dropping one."""
        session, folder = os.environ.get("OPENSING_SESSION"), make.DATA / "refused-secrets"
        file = lambda entry: folder / f"{session}-{hashlib.sha256(json.dumps(entry).encode()).hexdigest()[:32]}.json"
        if add:
            try:
                if not session:
                    raise OSError("no session")
                folder.mkdir(parents=True, exist_ok=True)
                for old in folder.iterdir():  # an earlier session's
                    if not old.name.startswith(f"{session}-"):
                        old.unlink(missing_ok=True)
                part = file(add).with_suffix(f".{os.getpid()}.tmp")
                part.write_text(json.dumps(add), encoding="utf-8")
                os.replace(part, file(add))
            except OSError as e:
                if session:
                    logging.warning("Couldn't keep that a keychain entry was refused: %s", e)
                Secrets.refused.add(add)
        if drop:
            Secrets.refused.discard(drop)
            if session:
                file(drop).unlink(missing_ok=True)
        mine = set(Secrets.refused)
        if session and folder.is_dir():
            for kept in folder.glob(f"{session}-*.json"):
                with contextlib.suppress(OSError, ValueError, TypeError):
                    mine.add(tuple(json.loads(kept.read_text(encoding="utf-8"))))
        return mine

    def get(self, key):
        if Secrets.trying:
            return self._file().get(key, "")
        entry = (self.service, key)
        with Secrets.reading:
            lock = Secrets.readers.setdefault(entry, threading.Lock())
        with lock:  # a read already under way for it is waited for, and its refusal counts for this one too
            if entry in Secrets.refusals():
                return ""
            import keyring
            parts = []
            try:
                while (part := keyring.get_password(self.service, f"{key}.{len(parts)}")):
                    parts.append(part)
            except keyring.errors.KeyringLocked as e:  # a Mac's Deny: asking again would bring the question straight back
                logging.warning("%s: the keychain didn't let OpenSing read %s: %s", self.service, key, e)
                Secrets.refusals(add=entry)
                return ""
            return "".join(parts)

    def set(self, key, value):
        if Secrets.trying:
            return self._file(lambda mine: mine.update({key: value}))
        if len(value) > self.PART * self.PARTS:
            raise Problem(f"A pass can have at most {self.PART * self.PARTS:,} characters.")
        import keyring
        self.delete(key)
        for i in range(0, len(value), self.PART):
            keyring.set_password(self.service, f"{key}.{i // self.PART}", value[i:i + self.PART])
        Secrets.refusals(drop=(self.service, key))

    def delete(self, key):
        """Deletes every part it can have, without reading them (on a Mac a read can ask the host): after a delete that
        failed part way, a later part is still deleted. A part surely not there is fine; any other failure is raised,
        as the pass may still be there."""
        if Secrets.trying:
            return self._file(lambda mine: mine.pop(key, None))
        import keyring
        for n in range(self.PARTS):
            try:
                keyring.delete_password(self.service, f"{key}.{n}")
            except keyring.errors.PasswordDeleteError as e:
                # Not there: Windows and Linux raise it with no cause, a Mac from errSecItemNotFound (-25300).
                if e.__cause__ is not None and getattr(e.__cause__, "args", (None,))[:1] != (-25300,):
                    raise


class Addon:
    """What setup(opensing) is given. One per add-on."""
    Problem = Problem

    def __init__(self, folder, about, built=False):
        self.folder, self.name = folder, about["name"]
        # Loaded from a folder where someone is building it: its card shows its own log and how long each part took.
        self.built = built
        self._log, self._took = kept.setdefault(self.name, (deque(maxlen=20), {})) if built else (None, None)
        self.title, self.version = str(about.get("title") or self.name)[:60], str(about.get("version") or "")[:20]
        self.settings, self.secrets = Settings(self.name), Secrets(self)
        # As settings, but only until a new party begins: scores, votes. Not among the settings the voice mix watches
        # (signature), as it makes every effect again when one changes.
        self.party = Settings(self.name, "addon-party")
        self.server, self.auth = where
        self.error = ""
        self.permissions = permissions(about)  # what it says it needs, or None: it doesn't say, so it has everything
        self.sleeps = about.get("sleeps") is True  # its program may be stopped while nothing of it is used (#241)
        self.refused, self._refusals = "", set()  # what it was last refused for not saying so, for its card; and all of it
        self.closed = False  # True once this add-on has been loaded again: a thread it started should then stop
        self._ready, self._waiting = False, []  # told "ready" yet (False, "sending", True), and events kept until then
        self._source, self._store, self._handlers, self._card = None, None, {}, None
        self._formats, self._lyrics, self._finish, self._effects, self._presets = [], [], [], [], {}
        self._steps = {}   # steps of making a song it does instead of OpenSing (step())
        self._makers, self._cards, self._looks, self._guest, self._request, self._colours, self._queue = [], [], [], None, [], [], None
        self._styles, self._timers, self._lists, self._left_out, self._language = [], {}, [], 0, None
        self._texts = {}  # its i18n/ folder: {language: {key: text}}
        self._host_button, self._host_card, self._now, self._song_button, self._gate = None, None, None, None, None
        self._switch, self._now_on = None, None   # what it last said: sent with every hello, so a restart or reconnect keeps it
        self._deciding = []   # when each call of its request gate still running began (time.monotonic())
        self._fill, self._filling = None, []   # request_fields' fill, and the same for its calls
        self._pages, self._told = {}, {}   # page(): its own pages, by where they are shown; page_send(): what each was last told
        self._song_effect = None   # song_effect(): its label, choices and render
        self._music = None   # the digest of the music it last put on the server (break_music), so the same file isn't sent again
        self._pressing = __import__("threading").Lock()   # one switch press at a time, so its side matches what ran
        self._drivers = []
        self._listeners = []   # listener(): what listens to the microphones while a song plays
        self._outputs = []   # output(): where else the party's sound can go
        self.audio_types = library.AUDIO  # the audio files the music folder takes, as .mp3, the preferred first

    def source(self, search, get, details=None):
        """Somewhere songs come from. search(text) returns a list of {"id", "title", "artist", "duration"}, or
        {"items": that list, "note": "a line shown above them"}. An id is 11 letters, digits, - or _.
        get(id, folder) saves the song's audio in folder and returns (its path, details or None).
        details(id) returns those details alone: what make.py reads to find the song's lyrics."""
        self._source = {"search": self._timed("search", search), "get": self._timed("get", get), "details": self._timed("details", details)}

    def store(self, find, fetch, original=None, browse=None):
        """Somewhere finished songs are kept. find(text) returns songs it has that this computer may not:
        {"id", "title", "artist", "duration", "kind"}, kind being audio, cdg or video.
        fetch(id, folder, progress) writes one song's finished files into folder and returns
        {"title", "artist", "duration", "lyrics", "stats", "files": [their names]}, or None if it hasn't got it.
        original(id, folder), if the store keeps original recordings: writes that song's into folder and returns its
        path, or None. It is asked when the host presses Make again on a song whose original isn't on this computer.
        browse(page), optional, lists everything it has a page at a time (page 0 first), for Add a song with nothing
        typed: {"items": songs as find returns them, "more": True if there's another page}, or a plain list for the last.
        At most 50 of a page are shown."""
        self._store = {"find": self._timed("find", find), "fetch": self._timed("fetch", fetch), "original": self._timed("original", original),
                       "browse": self._timed("browse", browse)}

    def format(self, extensions, read, name, about=None):
        """A kind of file in the host's music folder. extensions: [".xyz"]. name: what to call it in the list.
        read(path, folder, progress) writes a finished song's files into folder and returns the same as a store's
        fetch. Or it returns {"audio": the path of an audio file, "words": [the song's lines, as text]}, and the song
        is made from them as a new one is, without looking its words up; lines may be timed ("[01:02.50] words").
        about(path), optional, returns {"title", "artist", "duration"} for the list; without it the file's name is
        used. It returns False to leave the file out of the list. With "music", the audio file it goes with, the two
        are listed as one song with the music's tags."""
        self._formats.append({"extensions": [str(e).lower() for e in extensions], "read": self._timed("read", read), "name": str(name)[:30], "about": about})

    def lyrics(self, find):
        """Somewhere a song's words come from. When a song is made on this computer, find(song) is asked before
        OpenSing looks elsewhere. song is {"title", "artist", "duration", "file": the audio's path}. Return the words
        as text, one line of the song per line, timed ("[01:02.50] words", the LRC way) or not; or None to pass."""
        self._lyrics.append(self._timed("lyrics", find))

    def finish(self, function):
        """A last step when a song is made on this computer. function(folder, song) is called with the song's
        finished files in folder (backing.m4a, lead.m4a, lyrics.json, and bvox.m4a if it has one) and
        song = {"id", "title", "artist", "duration", "lyrics"}. It may change those files in place."""
        self._finish.append(self._timed("last step", function))

    def maker(self, name, label, make, ready=None):
        """Somewhere songs are made, besides this computer: another machine, or a service. It becomes a choice under
        Making songs in Settings. name: lower-case letters, digits and hyphens.
        make(folder, progress, original, info, title, artist) is given the song's audio (original, a path) and what
        is known about it (info: a dict or None; title and artist: text, maybe empty). It writes backing.m4a, lead.m4a
        and lyrics.json into folder (and bvox.m4a if it separates backing vocals), and returns
        {"title", "artist", "duration", "lyrics", "stats"}: the same as OpenSing's own maker does.
        ready(), if given, says whether it can be used now: True, or a line saying why not ("Paste your key
        first"). While it can't, the choice is greyed out with that line, and songs are made on this computer."""
        if not NAME.fullmatch(str(name)) or name == "computer":
            raise Problem("A maker's name must be lower-case letters, digits and hyphens, and not computer")
        self._makers.append({"id": name, "label": cut(label, 30), "make": self._timed("make", make), "ready": ready})

    def step(self, name, function):
        """A step of making a song on this computer that this add-on does instead of OpenSing. Steps are named
        (audio, credits, separate, lyrics, timing, duet, tracks, save); "credits", "separate" and "tracks" can be
        replaced so far. The song's details say who did each step. If it fails, OpenSing does the step itself.
        "credits": function(song) gets {"title", "artist", "singers", "duet", "source"} before the voices are
        separated (singers: who OpenSing reads as singing, in lower case; duet: the host's choice, True, False or
        None; source: "search" or "file") and returns any of "title", "artist" and "singers" (a list of names), or
        None for no change. They are used as if the song's source had said so: in the names it is saved with, and
        two singers make a duet, more a group. The host's own choice of a duet or not is kept whatever it says.
        "separate": function(wav, folder, progress) gets the song's audio (wav: a path, 44.1 kHz stereo) and writes
        into folder voices.wav (every voice, the same length and rate) and, if it can tell the lead singer from the
        others, lead.wav. OpenSing works out the music and the backing vocals from those. progress(text) says what
        it is doing.
        "tracks": function(tracks, song, progress) gets the separated tracks about to be kept, after the words are
        timed (tracks: {name: path to a WAV}, from "backing" (the music), "lead", "bvox" (backing vocals), "lead1"
        and "lead2" (a duet's two singers), whichever the song has) and song {"title", "artist", "duet",
        "duration"}, and changes the files in place: the same length, rate and channels. It may return a short note
        for the log. It works on copies: if it fails, or a track comes back gone, unreadable, not a plain file,
        another length, rate or channels, or with NaN, infinity or a sample past 4.0, OpenSing keeps its own tracks."""
        if name not in ("credits", "separate", "tracks"):
            raise Problem('step() can replace "credits", "separate" and "tracks" so far')
        self._steps[name] = self._timed(name, function)

    def sound_card(self, match, inputs=None, outputs=None, latency=None, blocksize=None, rate=None):
        """How a sound card is laid out, for the voice mix. match: text in the card's name, in any case.
        inputs: the card's input numbers that are microphones, counted from 1 as printed on it, four at most
        (without this, its first four). outputs: the output numbers the voices are sent to (without this, 1 and 2).
        latency, blocksize, rate: what the card needs to open with a low delay, if the usual tries don't work:
        latency is "low", "high" or seconds; blocksize is samples, 0 for the card's own choice; rate is in Hz.
        One that isn't right raises Problem, so the add-on (or pack) doesn't load and none of its layouts is used."""
        number = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
        if not isinstance(match, str) or not match.strip():
            raise Problem("A sound card's match must be text in the card's name")
        if latency is not None and latency not in ("low", "high") and not (number(latency) and 0 < latency <= 1):
            raise Problem("A sound card's latency must be \"low\", \"high\" or seconds, up to 1")
        if blocksize is not None and not (isinstance(blocksize, int) and not isinstance(blocksize, bool) and 0 <= blocksize <= 8192):
            raise Problem("A sound card's blocksize must be a whole number of samples, up to 8192 (0: the card's own choice)")
        if rate is not None and not (number(rate) and 8000 <= rate <= 384000):
            raise Problem("A sound card's rate must be in Hz, from 8000 to 384000")
        self._cards.append({"match": match.lower(), "inputs": [int(n) for n in inputs or []][:4], "outputs": [int(n) for n in outputs or []][:8],
                            "latency": latency, "blocksize": blocksize, "rate": rate, "from": self.title})

    def driver(self, name, open, inputs=1, outputs=2):
        """A sound device the voice mix opens through open(callback), for one the sound library can't: docs/addons.md."""
        if not isinstance(name, str) or not name.strip() or len(name) > 60:
            raise Problem("A driver's name must be text, 60 characters at most")
        if not callable(open):
            raise Problem("A driver's open must be a function")
        if not all(isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 64 for n in (inputs, outputs)):
            raise Problem("A driver's inputs and outputs must be whole numbers from 1 to 64")
        self._drivers.append({"name": name.strip(), "open": open, "inputs": inputs, "outputs": outputs})

    def guest_card(self, title, note="", fields=(), actions=(), pin=None):
        """Something more for guests to do, on their phones: a vote, a dedication, a request to the bar. The guests'
        page gets a More tab with this card on it, drawn by OpenSing in its own look; no code of the add-on runs
        on the phones. fields: as for card(), "text" or "choice". actions: [{"name", "label", "run", "primary"}].
        run(values, guest) is called in the helper when a guest presses the button, with the fields as a dict and
        guest = {"name": the name they joined with}. It returns a line to show that guest, or raises
        opensing.Problem. Guests can press often: be quick, and don't trust what they type.
        It may return {"text": the line, "link": "https://..."} instead, for a page only that guest should open, such as
        where to pay: their phone shows the line and a button that says which site it opens, in a tab of its own.
        Needs "internet". The page can't tell OpenSing anything: ask the site yourself how it went.
        pin: 4 to 12 digits, or a function that returns them ("" for none), such as one that reads opensing.settings.
        A guest then sees only the title and the note until they type it, and OpenSing keeps the rest (the fields, the
        buttons, show("more")'s words) from their phone. Once open it stays open for that guest until a new party or
        another PIN. A function that fails, or returns anything else (None: not set yet), keeps the card closed."""
        if pin not in (None, "") and not callable(pin) and not PIN.fullmatch(str(pin)):
            raise Problem("A guest card's PIN must be 4 to 12 digits")
        self._guest = {"title": cut(title, 40), "note": cut(note, 300), "fields": list(fields)[:6], "actions": list(actions)[:4], "pin": pin}

    def queue_button(self, label, run):
        """A button on each song waiting in the queue, on the guests' phones: a vote, a cheer, "me too".
        run(entry, guest) is called in the helper when a guest presses it, with
        entry = {"qid", "song", "title", "artist", "singer"} and guest = {"name"}. It returns a line to show that
        guest (or that line and a link, as for guest_card), or raises opensing.Problem. qid is that place in the
        queue: use it with opensing.label."""
        self._queue = {"label": cut(label, 20), "run": run}

    def label(self, qid, text):
        """A few words on a song in the queue ("3 votes"), shown to the host in admin and to the guests in the
        queue. "" takes it off. The host decides what to do about it: the queue's order stays theirs.
        Only from the helper (an event, a guest's press): a card's own actions run elsewhere and can't."""
        if outbox:
            outbox({"type": "label", "addon": self.name, "qid": qid, "text": cut(text, 30)})

    def move_queue(self, qid, to, ask=False):
        """Moves a song waiting in the queue to place to: 0 is next up, in the order the guests see (queue_changed's).
        It joins the round it lands in, as when the host drags it, so turns stay fair. ask=True moves nothing yet:
        the host sees the move in admin and accepts or turns it down; the move_answered event says which. Accepted, it
        goes as many places as asked from where the song is then (songs ahead may have left). The host
        sees on the song which add-on moved it. Raises opensing.Problem for a qid not waiting or a place the queue
        hasn't got. From the helper, once it is ready."""
        self._move({"qid": qid, "to": to}, ask)

    def swap_queue(self, qid_a, qid_b, ask=False):
        """Two songs waiting in the queue trade places and rounds; ask=True asks the host first, as for move_queue."""
        self._move({"qid": qid_a, "with": qid_b}, ask)

    def _move(self, how, ask):
        whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
        if not whole(how["qid"]) or not whole(how.get("with", 0)):
            raise Problem("There's no song waiting in the queue with that qid.")
        if not whole(how.get("to", 0)) or how.get("to", 0) < 0 or how["qid"] == how.get("with"):
            raise Problem("The queue has no such place.")
        said = (f"swap_queue({how['qid']}, {how['with']}" if "with" in how else f"move_queue({how['qid']}, {how['to']}") + (", ask=True)" if ask else ")")
        if TRY:  # no queue to move: what would be asked is printed
            return outbox and outbox({"type": "note", "text": said})
        import requests
        r = requests.post(f"{self.server}/api/queue/{self.name}", json={**how, "ask": bool(ask)}, headers=self.auth, timeout=30)
        if r.status_code in (400, 403, 404):
            raise Problem({400: "The queue has no such place.", 403: "This add-on isn't on.", 404: "There's no song waiting in the queue with that qid."}[r.status_code])
        r.raise_for_status()
        self.log(r.json()["line"])  # the host can see in its log what it moved

    @property
    def helper(self):
        """The folder of OpenSing's own helper, as a path. For a maker that runs OpenSing's own song making somewhere
        else: make.py (make.make is what makes a song here), firstrun.py (the models) and requirements.txt are in
        it. They are OpenSing's, and change with it: read them, don't change them."""
        return Path(__file__).resolve().parent

    def now_buttons(self, labels, run, title=""):
        """A few choices on the song being sung, on the guests' phones: a rating from 1 to 5, a cheer or a boo.
        labels: the buttons' words, twelve at most, each a text or {"value", "label"}. title: a few words before them ("Rate this singer").
        run(entry, guest, choice) is called in the helper when a guest presses one, with entry =
        {"qid", "song", "title", "artist", "singer"}, guest = {"name", "id"}, and choice its value (or its text). It
        returns a line to show that guest, or raises opensing.Problem."""
        self._now = {"labels": choices_of(labels, 12, 12), "title": cut(title, 40), "run": run}

    def host_button(self, label, run):
        """A button for the host on each song in the queue, in admin (on their phone too). run(entry) is called in
        the helper with entry = {"qid", "song", "title", "artist", "singer"} and returns a line to show the host,
        or raises opensing.Problem."""
        self._host_button = {"label": cut(label, 20), "run": run}

    def song_button(self, label, run, guests=False):
        """A button on each saved song, in admin: under Songs and in Played and removed. guests=True puts
        it on the songs guests can pick on their phones too. run(song, guest) is called in the helper with
        song = {"id", "title", "artist"} and guest = {"name", "id"}, or None when the host pressed it. It returns a line
        to show whoever pressed, or raises opensing.Problem. opensing.update_song can change the song's names."""
        self._song_button = {"label": cut(label, 20), "run": run, "guests": bool(guests)}

    def update_song(self, id, title, artist=""):
        """Changes a saved song's title and artist. OpenSing cleans them as it does a made song's, and the pages and the
        queue show them at once. Raises opensing.Problem for a song that isn't saved or an empty title.
        From the helper, once it is ready."""
        if not isinstance(title, str) or not title.strip():
            raise Problem("A song needs a title.")
        if not SONG_ID.fullmatch(str(id)):
            raise Problem("There's no saved song with that id.")
        if TRY:  # nothing to save it in: what would be saved is printed
            return outbox and outbox({"type": "note", "text": f"update_song({id!r}, {title!r}, {artist if isinstance(artist, str) else ''!r})"})
        import requests
        artist = artist if isinstance(artist, str) else ""  # as the server takes it
        r = requests.post(f"{self.server}/api/songs/{id}", json={"title": title, "artist": artist}, headers=self.auth, timeout=30)
        if r.status_code in (400, 404):  # the server's cleaning left no title, or there's no such song
            raise Problem("A song needs a title." if r.status_code == 400 else "There's no saved song with that id.")
        r.raise_for_status()

    def host_card(self, title, note="", fields=(), actions=()):
        """A card for the host to use during the party, on the Live tab, and so also in admin on their phone.
        (The add-on's card in the Add-ons tab is for setting it up, on the computer.) fields: "text" or "choice".
        actions: [{"name", "label", "run", "primary"}]; run(values) is called in the helper and returns a line to
        show the host, or raises opensing.Problem. opensing.show("host", text) puts words on the card.
        Two actions with "switch": "off" and "switch": "on" are one control: with no labels (or just "Off" and "On"), the app's
        switch; with words of their own, a choice of the two. After a press of either that
        works, its side shows as on; the add-on can also say so itself, with opensing.show("switch", "on" or "off"),
        for example at "ready". Until something says, the side marked "active": True (else "on") shows."""
        self._host_card = {"title": cut(title, 40), "note": cut(note, 300), "fields": list(fields)[:6], "actions": list(actions)[:4]}

    def show(self, where, text, seconds=None):
        """Words for everybody, drawn by OpenSing, until changed. "" takes them away.
        where: "guests": a line at the top of every guest's page;
               "tv": a box on the TV, up to six short lines (separate them with a new line): a score, a tally;
               "more": words on this add-on's guest card, for every guest: up to twenty lines, a table of scores;
               "host": words on this add-on's host card, up to twenty lines;
               "card": a line on this add-on's own row in the Add-ons tab: a count, what it is doing now.
        seconds: take it away again by itself after that long (an end-of-song total, a "well done").
        Text that is too long is cut. From anywhere in the helper once it is ready (an event, a press, a maker at
        work, a thread of the add-on's own); not from the Add-ons tab's card actions, which run elsewhere."""
        if where not in ("guests", "tv", "host", "more", "card", "switch"):
            raise Problem('show() goes to "guests", "tv", "more", "host", "card" or "switch"')
        if where == "switch" and text not in ("on", "off", ""):
            raise Problem('show("switch", ...) takes "on" or "off"')
        if where == "switch":
            self._switch = text or None
        if old := self._timers.pop(where, None):
            old.cancel()
        if outbox:
            outbox({"type": "show", "addon": self.name, "where": where, "text": cut(text, 1000)})
            if seconds and text and not TRY:
                import threading
                self._timers[where] = t = threading.Timer(float(seconds), lambda: self._timers.get(where) is t and self.show(where, ""))
                t.daemon = True
                t.start()
            elif seconds and text:
                outbox({"type": "note", "text": f"  (taken away after {seconds:g} seconds)"})

    @property
    def door(self):
        """The address of OpenSing's door for add-ons, on this computer (http://127.0.0.1:port), or None when OpenSing
        isn't running. An add-on that brings guests in another way (a tunnel, a relay, a server of its own) sends
        them here. Everyone who comes through is a guest from outside: they need the party's code like any guest,
        and the host's controls can't be reached this way. How they get to the door, and how that is secured, is the
        add-on's own business."""
        return __import__("os").environ.get("OPENSING_DOOR") or None

    def join_address(self, url, shown=None):
        """Where guests join, in place of this computer's address on the Wi-Fi. url is a whole address
        ("https://party.example.com/tonight"): it is what the QR code opens. shown is what the TV and admin write
        for it ("party.example.com"); without it, the address itself, less its https://. "" for url gives the Wi-Fi
        address back. The address must lead to opensing.door.
        Only from the helper (the "ready" event, a host's press), not from the Add-ons tab's card."""
        if outbox:
            outbox({"type": "join", "addon": self.name, "url": str(url)[:200], "shown": str(shown or "")[:60]})

    def tv_css(self, css):
        """Styles added to the TV page whatever look it wears, from every add-on that brings some: what a scene looks
        like and how it moves, how this add-on's bursts look. Prefix your own names with the add-on's. The rules of a
        look apply: no scripts, and the join code must stay as easy to scan, or the TV takes all added styles off."""
        if not isinstance(css, str) or len(css) > 100_000:
            raise Problem("tv_css must be text, 100,000 characters at most")
        self._styles[:] = [css]

    def scene(self, name, seconds=5, text="", solid=False):
        """An animation of this add-on's own on the TV, over everything but the join code, for a few seconds: fireworks
        when a song ends, a curtain when one starts. OpenSing puts an empty layer on the page and takes it away again;
        your tv_css draws and moves it. The layer is <div class="scene scene-NAME"> holding <b>text</b> (if any) and
        forty empty <i> elements to style as sparks, confetti, hands: i:nth-of-type(n) tells them apart.
        solid=True makes it a screen of its own: what the page was showing (the song that ended, who is next) is
        covered for those seconds, and comes back after. Without it the scene is drawn over the page, which shows through.
        name: lower-case letters, digits and hyphens. seconds: 30 at most. From anywhere in the helper."""
        if not NAME.fullmatch(str(name)):
            raise Problem("A scene's name is lower-case letters, digits and hyphens")
        if outbox:
            outbox({"type": "scene", "addon": self.name, "name": name, "seconds": max(1, min(30, float(seconds))), "text": cut(text, 60), "solid": bool(solid)})

    def burst(self, text, by=None, where="right", phones=False):
        """Something that floats up the TV and fades away in a few seconds, like a reaction in a video call: an
        emoji, a word or two (eight characters at most). by: a name to write small beside it, if you like.
        OpenSing draws and moves it, clear of the lyrics and the join code, and keeps the screen readable: with
        too many at once, the extra ones are dropped. Nothing is kept: a TV that opens later doesn't see old ones.
        where: "right" (the strip beside the lyrics), "left", or "across" the whole width.
        phones: True shows it on every guest's phone too, floating up their page.
        From anywhere in the helper."""
        if where not in ("right", "left", "across"):
            raise Problem('burst() goes "right", "left" or "across"')
        if outbox:
            outbox({"type": "burst", "addon": self.name, "text": str(text)[:8], "by": str(by or "")[:14], "where": where, "phones": bool(phones)})

    def page(self, where, html, title="", run=None, height=320):
        """A page of this add-on's own, with its own code: a game, an animation, a chart. (Since 0.2.8.)
        where: "tv": over the whole TV, under the words and the join code, see-through where it draws nothing;
               "guests": on the guests' phones, under More; "host": in admin, on the Live tab.
        html: the page, 300,000 characters at most, with its styles and scripts in it. It runs in a sealed frame: it
        can't read or change the page around it, OpenSing's keys, or another add-on's page, and it reaches the internet
        (secure addresses, for data and pictures) only if "permissions" in addon.json has "internet". On the phones and in admin
        OpenSing draws the title above it, and height (120 to 600) is how tall it is.
        In the page: opensing.on("party", f) is told {now, playing, next, waiting, me}, at once and on every change;
        opensing.on("data", f) what page_send last sent; await opensing.send(data) calls run here and gives its answer.
        run(data, guest) is called in the helper, guest as for guest_card, or None for the host. It returns the
        answer, or raises opensing.Problem. A page on the TV only listens. Don't trust what a guest's page sends:
        anyone can send anything. One page in each place; a second call replaces it."""
        if where not in ("tv", "guests", "host"):
            raise Problem('page() goes on "tv", "guests" or "host"')
        if not isinstance(html, str) or js_len(html) > 300_000:
            raise Problem("A page must be text, 300,000 characters at most")
        try:
            html.encode()
        except UnicodeEncodeError:
            raise Problem("A page must be text that can be written as UTF-8") from None
        if where == "tv" and run:
            raise Problem("A page on the TV only listens, so it takes no run")
        self._pages[where] = {"html": html, "title": cut(title or self.title, 40), "run": run, "height": int(height)}

    def page_send(self, data, where=None):
        """Something for this add-on's own pages, wherever they are open: scores, a new round. Any JSON, 4,000
        characters at most, not nested deeper than 20. where: only its page there ("tv", "guests", "host"); without it,
        all of them. **What goes to "guests" or to all can be read by any guest**: send the host's things to "host".
        The latest for each page is kept until a new party begins, so one opened later gets it too. From anywhere in the
        helper, once it is ready; a few times a second at most."""
        if where not in (None, "tv", "guests", "host"):
            raise Problem('page_send() goes to "tv", "guests" or "host", or to all of them')
        text = json.dumps(data, ensure_ascii=False, allow_nan=False)
        if js_len(text) > 4000 or nested(data) > 20:
            raise Problem("page_send takes 4,000 characters at most, nested 20 deep at most")
        for w in [where] if where else list(self._pages):
            self._told[w] = json.loads(text)  # a copy, and kept: sent again when the helper connects again
        if outbox:
            outbox({"type": "pageData", "addon": self.name, "where": where, "data": data})

    def break_music(self, file, loop=False):
        """Plays an audio file on the TV, wherever the sound plays, during this break between songs: a file in the
        add-on's folder, or a whole path (its own, the host's music). mp3, m4a, ogg, wav or flac, up to 50 MB.
        loop=True plays it again and again until the break ends. None stops this add-on's music.
        The host's volume applies, the host can stop it, and it stops when the next song starts. One add-on's music at
        a time: the latest call wins. Raises opensing.Problem outside a break ("Not between songs.": only between
        break_started and break_ended) or for a file it can't play. The same file again isn't sent again.
        From the helper, once it is ready."""
        if file is None:
            return outbox and outbox({"type": "breakMusic", "addon": self.name, "stop": True})
        brk = between  # this break: an upload that ends after it is ignored
        if brk is None:
            raise Problem("Not between songs.")
        path = self.folder / file  # a whole path stays as it is
        if path.suffix.lower() not in MUSIC:
            raise Problem(f"{path.name} isn't music OpenSing plays between songs: mp3, m4a, ogg, wav or flac")
        if not path.is_file():
            raise Problem(f"There's no file at {path}")
        if path.stat().st_size > MUSIC_MOST:
            raise Problem(f"{path.name} is too big to play between songs: 50 MB at most")
        if TRY:  # nothing to play it on: what would be played is printed
            return outbox and outbox({"type": "note", "text": f"break_music({str(file)!r}" + (", loop=True)" if loop else ")")})
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != self._music:
            import requests
            r = requests.put(f"{self.server}/api/break-music/{self.name}?type={MUSIC[path.suffix.lower()]}&break={brk}", data=data, headers=self.auth, timeout=120)
            if r.status_code == 409:  # that break has ended
                raise Problem("Not between songs.")
            r.raise_for_status()
            self._music = digest
        if outbox:
            outbox({"type": "breakMusic", "addon": self.name, "loop": bool(loop), "break": brk})

    def song_effect(self, label, render, choices):
        """An effect on one song's audio, chosen by the host for a song in the queue: a key change, say. label: what the
        host sees ("Key"), 20 characters at most. choices: 1 to 6 short labels ("-1", "+1"), 8 characters each, or
        {"value", "label"} for a label in the host's language; admin shows them in a list after Off, on each song
        waiting. One song effect per add-on; the first three add-ons' are offered.
        render(tracks, choice, song, progress) is called in the helper, one song at a time, while the song waits:
        tracks is {name: path to a WAV}, a copy of each track the song has ("backing", "lead", and if it has them
        "bvox", "lead1", "lead2"), choice the value (or label) chosen, song {"id", "title", "artist"}, progress(text) says what it
        is doing. It changes every file in place, at the same length, rate and channels, so the words stay in time (no
        tempo change). The copies are checked as the "tracks" step's are; if it fails, raises opensing.Problem, or a
        copy fails the checks, the song plays as it is and the host sees why. A render is kept with the song and used
        again for the same choice, until the song is made again or the add-on's version changes."""
        if self._song_effect:
            raise Problem("One song effect per add-on")
        if not callable(render):
            raise Problem("song_effect needs a render function")
        picked = choices_of(choices, 6, 8)
        if not picked:
            raise Problem('song_effect needs 1 to 6 choices: short labels such as "+1"')
        self._song_effect = {"label": tidy(label, 20) or self.title[:20], "choices": picked, "render": self._timed("song effect", render)}

    def now_buttons_on(self, on):
        """Shows or hides this add-on's now_buttons on the guests' phones, for a host's off switch."""
        self._now_on = bool(on)
        if outbox:
            outbox({"type": "nowOn", "addon": self.name, "on": bool(on)})

    def keep(self, song, again=False):
        """Brings a song this add-on's store has into this computer's library now, without anyone asking for it: for a
        store that wants its whole collection here, listed under Songs and ready when the internet isn't. The helper
        takes them one at a time, when it isn't making a song, through the store's own fetch(). One that is here
        already is left alone, unless again=True: then the store's copy replaces it (a newer one, made again
        elsewhere). fetch() may return "made_at" ("YYYY-MM-DD HH:MM:SS", UTC) so the song keeps the time it was made.
        From anywhere in the helper."""
        if outbox:
            outbox({"type": "keep", "addon": self.name, "song": str(song), "again": bool(again)})

    def songs(self):
        """The songs in this computer's library: [{"id", "title", "artist", "duration", "lyrics", "made_at", "stats",
        "old"}]. made_at is when it was made ("YYYY-MM-DD HH:MM:SS", UTC). old is True for a song made by an earlier
        generation of song making than this OpenSing's: one worth making again (Make again, under Songs). From the helper, once it is ready."""
        import requests
        r = requests.get(f"{self.server}/api/songs?full=1", headers=self.auth, timeout=30)
        r.raise_for_status()
        return r.json()  # the party says which are old, as it does for the Songs tab

    def remove(self, song):
        """Takes a song out of this computer's library, files and all: for a store whose host threw it away on another
        computer. A song in the queue or being sung is left alone. This is not passed back as a song_removed event."""
        if outbox:
            outbox({"type": "removeSong", "id": str(song)})

    def lists(self):
        """The lists the host made under Songs (not the built-in charts), as they are now:
        [{"name", "songs": [ids], "hidden"}]. The lists_changed event says when the host changes them."""
        return [dict(x) for x in lists_now]

    def set_lists(self, lists):
        """Replaces the host's own lists with these ([{"name", "songs": [ids], "hidden"}]): for an add-on that keeps
        them somewhere several computers share. The built-in charts stay. This is not passed back as lists_changed."""
        global lists_now
        lists_now = [{"name": str(x.get("name", ""))[:40], "songs": list(x.get("songs", [])), "hidden": bool(x.get("hidden"))} for x in lists]
        if outbox:
            outbox({"type": "setLists", "lists": lists_now})

    def text(self, key, /, **values):
        """One of the texts in the add-on's own i18n/en.json, with up to five values: text("votes", n=3). Give it wherever
        people read your words, and each page says it in its reader's language, if i18n/ has that one, or in English.
        In your own code it is the English, so joined to other text it stays English."""
        en = self._texts.get("en", {}).get(key)
        if en is None:
            raise Problem(f'i18n/en.json has no text "{key}"'[:200])
        if len(values) > 5 or {"code", "en", "most", "lines"} & set(values) or not all(re.fullmatch(r"\w{1,20}", k, re.ASCII) for k in values):
            raise Problem("A text can have five values, with names of up to 20 letters (a to z), digits and _: not code, en, most or lines")
        number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e15
        return make.Theirs(self.name, key, en, **{k: v if number(v) else str(v)[:150] for k, v in values.items()})

    def refresh(self):
        """Asks OpenSing to look at this add-on again now: its card's status() and its makers' ready() are asked
        afresh and admin is told. For when something changed by itself (a connection dropped, a download ended).
        Only from the helper; at most once every few seconds."""
        if outbox:
            if self._guest and self._guest.get("pin") is not None:  # its card opens or closes now, even when the rest is asked too soon
                pin = pin_of(self)
                outbox({"type": "lock", "addon": self.name, "pin": "" if pin == "" else pin_mark(self, pin)})
            outbox({"type": "refresh"})

    def request_fields(self, fields, fill=None):
        """More to fill in when someone asks for a song, on the guests' phones: a note for the host, a dedication,
        the key they want. fields: [{"name", "label", "placeholder"}], "text" or "choice" as for card(). What a guest
        fills in is kept with their request: the host sees it on that song in the queue, and the "song_requested"
        event carries it.
        fill(request, guest) fills them in before the guest does: the key this singer had last time, their usual. It is
        asked when a guest opens the form, and again when they change who is singing, with request = {"song", "title",
        "artist", "singer"} and guest = {"name", "id"}, the one holding the phone. It returns {field: value} (a choice's
        value), only for what it knows. What the guest has typed stays. It has FILL_SECONDS; a late or failing one
        fills in nothing. Anyone can type anyone's name as the singer: give back nothing private."""
        self._request = [dict(f) for f in list(fields)[:4]]
        self._fill = self._timed("request fill", fill)

    def request_gate(self, decide):
        """A party rule: decide(request, party) sees each guest's request before it is queued, and answers "in" (let it
        in), "host" (the host says yes or no) or ("no", "the reason the guest sees"). request is {"song", "title",
        "artist", "singer", "by", "notes"}, as song_requested's. party is what it may decide from: {"queue": the songs
        waiting, in order, "now": the song being sung or None, "history": the last songs played or taken out, newest
        first, with "how" ("sung", "skipped", "removed") and "at" (as time.time()), "waiting": the requests waiting for
        the host, "deciding": other requests the gates are deciding now}; each song is {"song", "title", "artist", "singer"}. With several add-ons' gates, any "no" wins, then
        any "host". The host's own setting only makes it stricter: with Ask first an "in" still goes to them.
        It has GATE_SECONDS (with the others, at once). One that is slow, raises, or answers anything else sends the
        request to the host, who sees why on it; one still stuck on an earlier request isn't asked until it returns. The host's own add songs aren't asked about. From the helper."""
        self._gate = self._timed("request gate", decide)

    def colours(self, colours):
        """More colours for singers to choose from, wherever the colours are offered and shown: the guests' phones,
        the queue, the TV. colours: [{"name": "Hot pink", "c": "#ff4fa3", "deep": "#3a0a22", "pale": "#ffe6f2"}]:
        the colour itself, a dark shade of it for backgrounds, and a pale one for text on that dark."""
        hexa = __import__("re").compile(r"#[0-9a-fA-F]{6}")
        for c in colours:
            if not all(isinstance(c.get(k), str) and hexa.fullmatch(c[k]) for k in ("c", "deep", "pale")) or not str(c.get("name", "")).strip():
                raise Problem('A colour needs a "name", and "c", "deep" and "pale" as #rrggbb')
        self._colours = [{"name": str(c["name"])[:24], "c": c["c"], "deep": c["deep"], "pale": c["pale"]} for c in list(colours)[:6]]

    def tv_look(self, css, logo=None):
        """How the TV page looks, wherever it is shown: the TV window, a Chromecast, admin's preview. There is no
        setting for it: the TV wears the look while this add-on is on. css is added to the page after its own
        styles, so it can change anything: colours, type, where things are, the lyrics, the logo (docs/addons.md
        lists the page's parts). logo, if given, is the words shown in place of "OpenSing".
        Use opensing.image("file.png") to put a picture from the add-on's folder into the css.
        The join code is the one thing that stays: it is drawn where the css can't reach, and if a look hides it,
        covers it or shrinks it, the TV goes back to its own look and the add-on's row says why.
        One look at a time: with several add-ons that bring one, the first is worn."""
        if not isinstance(css, str) or len(css) > 300_000:
            raise Problem("A look's css must be text, 300,000 characters at most")
        self._looks[:] = [{"id": self.name, "from": self.title, "css": css, "logo": str(logo or "")[:60]}]

    def image(self, file):
        """A picture in the add-on's folder, as an address to use in css:  background: url("...")."""
        import base64
        path = self.folder / file
        kind = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml", ".webp": "image/webp", ".gif": "image/gif"}.get(path.suffix.lower())
        if not kind:
            raise Problem(f"{file} isn't a picture OpenSing can use (png, jpg, svg, webp or gif)")
        return f"data:{kind};base64,{base64.b64encode(path.read_bytes()).decode()}"

    def effect(self, name, label, create, tip="", song=False, _mix=False):
        """An effect on the microphones. It gets a slider on every microphone, under Effects in the Sound tab.
        name: lower-case letters, digits and hyphens. create(rate) is called once for each microphone and returns
        process(samples, amount): samples is a numpy float32 array, one small block of that microphone's sound,
        and amount is the slider, above 0 and up to 1. It returns an array of the same length. It runs many times a
        second while people sing, so it must be quick: one that fails or is too slow is switched off.
        song=True (since 0.2.7): process is called as process(samples, amount, now), now being None while no song
        plays, else {"pos": the song's time at the block's first sample as the room hears it, "lines": the song's
        lines as in lyrics.json (don't change them), "guide": guide(start, end, part=None) as a listener's,
        "guide_rate": 44100, "part": this microphone's singer in a duet (0 or 1), else None}. All in memory: guide()
        only slices an array."""
        if not NAME.fullmatch(str(name)):
            raise Problem("An effect's name must be lower-case letters, digits and hyphens")
        self._effects.append({"name": name, "label": str(label)[:30], "tip": str(tip)[:200], "create": create, "mix": _mix, "song": song is True})

    def mix_effect(self, name, label, create, tip="", song=False):
        """An effect on all the voices together, after each microphone's own effects: a limiter, a reverb for everyone.
        The host picks one in the Sound tab, under Whole mix, with a slider. create(rate) is called once, and process
        is as for effect(), with the voices mixed into one block (song=True as for effect(), "part" always None).
        Watched the same way: one that fails or is too slow is switched off, and the voices go on without it."""
        self.effect(name, label, create, tip, song=song, _mix=True)

    def listener(self, name, create, label="", tip="", mix=False):
        """Listens to the microphones while a song plays, in the voice mix: a pitch score, say. The host switches it on
        in the Sound tab (three at most at once). name: lower-case letters, digits and hyphens.
        create(rate, song) is called when a song starts with the microphones on, on a thread of the listener's own.
        song is {"id", "title", "artist", "singers": the names singing it, "lines": as in lyrics.json ("t", "e",
        "words", and "who" in a duet: 0, 1, or 2 for both), "guide": guide(start, end, part=None), "guide_rate": 44100}.
        guide returns the guide vocal between two song times (seconds) as mono float32 at guide_rate, silence outside
        the song; part=0 or 1 gives that singer's own part in a duet that has one, else the lead.
        It returns an object, or a dict, with hear(mics, pos) and done(). hear gets each block: mics a (frames,
        microphones) float32 copy of every microphone before effects, pos the song's time at its first frame as the
        room hears it (the TV's clock, its sound delay allowed for; tens of milliseconds out on Wi-Fi), None while
        paused. done() is called when the song ends or is stopped, and returns a line to show on the TV and on its
        host card, or None. One that raises, or falls too far behind, is switched off for the rest of the song.
        mix=True (since 0.2.7): hear(mics, pos, mix) also gets the party's sound, a (frames, 2) float32 copy of the song
        as the TV plays it with the voices after every effect, as an output gets it at full volumes."""
        if not NAME.fullmatch(str(name)):
            raise Problem("A listener's name must be lower-case letters, digits and hyphens")
        if not callable(create):
            raise Problem("listener needs a create function")
        self._listeners.append({"name": name, "label": str(label or name)[:30], "tip": str(tip)[:200], "create": create, "mix": mix is True})

    def output(self, name, open, label="", tip=""):
        """Somewhere else the party's sound plays, in the voice mix: another room's speakers, say. The host switches it
        on in the Sound tab (two at most at once), with a volume for the song and one for the voices, and its timing.
        name: lower-case letters, digits and hyphens. open(rate, channels) is called on a thread of the output's own
        while the microphones are on (rate: the voice mix's; channels: 2), and returns an object, or a dict, with
        play(block) and close(). play gets each block of the party's sound, a (frames, 2) float32 copy: the song as the
        TV plays it (its tracks, its sliders, a duet's line by line), as far ahead as the output's timing says, with the
        voices after every effect, each at the output's volume; between songs, the voices alone. It must hand the block
        on quickly (to a ring its own device reads, say): a device of its own has a clock of its own, which drifts from
        the voice mix's. close() is called when it is switched off, the microphones go off, or the add-on is loaded
        again. One that raises, or falls too far behind, is switched off, and the Sound tab says why."""
        if not NAME.fullmatch(str(name)):
            raise Problem("An output's name must be lower-case letters, digits and hyphens")
        if not callable(open):
            raise Problem("output needs an open function")
        self._outputs.append({"name": name, "label": str(label or name)[:30], "tip": str(tip)[:200], "open": open})

    def preset(self, name, amounts):
        """A ready-made mix for the Sound tab's preset list. amounts: {effect: 0 to 100}, with the built-in effects
        rev, echo, retro, bass and treble (those two are flat at 50), and the names of add-ons' effects."""
        self._presets[str(name)[:30]] = {str(k): max(0, min(100, int(v))) for k, v in dict(amounts).items()}

    def on(self, event, function):
        """song_removed(song): the host deleted a song from the library: {"id", "title", "artist"}.
        lists_changed(lists): the host changed their lists under Songs; lists is what opensing.lists() now returns.
        party_started(): the host began a new party: the queue, the singers and what add-ons were showing are
        gone. The moment to clear scores and votes.
        song_started(entry): a song has begun to play. entry is {"qid", "song", "title", "artist", "singer",
        "singer_id"}; singer_id is the singer's guest id, the same as guest["id"] when that guest presses something.
        song_ended(entry): it is over; entry also has "how": "sung" or "skipped".
        break_started(break): a break between songs began: a song ended or was skipped. break is {"id": this break's,
        "next": the song up next, as song_started's entry, or None, "seconds": left before it starts by itself, or None
        when the host starts it}. Once per break: more time, or skipping the song up next, is the same break. Sent again,
        with the same id, to a helper that starts during one, unless music is playing or the host stopped it in that
        break. opensing.break_music plays music in it.
        break_changed(break): another song is up next in the same break, as the host skipped the one before: break is as
        break_started's, with the same id. For something shown or looked up about the next song.
        break_ended(break): the break is over: {"next": the song starting, or None when the host began a new party}.
        singer_joined(singer): someone new is at the party: {"singer", "singer_id"}. A guest joining from their phone,
        or a name the host or a guest added a song for. Not sent when a phone comes back.
        queue_changed(queue): a song was added, removed or moved, or one left the queue to be sung. queue is the songs
        waiting, in order: [{"qid", "song", "title", "artist", "singer"}], without anyone's id. Also sent
        when the helper starts, and it can come again with the same queue.
        song_requested(request): someone asked for a song. request is {"song", "title", "artist", "singer", "by",
        "notes": {field: text}}, with what they filled in for this add-on's request_fields.
        move_answered(answer): a move this add-on asked the host for (move_queue or swap_queue with ask) is over.
        answer is {"qid", "to" or "with", "accepted": True or False, "why": "accepted", "already there", "turned down" or "left the
        queue"}. Only to the add-on that asked; not for one it replaced by asking again for the same song.
        ready(): the helper has started, and opensing.server and opensing.auth are set.
        song_made(song): a song was just made or added on this computer, also one a store supplied. song is
        {"id", "title", "artist", "duration", "lyrics"}, and its files can be read from opensing.server."""
        self._handlers.setdefault(event, []).append(self._timed(event, function))

    def card(self, note="", fields=(), actions=(), status=None, guide=None, steps=(), **newer):
        """The add-on's card, in the Add-ons tab. The app draws it; no code of the add-on runs in the page.
        fields: [{"name", "label", "kind"}], kind being "text" (the usual; with "placeholder"), "secret" (a password),
        "choice" (with "options": ["a", "b"] or [{"value", "label"}]), "switch" (on or off), or "slider" (with
        "min", "max", "step"). run(values) gets text for the first three, True or False, or a number.
        Since 0.2.6 also "folder" (a path, picked in the app: run gets "" or a folder that is there) and "list" (text
        items the host adds and removes: run gets a list of up to LIST_MOST items of up to ITEM_MOST characters, and
        LIST_ROOM characters as the helper sends it). A wrong value is refused under the card before run is called.
        actions: [{"name", "label", "run": function, "primary": True for the main one}]. run(values) gets the
        fields as a dict and returns a line to show, or raises opensing.Problem.
        A field or an action with "advanced": True is kept under an Advanced heading that is closed until the host
        opens it: the manual way, the rarely needed. guide: an https address of instructions, shown as a link.
        steps: how to set it up, a line each, shown as a numbered list under "How to set it up", closed until opened.
        Keep note to a sentence or two on what the add-on does. (What a newer OpenSing's card takes and this one
        doesn't know is left out, so an add-on written for the newer one still loads.)
        status() returns {"text": a line, "values": {field: text}, "hide": [action or field names], "labels": {action: label},
        "attention": {"text": ..., "action": name}}, all optional. attention is shown when OpenSing opens."""
        fields = list(fields)  # once: a generator would be used up by the check below
        for f in fields:  # its values are checked by name, so a folder or a list without one is the add-on's mistake
            if isinstance(f, dict) and f.get("kind") in ("folder", "list") and not (isinstance(f.get("name"), str) and f["name"]):
                raise Problem(f'A "{f["kind"]}" field needs a "name"')
        self._card = {"note": cut(note), "fields": fields, "actions": list(actions), "status": status, "guide": str(guide or ""), "steps": [cut(x) for x in steps]}

    def log(self, text):
        logging.warning("%s: %s", self.title, text)
        if self.built:
            for line in str(text).splitlines() or [""]:
                self._note(line)

    def _note(self, line):
        self._log.append(f"{time.strftime('%H:%M:%S')} {line}"[:200])  # the deque keeps the newest 20

    def _timed(self, part, function):
        """For an add-on being built: the function, timed each time it is called, and its failures kept for its card.
        Only how long it took and the name of what it raised are kept, never what it was given or the error's text
        (which can hold it). One that returns a generator is timed until the generator is done or closed."""
        if not self.built or not callable(function):
            return function

        def through(items, began):
            try:
                return (yield from items)
            except Exception as e:  # not GeneratorExit: closing it early isn't a failure
                self._note(f"{part} failed: {type(e).__name__}")
                raise
            finally:
                self._took[part] = round(time.perf_counter() - began, 3)

        @functools.wraps(function)
        def timed(*args, **kwargs):
            began = time.perf_counter()
            try:
                out = function(*args, **kwargs)
            except Exception as e:
                self._note(f"{part} failed: {type(e).__name__}")
                self._took[part] = round(time.perf_counter() - began, 3)
                raise
            if inspect.isawaitable(out) or inspect.isasyncgen(out):
                return out  # not awaited here, so it has no time to keep
            if inspect.isgenerator(out):  # one already started elsewhere isn't ours to time
                return through(out, began) if inspect.getgeneratorstate(out) == inspect.GEN_CREATED else out
            self._took[part] = round(time.perf_counter() - began, 3)
            return out
        return timed


# "permissions" in addon.json (#166): each one's words, for the host, and the calls that need it. The app has the same
# words (app/addons.mjs). "keychain" is opensing.secrets, "songs" also opensing.server and opensing.auth, and
# "internet" is held to by the add-on's own program (supervisor.py, no_internet).
PERMISSIONS = {
    "internet": (Said("addons.perm.internet"), ()),
    "songs": (Said("addons.perm.songs"), ("songs", "update_song", "keep", "remove", "lists", "set_lists")),
    "party": (Said("addons.perm.party"), ("move_queue", "swap_queue", "request_gate", "join_address")),
    "microphones": (Said("addons.perm.microphones"), ("effect", "mix_effect", "listener", "output", "driver")),
    "keychain": (Said("addons.perm.keychain"), ()),
}


def permissions(about):
    """The permissions an addon.json lists, or None when it has no such field (made before 0.2.8: it has everything)."""
    if about.get("pack") is True or "permissions" not in about:
        return None
    return about["permissions"] if isinstance(about["permissions"], list) else []


def bad_permissions(about):
    """What's wrong with an addon.json's "permissions", or ""."""
    if about.get("pack") is True or "permissions" not in about:
        return ""
    asked = about["permissions"]
    if not isinstance(asked, list) or not all(isinstance(p, str) for p in asked):
        return 'Its "permissions" must be a list, such as ["internet"].'
    unknown = [p for p in asked if p not in PERMISSIONS]
    return Said("addons.unknownPermission", name=unknown[0][:30]) if unknown else ""


def allow(addon, permission):
    """Raises a Problem when an add-on uses what its addon.json doesn't list, and keeps it for its card."""
    if addon.permissions is None or permission in addon.permissions:
        return
    said = Said("addons.refused", what=PERMISSIONS[permission][0], permission=permission)
    addon.refused = said
    if permission not in addon._refusals:  # once for each: refresh() has OpenSing's helper connect again
        addon._refusals.add(permission)
        logging.warning("%s: %s", addon.title, said)
        addon.refresh()  # its card says so now
    raise Problem(said)


def _needs(permission, function, owner=lambda self: self):
    @functools.wraps(function)
    def held(self, *args, **kwargs):
        allow(owner(self), permission)
        return function(self, *args, **kwargs)
    return held


for _permission, (_, _calls) in PERMISSIONS.items():  # here, not in supervisor.py: the voice mix loads add-ons itself
    for _call in _calls:
        setattr(Addon, _call, _needs(_permission, getattr(Addon, _call)))
for _call in ("get", "set", "delete"):
    setattr(Secrets, _call, _needs("keychain", getattr(Secrets, _call), lambda self: self.addon))

# What an add-on's own program may call on its opensing object (supervisor.py): Addon's public methods.
__import__("supervisor").Problem = Problem
__import__("supervisor").METHODS.update(n for n, v in vars(Addon).items() if not n.startswith("_") and callable(v) and n != "Problem")


def folders():
    """Each add-on's folder: those installed, then those loaded from where they are being built. Not the ones off."""
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    found = [p for p in sorted(ROOT.glob("*")) if p.is_dir() and not p.name.startswith(".")] + [  # not one being installed (.name.new)
        Path(p) for p in state.get("local", [])]
    return [p for p in found if (p / "addon.json").is_file()], set(state.get("off", []))


def load_folder(folder, off=(), only=None, again=False):
    """Loads the add-on in one folder, unless it's loaded, off, or not the one wanted. Returns it, or None."""
    try:
        about = json.loads((folder / "addon.json").read_text(encoding="utf-8"))
        name = about.get("name")
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError("its name must be lower-case letters, digits and hyphens")
    except (OSError, ValueError, AttributeError) as e:
        logging.warning("The add-on in %s has no usable addon.json: %s", folder, e)
        return None
    if (name in loaded and not again) or name in off or (only and name != only):
        return None
    # try_out() resolves the folder, but the installed root may still use an alias such as /var on macOS.
    addon = loaded[name] = Addon(folder, about, built=folder.parent.resolve() != ROOT.resolve())
    try:
        if needs_newer(about):
            raise Problem(needs_newer(about))
        if bad_permissions(about):
            raise Problem(bad_permissions(about))
        if about.get("api") != API:
            raise Problem(Said("addons.otherApi", theirs=str(about.get("api"))[:20], ours=API))
        if about.get("pack") is True:
            return pack(addon, about)
        if not (folder / "addon.py").is_file():
            raise Problem('It needs an addon.py, or "pack": true in addon.json')
        addon._texts = texts_of(folder)
        if about.get("libraries") and not libraries.folder(name):  # helper/libraries.py install
            raise Problem(Said("addons.noLibraries"))
        module_name = f"opensing_addon_{name.replace('-', '_')}"
        if SUPERVISED:  # in a program of its own (#164): its setup runs there, and registers here
            import supervisor
            supervisor.Program(addon, folder, module_name).start()
            return addon
        spec = importlib.util.spec_from_file_location(module_name, folder / "addon.py")
        module = importlib.util.module_from_spec(spec)
        sys.path.append(str(folder))  # so the add-on can keep code in files of its own next to addon.py
        if libraries.folder(name):  # its own libraries (#165), after OpenSing's: here OpenSing's win
            sys.path.append(str(libraries.folder(name)))
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        module.setup(addon)
    except Exception as e:
        addon.error = e.args[0] if e.args and isinstance(e.args[0], Said) else str(e)[:200] or type(e).__name__
        forget(addon)
        logging.warning("The %s add-on didn't load: %s", name, e)
    return addon


PIN = re.compile(r"[0-9]{4,12}")


def forget(addon):
    """Drops what an add-on registered: its setup failed, or its program stopped and is started again (#164)."""
    addon._source = addon._store = addon._card = None
    addon._handlers, addon._formats, addon._lyrics, addon._finish, addon._effects, addon._presets = {}, [], [], [], [], {}
    addon._steps = {}
    addon._makers, addon._cards, addon._looks, addon._guest, addon._request, addon._colours, addon._queue = [], [], [], None, [], [], None
    addon._styles, addon._lists, addon._pages, addon._told, addon._language = [], [], {}, {}, None
    addon._host_button, addon._host_card, addon._now, addon._song_button, addon._gate = None, None, None, None, None
    addon._switch, addon._now_on, addon._song_effect, addon._fill = None, None, None, None
    addon._drivers, addon._listeners, addon._outputs = [], [], []


def needs_newer(about):
    """Why this OpenSing can't load it, if addon.json asks for a newer one ("opensing": "0.2.6"), or "".
    The app checks it the same way when it installs one (app/addons.mjs, needsNewer)."""
    if "opensing" not in about:
        return ""
    v = about["opensing"]
    if not isinstance(v, str) or not __import__("re").fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", v):
        return 'Its "opensing" must be a version like 0.2.6.'
    number = lambda x: tuple(int(n) for n in x.split("."))
    return Said("addons.needsNewer", version=v) if number(v) > number(VERSION) else ""


def pack(addon, about):
    """A pack's data, taken as an add-on's code would give it. One that isn't right isn't loaded, with the reason."""
    for name, amounts in list(dict(about.get("presets") or {}).items())[:20]:
        addon.preset(name, amounts)
    for x in list(about.get("lists") or [])[:20]:
        songs = [{"title": str(s["title"])[:150], "artist": str(s.get("artist") or "")[:100]} for s in list(x.get("songs") or [])[:500]
                 if isinstance(s, dict) and str(s.get("title") or "").strip()]
        if not str(x.get("name") or "").strip() or not songs:
            raise Problem('A song list needs a "name", and "songs" of {"title", "artist"}')
        addon._lists.append({"pack": addon.name, "name": str(x["name"])[:40], "songs": songs})
    for card in list(about.get("sound_cards") or [])[:20]:  # the same as opensing.sound_card; the driver stays the voice mix's choice
        if not isinstance(card, dict) or "match" not in card or set(card) - {"match", "inputs", "outputs", "latency", "blocksize", "rate"}:
            raise Problem('A sound card needs a "match", and nothing but "inputs", "outputs", "latency", "blocksize" and "rate" besides')
        addon.sound_card(**card)
    if "language" in about:
        addon._language = language(about["language"])
    return addon


LANGUAGE = re.compile(r"[a-zA-Z0-9]{2,8}(-[a-zA-Z0-9]{1,8}){0,3}")  # src/index.js, isLanguage


def language(x):
    """A language pack's texts, by their keys in public/i18n/en.json (docs/translating.md). The pages read each as words
    only, and show the English for one that is missing or broken."""
    if not isinstance(x, dict) or not isinstance(x.get("code"), str) or not LANGUAGE.fullmatch(x["code"]) or x["code"].lower() in ("en", "en-xa"):
        raise Problem('A language needs a "code", like it or pt-BR. English is OpenSing\'s own')
    texts = {k: w.get("text") if isinstance(w, dict) else w for k, w in x["texts"].items()} if isinstance(x.get("texts"), dict) else {}
    if not str(x.get("name") or "").strip() or not texts:
        raise Problem('A language needs a "name", as its speakers write it, and "texts"')
    if len(texts) > 3000 or not all(isinstance(w, str) and 0 < js_len(w) <= 2000 for w in texts.values()):
        raise Problem("A language can have 3,000 texts, each of 1 to 2,000 characters")
    sent = json.dumps([x["name"], texts], ensure_ascii=False)
    if js_len(sent) > 500_000:
        raise Problem("Its texts are too long: 500,000 characters is the most")
    try:
        sent.encode()
    except UnicodeEncodeError:  # half an emoji: it couldn't be sent
        raise Problem("Its texts have a character that isn't whole") from None
    return {"code": x["code"], "name": str(x["name"]).strip()[:40], "texts": texts, **({"beta": True} if unchecked(x["texts"]) else {})}


def texts_of(folder):
    """An add-on's own texts, {language: {key: text}}, from i18n/en.json and i18n/<language>.json, written as OpenSing's
    are (docs/addons.md, Your words in other languages). A text can be {"text", "note", ...} or only the text."""
    found = {}
    for f in sorted((folder / "i18n").glob("*.json"))[:40]:
        if f.stem != "en" and (not LANGUAGE.fullmatch(f.stem) or f.stem.lower() in ("en", "en-xa")):
            raise Problem(f"i18n/{f.name[:40]}: name it after its language, like it.json or pt-BR.json")
        try:
            all = json.loads(f.read_text(encoding="utf-8"))
            texts = {k: w.get("text") if isinstance(w, dict) else w for k, w in all.items()}
            json.dumps(texts, ensure_ascii=False).encode()  # half an emoji couldn't be sent
        except (OSError, ValueError, AttributeError) as e:
            raise Problem(f"i18n/{f.name}: {e}"[:200]) from None
        bad = [k for k, w in texts.items() if not re.fullmatch(r"\w+(\.\w+)*", k, re.ASCII) or len(k) > 60 or not isinstance(w, str) or not 0 < js_len(w) <= 500]
        if bad or len(texts) > 200:
            raise Problem(f"i18n/{f.name}: " + (f"{bad[0][:60]!r} needs a key like votes.saved, and a text of 1 to 500 characters" if bad else "200 texts at most"))
        found[f.stem] = texts
    if found and "en" not in found:
        raise Problem("i18n needs an en.json: the English is what everyone else sees")
    return {code: {k: w for k, w in texts.items() if k in found["en"]} for code, texts in found.items()}


def unchecked(texts):
    """Whether a language is Beta (#156): an AI wrote some of it, and over a tenth of what OpenSing says hasn't been
    checked by a person, isn't there, or was made from English that has changed since (addons/translate.mjs)."""
    if not any(isinstance(w, dict) and w.get("by") == "ai" for w in texts.values()):
        return False
    print_of = lambda e: hashlib.sha256(f"{e['text']}\n{e.get('note', '')}".encode()).hexdigest()[:8]
    fine = lambda w, e: isinstance(w, dict) and w.get("by") != "ai" and w.get("of", "") in ("", print_of(e))
    english = make.english() or {}
    return 10 * sum(not fine(texts.get(k), e) for k, e in english.items()) > len(english)


LANGUAGES = 40  # at once, as many as the party keeps (src/index.js)


def language_messages():
    """Which languages there are, then the language packs' texts for the party, a message each: first the list, so one
    that is gone makes room for a new one. The first pack with a language has it."""
    found = {}
    for a in list(loaded.values()):
        if a._language:
            found.setdefault(a._language["code"], a._language)
    for code, x in found.items():  # with the add-ons' own texts in that language, as addon.<name>.<key>
        texts = dict(x["texts"])
        for a in list(loaded.values()):
            own = a._texts.get(code) or a._texts.get(code.split("-")[0]) or {}
            more = {**texts, **{f"addon.{a.name}.{k}": w for k, w in own.items()}}
            if len(more) <= 3000 and js_len(json.dumps(more, ensure_ascii=False)) <= 500_000:  # else that add-on stays in English
                texts = more
        found[code] = {**x, "texts": texts}
    return [{"type": "languages", "codes": list(found)[:LANGUAGES]}] + [{"type": "language", **x} for x in list(found.values())[:LANGUAGES]]


PACK_ROOM = 28_000  # characters of the message with packs' song lists, inside the server's 32,000


def pack_lists():
    """The message with the song lists packs bring, sent after hello. They name songs by title and artist, so the
    party matches them to whatever this computer has (src/index.js). What doesn't fit is left out, whole lists from
    the last pack first, and those packs' cards say so."""
    lists, room = [x for a in loaded.values() for x in a._lists], PACK_ROOM - len(json.dumps({"type": "packLists", "lists": []}))
    kept = 0
    while kept < len(lists) and room >= len(json.dumps(lists[kept])) + (2 if kept else 0):  # json.dumps puts ", " between
        room -= len(json.dumps(lists[kept])) + (2 if kept else 0)
        kept += 1
    for a in loaded.values():
        a._left_out = sum(x["pack"] == a.name for x in lists[kept:])
    return {"type": "packLists", "lists": lists[:kept]}


@contextlib.contextmanager
def loading_all():
    """Holds the add-ons still while they load. Events an add-on sends from its setup are sent once the outermost
    load has finished, to every add-on, outside the lock. The add-ons to tell "ready" are chosen before the lock
    is let go, so a reload straight after can't take them, and what they keep, away."""
    global busy
    with loading:
        busy += 1
        try:
            yield
        finally:
            busy -= 1
            todo, fresh = ([], []) if busy else (held[:], claim())
            del held[:len(todo)]
    for event, args in todo:
        emit(event, *args)
    make_ready(fresh)


def load(only=None):
    """Loads the add-ons that aren't loaded yet. Returns them all, by name."""
    found, off = folders()
    with loading_all():
        for folder in found:
            load_folder(folder, off, only)
    return loaded


def signature(settings=False):
    """Changes whenever a file of any add-on does (and, if asked, any add-on's saved settings): the helper and the
    voice mix look at it every second, and load the add-ons again when it has changed."""
    found, off = folders()
    files = [p for folder in found for p in [*folder.iterdir(), *(folder / "i18n").glob("*.json")] if p.is_file()]
    if settings:
        files += list((make.DATA / "addon-settings").glob("*.json"))
    seen = []
    for p in files:
        try:
            seen.append((str(p), p.stat().st_mtime_ns, p.stat().st_size))
        except OSError:  # being written at this moment: the next look sees it
            pass
    return sorted(seen) + sorted(off)  # and which are switched off, so switching one is seen even while a song is made


def reload():
    """Loads every add-on afresh, from its files as they are now. What the old ones registered is dropped. A thread
    an old one started carries on, so it should watch opensing.closed and stop when that is True."""
    found, _ = folders()
    with loading_all():
        for a in loaded.values():
            a.closed = True
            if getattr(a, "_program", None):  # its own program (#164) stops with it
                a._program.stop()
        for name, module in list(sys.modules.items()):  # the add-ons' own code, so it is read again
            file = getattr(module, "__file__", None)
            if name.startswith("opensing_addon_") or (file and any(Path(file).parent == folder for folder in found)):
                del sys.modules[name]
        loaded.clear()
        load()
    return loaded


def reload_one(name):
    """Loads one add-on afresh, for its new settings, and leaves the others alone. It keeps its place among them."""
    off = folders()[1]
    with loading_all():
        old = loaded.get(name)
        if not old:
            return
        old.closed = True
        if getattr(old, "_program", None):
            old._program.stop()
        load_folder(old.folder, off, again=True)


def sources():
    return [a._source for a in loaded.values() if a._source]


def stores():
    return any(a._store for a in loaded.values())


def find(query):
    """Songs from every add-on's store, each with "store": its add-on's title, so Add a song can say where it's from."""
    items = []
    for a in loaded.values():
        if a._store:
            try:
                items += [{**x, "store": a.title} if isinstance(x, dict) else x for x in a._store["find"](query) or []]
            except Exception as e:
                logging.warning("%s: its search failed: %s", a.title, e)
    return items


BROWSE_PAGE = 50  # songs of a store's page shown, at most
BROWSE_ROOM = 30_000  # characters of a page's songs as sent, inside the 32,000 a message to the party may have


def browsable():
    """The stores that can be browsed a page at a time, for Add a song: [{"id": the add-on's name, "title"}]."""
    return [{"id": a.name, "title": a.title} for a in loaded.values() if a._store and a._store.get("browse")]


def browse(name, page):
    """A page of one add-on's store: (its songs, whether there's another page, words for the host if it failed).
    A song without an id OpenSing can use, or a title, is left out; names are cut to what the party keeps. A page too
    long to send loses songs from its end and says there's more: those songs are skipped, as Next asks for the next page."""
    a = loaded.get(name)
    if not (a and a._store and a._store.get("browse")):
        return [], False, Said("addon.noStore")
    try:
        got = a._store["browse"](page)
    except Problem as e:
        return [], False, cut(e, 200)
    except Exception as e:
        logging.warning("%s: its browse failed: %s", a.title, e)
        return [], False, Said("addon.storeBroken", addon=a.title)
    items, more = (got.get("items"), got.get("more") is True) if isinstance(got, dict) else (got, False)
    items = [{"id": x["id"], "title": x["title"].strip()[:150], "artist": str(x.get("artist") or "").strip()[:100],
              "duration": x.get("duration") if isinstance(x.get("duration"), (int, float)) else 0, "kind": str(x.get("kind") or "audio")[:30]}
             for x in items if isinstance(x, dict) and isinstance(x.get("id"), str) and SONG_ID.fullmatch(x["id"])
             and isinstance(x.get("title"), str) and x["title"].strip()][:BROWSE_PAGE] if isinstance(items, list) else []
    while len(json.dumps(items)) > BROWSE_ROOM:  # as the helper sends it: json.dumps, so other scripts count six times
        items.pop()
        more = True
    return items, more, ""


def fetch(song, folder, progress):
    """The first store that has this song supplies its files. None if no store has it."""
    for a in loaded.values():
        if a._store:
            try:
                ready = a._store["fetch"](song, folder, progress)
            except Problem:  # the store has it but can't hand it over: the host is told why, in its words
                raise
            except Exception as e:
                logging.warning("%s: couldn't supply %s: %s", a.title, song, e)
                continue
            if ready:
                return ready
    return None


def original(song, folder):
    """A song's original recording, from the first store that keeps it: its path in folder, or None."""
    for a in loaded.values():
        if a._store and a._store.get("original"):
            try:
                path = a._store["original"](song, folder)
            except Exception as e:
                logging.warning("%s: couldn't supply the original of %s: %s", a.title, song, e)
                continue
            if path:
                return Path(path)
    return None


def formats():
    """Every kind of file add-ons can read, by extension. The first add-on to name an extension has it."""
    found = {}
    for a in loaded.values():
        for f in a._formats:
            for ext in f["extensions"]:
                found.setdefault(ext, f)
    return found


def lyrics(song):
    """A song's words from the first add-on that has them, as text; or None."""
    for a in loaded.values():
        for find in a._lyrics:
            try:
                words = find(song)
            except Exception as e:
                logging.warning("%s: couldn't look for the words: %s", a.title, e)
                continue
            if isinstance(words, str) and words.strip():
                return words
    return None


def finish(folder, song):
    """Every add-on's last step, in turn. One that fails is skipped; the song is saved as it is by then."""
    for a in loaded.values():
        for function in a._finish:
            try:
                function(folder, song)
            except Exception as e:
                logging.warning("%s: its last step failed: %s", a.title, e)


def patience(a, late):
    """How long to wait for an add-on's answer: hardly, for the hello, if it is among those that already had their time to wake."""
    return 0.2 if a in late else 8


def answered(ask, seconds=8):
    """What an add-on answers to a question OpenSing asks while it says hello to the party (is your maker ready? how
    is your card?), without letting a slow answer hold the helper up: a keychain that puts a question on the screen
    can take as long as the host does. One that hasn't answered in time is asked again when it has."""
    import threading
    got = {}

    def work():
        try:
            got["value"] = ask()
        except Exception as e:
            got["error"] = e
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        threading.Thread(target=lambda: (t.join(), outbox and outbox({"type": "refresh"})), daemon=True).start()
        raise TimeoutError(Said("addons.waiting"))
    if "error" in got:
        raise got["error"]
    return got["value"]


def maker_list(late=()):
    """For admin: each maker, and whether it can be used now."""
    found = []
    for name, m in makers().items():
        try:
            said = answered(m["ready"], min((patience(a, late) for a in loaded.values() if m in a._makers), default=8)) if m["ready"] else True
        except Exception as e:
            said = why(e, "addons.maker.unknown")
        found.append({"id": name, "label": m["label"], "ready": said is True, "why": "" if said is True else ours(said if isinstance(said, Said) else str(said or "")[:120] or Said("addons.maker.notReady"))})
    return found


def making_steps():
    """The steps of making a song that add-ons do instead of OpenSing: {name: (the add-on's title, function)}. The
    first add-on to do a step has it."""
    found = {}
    for a in loaded.values():
        for name, function in a._steps.items():
            found.setdefault(name, (a.title, function))
    return found


def makers():
    """Every place add-ons can make songs, by id. The first add-on to use an id has it."""
    found = {}
    for a in loaded.values():
        for m in a._makers:
            found.setdefault(m["id"], m)
    return found


def host_buttons():
    return [{"id": name, "label": a._host_button["label"]} for name, a in loaded.items() if a._host_button]


def host_cards():
    return [{"id": name, "title": a._host_card["title"], "note": a._host_card["note"],
             "fields": fields_of(a._host_card["fields"]),
             "actions": fields_of(a._host_card["actions"], ("name", "label", "primary", "switch", "active")),
             **({"on": a._switch} if a._switch else {})}
            for name, a in loaded.items() if a._host_card]


def host_run(name, action, values, entry):
    """The host pressed an add-on's button: on a song in the queue (entry), or on its host card (action, values)."""
    addon = loaded.get(name)
    todo = None
    if addon and entry:
        todo = addon._host_button and (lambda: addon._host_button["run"](entry))
    elif addon and addon._host_card:
        act = next((x for x in addon._host_card["actions"] if x["name"] == action), None)
        if act and act.get("switch") in ("on", "off"):
            def todo():
                with addon._pressing:   # its side is shown only once its run has worked, one press at a time
                    said = act["run"](values)
                    addon.show("switch", act["switch"])
                    return said
        else:
            todo = act and (lambda: act["run"](values))
    if not todo:
        return False, Said("addon.gone")
    try:
        return True, cut(todo() or "", 300) or Said("addon.done")
    except Problem as e:
        return False, cut(e, 300)
    except Exception as e:
        logging.warning("%s: the host's press failed: %s", addon.title, e)
        if TRY:
            faulted.append(f"it failed: {e!r}")
        return False, Said("addon.failed")


def now_buttons():
    return [{"id": name, "title": a._now["title"], "labels": a._now["labels"], **({"on": a._now_on} if a._now_on is not None else {})}
            for name, a in loaded.items() if a._now]


def now_run(name, entry, guest, choice):
    """A guest chose one of an add-on's buttons on the song being sung."""
    addon = loaded.get(name)
    if not addon or not addon._now or choice not in [c["value"] for c in addon._now["labels"]]:
        if TRY:
            faulted.append(f"it has no choice {choice!r}")
        return False, Said("addon.gone")
    try:
        return True, cut(addon._now["run"](entry, guest, choice) or "", 300) or Said("addon.done")
    except Problem as e:
        return False, cut(e, 300)
    except Exception as e:
        logging.warning("%s: a guest's choice on the song failed: %s", addon.title, e)
        if TRY:
            faulted.append(f"it failed: {e!r}")
        return False, Said("addon.failed")


def song_buttons():
    return [{"id": name, "label": a._song_button["label"], "guests": a._song_button["guests"]} for name, a in loaded.items() if a._song_button]


def song_run(name, song, guest):
    """Someone pressed an add-on's button on a saved song: the host (guest None) or a guest, if it lets them."""
    addon = loaded.get(name)
    if not addon or not addon._song_button or (guest is not None and not addon._song_button["guests"]):
        return False, Said("addon.gone")
    try:
        return True, cut(addon._song_button["run"](song, guest) or "", 300) or Said("addon.done")
    except Problem as e:
        return False, cut(e, 300)
    except Exception as e:
        logging.warning("%s: a press on a saved song failed: %s", addon.title, e)
        if TRY:
            faulted.append(f"it failed: {e!r}")
        return False, Said("addon.failed")


def song_effects():
    """For the hello: the first three add-ons' effects on one song, each {"id", "label", "choices", "version"}."""
    return [{"id": name, "label": a._song_effect["label"], "choices": a._song_effect["choices"], "version": a.version}
            for name, a in loaded.items() if a._song_effect][:3]


def song_effect(name):
    """The render function of an add-on's effect on one song, or None if it has none now (switched off since)."""
    addon = loaded.get(name)
    return addon._song_effect["render"] if addon and addon._song_effect else None


def queue_buttons():
    return [{"id": name, "label": a._queue["label"]} for name, a in loaded.items() if a._queue]


def queue_run(name, entry, guest):
    """A guest pressed an add-on's button on a song in the queue. Returns (whether it worked, the line to show)."""
    addon = loaded.get(name)
    if not addon or not addon._queue:
        return False, Said("addon.gone")
    try:
        return guest_answer(addon, addon._queue["run"](entry, guest))
    except Problem as e:
        return False, cut(e, 300)
    except Exception as e:
        logging.warning("%s: a guest's press on the queue failed: %s", addon.title, e)
        if TRY:
            faulted.append(f"it failed: {e!r}")
        return False, Said("addon.failed")


def request_fields():
    """What add-ons ask for with a song request. A field's name is prefixed with its add-on's, so two can't clash."""
    return [{"name": f"{name}.{f['name']}", **fields_of([f], ("label", "placeholder", "kind", "options"))[0], **({"fill": True} if a._fill else {})}
            for name, a in loaded.items() for f in a._request if isinstance(f.get("name"), str)]


def fill_fields(request, guest, seconds=FILL_SECONDS):
    """What add-ons fill in for this singer and song: {field: text}, named as request_fields() has them, only for
    their own fields, and a choice only if it is one."""
    with loading:
        asked = [(name, a, a._filling, functools.partial(a._fill, dict(request), dict(guest))) for name, a in loaded.items() if a._fill]
    said, out = at_once(asked, seconds), {}
    for name, a, _, _ in asked:
        got = said.get(name, TimeoutError)
        if not isinstance(got, dict) and got is not None:
            what = "it didn't answer in time" if got is TimeoutError else f"{got!r}"
            logging.warning("%s: its request fields weren't filled in: %s", a.title, what)
            if TRY:
                faulted.append(f"nothing would be filled in: {what}")
            continue
        for f in fields_of(a._request, ("name", "kind", "options")):
            value = (got or {}).get(f.get("name"))
            text = tidy(value, 200) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""
            if text and (f.get("kind") != "choice" or text in [str(o["value"] if isinstance(o, dict) else o) for o in f.get("options") or []]):
                out[f"{name}.{f['name']}"] = str(text)
            elif text and TRY:
                faulted.append(f"{f['name']} has no choice {text!r}")
    return out


def colours():
    return [c for a in loaded.values() for c in a._colours]


def requested(request):
    """A guest asked for a song. Each add-on is told, with only what was filled in for its own fields."""
    notes = request.get("notes") or {}
    with loading:  # not while the add-ons are loading again; the handlers run after
        now = [(a, ({**request, "notes": {k.split(".", 1)[1]: v for k, v in notes.items() if k.startswith(f"{name}.")}},)) for name, a in loaded.items()]
        now = [(a, args) for a, args in now if not hold_back(a, "song_requested", args)]
    for a, args in now:
        tell(a, "song_requested", args)


def move_answered(name, answer):
    """A move an add-on asked the host for is over (move_queue with ask): only that add-on is told."""
    with loading:
        a = loaded.get(name)
        if not a or hold_back(a, "move_answered", (answer,)):
            return
    tell(a, "move_answered", (answer,))


def gates():
    return [name for name, a in loaded.items() if a._gate]


def at_once(asked, seconds):
    """Asks several add-ons at the same time: asked is [(name, addon, its calls under way, function)]. Returns {name:
    what it answered, or the exception it raised}, without those that took longer than seconds."""
    said, now = {}, time.monotonic()

    def ask(name, under_way, function):
        try:
            said[name] = function()
        except Exception as e:
            said[name] = e
        finally:
            with deciding:
                under_way.remove(now)
    # One still busy with a question from longer ago than its time limit is stuck: it isn't asked again until it
    # returns, and counts as not answering, so a stuck one holds a few threads, not one per question.
    # ponytail: those threads stay until it returns; a sandbox (#86) would stop it
    threads = []
    with deciding:
        for name, _, under_way, function in asked:
            if any(now - began > seconds for began in under_way):
                continue
            under_way.append(now)
            threads.append(threading.Thread(target=ask, args=(name, under_way, function), daemon=True))
    for t in threads:
        t.start()
    end = now + seconds
    for t in threads:
        t.join(max(0, end - time.monotonic()))
    return dict(said)


def gate_answer(request, party, seconds=GATE_SECONDS, expected=()):
    """Every add-on's request gate, all at once, within seconds. Returns (answer, reason, note): "no" with the first
    reason given, else "host" if any said so or couldn't answer (note says which, for the host: a list), else "in"."""
    notes = request.get("notes") or {}
    with loading:  # each is told only what was filled in for its own fields, as song_requested
        asked = [(name, a, a._deciding, functools.partial(a._gate, {**request, "notes": {k.split(".", 1)[1]: v for k, v in notes.items() if k.startswith(f"{name}.")}}, copy.deepcopy(party)))
                 for name, a in loaded.items() if a._gate]
        gone = [getattr(loaded.get(n), "title", n) for n in expected if not getattr(loaded.get(n), "_gate", None)]
    said = at_once(asked, seconds)
    # One the party was told of, that didn't load again after a save, isn't a yes.
    no, host, why = "", bool(gone), [Said("gate.failed", names=x) for x in gone]
    for name, a, _, _ in asked:
        got = said.get(name, TimeoutError)
        if isinstance(got, str) and got in ("in", "host"):
            host = host or got == "host"
            why += [Said("gate.asked", names=a.title)] if got == "host" else []
            continue
        reason = tidy(got[1], 200) if isinstance(got, (tuple, list)) and len(got) == 2 and got[0] == "no" and isinstance(got[1], str) else ""
        if reason:
            no = no or reason
            continue
        host = True
        why.append(Said("gate.late", names=a.title) if got is TimeoutError else Said("gate.failed", names=a.title) if isinstance(got, Exception) else Said("gate.unknown", names=a.title))
        if isinstance(got, Exception):
            logging.warning("%s: its request gate failed: %s", a.title, got)
        if TRY:
            faulted.append(why[-1] + (f": {got!r}" if got is not TimeoutError else ""))
    if no:
        return "no", no, []
    return ("host" if host else "in"), "", why


def pin_of(a, seconds=8):
    """The PIN of an add-on's guest card: digits, "" for none, or None if it can't say (the card stays closed)."""
    pin = given = a._guest.get("pin")
    try:
        pin = answered(pin, seconds) if callable(pin) else pin
    except Exception as e:
        logging.warning("%s: its guest card's PIN: %s", a.title, e)
        if TRY:
            faulted.append(f"its PIN failed, so the card would stay closed: {e!r}")
        return None
    if given is None or pin == "":
        return ""
    if PIN.fullmatch(str(pin)):
        return str(pin)
    if TRY and pin is not None:  # None: it has none to give yet
        faulted.append("its PIN isn't 4 to 12 digits, so the card would stay closed")
    return None


def pin_mark(a, pin):
    """Which PIN a card has now, without saying it: the party keeps this with each guest who typed it, so another PIN
    closes the card again. Made with the host key, so trying every PIN against it is no use."""
    return hmac.new(json.dumps(a.auth, sort_keys=True).encode(), f"{a.name} {pin}".encode(), "sha256").hexdigest()[:24]


def guest_open(name, typed):
    """A guest typed a card's PIN. Returns its mark if it is right, else ""."""
    a = loaded.get(name)
    pin = pin_of(a) if a and a._guest else None
    return pin_mark(a, pin) if pin and hmac.compare_digest(pin.encode(), str(typed).encode()) else ""


def guest_cards(late=()):
    """What add-ons put on the guests' phones: only what a page needs to draw each card. pin: which PIN it has now."""
    def lock(a):
        pin = pin_of(a, patience(a, late))  # in the hello; a guest who typed it waits for a program that wakes
        return {} if pin == "" else {"pin": pin_mark(a, pin)}
    return [{"id": name, "title": a._guest["title"], "note": a._guest["note"],
             "fields": fields_of(a._guest["fields"]),
             "actions": fields_of(a._guest["actions"], ("name", "label", "primary")), **lock(a)}
            for name, a in loaded.items() if a._guest]


def check_skip():
    """banana-skip with a pretend Stripe: one payment moves one song once, and nothing moves without one."""
    import types
    from unittest import mock
    spec = importlib.util.spec_from_file_location("opensing_check_skip", Path(__file__).resolve().parent.parent / "addons" / "banana-skip" / "addon.py")
    skip = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(skip)
    skip.EVERY = 0.01
    sessions, moved, told, on, parts, keys, down = {}, [], [], {}, {}, {}, []

    class Kept(dict):  # as opensing.settings and opensing.party: a copy, as from a file
        def set(self, key, value):
            self[key] = json.loads(json.dumps(value))

        def get(self, key, other=None):
            return json.loads(json.dumps(dict.get(self, key, other)))

    def stripe(method, url, data=None, auth=None, timeout=None):
        assert auth[0] == "sk_test_1" and url.startswith("https://api.stripe.com/v1/checkout/sessions")
        if down and down != ["early"]:
            raise OSError("no internet")
        sid = url.split("/")[6] if url.count("/") > 5 else f"cs_test_{len(sessions)}"
        if method == "POST" and url.endswith("/expire"):
            sessions[sid]["status"] = "expired"
        elif method == "POST":
            sessions[sid] = {"id": sid, "url": f"https://checkout.stripe.com/c/pay/{sid}", "status": "open", "payment_status": "unpaid", "livemode": bool(keys.get("live")), "data": data}
        def ok():
            if sid not in sessions:  # another account's
                e = OSError("404")
                e.response = types.SimpleNamespace(status_code=404)
                raise e
        return types.SimpleNamespace(raise_for_status=ok, json=lambda: dict(sessions[sid]))

    def move(qid, to, ask=False):
        if "early" in down:
            raise Problem("This add-on isn't on.")
        moved.append((qid, to, ask))
    settings, party = Kept(), Kept()

    def start():
        on.clear()
        skip.setup(types.SimpleNamespace(settings=settings, party=party, Problem=Problem, secrets=Kept() if not keys else types.SimpleNamespace(get=lambda k: keys.get(k, ""), set=keys.__setitem__),
            log=lambda t: None, show=lambda where, text: told.append(text), move_queue=move, on=on.__setitem__, queue_button=lambda label, run: parts.update(press=run),
            host_card=lambda *a, **k: None, card=lambda **k: parts.update(save=k["actions"][0]["run"], status=k["status"])))
    song = lambda qid, who="g1": {"qid": qid, "title": f"Song {qid}", "singer": "Ann", "singer_id": who}
    press = lambda qid: parts["press"](song(qid), {"id": "g1", "name": "Ann"})
    waiting = lambda *qids: on["queue_changed"]([{"qid": q} for q in qids])

    def refused(run, words):
        try:
            run()
        except Problem as e:
            assert words in str(e), e
        else:
            raise AssertionError(words)

    def until(good, why):
        end = time.monotonic() + 5
        while not good():
            assert time.monotonic() < end, (why, moved, told, sessions)
            time.sleep(0.01)
    asks = json.loads((Path(skip.__file__).parent / "addon.json").read_text(encoding="utf-8"))["permissions"]
    assert set(asks) == {"internet", "party", "keychain"}, "what it uses here without being held to it"
    with mock.patch("requests.request", stripe):
        start()
        refused(lambda: press(2), "hasn't set this up")
        keys["key"] = ""
        start()
        refused(lambda: parts["save"]({"key": "sk_live_1", "price": "1"}), "test key only")
        refused(lambda: parts["save"]({"key": "sk_test_1", "price": "0.1"}), "from 0.50")
        assert not keys["key"] and parts["save"]({"key": "sk_test_1", "price": "1,50", "currency": "gbp"}) == "Saved. A skip costs 1.50 GBP, in test money."
        waiting(1, 2, 3, 4)
        refused(lambda: parts["press"](song(2, "g2"), {"id": "g1"}), "your own song")
        assert "next already" in press(1) and not sessions
        a = press(2)
        assert a["link"].startswith("https://checkout.stripe.com/") and "1.50 GBP" in a["text"] and press(2) == a and len(sessions) == 1, "pressed twice: one payment"
        parts["save"]({"price": "5", "currency": "eur"})
        assert press(2) == a, "its page says the price from before, and so does the phone"
        assert sessions["cs_test_0"]["data"]["line_items[0][price_data][unit_amount]"] == 150
        time.sleep(0.1)
        assert not moved, "not paid: nothing moves"
        sessions["cs_test_0"]["payment_status"] = "paid"
        until(lambda: not party.get("payments"), "paid")
        time.sleep(0.1)
        assert moved == [(2, 0, False)] and "Ann paid" in told[-1], "once"
        down.append(1)
        refused(lambda: press(3), "can't be reached")
        down.clear()
        press(3)
        waiting(1, 2, 4)  # its song was taken out: its page is closed
        until(lambda: sessions["cs_test_1"]["status"] == "expired" and not party.get("payments"), "closed")
        waiting(1, 3, 4)
        press(3)
        waiting(3, 4)  # it is next up by itself: nothing left to pay for
        until(lambda: not party.get("payments"), "closed as well")
        assert list(sessions.values())[-1]["status"] == "expired", "at Stripe too"
        waiting(1, 2, 4)
        press(4)
        last = list(sessions)[-1]
        on["party_started"]()  # paid in the last seconds of a party that is over
        sessions[last]["payment_status"] = "paid"
        until(lambda: "Refund it in Stripe" in told[-1] or sessions[last]["status"] == "expired", "an old party's")
        until(lambda: not party.get("payments"), "forgotten")
        settings.set("ask", True)
        party.set("payments", {"cs_test_9": {"qid": 5, "title": "T", "singer": "Bob", "url": "", "paid": True}, "cs_test_8": {"qid": 404, "title": "Gone", "singer": "Cat", "url": "", "paid": True}})
        start()
        down.append("early")
        on["ready"]()  # it stopped between the payment and the move
        time.sleep(0.1)
        assert len(party.get("payments")) == 2 and len(moved) == 1, "the queue isn't known yet: nothing is lost"
        waiting(1, 5)
        until(lambda: len(party.get("payments")) == 1 and any("Cat paid for Gone, but it has left" in t for t in told), "one has left")
        time.sleep(0.1)
        assert len(moved) == 1 and party.get("payments"), "a move that fails is tried again"
        down.clear()
        until(lambda: len(moved) == 2, "after a restart")
        time.sleep(0.1)
        assert moved[1:] == [(5, 0, True)] and "last word" in press(5), "the host is asked once, and it isn't paid twice"
        on["move_answered"]({"qid": 5, "to": 1, "accepted": True, "why": "accepted"})  # but another song got ahead meanwhile
        until(lambda: not party.get("payments"), "accepted")
        assert moved.pop() == (5, 0, False), "the host agreed: it goes first, without asking again"
        party.set("payments", {"cs_test_9": {"qid": 5, "title": "T", "singer": "Bob", "url": "", "price": "1", "paid": True}})
        start()
        on["ready"]()
        waiting(1, 5)
        until(lambda: moved[2:] == [(5, 0, True)], "asked")
        skip.AGAIN = 0
        until(lambda: len(moved) > 3, "no answer came: asked again")
        skip.AGAIN = 600
        time.sleep(0.05)
        on["move_answered"]({"qid": 5, "to": 0, "accepted": False, "why": "turned down"})
        assert not party.get("payments") and "Bob paid for T, but you turned it down" in told[-1]
        settings.set("ask", False)
        party.set("payments", {"cs_other": {"qid": 5, "title": "T", "singer": "Bob", "url": "", "price": "1", "paid": False}})
        start()
        on["ready"]()
        until(lambda: not party.get("payments"), "another account's")
        assert "another Stripe account" in told[-1]
        keys["live"] = "yes"
        refused(lambda: press(4), "can't be reached")  # Stripe says it's real money: not used
        assert not party.get("payments")


def guest_answer(addon, said):
    """What a guest is told after a press: (True, the line), and the link to open if the add-on gave one."""
    if not isinstance(said, dict):
        return True, cut(said or "", 300) or Said("addon.done")
    from urllib.parse import urlsplit
    link, text = said.get("link"), cut(said.get("text") or "", 300)
    if not link:
        return True, text or Said("addon.done")
    if addon.permissions is not None and "internet" not in addon.permissions:
        raise ValueError('a link for a guest needs "internet" in its permissions')
    at = urlsplit(link) if isinstance(link, str) and len(link) <= 2000 and link.isascii() and link.isprintable() and " " not in link else None
    if not at or at.scheme != "https" or not at.hostname or "@" in at.netloc or "\\" in link:
        raise ValueError("a link for a guest must be a whole https address, at most 2,000 characters")
    return True, text or Said("addon.done"), link


def guest_run(name, action, values, guest):
    """A guest pressed a button on an add-on's card. Returns (whether it worked, the line to show them), and a link if there is one."""
    addon = loaded.get(name)
    todo = next((x["run"] for x in (addon._guest or {}).get("actions", []) if x["name"] == action), None) if addon else None
    if not todo:
        return False, Said("addon.gone")
    try:
        return guest_answer(addon, todo(values, guest))
    except Problem as e:
        return False, cut(e, 300)
    except Exception as e:
        logging.warning("%s: a guest's %s failed: %s", addon.title, action, e)
        if TRY:
            faulted.append(f"it failed: {e!r}")
        return False, Said("addon.failed")


def js_len(text):
    """How long the party and the pages count a text to be: an emoji is two."""
    return len(text) + sum(ord(c) > 0xFFFF for c in text)


def nested(value):
    """How deep lists and dicts go in it."""
    inside = value.values() if isinstance(value, dict) else value if isinstance(value, (list, tuple)) else None
    return 0 if inside is None else 1 + max(map(nested, inside), default=0)


def page_messages():
    """Add-ons' own pages for the party: each page in a message of its own, then which are on. v changes with the
    page, so one that is open is loaded again only then."""
    pages = [{"id": name, "where": where, "title": p["title"], "from": a.title, "height": p["height"], "html": p["html"],
              "internet": a.permissions is None or "internet" in a.permissions}
             for name, a in loaded.items() for where, p in a._pages.items()]
    v = lambda p: hashlib.sha256(f"{p['internet']}{p['html']}".encode()).hexdigest()[:12]
    return [{"type": "page", "v": v(p), **{k: p[k] for k in ("id", "where", "html", "internet")}} for p in pages] \
        + [{"type": "pages", "pages": [{"v": v(p), **{k: p[k] for k in ("id", "where", "title", "from", "height")}} for p in pages]}]


def page_news():
    """What each page was last told (before the helper was connected, or while it wasn't), sent again after page_messages.
    Asked for once those are sent, so nothing newer is lost; again: the party keeps what it has that is newer."""
    return [{"type": "pageData", "again": True, "addon": name, "where": w, "data": data}
            for name, a in list(loaded.items()) for w, data in list(a._told.items()) if w in a._pages]


def page_run(name, where, data, guest):
    """An add-on's own page sent something: a guest's, or the host's (guest None). Returns (whether it worked, the answer)."""
    addon = loaded.get(name)
    run = (addon._pages.get(where) or {}).get("run") if addon else None
    if not run:
        return False, Said("page.nobody")
    try:
        said = run(data, guest)
        if len(json.dumps(said)) > 24_000:
            raise ValueError("its answer is too long")
        return True, said
    except Problem as e:
        return False, cut(e, 300)
    except Exception as e:
        logging.warning("%s: its page's message failed: %s", addon.title, e)
        if TRY:
            faulted.append(f"it failed: {e!r}")
        return False, Said("addon.failed")


TRY = False  # under `try`, what would be shown is printed and nothing waits
faulted = []  # under `try`, a press that failed or was never there, as opposed to a refusal with opensing.Problem


def worn():
    """What the TV wears, as the party is told: the first look, with every add-on's tv_css after it."""
    look = next(iter(looks()), None)
    more = [(name, css) for name, a in loaded.items() for css in a._styles]
    if not look and not more:
        return []
    look = look or {"id": more[0][0], "from": loaded[more[0][0]].title, "css": "", "logo": ""}
    return [{**look, "css": "\n".join([look["css"], *(css for _, css in more)])}]


def looks():
    """The looks add-ons bring for the TV page, in the order they were loaded. The TV wears the first."""
    return [look for a in loaded.values() for look in a._looks]


def sound_cards():
    """Every sound card layout add-ons know, in the order they were loaded. The first that matches a card is used."""
    return [c for a in loaded.values() for c in a._cards]


def drivers():
    """Every sound device add-ons open themselves, by name. The first add-on to use a name has it."""
    found = {}
    for a in loaded.values():
        for d in a._drivers:
            found.setdefault(d["name"], d)
    return found


def effects(mix=False):
    """Every effect add-ons offer, as {"id", "label", "tip", "create"}: on each microphone, or with mix=True on the whole
    mix. The first add-on to use a name has it."""
    found = {}
    for a in loaded.values():
        for e in a._effects:
            if e["mix"] == mix:
                found.setdefault(e["name"], {"id": f"{'mix' if mix else 'fx'}-{e['name']}", "label": e["label"], "tip": e["tip"], "create": e["create"],
                                             "song": e.get("song", False)})
    return list(found.values())


def listeners():
    """Every listener add-ons offer, as {"id", "addon", "label", "tip", "create"}. The first add-on to use a name has it."""
    found = {}
    for a in loaded.values():
        for e in a._listeners:
            found.setdefault(e["name"], {"id": f"ear-{e['name']}", "addon": a.name, "label": e["label"], "tip": e["tip"], "create": e["create"],
                                         "mix": e.get("mix", False)})
    return list(found.values())


def outputs():
    """Every output add-ons offer, as {"id", "addon", "label", "tip", "open"}. The first add-on to use a name has it."""
    found = {}
    for a in loaded.values():
        for e in a._outputs:
            found.setdefault(e["name"], {"id": f"out-{e['name']}", "addon": a.name, "label": e["label"], "tip": e["tip"], "open": e["open"]})
    return list(found.values())


GUIDE_RATE = 44100  # the guide vocal's rate, as listeners and effects with song=True get it


def song_for(details, guides):
    """The song as listeners and effects with song=True get it: details ({"id", "title", "artist", "singers", "lines"})
    with guide(start, end, part=None) and guide_rate. guides: {"lead", and "lead1", "lead2" in a duet that has them}, each
    mono float32 at GUIDE_RATE, in memory, so guide() only slices: it is quick enough for the sound card's callback."""
    import numpy as np

    def guide(start, end, part=None):
        track = (guides.get(f"lead{part + 1}") if part in (0, 1) else None)
        track = guides.get("lead") if track is None else track
        first, n = int(round(float(start) * GUIDE_RATE)), int(round((float(end) - float(start)) * GUIDE_RATE))
        out = np.zeros(max(0, min(n, 15 * 60 * GUIDE_RATE)), np.float32)  # 15 minutes at most: a mistake, not a song
        if track is None or not len(out):
            return out
        a, b = max(0, first), min(len(track), first + len(out))
        if a < b:
            out[a - first:b - first] = track[a:b]
        return out
    return {**details, "guide": guide, "guide_rate": GUIDE_RATE}


def presets():
    """Add-ons' ready-made mixes, with their effects' names turned into the ids the Sound tab uses."""
    own, found = {e["id"][3:] for e in effects()}, {}
    for a in loaded.values():
        for name, amounts in a._presets.items():
            found.setdefault(name, {(f"fx-{k}" if k in own else k): v for k, v in amounts.items()})
    return found


lists_now = []  # the host's own lists, as the party last said them (opensing.lists())


def tell(a, event, args):
    for function in a._handlers.get(event, []):
        try:
            function(*copy.deepcopy(args))  # a copy each, so one add-on changing what it was given can't change it for the next
        except Exception as e:
            logging.warning("%s: %s failed: %s", a.title, event, e)


def hold_back(a, event, args):
    """Under the lock: an add-on not told "ready" yet keeps a copy of the event until it has been (make_ready)."""
    if a._ready is not True:
        a._waiting.append((event, copy.deepcopy(args)))
    return a._ready is not True


def emit(event, *args):
    global between
    if event in ("break_started", "break_ended"):
        between = (args[0] or {}).get("id") if event == "break_started" else None
    with loading:  # not while the add-ons are loading again; the handlers run after, so a slow one holds nothing up
        if busy:  # sent from an add-on's setup: kept until every add-on has loaded (loading_all)
            held.append((event, copy.deepcopy(args)))
            return
        now = [a for a in loaded.values() if not hold_back(a, event, args)]
        if event == "party_started":
            for a in loaded.values():
                a._told = {}  # what its pages were told was of the last party
            for f in (make.DATA / "addon-party").glob("*.json"):  # and what it kept for it, also of one switched off now
                Settings(f.stem, "addon-party").wipe()
    for a in now:
        tell(a, event, args)


def claim():
    """Under the lock: once OpenSing is ready, the add-ons not yet told so, each now being told (by make_ready)."""
    fresh = [a for a in loaded.values() if a._ready is False] if where[0] is not None else []
    for a in fresh:
        a._ready, a.server, a.auth = "sending", *where
    return fresh


def make_ready(fresh):
    """Tells each add-on claimed that OpenSing is ready, once, before anything else, then hands it what it kept
    meanwhile, in order. At start, after a reload, and for one added while a song is made."""
    for a in fresh:
        tell(a, "ready", ())
        while True:
            with loading:
                if not a._waiting:
                    a._ready = True
                    break
                event, args = a._waiting.pop(0)
            tell(a, event, args)


def ready(server, auth):
    global where
    with loading:
        where = (server, auth)
        fresh = claim()
    make_ready(fresh)


def ours(text):
    """For the party: OpenSing's own sentence as its key and values. An add-on's text stays text, whatever it says."""
    return make.wire(text) if isinstance(text, Said) else text


def why(e, wrapped):
    """What went wrong, for the host: OpenSing's own sentence if it is one, else wrapped, with the error's words in it."""
    return e.args[0] if e.args and isinstance(e.args[0], Said) else Said(wrapped, why=str(e)[:150])


def adds(a):
    """What an add-on brings, in a few words each, so its card can say. Admin says them in the host's language."""
    def listed(all):
        all = list(all)
        return all[0] if len(all) == 1 else ", ".join(str(x) for x in all)  # one alone can be said in the host's language
    labels = lambda all: listed(c["label"] for c in all)
    out = []
    if a._source:
        out.append(Said("adds.find"))
    if a._store:
        out.append(Said("adds.keep"))
    out += [Said("adds.files", name=f["name"], types=listed(f["extensions"])) for f in a._formats]
    if a._lyrics:
        out.append(Said("adds.lyrics"))
    if a._finish:
        out.append(Said("adds.finish"))
    if a._steps.get("credits"):
        out.append(Said("adds.credits"))
    if a._steps.get("separate"):
        out.append(Said("adds.separate"))
    if a._steps.get("tracks"):
        out.append(Said("adds.tracks"))
    out += [Said("adds.maker", name=m["label"]) for m in a._makers]
    out += [Said("adds.card", name=c["match"]) for c in a._cards]
    out += [Said("adds.device", name=d["name"]) for d in a._drivers]
    out += [Said("adds.look") for x in a._looks] + [Said("adds.styles") for x in a._styles]
    if a._guest:
        out.append(Said("adds.guestCard", name=a._guest["title"]))
    if a._request:
        out.append(Said("adds.fields", names=listed(cut(f.get("label") or f["name"]) for f in a._request)))
    if a._gate:
        out.append(Said("adds.gate"))
    if a._colours:
        out.append(Said("adds.colours", names=listed(c["name"] for c in a._colours)))
    if a._queue:
        out.append(Said("adds.queueButton", name=a._queue["label"]))
    if a._host_button:
        out.append(Said("adds.hostButton", name=a._host_button["label"]))
    if a._song_button:
        name = a._song_button["label"]
        out.append(Said("adds.songButton.guests", name=name) if a._song_button["guests"] else Said("adds.songButton", name=name))
    if a._now:
        names = labels(a._now["labels"])
        out.append(Said("adds.now", name=a._now["title"], names=names) if a._now["title"] else Said("adds.now.buttons", names=names))
    if a._song_effect:
        out.append(Said("adds.songEffect", name=a._song_effect["label"], names=labels(a._song_effect["choices"])))
    if a._host_card:
        out.append(Said("adds.hostCard", name=a._host_card["title"]))
    for where, p in a._pages.items():
        name = p["title"]
        out.append({"tv": Said("adds.page.tv", name=name), "guests": Said("adds.page.guests", name=name), "host": Said("adds.page.host", name=name)}[where])
    out += [Said("adds.effect.mix", name=e["label"]) if e["mix"] else Said("adds.effect", name=e["label"]) for e in a._effects]
    out += [Said("adds.listener", name=e["label"]) for e in a._listeners] + [Said("adds.output", name=e["label"]) for e in a._outputs]
    if a._presets:
        out.append(Said("adds.presets", what=listed(a._presets) if len(a._presets) <= 3 else len(a._presets)))
    if a._lists:
        out.append(Said("adds.lists", n=len(a._lists)))
    if a._language:
        out.append(Said("adds.language", name=a._language["name"]))
    if a._left_out:
        out.append(Said("adds.leftOut", n=a._left_out))
    return out


def newest(items, limit):
    """items without the oldest, until they take at most limit characters as sent (the server drops a message over 32,000).
    A newest line too long on its own is shortened to fit."""
    while len(items) > 1 and len(json.dumps(items)) > limit:
        items = items[1:]
    while items and len(json.dumps(items)) > limit:
        items = [items[0][:-1]] if isinstance(items[0], str) and items[0] else []
    return items


HELLO_ROOM = 31_000  # characters of the helper's hello for its add-ons, leaving room for its own few inside 32,000
EXTRAS = ("browse", "makers", "now", "guest", "queue", "hostButtons", "songButtons", "host", "effects", "request", "gates", "colours")  # by add-on


def hello_parts():
    """What the helper's hello says about the add-ons (helper.py adds the rest). If it is too long to send: first the
    longest lists of what an add-on adds are left off its card (but not how many of a pack's lists were left out),
    then every card's title, note and error are cut short, then whole add-ons go, the biggest first (its card and its
    parts for the party: cards, buttons, request fields, effect, makers, store pages, gate, colours): first its parts,
    which its card says, then its card, with one entry ("-left-out", never an add-on's name) saying how many cards."""
    late = []
    if SUPERVISED:  # those asked something below that are asleep, all at once: one after another, the hello would wait
        late = __import__("supervisor").wake([a for a in loaded.values() if any(c["status"] for c in [a._card] if c) or any(m["ready"] for m in a._makers) or callable((a._guest or {}).get("pin"))])
    said = {"search": "on" if sources() else "", "stores": stores(), "browse": browsable(), "makers": maker_list(late), "now": now_buttons(),
            "guest": guest_cards(late), "queue": queue_buttons(), "hostButtons": host_buttons(), "songButtons": song_buttons(), "host": host_cards(), "effects": song_effects(),
            "request": request_fields(), "gates": gates(), "colours": colours(), "addons": report(late)}
    said = make.words(said)
    cards, fits = said["addons"], lambda: len(json.dumps(said)) <= HELLO_ROOM
    # ponytail: measures the whole hello once per card changed; fine for the hundreds of add-ons the check tries
    for card in sorted(cards.values(), key=lambda c: -len(json.dumps(c.get("adds", [])))):
        if fits():
            break
        card["adds"] = [x for x in card.get("adds", []) if x["code"] == "adds.leftOut"]  # kept however short the hello must be
    if not fits():
        for card in cards.values():
            card.update({k: card[k][:n] for k, n in (("title", 40), ("note", 80), ("error", 80)) if isinstance(card.get(k), str)})
    # Then whole add-ons, the biggest (its card and its parts for the party) first: its parts go (its card says so),
    # then its card. With every add-on gone the rest is a few characters, so the hello always fits.
    makers_of = {}
    for name, a in loaded.items():
        for m in a._makers:
            makers_of.setdefault(m["id"], name)  # the first add-on with a maker's id has it, as makers()
    owners = {**{k: [x["id"] for x in said[k]] for k in EXTRAS if k not in ("makers", "request", "gates", "colours")},
              "makers": [makers_of.get(x["id"]) for x in said["makers"]], "request": [x["name"].split(".", 1)[0] for x in said["request"]],
              "gates": list(said["gates"]), "colours": [name for name, a in loaded.items() for _ in a._colours]}
    left_out = 0
    while not fits():
        sizes, has = {name: len(json.dumps(card)) for name, card in cards.items() if name != "-left-out"}, set()
        for key in EXTRAS:
            for x, who in zip(said[key], owners[key]):
                sizes[who] = sizes.get(who, 0) + len(json.dumps(x))
                has.add(who)
        if not sizes:
            break
        name = max(sizes, key=sizes.get)
        if name in has:
            for key in EXTRAS:
                kept = [(x, who) for x, who in zip(said[key], owners[key]) if who != name]
                said[key], owners[key] = [x for x, _ in kept], [who for _, who in kept]
            logging.warning("%s: what it puts before guests and the host is left out of the party: too much to send (%d characters)", name, sizes[name])
            if name in cards:
                cards[name]["partsLeftOut"] = True
        else:
            del cards[name]
            left_out += 1
            cards["-left-out"] = {"title": f"{left_out} more add-ons", "version": "", "adds": [],
                                  "error": "Left out of this list: too much to send", "look": False}
    return said


def report(late=()):
    """For admin: each add-on's card and what it says now. Only text, numbers and yes or no leave here."""
    out = {}
    pack_lists()  # which packs' lists don't fit, for their cards
    # The built add-ons' logs and timings share about 12,000 characters, so even many of them leave the hello room.
    # With so many that a share is too small to say anything, none of them shows a log.
    each = 12_000 // max(1, sum(a.built for a in loaded.values()))
    for name, a in loaded.items():
        says = {"title": a.title, "version": a.version, "error": ours(a.refused if a.refused == a.error else a.error),  # from its own program it came as text
                 "adds": [ours(x) for x in adds(a)], "look": bool(a._looks or a._styles)}
        if a.refused and a.refused != a.error:
            says["refused"] = ours(a.refused)
        if a._card:
            c = a._card
            says["note"] = cut(c["note"], 1000)
            if isinstance(c["note"], make.Theirs):
                says["speaks"] = list(a._texts)  # the languages its note is in: admin prefers it there to the marketplace's words
            says["fields"] = fields_of(c["fields"][:12], ("name", "label", "placeholder", "secret", "kind", "options", "min", "max", "step", "advanced"))
            says["actions"] = fields_of(c["actions"][:6], ("name", "label", "primary", "advanced"))
            if c.get("steps"):
                says["steps"] = [cut(x, 300) for x in c["steps"][:10]]
            if c.get("guide", "").startswith("https://"):
                says["guide"] = c["guide"][:300]
            try:
                status = (answered(c["status"], patience(a, late)) if c["status"] else None) or {}
                says["status"] = status_of(status)  # only OpenSing's own come as a key
            except Exception as e:
                says["status"] = {"text": ours(why(e, "addons.status.failed"))}
            # A list too long for the hello (saved before the limit, or set by the add-on itself) isn't sent: the card
            # says so and keeps that field read-only, so a Save can't replace the list with an empty one.
            shown = says["status"].get("values") if isinstance(says["status"], dict) else None
            big = [f["name"] for f in c["fields"] if isinstance(shown, dict) and isinstance(f, dict) and f.get("kind") == "list"
                   and isinstance(shown.get(f.get("name")), list) and len(json.dumps(shown[f["name"]])) > LIST_ROOM]
            if big:
                says["status"] = {**says["status"], "values": {k: v for k, v in shown.items() if k not in big}}
                says["tooLong"] = big
        if any(service == a.secrets.service for service, _ in Secrets.refusals()):  # after its status, which may have read one
            says["noPass"] = True  # admin says so before its status
        if a.built and each >= 150:  # for its card's Advanced section, while it is being built
            took = newest([(str(k)[:40], v) for k, v in list(a._took.items())[-20:]], each // 4)
            says["took"], says["log"] = dict(took), newest(list(a._log), each - len(json.dumps(took)))
        out[name] = says
    return out


# A card's list field: items, characters each, and characters of the whole list as the helper sends it (JSON, where a
# letter outside English takes 6 characters, or 12), so a saved list never pushes cards out of the hello (HELLO_ROOM).
LIST_MOST, ITEM_MOST, LIST_ROOM = 100, 100, 6000


def card_values(addon, values):
    """A card's values, checked before its add-on gets them: a folder is "" or a folder that is there, a list is
    text items (blank ones dropped). What's wrong is said under the card."""
    if not isinstance(values, dict):
        raise Problem("The card's values must be a dict")
    values = dict(values)
    for f in (addon._card or {}).get("fields", []):
        name, kind = f.get("name"), f.get("kind")
        if name not in values or kind not in ("folder", "list"):
            continue
        label = f.get("label") or name
        if kind == "folder":
            if not isinstance(values[name], str):
                raise Problem(f"{label}: a folder is written as its path")
            path = values[name]
            if path and not Path(path).is_dir():  # the path as given; trimmed only when that isn't a folder (typed padding)
                path = path.strip()
                if path and not Path(path).is_dir():
                    raise Problem(f"{label}: there is no folder at {path[:200]}")
            values[name] = path
        else:
            if not isinstance(values[name], list) or not all(isinstance(x, str) for x in values[name]):
                raise Problem(f"{label}: a list is items of text")
            items = values[name] = [x.strip() for x in values[name] if x.strip()]
            if len(items) > LIST_MOST or any(len(x) > ITEM_MOST for x in items):
                raise Problem(f"{label}: at most {LIST_MOST} items, of up to {ITEM_MOST} characters each")
            if len(json.dumps(items)) > LIST_ROOM:  # as the helper sends it
                raise Problem(f"{label}: the list is too long to keep. Take some items out, or make them shorter")
    return values


def run_action(addon, action, values, progress=None):
    todo = next((x["run"] for x in (addon._card or {}).get("actions", []) if x["name"] == action), None)
    if not todo:
        raise Problem("That add-on can't do that")
    values = card_values(addon, values)
    # One that takes two things is given a way to say how far it has got, for work that takes minutes.
    return todo(values, progress or (lambda *a, **k: None)) if len(inspect.signature(todo).parameters) >= 2 else todo(values)


def run(name, action, values):
    """A card's button. Returns the line to show. What it says on the way is printed for the app, a line each.
    From the app, the add-on runs in its own program here too (supervisor.py), its own libraries first, as in the helper."""
    addon = load(only=name).get(name)
    if not addon or addon.error:
        raise Problem(addon.error if addon else "That add-on isn't installed or is switched off")

    def progress(text, done=None, total=None):
        print(json.dumps({"progress": make.words(cut(text, 200)), "done": done, "total": total}), flush=True)
    return run_action(addon, action, values, progress)


SONG_ID = __import__("re").compile(r"[A-Za-z0-9_-]{11}")


def faults_in_songs(items, kinds=False):
    """What's wrong with a list of songs from search or find, in words for whoever is building the add-on."""
    if not isinstance(items, list):
        return [f"it must return a list, not {type(items).__name__}"]
    faults = []
    for n, x in enumerate(items):
        if not isinstance(x, dict):
            faults.append(f"result {n} must be a dict")
            continue
        if not isinstance(x.get("id"), str) or not SONG_ID.fullmatch(x["id"]):
            faults.append(f"result {n}: \"id\" must be exactly 11 letters, digits, - or _ (got {x.get('id')!r})")
        for key in ("title", "artist"):
            if not isinstance(x.get(key), str):
                faults.append(f"result {n}: \"{key}\" must be text")
        if not isinstance(x.get("duration"), (int, float)):
            faults.append(f"result {n}: \"duration\" must be a number of seconds")
        if kinds and x.get("kind") not in ("audio", "cdg", "video"):
            faults.append(f"result {n}: \"kind\" must be audio, cdg or video")
    return faults


AUDIO_FAULT = "\"audio\" must be the path of an audio file that can be read"


def words_from(got):
    """(the song's lines, what's wrong) from the audio and words a file type's read handed over. An item with line
    breaks is that many lines. Untimed words lose their .lrc tags ([ar:...]); timed ones keep them, for [offset:].
    Times are read as make.parse_lrc reads them."""
    faults, lines = [], []
    audio = got.get("audio")
    try:
        if not isinstance(audio, (str, Path)) or not Path(audio).is_file():
            raise OSError
        open(audio, "rb").close()
    except OSError:
        faults.append(AUDIO_FAULT)  # no path: this text can reach the guests
    words, too_many = got.get("words"), "\"words\" can have up to 2000 lines of up to 500 characters"
    if not isinstance(words, list) or len(words) > 2000 or not all(isinstance(w, str) for w in words):
        return [], faults + ["\"words\" must be a list of up to 2000 lines, as text"]
    if sum(map(len, words)) > 2000 * 501:  # before splitting: no more text than the most lines could hold
        return [], faults + [too_many]
    for w in words:
        for line in w.splitlines() or [""]:
            if len(lines) == 2000 or len(line) > 500:
                return [], faults + [too_many]
            lines.append(line)
    sung = [line for line in lines if line.strip() and not LRC_TAG.fullmatch(line.strip())]
    timed = [bool(STAMP.match(line)) for line in sung]
    if any(re.match(r"\s*\[\d+:\d", line) and not STAMP.match(line) for line in sung):
        faults.append("a line's time isn't whole: it must be like [01:02.50]")
    elif any(timed) and not all(timed):
        faults.append("some lines have times and some don't")
    elif not (any(text for _, text in make.parse_lrc("\n".join(sung))) if any(timed) else sung):
        faults.append("\"words\" has no words in it")  # timed lines with no words only mark where lines end
    return (lines if any(timed) else sung), faults


STAMP = re.compile(r"\s*\[\d+:\d+(?:\.\d+)?\]")  # a line's time, as make.parse_lrc finds it
LRC_TAG = re.compile(r"\[[a-zA-Z#]+:[^\]]*\]")


SONG_ROOM, STATS_ROOM = 16_000, 4_000  # characters of a finished song's answer, and of its stats, as JSON
LYRICS_MOST = 2 * 1024 * 1024  # bytes of a finished song's lyrics.json


def faults_in_song(ready, folder):
    """What's wrong with what a store's fetch (or a file type's read) returned and wrote."""
    if not isinstance(ready, dict):
        return [f"it must return a dict or None, not {type(ready).__name__}"]
    faults = [f"\"{key}\" is missing" for key in ("title", "artist", "duration", "lyrics", "files") if key not in ready]
    faults += [f"\"{key}\" must be text" for key in ("title", "artist") if key in ready and not isinstance(ready[key], str)]
    if "duration" in ready and (not isinstance(ready["duration"], (int, float)) or isinstance(ready["duration"], bool)):
        faults.append("\"duration\" must be a number of seconds")
    if "lyrics" in ready and ready["lyrics"] not in ("aligned", "check", "none", "cdg", "video"):
        faults.append(f"\"lyrics\" must be aligned, check, none, cdg or video (got {ready['lyrics']!r})")
    stats = ready.get("stats")
    if "stats" in ready and not isinstance(stats, dict):
        faults.append("\"stats\" must be a dict")
    elif isinstance(stats, dict) and "maker" in stats and (not isinstance(stats["maker"], (int, float)) or isinstance(stats["maker"], bool)):
        faults.append("\"stats\": \"maker\" must be a number, as OpenSing wrote it")  # the server compares it (src/index.js)
    # Sent to the party as JSON, in a message of at most 32,000 characters (src/index.js): plain JSON, and well inside.
    try:
        if len(json.dumps(ready, allow_nan=False)) > SONG_ROOM:
            faults.append(f"it is too long: at most {SONG_ROOM:,} characters as JSON")
        elif isinstance(stats, dict) and len(json.dumps(stats)) > STATS_ROOM:
            faults.append(f"\"stats\" is too long: at most {STATS_ROOM:,} characters as JSON")
    except (ValueError, TypeError, RecursionError) as e:
        faults.append(f"it must be plain JSON: text, numbers (not NaN or infinity), lists and dicts ({e})")
    if "files" in ready and not isinstance(ready["files"], list):
        faults.append("\"files\" must be a list of names")
    names = ready.get("files") if isinstance(ready.get("files"), list) else []
    allowed = ("backing.m4a", "lead.m4a", "bvox.m4a", "lead1.m4a", "lead2.m4a", "lyrics.json", "video.mp4", "graphics.cdg")
    faults += [f"\"files\" has {name!r}, which isn't one of {', '.join(allowed)}" for name in names if not (isinstance(name, str) and name in allowed)]
    faults += [f"\"files\" must have {name}: every song has it" for name in ("backing.m4a", "lead.m4a", "lyrics.json") if name not in names]
    # Only a name that is one of the table's is looked for on disk.
    faults += [f"{name} is in \"files\" but wasn't written into the folder" for name in allowed if name in names and not (folder / name).is_file()]
    if (folder / "lyrics.json").is_file() and (folder / "lyrics.json").stat().st_size > LYRICS_MOST:
        faults.append(f"lyrics.json is too big: at most {LYRICS_MOST // 1024 // 1024} MB")
    elif (folder / "lyrics.json").is_file():
        try:
            words = json.loads((folder / "lyrics.json").read_text(encoding="utf-8"))
            if not isinstance(words, dict) or not isinstance(words.get("lines"), list):
                raise ValueError("\"lines\" must be a list")
            wrong = len(faults)
            for n, line in enumerate(words["lines"]):
                if len(faults) - wrong == 5:  # a few say what's wrong; a huge bad file doesn't fill the log
                    faults.append("lyrics.json: and more lines like those")
                    break
                if not isinstance(line, dict) or not all(isinstance(line.get(k), (int, float)) for k in ("t", "e")) or not isinstance(line.get("words"), list):
                    faults.append(f"lyrics.json: line {n} needs \"t\", \"e\" (seconds) and \"words\"")
                elif not all(isinstance(w, dict) and isinstance(w.get("w"), str) and isinstance(w.get("t"), (int, float)) and isinstance(w.get("e"), (int, float))
                             for w in line["words"]):
                    faults.append(f"lyrics.json: each word of line {n} needs \"w\" (text), \"t\" and \"e\" (seconds)")
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
            faults.append(f"lyrics.json can't be read: it must be {{\"lines\": [...]}} ({e})")
    return faults


def values_from(args):
    """A card's values from the command line: field=value words (easy in any shell), or one JSON object."""
    args = [args] if isinstance(args, str) else list(args or [])
    if not args:
        return {}
    if len(args) == 1 and args[0].lstrip().startswith("{"):
        try:
            return json.loads(args[0])
        except ValueError:
            raise ValueError("That isn't JSON as this shell passed it on. Write the values as field=value instead, "
                             "for example:  greeting=Ciao") from None
    if not all("=" in a for a in args):
        raise ValueError("Write the card's values as field=value, for example:  greeting=Ciao")
    return dict(a.split("=", 1) for a in args)


def hear_effect(effect, rate, block, np):
    """Runs a made-up voice through an effect, says in numbers what it did, and saves it to listen to: three seconds
    as it was, then the same three seconds through the effect with its slider at the top."""
    import wave
    t = np.arange(rate * 3) / rate
    # Something like a sung note: a low tone with overtones, in four "syllables".
    voice = sum(np.sin(2 * np.pi * 165 * n * t) / n for n in range(1, 9)) * (0.5 + 0.5 * np.sin(2 * np.pi * 1.3 * t) ** 2)
    voice = (0.25 * voice / np.abs(voice).max()).astype(np.float32)
    process = effect["create"](rate)
    wet = np.concatenate([np.asarray(process(voice[i:i + block], 1.0), np.float32) for i in range(0, len(voice) - block + 1, block)])
    dry = voice[:len(wet)]
    loud = lambda x: float(np.sqrt(np.mean(x ** 2)))
    change = loud(wet - dry) / loud(dry)
    tenths = [loud(wet[i:i + rate // 10]) / max(loud(dry[i:i + rate // 10]), 1e-6) for i in range(0, len(wet) - rate // 10, rate // 10)]
    lines = [f"With its slider at the top it changes the sound by {change:.0%}: overall {loud(wet) / loud(dry):.0%} as loud, "
             f"from {min(tenths):.0%} to {max(tenths):.0%} over time."]
    file = Path(tempfile.gettempdir()) / f"opensing-try-{effect['name']}.wav"
    with wave.open(str(file), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(np.concatenate([dry, np.zeros(rate // 2, np.float32), wet]), -1, 1) * 32767).astype("<i2").tobytes())
    lines.append(f"Listen: {file}  (three seconds as it was, a pause, then through the effect)")
    faults = [f"{effect['name']}: with its slider at the top the sound comes back unchanged, so it does nothing"] if change < 0.02 else []
    if np.abs(wet).max() > 4 * np.abs(dry).max():
        faults.append(f"{effect['name']}: it makes the voice more than four times louder, which will distort")
    return {"lines": lines, "faults": faults}


def try_steps(folder, words):
    """Tries several things in one go, split by --then:  event singer_joined singer=Ann --then queue as=Bob
    They run in order on the add-on loaded once, so what it keeps carries over, as at a party. One step is try_out."""
    steps = [[]]
    for w in words:
        steps.append([]) if w == "--then" else steps[-1].append(w)
    if len(steps) == 1:
        return try_out(folder, words[0] if words else None, words[1:])
    if not all(steps):
        return ["Each step needs something to try: --then goes between two steps, not at either end or twice."], False
    out, right = [], True
    try:
        for n, step in enumerate(steps, 1):
            faulted.clear()
            # The heading never shows a value, as one may be a password: field=••• and {…} for a whole JSON argument.
            shown = ["{…}" if w.lstrip().startswith(("{", "[")) else w.split("=")[0] + "=•••" if "=" in w else w for w in step]
            lines = []  # what the step printed before any failure is kept
            try:
                lines, ok = try_out(folder, step[0], step[1:], again=n > 1, out=lines)
            except Exception as e:  # the next steps still run
                lines, ok = lines + [f"WRONG: it failed: {e!r}"], False
            if faulted:
                lines = [x for x in lines if x != "That has the right shape."] + [f"WRONG: {fault}" for fault in faulted]
            out += [f"Step {n}: {' '.join(shown)}"] + lines
            right = right and ok and not faulted
    finally:
        for addon in loaded.values():  # so a thread it started, waiting on opensing.closed, stops
            addon.closed = True
    return out, right


def try_out(folder, what=None, arg=None, again=False, out=None):
    """Loads the add-on in a folder and tries one thing, checking the answer's shape. For building an add-on without
    the app: nothing here needs OpenSing to be running. Returns the lines to print; the last says whether it's right.
    again=True goes on with the add-on as an earlier try left it, instead of loading it afresh. out: a list to print
    into, so what was printed before a failure can still be shown."""
    folder = Path(folder).resolve()
    sys.dont_write_bytecode = True  # no __pycache__ left in the add-on's folder
    if not (folder / "addon.json").is_file():
        return [f"{folder} isn't an add-on: it needs addon.json and addon.py"], False
    if not again:
        loaded.clear()
    logging.disable(logging.WARNING)
    addon = next(iter(loaded.values()), None) if again else load_folder(folder)
    if not addon:
        return ["addon.json can't be used: it needs a \"name\" of lower-case letters, digits and hyphens"], False
    if addon.error:
        return [f"It didn't load: {addon.error}"], False
    addon._ready = True  # tried alone: events reach it as they are sent, and "ready" only when asked for
    text = arg if isinstance(arg, str) else " ".join(arg or [])  # what was typed after search, find, get or fetch
    out, faults = [] if out is None else out, []
    if importlib.util.find_spec("keyring") is None:  # OpenSing has it; a plain Python may not
        Secrets.trying = Path(tempfile.gettempdir()) / "opensing-try-secrets.json"
    # What the add-on shows and labels is printed, since nothing is there to draw it.
    global outbox, TRY, between
    TRY = True
    outbox = lambda m: out.append("refresh()" if m["type"] == "refresh" else f"keep({m['song']!r}" + (", again=True)" if m.get("again") else ")") if m["type"] == "keep" else f"remove({m['id']!r})" if m["type"] == "removeSong"
                                  else f"set_lists({json.dumps(m['lists'], ensure_ascii=False)[:200]})" if m["type"] == "setLists" else f"burst({m['text']!r}" + (f", by={m['by']!r}" if m["by"] else "") + ("" if m["where"] == "right" else f", where={m['where']!r}") + (", phones=True)" if m["phones"] else ")") if m["type"] == "burst"
                                  else m["text"] if m["type"] == "note" else f"scene({m['name']!r}, seconds={m['seconds']:g}" + (f", text={m['text']!r}" if m["text"] else "") + (", solid=True)" if m.get("solid") else ")") if m["type"] == "scene"
                                  else "break_music(None)" if m["type"] == "breakMusic" else f"now_buttons_on({m['on']})" if m["type"] == "nowOn" else f"show({m['where']!r}): {m['text']}" if m["type"] == "show" else f"label({m['qid']!r}): {m['text']}" if m["type"] == "label"
                                  else f"join_address: {m['url']} (shown as {m['shown'] or 'the address'})" if m["type"] == "join" else f"its guest card {'needs its PIN' if m['pin'] else 'is open'}" if m["type"] == "lock" else str(m))
    words = [arg] if isinstance(arg, str) else list(arg or [])
    who = {"name": "A guest", "id": "g1"}
    named = [w for w in words if w.startswith(("as=", "id="))]
    for w in named:  # try it as another guest:  as=Bob  (id=... for a namesake)
        who = {"name": w[3:], "id": "g-" + w[3:].lower()} if w.startswith("as=") else {**who, "id": w[3:]}
        words.remove(w)
    arg, text = words, " ".join(words)
    entry = {"qid": 1, "song": "AAAAAAAAAAA", "title": "A Song", "artist": "An Artist", "singer": "Ann"}

    def given(pairs):  # singer=Bob qid=7 ...: qid is a number, as it is at a party
        found = values_from(pairs)
        if "qid" in found:
            found["qid"] = int(found["qid"])
        return found
    show = lambda value: out.append(json.dumps(value, indent=2, ensure_ascii=False, default=repr))
    actions = [x["name"] for x in (addon._card or {}).get("actions", [])]
    if not what:
        out.append(f"{addon.title} {addon.version} loaded. It offers: " + (", ".join(
            [k for k, v in (("a source", addon._source), ("a store", addon._store), ("a card", addon._card)) if v]
            + adds(addon)[bool(addon._source) + bool(addon._store):] + [f"a handler for {e}" for e in addon._handlers]) or "nothing yet"))
        if addon._texts:
            out.append("Its words: English" + "".join(f", {code} ({len(x)} of {len(addon._texts['en'])})" for code, x in addon._texts.items() if code != "en"))
        for m in maker_list():  # whether each maker can be used now, as admin would be told
            out.append(f"The maker {m['label']} says it is ready." if m["ready"] else f"The maker {m['label']} says it isn't ready: {in_english(m['why'])}")
        out.append("Try: " + ", ".join((["search <text>", "get <id>"] if addon._source else []) + (["find <text>", "fetch <id>"] if addon._store else []) + (["browse [page]"] if addon._store and addon._store.get("browse") else [])
                                        + (["guest", "guest <action> field=value [as=Name]"] if addon._guest else []) + (["pin <digits>"] if addon._guest and addon._guest.get("pin") is not None else []) + (["fill [title=Name] [artist=Name] [singer=Name] [as=Name]"] if addon._fill else []) + (["host", "host <action> field=value"] if addon._host_card else []) + ([f"page {w}" + (" <json>" if p["run"] else "") for w, p in addon._pages.items()]) \
            + (["now <choice> [singer=Name] [qid=2] [as=Name]"] if addon._now else []) + (["queue [singer=Name] [qid=2] [as=Name]"] if addon._queue else []) \
            + (["host-button [singer=Name] [qid=2]"] if addon._host_button else []) + (["gate title=Name singer=Name [queue=Title,Title] [sung=Title,Title]"] if addon._gate else []) + (["song-button [title=Name] [artist=Name] [as=Name]"] if addon._song_button else []) + (["move qid=2 to=0 [ask]"] if "move_answered" in addon._handlers else []) + [f"event {e} [singer=Name] " + ("[songs=3]" if e == "queue_changed" else "[qid=2]") for e in addon._handlers] + (["look"] if addon._looks else []) + (["make <audio file>"] if addon._makers else []) + (["read <file>"] if addon._formats else []) + (["lyrics <audio file>"] if addon._lyrics else []) + (["credits [title=Name] [artist=Name] [singers=Name,Name] [duet=yes|no]"] if "credits" in addon._steps else []) + (["separate <audio file>"] if "separate" in addon._steps else []) + (["tracks [audio file]"] if "tracks" in addon._steps else []) + ([f"song-effect [{'|'.join(c['value'] for c in addon._song_effect['choices'])}] [audio file]"] if addon._song_effect else []) + (["effect"] if addon._effects else []) + (["listener [singers=Name,Name] [recording] [guide]"] if addon._listeners else []) + (["output [recording]"] if addon._outputs else []) + (["card"] + [f"{a} [field=value ...]" for a in actions] if addon._card else [])))
    elif what in ("search", "find"):
        have = addon._source if what == "search" else addon._store
        if not have:
            return [f"This add-on has no {'source' if what == 'search' else 'store'}, so there's no {what}"], False
        found = have[what](text)
        show(found)
        faults = faults_in_songs(found["items"] if what == "search" and isinstance(found, dict) and "items" in found else found, kinds=what == "find")
    elif what == "browse":
        if not (addon._store and addon._store.get("browse")):
            return ["This add-on's store can't be browsed, so there's no browse"], False
        found = addon._store["browse"](int(text) if text.isdigit() else 0)
        show(found)
        items = found.get("items") if isinstance(found, dict) else found
        faults = faults_in_songs(items, kinds=True) + ([] if not isinstance(found, dict) or isinstance(found.get("more", False), bool) else ["\"more\" must be True or False"])
        if isinstance(items, list) and len(items) > BROWSE_PAGE:
            out.append(f"Note: only the first {BROWSE_PAGE} songs of a page are shown")
    elif what in ("get", "fetch"):
        have = addon._source if what == "get" else addon._store
        if not have:
            return [f"This add-on has no {'source' if what == 'get' else 'store'}, so there's no {what}"], False
        if not SONG_ID.fullmatch(text):
            out.append(f"Note: {text!r} isn't a song's id (11 letters, digits, - or _), so OpenSing would never ask for it.")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            got = have[what](text, tmp) if what == "get" else have[what](text, tmp, lambda step: out.append(f"progress: {step}"))
            wrote = sorted(f"{p.name} ({p.stat().st_size} bytes)" for p in tmp.iterdir())
            if what == "fetch":
                show(got)
                faults = faults_in_song(got, tmp) if got is not None else []
                out.append("It has that song. It wrote: " + ", ".join(wrote) if got is not None else "None: it doesn't have that song, so OpenSing would make it")
            else:
                ok = isinstance(got, tuple) and len(got) == 2 and Path(got[0]).is_file() and (got[1] is None or isinstance(got[1], dict))
                show([str(got[0]), got[1]] if ok else repr(got))
                faults = [] if ok else ["it must return (the path of the audio file it saved in the folder, details or None)"]
                out.append("It wrote: " + ", ".join(wrote))
    elif what == "read":
        path = Path(text)
        kind = next((f for f in addon._formats if path.suffix.lower() in f["extensions"]), None)
        if not kind or not path.is_file():
            return [f"There's no such file, or this add-on doesn't read {path.suffix or 'files without an extension'}"], False
        if kind["about"]:
            out.append(f"In the list: {kind['about'](path)}")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            try:
                got = kind["read"](path, tmp, lambda step: out.append(f"progress: {step}"))
            except Problem as e:
                return out + [f"It refused, in its own words: {e}", "That has the right shape."], True
            if isinstance(got, dict) and "words" in got:
                faults = words_from(got)[1]
                if faults:
                    return out + [f"WRONG: {fault}" for fault in faults], False
                show(got)
                out.append("It handed over music and words: OpenSing would make the song from them, without looking its words up")
            else:
                show(got)
                faults = faults_in_song(got, tmp)
                out.append("It wrote: " + ", ".join(sorted(f"{p.name} ({p.stat().st_size} bytes)" for p in tmp.iterdir())))
    elif what == "song-button":  # a press on a saved song: the host's, or a guest's with as=Name
        if not addon._song_button:
            return ["This add-on has no button on saved songs"], False
        song = {"id": "AAAAAAAAAAA", "title": "A Song", "artist": "An Artist", **values_from([w for w in words if "=" in w])}
        ok, said = song_run(addon.name, song, who if named else None)  # without as=, the host pressed it
        out.append(("It answered: " if ok else "It refused, in its own words: ") + said)
    elif what == "fill":  # a guest opens the form for a song: title= artist= singer=
        if not addon._fill:
            return ["This add-on fills in no request fields"], False
        show(fill_fields({"song": "AAAAAAAAAAA", "title": "A Song", "artist": "An Artist", "singer": who["name"], **values_from([w for w in words if "=" in w])}, who))
        faults, faulted[:] = list(faulted), []
    elif what == "pin":  # a guest types the card's PIN
        if not addon._guest or addon._guest.get("pin") is None:
            return ["This add-on has no guest card with a PIN"], False
        out.append("The card has no PIN now: it is open to every guest" if pin_of(addon) == "" else "The card opens" if guest_open(addon.name, " ".join(words)) else "The card stays closed: that isn't its PIN")
        faults, faulted[:] = list(faulted), []
    elif what == "gate":  # a guest's request: title= singer= (by=, artist=). queue= the songs waiting and sung= the songs
        # sung a minute ago, by title, each the singer='s unless written Title:Name
        if not addon._gate:
            return ["This add-on has no request gate"], False
        import time
        more = values_from([w for w in words if "=" in w])
        song = lambda title, n: {"song": f"{n:011d}", "title": title.split(":")[0], "artist": "", "singer": (title.split(":") + [more.get("singer", "Ann")])[1]}
        request = {"song": "AAAAAAAAAAA", "title": more.get("title", "A Song"), "artist": more.get("artist", "An Artist"), "singer": more.get("singer", "Ann"), "by": more.get("by", more.get("singer", "Ann")), "notes": {}}
        party = {"queue": [song(t, n) for n, t in enumerate(more.get("queue", "").split(","), 1) if t], "now": None,
                 "history": [{**song(t, n), "how": "sung", "at": int(time.time()) - 60} for n, t in enumerate(more.get("sung", "").split(","), 100) if t], "waiting": [], "deciding": []}
        for x in party["queue"] + party["history"]:  # the same title is the same song, as at a party
            if x["title"].lower() == request["title"].lower():
                x["song"] = request["song"]
        answer, reason, note = gate_answer(request, party)
        out.append({"in": "Let in.", "host": "Sent to the host" + (f": {'; '.join(note)}" if note else "."), "no": f"Turned down. The guest sees: {reason}"}[answer])
        faults, faulted[:] = list(faulted), []
    elif what == "move":  # move qid=2 to=0 [ask]: as if it moved a song; with ask, the host accepts and it is told
        more = given([w for w in words if "=" in w])
        try:
            addon.move_queue(more.get("qid", 1), int(more.get("to", 0)), ask="ask" in words)
        except Problem as e:
            return out + [f"OpenSing would refuse it: {e}"], False
        if "ask" in words:
            for function in addon._handlers.get("move_answered", []):
                function({"qid": more.get("qid", 1), "to": int(more.get("to", 0)), "accepted": True, "why": "accepted"})
            out.append("The host accepted it" + (": move_answered was sent to it" if "move_answered" in addon._handlers else ""))
    elif what in ("now", "queue", "host-button"):  # a press on a song: singer=Bob changes whose song it is
        part, runner = {"now": (addon._now, lambda: now_run(addon.name, entry, who, words[0] if words else "")),
                        "queue": (addon._queue, lambda: queue_run(addon.name, entry, who)),
                        "host-button": (addon._host_button, lambda: host_run(addon.name, None, None, entry))}[what]
        if not part:
            return [f"This add-on has nothing of that kind ({what})"], False
        entry.update(given([w for w in words if "=" in w]))
        entry.setdefault("singer_id", "g-" + str(entry["singer"]).lower())  # so as=Ann singer=Ann is the singer themself
        words = [w for w in words if "=" not in w]
        ok, said, *link = runner()
        out.append(("It answered: " if ok else "It refused, in its own words: ") + said + "".join(f" (a button opens {x})" for x in link))
    elif what == "host":  # a button on its card for the host
        if not addon._host_card:
            return ["This add-on has no card for the host"], False
        names = [x["name"] for x in addon._host_card["actions"]]
        if not words:
            show(host_cards()[0])
        elif words[0] not in names:
            return [f"Its host card has no {words[0]!r}. It has: {', '.join(names)}"], False
        else:
            ok, said = host_run(addon.name, words[0], values_from(words[1:]), None)
            out.append(("It answered: " if ok else "It refused, in its own words: ") + said)
    elif what == "event":  # as if it happened at the party:  event song_started singer=Bob
        if not words or words[0] not in addon._handlers:
            return [f"It listens for: {', '.join(addon._handlers) or 'nothing'}"], False
        more = given(words[1:])
        if words[0] == "song_requested":
            data = {"song": "AAAAAAAAAAA", "title": "A Song", "artist": "An Artist", "singer": more.pop("singer", "Ann"), "by": more.pop("by", "Ann"), "notes": more}
        elif words[0] == "song_made":
            data = {"id": "AAAAAAAAAAA", "title": "A Song", "artist": "An Artist", "duration": 200, "lyrics": "aligned", **more}
        elif words[0] == "singer_joined":
            data = {"singer": more.get("singer", "Ann"), "singer_id": "g-" + str(more.get("singer", "Ann")).lower()}
        elif words[0] == "queue_changed":  # songs=3: that many waiting, all for singer=
            songs = int(more["songs"]) if str(more.get("songs", "")).isdigit() else 2
            data = [{**entry, "qid": n, "singer": more.get("singer", entry["singer"])} for n in range(1, songs + 1)]
        elif words[0] == "move_answered":  # the host's answer to a move it asked for: accepted=no turns it down
            no = more.get("accepted") in ("no", "false")
            data = {"qid": more.get("qid", 1), "to": int(more.get("to", 0)), "accepted": not no, "why": "turned down" if no else "accepted"}
        elif words[0] in ("break_started", "break_changed", "break_ended"):  # seconds=30 left in the countdown; title= and artist= of the next song
            between = None if words[0] == "break_ended" else 1
            data = {"next": {**entry, "singer_id": "g-" + str(more.get("singer", entry["singer"])).lower(), "singer": more.get("singer", entry["singer"]),
                             **{k: more[k] for k in ("title", "artist") if k in more}}}
            if between:
                data = {"id": 1, **data, "seconds": int(more["seconds"]) if str(more.get("seconds", "")).isdigit() else 60}
        else:
            data = {**entry, "singer_id": "g-" + str(more.get("singer", entry["singer"])).lower(), **({"how": "sung"} if words[0] == "song_ended" else {}), **more}
        import threading
        import time
        already, until = set(threading.enumerate()), time.monotonic() + 10
        for function in addon._handlers[words[0]]:
            function(*([] if words[0] in ("ready", "party_started") else [data]))
        for t in set(threading.enumerate()) - already:  # slow work goes on a thread: its result is shown too, up to 10 s
            t.join(max(0, until - time.monotonic()))
        out.append(f"{words[0]} was sent to it" + ("" if words[0] in ("ready", "party_started") else f": {json.dumps(data, ensure_ascii=False)}"))
    elif what == "guest":
        if not addon._guest:
            return ["This add-on puts nothing on the guests' phones"], False
        words = [arg] if isinstance(arg, str) else list(arg or [])
        if not words:
            show(guest_cards()[0])
        elif words[0] not in [x["name"] for x in addon._guest["actions"]]:
            return [f"Its guest card has no {words[0]!r}. It has: {', '.join(x['name'] for x in addon._guest['actions'])}"], False
        else:
            ok, said, *link = guest_run(addon.name, words[0], values_from(words[1:]), who)
            out.append(("It answered: " if ok else "It refused, in its own words: ") + said + "".join(f" (a button opens {x})" for x in link))
    elif what == "page":  # page guests '{"score": 3}' [as=Name]: as if its page sent that
        where, rest = (words[0] if words else ""), words[1:]
        if where not in addon._pages:
            return [f"It has pages on: {', '.join(addon._pages) or 'nothing'}"], False
        if not rest:
            out.append(f"Its page on {where}: {len(addon._pages[where]['html']):,} characters. How it looks can only be seen in OpenSing.")
        else:
            try:
                data = json.loads(" ".join(rest))
            except ValueError:
                return ["What the page sends must be JSON, for example '{\"score\": 3}'"], False
            ok, said = page_run(addon.name, where, data, who if where == "guests" else None)
            out.append(("It answered: " if ok else "It refused, in its own words: ") + json.dumps(said, ensure_ascii=False))
    elif what == "look":
        if not addon._looks:
            return ["This add-on has no look for the TV"], False
        for x in addon._looks:
            out.append(f"Its look: {len(x['css']):,} characters of css" + (f", and the logo says {x['logo']!r}" if x["logo"] else ""))
            if x["css"].count("{") != x["css"].count("}"):
                faults.append(f"its css has {x['css'].count('{')} opening braces and {x['css'].count('}')} closing ones")
        out.append("Whether the join code still shows can only be seen on the TV page: add this add-on in OpenSing and open the TV.")
    elif what == "make":
        path = Path(text)
        mine = next(iter(addon._makers), None)
        if not mine or not path.is_file():
            return ["There's no such audio file, or this add-on has no maker"], False
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            try:
                got = mine["make"](tmp, lambda step: out.append(f"progress: {step}"), path, None, path.stem, "")
            except Problem as e:
                return out + [f"It refused, in its own words: {e}", "That has the right shape."], True
            if got is None:
                return out + ["WRONG: make returned None. A maker has no way to pass: it returns the song, or raises opensing.Problem"], False
            show(got)
            wrote = sorted(p.name for p in tmp.iterdir())
            if isinstance(got, dict) and isinstance(got.get("stats") or {}, dict):  # OpenSing sets "maker" as the helper does (run_job)
                got = {**got, "stats": {**(got.get("stats") or {}), "maker": make.MAKER}}
            faults = faults_in_song({**got, "files": [n for n in wrote if n.endswith((".m4a", ".json", ".mp4", ".cdg"))]} if isinstance(got, dict) else got, tmp)
            out.append("It wrote: " + ", ".join(wrote))
    elif what == "separate":
        path, mine = Path(text), addon._steps.get("separate")
        if not mine or not path.is_file():
            return ["There's no such audio file, or this add-on doesn't separate the voices"], False
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            refused = []

            def asked(wav, folder, progress):  # a Problem from the add-on itself is a refusal; OpenSing's own checks aren't
                try:
                    return mine(wav, folder, progress)
                except Problem as e:
                    refused.append(e)
                    raise

            try:  # as OpenSing does it: the add-on's voices.wav (and lead.wav), and the rest worked out from them
                make.ffmpeg("-i", path, "-map", "0:a:0", "-t", 60, "-ar", 44100, "-ac", 2, "-c:a", "pcm_f32le", tmp / "mix.wav")
                seconds = make.split(tmp / "mix.wav", tmp, lambda step: out.append(f"progress: {step}"), asked)
            except Exception as e:  # in a song, OpenSing would separate it itself
                if refused:
                    return out + [f"It passed, in its own words: {e}. OpenSing would separate this song itself.", "That has the right shape."], True
                faults.append(f"it failed, so OpenSing would separate the song itself: {type(e).__name__}: {e}")
            else:
                out.append(f"It separated {seconds:.1f} seconds (the first minute at most). OpenSing made from it: "
                           + ", ".join(sorted(p.name for p in tmp.iterdir() if p.name != "mix.wav")))
    elif what in ("tracks", "song-effect"):  # [choice] [audio file]: its first minute as every track (nothing is separated), or a few made here
        import numpy as np
        import soundfile as sf
        effect, choice = what == "song-effect" and addon._song_effect, None
        if effect:  # the choice named first, else its first; the song would play as it is if it goes wrong
            values = [c["value"] for c in effect["choices"]]
            choice = words.pop(0) if words and words[0] in values else values[0]
            text = " ".join(words)
            mine = lambda tracks, song, progress: effect["render"](tracks, choice, song, progress)
        else:
            mine = what == "tracks" and addon._steps.get("tracks")
        path, kept = Path(text) if text else None, "the song would play as it is" if effect else "OpenSing would keep its own tracks"
        if not mine or (path and not path.is_file()):
            return ["There's no such audio file, or this add-on " + ("has no effect on one song" if what == "song-effect" else "doesn't work on the tracks")], False
        with tempfile.TemporaryDirectory() as tmp:
            tmp, rate = Path(tmp), 44100
            if path:
                make.ffmpeg("-i", path, "-map", "0:a:0", "-t", 60, "-ar", rate, "-ac", 2, "-c:a", "pcm_f32le", tmp / "mix.wav")
                mix = sf.read(tmp / "mix.wav", dtype="float32", always_2d=True)[0]
                made = {"backing": mix, "lead": mix, "bvox": mix}
            else:  # music all through, a voice with a quiet gap and a little bleed, quieter backing vocals
                t, noise = np.arange(rate * 4) / rate, np.random.default_rng(1).normal(0, 0.003, rate * 4)
                voice = np.where((t > 1.5) & (t < 2.5), 0, 0.4 * np.sin(2 * np.pi * 440 * t)) + noise
                made = {"backing": 0.3 * np.sin(2 * np.pi * 220 * t), "lead": voice, "bvox": 0.3 * voice}
            tracks = {}
            for name, audio in made.items():
                tracks[name] = tmp / f"{name}.wav"
                sf.write(tracks[name], np.broadcast_to(np.reshape(audio, (len(audio), -1)), (len(audio), 2)).astype("float32"), rate, subtype="FLOAT")
            level = lambda p: float(np.sqrt(np.mean(np.square(sf.read(p, dtype="float32")[0]))))
            before = {name: level(p) for name, p in tracks.items()}
            song = {"id": "AAAAAAAAAAA", "title": "A Song", "artist": "An Artist"} if effect else \
                {"title": "A Song", "artist": "An Artist", "duet": False, "duration": round(sf.info(str(tracks["lead"])).duration, 1)}
            # the strongest frequency in the lead, to hear a key change by
            pitch = lambda p: (lambda a: float(np.argmax(np.abs(np.fft.rfft(a[:, 0]))) * rate / len(a)))(sf.read(p, dtype="float32", always_2d=True)[0])
            refused, heard = [], pitch(tracks["lead"])

            def asked(tracks, song, progress):  # a Problem from the add-on itself is a refusal; OpenSing's own checks aren't
                try:
                    return mine(tracks, song, progress)
                except Problem as e:
                    refused.append(e)
                    raise

            try:
                (tmp / "copies").mkdir()
                edited, note = make.edit_tracks(asked, tracks, song, lambda step: out.append(f"progress: {step}"), tmp / "copies")
            except Exception as e:  # in a song, OpenSing would keep its own
                if refused:
                    return out + [f"It passed, in its own words: {e}. {kept[0].upper() + kept[1:]}.", "That has the right shape."], True
                return out + [f"WRONG: {kept}: {type(e).__name__}: {e}"], False
            out += ([f"Its note for the log: {note}"] if note else []) + [
                f"{name}: loudness (RMS) {before[name]:.4f} -> {level(p):.4f}" for name, p in edited.items()] \
                + ([f"{choice}: the lead's strongest frequency {heard:.1f} Hz -> {pitch(edited['lead']):.1f} Hz, at the same length"] if effect else [])
    elif what == "credits":  # title= artist= singers=A,B duet=yes|no: a song about to be made, from a file
        mine = addon._steps.get("credits")
        if not mine:
            return ["This add-on doesn't do the credits"], False
        more = values_from([w for w in words if "=" in w])
        title, artist, duet = more.get("title", "A Song"), more.get("artist", "An Artist"), {"yes": True, "no": False}.get(more.get("duet"))
        named = [make.norm(x) for x in more["singers"].split(",") if x.strip()] if "singers" in more else make.singers_of(make.tagged(artist))
        try:
            answer = mine({"title": title, "artist": artist, "singers": named, "duet": duet, "source": "file"})
        except Problem as e:
            return out + [f"It passed, in its own words: {e}. OpenSing would keep its own credits.", "That has the right shape."], True
        except Exception as e:  # in a song, OpenSing would keep its own
            return out + [f"WRONG: it failed, so OpenSing would keep its own credits: {type(e).__name__}: {e}"], False
        show(answer)
        try:
            got = make.credits_from(answer)
        except ValueError as e:
            faults.append(f"its answer can't be used, so OpenSing would keep its own credits: {e}")
        else:
            n = make.how_many(got.get("singers", None if "artist" in got else named), make.tagged(got.get("artist", artist)))  # named: as OpenSing read them
            kind = "a duet" if duet is True or (duet is None and n == 2) else "a group" if duet is None and n > 2 else "one singer's"
            out.append(f"OpenSing would make {got.get('title', title)!r} by {got.get('artist', artist)!r} as {kind} song"
                       + (" (the host's choice)" if duet is not None else "") + ". Names it didn't give may still be tidied, as any song's are.")
    elif what == "lyrics":
        if not addon._lyrics:
            return ["This add-on has no place to find lyrics"], False
        path = Path(text) if text else None
        words = next((w for w in (find({"title": path.stem if path else "", "artist": "", "duration": 0, "file": str(path) if path else None})
                                  for find in addon._lyrics) if w), None)
        if words is not None and not isinstance(words, str):
            faults.append(f"it must return text or None, not {type(words).__name__}")
        else:
            out.append("None: it passes, so OpenSing would look the words up" if words is None else words[:600])
    elif what == "effect":
        mine = [e for e in addon._effects if e["name"] == text or not text]
        if not mine:
            return [f"This add-on has no effect{' called ' + repr(text) if text else ''}"], False
        try:
            import numpy as np
        except ImportError:
            return ["Trying an effect needs numpy in this Python:  pip install numpy"], False
        import time
        rate, block = 48000, 128  # the smallest blocks the voice mix uses, so the hardest case
        # An effect with song=True hears a made-up song: one long line, its guide a steady note a semitone above the
        # made-up voice (165 Hz), so an effect that follows the guide has something to do.
        t = np.arange(GUIDE_RATE * 4) / GUIDE_RATE
        tune = song_for({"lines": [{"i": 0, "t": 0.0, "e": 4.0, "words": [{"w": "La", "t": 0.0, "e": 4.0}]}]},
                        {"lead": (0.3 * np.sin(2 * np.pi * 165 * 2 ** (1 / 12) * t)).astype(np.float32)})
        now = {"pos": 1.0, "lines": tune["lines"], "guide": tune["guide"], "guide_rate": GUIDE_RATE, "part": None}
        mine = [{**e, "create": (lambda make: lambda rate: (lambda p: lambda x, amount: p(x, amount, now))(make(rate)))(e["create"])}
                if e.get("song") else e for e in mine]
        for e in mine:
            worst = 0.0
            try:
                process = e["create"](rate)
                rng = np.random.default_rng(1)
                for amount in (0.05, 0.5, 1.0):
                    for _ in range(rate // block // 3):
                        x = (rng.standard_normal(block) * 0.2).astype(np.float32)
                        began = time.perf_counter()
                        y = np.asarray(process(x, amount))
                        worst = max(worst, time.perf_counter() - began)
                        if y.shape != x.shape:
                            faults.append(f"{e['name']}: it was given {block} samples and returned {y.shape}; it must return as many")
                        elif not np.isfinite(y).all():
                            faults.append(f"{e['name']}: it returned something that isn't a number (nan or inf)")
                        if faults:
                            break
                    if faults:
                        break
            except Exception as err:
                faults.append(f"{e['name']}: it failed: {err!r}")
            share = worst / (block / rate)
            out.append(f"{e['label']}: its slowest block took {worst * 1000:.2f} ms, {share:.0%} of the time a block lasts.")
            if not faults:  # does it do anything, and what does it sound like?
                heard = hear_effect(e, rate, block, np)
                out += heard["lines"]
                faults += heard["faults"]
            if share > 0.5:
                faults.append(f"{e['name']}: too slow for live sound. A block must take under half the time it lasts, or the effect is switched off")
    elif what == "listener":  # [singers=Ann,Ben] [recording] [guide]: a recording as the microphones (a channel each, four
        # at most), its guide another file or the recording itself, all in one line; without files, a made-up singer
        if not addon._listeners:
            return ["This add-on has no listener"], False
        import time
        import numpy as np
        rate, block = 48000, 480
        more = values_from([w for w in words if "=" in w])
        files = [Path(w) for w in words if "=" not in w][:2]
        if any(not f.is_file() for f in files):
            return ["There's no such audio file"], False
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            if files:
                import soundfile as sf
                make.ffmpeg("-i", files[0], "-map", "0:a:0", "-t", 60, "-ar", rate, "-c:a", "pcm_f32le", tmp / "mics.wav")
                mics = sf.read(tmp / "mics.wav", dtype="float32", always_2d=True)[0][:, :4]
                make.ffmpeg("-i", files[-1], "-map", "0:a:0", "-t", 60, "-ac", 1, "-ar", GUIDE_RATE, "-f", "f32le", tmp / "lead.f32")
                lead = np.fromfile(tmp / "lead.f32", np.float32)
            else:  # a sung note, then a gap, then another, on microphone 1; the guide sings the same
                t = np.arange(rate * 4) / rate
                sung = sum(np.sin(2 * np.pi * f * n * t) / n for n in (1, 2, 3) for f in [np.where(t < 2, 220.0, 247.0)])
                mics = (0.2 * np.where((t > 1.8) & (t < 2.2), 0, sung)).astype(np.float32)[:, None]
                g = np.arange(GUIDE_RATE * 4) / GUIDE_RATE
                lead = (0.2 * sum(np.sin(2 * np.pi * np.where(g < 2, 220.0, 247.0) * n * g) / n for n in (1, 2, 3))).astype(np.float32)
            seconds = len(mics) / rate
            song = song_for({"id": "AAAAAAAAAAA", "title": "A Song", "artist": "An Artist",
                             "singers": [s.strip() for s in more.get("singers", "Ann").split(",") if s.strip()],
                             "lines": [{"i": 0, "t": 0.0, "e": round(seconds, 2), "words": [{"w": "La", "t": 0.0, "e": round(seconds, 2)}]}]}, {"lead": lead})
            for e in addon._listeners:
                began = time.perf_counter()
                try:
                    made = e["create"](rate, song)
                    hear, done = (made.get("hear"), made.get("done")) if isinstance(made, dict) else (getattr(made, "hear", None), getattr(made, "done", None))
                    if not callable(hear):
                        raise ValueError("create must return something with hear(mics, pos)")
                    for at in range(0, len(mics) - block + 1, block):
                        heard = mics[at:at + block].copy()
                        # mix=True: the party's sound too, here the microphones together in both channels (no song plays)
                        hear(heard, at / rate, np.repeat(heard.mean(axis=1, keepdims=True), 2, axis=1)) if e.get("mix") else hear(heard, at / rate)
                    took = time.perf_counter() - began
                    said = done() if callable(done) else None
                except Exception as err:
                    faults.append(f"{e['name']}: it failed: {err!r}")
                    continue
                out.append(f"{e['label']}: it heard {seconds:.1f} seconds of {mics.shape[1]} microphone{'s' if mics.shape[1] > 1 else ''} in {took:.2f} seconds.")
                out.append(f"done() said: {said}" if said is not None else "done() said nothing (None), so nothing would be shown")
                if said is not None and not isinstance(said, str):
                    faults.append(f"{e['name']}: done() must return text or None, not {type(said).__name__}")
                if took > seconds * 0.5:
                    faults.append(f"{e['name']}: it takes more than half the time the song lasts, so with other work at a party it would fall behind and be switched off")
    elif what == "output":  # [recording]: the party's sound, a recording (stereo, a minute at most) or a made-up tune, block by
        # block as the voice mix hands it over, as fast as play() takes it; then close(). This opens what the add-on opens.
        if not addon._outputs:
            return ["This add-on has no output"], False
        import time
        import numpy as np
        rate, block = 48000, 128
        files = [Path(w) for w in words if "=" not in w][:1]
        if any(not f.is_file() for f in files):
            return ["There's no such audio file"], False
        with tempfile.TemporaryDirectory() as tmp:
            if files:
                import soundfile as sf
                make.ffmpeg("-i", files[0], "-map", "0:a:0", "-t", 60, "-ac", 2, "-ar", rate, "-c:a", "pcm_f32le", Path(tmp) / "party.wav")
                sound = sf.read(Path(tmp) / "party.wav", dtype="float32", always_2d=True)[0]
            else:  # two seconds of a soft chord
                t = np.arange(rate * 2) / rate
                sound = np.repeat((0.1 * sum(np.sin(2 * np.pi * f * t) for f in (220, 277, 330)))[:, None], 2, axis=1).astype(np.float32)
        seconds = len(sound) / rate
        for e in addon._outputs:
            try:
                made = e["open"](rate, 2)
                play, close = (made.get("play"), made.get("close")) if isinstance(made, dict) else (getattr(made, "play", None), getattr(made, "close", None))
                if not callable(play) or not callable(close):
                    raise ValueError("open must return something with play(block) and close()")
                began, worst = time.perf_counter(), 0.0
                for at in range(0, len(sound) - block + 1, block):
                    one = time.perf_counter()
                    play(sound[at:at + block].copy())
                    worst = max(worst, time.perf_counter() - one)
                took = time.perf_counter() - began
                close()
            except Exception as err:
                faults.append(f"{e['name']}: it failed: {err!r}")
                continue
            out.append(f"{e['label']}: it took {seconds:.1f} seconds of sound in {took:.2f} seconds; its slowest play() took {worst * 1000:.2f} ms "
                       f"of the {block / rate * 1000:.1f} ms a block lasts.")
            if took > seconds * 0.5:
                faults.append(f"{e['name']}: it takes more than half the time the sound lasts, so with other work at a party it would fall behind and be switched off")
    elif what == "card":
        said = report()[addon.name]
        show(said)
        status = said.get("status", {})
        if isinstance(status, dict) and isinstance(status.get("text"), dict):  # OpenSing's own sentence: addons.status.failed
            faults.append("its status() failed, so its card would show that error to the host")
    elif what in actions:
        try:
            values = values_from(arg)
            for f in addon._card["fields"]:  # typed here as text; the app sends a switch as yes or no, a slider as a number, a list as a list
                if f["name"] in values and f.get("kind") == "switch":
                    values[f["name"]] = str(values[f["name"]]).lower() in ("1", "true", "yes", "on")
                elif f["name"] in values and f.get("kind") == "slider":
                    values[f["name"]] = float(values[f["name"]])
                elif f["name"] in values and f.get("kind") == "list" and isinstance(values[f["name"]], str):
                    values[f["name"]] = values[f["name"]].split(",")  # words=Ann,Bob
            said = lambda words, done=None, total=None: out.append(f"progress: {words}" + (f" ({done} of {total})" if total else ""))
            out.append(str(run_action(addon, what, values, said)))
        except Problem as e:
            out.append(f"It refused, in its own words: {e}")
        except ValueError as e:
            return [str(e)], False
    else:
        return [f"There's no {what!r} to try. Without anything after the folder, it lists what this add-on offers."], False
    outbox = None
    if Secrets.trying and Secrets.used:
        out.append(f"Note: this Python has no keychain library, so under try secrets were kept in a plain file, {Secrets.trying}. Use made-up ones.")
    out += [f"WRONG: {fault}" for fault in faults]
    if what and not faults:
        out.append("That has the right shape.")
    return out, not faults


def check():
    global outbox
    global ROOT, STATE, VERSION
    import types
    example = Path(__file__).resolve().parent.parent / "examples" / "addons" / "hello"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for name, about, code in [
            ("broken", '{"name": "broken", "api": 1}', "def setup(opensing):\n    raise RuntimeError('no')\n"),
            ("nameless", '{"name": "nameless", "api": 1}', "def setup(opensing):\n    opensing.card(fields=[{'kind': 'list'}])\n"),
            ("newer", '{"name": "newer", "api": 99}', "def setup(opensing):\n    pass\n"),
            ("off", '{"name": "off", "api": 1}', "def setup(opensing):\n    pass\n"),
            ("Bad Name", '{"name": "Bad Name", "api": 1}', "def setup(opensing):\n    pass\n"),
            ("sloppy", '{"name": "sloppy", "api": 1}', "def setup(opensing):\n    opensing.store(lambda q: [{'id': 'short', 'title': 1}], lambda s, f, p: {'files': ['x.mp3']})\n"),
        ]:
            (tmp / "addons" / name).mkdir(parents=True)
            (tmp / "addons" / name / "addon.json").write_text(about)
            (tmp / "addons" / name / "addon.py").write_text(code)
        tmp = tmp.resolve()  # a Mac's temporary folder is a link: an add-on in it would look like one being built
        ROOT, STATE = tmp / "addons", tmp / "addons.json"
        STATE.write_text(json.dumps({"off": ["off", "sloppy"], "local": [str(example)]}))
        make.DATA = tmp
        loaded.clear()
        logging.disable(logging.WARNING)
        assert sorted(load()) == ["broken", "hello", "nameless", "newer"], sorted(loaded)
        assert loaded["nameless"].error == 'A "list" field needs a "name"' and report()["nameless"]["error"], "a list without a name: only its own card says so"
        assert loaded["broken"].error == "no" and "another version" in loaded["newer"].error and not loaded["hello"].error
        hello = loaded["hello"]
        assert [(s["title"], s["store"]) for s in find("say hello")] == [("Hello", "Hello")] and find("zzz") == [] and sources() == [], "a store's song says which store"
        assert fetch("AAAAAAAAAAA", tmp, print) is None, "a song no store has"
        (tmp / "song").mkdir()
        got = fetch("hello-addon", tmp / "song", lambda text: None)
        assert got["files"] == ["backing.m4a", "lead.m4a", "lyrics.json"] and faults_in_song(got, tmp / "song") == [], "the example's song is a whole song"
        # What a store hands over is plain JSON well inside a message to the party, with a stats "maker" the server can
        # compare; a name in "files" that isn't text is a fault, and only the table's names are looked for on disk.
        for bad, says in [({"duration": float("nan")}, "plain JSON"), ({"stats": {"p": tmp}}, "plain JSON"), ({"title": "x" * 16_001}, "too long: at most 16,000"),
                          ({"stats": {"x": "y" * 4_001}}, "\"stats\" is too long"), ({"stats": {"maker": {"valueOf": 1, "toString": 1}}}, "\"maker\" must be a number"),
                          ({"stats": {"maker": True}}, "\"maker\" must be a number"), ({"files": [*got["files"], 7, ["x"]]}, "\"files\" has 7"),
                          ({"files": [*got["files"], ["x"]]}, "\"files\" has ['x']"), ({"files": "backing.m4a"}, "must be a list")]:
            faults = faults_in_song({**got, **bad}, tmp / "song")
            assert any(says in f for f in faults), (bad, faults)
        faults = faults_in_song({**got, "files": [*got["files"], "../song/backing.m4a"]}, tmp / "song")
        assert len(faults) == 1 and "isn't one of" in faults[0], faults
        # lyrics.json: read only when at most 2 MB, and its "lines" a list; one too deep to read is a fault, not a crash.
        (tmp / "lyr").mkdir()
        for name in got["files"]:
            (tmp / "lyr" / name).write_bytes((tmp / "song" / name).read_bytes())
        for words, says in [('{"lines": "abc"}', '"lines" must be a list'), ("[" * 100_000, "can't be read"), (" " * (2 * 1024 * 1024 + 1), "too big")]:
            (tmp / "lyr" / "lyrics.json").write_text(words)
            faults = faults_in_song(got, tmp / "lyr")
            assert any(says in f for f in faults), (says, faults)
        (tmp / "lyr" / "lyrics.json").write_text(json.dumps({"lines": [1] * 10_000}))
        assert faults_in_song(got, tmp / "lyr")[-6:] == [f"lyrics.json: line {n} needs \"t\", \"e\" (seconds) and \"words\"" for n in range(5)] + [
            "lyrics.json: and more lines like those"] and len(faults_in_song(got, tmp / "lyr")) == 6, "a few, not ten thousand"
        # A store browsed a page at a time: pages and "more", at most 50 shown, a plain list for the last page, a bad
        # song left out, a failure in its own words or in OpenSing's.
        crate = loaded["crate"] = Addon(tmp, {"name": "crate", "title": "Crate"})
        crated = [{"id": f"crate{n:06d}", "title": f"Song {n}", "artist": "", "duration": 1, "kind": "audio"} for n in range(60)]

        def pages(page):
            if page > 2:
                raise Problem("The crate is locked") if page == 3 else RuntimeError("down")
            if page == 2:
                return [crated[0], {"id": "short", "title": "x"}, "junk", {"id": "crate000001"}, {"id": "crate000002", "title": " 	 "}]
            return {"items": crated[page * 55:page * 55 + 55], "more": page == 0}
        crate.store(lambda q: [], lambda s, f, p: None, browse=pages)
        assert browsable() == [{"id": "hello", "title": "Hello"}, {"id": "crate", "title": "Crate"}] and hello_parts()["browse"] == browsable()
        assert browse("hello", 0) == ([{k: v for k, v in find("hello")[0].items() if k != "store"}], False, "") and browse("hello", 1) == ([], False, ""), "the example's one song"
        assert browse("crate", 0) == (crated[:50], True, "") and browse("crate", 1) == (crated[55:], False, "")
        assert browse("crate", 2) == ([crated[0]], False, ""), "a plain list is the last page, without its bad songs"
        assert browse("crate", 3) == ([], False, "The crate is locked") and browse("crate", 4) == ([], False, "Crate can’t show its songs right now. Try again soon.")
        # A page too long to send: names cut as the party keeps them, then songs dropped from its end, with more pages.
        crated[:] = [{"id": f"crate{n:06d}", "title": "🍌" * 200, "artist": "é" * 200, "duration": 1, "kind": "audio", "junk": "x" * 9000} for n in range(50)]
        long, more, _ = browse("crate", 0)
        assert 0 < len(long) < 50 and more and len(json.dumps(long)) <= BROWSE_ROOM and long[0] == {
            "id": "crate000000", "title": "🍌" * 150, "artist": "é" * 100, "duration": 1, "kind": "audio"}, (len(long), long[0])
        assert browse("gone", 0)[2] == Said("addon.noStore") and browse("nameless", 0)[2], "an add-on without a store to browse"
        del loaded["crate"]
        said = report()["hello"]
        assert said["title"] == "Hello" and said["fields"][0]["name"] == "greeting" and said["actions"][0] == {"name": "save", "label": "Save", "primary": True}
        assert said["status"]["text"].startswith("It says: Hello.") and "run" not in json.dumps(report())
        assert run("hello", "save", {"greeting": "Ciao"}) == "Saved." and report()["hello"]["status"]["values"] == {"greeting": "Ciao"}
        # A keychain that refuses a read (a Mac's Deny, keyring's KeyringLocked): asked once, then not saved for the rest of
        # the app's session, in every process of it (a card's button runs in its own), however many ask at once. The card
        # says so, with its own words after. Saving it again writes it without reading first, and it is read again after.
        class Locked(Exception):
            pass

        class DeleteError(Exception):
            pass
        asked, kept, answers, stuck, gate = [], {}, [], set(), threading.Event()
        gate.set()

        def read(service, name):
            asked.append(name)
            assert gate.wait(5)
            got = answers.pop(0) if answers else kept.get(name)
            if isinstance(got, Exception):
                raise got
            return got

        def remove(service, name):
            if name in stuck:
                raise DeleteError("Can't delete password in keychain") from OSError(-25308, "Unknown Error")
            if name not in kept:  # as a Mac says it
                raise DeleteError("Can't delete password in keychain") from OSError(-25300, "Item not found")
            del kept[name]
        real_keyring, trying, session = sys.modules.get("keyring"), Secrets.trying, os.environ.get("OPENSING_SESSION")
        sys.modules["keyring"], Secrets.trying = types.SimpleNamespace(get_password=read, set_password=lambda s, n, v: kept.update({n: v}),
                                                                       delete_password=remove,
                                                                       errors=types.SimpleNamespace(KeyringLocked=Locked, PasswordDeleteError=DeleteError)), None
        os.environ["OPENSING_SESSION"] = "one"
        listed, hello.permissions = hello.permissions, ["keychain"]  # hello itself lists none
        try:
            answers.append(Locked("Can't get password from keychain: (-128, 'Keychain Access Denied')"))
            assert [hello.secrets.get("token") for _ in range(3)] == ["", "", ""] and asked == ["token.0"], asked
            assert Secrets(hello).get("token") == "" and asked == ["token.0"], "another process of the session doesn't ask either"
            os.environ["OPENSING_SESSION"] = "two"
            assert hello.secrets.get("token") == "" and asked == ["token.0"] * 2, "OpenSing started again: asked again"
            os.environ["OPENSING_SESSION"] = "one"
            said = report()["hello"]
            assert said["noPass"] and said["status"]["text"].startswith("It says: Ciao") and said["status"]["values"] == {"greeting": "Ciao"}, said
            # An add-on's text is never taken for one of OpenSing's own sentences.
            fake = make.FAR + json.dumps({"code": "addons.noPass"})
            sly = loaded["sly"] = Addon(tmp, {"name": "sly"})
            sly.card(status=lambda: {"text": {"code": "addons.noPass"}})
            sly.maker("sly", "Sly", print, ready=lambda: fake)
            sly.error = fake
            assert report()["sly"]["error"] == fake and isinstance(report()["sly"]["status"]["text"], str)
            assert [m["why"] for m in maker_list() if m["id"] == "sly"] == [fake], maker_list()
            del loaded["sly"]
            # A card whose status is only words, with a refused pass, next to a healthy one: both are sent.
            odd = loaded["odd"] = Addon(tmp, {"name": "odd"})
            odd.card(status=lambda: "only words")
            Secrets.refusals(add=(odd.secrets.service, "token"))
            cards = report()
            del loaded["odd"]
            assert cards["odd"]["noPass"] and cards["odd"]["status"] == {"text": "only words"} and cards["hello"]["status"]["values"] == {"greeting": "Ciao"}, cards["odd"]
            hello.secrets.set("token", "new")
            assert kept == {"token.0": "new"} and len(asked) == 2 and "noPass" not in report()["hello"]
            assert hello.secrets.get("token") == "new" and len(asked) == 4, "saved again: read again"
            # Two asking at once while the question is on the screen: one read, and the Deny answers both.
            gate.clear()
            answers.append(Locked("Keychain Access Denied"))
            got = []
            both = [threading.Thread(target=lambda: got.append(hello.secrets.get("other"))) for _ in range(2)]
            for t in both:
                t.start()
            time.sleep(0.2)
            gate.set()
            for t in both:
                t.join(5)
            assert got == ["", ""] and asked.count("other.0") == 1, asked
            # Any other failed read isn't a refusal: it fails as before, and the next read asks.
            answers.append(OSError("the keychain is busy"))
            try:
                hello.secrets.get("later")
                raise AssertionError("a failed read is raised")
            except OSError:
                pass
            kept["later.0"] = "ok"
            assert hello.secrets.get("later") == "ok"
            # Forget tries every part a pass can have: one it can't delete is raised, and a retry deletes it. A part
            # surely not there is fine. A pass too long for the parts isn't saved.
            kept.update({"long.0": "a", "long.1": "b"})
            stuck.add("long.1")
            try:
                hello.secrets.delete("long")
                raise AssertionError("a part that wasn't deleted is raised")
            except DeleteError:
                pass
            assert "long.0" not in kept and kept["long.1"] == "b"
            stuck.clear()
            hello.secrets.delete("long")
            assert not any(k.startswith("long.") for k in kept)
            try:
                hello.secrets.set("long", "x" * (Secrets.PART * Secrets.PARTS + 1))
                raise AssertionError("too long")
            except Problem:
                pass
            # Two refusals are two files, so neither overwrites the other; one whose file can't be written is kept in memory.
            Secrets.refusals(add=("a", "1"))
            Secrets.refusals(add=("b", "2"))
            data, make.DATA = make.DATA, tmp / "addons.json"  # a file: no folder can be made in it
            try:
                Secrets.refusals(add=("c", "3"))
            finally:
                make.DATA = data
            assert {("a", "1"), ("b", "2"), ("c", "3")} <= Secrets.refusals() and len(list((tmp / "refused-secrets").glob("one-*.json"))) >= 2
        finally:
            Secrets.trying, Secrets.refused, hello.permissions = trying, set(), listed
            for left in (tmp / "refused-secrets").glob("*"):
                left.unlink()
            if session is None:
                os.environ.pop("OPENSING_SESSION", None)
            else:
                os.environ["OPENSING_SESSION"] = session
            if real_keyring:
                sys.modules["keyring"] = real_keyring
            else:
                del sys.modules["keyring"]
        assert hello.settings.get("greeting") == "Ciao" and Settings("hello").file.parent == tmp / "addon-settings"
        for bad in (("hello", "nothing"), ("broken", "save"), ("missing", "save")):
            try:
                run(*bad, {})
                raise AssertionError(bad)
            except Problem:
                pass
        ready("http://127.0.0.1:1", {})
        emit("song_made", {"id": "AAAAAAAAAAA", "title": "A", "artist": "B", "duration": 1, "lyrics": "none"})
        assert hello.server == "http://127.0.0.1:1" and hello.settings.get("made") == 1
        # Trying an add-on from its folder says what's right and what's wrong with its answers.
        for args, right, has in [((example,), True, "It offers: a store, a card, a handler for song_made"), ((example, "find", "hello"), True, "right shape"), ((example, "browse"), True, "right shape"),
                                 ((example, "browse", "1"), True, "right shape"), ((tmp / "addons" / "sloppy", "browse"), False, "can't be browsed"),
                                 ((example, "fetch", "hello-addon"), True, "It wrote: backing.m4a"), ((example, "fetch", "AAAAAAAAAAA"), True, "OpenSing would make it"),
                                 ((example, "save", '{"greeting": ""}'), True, "Type a greeting first."), ((example, "search", "x"), False, "no source"),
                                 ((example, "save", ["greeting=Ciao bella"]), True, "Saved."), ((example, "save", "{greeting: x}"), False, "field=value"),
                                 ((tmp / "addons" / "sloppy", "find", "x"), False, 'WRONG: result 0: "id" must be exactly 11'),
                                 ((tmp / "addons" / "sloppy", "fetch", "x"), False, "WRONG: \"files\" must have lead.m4a"),
                                 ((tmp / "addons" / "sloppy", "fetch", "AAAAAAAAAAA"), False, "WRONG: \"title\" is missing"),
                                 ((tmp / "addons" / "broken",), False, "It didn't load: no"), ((tmp,), False, "isn't an add-on")]:
            lines, ok = try_out(*args)
            assert ok is right and has in "\n".join(lines), (args[1:], ok, lines)
        # The second example: an effect, a preset that uses it, and a slider on its card.
        tremolo = example.parent.parent.parent / "addons" / "tremolo"
        lines, ok = try_out(tremolo)
        assert ok and "the effect Tremolo (in the Sound tab" in lines[0] and "presets (Wobbly)" in lines[0], lines
        assert try_out(tremolo, "save", ["speed=8"])[0][0].startswith("Saved.")
        assert loaded["tremolo"].settings.get("speed") == 8.0 and report()["tremolo"]["fields"][0]["kind"] == "slider"
        assert effects()[0]["id"] == "fx-tremolo" and presets() == {"Wobbly": {"rev": 20, "fx-tremolo": 60}}
        # A folder and a list on a card: checked before the add-on gets them.
        folders = example.parent.parent.parent / "addons" / "banana-folders"
        (tmp / "bunch").mkdir()
        (tmp / "bunch" / "Ripe one.mp3").write_bytes(b"")
        assert try_out(folders, "save", json.dumps({"folder": f" {tmp / 'bunch'} ", "words": ["ripe", " ", "kiwi"]}))[0][0].startswith("Saved. 1 banana")
        assert loaded["banana-folders"].settings.get("words") == ["ripe", "kiwi"] and loaded["banana-folders"].settings.get("folder") == str(tmp / "bunch")
        assert report()["banana-folders"]["status"]["text"] == "1 banana in the folder. Found: ripe.", report()["banana-folders"]["status"]
        for bad, says in [({"folder": str(tmp / "nope")}, "there is no folder at"), ({"folder": 3}, "written as its path"), ({"words": "ripe"}, "items of text"),
                          ({"words": ["x"] * 101}, "at most 100 items"), ({"words": ["x" * 101]}, "at most 100 items"),
                          ({"words": ["香" * 100] * 9 + ["香" * 94]}, "too long to keep")]:
            try:
                run_action(loaded["banana-folders"], "save", bad)
                raise AssertionError(bad)
            except Problem as e:
                assert says in str(e), (bad, e)
        # A list at the most it can be, in letters that take 6 characters each to send: every card still fits.
        most = ["香" * 100] * 9 + ["香" * 93]
        assert len(json.dumps(most)) == 5998 and run_action(loaded["banana-folders"], "save", {"folder": "", "words": most}).startswith("Saved.")
        loaded["hello"] = hello  # another add-on beside it, with a card of its own
        cards = hello_parts()["addons"]
        assert "-left-out" not in cards and {"banana-folders", "hello"} <= set(cards) and cards["hello"]["status"]["text"], list(cards)
        assert cards["banana-folders"]["status"]["values"]["words"] == most and loaded["banana-folders"].settings.get("words") == most
        # A list kept before there was a limit, too long to send: left out, and both cards still fit.
        loaded["banana-folders"].settings.set("words", [f"{n:03}" + "w" * 77 for n in range(400)])
        cards = hello_parts()["addons"]
        assert "-left-out" not in cards and {"banana-folders", "hello"} <= set(cards) and cards["banana-folders"]["tooLong"] == ["words"], list(cards)
        assert cards["banana-folders"]["status"]["values"] == {"folder": ""} and len(loaded["banana-folders"].settings.get("words")) == 400
        # Words kept as text by an older OpenSing: one item on the card, and too long a one is refused on Save.
        loaded["banana-folders"].settings.set("words", " ripe ")
        assert report()["banana-folders"]["status"]["values"]["words"] == ["ripe"]
        try:
            loaded["banana-folders"]._card["actions"][0]["run"]({"folder": "", "words": "x" * 101})
            raise AssertionError("a long word kept as text")
        except Problem as e:
            assert "Words to look for" in str(e), e
        # Fields given as a generator are checked and kept, not used up.
        kept = hello._card
        hello.card(fields=(f for f in [{"name": "w", "kind": "list"}]))
        assert [f["name"] for f in hello._card["fields"]] == ["w"]
        hello._card = kept
        # A pack: data in addon.json, presets and song lists, and nothing of it runs, not even an addon.py beside it.
        fruit = tmp / "addons" / "fruit"
        fruit.mkdir()
        (fruit / "addon.json").write_text(json.dumps({"name": "fruit", "api": 1, "pack": True, "presets": {"Ripe": {"rev": 30}},
                                                      "lists": [{"name": "Bananas", "songs": [{"title": "Day-O", "artist": "Harry Belafonte"}, {"title": " "}]}]}))
        lines, ok = try_out(fruit)
        assert ok and "presets (Ripe" in lines[0] and "song lists (1), under Songs" in lines[0], lines
        assert presets() == {"Ripe": {"rev": 30}} and pack_lists() == {"type": "packLists", "lists": [{"pack": "fruit", "name": "Bananas", "songs": [{"title": "Day-O", "artist": "Harry Belafonte"}]}]}
        (fruit / "addon.py").write_text("def setup(o):\n    raise RuntimeError('a pack ran code')\n")
        assert try_out(fruit)[1], "a pack's addon.py is never run"
        (fruit / "addon.json").write_text('{"name": "fruit", "api": 1, "pack": true, "lists": [{"name": "Empty"}]}')
        assert 'needs a "name"' in try_out(fruit)[0][0]
        # A language pack: words only, for the party to give to the pages. English is OpenSing's own, and can't be replaced.
        speech = lambda **x: (fruit / "addon.json").write_text(json.dumps({"name": "fruit", "api": 1, "pack": True, "language": {"code": "it", "name": "Italiano", "texts": {"a.b": {"text": "Ciao", "by": "ai"}, "a.c": "Sì"}, **x}}))
        speech()
        lines, ok = try_out(fruit)
        assert ok and "the language Italiano" in lines[0], lines
        assert language_messages() == [{"type": "languages", "codes": ["it"]}, {"type": "language", "code": "it", "name": "Italiano", "texts": {"a.b": "Ciao", "a.c": "Sì"}, "beta": True}]
        # Every language OpenSing has a pack for, all at once (#300).
        ours = [json.loads(p.read_text(encoding="utf-8")).get("language") for p in (Path(__file__).parent.parent / "addons").glob("*/addon.json")]
        packs = {f"pack-{x['code']}": types.SimpleNamespace(name=f"pack-{x['code']}", _texts={}, _language=language(x)) for x in ours if x}
        others = dict(loaded)
        loaded.clear()
        loaded.update(packs)
        first, *each = language_messages()
        loaded.clear()
        loaded.update(others)
        assert len(packs) > 20 and sorted(m["code"] for m in each) == sorted(first["codes"]) == sorted(x["code"] for x in ours if x), first
        said = {k: {"text": "x", "by": "person", "of": hashlib.sha256(f"{e['text']}\n{e.get('note', '')}".encode()).hexdigest()[:8]} for k, e in make.english().items()}
        some = lambda n, **w: {**said, **{k: {**said[k], **w} for k in list(said)[:n]}}
        assert [unchecked(some(n, by="ai")) for n in (0, 1, len(said) // 10, len(said) // 10 + 1)] == [False, False, False, True], "a tenth may wait for its check"
        assert unchecked({**some(len(said) // 5, of="00000000"), "a.b": {"text": "x", "by": "ai"}}) and not unchecked(some(len(said), of="00000000")), "out of date counts, once an AI wrote some"
        for bad in ({"code": "en"}, {"code": "EN"}, {"code": "../it"}, {"code": 7}, {"name": " "}, {"texts": {}}, {"texts": ["x"]}, {"texts": {"a": 1}}, {"texts": {"a": ""}}, {"texts": {"a": "x" * 2001}}, {"texts": {"a": "\ud83c"}},
                    {"name": "\ud83c"}, {"texts": {"a" * 500_000: "x"}}):
            speech(**bad)
            assert try_out(fruit)[0][0].startswith("It didn't load") and language_messages() == [{"type": "languages", "codes": []}], bad
        # A pack's sound cards: the same layout as opensing.sound_card's, twenty at most, and one that isn't right isn't loaded.
        (fruit / "addon.json").write_text(json.dumps({"name": "fruit", "api": 1, "pack": True, "sound_cards": [
            {"match": "BIG Desk", "inputs": [9, 10, 11, 12, 13], "outputs": [3, 4], "blocksize": 64}] * 25}))
        lines, ok = try_out(fruit)
        assert ok and "the layout of sound cards named big desk" in lines[0] and len(sound_cards()) == 20, lines
        assert sound_cards()[0] == {"match": "big desk", "inputs": [9, 10, 11, 12], "outputs": [3, 4], "latency": None, "blocksize": 64, "rate": None, "from": "fruit"}
        good = {"match": "Desk", "latency": 0.005, "blocksize": 0, "rate": 44100}
        (fruit / "addon.json").write_text(json.dumps({"name": "fruit", "api": 1, "pack": True, "sound_cards": [good]}))
        assert try_out(fruit)[1] and sound_cards() == [{"match": "desk", "inputs": [], "outputs": [], "latency": 0.005, "blocksize": 0, "rate": 44100, "from": "fruit"}], sound_cards()
        for bad in ([{"inputs": [1]}], [{"match": "x", "driver": "ASIO"}], ["x"], [{"match": "x", "inputs": ["one"]}], [good, {"match": " "}], [good, {"match": 7}],
                    [good, {"match": "x", "rate": 0}], [good, {"match": "x", "rate": "fast"}], [good, {"match": "x", "latency": "lowest"}],
                    [good, {"match": "x", "latency": -1}], [good, {"match": "x", "blocksize": 64.5}], [good, {"match": "x", "blocksize": -64}]):
            (fruit / "addon.json").write_text(json.dumps({"name": "fruit", "api": 1, "pack": True, "sound_cards": bad}))
            assert try_out(fruit)[0][0].startswith("It didn't load") and not sound_cards(), bad
        # One made for a newer OpenSing says so, pack or code, instead of failing on what this one lacks.
        (fruit / "addon.json").write_text('{"name": "fruit", "api": 1, "opensing": "99.0.0"}')
        assert try_out(fruit)[0] == ["It didn't load: It needs OpenSing 99.0.0 or newer. Update OpenSing to use it."]
        (fruit / "addon.json").write_text('{"name": "fruit", "api": 1}')
        (fruit / "addon.py").unlink()
        assert try_out(fruit)[0] == ["It didn't load: It needs an addon.py, or \"pack\": true in addon.json"]
        cases, this = json.loads((example.parent.parent.parent / "test" / "opensing-versions.json").read_text(encoding="utf-8")), VERSION
        VERSION = cases["version"]
        for v, want in cases["cases"]:  # the same cases as the app's
            said = needs_newer({"opensing": v})
            assert said == {"": "", "newer": f"It needs OpenSing {v} or newer. Update OpenSing to use it.", "bad": 'Its "opensing" must be a version like 0.2.6.'}[want], (v, said)
        VERSION = this
        assert needs_newer({}) == ""
        # Two more events: bananas for each new singer, and a count of the songs waiting.
        banana = example.parent.parent.parent / "addons" / "banana-welcome"
        lines, ok = try_out(banana, "event", ["singer_joined", "singer=Ann"])
        assert ok and lines[0] == "burst('🍌', by='Ann', where='across')" and lines[1].startswith("singer_joined was sent"), lines
        assert try_out(banana, "event", ["queue_changed", "songs=1"])[0][0] == "show('tv'): 🍌 1 song in the bunch"
        assert try_out(banana, "event", ["queue_changed", "songs=0"])[0][0].strip() == "show('tv'):", "an empty queue takes the count away"
        lines, ok = try_steps(banana, ["event", "singer_joined", "singer=Bob", "--then", "event", "queue_changed", "songs=2"])  # a party moment
        assert ok and lines[0] == "Step 1: event singer_joined singer=•••" and lines[1] == "burst('🍌', by='Bob', where='across')", lines
        assert "Step 2: event queue_changed songs=•••" in lines and "show('tv'): 🍌 2 songs in the bunch" in lines, lines
        # Steps: no value is shown, a choice that isn't there or a press that crashes is wrong, and the rest still run.
        (tmp / "addons" / "steps").mkdir()
        (tmp / "addons" / "steps" / "addon.json").write_text('{"name": "steps", "api": 1}')
        (tmp / "addons" / "steps" / "addon.py").write_text(
            "def setup(o):\n"
            "    o.card('', [{'name': 'pass', 'label': 'Pass', 'kind': 'secret'}], [{'name': 'save', 'label': 'Save', 'run': lambda v: 'Saved.'}])\n"
            "    o.now_buttons(['1'], lambda entry, guest, choice: 1 / 0)\n"
            "    o.on('song_ended', lambda entry: (o.show('tv', 'Ending'), 1 / 0))\n"
            "    o.on('song_started', lambda entry: None)\n")
        steps = tmp / "addons" / "steps"
        lines, ok = try_steps(steps, ["save", "pass=dummy-pass", "note=hi", "--then", "save", '{"pass": "dummy-pass"}', "--then", "card"])
        assert ok and lines[0] == "Step 1: save pass=••• note=•••" and "Step 2: save {…}" in lines and "dummy-pass" not in "\n".join(lines), lines
        (tmp / "addons" / "unset").mkdir()
        (tmp / "addons" / "unset" / "addon.json").write_text('{"name": "unset", "api": 1}')
        (tmp / "addons" / "unset" / "addon.py").write_text("def setup(o):\n    raise RuntimeError('no')\n")
        lines, ok = try_steps(tmp / "addons" / "unset", ["save", "pass=dummy-pass", "--then", "card"])
        assert not ok and lines[0] == "Step 1: save pass=•••" and "dummy-pass" not in "\n".join(lines), lines
        lines, ok = try_steps(steps, ["now", "bogus", "--then", "event", "song_started"])
        assert not ok and "WRONG: it has no choice 'bogus'" in lines and "Step 2: event song_started" in lines, lines
        lines, ok = try_steps(steps, ["now", "1", "--then", "event", "song_ended", "--then", "event", "song_started"])
        assert not ok and "WRONG: it failed: ZeroDivisionError('division by zero')" in lines and lines[-1] == "That has the right shape.", lines
        assert len([x for x in lines if "ZeroDivisionError" in x]) == 2 and loaded["steps"].closed, lines
        ended = lines.index("Step 2: event song_ended")
        assert lines[ended + 1:ended + 3] == ["show('tv'): Ending", "WRONG: it failed: ZeroDivisionError('division by zero')"], lines
        # A credits step tried: it gets the song with its singers as OpenSing reads them; an answer that can't be used
        # and a crash are wrong (OpenSing would keep its own credits), a refusal in its own words is fine.
        (tmp / "addons" / "credit").mkdir()
        (tmp / "addons" / "credit" / "addon.json").write_text('{"name": "credit", "api": 1}')
        (tmp / "addons" / "credit" / "addon.py").write_text(
            "def setup(o):\n"
            "    def tidy(song):\n"
            "        if song['title'] == 'No':\n"
            "            raise o.Problem('Not mine')\n"
            "        return {'singers': 'Ann'} if song['title'] == 'Junk' else {'title': song['title'] + '!', 'singers': song['singers'] + [str(1 / len(song['artist']))]}\n"
            "    o.step('credits', tidy)\n")
        credit = tmp / "addons" / "credit"
        lines, ok = try_out(credit, "credits", ["title=Hi", "artist=Ann feat. Bob"])
        assert ok and '"ann",\n    "bob"' in lines[0] and lines[-2].startswith("OpenSing would make 'Hi!' by 'Ann feat. Bob' as a group song."), lines
        assert try_out(credit, "credits", ["title=Hi", "artist=Ann feat. Bob", "duet=yes"])[0][-2].startswith("OpenSing would make 'Hi!' by 'Ann feat. Bob' as a duet song (the host's choice).")
        assert try_out(credit, "credits", ["title=Junk"])[0][-1] == "WRONG: its answer can't be used, so OpenSing would keep its own credits: singers must be a list of names"
        assert try_out(credit, "credits", ["title=No"]) == (["It passed, in its own words: Not mine. OpenSing would keep its own credits.", "That has the right shape."], True)
        assert try_out(credit, "credits", ["artist="]) == (["WRONG: it failed, so OpenSing would keep its own credits: ZeroDivisionError: division by zero"], False)
        # A tracks step tried, on tracks made here or on an audio file: an edit is shown, a refusal is fine, and a
        # track it shortens or a crash is wrong (OpenSing would keep its own tracks).
        (tmp / "addons" / "touch").mkdir()
        (tmp / "addons" / "touch" / "addon.json").write_text('{"name": "touch", "api": 1}')
        (tmp / "addons" / "touch" / "addon.py").write_text(
            "import soundfile as sf\n"
            "def setup(o):\n"
            "    def touch(tracks, song, progress):\n"
            "        progress(','.join(sorted(tracks)))\n"
            "        lead, rate = sf.read(tracks['lead'])\n"
            "        if o.settings.get('do') == 'no':\n"
            "            raise o.Problem('Not today')\n"
            "        sf.write(tracks['lead'], lead[:10] if o.settings.get('do') == 'cut' else lead / 2, rate)\n"
            "        return 1 / len(song['title']) and 'halved'\n"
            "    o.step('tracks', touch)\n")
        touch = tmp / "addons" / "touch"
        lines, ok = try_out(touch, "tracks")
        assert ok and lines[:3] == ["progress: backing,bvox,lead", "Its note for the log: halved", "backing: loudness (RMS) 0.2121 -> 0.2121"], lines
        assert lines[3:5] == ["lead: loudness (RMS) 0.2450 -> 0.1225", "bvox: loudness (RMS) 0.0735 -> 0.0735"], lines
        make.ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=1", tmp / "tone.wav")
        assert try_out(touch, "tracks", [str(tmp / "tone.wav")])[1] and not try_out(touch, "tracks", [str(tmp / "none.wav")])[1]
        for do, said in (("no", "It passed, in its own words: Not today. OpenSing would keep its own tracks."),
                         ("cut", "WRONG: OpenSing would keep its own tracks: SongError: lead came back with a different length, rate or channels")):
            Settings("touch").set("do", do)
            assert said in try_out(touch, "tracks")[0], do
        # An effect on one song tried the same way, with the choice named or its first: an edit is shown, a refusal is
        # fine, and a track it shortens or a crash is wrong (the song would play as it is).
        (tmp / "addons" / "keyed").mkdir()
        (tmp / "addons" / "keyed" / "addon.json").write_text('{"name": "keyed", "api": 1}')
        (tmp / "addons" / "keyed" / "addon.py").write_text(
            "import soundfile as sf\n"
            "def setup(o):\n"
            "    def render(tracks, choice, song, progress):\n"
            "        progress(choice + ' ' + song['id'] + ' ' + ','.join(sorted(tracks)))\n"
            "        lead, rate = sf.read(tracks['lead'])\n"
            "        if choice == 'no':\n"
            "            raise o.Problem('Not today')\n"
            "        sf.write(tracks['lead'], lead[:10] if choice == 'cut' else lead / 2 if choice == 'half' else 1 / 0, rate)\n"
            "    o.song_effect('Do', render, ['half', 'no', 'cut', 'crash'])\n")
        keyed = tmp / "addons" / "keyed"
        assert "song-effect [half|no|cut|crash] [audio file]" in try_out(keyed)[0][-1]
        lines, ok = try_out(keyed, "song-effect")
        assert ok and lines[:3] == ["progress: half AAAAAAAAAAA backing,bvox,lead", "backing: loudness (RMS) 0.2121 -> 0.2121", "lead: loudness (RMS) 0.2450 -> 0.1225"], lines
        assert lines[4:] == ["half: the lead's strongest frequency 440.0 Hz -> 440.0 Hz, at the same length", "That has the right shape."], lines
        assert try_out(keyed, "song-effect", ["half", str(tmp / "tone.wav")])[1] and not try_out(keyed, "song-effect", ["half", str(tmp / "none.wav")])[1]
        for choice, said in (("no", "It passed, in its own words: Not today. The song would play as it is."),
                             ("cut", "WRONG: the song would play as it is: SongError: lead came back with a different length, rate or channels"),
                             ("crash", "WRONG: the song would play as it is: ZeroDivisionError: division by zero")):
            assert said in try_out(keyed, "song-effect", [choice])[0], choice
        assert not try_out(touch, "song-effect")[1], "no effect on one song"
        empty = try_steps(steps, ["card", "--then"])
        assert not empty[1] and empty == try_steps(steps, ["--then", "card"]) == try_steps(steps, ["card", "--then", "--then", "card"]), empty
        # The third: a file type, a place to find lyrics and a last step, around .lrc files.
        import shutil
        lrc = example.parent.parent.parent / "addons" / "lrc-songs"
        assert "music with .lrc words files (.lrc), a place to find lyrics, a last step when a song is made" in try_out(lrc)[0][0]
        music = tmp / "music"
        music.mkdir()
        shutil.copyfile(example / "hello-backing.m4a", music / "Test Artist - Tune.m4a")
        (music / "Test Artist - Tune.lrc").write_text("[ti:Tune]\n[ar:Test Artist]\n[00:01.00]Sing a line\n[00:05.50]and another one\n")
        assert formats()[".lrc"]["name"] == "music with .lrc words"
        assert lyrics({"title": "Tune", "artist": "", "duration": 12, "file": str(music / "Test Artist - Tune.m4a")}).startswith("[ti:Tune]")
        assert lyrics({"title": "Other", "artist": "", "duration": 12, "file": str(music / "Other.m4a")}) is None
        if shutil.which("ffmpeg"):
            lines, ok = try_out(lrc, "read", str(music / "Test Artist - Tune.lrc"))
            assert ok and "It wrote: backing.m4a" in "\n".join(lines) and '"title": "Tune"' in "\n".join(lines), lines
            shutil.copyfile(music / "Test Artist - Tune.m4a", music / "Ann - Untagged.m4a")
            (music / "Ann - Untagged.lrc").write_text("[00:01.00]Sing a line\n")  # its name says what its tags don't
            named = "\n".join(try_out(lrc, "read", str(music / "Ann - Untagged.lrc"))[0])
            assert '"title": "Untagged"' in named and '"artist": "Ann"' in named, named
            (music / "Alone.lrc").write_text("[00:01.00]no music here\n")
            assert "There is no music next to Alone.lrc" in "\n".join(try_out(lrc, "read", str(music / "Alone.lrc"))[0])
        (tmp / "made").mkdir()
        shutil.copyfile(example / "hello-lyrics.json", tmp / "made" / "lyrics.json")
        made = {"id": "AAAAAAAAAAA", "title": "Made", "artist": "Me", "duration": 12, "lyrics": "aligned", "file": str(music / "Made.mp3")}
        finish(tmp / "made", made)
        assert not (music / "Made.lrc").exists(), "nothing is written until the host turns it on"
        loaded["lrc-songs"].settings.set("write", True)
        finish(tmp / "made", made)
        assert (music / "Made.lrc").read_text(encoding="utf-8").splitlines()[:3] == ["[ti:Made]", "[ar:Me]", "[00:01.00]Hello from an add-on"]
        # A file type that hands over music and words, for OpenSing to make the song from (make.py's check makes one).
        paired = example.parent.parent.parent / "addons" / "banana-words"
        # Its music in any case, of any kind the library takes; .mp3 first when there are several.
        shutil.copyfile(example / "hello-backing.m4a", music / "TEST ARTIST - TUNE2.MP3")
        shutil.copyfile(example / "hello-backing.m4a", music / "Test Artist - Tune2.aiff")
        # Saved with a BOM, which must not hide the [ar:] tag at its start.
        (music / "Test Artist - Tune2.txt").write_text("﻿[ar:Me]\n[00:01.00]Sing a line\n\n[00:02.00]and another one\n", encoding="utf-8")
        lines, ok = try_out(paired, "read", str(music / "Test Artist - Tune2.txt"))
        assert ok and "It handed over music and words" in "\n".join(lines) and '"[00:02.00]and another one"' in "\n".join(lines), lines
        assert 'TUNE2.MP3"' in "\n".join(lines), lines
        (music / "Alone.txt").write_text("no music here\n")
        lines = "\n".join(try_out(paired, "read", str(music / "Alone.txt"))[0])
        assert "In the list: False" in lines and "There is no music next to Alone.txt" in lines, lines
        clip = str(music / "Test Artist - Tune.m4a")
        assert words_from({"audio": clip, "words": ["[ti:Tune]", "Sing", "", "and more"]}) == (["Sing", "and more"], [])
        assert words_from({"audio": clip, "words": ["[offset:+100]\n[00:01.00]Sing", "[00:02.00]"]}) == (["[offset:+100]", "[00:01.00]Sing", "[00:02.00]"], [])
        for bad, fault in [({"audio": str(music / "gone.mp3"), "words": ["a"]}, AUDIO_FAULT), ({"audio": clip, "words": []}, "has no words"),
                           ({"audio": clip, "words": ["a\nb"] * 1001}, "up to 2000 lines"), ({"audio": clip, "words": ["[00:01.00]a", "b"]}, "some lines have times"),
                           ({"audio": clip, "words": ["[00:01.00]a", "[00:02.b"]}, "time isn't whole"), ({"audio": clip, "words": ["[ar:X]", "[00:01.00]"]}, "has no words")]:
            got = words_from(bad)[1]
            assert len(got) == 1 and fault in got[0], (bad, got)
        # A wrong shape is said, without the handoff, even when the result can't be shown as JSON.
        (tmp / "wordy").mkdir()
        (tmp / "wordy" / "addon.json").write_text('{"name": "wordy", "api": 1}')
        (tmp / "wordy" / "addon.py").write_text("from pathlib import Path\ndef setup(o):\n"
                                              "    o.format(['.wdy'], read=lambda p, f, s: {'audio': Path('gone.mp3'), 'words': ['a']}, name='wordy')\n")
        (music / "x.wdy").write_text("")
        lines, ok = try_out(tmp / "wordy", "read", str(music / "x.wdy"))
        assert not ok and f"WRONG: {AUDIO_FAULT}" in lines and "It handed over" not in "\n".join(lines), lines
        # An add-on whose file changes is loaded again as it is now, and the old one is told it has been replaced.
        loaded.clear()
        (tmp / "addons" / "live").mkdir()
        (tmp / "addons" / "live" / "addon.json").write_text('{"name": "live", "api": 1}')
        (tmp / "addons" / "live" / "addon.py").write_text("def setup(o):\n    o.store(lambda q: [1], lambda s, f, p: None)\n")
        STATE.write_text(json.dumps({"off": ["off", "sloppy", "broken", "newer", "idle"]}))
        before, old = signature(), load()["live"]
        assert find("x") == [1] and signature() == before and not old.closed
        (tmp / "addons" / "live" / "addon.py").write_text("def setup(o):\n    o.store(lambda q: [1, 2], lambda s, f, p: None)\n")
        def bounded(*steps):  # each on a daemon thread, so one that deadlocks fails the check instead of hanging it
            for step in steps:
                worker = threading.Thread(target=step, daemon=True)
                worker.start()
                worker.join(5)
                assert not worker.is_alive(), f"{step.__name__} deadlocked"
        bounded(reload)
        assert signature() != before and loaded["live"] is not old and old.closed and find("x") == [1, 2]
        # An event sent while the add-ons load again waits, and reaches every one of them once (issue 34). One an
        # add-on sends from its setup is held until all have loaded, as it was when sent. Each add-on is told it is
        # ready once, before anything else, whenever it is loaded.
        gate = sys.modules["opensing_check_gate"] = types.SimpleNamespace(started=threading.Event(), go=threading.Event(),
                                                                          sending=threading.Event(), got=[], emit=emit)
        hear = "    for e in ('ready', 'singer_joined'):\n        o.on(e, lambda s=None, e=e: g.got.append((o.name, (s or {}).get('singer', e), o.server)))\n"
        bob = "    x = {'singer': 'Bob'}\n    g.emit('singer_joined', x)\n    x['singer'] = 'Changed'\n    g.started.set()\n    assert g.go.wait(5)\n"
        for name, more in (("ear-a", bob), ("ear-z", "")):
            (tmp / "addons" / name).mkdir()
            (tmp / "addons" / name / "addon.json").write_text(f'{{"name": "{name}", "api": 1}}')
            (tmp / "addons" / name / "addon.py").write_text("import opensing_check_gate as g\ndef setup(o):\n" + hear + more)
        again = threading.Thread(target=reload, daemon=True)  # daemons: a regression that deadlocks fails, not hangs
        again.start()
        assert gate.started.wait(5), "ear-a is loading, ear-z not yet"
        sender = threading.Thread(target=lambda: (gate.sending.set(), emit("singer_joined", {"singer": "Ann", "singer_id": "g-ann"})), daemon=True)
        sender.start()
        assert gate.sending.wait(5)
        gate.go.set()
        again.join(5)
        sender.join(5)
        assert not again.is_alive() and not sender.is_alive(), "reload and emit deadlocked"
        mine = lambda name: [what for who, what, server in gate.got if who == name and server == "http://127.0.0.1:1"]
        for name in ("ear-a", "ear-z"):
            assert sorted(mine(name)) == ["Ann", "Bob", "ready"] and mine(name)[0] == "ready", (name, gate.got)
        bounded(lambda: ready("http://127.0.0.1:1", {}))  # said again: nobody is told twice
        (tmp / "addons" / "ear-n").mkdir()
        (tmp / "addons" / "ear-n" / "addon.json").write_text('{"name": "ear-n", "api": 1}')
        (tmp / "addons" / "ear-n" / "addon.py").write_text("import opensing_check_gate as g\ndef setup(o):\n" + hear)
        bounded(load)  # one added while a song is being made: told it is ready too
        assert [mine(n).count("ready") for n in ("ear-a", "ear-z", "ear-n")] == [1, 1, 1], gate.got
        # Two reloads one after the other, with an event between them: it reaches each add-on exactly once.
        gate.started.clear(), gate.go.clear(), gate.sending.clear()
        gate.pause = True
        (tmp / "addons" / "ear-a" / "addon.py").write_text("import opensing_check_gate as g\ndef setup(o):\n" + hear
                                                           + "    if g.pause:\n        g.pause = False\n        g.started.set()\n        assert g.go.wait(5)\n")
        first, second = threading.Thread(target=reload, daemon=True), threading.Thread(target=reload, daemon=True)
        first.start()
        assert gate.started.wait(5)
        sender = threading.Thread(target=lambda: (gate.sending.set(), emit("singer_joined", {"singer": "Cy"})), daemon=True)
        sender.start()
        assert gate.sending.wait(5)
        second.start()
        gate.go.set()
        for worker in (first, sender, second):
            worker.join(5)
            assert not worker.is_alive(), "reload and emit deadlocked"
        assert [mine(n).count("Cy") for n in ("ear-a", "ear-z", "ear-n")] == [1, 1, 1], gate.got
        for name in ("ear-a", "ear-z", "ear-n"):
            __import__("shutil").rmtree(tmp / "addons" / name)
            del loaded[name]
        del sys.modules["opensing_check_gate"]
        # An effect on the whole mix: listed apart from the microphones' effects.
        limiter = example.parent.parent.parent / "addons" / "banana-limiter"
        lines, ok = try_out(limiter)
        assert ok and "the effect Banana limiter (in the Sound tab, under Whole mix)" in lines[0], lines
        assert [e["id"] for e in effects(mix=True)] == ["mix-banana-limiter"] and "fx-banana-limiter" not in [e["id"] for e in effects()]
        try:
            import numpy as np
        except ImportError:
            np = None
        if np:  # a loud start is turned down across its first block, then held under the ceiling in proportion
            squeeze = effects(mix=True)[0]["create"](48000)
            squeeze(np.zeros(128, np.float32), 1.0)
            loud = np.tile(np.array([0.9, -0.5, 0.3, -0.2], np.float32), 32)
            first, out = squeeze(loud, 1.0), squeeze(loud, 1.0)
            assert abs(first[96:]).max() <= 0.1 + 1e-6, "a sudden loud start is under the ceiling within 2 ms"
            assert abs(first[-1] - loud[-1] * 0.1 / 0.9) < 1e-6 and np.allclose(out, loud * (0.1 / 0.9), atol=1e-6), out[:4]
            # A low note in short blocks, and the slider moved: the gain never jumps at a block's edge (a crackle).
            squeeze, t = effects(mix=True)[0]["create"](48000), np.arange(48000) / 48000
            note, gains, last = (0.3 * np.sin(2 * np.pi * 131 * t)).astype(np.float32), [], None
            for n, at in enumerate(range(0, 48000, 128)):
                x = note[at:at + 128]
                y = squeeze(x, min(1.0, n / 200))
                g = y[np.abs(x) > 0.05] / x[np.abs(x) > 0.05]
                if last is not None and len(g):
                    gains.append(abs(g[0] - last))
                last = g[-1] if len(g) else last
            assert max(gains) < 0.01, max(gains)
        assert signature(settings=True) != signature() or not list((tmp / "addon-settings").glob("*.json"))
        STATE.write_text(json.dumps({"off": ["off", "sloppy"], "local": [str(example), str(banana)]}))
        loaded.clear()
        load()
        # One being built (loaded from a folder) keeps its own log and how long each part last took, for its card.
        # One installed keeps neither: its lines go to the helper's log only.
        kept.pop("banana-welcome", None)
        emit("singer_joined", {"singer": "Ann", "singer_id": "g-ann"})
        emit("queue_changed", None)  # it can't count nothing: the failure is kept with the rest
        loaded["banana-welcome"].log("Peeled <b>one</b>")
        loaded["live"].log("Not kept")
        find("x")
        said = report()
        assert sorted(said["banana-welcome"]["took"]) == ["queue_changed", "singer_joined"], said["banana-welcome"]
        assert "queue_changed failed: TypeError" in said["banana-welcome"]["log"][0] and said["banana-welcome"]["log"][1].endswith(" Peeled <b>one</b>")
        assert "find" in said["hello"]["took"] and "log" not in said["live"] and "took" not in said["live"], said["live"]
        for n in range(30):
            loaded["banana-welcome"].log("x" * 500)
        assert len(loaded["banana-welcome"]._log) == 20 and 0 < len(json.dumps(report()["banana-welcome"]["log"])) <= 6000, "the newest that fit"
        b = loaded["banana-welcome"]
        assert newest(["old", "the newest, too long"], 14) == ["the newest"], "shortened to fit, not dropped"
        b.log("one\ntwo")
        assert [x[9:] for x in report()["banana-welcome"]["log"][-2:]] == ["one", "two"], "a line each"

        def leaky(query):  # a generator that fails half-way: timed to the end, and only the error's name is kept
            yield 1
            raise ValueError(f"no {query}")
        try:
            list(b._timed("details", leaky)("private words"))
            raise AssertionError("it should have raised")
        except ValueError as e:
            assert str(e) == "no private words"
        assert "details" in b._took and b._log[-1].endswith(" details failed: ValueError") and "private" not in json.dumps(report())

        def gives():
            yield 1
            yield 2
            return "done"
        g = b._timed("get", gives)()
        assert next(g) == 1 and next(g) == 2
        try:
            next(g)
            raise AssertionError("it should have finished")
        except StopIteration as e:
            assert e.value == "done", "what the generator returns comes through"
        del b._took["get"]
        lines = list(b._log)
        g = b._timed("get", gives)()
        next(g)
        g.close()
        assert "get" in b._took and list(b._log) == lines, "closed early: timed, and not a failure"
        next(g := gives())
        assert b._timed("get", lambda: g)() is g, "one already started is passed on untouched"

        async def later():
            pass

        @types.coroutine
        def older():
            yield
        b._timed("original", later)().close()
        assert inspect.isawaitable(b._timed("lyrics", older)()), "an old-style coroutine stays awaitable"
        assert "original" not in b._took and "lyrics" not in b._took, "a coroutine isn't run, so it has no time"
        sent_hello = lambda: json.dumps({"type": "hello", "role": "helper", "key": "k" * 64, "busy": "b" * 11, "gpu": "g" * 80, "maker": 2, **hello_parts()})  # as helper.py sends it
        # 20 add-ons being built at once, with full logs, then 100 (too many for any to show a log): the hello carrying
        # them stays inside the server's 32,000.
        for count in (20, 100):
            many = {f"many-{n}": copy.copy(b) for n in range(count - sum(a.built for a in loaded.values()))}
            for name, a in many.items():
                a.name = name
            loaded.update(many)
            built = [a for a in loaded.values() if a.built]
            was = [(a._log, a._took) for a in built]
            for a in built:
                a._log, a._took = deque(maxlen=20), {}
                for n in range(30):
                    a.log(f"line {n} " + "y" * 300 + "\nand a second line")
                    a._took[f"part-{n}-" + "z" * 40] = 1.234
            hello = sent_hello()
            said = report()
            assert len(built) == count and len(hello) < 32_000, (count, len(hello))
            if count == 20:
                assert all(said[a.name]["log"] and said[a.name]["log"][-1].endswith(" and a second line") for a in built), said[b.name]
            else:
                assert not any("log" in said[a.name] or "took" in said[a.name] for a in built), said[b.name]
            for name in many:
                del loaded[name]
            for a, (a_log, a_took) in zip(built, was):
                a._log, a._took = a_log, a_took
        # Packs at their biggest: a small one, then four with 20 presets and 20 lists each, with banana names and 500
        # long songs a list. The hello and the message with the lists, as sent, stay inside the server's 32,000: the big
        # ones' lists are left out, the small one's kept, and each card says how many.
        small = Addon(tmp, {"name": "small"})
        small._lists = [{"pack": "small", "name": "Short", "songs": [{"title": "Day-O", "artist": "Harry Belafonte"}] * 10}]
        bigs = [Addon(tmp, {"name": f"big-{b}"}) for b in range(4)]
        for a in bigs:
            a._presets = {f"{n:02}" + "🍌" * 28: {"rev": 1} for n in range(20)}
            a._lists = [{"pack": a.name, "name": f"{n:02}" + "🍌" * 38, "songs": [{"title": "🍌" * 150, "artist": "a" * 100}] * 500} for n in range(20)]
        before = dict(loaded)
        loaded.update({a.name: a for a in [small, *bigs]})
        sent, said = json.dumps(pack_lists()), sent_hello()
        assert len(sent) <= PACK_ROOM and len(said) < 32_000, (len(sent), len(said))
        assert [x["pack"] for x in json.loads(sent)["lists"]] == ["small"] and all(a._left_out == 20 for a in bigs) and not small._left_out
        assert json.loads(said)["addons"]["small"]["adds"] == [{"code": "adds.lists", "n": 1}]
        assert {"code": "adds.leftOut", "n": 20} in json.loads(said)["addons"]["big-0"]["adds"] and {"code": "adds.presets", "what": 20} in report()["big-0"]["adds"]
        # Lists that fill the room to the last character: as many fit as can, counted as json.dumps writes them.
        tight = Addon(tmp, {"name": "tight"})
        tight._lists = [{"pack": "tight", "name": f"{n:03}", "songs": [{"title": "Day-O", "artist": ""}]} for n in range(1000)]
        loaded.clear()
        loaded["tight"] = tight
        sent = json.dumps(pack_lists())
        assert 0 <= PACK_ROOM - len(sent) < len(json.dumps(tight._lists[0])) + 2 and len(json.loads(sent)["lists"]) < 1000, len(sent)
        # Sixty add-ons with three long banana presets each say more than a hello can carry: the longest lists of what
        # they add are left off their cards until the hello, as sent, fits.
        loaded.clear()
        for n in range(60):
            loaded[f"wordy-{n}"] = Addon(tmp, {"name": f"wordy-{n}"})
            loaded[f"wordy-{n}"]._presets = {f"{k}" + "🍌" * 29: {"rev": 1} for k in range(3)}
        said = json.loads(sent_hello())
        assert len(sent_hello()) < 32_000 and any(c["adds"] for c in said["addons"].values()) and any(not c["adds"] for c in said["addons"].values())
        # Many packs with long banana titles and lists too long to send: every card still says how many of its lists
        # were left out, with titles cut short; with even more, whole cards go from the end and one entry says how many.
        for count in (45, 400):
            loaded.clear()
            for n in range(count):
                a = loaded[f"wide-{n}"] = Addon(tmp, {"name": f"wide-{n}", "title": "🍌" * 60})
                a._presets = {f"{k}" + "🍌" * 29: {"rev": 1} for k in range(3)}
                a._lists = [{"pack": a.name, "name": "🍌" * 40, "songs": [{"title": "🍌" * 150, "artist": "a" * 100}] * 500}]
            parts = hello_parts()
            assert len(json.dumps(parts)) <= HELLO_ROOM and len(sent_hello()) <= 32_000, (count, len(json.dumps(parts)))
            told = json.loads(sent_hello())["addons"]
            if count == 45:
                assert all(c["adds"] == [{"code": "adds.leftOut", "n": 1}] and len(c["title"]) == 40 for c in told.values()), told["wide-0"]
            else:
                assert "-left-out" in told and told["-left-out"]["title"] == f"{count - len(told) + 1} more add-ons" and len(told) > 10, len(told)
        # A code add-on whose guest card and request fields are too much to send on their own: only its party parts go,
        # its card says so, and another's stay.
        loaded.clear()
        huge, kind = Addon(tmp, {"name": "huge"}), Addon(tmp, {"name": "kind"})
        huge._guest = {"title": "Vote", "note": "", "fields": [{"name": "pick", "label": "Pick", "kind": "choice", "options": ["🍌" * 20] * 2000}], "actions": []}
        huge._request, huge._host_button = [{"name": "song", "label": "Song", "kind": "choice", "options": ["🍌" * 20] * 200}], {"label": "Go", "run": None}
        kind._guest, kind._host_button = {"title": "Cheer", "note": "🍌" * 300, "fields": [], "actions": []}, {"label": "Cheer", "run": None}
        loaded.update(huge=huge, kind=kind)
        told = json.loads(sent_hello())
        assert len(sent_hello()) <= 32_000 and [c["id"] for k in ("guest", "hostButtons") for c in told[k]] == ["kind", "kind"] and told["request"] == [], told["request"]
        assert told["addons"]["huge"]["partsLeftOut"] and "partsLeftOut" not in told["addons"]["kind"], told["addons"]
        # Twenty makers with long banana names and readiness lines are too much on their own: they go, not another's
        # button. One card too big on its own goes too (after its parts), and the other add-on keeps its button.
        loaded.clear()
        factory, wordy = Addon(tmp, {"name": "factory"}), Addon(tmp, {"name": "wordy"})
        factory._makers = [{"id": f"m{n}", "label": "🍌" * 30, "make": None, "ready": lambda: "🍌" * 200} for n in range(20)]
        factory._colours = [{"name": "🍌" * 24, "c": "#ffffff", "deep": "#000000", "pale": "#eeeeee"}] * 6
        wordy._card = {"note": "", "fields": [{"name": "pick", "label": "Pick", "kind": "choice", "options": ["🍌" * 20] * 2000}], "actions": [], "status": None}
        wordy._host_button = {"label": "Wordy", "run": None}
        for big, says in ((factory, "makers"), (wordy, "card")):
            loaded.clear()
            loaded.update({big.name: big, "kind": kind})
            told = json.loads(sent_hello())
            assert len(sent_hello()) <= 32_000 and told["hostButtons"] == [{"id": "kind", "label": "Cheer"}] and told["guest"][0]["id"] == "kind", (says, told["hostButtons"])
            if says == "makers":
                assert told["makers"] == [] and told["colours"] == [] and told["addons"]["factory"]["partsLeftOut"]
            else:
                assert "wordy" not in told["addons"] and told["addons"]["-left-out"]["title"] == "1 more add-ons" and "kind" in told["addons"]
        # However many add-ons have too much, the hello fits: each one's makers go.
        loaded.clear()
        for n in range(50):
            a = loaded[f"all-{n}"] = Addon(tmp, {"name": f"all-{n}"})
            a._makers = [{"id": f"x{n}-{k}", "label": "🍌" * 30, "make": None, "ready": lambda: "🍌" * 200} for k in range(20)]
        assert len(sent_hello()) <= 32_000 and len(json.dumps(hello_parts())) <= HELLO_ROOM
        loaded.clear()
        loaded.update(before)
        # A maker and a sound card's layout, from an add-on made here.
        (tmp / "addons" / "wide").mkdir()
        (tmp / "addons" / "wide" / "addon.json").write_text('{"name": "wide", "title": "Wide", "api": 1}')
        (tmp / "addons" / "wide" / "addon.py").write_text(
            "import shutil, pathlib\n"
            "def make(folder, progress, original, info, title, artist):\n"
            "    progress('Sending it away')\n"
            "    for n in ('backing.m4a', 'lead.m4a', 'lyrics.json'):\n"
            f"        shutil.copyfile(pathlib.Path(r'{example}') / ('hello-' + n), folder / n)\n"
            "    return {'title': title, 'artist': artist, 'duration': 12, 'lyrics': 'aligned', 'stats': {}}\n"
            "def setup(o):\n"
            "    o.maker('far-away', 'Far away', make)\n"
            "    o.sound_card('BIG Desk', inputs=[9, 10], outputs=[3, 4], latency='low', blocksize=64)\n"
            "    o.driver(' Pretend ', lambda callback: None, inputs=2)\n")
        lines, ok = try_out(tmp / "addons" / "wide", "make", str(example / "hello-backing.m4a"))
        assert ok and "progress: Sending it away" in lines and "It wrote: backing.m4a, lead.m4a, lyrics.json" in lines, lines
        assert list(makers()) == ["far-away"] and sound_cards()[0] == {"match": "big desk", "inputs": [9, 10], "outputs": [3, 4], "latency": "low",
                                                                       "blocksize": 64, "rate": None, "from": "Wide"}
        assert "Far away, a place to make songs" in try_out(tmp / "addons" / "wide")[0][0]
        # A driver: listed on its card, and given to the voice mix by name. One that isn't right stops its add-on loading.
        assert "Pretend, a sound device for the voice mix" in try_out(tmp / "addons" / "wide")[0][0]
        assert [(d["name"], d["inputs"], d["outputs"]) for d in drivers().values()] == [("Pretend", 2, 2)], drivers()
        for bad in ({"name": "", "open": print}, {"name": "x", "open": "not a function"}, {"name": "x", "open": print, "inputs": 0},
                    {"name": "x", "open": print, "outputs": True}):
            try:
                Addon(tmp, {"name": "bad"}).driver(**bad)
                raise AssertionError(bad)
            except Problem:
                pass
        # Something for guests to do: the page gets a description, and a press runs in the helper.
        (tmp / "addons" / "vote").mkdir()
        (tmp / "addons" / "vote" / "addon.json").write_text('{"name": "vote", "title": "Vote", "api": 1}')
        (tmp / "addons" / "vote" / "addon.py").write_text(
            "def setup(o):\n"
            "    def cheer(values, guest):\n"
            "        if not values.get('for'): raise o.Problem('Say who for.')\n"
            "        return f\"{guest['name']} cheers for {values['for']}\"\n"
            "    o.guest_card('Cheer', 'Cheer for a singer.', [{'name': 'for', 'label': 'Who'}], [{'name': 'cheer', 'label': 'Cheer', 'run': cheer, 'primary': True}])\n")
        assert "Cheer, on the guests’ phones" in try_out(tmp / "addons" / "vote")[0][0]
        assert guest_cards() == [{"id": "vote", "title": "Cheer", "note": "Cheer for a singer.", "fields": [{"name": "for", "label": "Who"}],
                                  "actions": [{"name": "cheer", "label": "Cheer", "primary": True}]}]
        assert guest_run("vote", "cheer", {"for": "Nonna"}, {"name": "Ale"}) == (True, "Ale cheers for Nonna")
        there = loaded["vote"]._guest["actions"][0]["run"]
        for link, fine in (("https://pay.example/x?y=1#z", True), ("http://pay.example/", False), ("javascript:alert(1)", False), ("https://", False),
                           ("https://bank.example@evil.example/", False), ("https://a.example\\@b.example/", False), ("https://a b.example/", False), (7, False)):
            loaded["vote"]._guest["actions"][0]["run"] = lambda v, g: {"text": "Pay", "link": link}
            loaded["vote"].permissions = ["internet"]
            assert guest_run("vote", "cheer", {}, {}) == ((True, "Pay", link) if fine else (False, Said("addon.failed"))), link
        loaded["vote"]._guest["actions"][0]["run"], loaded["vote"].permissions = lambda v, g: {"text": "Pay", "link": "https://pay.example/"}, []
        assert guest_run("vote", "cheer", {}, {}) == (False, Said("addon.failed")), "a link needs the internet permission"
        loaded["vote"]._guest["actions"][0]["run"], loaded["vote"].permissions = there, None
        assert guest_run("vote", "cheer", {}, {"name": "Ale"}) == (False, "Say who for.") and guest_run("vote", "nope", {}, {})[0] is False
        assert try_out(tmp / "addons" / "vote", "guest", ["cheer", "for=Nonna"])[0] == ["It answered: A guest cheers for Nonna", "That has the right shape."]
        # A break before a song of your choice, so an add-on that says something about it can be tried.
        assert '"artist": "Nonna"' in " ".join(try_out(Path(__file__).resolve().parent.parent / "addons" / "banana-lounge", "event", ["break_started", "artist=Nonna"])[0])
        # A page of its own: the demo's game sends a score, all its pages are told, and one that can't be is refused.
        catch = Path(__file__).resolve().parent.parent / "addons" / "banana-catch"
        said, ok = try_out(catch, "page", ["guests", '{"caught": 12}', "as=Ann"])
        assert ok and any('"best": 12, "place": 1' in x for x in said), said
        said, ok = try_out(catch, "page", ["guests", '{"caught": 9999}'])
        assert "It refused" in said[0], said
        assert loaded["banana-catch"]._pages["tv"]["run"] is None
        assert page_run("banana-catch", "host", None, None)[0]  # New round: what was tried above is kept too
        assert page_run("banana-catch", "guests", {"caught": 5}, {"name": "Ann", "id": "ann"}) == (True, {"best": 5, "place": 1, "record": True})
        sent = page_messages() + page_news()  # and what they were told, as sent before the helper is connected
        assert [m["type"] for m in sent] == ["page"] * 3 + ["pages"] + ["pageData"] * 3 and all(m["internet"] is False for m in sent[:3])
        assert [p["where"] for p in sent[3]["pages"]] == ["guests", "tv", "host"] and "html" not in sent[3]["pages"][0]
        assert [p["v"] for p in sent[3]["pages"]] == [m["v"] for m in sent[:3]]
        assert try_out(catch, "page", ["guests", '{"caught": 30}'])[1] and "It refused" in try_out(catch, "page", ["guests", '{"caught": 31}'])[0][0]
        assert page_run("banana-catch", "guests", {"caught": 7}, {"name": "Bob", "id": "bob"})[1]["place"] == 2
        assert [b["score"] for b in loaded["banana-catch"]._told["host"]["top"]] == [30, 7, 5], "scores are kept when it is loaded again"
        loaded["banana-catch"].page_send({"secret": 1}, "host")
        assert [m["where"] for m in page_news() if m["data"] == {"secret": 1}] == ["host"]
        (tmp / "addon-party" / "switched-off.json").write_text("{}")
        unwatched = signature(settings=True)
        page_run("banana-catch", "guests", {"caught": 8}, {"name": "Bob", "id": "bob"})
        assert signature(settings=True) == unwatched, "keeping a score doesn't make the voice mix load again"
        was, stuck = Path.unlink, [3]

        def unlink(path, *a, **kw):  # in use by another program at first, and one that stays so
            if path.name == "stuck.json" or (path.name == "banana-catch.json" and stuck[0]):
                stuck[0] -= path.name != "stuck.json"
                raise PermissionError("in use")
            return was(path, *a, **kw)
        (tmp / "addon-party" / "stuck.json").write_text("{}")
        Path.unlink = unlink
        try:
            emit("party_started")
        finally:
            Path.unlink = was
        assert stuck == [0]
        assert not (tmp / "addon-party" / "switched-off.json").exists() and not loaded["banana-catch"].party.get("best"), "gone with the party"
        assert not any((m.get("data") or {}).get("top") or "secret" in (m.get("data") or {}) for m in page_news()), "a new party starts empty"
        deep = []
        for _ in range(30):
            deep = [deep]
        for bad in (lambda a: a.page("side", ""), lambda a: a.page("tv", "", run=print), lambda a: a.page("tv", "x" * 300_001), lambda a: a.page_send("x" * 4000), lambda a: a.page_send("🍌" * 2000), lambda a: a.page_send(deep), lambda a: a.page("tv", "🍌" * 150_001)):
            try:
                bad(loaded["banana-catch"])
                raise AssertionError("a page that can't be was taken")
            except Problem:
                pass
        # Places on the guests' page: more to fill in with a request, and more colours.
        (tmp / "addons" / "extras").mkdir()
        (tmp / "addons" / "extras" / "addon.json").write_text('{"name": "extras", "title": "Extras", "api": 1}')
        (tmp / "addons" / "extras" / "addon.py").write_text(
            "def setup(o):\n"
            "    o.request_fields([{'name': 'note', 'label': 'A note for the host'}])\n"
            "    o.colours([{'name': 'Hot pink', 'c': '#ff4fa3', 'deep': '#3a0a22', 'pale': '#ffe6f2'}])\n"
            "    o.on('song_requested', lambda r: o.settings.set('last', [r['singer'], r['notes']]))\n")
        assert "A note for the host, to fill in when asking for a song, the colours Hot pink" in try_out(tmp / "addons" / "extras")[0][0]
        assert request_fields() == [{"name": "extras.note", "label": "A note for the host"}] and colours()[0]["c"] == "#ff4fa3"
        requested({"song": "AAAAAAAAAAA", "title": "T", "artist": "A", "singer": "Ann", "by": "Ann", "notes": {"extras.note": "for Bob", "other.x": "no"}})
        assert loaded["extras"].settings.get("last") == ["Ann", {"note": "for Bob"}]
        # Fields filled in for the singer and song: each add-on's own only, a choice only if it is one, at once for all.
        slow = threading.Event()
        for name, kind, fill in (("fills", {"kind": "choice", "options": ["-1", {"value": "0", "label": "As it is"}]}, lambda r, g: {"key": -1 if r["singer"] == "Ann" else 5, "note": f"{g['name']} for {r['title']}", "other": "x"}),
                                 ("broken", {}, lambda r, g: 1 / 0), ("odd", {}, lambda r, g: "text"), ("late", {}, lambda r, g: slow.wait(5) and {"key": "late"})):
            loaded[name] = Addon(tmp, {"name": name})
            loaded[name].request_fields([{"name": "key", "label": "Key", **kind}, {"name": "note", "label": "Note"}], fill=fill)
        assert [f.get("fill") for f in request_fields()][:3] == [None, True, True], "one that isn't filled in doesn't say so"
        began, asked = time.monotonic(), {"song": "AAAAAAAAAAA", "title": "T", "artist": "A", "singer": "Ann"}
        assert fill_fields(asked, {"name": "Bob", "id": "g1"}, seconds=0.3) == {"fills.key": "-1", "fills.note": "Bob for T"} and time.monotonic() - began < 2
        assert fill_fields({**asked, "singer": "Cat"}, {"name": "Bob", "id": "g1"}, seconds=0.3) == {"fills.note": "Bob for T"}, "5 isn't a choice"
        assert len(loaded["late"]._filling) == 1, "one stuck isn't asked again meanwhile"
        slow.set()
        # A guest card behind a PIN: what is sent says only which PIN it has, and another PIN is another mark.
        pin = {"now": "2468"}
        shut = loaded["shut"] = Addon(tmp, {"name": "shut"})
        shut.guest_card("Shut", actions=[{"name": "go", "label": "Go", "run": lambda v, g: "went"}], pin=lambda: pin["now"])
        card = lambda: next(c for c in guest_cards() if c["id"] == "shut")
        mark = card()["pin"]
        assert "2468" not in json.dumps(card()) and guest_open("shut", "2468") == mark and guest_open("shut", "2469") == guest_open("shut", "") == guest_open("vote", "") == ""
        pin["now"] = "1357"
        assert card()["pin"] != mark and not guest_open("shut", "2468"), "another PIN closes it again"
        pin["now"] = ""
        assert "pin" not in card(), "none now: open to every guest"
        for bad in (None, "12", "12345678901234", "abcd", "１２３４"):
            pin["now"] = bad
            assert card()["pin"] and not guest_open("shut", bad or ""), f"{bad!r}: closed, and nothing opens it"
        pin.clear()
        assert card()["pin"] and not guest_open("shut", ""), "nor when it fails"
        for bad in ("12", "abcd", 12):
            try:
                shut.guest_card("Shut", pin=bad)
                raise AssertionError(bad)
            except Problem:
                pass
        shut.guest_card("Shut", pin="")
        assert "pin" not in card(), "an empty one is none"
        # refresh() says at once which PIN the card has: the hello it asks for may come too soon after the last to be sent.
        was, news, pin["now"] = outbox, [], "8642"
        shut.guest_card("Shut", pin=lambda: pin["now"])
        try:
            outbox = news.append
            shut.refresh()
            pin["now"] = ""
            shut.refresh()
        finally:
            outbox = was
        locks = [(n["addon"], n["pin"]) for n in news if n["type"] == "lock"]
        assert len(locks) == 2 and locks[0][1] and locks[1] == ("shut", "") and "8642" not in locks[0][1], news
        for name in ("fills", "broken", "odd", "late", "shut"):
            del loaded[name]
        faulted.clear()
        # Voting on who sings next: a button on each song in the guests' queue, and a label the host sees.
        sent = []
        outbox = sent.append
        (tmp / "addons" / "votes").mkdir()
        (tmp / "addons" / "votes" / "addon.json").write_text('{"name": "votes", "title": "Votes", "api": 1}')
        (tmp / "addons" / "votes" / "addon.py").write_text(
            "votes = {}\n"
            "def setup(o):\n"
            "    def vote(entry, guest):\n"
            "        mine = votes.setdefault(entry['qid'], set())\n"
            "        if guest['name'] in mine: raise o.Problem('You voted for this one already.')\n"
            "        mine.add(guest['name'])\n"
            "        o.label(entry['qid'], f'{len(mine)} vote' + ('s' if len(mine) > 1 else ''))\n"
            "        return 'Voted for ' + entry['singer']\n"
            "    o.queue_button('Vote', vote)\n")
        assert "a Vote button on each song in the queue" in try_out(tmp / "addons" / "votes")[0][0]
        outbox = sent.append  # trying an add-on takes the outbox for itself, and gives it back empty
        entry = {"qid": 7, "song": "AAAAAAAAAAA", "title": "T", "artist": "A", "singer": "Nonna"}
        assert queue_buttons() == [{"id": "votes", "label": "Vote"}]
        assert queue_run("votes", entry, {"name": "Ann"}) == (True, "Voted for Nonna") and queue_run("votes", entry, {"name": "Bob"})[0]
        assert queue_run("votes", entry, {"name": "Ann"}) == (False, "You voted for this one already.")
        lines = try_steps(tmp / "addons" / "votes", ["queue", "as=Ann", "--then", "queue", "as=Ann"])[0]  # what it keeps carries over between steps
        assert "It answered: Voted for Ann" in lines and lines[-2:] == ["It refused, in its own words: You voted for this one already.", "That has the right shape."], lines
        outbox = sent.append
        assert sent == [{"type": "label", "addon": "votes", "qid": 7, "text": "1 vote"}, {"type": "label", "addon": "votes", "qid": 7, "text": "2 votes"}]
        # For the host: a button on each song, a card on the Live tab, and words for everybody.
        sent.clear()
        (tmp / "addons" / "quiz").mkdir()
        (tmp / "addons" / "quiz" / "addon.json").write_text('{"name": "quiz", "title": "Quiz", "api": 1}')
        (tmp / "addons" / "quiz" / "addon.py").write_text("def setup(o):\n    def announce(values):\n        if not values.get('say'): raise o.Problem('Say what.')\n        o.show('guests', values['say']); o.show('tv', values['say']); o.show('host', 'Announced.')\n        return 'Everyone can see it.'\n    o.host_card('Announce', 'Tell everyone something.', [{'name': 'say', 'label': 'What'}], [{'name': 'go', 'label': 'Announce', 'run': announce, 'primary': True}])\n    o.host_button('Star', lambda entry: 'Starred ' + entry['title'])\n")
        root = ROOT
        try:
            ROOT = ROOT / ".." / ROOT.name  # another spelling of the same directory, as with /var on macOS
            lines, ok = try_out(tmp / "addons" / "quiz")
            assert ok and "a Star button for you on each song in the queue, Announce, a card for you on the Live tab" in lines[0]
            assert not loaded["quiz"].built, "a resolved path under the installed add-on root is still installed"
        finally:
            ROOT = root
        outbox = sent.append  # trying an add-on takes the outbox for itself, and gives it back empty
        assert host_buttons() == [{"id": "quiz", "label": "Star"}] and host_cards()[0]["actions"] == [{"name": "go", "label": "Announce", "primary": True}]
        assert host_run("quiz", None, None, {"qid": 1, "title": "T"}) == (True, "Starred T")
        quiz = loaded["quiz"]  # a step of making a song: "credits" and "separate" so far, and it reaches the maker named
        quiz.step("separate", print)
        quiz.step("credits", len)
        assert making_steps() == {"separate": ("Quiz", print), "credits": ("Quiz", len)} and "a way to separate the voices when a song is made" in adds(quiz)
        assert "credits tidied before a song is made" in adds(quiz)
        quiz.step("tracks", repr)
        assert making_steps()["tracks"] == ("Quiz", repr) and "a change to the separated music and voices before they are saved" in adds(quiz)
        try:
            quiz.step("lyrics", print)
            raise AssertionError("only credits, separate and tracks")
        except Problem:
            pass
        quiz._steps.clear()
        loaded["later"] = Addon(tmp, {"name": "later"})  # the first add-on to do a step has it
        quiz.step("credits", len)
        loaded["later"].step("credits", repr)
        assert making_steps() == {"credits": ("Quiz", len)}
        del loaded["later"]
        quiz._steps.clear()
        # An effect on one song: the label and choices cleaned as the party cleans them (six at most, eight characters,
        # no empty or repeated one), one per add-on, the first three add-ons' in the hello, with their version.
        for bad in ((repr, []), (repr, ["", "  "]), ("not a function", ["+1"])):
            try:
                quiz.song_effect("Key", *bad)
                raise AssertionError(f"refused: {bad}")
            except Problem:
                pass
        quiz.version = "1.0.0"
        quiz.song_effect("  A label far   too long to show  ", repr, [" +1 ", "", "+1", "-1", "123456789", "a", "seventh"])
        assert quiz._song_effect["label"] == "A label far too long" and [c["value"] for c in quiz._song_effect["choices"]] == ["+1", "-1", "12345678", "a"], quiz._song_effect
        # Cut by code point, as the party cuts them (src/index.js cleanPoints): labels past the BMP stay apart.
        # A choice's words may be in any language: its add-on is told the value. A text is both, and each value counts once.
        both = choices_of(["1", {"value": "boo", "label": "Buuu!"}, {"value": "1", "label": "again"}, {"label": "none"}, 5, " very  good ", "Sounds good now"], 12, 12)
        assert both == [{"value": "1", "label": "1"}, {"value": "boo", "label": "Buuu!"}, {"value": "5", "label": "5"}, {"value": "very good", "label": "very good"}, {"value": "Sounds good", "label": "Sounds good"}], both
        smile, emoji = "😀", Addon(tmp, {"name": "emoji"})
        emoji.song_effect(smile * 21, repr, [smile * 7 + "a", smile * 7 + "b", smile * 9])
        assert emoji._song_effect == {**emoji._song_effect, "label": smile * 20, "choices": choices_of([smile * 7 + "a", smile * 7 + "b", smile * 8], 6, 8)}, emoji._song_effect
        assert song_effect("quiz") is repr and song_effect("nobody") is None and "A label far too long (+1, -1, 12345678, a), a choice for you on each song in the queue" in adds(quiz)
        try:
            quiz.song_effect("Again", repr, ["x"])
            raise AssertionError("one per add-on")
        except Problem:
            pass
        others = [Addon(tmp, {"name": f"fx{n}"}) for n in range(3)]
        for n, a in enumerate(others):
            loaded[a.name] = a
            a.song_effect(f"Fx {n}", repr, ["on"])
        assert hello_parts()["effects"] == song_effects() == [{"id": "quiz", "label": "A label far too long", "choices": choices_of(["+1", "-1", "12345678", "a"], 6, 8), "version": "1.0.0"},
                                                             {"id": "fx0", "label": "Fx 0", "choices": choices_of(["on"], 6, 8), "version": ""}, {"id": "fx1", "label": "Fx 1", "choices": choices_of(["on"], 6, 8), "version": ""}]
        for a in others:
            del loaded[a.name]
        quiz._song_effect = None
        card = loaded["quiz"]._host_card  # a pair of actions marked as a switch reaches the page with its sides
        kept, card["actions"] = card["actions"], [{"name": "a", "label": "Off", "run": str, "switch": "off", "active": True}, {"name": "b", "label": "On", "run": str, "switch": "on"}]
        assert host_cards()[0]["actions"] == [{"name": "a", "label": "Off", "switch": "off", "active": True}, {"name": "b", "label": "On", "switch": "on"}]
        assert host_run("quiz", "b", {}, None) == (True, "{}") and sent[-1] == {"type": "show", "addon": "quiz", "where": "switch", "text": "on"}  # a press that works shows its side
        card["actions"][0]["run"] = lambda values: (_ for _ in ()).throw(Problem("Not now."))
        assert host_run("quiz", "a", {}, None) == (False, "Not now.") and sent[-1]["text"] == "on"  # one turned down leaves it
        assert host_cards()[0]["on"] == "on"  # and the next hello carries it, so a reconnect keeps it
        sent.clear()
        card["actions"] = kept
        assert host_run("quiz", "go", {"say": "Bar is open"}, None) == (True, "Everyone can see it.") and host_run("quiz", "go", {}, None) == (False, "Say what.")
        assert [(m["where"], m["text"]) for m in sent] == [("guests", "Bar is open"), ("tv", "Bar is open"), ("host", "Announced.")]
        # A button on each saved song, for the host and the guests if it says so; and changing a song's names, which
        # the server cleans (test/party.check.mjs).
        (tmp / "addons" / "fixer").mkdir()
        (tmp / "addons" / "fixer" / "addon.json").write_text('{"name": "fixer", "title": "Fixer", "api": 1}')
        (tmp / "addons" / "fixer" / "addon.py").write_text(
            "def setup(o):\n"
            "    def fix(song, guest):\n"
            "        o.update_song(song['id'], song['title'].upper(), song['artist'])\n"
            "        return 'Fixed for ' + guest['name'] if guest else 'Fixed'\n"
            "    o.song_button('Fix', fix)\n")
        assert "a Fix button on each saved song, for you" in try_out(tmp / "addons" / "fixer")[0][0]
        assert try_out(tmp / "addons" / "fixer", "song-button", ["title=abc"])[0] == ["update_song('AAAAAAAAAAA', 'ABC', 'An Artist')", "It answered: Fixed", "That has the right shape."]
        assert try_out(tmp / "addons" / "fixer", "song-button", ["as=Ann"])[0][0] == "It refused, in its own words: That isn’t there any more."
        assert song_buttons() == [{"id": "fixer", "label": "Fix", "guests": False}] and hello_parts()["songButtons"] == song_buttons()
        global TRY
        was_trying, posted, fixer = TRY, [], loaded["fixer"]
        reply = lambda url, json, headers, timeout: posted.append((url, json)) or types.SimpleNamespace(status_code=404 if "BBBBBBBBBBB" in url else 204, raise_for_status=lambda: None)
        real, sys.modules["requests"], TRY, fixer.server = sys.modules.get("requests"), types.SimpleNamespace(post=reply), False, "http://s"
        try:
            song, ann = {"id": "AAAAAAAAAAA", "title": "abc", "artist": "A"}, {"name": "Ann", "id": "g1"}
            assert song_run("fixer", song, None) == (True, "Fixed") and song_run("fixer", song, ann) == (False, "That isn’t there any more.")  # not for guests
            fixer._song_button["guests"] = True
            assert song_run("fixer", song, ann) == (True, "Fixed for Ann") and song_buttons()[0]["guests"] is True
            assert posted == [("http://s/api/songs/AAAAAAAAAAA", {"title": "ABC", "artist": "A"})] * 2
            fixer.update_song("AAAAAAAAAAA", "T", 7)
            assert posted.pop() == ("http://s/api/songs/AAAAAAAAAAA", {"title": "T", "artist": ""})  # as the server takes an artist that isn't text
            for args, said in ((("BBBBBBBBBBB", "T"), "There's no saved song with that id."), (("AAAAAAAAAAA", " \n "), "A song needs a title."),
                               (("AAAAAAAAAAA", None), "A song needs a title."), (("../x", "T"), "There's no saved song with that id.")):
                try:
                    fixer.update_song(*args)
                    raise AssertionError(args)
                except Problem as e:
                    assert str(e) == said, (args, e)
            assert len(posted) == 3  # only the unknown id reached the server
        finally:
            TRY = was_trying
            if real:
                sys.modules["requests"] = real
            else:
                del sys.modules["requests"]
        # Music between songs: told when a break starts and ends, and only then may it play; the same file isn't sent
        # to the server again (test/party.check.mjs has the server's side).
        global between
        (tmp / "addons" / "lounge").mkdir()
        (tmp / "addons" / "lounge" / "addon.json").write_text('{"name": "lounge", "title": "Lounge", "api": 1}')
        (tmp / "addons" / "lounge" / "tune.wav").write_bytes(b"RIFF one")
        (tmp / "addons" / "lounge" / "addon.py").write_text(
            "heard = []\n"
            "def setup(o):\n"
            "    o.on('break_started', lambda b: (heard.append(b), o.break_music('tune.wav', loop=True)))\n"
            "    o.on('break_ended', heard.append)\n")
        assert try_out(tmp / "addons" / "lounge", "event", ["break_started", "seconds=30"])[0][:2] == [
            "break_music('tune.wav', loop=True)", 'break_started was sent to it: {"id": 1, "next": {"qid": 1, "song": "AAAAAAAAAAA", "title": "A Song", "artist": "An Artist", "singer": "Ann", "singer_id": "g-ann"}, "seconds": 30}']
        lounge, puts, sent = loaded["lounge"], [], []
        lounge._ready, outbox = True, sent.append
        heard = sys.modules["opensing_addon_lounge"].heard
        put = lambda url, data, headers, timeout: puts.append((url, data)) or types.SimpleNamespace(status_code=409 if url.endswith("break=8") else 204, raise_for_status=lambda: None)
        real, sys.modules["requests"], TRY, lounge.server = sys.modules.get("requests"), types.SimpleNamespace(put=put), False, "http://s"
        try:
            heard.clear()
            emit("break_ended", {"next": None})
            try:
                lounge.break_music("tune.wav")
                raise AssertionError("played outside a break")
            except Problem as e:
                assert str(e) == "Not between songs."
            emit("break_started", {"id": 4, "next": None, "seconds": None})
            emit("break_ended", {"next": None})
            emit("break_started", {"id": 9, "next": None, "seconds": 5})  # the next break: the same file isn't sent again
            assert heard == [{"next": None}, {"id": 4, "next": None, "seconds": None}, {"next": None}, {"id": 9, "next": None, "seconds": 5}]
            assert puts == [("http://s/api/break-music/lounge?type=wav&break=4", b"RIFF one")]
            assert sent == [{"type": "breakMusic", "addon": "lounge", "loop": True, "break": 4}, {"type": "breakMusic", "addon": "lounge", "loop": True, "break": 9}], sent
            (tmp / "addons" / "lounge" / "tune.wav").write_bytes(b"RIFF two")
            lounge.break_music(str(tmp / "addons" / "lounge" / "tune.wav"))  # a whole path, and a changed file is sent
            assert puts[-1] == ("http://s/api/break-music/lounge?type=wav&break=9", b"RIFF two") and sent[-1]["loop"] is False
            lounge.break_music(None)
            assert sent[-1] == {"type": "breakMusic", "addon": "lounge", "stop": True}
            for file, said in (("addon.py", "addon.py isn't music OpenSing plays between songs: mp3, m4a, ogg, wav or flac"), ("gone.mp3", "There's no file at")):
                try:
                    lounge.break_music(file)
                    raise AssertionError(file)
                except Problem as e:
                    assert str(e).startswith(said), e
            assert len(puts) == 2
            # An upload for a break the server says has ended (a slow one) is refused as "Not between songs.", and
            # isn't taken for sent: the next break sends the file again.
            between, before = 8, len(sent)
            (tmp / "addons" / "lounge" / "tune.wav").write_bytes(b"RIFF three")
            try:
                lounge.break_music("tune.wav")
                raise AssertionError("played in a break that had ended")
            except Problem as e:
                assert str(e) == "Not between songs." and len(sent) == before
            between = 10
            lounge.break_music("tune.wav")
            assert puts[-2:] == [("http://s/api/break-music/lounge?type=wav&break=8", b"RIFF three"), ("http://s/api/break-music/lounge?type=wav&break=10", b"RIFF three")]
        finally:
            TRY, between = was_trying, None
            if real:
                sys.modules["requests"] = real
            else:
                del sys.modules["requests"]
        # An add-on's own words (i18n/): each goes to the party as its key, English and values, with its translations
        # in the language packs' texts. Everything else sees the English.
        loaded.clear()
        worded = tmp / "addons" / "worded"
        (worded / "i18n").mkdir(parents=True)
        (worded / "addon.json").write_text('{"name": "worded", "api": 1}')
        (worded / "addon.py").write_text(
            "def setup(o):\n"
            "    o.queue_button(o.text('go'), lambda entry, guest: o.text('n', n=1, who='x' * 200))\n"
            "    o.now_buttons([{'value': 'boo', 'label': o.text('boo')}, 'Yay', o.text('go')], lambda *a: None, title=o.text('go'))\n"
            "    o.request_gate(lambda r, p: ('no', o.text('boo')))\n")
        files = {"en": {"go": {"text": "Go", "note": "x"}, "boo": "Boo", "n": "{n, plural, =0 {none} one {# for {who}} other {# {who}s}}"}, "it": {"go": {"text": "Vai", "by": "ai"}, "old": "x"}, "pt": {"go": "Vá"}}
        for code, texts in files.items():
            (worded / "i18n" / f"{code}.json").write_text(json.dumps(texts))
        a = load_folder(worded)
        assert not a.error and a._texts["it"] == {"go": "Vai"}, a.error
        go, boo = {"code": "addon.worded.go", "en": "Go"}, {"code": "addon.worded.boo", "en": "Boo"}
        said = hello_parts()
        assert said["queue"] == [{"id": "worded", "label": go}] and said["now"][0]["title"] == go
        assert said["now"][0]["labels"] == [{"value": "boo", "label": boo}, {"value": "Yay", "label": "Yay"}, {"value": "Go", "label": go}], said["now"]
        assert {"code": "adds.queueButton", "name": go} in said["addons"]["worded"]["adds"], said["addons"]
        assert [str(a.text("n", n=n, who="{n}")) for n in (0, 1, 1200)] == ["none", "1 for {n}", "1,200 {n}s"]
        assert make.words({"a": [queue_run("worded", {}, {})[1]]})["a"][0]["who"] == "x" * 150
        assert make.words(gate_answer({"title": "New", "notes": {}}, {"queue": []})[1]) == boo
        # What isn't one of its texts never passes for a sentence of OpenSing's, a song's title stays words, and an error
        # with one can be logged.
        forged = {"code": "addons.warning"}
        assert fields_of([{"label": forged, "options": [{"value": 1, "label": forged}]}]) == [{"options": [{"value": 1, "label": str(forged)}], "label": str(forged)}]
        assert status_of({"text": forged, "labels": {"a": forged}, "attention": {"text": forged}, "values": {"code": "addon.x"}}) == {
            "text": str(forged), "labels": {"a": str(forged)}, "attention": {"text": str(forged)}, "values": {"code": "addon.x"}}
        assert make.wire(cut(make.FAR + json.dumps(forged))) == json.dumps(forged)
        assert fields_of([{"name": "x", "kind": "choice", "options": [a.text("go"), "No"], "more": 1}]) == [{"name": "x", "kind": "choice", "options": [{"value": "Go", "label": "Go"}, "No"]}]
        ann = a.text("n", n=1, who="Ann")
        assert in_english(make.wire(Said("song.makerFailed", maker=ann))).startswith("1 for Ann couldn") and in_english(boo) == "Boo"
        assert make.wire(a.text("n", n=1, who="Al"))["who"] == "Al"
        for wrong in (lambda: a.text("gone"), lambda: a.text("go", en=1), lambda: a.text("go", **{"a" * 21: 1}), lambda: a.text("go", città=1), lambda: a.text("n", a=1, b=2, c=3, d=4, e=5, f=6)):
            try:
                wrong()
                raise AssertionError("a text that can't be said")
            except Problem:
                pass
        for code, name in (("it", "Italiano"), ("pt-BR", "Português"), ("de", "Deutsch")):
            loaded[code] = Addon(tmp, {"name": code})
            loaded[code]._language = {"code": code, "name": name, "texts": {"a.b": "x"}}
        assert [m["texts"].get("addon.worded.go") for m in language_messages()[1:4]] == ["Vai", "Vá", None] and loaded["it"]._language["texts"] == {"a.b": "x"}
        for name, texts in (("it", "{"), ("it", '["x"]'), ("it", '{"a b": "x"}'), ("it", '{"go": ""}'), ("it", '{"go": 3}'), ("a_b", "{}")):
            (worded / "i18n" / f"{name}.json").write_text(texts)
            loaded.clear()
            assert load_folder(worded).error.startswith("i18n/"), (name, texts)
            (worded / "i18n" / f"{name}.json").unlink()
        shutil.rmtree(worded)
        loaded.clear()
        # Request gates: every one is asked at once, each with only its own notes; any "no" wins with the first reason,
        # then any "host"; a bad answer, a failure or a slow one sends it to the host, saying why (party.check has the rest).
        loaded.clear()
        TRY, asked, slow = False, [], threading.Event()
        rules = {"door": lambda r, p: asked.append((r["notes"], p["queue"])) or "in", "fussy": lambda r, p: "in",
                 "bouncer": lambda r, p: ("no", "  Not   that one\n again ") if r["title"] == "Again" else "in"}
        for name, decide in rules.items():
            loaded[name] = Addon(tmp, {"name": name})
            loaded[name].request_gate(decide)
        party = {"queue": [{"song": "AAAAAAAAAAA", "title": "Again", "artist": "", "singer": "Ann"}], "now": None, "history": [], "waiting": []}
        ask = lambda title: gate_answer({"song": "BBBBBBBBBBB", "title": title, "artist": "", "singer": "Bob", "by": "Bob", "notes": {"door.note": "hi", "fussy.x": "no"}}, party)
        assert gates() == ["door", "fussy", "bouncer"] and "gates" in hello_parts() and ask("New") == ("in", "", [])
        assert asked == [({"note": "hi"}, party["queue"])]
        assert ask("Again") == ("no", "Not that one again", [])
        for decide, why in ((lambda r, p: "host", "fussy asked for your OK"), (lambda r, p: "yes", "fussy gave an answer OpenSing doesn’t know"),
                            (lambda r, p: ("no", " "), "fussy gave an answer OpenSing doesn’t know"), (lambda r, p: 1 / 0, "fussy failed"),
                            (lambda r, p: slow.wait(5) and "in", "fussy didn’t answer in time")):
            loaded["fussy"].request_gate(decide)
            began = time.monotonic()
            assert gate_answer({"title": "New", "notes": {}}, party, seconds=1) == ("host", "", [why]), why
            assert time.monotonic() - began < 2, "a slow gate doesn't hold the answer up"
            assert ask("Again")[0] == "no", "a no still wins over a host"
        slow.set()
        # A gate stuck on an earlier request isn't asked again until it returns: a thread for it, not one per request.
        calls, stuck = [], threading.Event()
        time.sleep(0.2)  # the slow ones above have returned
        loaded["fussy"].request_gate(lambda r, p: calls.append(1) or stuck.wait(5) and "in")
        for _ in range(3):
            assert gate_answer({"title": "New", "notes": {}}, party, seconds=0.2) == ("host", "", ["fussy didn’t answer in time"])
            time.sleep(0.05)
        assert len(calls) == 1 and len(loaded["fussy"]._deciding) == 1, calls
        stuck.set()
        time.sleep(0.2)
        assert not loaded["fussy"]._deciding, "and once it returns it is asked again"
        loaded["fussy"].request_gate(lambda r, p: "in")
        assert gate_answer({"title": "New", "notes": {}}, party, expected=["fussy"])[0] == "in"
        assert gate_answer({"title": "New", "notes": {}}, party, expected=["fussy", "lost"]) == ("host", "", ["lost failed"]), "one that didn't load again isn't a yes"
        faulted.clear()
        # Under try: the answer said, with what the guest or the host would read; one that fails is wrong.
        (tmp / "addons" / "picky").mkdir()
        (tmp / "addons" / "picky" / "addon.json").write_text('{"name": "picky", "api": 1}')
        (tmp / "addons" / "picky" / "addon.py").write_text(
            "def setup(o):\n"
            "    o.request_gate(lambda r, p: 1 / 0 if r['singer'] == 'Zed' else ('no', 'Already waiting') if any(x['song'] == r['song'] for x in p['queue']) else 'in')\n")
        picky = tmp / "addons" / "picky"
        assert try_out(picky, "gate", ["title=Hello", "singer=Ann"]) == (["Let in.", "That has the right shape."], True)
        assert try_out(picky, "gate", ["title=Hello", "queue=Other,hello:Bob"]) == (["Turned down. The guest sees: Already waiting", "That has the right shape."], True)
        assert try_out(picky, "gate", ["title=Hello", "singer=Zed"]) == (["Sent to the host: picky failed", "WRONG: picky failed: ZeroDivisionError('division by zero')"], False)
        # banana-bouncer: a repeat is turned down, a second song while someone else has none goes to the host.
        bouncer, this, VERSION = Path(__file__).resolve().parent.parent / "addons" / "banana-bouncer", VERSION, "0.2.7"  # it needs 0.2.7
        assert try_out(bouncer, "gate", ["title=Hello", "singer=Ann"])[0][0] == "Let in."
        assert try_out(bouncer, "gate", ["title=Hello", "singer=Ann", "queue=hello:Bob"])[0][0].startswith("Turned down. The guest sees: ")
        assert try_out(bouncer, "gate", ["title=Hello", "singer=Ann", "sung=Hello:Bob"])[0][0].startswith("Turned down. The guest sees: ")
        assert try_out(bouncer, "gate", ["title=Hello", "singer=Ann", "queue=Other", "sung=Third:Bob"])[0][0] == "Sent to the host: Banana bouncer asked for your OK"
        assert try_out(bouncer, "gate", ["title=Hello", "singer=Ann", "queue=Other,Fourth:Bob", "sung=Third:Bob"])[0][0] == "Let in."
        assert try_out(bouncer, "save", ["minutes=0"])[0][0] == "Saved. Only songs waiting are turned away."
        assert try_out(bouncer, "gate", ["title=Hello", "singer=Ann", "sung=Hello:Bob"])[0][0] == "Let in.", "0 minutes: a song sung may come back"
        check_skip()
        # party-link: who a guest is comes from Cloudflare, never from the guest, so nobody gets more tries at a code or PIN.
        spec = importlib.util.spec_from_file_location("opensing_check_link", Path(__file__).resolve().parent.parent / "addons" / "party-link" / "addon.py")
        link = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(link)
        assert link.vouched([["X-OpenSing-Guest", "me"], ["cf-connecting-ip", "1.2.3.4"], ["a", "b"]]) == [("cf-connecting-ip", "1.2.3.4"), ("a", "b"), ("x-opensing-guest", "1.2.3.4")]
        assert link.vouched([["x-opensing-guest", "me"]]) == []
        # banana-bar: a singer's order with a song is filled in next time, their last one with another song; the orders behind a PIN.
        bar, VERSION = Path(__file__).resolve().parent.parent / "addons" / "banana-bar", "0.2.8"
        steps = [("event", ["ready"]), ("host", ["save", "pin=2468"]), ("pin", ["2468"]), ("pin", ["1111"]), ("event", ["song_requested", "singer=Ann", "order=split"]), ("fill", ["singer=ann"]),
                 ("fill", ["singer=Ann", "song=BBBBBBBBBBB"]), ("fill", ["singer=Bob"]), ("guest", ["served", "n=7"]), ("guest", ["served", "n=1"]), ("host", ["save", "pin=12"])]
        said = [try_out(bar, what, words, again=n > 0)[0] for n, (what, words) in enumerate(steps)]
        assert "Whoever is behind the bar types it once more." in " ".join(said[1]) and [s[0] for s in said[2:4]] == ["The card opens", "The card stays closed: that isn't its PIN"], said
        assert [json.loads(s[0]) for s in said[5:8]] == [{"banana-bar.order": "split"}, {"banana-bar.order": "split"}, {}], said
        assert "There's no order with that number." in " ".join(said[8]) and "Served: Banana split for Ann." in " ".join(said[9]) and "4 to 12 digits" in " ".join(said[10]), said
        VERSION = "0.2.7"
        # banana-votes: one Ripe! each, not on your own song; enough move it up one place, asking the host first or not.
        votes, VERSION = Path(__file__).resolve().parent.parent / "addons" / "banana-votes", "0.2.8"  # it needs 0.2.8
        steps = [("event", ["queue_changed", "songs=3"]), ("queue", ["qid=3", "as=Bob"]), ("queue", ["qid=3", "as=Bob"]), ("queue", ["qid=3", "as=Ann"]),
                 ("queue", ["qid=3", "as=Cat"]), ("queue", ["qid=3", "as=Dan"]), ("save", ["votes=1", "ask=no"]), ("queue", ["qid=2", "as=Bob"]), ("queue", ["qid=1", "as=Bob"])]
        said = [try_out(votes, what, words, again=n > 0)[0][:-1] for n, (what, words) in enumerate(steps)]
        assert said[1:] == [["label(3): 🍌 1 ripe", "It answered: Ripe! 2 more and it moves up the bunch."], ["It answered: You called it ripe already. One banana each!"],
                            ["It answered: No peeling your own banana! The others have to call it ripe."], ["label(3): 🍌 2 ripe", "It answered: Ripe! 1 more and it moves up the bunch."],
                            ["label(3): ", "move_queue(3, 1, ask=True)", "It answered: Ripe! The host is asked to move it up the bunch."],
                            ["Saved. 1 vote moves a song up, straight away."], ["label(2): ", "move_queue(2, 0)", "It answered: Ripe! It moved up the bunch."],
                            ["label(1): 🍌 1 ripe", "It answered: Ripe! It's next up already."]], said
        assert try_out(votes, "event", ["move_answered", "qid=3", "accepted=no"])[0][0] == "label(3): 🍌 not ripe yet, says the host"
        assert try_out(votes, "move", ["qid=2", "to=0", "ask"])[0][:2] == ["move_queue(2, 0, ask=True)", "The host accepted it: move_answered was sent to it"]
        assert try_out(votes, "move", ["qid=2", "to=-1"]) == (["OpenSing would refuse it: The queue has no such place."], False)
        try_out(votes, "event", ["ready"])  # just started: its labels from before go, once it knows the queue
        assert try_out(votes, "event", ["queue_changed", "songs=2"], again=True)[0][:2] == ["label(1): ", "label(2): "]
        assert not try_out(votes, "event", ["queue_changed", "songs=2"], again=True)[0][0].startswith("label"), "only the first time"
        # banana-credits: featured singers (in the artist or the title) become singers, and capitals small letters; groups
        # are split only when switched on; a credit OpenSing left out stays out; the host's choice of a duet is kept.
        tidy = Path(__file__).resolve().parent.parent / "addons" / "banana-credits"
        said = lambda *words: try_out(tidy, "credits", list(words))[0][-2]
        kind = lambda *words: said(*words).split(" song")[0].split(" as ")[-1]
        assert said("title=HELLO (feat. Bob)", "artist=Ann") == "OpenSing would make 'Hello' by 'Ann ft. Bob' as a duet song. Names it didn't give may still be tidied, as any song's are."
        assert kind("artist=Ann feat. Bob & Cat", "singers=Ann feat. Bob & Cat") == "a group", "read as one name by OpenSing"
        assert try_out(tidy, "credits", ["artist=RAYE feat. Al Green"])[0][0] == "null" and kind("artist=RAYE feat. Al Green") == "a duet", "nobody new"
        for one in ("Mumford & Sons", "Earth, Wind & Fire", "Malcolm X", "Ray Parker, Jr.", "Hank Williams, III", "Hootie and the Blowfish", "Of Monsters and Men"):
            assert kind(f"artist={one}") == "one singer's", one
        assert kind("artist=Oasis, Noel Gallagher", "singers=Oasis") == "one singer's", "a producer OpenSing left out"
        assert said("title=Hi (feat. Bob)", "artist=Ann", "duet=no").endswith("as one singer's song (the host's choice). Names it didn't give may still be tidied, as any song's are.")
        assert try_out(tidy, "save", ["featured=yes", "groups=yes", "guests=yes", "caps=no"])[0][0] == "Saved. The bunch is in order."
        assert [kind(f"artist={a}") for a in ("Ann & Bob", "Ann x Bob", "Ann, Bob and Cat", "Of Monsters and Men", "Hank Williams, III")] == [
            "a duet", "a duet", "a group", "one singer's", "one singer's"]
        assert kind("artist=Oasis, Noel Gallagher", "singers=Oasis") == "one singer's", "still left out with groups on"
        assert said("title=HELLO", "artist=Ann").startswith("OpenSing would make 'HELLO' by 'Ann'"), "capitals switched off"
        # banana-smoothie: a voice turned down where only the bleed is left, but not where it sings softly or as a
        # word starts; the music left alone; every track faded in and out.
        import numpy as np
        import soundfile as sf
        smoothie = Path(__file__).resolve().parent.parent / "addons" / "banana-smoothie"
        lines = try_out(smoothie, "tracks")[0]
        assert lines[0].startswith("Its note for the log: lead quieter for ") and lines[0].endswith(", every track faded"), lines
        t, rate = np.arange(44100 * 5) / 44100, 44100
        db = np.select([t < 1, t < 2, t < 3], [0, -18, -50], 0)  # loud, soft, only bleed, loud again from 3 s
        sung = (0.4 * 10 ** (db / 20) * np.sin(2 * np.pi * 440 * t)).astype("float32")
        rms = lambda x: float(np.sqrt(np.mean(np.square(x))))
        span = lambda a, b: slice(int(a * rate), int(b * rate))

        def smoothed():
            for name in ("backing", "lead"):
                sf.write(tmp / f"{name}.wav", sung, rate, subtype="FLOAT")
            (tmp / "copies").mkdir(exist_ok=True)
            edited = make.edit_tracks(loaded["banana-smoothie"]._steps["tracks"], {n: tmp / f"{n}.wav" for n in ("backing", "lead")}, {}, print, tmp / "copies")[0]
            return [sf.read(edited[n], dtype="float32")[0] for n in ("backing", "lead")]
        back, lead = smoothed()  # as it starts: gentle
        assert 20 * np.log10(rms(lead[span(1.3, 1.8)]) / rms(sung[span(1.3, 1.8)])) > -2, "soft singing stays"
        assert 20 * np.log10(rms(lead[span(2.4, 2.8)]) / rms(sung[span(2.4, 2.8)])) < -6, "the bleed goes down"
        assert np.allclose(lead[span(3, 3.04)], sung[span(3, 3.04)]), "a word's first 40 ms kept"
        try_out(smoothie, "save", ["gate=yes", "fades=yes", "strength=100"])
        back, lead = smoothed()
        assert np.allclose(back[1323:-1323], sung[1323:-1323]) and rms(lead[span(2.4, 2.8)]) < rms(sung[span(2.4, 2.8)]) * 10 ** (-23 / 20), "24 dB down"
        assert lead[0] == back[0] == lead[-1] == 0, "30 ms fades"
        # banana-key: every track moved by the semitones chosen, at the same length to the sample, rate and channels: a
        # 440 Hz tone goes to 440 * 2 ** (n / 12). A choice it doesn't have is its own refusal.
        key = Path(__file__).resolve().parent.parent / "addons" / "banana-key"
        for choice in ("+2", "-3", "+1"):
            lines, ok = try_out(key, "song-effect", [choice])
            heard = float(lines[-2].split("-> ")[1].split(" Hz")[0])
            assert ok and lines[0] == f"progress: Moving the backing track {choice}" and abs(heard - 440 * 2 ** (int(choice) / 12)) < 1, lines
        sf.write(tmp / "odd.wav", np.random.default_rng(2).normal(0, 0.1, (44101, 1)).astype("float32"), 48000, subtype="FLOAT")
        loaded["banana-key"]._song_effect["render"]({"lead": tmp / "odd.wav"}, "-1", {}, lambda step: None)
        info = sf.info(str(tmp / "odd.wav"))
        assert (info.frames, info.samplerate, info.channels) == (44101, 48000, 1) and not list(tmp.glob("odd-key*")), info
        try:
            loaded["banana-key"]._song_effect["render"]({"lead": tmp / "odd.wav"}, "0", {}, print)
            raise AssertionError("no key 0")
        except Problem:
            pass
        # Listeners (opensing.listener), as the voice mix lists them. try feeds a made-up singer, or a recording (a
        # microphone per channel) and a guide. banana-pitch scores whoever sings with the guide high, a semitone off low,
        # and names them only when microphones 1 to the number of singers sang.
        ears = Path(__file__).resolve().parent.parent / "addons" / "banana-pitch"
        lines, ok = try_out(ears, "listener")
        assert ok and lines[0].startswith("Banana pitch: it heard 4.0 seconds of 1 microphone in ") and lines[1].startswith("done() said: Pitch: Ann "), lines
        assert int(lines[1].rsplit(" ", 1)[1]) >= 80, lines
        assert [(e["id"], e["addon"], e["label"]) for e in listeners()] == [("ear-banana-pitch", "banana-pitch", "Banana pitch")]
        assert "the listener Banana pitch (switch it on in the Sound tab)" in adds(loaded["banana-pitch"])
        t = np.arange(48000 * 3) / 48000
        sf.write(tmp / "duo.wav", np.stack([0.3 * np.sin(2 * np.pi * 220 * t), 0.3 * np.sin(2 * np.pi * 233.08 * t)], axis=1).astype("float32"), 48000, subtype="FLOAT")
        sf.write(tmp / "guide.wav", (0.3 * np.sin(2 * np.pi * 220 * t)).astype("float32"), 48000, subtype="FLOAT")
        lines, ok = try_out(ears, "listener", ["singers=Ann,Ben", str(tmp / "duo.wav"), str(tmp / "guide.wav")])
        said = dict(x.rsplit(" ", 1) for x in lines[1].removeprefix("done() said: Pitch: ").split(", "))
        assert ok and lines[0].startswith("Banana pitch: it heard 3.0 seconds of 2 microphones") and int(said["Ann"]) >= 80 and int(said["Ben"]) <= 20, lines
        lines, ok = try_out(ears, "listener", ["singers=Ann", str(tmp / "duo.wav"), str(tmp / "guide.wav")])
        assert ok and lines[1].startswith("done() said: Pitch: Mic 1: ") and ", Mic 2: " in lines[1], lines
        assert try_out(ears, "listener", [str(tmp / "nowhere.wav")]) == (["There's no such audio file"], False)
        # One that fails, or says something that isn't text, is wrong; a listener needs a name and a create function.
        (tmp / "deaf").mkdir()
        (tmp / "deaf" / "addon.json").write_text('{"name": "deaf", "api": 1}')
        (tmp / "deaf" / "addon.py").write_text("def setup(o):\n    o.listener('deaf', lambda rate, song: {'hear': lambda m, p: 1 / 0})\n"
                                               "    o.listener('counts', lambda rate, song: {'hear': lambda m, p: None, 'done': lambda: 7})\n")
        lines, ok = try_out(tmp / "deaf", "listener")
        assert not ok and "WRONG: deaf: it failed: ZeroDivisionError('division by zero')" in lines and "WRONG: counts: done() must return text or None, not int" in lines, lines
        for bad in (("Bad Name", repr), ("fine", "not a function")):
            try:
                loaded["deaf"].listener(*bad)
                raise AssertionError(f"{bad} was taken")
            except Problem:
                pass
        # Outputs (opensing.output), as the voice mix lists them; try feeds play() a recording block by block, then close().
        # A listener with mix=True gets the party's sound as well. One that fails is wrong; an output needs a name and open.
        (tmp / "far").mkdir()
        (tmp / "far" / "addon.json").write_text('{"name": "far", "api": 1}')
        (tmp / "far" / "addon.py").write_text(
            "import numpy as np\nGOT, MIXES = [], []\n"
            "def setup(o):\n"
            "    o.output('room', lambda rate, channels: {'play': GOT.append, 'close': lambda: GOT.append('closed')}, label='Room', tip='Plays.')\n"
            "    o.output('broken', lambda rate, channels: {'play': lambda b: 1 / 0, 'close': lambda: None})\n"
            "    o.listener('mixed', lambda rate, song: {'hear': lambda m, p, mix: MIXES.append(mix.shape)}, mix=True)\n")
        sf.write(tmp / "party.wav", np.stack([0.2 * np.sin(2 * np.pi * 330 * t), 0.1 * np.sin(2 * np.pi * 440 * t)], axis=1).astype("float32"), 48000, subtype="FLOAT")
        lines, ok = try_out(tmp / "far", "output", [str(tmp / "party.wav")])
        got = sys.modules["opensing_addon_far"].GOT
        assert not ok and lines[0].startswith("Room: it took 3.0 seconds of sound in ") and "WRONG: broken: it failed: ZeroDivisionError('division by zero')" in lines, lines
        assert got[-1] == "closed" and all(b.shape == (128, 2) and b.dtype == np.float32 for b in got[:-1]) and len(got) - 1 == 48000 * 3 // 128, len(got)
        assert abs(got[10][5, 0] - 0.2 * np.sin(2 * np.pi * 330 * (1285 / 48000))) < 1e-3, "the recording, in order, as it is"
        assert [(e["id"], e["addon"], e["label"]) for e in outputs()] == [("out-room", "far", "Room"), ("out-broken", "far", "broken")]
        assert "the output Room (switch it on in the Sound tab)" in adds(loaded["far"]) and [e["mix"] for e in listeners()] == [True]
        lines, ok = try_out(tmp / "far", "listener")
        assert ok and lines[0].startswith("mixed: it heard 4.0 seconds"), lines
        assert try_out(tmp / "far", "output", [str(tmp / "nowhere.wav")]) == (["There's no such audio file"], False)
        for bad in (("Bad Name", repr), ("fine", "not a function")):
            try:
                loaded["far"].output(*bad)
                raise AssertionError(f"{bad} was taken")
            except Problem:
                pass
        # An effect with song=True: listed so, and tried with a made-up song whose guide is a semitone above the voice.
        # banana-tune pulls the voice up to it. One made the old way (tremolo, above) is called as before.
        tuner = Path(__file__).resolve().parent.parent / "addons" / "banana-tune"
        lines, ok = try_out(tuner, "effect")
        assert ok and [(e["id"], e["song"]) for e in effects()] == [("fx-banana-tune", True)], lines
        # banana-crate: a store in a folder of song folders (docs/addons.md, A song folder). Found, and browsed a page at
        # a time sorted by title; fetched as listed, with only a song's keys; a song folder that isn't an id, half written
        # (.part), not whole, too big or a link is left out; Put in crate replaces the song there before.
        crater, box, outside = Path(__file__).resolve().parent.parent / "addons" / "banana-crate", tmp / "crate", tmp / "outside"
        box.mkdir()
        outside.mkdir()
        whole = ("backing.m4a", "lead.m4a", "lyrics.json")

        def crated(sid, title, artist="Ann", files=whole, at=box, **more):
            (at / sid).mkdir()
            for f in files:
                (at / sid / f).write_text('{"lines": []}' if f == "lyrics.json" else sid)
            (at / sid / "song.json").write_text(json.dumps({"format": 1, "title": title, "artist": artist, "duration": 3, "lyrics": "aligned",
                                                            "stats": {"from": "crate"}, "files": list(files), **more}))

        def link(to, at):  # a symlink; a junction for a folder where Windows doesn't allow this user symlinks
            try:
                os.symlink(to, at, target_is_directory=to.is_dir())
            except OSError:
                if not (to.is_dir() and os.name == "nt"):
                    return False
                import _winapi
                _winapi.CreateJunction(str(to), str(at))
            return True
        for n in range(55):
            crated(f"crate{n:06d}", f"Song {n:02d}")
        crated("bBanana0001", "banana split", "Bob", files=(*whole, "video.mp4"))
        crated("aApple00001", "Apple Pie", "BANANAS")
        def aged(folder):  # left two hours ago
            for p in [*folder.iterdir(), folder]:
                os.utime(p, (time.time() - 7200,) * 2)
        crated("short", "Short")
        crated("cPart000001.part", "Half")  # halves of a Put in crate that stopped: tidied once an hour old
        aged(box / "cPart000001.part")
        crated("zStale00001.old", "Zz old")
        aged(box / "zStale00001.old")
        crated("xOld0000001.old", "Old")
        (box / "xOld0000001").mkdir()
        aged(box / "xOld0000001.old")
        crated("yFresh00001.part", "Fresh")
        crated("jLyrics0001", "Long words")
        (box / "jLyrics0001" / "lyrics.json").write_text(" " * (2 * 1024 * 1024 + 1))
        crated("kDeep000001", "Deep", stats=[[[]]])
        (box / "kDeep000001" / "song.json").write_text('{"format": 1, "stats": ' + "[" * 60_000)
        crated("lStats00001", "Zz stats", stats={"maker": "two"})  # listed, its stats not passed on
        crated("dMissing001", "Missing", files=(*whole, "bvox.m4a"))
        (box / "dMissing001" / "bvox.m4a").unlink()
        crated("eEvil000001", "Evil", files=(*whole, "../song.json"))
        crated("fBig0000001", "Big", stats={"x": "y" * 70_000})
        crated("gFormat0001", "Format", format=2)
        crated("hLink000001", "Linked", at=outside)
        assert link(outside / "hLink000001", box / "hLink000001")
        crated("iFileLink01", "File link")
        (outside / "lead.m4a").write_text("not the crate's")
        (box / "iFileLink01" / "lead.m4a").unlink()
        filed = link(outside / "lead.m4a", box / "iFileLink01" / "lead.m4a")  # left out either way: a link, or no lead.m4a
        assert try_out(crater, "save", json.dumps({"folder": str(box)}))[0][0] == "Saved."
        assert report()["banana-crate"]["status"]["text"] == "59 songs in the crate.", "the count is in the status line, asked afresh"
        assert not (box / "cPart000001.part").exists() and not (box / "xOld0000001.old").exists() and (box / "yFresh00001.part").is_dir(), "a newer half may be a Put going on"
        assert not (box / "zStale00001.old").exists() and (box / "zStale00001" / "song.json").is_file(), "an old copy with no song: back in place"
        first, more, _ = browse("banana-crate", 0)
        assert more and [s["id"] for s in first] == ["aApple00001", "bBanana0001"] + [f"crate{n:06d}" for n in range(48)], [s["id"] for s in first]
        assert first[1] == {"id": "bBanana0001", "title": "banana split", "artist": "Bob", "duration": 3, "kind": "video"} and first[0]["kind"] == "audio"
        assert browse("banana-crate", 1)[:2] == ([{"id": f"crate{n:06d}", "title": f"Song {n:02d}", "artist": "Ann", "duration": 3, "kind": "audio"}
                                                  for n in range(48, 55)] + [{"id": i, "title": t, "artist": "Ann", "duration": 3, "kind": "audio"}
                                                                             for i, t in (("zStale00001", "Zz old"), ("lStats00001", "Zz stats"))], False)
        (tmp / "lStats").mkdir()
        assert loaded["banana-crate"]._store["fetch"]("lStats00001", tmp / "lStats", lambda step: None)["stats"] == {}, "stats OpenSing wouldn't take"
        assert [s["id"] for s in find("BANANA")] == ["aApple00001", "bBanana0001"] and len(find("song")) == 50, "title or artist, any case"
        assert try_out(crater, "find", "banana")[1] and try_out(crater, "browse", "1")[1]
        lines, ok = try_out(crater, "fetch", "bBanana0001")
        assert ok and "It wrote: backing.m4a" in "\n".join(lines), lines
        (tmp / "fetched").mkdir()
        got = loaded["banana-crate"]._store["fetch"]("bBanana0001", tmp / "fetched", lambda step: None)
        assert got == {"title": "banana split", "artist": "Bob", "duration": 3, "lyrics": "aligned", "stats": {"from": "crate"}, "files": [*whole, "video.mp4"]}, got
        assert (tmp / "fetched" / "video.mp4").read_text() == "bBanana0001" and faults_in_song(got, tmp / "fetched") == []
        for gone in ("hLink000001", "iFileLink01", "eEvil000001", "jLyrics0001", "kDeep000001", "short", "zzzzzzzzzzz"):
            assert loaded["banana-crate"]._store["fetch"](gone, tmp / "fetched", lambda step: None) is None, gone
        # A copy that fails midway (here lead.m4a can't be written) leaves nothing behind, and says so.
        (tmp / "halfway").mkdir()
        (tmp / "halfway" / "lead.m4a").mkdir()
        try:
            loaded["banana-crate"]._store["fetch"]("bBanana0001", tmp / "halfway", lambda step: None)
            raise AssertionError("a copy that failed")
        except Problem as e:
            assert str(e) == "The crate's copy of that song couldn't be read. Try again." and not (tmp / "halfway" / "backing.m4a").exists(), e
        assert filed or os.name == "nt", "a file link is tried where links can be made"
        # Put in crate, with OpenSing pretended: the song there before is replaced whole (its video goes), nothing half
        # written is left, a song missing a file every song has isn't put, and nothing is put without a folder.
        served = {"backing.m4a": b"new back", "lead.m4a": b"new lead", "lyrics.json": b'{"lines": []}'}

        class Reply:
            def __init__(self, body):
                self.status_code, self.body = (404, b"") if body is None else (200, body)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

            def raise_for_status(self):
                pass

            def json(self):
                return json.loads(self.body)

            def iter_content(self, size):
                yield self.body
        made = {"maker": 2, "mode": "standard", "models": ["m"]}  # how it was made, as the server keeps it
        listing = json.dumps([{"id": "bBanana0001", "title": "Banana Split (ripe)", "artist": "Bob", "duration": 4, "lyrics": "check", "stats": made}]).encode()
        answer = lambda url, **k: Reply(listing if url.endswith("/api/songs?full=1") else served.get(url.rsplit("/", 1)[1]))
        real, sys.modules["requests"] = sys.modules.get("requests"), types.SimpleNamespace(get=answer)
        crate_one = loaded["banana-crate"]
        crate_one.server, crate_one.auth = "http://s", {}
        banana = {"id": "bBanana0001", "title": "banana split", "artist": "Bob"}
        import shutil
        crate_code, ages = sys.modules["opensing_addon_banana_crate"], []  # how old the copy moved aside is, as it goes
        crate_code.shutil = types.SimpleNamespace(copyfile=shutil.copyfile, rmtree=lambda p, **k: (
            p.endswith(".old") and os.path.isdir(p) and ages.append(time.time() - os.stat(p).st_mtime), shutil.rmtree(p, **k)))
        aged(box / "bBanana0001")
        try:
            told, was, outbox = [], outbox, lambda m: told.append(m["type"])
            assert song_run("banana-crate", banana, None) == (True, "Put in the crate.")
            outbox = was
            assert told == ["refresh"], "the card's count is asked again after a put"
            assert len(ages) == 1 and ages[0] < 60, "moved aside just now, so no other computer's tidying puts it back"
            assert sorted(p.name for p in (box / "bBanana0001").iterdir()) == ["backing.m4a", "lead.m4a", "lyrics.json", "song.json"]
            assert json.loads((box / "bBanana0001" / "song.json").read_text(encoding="utf-8")) == {
                "format": 1, "title": "Banana Split (ripe)", "artist": "Bob", "duration": 4, "lyrics": "check", "stats": made, "files": list(whole)}, "its mode goes with it"
            assert not (box / "bBanana0001.part").exists() and not (box / "bBanana0001.old").exists() and find("ripe")[0]["kind"] == "audio"
            assert (box / "yFresh00001.part").is_dir(), "another Put, still going"
            served["lyrics.json"] = b" " * (2 * 1024 * 1024 + 1)  # a song a reader would leave out
            assert song_run("banana-crate", banana, None) == (False, "That song's files are too big or not whole, so it can't go in the crate.")
            assert (box / "bBanana0001" / "lyrics.json").stat().st_size == 13 and not (box / "bBanana0001.part").exists(), "the copy there before stays"
            del served["lyrics.json"]
            assert song_run("banana-crate", banana, None) == (False, "Its lyrics.json is missing, so it can't go in the crate.")
            assert not (box / "bBanana0001.part").exists() and (box / "bBanana0001" / "lyrics.json").is_file(), "the song there before stays"
            assert song_run("banana-crate", banana, {"name": "Ann", "id": "g1"})[0] is False, "the host's button alone"
            crate_one.settings.set("folder", "")
            assert song_run("banana-crate", banana, None) == (False, "Pick a folder for the crate first, on its card.")
            assert report()["banana-crate"]["status"]["text"] == "Pick a folder for the crate."
        finally:
            if real:
                sys.modules["requests"] = real
            else:
                del sys.modules["requests"]
        TRY, VERSION = was_trying, this
        # Moving songs in the queue: the call reaches the party with the add-on's name, the song, the place and ask;
        # what the party refuses is a Problem in the add-on's words, and the line it answers goes in the add-on's log.
        # move_answered reaches only the add-on that asked (party.check has the rest).
        posted, mover = [], Addon(tmp, {"name": "mover"}, built=True)
        mover.server, mover.auth = "http://s", {}

        def reply(url, json, headers, timeout):
            posted.append((url, json))
            status = {404: 404, 403: 403}.get(json["qid"], 400 if json.get("to") == 9 else 200)
            return types.SimpleNamespace(status_code=status, raise_for_status=lambda: None, json=lambda: {"line": "Moved A Song (Ann) from place 3 to 1"})
        real, sys.modules["requests"], TRY = sys.modules.get("requests"), types.SimpleNamespace(post=reply), False
        try:
            mover.move_queue(3, 0)
            mover.swap_queue(3, 1, ask=True)
            assert posted == [("http://s/api/queue/mover", {"qid": 3, "to": 0, "ask": False}), ("http://s/api/queue/mover", {"qid": 3, "with": 1, "ask": True})]
            assert mover._log[-1].endswith(" Moved A Song (Ann) from place 3 to 1"), "its log says what it moved"
            gone, place = "There's no song waiting in the queue with that qid.", "The queue has no such place."
            for call, args, said in ((mover.move_queue, (404, 0), gone), (mover.move_queue, (403, 0), "This add-on isn't on."), (mover.move_queue, (3, 9), place),
                                     (mover.move_queue, ("3", 0), gone), (mover.move_queue, (None, 0), gone), (mover.move_queue, (3, -1), place),
                                     (mover.move_queue, (3, True), place), (mover.swap_queue, (3, 3), place), (mover.swap_queue, (3, "1"), gone)):
                try:
                    call(*args)
                    raise AssertionError(args)
                except Problem as e:
                    assert str(e) == said, (args, e)
            assert len(posted) == 5, "only those the party has to answer reach it"
        finally:
            TRY = was_trying
            if real:
                sys.modules["requests"] = real
            else:
                del sys.modules["requests"]
        loaded.clear()
        heard, answer = [], {"qid": 3, "to": 0, "accepted": True, "why": "accepted"}
        for name in ("mover", "other"):
            loaded[name] = Addon(tmp, {"name": name})
            loaded[name]._ready = True
            loaded[name].on("move_answered", lambda got, name=name: heard.append((name, got)))
        move_answered("mover", answer)
        move_answered("gone", answer)
        assert heard == [("mover", answer)], heard
        loaded["other"]._ready = False  # not told "ready" yet: it keeps the answer until then
        move_answered("other", answer)
        assert len(heard) == 1 and loaded["other"]._waiting == [("move_answered", (answer,))]
        loaded.clear()
        outbox = None
        # A new add-on from the template, with every part, loads, and each part answers in the right shape.
        import addon_template
        assert addon_template.write(tmp / "My New One", list(addon_template.PARTS))[1] and not addon_template.write(tmp / "x", ["nonsense"])[1]
        fresh = tmp / "My New One"
        assert "Fuzz" in try_out(fresh)[0][0] and json.loads((fresh / "addon.json").read_text())["name"] == "my-new-one"
        assert json.loads((fresh / "addon.json").read_text())["permissions"] == ["party", "microphones"], "the template lists what its parts use"
        for args in (("search", "x"), ("find", "x"), ("browse",), ("fetch", "AAAAAAAAAAA"), ("lyrics", "a.mp3"), ("card",), ("save", ["note=hi"])):
            assert try_out(fresh, *args)[1], args
        try:
            import numpy
        except ImportError:
            numpy = None  # this Python has no numpy: the effect itself is checked where the voice mix runs
        if numpy and "--quick" not in sys.argv:  # effects are timed: by hand only, as a busy computer can be too slow
            assert try_out(fresh, "effect")[1], "the template's effect"
            lines, ok = try_out(tremolo, "effect", "tremolo")
            assert ok and "of the time a block lasts" in lines[0] and "it changes the sound by" in lines[1] and "Listen:" in lines[2], lines
            (tmp / "addons" / "idle").mkdir()
            (tmp / "addons" / "idle" / "addon.json").write_text('{"name": "idle", "api": 1}')
            (tmp / "addons" / "idle" / "addon.py").write_text("def setup(o):\n    o.effect('idle', 'Idle', lambda rate: lambda x, amount: x)\n")
            lines, ok = try_out(tmp / "addons" / "idle", "effect")
            assert not ok and "so it does nothing" in "\n".join(lines), lines
        # Permissions (#166): what isn't listed is refused, in words for the card; no field at all means everything.
        for asked, call, ok in ((None, "o.request_gate(lambda r: None)", True), (["party"], "o.request_gate(lambda r: None)", True),
                                ([], "o.request_gate(lambda r: None)", False), (["party"], "o.effect('e', 'E', lambda rate: None)", False),
                                ([], "o.secrets.get('k')", False), ([], "o.settings.get('k')", True),
                                (["bananas"], "pass", False), ("internet", "pass", False)):
            (fruit / "addon.py").write_text(f"def setup(o):\n    {call}\n")
            (fruit / "addon.json").write_text(json.dumps({"name": "fruit", "api": 1, **({} if asked is None else {"permissions": asked})}))
            loaded.clear()
            tried = load_folder(fruit)
            assert bool(tried.error) != ok, (asked, call, tried.error)
            assert ok or any(x in tried.error for x in ("without saying", "doesn’t know", "must be a list")), tried.error
        assert all(callable(getattr(Addon, c)) for _, calls in PERMISSIONS.values() for c in calls)
        loaded.clear()
        # Each code add-on in its own program (#164): its parts work as here; a crash or a hang restarts it, and a
        # third switches it off; the broker keeps the host key.
        __import__("supervisor").check(tmp)
    print("addons.py: ok")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--check" in sys.argv:
        raise SystemExit(check())
    if len(sys.argv) < 2 or (sys.argv[1] in ("run",) and len(sys.argv) < 4):
        raise SystemExit("python addons.py new <folder> <parts...>   start an add-on\n"
                         "python addons.py try <folder> [...]         try one without the app\n"
                         "python addons.py --check                    test this file\n"
                         "docs/addons.md says more.")
    if sys.argv[1:2] == ["new"]:
        import addon_template
        lines, right = addon_template.write(Path(sys.argv[2]), sys.argv[3:]) if len(sys.argv) > 2 else (["Say where:  new my-addon card effect"], False)
        print("\n".join(lines))
        raise SystemExit(0 if right else 1)
    if sys.argv[1:2] == ["try"]:
        lines, right = try_steps(sys.argv[2], sys.argv[3:])
        print("\n".join(lines))
        raise SystemExit(0 if right else 1)
    try:
        SUPERVISED = True
        said = run(sys.argv[2], sys.argv[3], json.loads(sys.stdin.readline() or "{}")) or "Done."
        print(make.sent(said))
    except Problem as e:
        raise SystemExit(make.sent(cut(e)))
