"""The music folder: finds songs by the audio files' own tags (title, artist, album), wherever they are in the folder.

An audio file with a .cdg file of the same name next to it is a karaoke song already (MP3+G): it has "kind": "cdg".
So is a .zip that holds such a pair, which is how they are usually sold. A video file is a karaoke video, with the
words in its picture: "kind": "video".

Each file's tags are read once with ffprobe and kept in a cache file, so later searches are instant. Only new or
changed files are read again. A file with no tags falls back to its name ("Artist - Title" or "01 - Title").
The folders are listed in the background, and the cache is saved every few hundred files read, so a first listing
that is stopped carries on where it was. Searches use the last list, through a word index, and never wait for one.
Check:  python library.py --check
"""
import base64
import hashlib
import heapq
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from array import array
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from make import WORK, Said, norm

AUDIO = (".mp3", ".m4a", ".flac", ".wav", ".ogg", ".opus", ".aac", ".wma", ".aiff", ".alac")  # the first is preferred
VIDEO = {".mp4", ".m4v", ".mov", ".mkv", ".avi", ".webm"}
CACHE = WORK / "library.json"
FRESH = 30  # seconds before the folder is listed again
SAVE_EVERY = 500  # files read between saves of the cache
PAGE = 50  # songs on a page of Browse
BROWSE_ID = "-folder"  # the music folder among the stores to browse: no add-on can have this name
FORMATS = {}  # the helper sets this: kinds of file that add-ons can read, by extension (addons.py formats)
_lock = threading.Lock()  # guards starting a listing and choosing the list
_index = {"folder": None, "listed": 0, "songs": [], "hidden": [], "missing": [], "partial": False}  # replaced whole, never changed
_scan = {"thread": None, "folder": None, "done": 0, "total": 0, "next": None, "failed": None}  # the listing under way: files read of those to read; the folders to list after it; the last that failed
_unsaved = {"cache": None}  # the cache, when the last save failed


def zipped(path):
    """The audio file and the .cdg file inside a karaoke .zip, as their names in it, or None."""
    try:
        with zipfile.ZipFile(path) as z:
            names = [i.filename for i in z.infolist() if not i.is_dir()]
    except (OSError, zipfile.BadZipFile):
        return None
    audio = [x for x in names if Path(x).suffix.lower() in AUDIO]
    disc = [x for x in names if x.lower().endswith(".cdg")]
    return (audio[0], disc[0]) if len(audio) == 1 and len(disc) == 1 else None


def _discs(entries):
    """The graphics files beside the music. A folder or broken link with the right name doesn't count."""
    for entry in entries:
        if entry.name.lower().endswith(".cdg"):
            try:
                if entry.is_file():
                    yield entry.name
            except OSError:
                continue


def pair(path, folder=None):
    """A karaoke song's audio file and .cdg file, or None if path isn't one. A .zip's pair is unpacked into folder;
    without a folder, this only says whether there is one."""
    if path.suffix.lower() == ".zip":
        inside = zipped(path)
        if not inside or not folder:
            return inside
        with zipfile.ZipFile(path) as z:  # under our own names: a name in a zip may point outside the folder
            out = [folder / ("disc" + Path(inside[0]).suffix.lower()), folder / "disc.cdg"]
            for name, to in zip(inside, out):
                to.write_bytes(z.read(name))
        return tuple(out)
    disc = next((p for p in (path.with_suffix(".cdg"), path.with_suffix(".CDG")) if p.is_file()), None)
    if not disc and path.suffix.lower() in AUDIO:
        # A case-sensitive drive may spell either part differently. Don't relist a large folder for
        # every plain audio file: the scan already knows which songs had graphics beside them.
        song = _index.get("by_id", {}).get(song_id(path))
        if not song or song["kind"] == "cdg":
            wanted = path.with_suffix(".cdg").name.lower()
            try:
                with os.scandir(path.parent) as entries:
                    name = min((n for n in _discs(entries) if n.lower() == wanted), default=None)
            except OSError:
                return None  # the folder disappeared or can't be read
            if name:
                disc = path.with_name(name)
    return (path, disc) if disc else None


def song_id(path):
    """11 characters, like the other song IDs. It starts with f, so it's clearly a file."""
    return "f" + base64.urlsafe_b64encode(hashlib.sha1(str(path).lower().encode()).digest()).decode()[:10]


def read_tags(path):
    kind = FORMATS.get(path.suffix.lower())
    if kind:  # an add-on's kind of file: what the add-on says about it, over the file's name
        tags = {**named(path.stem, ""), "album": "", "duration": 0}
        try:
            said = kind["about"](path) if kind["about"] else None
        except Exception:  # the add-on can't say: the file's name will do
            said = None
        if said is False:  # the add-on says it isn't a song, such as words with no music beside them
            return None
        for key in ("title", "artist", "duration"):
            if said and said.get(key):
                tags[key] = round(float(said[key]), 1) if key == "duration" else str(said[key])
        tags["own"] = [k for k in ("title", "artist", "duration") if said and said.get(k)]  # an older cache lacks it
        if said and said.get("music"):  # the audio file it goes with: songs() lists the two as one
            tags["music"] = str(said["music"])
        return tags
    if path.suffix.lower() == ".zip":  # the tags of the audio inside, under the zip's name
        with tempfile.TemporaryDirectory() as tmp:
            inside = pair(path, Path(tmp))
            tags = inside and read_tags(inside[0])
        if tags and tags["title"] == "disc":
            tags.update(named(path.stem, ""))
        return tags
    try:
        out = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(path)],
                             capture_output=True, text=True, encoding="utf-8", timeout=20).stdout
        fmt = json.loads(out)["format"]
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return None  # not audio ffprobe can read
    tags = {k.lower(): str(v).strip() for k, v in fmt.get("tags", {}).items()}
    title, artist = tags.get("title", ""), tags.get("artist") or tags.get("album_artist", "")
    if not title:  # no tags: the file's name
        title, artist = named(path.stem, artist).values()
    return {"title": title, "artist": artist, "album": tags.get("album", ""),
            "duration": round(float(fmt.get("duration") or 0), 1)}


