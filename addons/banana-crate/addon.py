"""Banana crate: a store (store, with browse) kept in a folder of song folders, and a button on each saved song
(song_button) that puts the song in. docs/addons.md, A song folder, says what the crate holds.

Pick the crate's folder on its card. Put in crate on a saved song packs its finished files in; Add a song then finds
the crate's songs, and Browse lists them all. A folder two computers share is a crate both can use.
Left out: original recordings (Make again on a crate song says its original isn't kept) and taking a song out
(delete its folder in the crate by hand).

Try it (Put in crate needs OpenSing running, so it is tried in the app):

    python helper/addons.py try addons/banana-crate save "folder=C:/Crate"
    python helper/addons.py try addons/banana-crate browse
    python helper/addons.py try addons/banana-crate find banana
    python helper/addons.py try addons/banana-crate fetch <a song's id>
"""
import contextlib
import json
import os
import re
import shutil
import time

FILES = ("backing.m4a", "lead.m4a", "bvox.m4a", "lead1.m4a", "lead2.m4a", "lyrics.json", "video.mp4", "graphics.cdg")
NEEDED = ("backing.m4a", "lead.m4a", "lyrics.json")  # every song has them
LYRICS = ("aligned", "check", "none", "cdg", "video")
ID = re.compile(r"[A-Za-z0-9_-]{11}")
JSON_MOST, LYRICS_MOST, FILE_MOST = 64 * 1024, 2 * 1024 ** 2, 2 * 1024 ** 3  # bytes: a song.json, a lyrics.json, any other file
SONG_ROOM, STATS_ROOM = 16_000, 4_000  # characters as JSON of what fetch returns, and of its stats, as OpenSing takes them
PAGE, FRESH, STALE = 50, 20, 3600  # songs a page of browse and of find; seconds the crate's list is kept; seconds a half is left


def inside(path, folder):
    """Whether path is no link and is really in folder, as a shared crate's songs must be."""
    # ponytail: checked once, then read: a crate is trusted not to be rewritten (a link swapped in) while it is read,
    # and a hard link isn't seen; a crate shared with someone not trusted would need to open files without following links
    real = lambda p: os.path.normcase(os.path.realpath(p))
    return not os.path.islink(path) and os.path.dirname(real(path)) == real(folder)


def good_stats(stats):
    """song.json's stats, if OpenSing would take them: a small dict whose "maker", if any, is a number. Otherwise {}."""
    try:
        maker = stats.get("maker", 0) if isinstance(stats, dict) else None
        ok = isinstance(maker, (int, float)) and not isinstance(maker, bool) and len(json.dumps(stats, allow_nan=False)) <= STATS_ROOM
    except Exception:
        ok = False
    return stats if ok else {}


def read_song(crate, name, sid=None):
    """The song in the crate's folder name, from its song.json and checked, or None to leave it out. sid: the song's
    id when the folder isn't named by it (a Put's <id>.part, checked before it goes in)."""
    home, sid = os.path.join(crate, name), sid or name
    try:  # anything at all wrong with one song (even a song.json nested too deep to read) leaves that song out only
        if not ID.fullmatch(sid) or not os.path.isdir(home) or not inside(home, crate):
            return None
        about = os.path.join(home, "song.json")
        if not os.path.isfile(about) or not inside(about, home) or os.path.getsize(about) > JSON_MOST:
            return None
        with open(about, encoding="utf-8") as f:
            got = json.load(f)
        files = got.get("files") if isinstance(got, dict) else None
        if not (isinstance(got, dict) and got.get("format") == 1 and isinstance(got.get("title"), str) and got["title"].strip() and isinstance(got.get("artist"), str)
                and isinstance(got.get("duration"), (int, float)) and not isinstance(got["duration"], bool) and got.get("lyrics") in LYRICS
                and isinstance(files, list) and all(isinstance(f, str) and f in FILES for f in files)
                and len(set(files)) == len(files) and set(NEEDED) <= set(files)):
            return None
        for f in files:  # only now is a name from song.json used as a path: it is one of FILES
            path = os.path.join(home, f)
            if not os.path.isfile(path) or not inside(path, home) or os.path.getsize(path) > (LYRICS_MOST if f == "lyrics.json" else FILE_MOST):
                return None
        song = {"id": sid, **{k: got[k] for k in ("title", "artist", "duration", "lyrics", "files")}, "stats": good_stats(got.get("stats"))}
        if len(json.dumps(song, allow_nan=False)) > SONG_ROOM:  # too long for OpenSing to take, or a duration of NaN
            return None
    except Exception:
        return None
    return song


