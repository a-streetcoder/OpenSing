"""The music folder: finds songs by the audio files' own tags (title, artist, album), wherever they are in the folder.

An audio file with a .cdg file of the same name next to it is a karaoke song already (MP3+G): it has "kind": "cdg".
So is a .zip that holds such a pair, which is how they are usually sold. A video file is a karaoke video, with the
words in its picture: "kind": "video".

Each file's tags are read once with ffprobe and kept in a cache file, so later searches are instant. Only new or
changed files are read again. A file with no tags falls back to its name ("Artist - Title" or "01 - Title").
Check:  python library.py --check
"""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from make import WORK, norm

AUDIO = (".mp3", ".m4a", ".flac", ".wav", ".ogg", ".opus", ".aac", ".wma", ".aiff", ".alac")  # the first is preferred
VIDEO = {".mp4", ".m4v", ".mov", ".mkv", ".avi", ".webm"}
CACHE = WORK / "library.json"
FRESH = 30  # seconds before the folder is listed again
FORMATS = {}  # the helper sets this: kinds of file that add-ons can read, by extension (addons.py formats)
_lock = threading.Lock()
_index = {"folder": None, "listed": 0, "songs": [], "hidden": [], "missing": []}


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


def songs(folder):
    """Every song in the music folders, with its tags. Lists them at most every FRESH seconds."""
    dirs = split_folders(folder)
    key = "\n".join(dirs)
    with _lock:
        if _index["folder"] == key and time.time() - _index["listed"] < FRESH:
            return _index["songs"]
        try:
            cache = json.loads(CACHE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
        gone, seen, files, stamp, near = [], set(), [], {}, {}
        for d in dirs:
            mine = {}  # this folder's files, kept only if all of it can be listed
            try:
                if not Path(d).is_dir():
                    raise FileNotFoundError(d)
                for p in Path(d).rglob("*"):
                    # The same file once, when one folder is inside another. Names differ only in case on Windows.
                    if p.suffix.lower() in {*AUDIO, *VIDEO, ".zip", *FORMATS} and p.is_file():
                        real = os.path.normcase(p.resolve())
                        if real not in seen and real not in mine:
                            st = p.stat()
                            # The folder's time, which a file added, removed or renamed in it changes: an add-on's
                            # file it left out (words without their music, say) is asked about again then.
                            mine[real] = (p, f"{st.st_mtime_ns}:{st.st_size}", p.parent.stat().st_mtime_ns if p.suffix.lower() in FORMATS else None)
            except OSError:  # unplugged (even halfway through), moved, or from another computer: the others still count
                gone.append(d)
                continue
            seen.update(mine)
            files += [p for p, _, _ in mine.values()]
            stamp.update({str(p): st for p, st, _ in mine.values()})
            near.update({str(p): at for p, _, at in mine.values() if at})
        if len(gone) == len(dirs):  # none can be found: not the same as no songs
            raise FileNotFoundError(f"No such folder: {key}")
        def stale(p):
            """Read again: the file changed; or an add-on's file was listed by an older OpenSing; or it was left out,
            or goes with music, and a file beside it was added, removed or renamed since."""
            was = cache.get(str(p), {})
            if was.get("stamp") != stamp[str(p)]:
                return True
            if str(p) not in near:
                return False
            tags = was["tags"]
            return (tags is not None and "own" not in tags) or (
                (tags is None or "music" in tags) and was.get("near") != near[str(p)])
        new = [p for p in files if stale(p)]
        with ThreadPoolExecutor(8) as pool:
            for p, tags in zip(new, pool.map(read_tags, new)):
                cache[str(p)] = {"stamp": stamp[str(p)], "tags": tags, **({"near": near[str(p)]} if str(p) in near else {})}
        found = []
        for p in sorted(files):
            tags = cache[str(p)]["tags"]
            if tags:
                found.append({"id": song_id(p), "path": str(p), **tags, "kind": FORMATS[p.suffix.lower()]["name"] if p.suffix.lower() in FORMATS else "video" if p.suffix.lower() in VIDEO else "cdg" if pair(p) else "audio",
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
        if new:
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            # A folder that's gone keeps its tags for when it's back.
            keep = {k: v for k, v in cache.items() if k in stamp or any(Path(k).is_relative_to(g) for g in gone)}
            CACHE.write_text(json.dumps(keep, ensure_ascii=False), encoding="utf-8")
        _index.update(folder=key, listed=time.time(), songs=found, hidden=hidden, missing=gone)
        return found


def search(folder, query, limit=20):
    """Songs whose title, artist or album has every word of the query. Title matches first."""
    words = norm(query).split()
    if not words or not folder:
        return []
    hits = [s for s in songs(folder) if all(w in s["words"].split() or any(x.startswith(w) for x in s["words"].split()) for w in words)]
    hits.sort(key=lambda s: (not all(w in norm(s["title"]) for w in words), norm(s["artist"]), norm(s["title"])))
    return [{k: s[k] for k in ("id", "title", "artist", "duration", "kind")} for s in hits[:limit]]


def path_of(folder, song):
    """The file for a song ID from search, or None."""
    if not folder:
        return None
    listed = songs(folder)
    return next((Path(s["path"]) for s in (*listed, *_index["hidden"]) if s["id"] == song), None)


def check():
    import shutil
    import tempfile
    from make import ffmpeg
    global CACHE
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
        # Found by its tags, not by its folder or file name.
        assert [s["title"] for s in search(str(music), "metallica")] == ["Enter Sandman"]
        assert search(str(music), "sandm")[0]["artist"] == "Metallica", "a word can be typed in part"
        assert search(str(music), "some folder") == [] and search(str(music), "track1") == [], "names don't count when there are tags"
        # No tags: the file's name, without the track number.
        assert search(str(music), "zombie")[0]["title"] == "Zombie"
        # A .cdg next to it makes it a karaoke song.
        assert search(str(music), "waterloo")[0]["kind"] == "cdg" and search(str(music), "zombie")[0]["kind"] == "audio"
        # A zipped pair too, named from the zip when the audio has no tags. Any other zip is left out.
        queen = search(str(music), "bohemian")[0]
        assert (queen["artist"], queen["title"], queen["kind"]) == ("Queen", "Bohemian Rhapsody", "cdg") and search(str(music), "photos") == []
        unpacked = pair(path_of(str(music), queen["id"]), tmp)
        assert [p.name for p in unpacked] == ["disc.mp3", "disc.cdg"] and unpacked[1].read_bytes() == bytes(24)
        assert named("Blink182 - Dammit", "") == {"title": "Dammit", "artist": "Blink182"}, "a band with a number is not a disc number"
        hit = search(str(music), "enter sandman")[0]
        assert len(hit["id"]) == 11 and path_of(str(music), hit["id"]) == tagged
        assert json.loads(CACHE.read_text(encoding="utf-8")), "tags are cached"
        try:
            search(str(tmp / "gone"), "zombie")
            raise AssertionError("a missing folder must not look like an empty one")
        except FileNotFoundError:
            pass
        # Several folders, one per line. One that's gone (an unplugged drive) leaves the others' songs, and is named.
        both = f"{tmp / 'gone'}\n{music}"
        assert search(both, "zombie")[0]["title"] == "Zombie" and missing(both) == [str(tmp / "gone")]
        # A folder inside another one doesn't list its songs twice.
        assert len(search(f"{music}\n{music / 'Some Folder'}", "metallica")) == 1
        # Folders are split as the party splits them: only at a newline, at most 20, none cut short.
        assert split_folders("a\u2028b\r\nc\n" + "x" * 401 + "".join(f"\n{i}" for i in range(30))) == ["a\u2028b", "c"] + [str(i) for i in range(18)]
        # An add-on's kind of file that says it isn't a song is left out, until a file beside it changes that.
        global FORMATS
        asked = []
        FORMATS = {".txt": {"name": "words", "about": lambda p: asked.append(p.name) or ({} if p.with_suffix(".mp3").is_file() else False)}}
        try:
            (music / "Abba - Waterloo.txt").write_text("words")  # beside its music, in the same folder as notes.txt
            assert [s["title"] for s in search(str(music), "notes")] == [] and "words" in [s["kind"] for s in search(str(music), "waterloo")]
            ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", 1, music / "notes.mp3")
            asked.clear()
            _index["listed"] = 0
            assert [s["kind"] for s in search(str(music), "notes")] == ["audio", "words"]
            assert asked == ["notes.txt"], "only the file it left out is asked again, not one it listed"
            # One that names its music stands for it: one song, with the music's tags, the music still found by its ID.
            FORMATS[".txt"]["about"] = lambda p: {"music": str(p.with_suffix(".mp3"))} if p.with_suffix(".mp3").is_file() else False
            (music / "Some Folder" / "track1.txt").write_text("words")
            _index["listed"] = 0
            one = search(str(music), "metallica")
            assert [(s["kind"], s["title"], s["duration"]) for s in one] == [("words", "Enter Sandman", 2.0)], one
            assert path_of(str(music), hit["id"]) == tagged, "a queued song's music can still be opened"
            # Listed by an older OpenSing, which kept no "own": asked again.
            old = json.loads(CACHE.read_text(encoding="utf-8"))
            old[str(music / "Some Folder" / "track1.txt")]["tags"] = {**named("track1", ""), "album": "", "duration": 0}
            CACHE.write_text(json.dumps(old), encoding="utf-8")
            _index["listed"] = 0
            assert [s["kind"] for s in search(str(music), "metallica")] == ["words"], "an older cache is read again"
            # Its music swapped for another kind: asked again, still one song.
            FORMATS[".txt"]["about"] = lambda p: next(({"music": str(x)} for x in (p.with_suffix(".mp3"), p.with_suffix(".flac")) if x.is_file()), False)
            time.sleep(0.05)
            tagged.rename(tagged.with_suffix(".flac"))
            _index["listed"] = 0
            assert [s["kind"] for s in search(str(music), "metallica")] == ["words"], "the music's new file is found"
        finally:
            FORMATS = {}
        print("All library checks passed")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__" and "--check" in sys.argv:
    sys.stdout.reconfigure(encoding="utf-8")
    check()