def named(stem, artist):
    """Title and artist from a file's name: "Artist - Title", "01 - Title", or a karaoke disc's
    "ZM04921 - Artist - Title"."""
    name = re.sub(r"^\d+\s*[-._]\s*", "", stem).strip()
    if name.count(" - ") >= 2:
        name = re.sub(r"^[A-Za-z]{1,6}[\d-]{2,}\w*\s+-\s+", "", name)  # the disc's number
    artist_part, sep, title_part = name.partition(" - ")
    return {"title": title_part, "artist": artist or artist_part} if sep else {"title": name, "artist": artist}


def split_folders(folder):
    """The music folders, one per line, as the party keeps them (src/index.js): only a newline ends a line, a
    path too long to be one is left out, and so is any folder past the 20th."""
    dirs = [line.strip() for line in str(folder or "").split("\n")]
    return list(dict.fromkeys(d for d in dirs if d and len(d) <= 400))[:20]


def missing(folder):
    """The music folders that can't be found: unplugged, moved, from another computer, or gone while being listed."""
    dirs = split_folders(folder)
    if _index["folder"] == "\n".join(dirs):
        return _index["missing"]
    return [d for d in dirs if not Path(d).is_dir()]


def _load():
    """The cache: the one that couldn't be saved last time, if any, over the older one on disk."""
    if _unsaved["cache"] is not None:
        return dict(_unsaved["cache"])
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(cache):
    """Written whole beside the cache, then swapped in: a stop halfway leaves the last one as it was. Another program
    reading it (a virus scanner, say) can hold the swap up for a moment: it's tried again, and if it still fails the
    list is kept in memory and saved next time."""
    for attempt in range(5):
        try:
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            part = CACHE.with_name(CACHE.name + ".part")
            part.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
            os.replace(part, CACHE)
            _unsaved["cache"] = None
            return
        except OSError as e:
            if attempt == 4:
                logging.warning("Couldn't save the music folder's list: %s", e)
            else:
                time.sleep(0.2)
    _unsaved["cache"] = cache


def _inside(dirs):
    """A test for a path being in one of the folders."""
    tops = tuple(os.path.join(os.path.normcase(str(Path(d))), "") for d in dirs)
    return lambda path: os.path.normcase(path).startswith(tops)


def _kind(path):
    """A file's kind from its name alone, for a cache from before kinds were kept in it."""
    ext = os.path.splitext(path)[1].lower()
    return FORMATS[ext]["name"] if ext in FORMATS else "video" if ext in VIDEO else "cdg" if ext == ".zip" else "audio"


def _walk(d, seen, exts):
    """One music folder's files: {path: (stamp, the folder's time for an add-on's file, kind)}. Raises OSError if the
    folder can't be listed: unplugged (even halfway through), moved, or from another computer. Links to folders
    aren't followed (junctions are, as before, each folder once); a file is listed once, however many links lead to
    it (seen: the real paths listed so far)."""
    top, mine, reals, visited = str(Path(d)), {}, set(), set()
    if not os.path.isdir(top):
        raise FileNotFoundError(d)
    todo = [top]
    while todo:
        here = todo.pop()
        real = os.path.realpath(here)
        if os.path.normcase(real) in visited:  # a junction back into a folder already listed (it would loop)
            continue
        visited.add(os.path.normcase(real))
        try:
            with os.scandir(here) as found:
                entries = list(found)
        except OSError:
            if here == top:
                raise
            continue  # a folder inside it that can't be opened: the rest still counts
        discs = {name.lower() for name in _discs(entries)}
        near = None
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    todo.append(e.path)
                    continue
                ext = os.path.splitext(e.name)[1].lower()
                if ext not in exts or not e.is_file():
                    continue
                # The same file once, when one folder is inside another or a link leads to it. Names differ only in
                # case on Windows.
                same = os.path.normcase(os.path.realpath(e.path) if e.is_symlink() else os.path.join(real, e.name))
                if same in seen or same in reals:
                    continue
                reals.add(same)
                st = e.stat()
                if ext in FORMATS:
                    # The folder's time, which a file added, removed or renamed in it changes: an add-on's file it
                    # left out (words without their music, say) is asked about again then.
                    near = near or os.stat(here).st_mtime_ns
            except OSError:
                continue
            kind = _kind(e.name)
            if kind == "audio" and os.path.splitext(e.name)[0].lower() + ".cdg" in discs:
                kind = "cdg"
            mine[e.path] = (f"{st.st_mtime_ns}:{st.st_size}", near if ext in FORMATS else None, kind)
    if not os.path.isdir(top):  # unplugged while it was being listed
        raise FileNotFoundError(d)
    seen |= reals
    return mine