def kind(song):
    return "video" if "video.mp4" in song["files"] else "cdg" if "graphics.cdg" in song["files"] else "audio"


def listed(song):
    return {"id": song["id"], "title": song["title"], "artist": song["artist"], "duration": song["duration"], "kind": kind(song)}


def clear(crate):
    """Tidies halves left an hour or more by a Put in crate that stopped: an <id>.part goes, and an <id>.old goes back
    to being <id> if that is missing, or goes. A newer one may be another computer's Put, still going."""
    for entry in os.scandir(crate):
        stem, dot, end = entry.name.rpartition(".")
        if not (dot and end in ("part", "old") and ID.fullmatch(stem) and entry.is_dir(follow_symlinks=False)):
            continue
        try:  # its newest change: the folder's, or that of anything in it
            newest = max([entry.stat(follow_symlinks=False).st_mtime] + [e.stat(follow_symlinks=False).st_mtime for e in os.scandir(entry.path)])
            if time.time() - newest < STALE:
                continue
            if end == "old" and not os.path.lexists(os.path.join(crate, stem)):
                os.replace(entry.path, os.path.join(crate, stem))
                continue
        except OSError:
            continue
        shutil.rmtree(entry.path, ignore_errors=True)  # rmtree takes no link's way out: a link is left as it is