def _kept(cache, dirs):
    """The folders' files as the cache has them, for a folder that's gone or not listed yet: {path: kind}. Only the
    kinds of file taken now: an add-on's that has been switched off since is left out."""
    inside, exts, files = _inside(dirs), _exts(), {}
    for k, v in cache.items():
        ext = os.path.splitext(k)[1].lower()
        if "tags" in v and ext in exts and inside(k):
            files[k] = v["kind"] if v.get("kind") in ("audio", "cdg", "video") and ext not in FORMATS else _kind(k)
    return files


def _exts():
    return {*AUDIO, *VIDEO, ".zip", *FORMATS}


def _build(cache, files):
    """The list of songs from files ({path: kind}, each with its tags in the cache), and its word index."""
    found = []
    for p in sorted(files, key=lambda p: os.path.normcase(p).split(os.sep)):  # as Path sorts them
        tags = cache[p]["tags"]
        if tags:
            found.append({"id": song_id(p), "path": p, **tags, "kind": files[p],
                          "words": norm(" ".join((tags["title"], tags["artist"], tags["album"])))})
    # An add-on's file that names the music it goes with (words beside their song) stands for that music, as a
    # .cdg does: one song in the list, with the music's tags where the add-on gave none. The music stays findable
    # by its ID, for a song already queued.
    where = lambda p: os.path.normcase(str(Path(p)))
    by_path = {where(s["path"]): s for s in found}
    hidden = []
    for s in found:
        m = s.get("music") and by_path.get(where(s["music"]))
        if m:
            s.update({k: m[k] for k in ("title", "artist", "album", "duration") if k not in s["own"]})
            s["words"] = norm(" ".join((s["title"], s["artist"], s["album"])))
            if m["kind"] == "audio":  # a karaoke disc or a video stays a song of its own
                hidden.append(m)
    gone_ids = {id(h) for h in hidden}
    found = [s for s in found if id(s) not in gone_ids]
    # The index: each word's first one to four letters, to the songs with such a word (their places in the list, in
    # an array: a quarter of a set's memory). A longer word typed is checked against those songs' words.
    words, starts = [s["words"].split() for s in found], {}
    for n, ws in enumerate(words):
        for start in {w[:k] for w in ws for k in range(1, min(len(w), 4) + 1)}:
            starts.setdefault(start, array("I")).append(n)
    titles = [norm(s["title"]) for s in found]
    order = sorted(range(len(found)), key=lambda n: (norm(found[n]["artist"]), titles[n]))  # by artist, then title
    rank = [0] * len(found)
    for i, n in enumerate(order):
        rank[n] = i
    by_id = {}
    for s in (*found, *hidden):
        by_id.setdefault(s["id"], s)
    return {"songs": found, "hidden": hidden, "words": words, "starts": starts, "titles": titles, "order": order, "rank": rank, "by_id": by_id}


def _scan_now(key, dirs):
    """Lists the folders, reads the tags of new and changed files SAVE_EVERY at a time, saving the cache after each
    lot, and puts the new list in place for searches, if they still want these folders. A folder that's gone keeps
    its songs from the cache."""
    global _index
    cache, files, gone, seen = _load(), {}, [], set()
    if "ready" in _index and _index["folder"] == key:  # nothing to show yet: what the cache has, while they are listed
        ix = _build(cache, _kept(cache, dirs))
        absent = [d for d in dirs if not Path(d).is_dir()]  # here, not under the lock: a network folder can take its time
        with _lock:
            if "ready" in _index and _index["folder"] == key:
                ready, _index = _index["ready"], {**ix, "folder": key, "listed": 0, "missing": absent, "partial": True}
                ready.set()
    exts = _exts()
    for d in dirs:
        try:
            files.update(_walk(d, seen, exts))
        except OSError:  # the others still count
            gone.append(d)
    was_there = _inside(gone)

    def stale(p):
        """Read again: the file changed; or an add-on's file was listed by an older OpenSing; or it was left out,
        or goes with music, and a file beside it was added, removed or renamed since."""
        was, (stamp, near, _) = cache.get(p, {}), files[p]
        if was.get("stamp") != stamp:
            return True
        if near is None:
            return False
        tags = was["tags"]
        return (tags is not None and "own" not in tags) or ((tags is None or "music" in tags) and was.get("near") != near)

    new = [p for p in files if stale(p)]
    changed = False
    for p, (_, _, kind) in files.items():  # kinds are kept too, for a folder's songs while it's gone
        if p in cache and cache[p].get("kind") != kind:
            cache[p]["kind"], changed = kind, True

    # What the list is made from: when none of it changed, the list in place stays.
    sig = hash((frozenset(files.items()), tuple(gone), tuple(sorted((k, v["name"]) for k, v in FORMATS.items()))))

    def publish(partial):
        global _index
        wanted = lambda: _index["folder"] == key and (_index["partial"] or not partial)  # the host may have moved on
        if not wanted():
            return
        if not partial and not new and not _index["partial"] and _index.get("sig") == sig:
            with _lock:
                if wanted():
                    _index = {**_index, "listed": time.time()}
            return
        files_now = {p: v[2] for p, v in files.items() if p in cache}
        ix = _build(cache, {**_kept(cache, gone), **files_now})
        with _lock:
            if wanted():
                _index = {**ix, "folder": key, "listed": 0 if partial else time.time(), "missing": gone, "partial": partial, "sig": sig}

    missing_tags = object()

    def tried(p):
        """A file's tags, or None if it can't be read: but not when it went while being read (its disk unplugged),
        which is left out of the cache, to be read again. Not even with tags from its name, as an add-on's file
        whose about() failed has."""
        tags = read_tags(Path(p))
        return missing_tags if not os.path.exists(p) else tags

    kept = lambda: {k: v for k, v in cache.items() if k in files or was_there(k)}  # a folder that's gone keeps its tags
    _scan.update(done=0, total=len(new))
    started = shown = time.time()
    if new:
        print(f"Reading {len(new):,} new files in the music folder", flush=True)
    with ThreadPoolExecutor(8) as pool:
        for at in range(0, len(new), SAVE_EVERY):
            lot = new[at:at + SAVE_EVERY]
            for p, tags in zip(lot, pool.map(tried, lot)):
                if tags is not missing_tags:
                    stamp, near, kind = files[p]
                    cache[p] = {"stamp": stamp, "tags": tags, "kind": kind, **({"near": near} if near is not None else {})}
            if _index["folder"] != key:  # other folders chosen meanwhile: this one saves and drops nothing
                return
            cache = kept()
            _save(cache)
            _scan["done"] = at + len(lot)
            if time.time() - shown > 5:  # a first listing: the songs read so far can be found already
                publish(True)
                shown = time.time()
    if _index["folder"] != key:
        return
    if not new and (changed or len(kept()) != len(cache) or _unsaved["cache"] is not None):  # kinds, files deleted
        cache = kept()
        _save(cache)
    if new:
        print(f"Read them in {time.time() - started:.0f} s", flush=True)
    publish(False)


def _listing(key, dirs):
    try:
        _scan_now(key, dirs)
        _scan["failed"] = None
    except Exception:
        logging.exception("Couldn't list the music folder")
        was = _scan["failed"] if _scan["failed"] and _scan["failed"]["folder"] == key else {"count": 0}
        _scan["failed"] = {"folder": key, "at": time.time(), "count": was["count"] + 1}
    finally:
        with _lock:
            if "ready" in _index and _index["folder"] == key:  # it failed: a path_of waiting for it doesn't wait for ever
                _index["ready"].set()
            then, _scan["next"] = _scan["next"], None
            if then and then[0] == _index["folder"]:  # the host chose other folders meanwhile: those now
                _spawn(*then)


def _spawn(key, dirs):
    t = threading.Thread(target=_listing, args=(key, dirs), daemon=True, name="music folder")
    _scan.update(thread=t, folder=key, done=0, total=0)
    t.start()


def _start(key, dirs):
    """Lists the folders in a thread of its own; other folders than those being listed, once that's done. Call with
    _lock held. After a listing of the same folders failed, not again for 30 s, then a minute, and so on (10 at most)."""
    t, failed = _scan["thread"], _scan["failed"]
    if failed and failed["folder"] == key and time.time() - failed["at"] < min(30 * 2 ** (failed["count"] - 1), 600):
        return
    if not (t and t.is_alive()):
        _spawn(key, dirs)
    elif _scan["folder"] != key:
        _scan["next"] = (key, dirs)


def _ready(folder, wait=False):
    """The list for these folders: the last one made, while a new one is made in the background when it's older than
    FRESH seconds. Never waits for a listing. The first time there's nothing until what the cache has of them is
    read, in the background too; wait: wait for that (a minute at most), but not for the listing."""
    global _index
    dirs = split_folders(folder)
    key = "\n".join(dirs)
    with _lock:
        if _index["folder"] != key:
            if "ready" in _index:  # a path_of waiting for the folders before doesn't wait on
                _index["ready"].set()
            _index = {**_build({}, {}), "folder": key, "listed": 0, "missing": [], "partial": True, "ready": threading.Event()}
        ix = _index
        if time.time() - ix["listed"] >= FRESH:
            _start(key, dirs)
    if wait and "ready" in ix:
        ix["ready"].wait(60)
        if _index["folder"] != key:  # other folders chosen meanwhile: this song isn't in them
            return {**ix, "by_id": {}}
        ix = _index
    if len(ix["missing"]) == len(dirs) and not ix["songs"]:  # none can be found: not the same as no songs
        raise FileNotFoundError(f"No such folder: {key}")
    return ix


def scan(folder):
    """Lists the folders now, after any listing under way, and waits for it: for the checks."""
    global _index
    while _scan["thread"] and _scan["thread"].is_alive():
        _scan["next"] = None
        _scan["thread"].join()
    dirs = split_folders(folder)
    key = "\n".join(dirs)
    with _lock:
        if _index["folder"] != key:
            _index = {**_build({}, {}), "folder": key, "listed": 0, "missing": [], "partial": True, "ready": threading.Event()}
    _scan_now(key, dirs)


def reading(folder):
    """How far the listing of these folders has got, or "" when the list is whole: pages showing a part of it ask
    again while it isn't. Asked before the list is used, so a list that gets whole in between costs one more ask,
    never a part shown as if whole. A listing that failed says nothing: it's tried again later, not every ask.
    A whole list older than FRESH seconds is listed again by the ask that follows (_ready), or is being listed: that
    says so too, so a file added to the folder since is found by the ask after (#183)."""
    key, ix, failed = "\n".join(split_folders(folder)), _index, _scan["failed"]
    if not key or (failed and failed["folder"] == key):
        return ""
    listing = _scan["folder"] == key and _scan["thread"] and _scan["thread"].is_alive()
    if listing and _scan["total"]:  # new files coming
        return Said("files.reading", done=_scan['done'], total=_scan['total'])
    if ix["folder"] == key and not ix["partial"]:
        return Said("files.checking") if listing or time.time() - ix["listed"] >= FRESH else ""
    return Said("files.folder")  # not listed yet, listed after other folders, or what the cache had so far