def setup(opensing):
    kept = {"key": None, "at": 0.0, "songs": []}

    def crate():
        return opensing.settings.get("folder", "")

    def songs():
        """Every song in the crate, sorted by title then artist."""
        # ponytail: the whole crate is read again when its folder changes or every 20 s; an index file if crates get huge
        folder = crate()
        if not folder:
            return []
        try:
            key = (folder, os.stat(folder).st_mtime)
            if kept["key"] != key or time.monotonic() - kept["at"] > FRESH:
                found = [s for s in (read_song(folder, e.name) for e in os.scandir(folder)) if s]
                found.sort(key=lambda s: (s["title"].casefold(), s["artist"].casefold()))
                kept.update(key=key, at=time.monotonic(), songs=found)
        except OSError as e:
            opensing.log(f"The crate can't be read: {e}")
            return []
        return kept["songs"]

    def find(text):
        text = text.casefold().strip()
        return [listed(s) for s in songs() if text in s["title"].casefold() or text in s["artist"].casefold()][:PAGE]

    def browse(page):
        every = songs()
        return {"items": [listed(s) for s in every[page * PAGE:(page + 1) * PAGE]], "more": len(every) > (page + 1) * PAGE}

    def fetch(song, folder, progress):
        here = crate()
        got = read_song(here, song) if here and ID.fullmatch(song) else None  # read again: a shared crate may have changed
        if not got:
            return None
        progress("Taking it out of the banana crate")
        try:
            for name in got["files"]:
                shutil.copyfile(os.path.join(here, song, name), folder / name)
        except OSError as e:
            for name in got["files"]:  # nothing half copied is left
                with contextlib.suppress(OSError):
                    (folder / name).unlink(missing_ok=True)
            opensing.log(f"Couldn't take {song} out of the crate: {e}")
            raise opensing.Problem("The crate's copy of that song couldn't be read. Try again.") from None
        return {k: got[k] for k in ("title", "artist", "duration", "lyrics", "stats", "files")}

    def put(song, guest):
        folder = crate()
        if not folder:
            raise opensing.Problem("Pick a folder for the crate first, on its card.")
        if not os.path.isdir(folder):
            raise opensing.Problem("The crate's folder isn't there. Pick it again on its card.")
        if not opensing.server:
            raise opensing.Problem("OpenSing isn't ready yet. Try again in a moment.")
        import requests
        r = requests.get(f"{opensing.server}/api/songs?full=1", headers=opensing.auth, timeout=30)  # full: with its stats, so its mode travels
        r.raise_for_status()
        about = next((s for s in r.json() if s.get("id") == song["id"]), None) if ID.fullmatch(str(song["id"])) else None
        if not about:
            raise opensing.Problem("That song isn't saved here any more.")
        clear(folder)
        home, part, old = (os.path.join(folder, song["id"] + end) for end in ("", ".part", ".old"))
        busy = opensing.Problem("That song's folder in the crate is in use. Close anything using it and try again.")
        try:
            os.mkdir(part)
        except OSError:
            raise busy from None
        try:
            files = []
            for name in FILES:
                with requests.get(f"{opensing.server}/api/files/{song['id']}/{name}", headers=opensing.auth, stream=True, timeout=120) as r:
                    if r.status_code == 404:  # the song hasn't got this one
                        if name in NEEDED:
                            raise opensing.Problem(f"Its {name} is missing, so it can't go in the crate.")
                        continue
                    r.raise_for_status()
                    with open(os.path.join(part, name), "wb") as f:
                        for block in r.iter_content(1 << 20):
                            f.write(block)
                files.append(name)
            duration = about.get("duration")
            with open(os.path.join(part, "song.json"), "w", encoding="utf-8") as f:
                json.dump({"format": 1, "title": about.get("title") or song["title"], "artist": about.get("artist") or "",
                           "duration": duration if isinstance(duration, (int, float)) and not isinstance(duration, bool) else 0,
                           "lyrics": about.get("lyrics") if about.get("lyrics") in LYRICS else "none", "stats": good_stats(about.get("stats")), "files": files}, f, ensure_ascii=False)
            if not read_song(folder, os.path.basename(part), song["id"]):  # one a reader would leave out never replaces the copy there
                raise opensing.Problem("That song's files are too big or not whole, so it can't go in the crate.")
            # Into place: the song there before moves aside, the new one in, and the old one goes. A reader never sees half.
            try:
                if os.path.lexists(home):
                    os.replace(home, old)
                    os.utime(old)  # its age starts now: another computer's tidying leaves it alone while this Put goes on
                os.replace(part, home)
            except OSError:
                if os.path.lexists(old) and not os.path.lexists(home):
                    with contextlib.suppress(OSError):
                        os.replace(old, home)  # the song there before stays
                raise busy from None
        finally:
            shutil.rmtree(part, ignore_errors=True)
        shutil.rmtree(old, ignore_errors=True)
        kept["key"] = None  # read again at once: find, browse, and the card's count
        opensing.refresh()  # the card's status is only asked when OpenSing looks again: its count goes up now
        return "Put in the crate."

    def save(values):
        folder = values.get("folder", "")
        if folder and not os.path.isdir(folder):
            raise opensing.Problem(f"Crate folder: there is no folder at {folder}")
        if folder:
            clear(folder)
        opensing.settings.set("folder", folder)
        return "Saved."  # the count is in the status line, which goes on changing: this answer stays on the card

    def status():
        n = len(songs())
        return {"text": f"{n} song{'' if n == 1 else 's'} in the crate." if crate() else "Pick a folder for the crate.",
                "values": {"folder": crate()}}

    opensing.card(
        note="A crate of finished songs in a folder. Put in crate on a saved song packs it in; Add a song finds and browses the crate.",
        fields=[{"name": "folder", "label": "Crate folder", "kind": "folder"}],
        actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
        status=status,
    )
    opensing.store(find, fetch, browse=browse)
    opensing.song_button("Put in crate", put)