def songs(folder):
    """Every song in the music folders, with its tags, as last listed."""
    return _ready(folder)["songs"]


def _out(s):
    return {k: s[k] for k in ("id", "title", "artist", "duration", "kind")}


def search(folder, query, limit=20):
    """Songs whose title, artist or album has every word of the query, a word typed in part. Title matches first."""
    words = norm(query).split()
    if not words or not folder:
        return []
    ix = _ready(folder)
    hits = None
    for w in words:
        got = ix["starts"].get(w[:4], ())
        got = set(got) if hits is None else hits.intersection(got)
        if len(w) > 4:
            got = {n for n in got if any(x.startswith(w) for x in ix["words"][n])}
        hits = got
        if not hits:
            return []
    titles, rank = ix["titles"], ix["rank"]
    best = heapq.nsmallest(limit, hits, key=lambda n: (not all(w in titles[n] for w in words), rank[n]))
    return [_out(ix["songs"][n]) for n in best]


def browse(folder, page):
    """A page of the music folder's songs, by artist then title: (songs as search gives them, whether there's more)."""
    ix = _ready(folder)
    return [_out(ix["songs"][n]) for n in ix["order"][page * PAGE:(page + 1) * PAGE]], len(ix["order"]) > (page + 1) * PAGE


def path_of(folder, song):
    """The file for a song ID from search, or None."""
    if not folder:
        return None
    s = _ready(folder, wait=True)["by_id"].get(song)  # a song queued before the helper started is in the cache
    return Path(s["path"]) if s else None


def check():
    import shutil
    import tempfile
    from make import ffmpeg
    global CACHE, FORMATS
    tmp = Path(tempfile.mkdtemp())
    try:
        CACHE = tmp / "cache.json"
        music = tmp / "music"
        (music / "Some Folder").mkdir(parents=True)
        tagged = music / "Some Folder" / "track1.mp3"
        ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", 2, "-metadata", "title=Enter Sandman",
               "-metadata", "artist=Metallica", "-metadata", "album=Metallica", tagged)
        ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", 1, music / "03 - Zombie.mp3")
        (music / "notes.txt").write_text("not audio")
        ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", 1, music / "Abba - Waterloo.mp3")
        (music / "Abba - Waterloo.cdg").write_bytes(bytes(24))
        with zipfile.ZipFile(music / "SF123-04 - Queen - Bohemian Rhapsody.zip", "w") as z:
            z.write(music / "Abba - Waterloo.mp3", "track.mp3")
            z.writestr("track.cdg", bytes(24))
        with zipfile.ZipFile(music / "photos.zip", "w") as z:
            z.writestr("a.txt", "x")
        scan(str(music))  # searches never wait for a listing: the checks do
        # Found by its tags, not by its folder or file name.
        assert [s["title"] for s in search(str(music), "metallica")] == ["Enter Sandman"]
        assert search(str(music), "sandm")[0]["artist"] == "Metallica", "a word can be typed in part"
        assert search(str(music), "some folder") == [] and search(str(music), "track1") == [], "names don't count when there are tags"
        # No tags: the file's name, without the track number.
        assert search(str(music), "zombie")[0]["title"] == "Zombie"
        # A .cdg next to it makes it a karaoke song.
        assert search(str(music), "waterloo")[0]["kind"] == "cdg" and search(str(music), "zombie")[0]["kind"] == "audio"
        # Only a file counts. The scan and the job must agree even on a case-sensitive drive.
        beside = tagged.with_name("TRACK1.CdG")
        beside.mkdir()
        scan(str(music))
        assert search(str(music), "sandman")[0]["kind"] == "audio" and pair(tagged) is None, "a directory is not a disc"
        beside.rmdir()
        beside.write_bytes(bytes(24))
        scan(str(music))
        assert search(str(music), "sandman")[0]["kind"] == "cdg"
        assert pair(tagged)[1].samefile(beside), "use the file that made the song show as karaoke"
        beside.unlink()
        scan(str(music))
        assert search(str(music), "sandman")[0]["kind"] == "audio" and pair(tagged) is None
        assert pair(tmp / "missing" / "track.mp3") is None
        # A zipped pair too, named from the zip when the audio has no tags. Any other zip is left out.
        queen = search(str(music), "bohemian")[0]
        assert (queen["artist"], queen["title"], queen["kind"]) == ("Queen", "Bohemian Rhapsody", "cdg") and search(str(music), "photos") == []
        unpacked = pair(path_of(str(music), queen["id"]), tmp)
        assert [p.name for p in unpacked] == ["disc.mp3", "disc.cdg"] and unpacked[1].read_bytes() == bytes(24)
        assert named("Blink182 - Dammit", "") == {"title": "Dammit", "artist": "Blink182"}, "a band with a number is not a disc number"
        hit = search(str(music), "enter sandman")[0]
        assert len(hit["id"]) == 11 and path_of(str(music), hit["id"]) == tagged
        assert json.loads(CACHE.read_text(encoding="utf-8")), "tags are cached"
        # A missing folder must not look like an empty one, once it has been looked at (in the background: a network
        # folder can take its time to answer).
        assert search(str(tmp / "gone"), "zombie") == []
        while _scan["thread"].is_alive():
            _scan["thread"].join()
        try:
            search(str(tmp / "gone"), "zombie")
            raise AssertionError("a missing folder must not look like an empty one")
        except FileNotFoundError:
            pass
        # Several folders, one per line. One that's gone (an unplugged drive) leaves the others' songs, and is named.
        both = f"{tmp / 'gone'}\n{music}"
        scan(both)
        assert search(both, "zombie")[0]["title"] == "Zombie" and missing(both) == [str(tmp / "gone")]
        # A folder inside another one doesn't list its songs twice.
        scan(f"{music}\n{music / 'Some Folder'}")
        assert len(search(f"{music}\n{music / 'Some Folder'}", "metallica")) == 1
        scan(f"{music / 'Some Folder'}\n{music}")
        assert len(search(f"{music / 'Some Folder'}\n{music}", "metallica")) == 1, "whichever comes first"
        # Folders are split as the party splits them: only at a newline, at most 20, none cut short.
        assert split_folders("a\u2028b\r\nc\n" + "x" * 401 + "".join(f"\n{i}" for i in range(30))) == ["a\u2028b", "c"] + [str(i) for i in range(18)]
        # An add-on's kind of file that says it isn't a song is left out, until a file beside it changes that.
        asked = []
        FORMATS = {".txt": {"name": "words", "about": lambda p: asked.append(p.name) or ({} if p.with_suffix(".mp3").is_file() else False)}}
        try:
            (music / "Abba - Waterloo.txt").write_text("words")  # beside its music, in the same folder as notes.txt
            scan(str(music))
            assert [s["title"] for s in search(str(music), "notes")] == [] and "words" in [s["kind"] for s in search(str(music), "waterloo")]
            ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", 1, music / "notes.mp3")
            asked.clear()
            scan(str(music))
            assert [s["kind"] for s in search(str(music), "notes")] == ["audio", "words"]
            assert asked == ["notes.txt"], "only the file it left out is asked again, not one it listed"
            # One that names its music stands for it: one song, with the music's tags, the music still found by its ID.
            FORMATS[".txt"]["about"] = lambda p: {"music": str(p.with_suffix(".mp3"))} if p.with_suffix(".mp3").is_file() else False
            (music / "Some Folder" / "track1.txt").write_text("words")
            scan(str(music))
            one = search(str(music), "metallica")
            assert [(s["kind"], s["title"], s["duration"]) for s in one] == [("words", "Enter Sandman", 2.0)], one
            assert path_of(str(music), hit["id"]) == tagged, "a queued song's music can still be opened"
            # Listed by an older OpenSing, which kept no "own": asked again.
            old = json.loads(CACHE.read_text(encoding="utf-8"))
            old[str(music / "Some Folder" / "track1.txt")]["tags"] = {**named("track1", ""), "album": "", "duration": 0}
            CACHE.write_text(json.dumps(old), encoding="utf-8")
            scan(str(music))
            assert [s["kind"] for s in search(str(music), "metallica")] == ["words"], "an older cache is read again"
            # Its music swapped for another kind: asked again, still one song.
            FORMATS[".txt"]["about"] = lambda p: next(({"music": str(x)} for x in (p.with_suffix(".mp3"), p.with_suffix(".flac")) if x.is_file()), False)
            time.sleep(0.05)
            tagged.rename(tagged.with_suffix(".flac"))
            scan(str(music))
            assert [s["kind"] for s in search(str(music), "metallica")] == ["words"], "the music's new file is found"
        finally:
            FORMATS = {}
        # The add-on switched off: its files kept in the cache aren't listed, even while the folder is gone.
        assert not [k for k in _kept(_load(), [str(music)]) if k.endswith(".txt")]
        check_big(tmp)
        print("All library checks passed")
    finally:
        if _scan["thread"]:
            _scan["thread"].join()
        shutil.rmtree(tmp, ignore_errors=True)


def check_big(tmp):
    """Big folders (#171), with files that aren't audio and tags made up in place of ffprobe's: a listing stopped
    halfway carries on, a folder that's gone keeps its songs, a search never waits for a listing, Browse, and search
    on 100,000 songs: the same as going through them all, and fast."""
    import random
    import statistics
    global read_tags, SAVE_EVERY, PAGE, _index, FORMATS, _save, _load
    lots = tmp / "lots"
    lots.mkdir()
    for i in range(7):
        (lots / f"Band - Song {i}.mp3").write_bytes(b"x")
    real, saved_every, page, read = read_tags, SAVE_EVERY, PAGE, []

    class Stop(Exception):
        pass

    def fake(p, stop=None):
        read.append(p.name)
        if stop and len(read) > stop:
            raise Stop  # the helper is closed halfway through
        return {**named(p.stem, ""), "album": "", "duration": 1.0}
    try:
        SAVE_EVERY, PAGE = 2, 3
        read_tags = lambda p: fake(p, stop=5)
        try:
            scan(str(lots))
            raise AssertionError("the fake listing should have stopped")
        except Stop:
            pass
        old = json.loads(CACHE.read_text(encoding="utf-8"))
        assert len([k for k in old if k.startswith(str(lots))]) == 4, "saved every SAVE_EVERY files"
        assert all({"stamp", "tags"} <= set(v) for v in old.values()), "the cache is still what older OpenSings read"
        read.clear()
        read_tags = fake
        scan(str(lots))
        assert len(read) == 3, f"it carries on where it stopped, reading only the rest: {read}"
        assert len(search(str(lots), "band song")) == 7
        # Browse: pages by artist then title, saying when there's more.
        first, more = browse(str(lots), 0)
        assert [s["title"] for s in first] == ["Song 0", "Song 1", "Song 2"] and more
        assert [s["title"] for s in browse(str(lots), 2)[0]] == ["Song 6"] and not browse(str(lots), 2)[1]
        # A folder that's gone (a disk unplugged) keeps its songs until it's back, and is named.
        away = lots.rename(tmp / "away")
        scan(str(lots))
        assert len(search(str(lots), "band")) == 7 and missing(str(lots)) == [str(lots)]
        away.rename(lots)
        # A search never waits for a listing: the first time, what was kept comes in a moment, while the folder is
        # listed; path_of waits for that much.
        def soon(test, what):
            for _ in range(250):
                if test():
                    return
                time.sleep(0.02)
            raise AssertionError(what)
        song = search(str(lots), "song 3")[0]["id"]
        (lots / "Band - Late.mp3").write_bytes(b"x")
        let_go = threading.Event()
        read_tags = lambda p: let_go.wait(10) and fake(p)
        _index = {**_index, "folder": None}  # as when the helper starts
        took = time.perf_counter()
        assert len(search(str(lots), "band")) in (0, 7) and time.perf_counter() - took < 0.5
        assert path_of(str(lots), song) == lots / "Band - Song 3.mp3"
        soon(lambda: len(search(str(lots), "band")) == 7, "what was kept is found")
        soon(lambda: reading(str(lots)) == "Reading your music: 0 of 1 new files", "and how far the reading is")
        let_go.set()
        _scan["thread"].join()
        assert len(search(str(lots), "band")) == 8 and reading(str(lots)) == ""
        # A file added since the list was made (#183): once the list is old, the ask says it's being checked, so the
        # page asks again, and the ask after the listing that the search started finds the file.
        (lots / "New - Fresh.mp3").write_bytes(b"x")
        _index = {**_index, "listed": time.time() - FRESH}
        assert reading(str(lots)) == "Checking your music folder for new songs"
        assert search(str(lots), "fresh") == [], "a search never waits for a listing"
        assert reading(str(lots)) == "Checking your music folder for new songs" or not _scan["thread"].is_alive()
        _scan["thread"].join()
        assert reading(str(lots)) == "" and [s["title"] for s in search(str(lots), "fresh")] == ["Fresh"]
        # Other folders chosen while one is listed: listed next, and the first one's list doesn't take their place.
        other = tmp / "other"
        other.mkdir()
        (other / "Solo - One.mp3").write_bytes(b"x")
        (lots / "Band - Later.mp3").write_bytes(b"x")
        let_go = threading.Event()
        read_tags = lambda p: let_go.wait(10) and fake(p)
        _index = {**_index, "listed": 0}
        search(str(lots), "band")
        soon(lambda: reading(str(lots)).startswith("Reading your music: 0 of 1"), "the first folders are being read")
        assert search(str(other), "solo") == [] and reading(str(other)) == "Reading your music folder"
        let_go.set()
        while _scan["thread"].is_alive():
            _scan["thread"].join()
        assert [s["title"] for s in search(str(other), "solo")] == ["One"] and _index["folder"] == str(other)
        # Nothing changed: the list in place stays as it is.
        scan(str(lots))
        before = _index["songs"]
        scan(str(lots))
        assert _index["songs"] is before
        # A file that goes while it's read (its disk unplugged) isn't saved as unreadable: it's read when it's back.
        vanish = lots / "Band - Vanish.mp3"
        vanish.write_bytes(b"x")
        read_tags = lambda p: p.unlink()
        scan(str(lots))
        assert str(vanish) not in _load()
        vanish.write_bytes(b"x")
        read_tags, read[:] = fake, []
        scan(str(lots))
        assert read == ["Band - Vanish.mp3"]
        # A file deleted is gone from the saved list too, even with nothing new to read.
        vanish.unlink()
        scan(str(lots))
        assert str(vanish) not in json.loads(CACHE.read_text(encoding="utf-8"))
        # A save that fails (another program holding the file) is tried again, and else kept for the next listing.
        swap, tries = os.replace, []
        os.replace = lambda *a: tries.append(a) or (_ for _ in ()).throw(PermissionError("in use"))
        try:
            vanish.write_bytes(b"x")
            scan(str(lots))
        finally:
            os.replace = swap
        assert len(tries) == 5 and str(vanish) not in json.loads(CACHE.read_text(encoding="utf-8")) and str(vanish) in _load()
        read.clear()
        scan(str(lots))
        assert read == [] and str(vanish) in json.loads(CACHE.read_text(encoding="utf-8")) and _unsaved["cache"] is None
        # Links to folders aren't followed (one to a private folder stays private); a link to a file listed already
        # doesn't list it twice. Where links can't be made (Windows without developer mode), this is skipped.
        private = tmp / "private"
        private.mkdir()
        (private / "Secret - Song.mp3").write_bytes(b"x")
        try:
            os.symlink(private, lots / "link", target_is_directory=True)
            os.symlink(lots / "Band - Song 0.mp3", lots / "Band - Copy.mp3")
        except OSError:
            print("Links couldn't be made here: not checked")
        else:
            many = len(search(str(lots), "band"))
            scan(str(lots))
            assert search(str(lots), "secret") == [] and len(search(str(lots), "band")) == many
        # A junction back into the folder (Windows makes one without developer mode) doesn't list it for ever.
        if os.name == "nt" and not subprocess.run(["cmd", "/c", "mklink", "/J", str(lots / "loop"), str(lots)], capture_output=True).returncode:
            try:
                many = len(search(str(lots), "band"))
                scan(str(lots))
                assert len(search(str(lots), "band")) == many
            finally:
                os.rmdir(lots / "loop")  # the junction only, not what it leads to
        # An add-on's file that goes while its about() is asked (which then fails) isn't saved with its name's tags.
        FORMATS = {".kar": {"name": "kar", "about": lambda p: p.unlink() or 1 / 0}}
        try:
            read_tags = real
            (lots / "Band - Kar.kar").write_bytes(b"x")
            scan(str(lots))
            assert str(lots / "Band - Kar.kar") not in _load()
        finally:
            FORMATS, read_tags = {}, fake
        # A listing whose folders the host changed meanwhile saves (and so drops) nothing.
        saves, keep_save = [], _save
        _save = lambda cache: saves.append(len(cache))

        def switching(p):
            global _index
            _index = {**_index, "folder": "elsewhere"}
            return fake(p)
        try:
            read_tags = switching
            (lots / "Band - Switch.mp3").write_bytes(b"x")
            scan(str(lots))
            assert saves == []
        finally:
            _save, read_tags = keep_save, fake
            (lots / "Band - Switch.mp3").unlink()
        # A listing that fails isn't tried again at every ask, and doesn't make pages ask again.
        keep_load = _load
        _load = lambda: 1 / 0
        logging.disable(logging.CRITICAL)  # its log line, expected
        try:
            _index = {**_index, "folder": None}
            search(str(lots), "band")
            while _scan["thread"].is_alive():
                _scan["thread"].join()
            failed = _scan["thread"]
            assert _scan["failed"]["count"] == 1 and reading(str(lots)) == ""
            search(str(lots), "band")
            assert _scan["thread"] is failed, "not again for 30 s"
        finally:
            _load, _scan["failed"] = keep_load, None
            logging.disable(logging.NOTSET)
    finally:
        read_tags, SAVE_EVERY, PAGE = real, saved_every, page

    # 100,000 songs, made up: built straight from a cache, as a listing does.
    rnd = random.Random(1)
    vocab = ["".join(rnd.choice("abcdefghijklmnopqrstuvwxyzéü") for _ in range(rnd.randint(3, 9))) for _ in range(20_000)]
    vocab += ["love", "summer", "night", "heart", "baby", "dance", "the"] * 300
    cache, files = {}, {}
    for i in range(100_000):
        p = str(tmp / "big" / f"{i % 300}" / f"{i}.mp3")
        tags = {"title": " ".join(rnd.choices(vocab, k=rnd.randint(1, 5))).title(), "artist": " ".join(rnd.choices(vocab, k=rnd.randint(1, 3))),
                "album": " ".join(rnd.choices(vocab, k=rnd.randint(0, 3))), "duration": 200.0}
        cache[p], files[p] = {"stamp": "1:1", "tags": tags}, "audio"
    took = time.perf_counter()
    ix = _build(cache, files)
    built = time.perf_counter() - took
    del cache
    kept, seen, todo = 0, set(), [ix]  # the memory it keeps: every object in it, once (tracing would take far longer)
    while todo:
        o = todo.pop()
        if id(o) not in seen:
            seen.add(id(o))
            kept += sys.getsizeof(o)
            todo += [*o.keys(), *o.values()] if isinstance(o, dict) else o if isinstance(o, (list, tuple, set)) else []
    del seen, todo
    big = str(tmp / "big")
    _index = {**ix, "folder": big, "listed": time.time() + 3600, "missing": [], "partial": False}
    list_all = ix["songs"]

    def every(query, limit=20):  # the search as it was before the index: through every song
        words = norm(query).split()
        hits = [s for s in list_all if all(w in s["words"].split() or any(x.startswith(w) for x in s["words"].split()) for w in words)]
        hits.sort(key=lambda s: (not all(w in norm(s["title"]) for w in words), norm(s["artist"]), norm(s["title"])))
        return [_out(s) for s in hits[:limit]]
    times = {}
    for q in ["lo", "love sum", "summer night", "the", "baby the love", "zzzzqq", vocab[5], vocab[7][:2] + " " + vocab[9][:3], "Été", "dance heart night"]:
        assert search(big, q) == every(q), q
        times[q] = statistics.median(_timed(lambda: search(big, q)) for _ in range(3))
    print(f"100,000 songs: listed and indexed in {built:.1f} s, about {kept / 2**20:.0f} MB kept (songs and index); "
          f"search {min(times.values()):.2f}-{max(times.values()):.2f} ms (slowest: {max(times, key=times.get)!r})")
    assert max(times.values()) < 20, times
    _index = {**_index, "folder": None}


def _timed(run):
    took = time.perf_counter()
    run()
    return (time.perf_counter() - took) * 1000


if __name__ == "__main__" and "--check" in sys.argv:
    sys.stdout.reconfigure(encoding="utf-8")
    check()
