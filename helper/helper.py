"""Connects this PC to the party: makes one song at a time, finds songs in the music folder, and runs the add-ons
(addons.py), which may bring other places to find, make and keep songs."""
import asyncio
import contextlib
import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
import websockets

import addons
import library
import make
from make import Said, in_english, wire

# Songs come from the host's own files. An add-on (addons.py) may bring another place to search.
NO_SEARCH = Said("search.nowhere")

GETTING_READY = Said("card.gettingReady")


def graphics_card():
    try:
        import torch
    except ImportError:  # still on its way (#168): wait_ready asks again once it's here
        return GETTING_READY
    if torch.cuda.is_available():
        if not torch.version.hip and not make.has_kernels(torch.cuda.get_device_capability(), torch.cuda.get_arch_list()):
            # The card is there, but this PyTorch can't run it (a GTX 900 series card, #89): make.gpu uses the processor
            return Said("card.unusable", name=torch.cuda.get_device_name(0))
        return torch.cuda.get_device_name(0)
    if torch.backends.mps.is_available():  # a Mac with Apple silicon: its chip's own GPU
        chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
        return f"{chip or 'Apple'} GPU"
    return Said("card.none")

SERVER = os.environ.get("OPENSING_URL", "http://127.0.0.1:8787").rstrip("/")
PARTS = ("backing.m4a", "lead.m4a", "lyrics.json")
OPTIONAL = ("bvox.m4a", "lead1.m4a", "lead2.m4a")  # backing vocals and split duet tracks
WORDS_BYTES = 2000 * (500 * 4 + 1)  # the most a song's saved words.txt can be: 2,000 lines of 500 characters (src/index.js)
IN_ORDER = ThreadPoolExecutor(1)  # add-ons' handlers for events whose order matters, one at a time


def host_key():
    if "--check" in sys.argv:  # the check talks to nothing
        return "check"
    key = os.environ.get("HOST_KEY")
    if not key:
        for line in (make.DATA.parent / ".dev.vars").read_text(encoding="utf-8").splitlines():
            if line.startswith("HOST_KEY="):
                key = line.split("=", 1)[1].strip()
    if not key:
        raise SystemExit("HOST_KEY is missing from .dev.vars")
    return key


KEY = host_key()
AUTH = {"Authorization": f"Bearer {KEY}"}


def put(song, name, path):
    with open(path, "rb") as f:
        r = requests.put(f"{SERVER}/api/files/{song}/{name}", data=f, timeout=120, headers=AUTH)
    r.raise_for_status()


def get(song, name, path, most=None, fx=None):
    """Saves one of a song's files at path. most: the most bytes it may have. fx: a song effect's key, for its render's."""
    with requests.get(f"{SERVER}/api/fx/{song}/{fx}/{name}" if fx else f"{SERVER}/api/files/{song}/{name}", stream=True, timeout=120, headers=AUTH) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            for block in r.iter_content(1 << 20):
                if most is not None and f.tell() + len(block) > most:
                    raise make.SongError(Said("song.savedTooBig", file=name))
                f.write(block)
    return path


def missing(e):
    """Whether a file couldn't be fetched because it isn't there, not because something failed."""
    return e.response is not None and e.response.status_code == 404


_saved = {"at": 0.0, "ids": set()}


def saved_songs():
    """The ids of the songs on this computer, asked for at most every 20 seconds."""
    if time.time() - _saved["at"] > 20:
        r = requests.get(f"{SERVER}/api/songs", headers=AUTH, timeout=30)
        r.raise_for_status()
        _saved.update(at=time.time(), ids={s["id"] for s in r.json()})
    return _saved["ids"]


def folder_page(folder, page):
    """A page of the music folder for Browse, as a store's page is sent (addons.browse): (songs, more, error)."""
    try:
        items, more = library.browse(folder, page)
    except OSError:
        return [], False, Said("files.noFolder")
    # Each song's names are cut to its share of what a message may carry, so a whole page always fits and none is
    # skipped (as the json.dumps the helper sends: other scripts count six times).
    for x in items:
        x["title"], x["artist"] = x["title"][:150], x["artist"][:100]
        while len(json.dumps(x)) > addons.BROWSE_ROOM // library.PAGE - 2 and (x["title"] or x["artist"]):
            longer = "title" if len(x["title"]) >= len(x["artist"]) else "artist"
            x[longer] = x[longer][:-1]
    return items, more, ""


_ready = False


def wait_ready(progress):
    """A song asked for while OpenSing is still getting what makes songs (#168) waits here, saying how far that is,
    and is made as soon as it's all here."""
    global _ready, GPU
    if _ready:
        return
    import firstrun
    shown = None
    # ponytail: it waits holding the card, so a song from a store or a disc asked for after it waits too; let those
    # go first if hosts meet it.
    while firstrun.missing_packages() or firstrun.missing_files():
        try:
            said = json.loads(firstrun.STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            said = {}
        text = Said("making.waitsMin", minutes=max(1, round(said["left"] / 60))) if said.get("left") else Said("making.waits")
        if text != shown:
            progress(text)
            shown = text
        time.sleep(10)
    _ready = True
    if globals().get("GPU") == GETTING_READY:
        GPU = graphics_card()


def run_job(job, progress):
    """Runs in a thread. Returns the message to send when it finishes."""
    song = job["id"]
    folder = given = make.WORK / song
    kind = words = None  # words: from a kind of file an add-on reads, when it hands over music and words
    here = False  # only this computer can make it, so no maker is to blame or to try it on
    try:
        if not make.VIDEO_ID.fullmatch(song):
            raise make.SongError(Said("song.badId"))
        shutil.rmtree(folder, ignore_errors=True)  # leftovers from an earlier try
        folder.mkdir(parents=True)
        again = bool(job.get("remake"))  # the host asked for a saved song to be made again, from its original recording
        upload = bool(job.get("upload"))  # or from audio they uploaded, which comes before any other
        local = None if again or upload else library.path_of(job.get("folder"), song)
        ready = None if again or upload else addons.fetch(song, folder, progress)  # an add-on may keep it made already
        if job.get("keep") and not ready:  # asked for by an add-on, from its store: it is never made here instead
            raise make.SongError(Said("song.noStore"))
        if ready and addons.faults_in_song(ready, folder):  # checked as a file type's is: nothing else stands before the party
            logging.warning("A store's copy of %s: %s", song, "; ".join(addons.faults_in_song(ready, folder)))
            raise make.SongError(Said("song.badCopy"))
        kind = local and library.FORMATS.get(local.suffix.lower())
        here = bool(kind)
        if not ready and kind:  # a kind of file an add-on reads: it hands over a finished song, or music and words
            given = folder / "read"  # its own folder, so nothing it writes is in the way of making the song
            given.mkdir()
            ready = kind["read"](local, given, progress)
            if isinstance(ready, dict) and "words" in ready:
                words, faults = addons.words_from(ready)
                if faults:
                    logging.warning("%s files: %s (audio %r)", kind["name"], "; ".join(faults), ready.get("audio"))
                    raise make.SongError(Said("song.typeAudio", type=kind['name']) if faults[0] == addons.AUDIO_FAULT
                                         else Said("song.typeWords", type=kind["name"], why=str(faults[0])))
                original, ready = Path(ready["audio"]), None
                # Kept with the song before it is made, so audio the host uploads after a failed first make has them too.
                # Saved words used again (Make again, an upload) stay as they are.
                (folder / "words.txt").write_bytes("\n".join(words).encode())
                put(song, "words.txt", folder / "words.txt")
            elif addons.faults_in_song(ready, given):
                logging.warning("%s files: %s", kind["name"], "; ".join(addons.faults_in_song(ready, given)))
                raise make.SongError(Said("song.typeRead", type=kind['name']))
            else:  # made here and now, with no model of ours: else it counts as made the old way (src/index.js)
                ready["stats"] = {"models": [], **(ready.get("stats") or {}), "maker": make.MAKER}
        if ready:
            # Only what a song is, and when a shared store's copy was made: an id, a type or timingOnly (only a timing recheck
            # says so: a store's copy is new audio) stay out.
            ready = {k: ready[k] for k in ("title", "artist", "duration", "lyrics", "stats", "files", "made_at") if k in ready}
            for name in ready.pop("files"):
                put(song, name, given / name)
            # A song replaced by a store's copy has no words of its own to make it again with.
            requests.delete(f"{SERVER}/api/files/{song}/words.txt", timeout=60, headers=AUTH).raise_for_status()
            return {"type": "done", "id": song, **ready}
        progress(Said("making.audio"))
        if again or upload:
            here, info = True, None  # until its saved files are in: a failure fetching them is this computer's, not a maker's
            try:
                name = "original" if again else "upload"
                original = get(song, name, folder / f"{name}.bin")
            except requests.HTTPError as e:
                if not (again and missing(e)):
                    raise make.SongError(Said("song.savedFetch")) from None
                original = addons.original(song, folder)  # it came from an add-on's store without it: the store may still have it
                if not original:
                    raise make.SongError(Said("song.noOriginal")) from None
            try:
                saved = get(song, "words.txt", folder / "words.txt", most=WORDS_BYTES)  # the words it came with, if it did
            except requests.HTTPError as e:
                if not missing(e):
                    raise make.SongError(Said("song.savedFetch")) from None
                saved = None
            here = bool(saved)
            if saved:  # the same song's words, used again with this audio, checked as when they came
                try:
                    lines = saved.read_bytes().decode("utf-8").splitlines()
                except UnicodeDecodeError:
                    lines = None
                words, faults = addons.words_from({"audio": original, "words": lines}) if lines else ([], ["it is empty"])
                if faults:
                    raise make.SongError(Said("song.savedWords", why=str(faults[0])))
        elif words:
            info = None
        elif local:  # a song from the music folder: made from the file itself, which is only read
            if not local.exists():  # still listed while its music folder is gone (library.py)
                raise make.SongError(Said("song.noFile"))
            original, info = local, None
        elif addons.sources():
            original, info = addons.sources()[0]["get"](song, folder)
        else:
            raise make.SongError(NO_SEARCH)
        names = {"title": job.get("title", ""), "artist": job.get("artist", "")}
        disc = library.pair(local, folder) if local and not words else None
        if local and local.suffix.lower() in library.VIDEO and not words:
            done = karaoke_video(folder, progress, original, **names)
            put(song, "video.mp4", folder / "video.mp4")
        elif disc:
            done = karaoke_disc(folder, progress, *disc, **names)
            put(song, "graphics.cdg", disc[1])
        elif job.get("where") in addons.makers() and not words:  # somewhere an add-on makes songs; it can't be given words
            maker = addons.makers()[job["where"]]
            done = {"original": str(original), **maker["make"](folder, progress, original, info, **names)}
            if not all((folder / name).is_file() for name in PARTS):
                raise make.SongError(Said("song.makerPart", maker=maker['label']))
            done["stats"] = {**(done.get("stats") or {}), "maker": make.MAKER}
        else:
            if words and job.get("where") in addons.makers():
                progress(Said("making.here"))
            wait_ready(progress)
            done = make.make(folder, progress, original, info, **names, duet=job.get("duet"), words=words, steps=addons.making_steps(),
                             mode=job.get("mode", "standard"), exact=bool(job.get("remake") and job.get("mode")))  # how it's separated; chosen in Settings (#94), or for a Make again
            done["stats"] = {**(done.get("stats") or {}), "maker": make.MAKER}  # which generation of making made it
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
        if not words:  # made without words handed over: any saved (from a failed try of a file type) aren't its own now
            requests.delete(f"{SERVER}/api/files/{song}/words.txt", timeout=60, headers=AUTH).raise_for_status()
        done.pop("timingOnly", None)  # only a timing recheck says so: a maker's song is new audio
        return {"type": "done", "id": song, **done}
    except make.SongError as e:
        # A file an add-on reads, or a song that came with its words, is only made here: no maker to try it on.
        return {"type": "failed", "id": song, "error": wire(e), **({"here": True} if here else {})}
    except Exception as e:  # one bad song must not stop the helper
        logging.exception("Making %s failed", song)
        maker = None if here else addons.makers().get(job.get("where"))
        text = Said("song.makerFailed", maker=maker['label']) if maker \
            else Said("song.noMemory") if "out of memory" in str(e).lower() \
            else Said("song.failed")
        make.free_gpu()
        return {"type": "failed", "id": song, "error": wire(text), **({"here": True} if here else {})}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


TRACKS = ("backing", "lead", "bvox", "lead1", "lead2")  # a song's tracks, the first two in every song


def render_effect(m):
    """Runs in a thread. An add-on's effect on one song in the queue (opensing.song_effect), as the party asked: the
    song's tracks fetched and decoded to WAV, changed by the add-on and checked as the tracks step's are
    (make.edit_tracks), encoded as making does, and put beside the song under m["key"] (its add-on, version and
    choice), "done" last. One made before is used again. Returns the answer for the party: ok, or why not."""
    song, addon, choice = str(m.get("song")), str(m.get("addon")), str(m.get("choice"))
    answer = {"type": "fxDone", "qid": m.get("qid"), "addon": addon, "choice": choice, "key": m.get("key")}
    folder = make.WORK / "effects" / str(m["qid"] if isinstance(m.get("qid"), int) else 0)  # apart from songs' folders
    try:
        render = addons.song_effect(addon)
        if not render:
            raise make.SongError(Said("effect.off"))
        if not make.VIDEO_ID.fullmatch(song) or not isinstance(m.get("key"), str):
            raise make.SongError(Said("song.badId"))
        at = f"{SERVER}/api/fx/{song}/{m['key']}"
        r = requests.get(f"{at}/done", headers=AUTH, timeout=30)
        if r.ok:
            return {**answer, "ok": True}
        if r.status_code != 404:
            r.raise_for_status()
        shutil.rmtree(folder, ignore_errors=True)
        (folder / "copies").mkdir(parents=True)
        tracks = {}
        for name in TRACKS:
            try:
                get(song, f"{name}.m4a", folder / f"{name}.m4a")
            except requests.HTTPError as e:
                if name in TRACKS[:2] or not missing(e):
                    raise make.SongError(Said("song.noTracks")) from None
                continue
            tracks[name] = folder / f"{name}.wav"
            make.ffmpeg("-i", folder / f"{name}.m4a", "-c:a", "pcm_f32le", tracks[name])
        details = {"id": song, "title": str(m.get("title") or ""), "artist": str(m.get("artist") or "")}
        edited, _ = make.edit_tracks(lambda t, s, progress: render(t, choice, s, progress), tracks, details, lambda step: None, folder / "copies")
        for name, path in edited.items():
            make.encode(path, folder / f"{name}-fx.m4a")
        for name in edited:
            with open(folder / f"{name}-fx.m4a", "rb") as f:
                requests.put(f"{at}/{name}.m4a", data=f, timeout=120, headers=AUTH).raise_for_status()
        requests.put(f"{at}/done", data=b"done", timeout=30, headers=AUTH).raise_for_status()
        return {**answer, "ok": True}
    except make.SongError as e:  # the add-on's own words, or why its tracks were refused
        return {**answer, "ok": False, "error": wire(e)}
    except Exception as e:
        logging.warning("%s's effect on %s failed: %s", addon, song, e)
        return {**answer, "ok": False, "error": wire(Said("effect.failed"))}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


VOICE_TOKEN = os.urandom(16).hex()  # given to the voice mix as it starts: its /helper route takes only this
VOICE_URL = f"http://127.0.0.1:{int(os.environ.get('OPENSING_VOICE_PORT', 8791))}/helper"
VOICE_LANE = ThreadPoolExecutor(1)  # what the voice mix is told, one message at a time, in order: a clock can't overtake a newer one
SHOWN_FOR = 30  # seconds a listener's words stay on the TV after a song


def song_parts():
    """Whether an add-on listens to the singers, has an effect that follows the song, or an output for the party's sound:
    then the voice mix is told the song."""
    return bool(addons.listeners() or addons.outputs()) or any(e["song"] for e in addons.effects() + addons.effects(mix=True))


def voice_clock(m):
    """The party's clock message (moved onto this computer's clock: Helper.here) as the voice mix takes it: seconds, the
    TV's track sliders, where in the song the host ended it early (outputs fade out with the TV), and the queue entry it is
    for (the voice mix keeps another song's tracks silent)."""
    return {"playing": m.get("playing") is True, "pos": float(m.get("pos") or 0), "at": float(m.get("at") or 0) / 1000,
            "vol": m.get("vol") if isinstance(m.get("vol"), dict) else {}, "qid": m.get("qid"),
            "fade": float(m["fade"]) if isinstance(m.get("fade"), (int, float)) else None}


def tell_voice(message):
    """Sends the voice mix the song the TV plays, its clock, or nothing (to ask), and returns its answer: what its
    listeners said since the last time, and whether any is switched on."""
    r = requests.post(VOICE_URL, json=message, headers={"X-OpenSing-Token": VOICE_TOKEN}, timeout=5)
    r.raise_for_status()
    return r.json()


def guide_for(entry, fx, rate=None):
    """Runs in a thread. The song the TV plays, as the voice mix's listeners and effects need it: its words, and its guide
    vocal (lead, and a duet's lead1 and lead2 where it has them) decoded once to mono float32 at 44.1 kHz in
    WORK/now/<id>, the folder of the song before removed. fx: a ready song effect's key, whose tracks the TV plays, so
    the guide is the one the room hears. rate: the sound card's, when an output or a listener wants the party's sound:
    then every track the song has is decoded too, int16 stereo at that rate, so the voice mix plays them as they are
    (about 105 MB for five tracks of four minutes at 48 kHz). Returns the message for the voice mix."""
    song = str(entry.get("song"))
    if not make.VIDEO_ID.fullmatch(song):
        raise make.SongError(Said("song.badId"))
    root = make.WORK / "now"
    shutil.rmtree(root, ignore_errors=True)
    folder = root / song
    folder.mkdir(parents=True)
    words = json.loads(get(song, "lyrics.json", folder / "lyrics.json").read_text(encoding="utf-8"))
    guides, tracks = {}, {}
    for name in TRACKS if rate else ("lead", "lead1", "lead2"):
        try:
            get(song, f"{name}.m4a", folder / f"{name}.m4a", fx=fx)
        except requests.HTTPError as e:
            if name in TRACKS[:2] or not missing(e):
                raise
            continue
        if name in ("lead", "lead1", "lead2"):
            make.ffmpeg("-i", folder / f"{name}.m4a", "-ac", 1, "-ar", 44100, "-f", "f32le", folder / f"{name}.f32")
            guides[name] = str(folder / f"{name}.f32")
        if rate:
            make.ffmpeg("-i", folder / f"{name}.m4a", "-ac", 2, "-ar", int(rate), "-f", "s16le", folder / f"{name}.s16")
            tracks[name] = str(folder / f"{name}.s16")
        (folder / f"{name}.m4a").unlink()
    # The names singing it, as the host or the guest wrote them: "Ann & Ben" is two.
    singers = [s for s in re.split(r"\s*(?:&|,|\+)\s*", str(entry.get("singer") or "")) if s]
    return {"song": {"id": song, "title": str(entry.get("title") or ""), "artist": str(entry.get("artist") or ""), "singers": singers,
                     "lines": words.get("lines") or []}, "guides": guides, **({"tracks": tracks, "tracks_rate": float(rate)} if rate else {})}


def karaoke_video(folder, progress, original, title, artist):
    """A karaoke video the host already has: the words are in its picture. Its sound is saved as the backing track
    and its picture, without sound, for the TV to show in time with it."""
    progress(Said("making.saving"))
    tags = library.read_tags(original)
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(original)],
                           capture_output=True, text=True, encoding="utf-8").stdout.strip()
    if not tags or not tags["duration"] or not probe:
        raise make.SongError(Said("song.videoRead"))
    # ponytail: only H.264 is taken, as it is. Convert other kinds here if hosts turn up with them (the Windows
    # FFmpeg we ship can't write H.264, so it would mean VP9, which is slow).
    if probe != "h264":
        raise make.SongError(Said("song.videoKind", kind=probe.upper()))
    make.ffmpeg("-i", original, "-an", "-c:v", "copy", "-movflags", "+faststart", folder / "video.mp4")
    make.ffmpeg("-i", original, "-vn", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", folder / "backing.m4a")
    make.ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", tags["duration"], "-c:a", "aac", "-b:a", "32k", folder / "lead.m4a")  # see karaoke_disc
    (folder / "lyrics.json").write_text(json.dumps({"lines": [], "video": True}), encoding="utf-8")
    return {"title": title or tags["title"], "artist": artist or tags["artist"], "duration": tags["duration"], "lyrics": "video",
            "original": str(folder / "backing.m4a"), "stats": {"kind": "video", "seconds": {}}}


def karaoke_disc(folder, progress, original, disc, title, artist):
    """A karaoke song the host already has (MP3+G): music without the singer, and a .cdg file of lyric pictures.
    Nothing is separated or timed. The music is saved as the backing track, and the TV draws the pictures."""
    progress(Said("making.saving"))
    tags = library.read_tags(original)
    if tags and original.stem == "disc":  # unpacked from a zip: the zip had the names
        tags.update(title="", artist="")
    if not tags or not tags["duration"]:
        raise make.SongError(Said("song.audioRead"))
    make.ffmpeg("-i", original, "-vn", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", folder / "backing.m4a")
    # ponytail: the player wants a lead track for every song, so this one gets a silent one. Make the lead optional
    # in player.js if more kinds of song arrive without a singer.
    make.ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", tags["duration"], "-c:a", "aac", "-b:a", "32k", folder / "lead.m4a")
    (folder / "lyrics.json").write_text(json.dumps({"lines": [], "graphics": True}), encoding="utf-8")
    return {"title": title or tags["title"], "artist": artist or tags["artist"], "duration": tags["duration"], "lyrics": "cdg",
            "original": str(original), "stats": {"kind": "cdg", "seconds": {}}}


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
                    "lyrics": better[1], "stats": {**better[2], "rechecked": True}, "timingOnly": True}  # its audio stays: effects on it too
    except Exception as e:  # it's tried again the next time the helper starts
        logging.warning("Couldn't recheck %s: %s", song["id"], e)
        make.free_gpu()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class Helper:
    def __init__(self, seen=None):
        self.seen = seen  # the add-ons' files (addons.signature) as they were when they were loaded
        self.card = asyncio.Lock()  # one song at a time on the graphics card. Whoever asks first goes first
        self.rechecking = False
        self.ws = None
        self.busy = None
        self.step = None
        self.unsent = None  # a result that finished while we were offline
        self.held = {}  # add-ons' words and switches that came while offline: the latest of each, sent on connect
        self.hello = asyncio.Lock()  # held while add-ons are loaded again, and while a hello says what they are
        self.running = self.saving = 0  # what uses add-ons for long now, and saves waiting for it (one)
        self.answering = 0  # add-on runs whose answer isn't sent yet: an add-on's refresh waits for them (rerun)
        self.rerun = False
        self.refreshed = 0
        self.tasks = set()
        self.song = self.clock = self.guided = None  # the song the TV plays, its latest clock, and the qid the voice mix has
        self.tracked = None  # (qid, rate) of the tracks the voice mix has, for the party's sound
        self.retry = {"qid": None, "at": 0.0, "wait": 2.0}  # when to try a song's guide again after it failed, waiting longer each time
        self.gaps = deque(maxlen=20)  # this computer's time less the party's, as each clock message arrived (here)

    def here(self, m):
        """A clock message moved onto this computer's clock. The party may run on another computer (a Worker of the
        owner's own), whose clock is set differently: the smallest gap between when it sent one (sent) and when it got
        here, over the last 20, is taken as the difference, as the network only ever adds to it. One from a party that
        doesn't say when it sent it is taken as it is."""
        if not isinstance(m.get("sent"), (int, float)):
            return m
        self.gaps.append(time.time() * 1000 - m["sent"])
        gap = min(self.gaps)  # ponytail: a party's clock set again shows after 20 messages (40 s); start afresh if that matters
        return {**m, "at": float(m.get("at") or 0) + gap}

    async def voice(self, message):
        """Tells the voice mix something, in turn (VOICE_LANE). Returns its answer, or None if it can't be reached."""
        try:
            return await asyncio.get_running_loop().run_in_executor(VOICE_LANE, tell_voice, message)
        except (requests.RequestException, ValueError) as e:
            logging.info("Couldn't reach the voice mix: %s", e)
            return None

    def follow(self, name, data):
        """The party's events as they bear on the voice mix's song: what to tell it, or None. A song that starts is got
        ready by listening; the same song again, as after a reconnect, isn't handed over again (that would end its
        listeners half-way). A new party, even in the middle of a song, leaves nothing of it: no song, no clock, and
        the listeners stop without a word."""
        if name == "song_started":
            self.song = data
        elif name == "song_ended":
            self.song = self.guided = self.tracked = None
            return {"song": None}
        elif name == "party_started":
            self.song = self.clock = self.guided = self.tracked = None
            return {"reset": True}
        return None

    async def listening(self):
        """While an add-on listens to the singers or follows the song: asks the voice mix each second what its listeners
        said, and shows it on the TV and the add-on's host card; and, once one is switched on and the TV has said where
        the song is (its clock says which song effect it plays with), gets the song's guide ready and hands it over.
        A song interrupted by a helper restart may get no words at its end."""
        while True:
            await asyncio.sleep(1)
            if song_parts():
                await self.listen_once()

    async def listen_once(self):
        said = await self.voice({"poll": True})
        if not said:
            return
        for r in said.get("results") or []:
            addon = addons.loaded.get(r.get("addon"))
            if addon:
                addon.show("tv", str(r.get("text")), seconds=SHOWN_FOR)
                addon.show("host", str(r.get("text")))
        song, clock = self.song, self.clock
        # mix: the sound card's rate, while an output or a listener wants the party's sound: the tracks are decoded at it,
        # and again if the card opens at another.
        mix = said.get("mix") if isinstance(said.get("mix"), (int, float)) else None
        wants = song and ((said.get("wanted") and self.guided != song.get("qid")) or (mix and self.tracked != (song.get("qid"), mix)))
        if not (wants and clock and clock.get("qid") == song.get("qid")):
            return
        if self.retry["qid"] != song.get("qid"):
            self.retry = {"qid": song.get("qid"), "at": 0.0, "wait": 2.0}
        if time.monotonic() < self.retry["at"]:  # it failed a moment ago: tried again later, for as long as the song plays
            return
        try:
            message = await asyncio.to_thread(guide_for, song, clock.get("fx"), mix)
        except Exception as e:
            message = None
            logging.warning("Couldn't get %s ready for the listeners: %s", song.get("title"), e)
        # Counted as handed over only once the voice mix has it, and only if it is still the song playing. Its qid lets the
        # voice mix tell a retry (the answer was lost, not the song) from a new song, and keep its listeners going.
        if message and self.song and self.song.get("qid") == song.get("qid") and \
                await self.voice({**message, "qid": song.get("qid"), "clock": voice_clock(self.clock)}) is not None:
            self.guided, self.tracked = song.get("qid"), (song.get("qid"), mix) if mix else self.tracked
        elif self.song and self.song.get("qid") == song.get("qid"):
            self.retry.update(at=time.monotonic() + self.retry["wait"], wait=min(self.retry["wait"] * 2, 30.0))

    async def send(self, msg):
        try:
            # The messages that are words for people: an add-on's own texts in them go as their key. Elsewhere (a song's
            # title, what it tells its page) they are the English.
            say = msg.get("type") in ("label", "show", "scene", "gated")
            await self.ws.send(json.dumps(make.words(msg) if say else msg))
            return True
        except (AttributeError, websockets.ConnectionClosed):
            return False

    async def say(self, msg):
        """An add-on's words, switch or way in: kept if they can't go now, so the party gets them when the helper connects."""
        key = (msg["type"], msg.get("addon"), msg.get("where"))
        self.held.pop(key, None)   # newer than anything held for the same place
        if not await self.send(msg):
            self.held[key] = msg

    async def answer(self, coro):
        """A request that runs add-on code, then answers on this connection. An opensing.refresh() it asks for waits
        until the answer is sent, or the connection would close under it and the answer be lost (#205)."""
        self.answering += 1
        try:
            await coro
        finally:
            self.answering -= 1
            if not self.answering and self.rerun:
                sure, self.rerun = self.rerun == "sure", False
                self.reconnect(sure)

    def reconnect(self, sure=False):
        """opensing.refresh(): say hello again, so every card's status and every maker's readiness is asked afresh.
        On the loop. At most once every 3 s: one too soon is dropped, or with sure (an add-on was switched off by its
        own crashes) done later."""
        if self.answering:
            self.rerun = "sure" if sure or self.rerun == "sure" else True
        elif time.time() - self.refreshed > 3 and self.ws:
            self.refreshed = time.time()
            self.spawn(self.ws.close())
        elif sure:
            asyncio.get_running_loop().call_later(3.1, self.reconnect, True)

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
            error = error if items else Said("search.nothing")
        except make.SongError as e:
            items, error = [], e.args[0] if e.args and isinstance(e.args[0], Said) else f"{e}."
        except Exception as e:
            logging.warning("Search failed: %s", e)
            items, error = [], Said("search.broken")
        await self.send({"type": "results", "rid": m["rid"], "items": items, "error": wire(error)})

    async def guest(self, m):
        who = {"name": str(m.get("name") or ""), "id": str(m.get("id") or "")}
        if m.get("page"):  # from an add-on's own page: its answer goes back to that page
            ok, data = await asyncio.to_thread(addons.page_run, str(m.get("addon")), m["page"], m.get("data"), who if m["page"] == "guests" else None)
            return await self.send({"type": "pageDone", "rid": m["rid"], "n": m.get("n"), "addon": m.get("addon"), "ok": ok, "data": data if ok else wire(data)})
        if "pin" in m:  # what a guest typed for a card's PIN
            opened = await asyncio.to_thread(addons.guest_open, str(m.get("addon")), str(m["pin"]))
            return await self.send({"type": "guestDone", "rid": m["rid"], "addon": m.get("addon"), "ok": bool(opened), "pin": True, "opened": opened})
        link = []  # a page for this guest to open (addons.guest_answer)
        if m.get("song"):  # a button on a saved song: the host's, or a guest's
            ok, text = await asyncio.to_thread(addons.song_run, str(m.get("addon")), m["song"], None if m.get("host") else who)
        elif m.get("now"):  # a choice on the song being sung
            ok, text = await asyncio.to_thread(addons.now_run, str(m.get("addon")), m.get("entry") or {}, who, str(m.get("choice")))
        elif m.get("host"):  # the host's own press: a button on a song, or on an add-on's card on the Live tab
            ok, text = await asyncio.to_thread(addons.host_run, str(m.get("addon")), str(m.get("action")), m.get("values") or {}, m.get("entry"))
        elif m.get("entry"):  # a button on a song in the queue
            ok, text, *link = await asyncio.to_thread(addons.queue_run, str(m.get("addon")), m["entry"], who)
        else:  # a button on an add-on's card
            ok, text, *link = await asyncio.to_thread(addons.guest_run, str(m.get("addon")), str(m.get("action")), m.get("values") or {}, who)
        await self.send({"type": "guestDone", "rid": m["rid"], "addon": m.get("addon"), "ok": ok, "text": wire(text), "toast": bool(m.get("entry") or m.get("host") or m.get("now") or m.get("song")), **({"link": link[0]} if link else {})})

    async def gate(self, m):
        """Every add-on's request gate on a guest's request: in, to the host, or no with a reason (addons.gate_answer)."""
        answer, reason, note = await asyncio.to_thread(addons.gate_answer, m.get("request") or {}, m.get("party") or {}, expected=m.get("gates") or ())
        await self.send({"type": "gated", "rid": m.get("rid"), "answer": answer, "reason": reason, "note": [wire(x) for x in note]})

    async def fill(self, m):
        """What add-ons fill in on a guest's request form, for its singer and song (addons.fill_fields)."""
        values = await asyncio.to_thread(addons.fill_fields, m.get("request") or {}, m.get("guest") or {})
        await self.send({"type": "filled", "rid": m.get("rid"), "n": m.get("n"), "values": values})

    async def files(self, m):
        """Admin's Add song, as the host types: songs in the music folder, found by their tags."""
        # How far a listing of the music folder has got, asked before its list is used (library.reading).
        reading = library.reading(str(m.get("folder") or ""))
        if m.get("browse") == library.BROWSE_ID:  # or, with nothing typed, a page of the music folder
            items, more, error = await asyncio.to_thread(folder_page, str(m.get("folder") or ""), int(m.get("page") or 0))
            return await self.send({"type": "files", "rid": m["rid"], "browse": m["browse"], "page": m.get("page"), "items": items, "more": more, "error": wire(error),
                                    "reading": wire(reading)})
        if m.get("browse"):  # or of one add-on's store
            items, more, error = await asyncio.to_thread(addons.browse, str(m["browse"]), int(m.get("page") or 0))
            return await self.send({"type": "files", "rid": m["rid"], "browse": m["browse"], "page": m.get("page"), "items": items, "more": more, "error": wire(error)})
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
        # Songs from the folders, and which can't be found (an unplugged drive, say).
        gone = await asyncio.to_thread(library.missing, str(m["folder"])) if items is not None else []
        await self.send({"type": "files", "rid": m["rid"], "q": m["q"], "items": items, "missing": gone, "reading": wire(reading)})

    async def job(self, m):
        loop = asyncio.get_running_loop()
        started = time.perf_counter()
        print(f"Making {m.get('title')}", flush=True)

        def progress(step):
            self.step = step
            asyncio.run_coroutine_threadsafe(self.send({"type": "progress", "id": m["id"], "step": wire(step)}), loop)

        async with self.using(), self.card:
            result = await asyncio.to_thread(run_job, m, progress)
        print(f"  {result['type']} after {time.perf_counter() - started:.0f} s {in_english(result.get('error', ''))}", flush=True)
        # Stay "busy" until the result is sent, so a reconnect doesn't make the server start this song again.
        self.unsent = result
        if await self.send(result) and self.unsent is result:
            self.unsent = self.busy = None
        if result["type"] == "done":  # its files are with the server by now, so add-ons can read them
            song = {k: result.get(k) for k in ("id", "title", "artist", "duration", "lyrics")}
            self.spawn(asyncio.to_thread(addons.emit, "song_made", song))

    async def keeper(self):
        """Brings in the songs add-ons asked to keep here (opensing.keep), one at a time, and never while a song is
        being made: that one has people waiting."""
        while True:
            song, again = await self.keeps.get()
            try:
                while self.busy:
                    await asyncio.sleep(5)
                if not again and song in await asyncio.to_thread(saved_songs):
                    continue
                async with self.using():
                    result = await asyncio.to_thread(run_job, {"id": song, "keep": True}, lambda step: None)
                if result["type"] == "done":
                    _saved["ids"].add(song)
                    while not await self.send(result):  # the party is away for a moment: its files are there, so it waits
                        await asyncio.sleep(3)
                    print(f"Kept {result.get('title')}", flush=True)
                else:
                    logging.warning("Couldn't keep %s: %s", song, in_english(result.get("error")))
            except Exception as e:
                logging.warning("Couldn't keep %s: %s", song, e)

    async def effects(self):
        """Add-ons' effects on songs in the queue (opensing.song_effect), one at a time on a thread of their own, so
        the songs being made never wait for them. Only the latest the party asked for each song is kept. An answer
        that can't be sent is dropped: the party asks again when the helper is back."""
        while True:
            await self.effect_asked.wait()
            self.effect_asked.clear()
            while self.effects_wanted:
                m = self.effects_wanted.pop(next(iter(self.effects_wanted)))
                async with self.using():
                    done = await asyncio.to_thread(render_effect, m)
                await self.send(done)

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

    @contextlib.asynccontextmanager
    async def using(self):
        """Around making a song or an effect, which any add-on may have a part in: none is loaded again meanwhile. A save
        that is waiting goes first, so a long line of songs doesn't keep it."""
        while self.saving:
            await asyncio.sleep(0.05)
        self.running += 1
        try:
            yield
        finally:
            self.running -= 1

    async def one(self, name):
        """The host pressed a button on an add-on's card in the Add-ons tab, such as Save: that add-on alone is loaded
        again, with its new settings, and the hello tells the party (#279). While a song or an effect is made, its
        status is asked now and the rest waits for it."""
        self.saving += 1
        try:
            if self.running:
                self.reconnect(True)
            while self.running:
                await asyncio.sleep(0.05)
            for _ in range(200):  # answers to buttons already pressed go first, for 10 s at most
                if not self.answering:
                    break
                await asyncio.sleep(0.05)
            # The connection goes first, so what the add-on says as it loads comes after the hello with its new rules
            # (its card's PIN, say), and the hello waits until it has loaded.
            async with self.hello:
                if self.ws:
                    old, self.ws = self.ws, None
                    await old.close()
                # Its way in went with it, unless it gives one again.
                self.held["join", name, None] = {"type": "join", "addon": name, "url": ""}
                await asyncio.to_thread(addons.reload_one, name)
                make.OWN_LYRICS, library.FORMATS = addons.lyrics, addons.formats()
        finally:
            self.saving -= 1

    async def refresh(self):
        """An add-on's files changed (someone is building one): load the add-ons again, as they are now, and say
        hello again so admin shows the news. Nothing restarts, and a song being made carries on."""
        await asyncio.to_thread(addons.reload)  # which also tells the new add-ons they are ready
        make.OWN_LYRICS, library.FORMATS = addons.lyrics, addons.formats()
        print(f"Add-ons loaded again: {', '.join(addons.loaded) or 'none'}", flush=True)
        if self.ws:
            await self.ws.close()

    def watch(self, loop):
        if self.seen is None:
            self.seen = addons.signature()
        while True:
            time.sleep(1)
            now = addons.signature()
            if now != self.seen:
                self.seen = now
                asyncio.run_coroutine_threadsafe(self.refresh(), loop)

    async def run(self):
        loop = asyncio.get_running_loop()
        threading.Thread(target=self.watch, args=(loop,), daemon=True).start()

        def outbox(message):  # what add-ons send the party: labels, words to show, a way in
            if message.get("type") == "keep":  # opensing.keep(): a song to bring from a store, in its turn
                return loop.call_soon_threadsafe(self.keeps.put_nowait, (message["song"], bool(message.get("again"))))
            if message.get("type") in ("show", "nowOn", "join"):
                return asyncio.run_coroutine_threadsafe(self.say(message), loop)
            if message.get("type") != "refresh":
                return asyncio.run_coroutine_threadsafe(self.send(message), loop)
            loop.call_soon_threadsafe(self.reconnect, bool(message.get("sure")))
        addons.outbox = outbox
        self.keeps = asyncio.Queue()
        self.spawn(self.keeper())
        self.effects_wanted, self.effect_asked = {}, asyncio.Event()  # by qid
        await asyncio.to_thread(addons.ready, SERVER, AUTH)  # now that what they say then has somewhere to go
        self.spawn(self.effects())
        self.spawn(self.listening())
        url = SERVER.replace("http", "ws", 1) + "/api/party"
        wait = 1
        while True:
            try:
                # No size limit, so add-ons get the whole queue however long: the helper only connects to our own
                # party on this computer, and any limit smaller than what the party can store would make a long queue
                # disconnect the helper on every reconnect.
                async with websockets.connect(url, max_size=None) as ws:
                    async with self.hello:
                        await ws.send(json.dumps({"type": "hello", "role": "helper", "key": KEY, "busy": self.busy,
                                                  "gpu": make.wire(GPU), "maker": make.MAKER, "language": os.environ.get("OPENSING_LANGUAGE", ""), **await asyncio.to_thread(addons.hello_parts)}))
                        self.ws = ws
                    wait = 1
                    await ws.send(json.dumps({"type": "looks", "looks": addons.worn()}))  # what the TV's looks are made of
                    for page in addons.page_messages():  # and add-ons' own pages
                        await ws.send(json.dumps(page if page["type"] == "page" else make.words(page), ensure_ascii=page["type"] != "page"))  # a page as it is: escaped, it could be too long
                    for told in addons.page_news():
                        await ws.send(json.dumps(told))
                    await ws.send(json.dumps(addons.pack_lists()))  # packs' song lists, apart: the hello has no room for them
                    for words in addons.language_messages():
                        await ws.send(json.dumps(words, ensure_ascii=False))
                    print("Connected to the party", flush=True)
                    if not self.rechecking:
                        self.rechecking = True
                        self.spawn(self.recheck())
                    for key, msg in list(self.held.items()):
                        if self.held.get(key) is msg and await self.send(msg) and self.held.get(key) is msg:
                            del self.held[key]
                    if self.unsent and await self.send(self.unsent):
                        self.unsent = self.busy = None
                    elif self.busy and self.step:
                        await self.send({"type": "progress", "id": self.busy, "step": wire(self.step)})
                    async for raw in ws:
                        try:
                            m = json.loads(raw)
                        except (ValueError, RecursionError) as e:  # one message that can't be read isn't worth the connection
                            logging.warning("A message from the party couldn't be read: %s", type(e).__name__)
                            continue
                        if m["type"] == "search":
                            self.spawn(self.answer(self.search(m)))
                        elif m["type"] == "files":
                            self.spawn(self.answer(self.files(m)))
                        elif m["type"] == "event" and m.get("name") in ("singer_joined", "queue_changed", "party_started", "song_started", "song_ended", "break_started", "break_changed", "break_ended"):
                            # From the party, one after another, in the order they came: the newest queue is the one
                            # heard last, a new party can't overtake someone joining it, and a song can't start
                            # before the break before it has ended.
                            data = [] if m["name"] == "party_started" else [m.get("data") or ({} if m["name"] != "queue_changed" else [])]
                            asyncio.get_running_loop().run_in_executor(IN_ORDER, addons.emit, m["name"], *data)
                            told = self.follow(m["name"], data[0] if data else None)
                            if told and song_parts():
                                self.spawn(self.voice(told))
                        elif m["type"] == "clock":  # where the TV is in the song, for the voice mix
                            self.clock = m = self.here(m)
                            if song_parts():
                                self.spawn(self.voice({"clock": voice_clock(m)}))
                        elif m["type"] == "event" and m.get("name") == "move_answered":  # only to the add-on that asked, after the queue it changed
                            asyncio.get_running_loop().run_in_executor(IN_ORDER, addons.move_answered, str(m.get("addon")), m.get("data") or {})
                        elif m["type"] == "event" and m.get("name") == "song_removed":
                            _saved["ids"].discard((m.get("data") or {}).get("id"))
                            self.spawn(asyncio.to_thread(addons.emit, "song_removed", m.get("data") or {}))
                        elif m["type"] == "event" and m.get("name") == "lists_changed":
                            data = m.get("data") or {}
                            addons.lists_now = data.get("lists") or []
                            if not data.get("hello"):  # at hello it is only so opensing.lists() is right
                                self.spawn(asyncio.to_thread(addons.emit, "lists_changed", addons.lists_now))
                        elif m["type"] == "break":  # which break is on, at hello: for break_music, without a break_started
                            asyncio.get_running_loop().run_in_executor(IN_ORDER, setattr, addons, "between", m.get("id"))
                        elif m["type"] == "requested":  # a guest asked for a song: add-ons that listen are told
                            self.spawn(asyncio.to_thread(addons.requested, m.get("request") or {}))
                        elif m["type"] == "gate":  # a guest asked for a song: add-ons' party rules decide first
                            self.spawn(self.answer(self.gate(m)))
                        elif m["type"] == "fill":  # a guest opened the form for a song: add-ons may fill in their fields
                            self.spawn(self.answer(self.fill(m)))
                        elif m["type"] == "guest":  # a guest pressed a button on an add-on's card
                            self.spawn(self.answer(self.guest(m)))
                        elif m["type"] == "job" and (not self.busy or self.unsent):
                            # A job that arrives while a result is being sent means the server has that result.
                            self.unsent, self.step, self.busy = None, None, m["id"]
                            self.spawn(self.job(m))
                        elif m["type"] == "fx":  # an add-on's effect on a song in the queue, the host's latest choice for it
                            self.effects_wanted[m.get("qid")] = m
                            self.effect_asked.set()
                        elif m["type"] == "reload" and m.get("addon"):  # a button on that one's card
                            if m["addon"] in addons.loaded:  # not switched off meanwhile
                                self.spawn(self.one(m["addon"]))
                        elif m["type"] == "reload":  # the app changed an add-on
                            if not self.busy:
                                # A fresh helper (start.mjs starts it again) loads the add-ons as they are now, and
                                # what pip just installed for them.
                                raise SystemExit(0)
                            # ponytail: while a song is being made, it only loads new add-ons; a changed or removed one
                            # waits for OpenSing to start again.
                            await asyncio.to_thread(addons.load)  # off this loop: it runs ready handlers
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


def check():
    """The voice mix's song, with the party and the voice mix pretended: a song's guide counts as handed over only once
    the voice mix has it; a failure, getting it ready or handing it over, is tried again later, waiting longer each time;
    the same song again (a reconnect) isn't handed over again; a new party mid-song tells the voice mix to reset."""
    global guide_for
    real = guide_for

    async def run():
        h, told, fails = Helper(), [], {"guide": 1, "voice": 1}

        rates, mix = [], {"rate": None}

        def guide(entry, fx, rate=None):
            rates.append(rate)
            if fails["guide"]:
                fails["guide"] -= 1
                raise make.SongError(Said("song.noTracks"))
            return {"song": {"id": entry["song"], "lines": []}, "guides": {}, **({"tracks": {}, "tracks_rate": rate} if rate else {})}

        async def voice(message):
            told.append(message)
            if "song" in message and fails["voice"]:
                fails["voice"] -= 1
                return None  # it couldn't be reached
            return {"results": [], "wanted": True, "mix": mix["rate"]}
        h.voice = voice
        globals()["guide_for"] = guide  # what listen_once calls
        handed = lambda: [t for t in told if "song" in t]
        entry = {"qid": 7, "song": "AAAAAAAAAAA", "title": "A Song", "singer": "Ann"}
        assert h.follow("song_started", entry) is None
        await h.listen_once()
        assert told == [{"poll": True}] and h.guided is None, "no clock for the song yet: it waits"
        h.clock = {"type": "clock", "qid": 7, "fx": None, "playing": True, "pos": 1.0, "at": time.time() * 1000}
        await h.listen_once()
        assert h.guided is None and h.retry["wait"] == 4.0 and not handed(), "getting it ready failed: tried again later"
        await h.listen_once()
        assert not handed(), "not before then"
        h.retry["at"] = 0
        await h.listen_once()
        assert h.guided is None and len(handed()) == 1 and h.retry["wait"] == 8.0, "the voice mix didn't take it: again, later"
        h.retry["at"] = 0
        await h.listen_once()
        assert h.guided == 7 and len(handed()) == 2 and handed()[-1]["clock"]["playing"] is True
        assert [t["qid"] for t in handed()] == [7, 7], "each try carries the song's id, so the voice mix knows a retry"
        await h.listen_once()
        h.follow("song_started", dict(entry))  # the same song, as after a reconnect
        await h.listen_once()
        assert len(handed()) == 2 and rates == [None, None, None], "handed over once, without the tracks while nothing wants them"
        # An output switched on: the voice mix says its card's rate, and every track is decoded at it, once; again when
        # the card opens at another rate. A failure is tried again as the guide is.
        mix["rate"] = 48000.0
        fails["guide"] = 1
        await h.listen_once()
        assert rates[-1] == 48000.0 and len(handed()) == 2 and h.tracked is None and h.retry["wait"] == 16.0
        h.retry["at"] = 0
        await h.listen_once()
        await h.listen_once()
        assert len(handed()) == 3 and handed()[-1]["tracks_rate"] == 48000.0 and h.tracked == (7, 48000.0) and rates.count(48000.0) == 2
        mix["rate"] = 44100.0
        await h.listen_once()
        await h.listen_once()
        assert len(handed()) == 4 and handed()[-1]["tracks_rate"] == 44100.0 and h.tracked == (7, 44100.0)
        # The party's clock moved onto this computer's: the smallest gap between sending and arriving over the last 20.
        sent = time.time() * 1000 - 60000  # a party whose clock is a minute slow
        moved = h.here({"type": "clock", "at": sent - 1000, "sent": sent, "fade": 12.5, "qid": 7, "vol": {"lead": 40}})
        assert abs(moved["at"] - (time.time() * 1000 - 1000)) < 500 and moved["fade"] == 12.5, "the fade is song time: not moved"
        late = h.here({"type": "clock", "at": sent, "sent": sent - 3000})  # held up 3 s on the way: the smaller gap is kept
        assert abs(late["at"] - moved["at"] - 1000) < 500
        assert h.here({"type": "clock", "at": 5}) == {"type": "clock", "at": 5}, "a party that doesn't say when it sent it"
        # The voice mix gets the queue entry too: tracks of another song (a change missed while away) stay silent.
        assert voice_clock(moved)["vol"] == {"lead": 40} and voice_clock(moved)["fade"] == 12.5 and voice_clock(moved)["qid"] == 7
        assert voice_clock({"at": 0, "fade": 0})["fade"] == 0.0 and voice_clock({"at": 0})["fade"] is None and voice_clock({"at": 0})["qid"] is None
        assert h.follow("party_started", None) == {"reset": True} and h.song is h.clock is h.guided is h.tracked is None
        assert h.follow("song_ended", None) == {"song": None}
        # What an add-on shows as soon as it is ready, before the party is there, is kept for it (#101).
        early, was = Helper([]), (addons.ready, addons.outbox)
        early.watch = lambda loop: None

        def at_ready(*where):
            addons.outbox({"type": "show", "addon": "x", "where": "host", "text": "Here"}).result(5)
            raise InterruptedError
        addons.ready = at_ready
        try:
            await early.run()
        except InterruptedError:
            pass
        finally:
            addons.ready, addons.outbox = was
            for t in early.tasks:
                t.cancel()
        assert [m["text"] for m in early.held.values()] == ["Here"], early.held
        # An add-on's refresh asked during its button's run waits for the run's answer to be sent, then closes once (#205).
        loop, order, ran = asyncio.get_running_loop(), [], addons.guest_run

        class Ws:
            async def send(self, raw): order.append(json.loads(raw)["type"])
            async def close(self): order.append("close")
        h.ws = Ws()

        def press(*a):  # what opensing.refresh() does from the run's thread (Helper.run's outbox)
            loop.call_soon_threadsafe(h.reconnect)
            time.sleep(0.05)
            return True, "Put in the crate."
        addons.guest_run = press
        try:
            await h.answer(h.guest({"rid": 1, "addon": "x", "action": "put"}))
            await asyncio.sleep(0)
        finally:
            addons.guest_run = ran
        assert order == ["guestDone", "close"], order
        h.reconnect()
        await asyncio.sleep(0)
        assert order == ["guestDone", "close"], "at most once every 3 s, as before"
        h.reconnect(True)  # an add-on switched off by its own crashes: too soon, so later, but not dropped
        await asyncio.sleep(3.4)
        assert order == ["guestDone", "close", "close"], order
        # A save on one add-on's card: that one alone is loaded again and the hello said again. While a song is made its
        # status is asked at once, the rest waits, and the next song waits for the save.
        was, addons.reload_one = addons.reload_one, lambda name: order.append(name)
        try:
            order.clear()
            ws = h.ws
            addons.reload_one = lambda name: order.append((name, h.ws, h.hello.locked()))
            await h.one("plain")
            assert order == ["close", ("plain", None, True)], "nothing it says goes out, and no hello, until it has loaded"
            assert h.held.pop(("join", "plain", None))["url"] == "", "its old way in goes"
            h.ws, h.refreshed, addons.reload_one = ws, 0, lambda name: order.append(name)
            order.clear()

            async def song(name):
                async with h.using():
                    order.append(name)
                    await asyncio.sleep(0.3)
                    order.append(f"{name} made")
            first = asyncio.create_task(song("first"))
            await asyncio.sleep(0)
            save = asyncio.create_task(h.one("maker"))
            await asyncio.sleep(0)
            await asyncio.wait_for(asyncio.gather(first, save, song("second")), 5)
            assert [x for x in order if x != "close"] == ["first", "first made", "maker", "second", "second made"] and order[1] == "close", order
        finally:
            addons.reload_one = was
        # An add-on added while the others were loading, before anyone watched, is loaded too (#270).
        late, again = Helper([]), asyncio.Event()

        async def refresh():
            again.set()
        late.refresh = refresh
        there, addons.signature = addons.signature, lambda: [("new", 1, 1)]  # none at first: that is a state too
        threading.Thread(target=late.watch, args=(loop,), daemon=True).start()
        try:
            await asyncio.wait_for(again.wait(), 10)
        finally:
            addons.signature = there

    try:
        asyncio.run(run())
    finally:
        guide_for = real
    # A store's copy of a song is checked before the party gets it: only what a song is gets through (never an id or a
    # type of its own), and one with a file that isn't a song's fails.
    import tempfile
    import types
    answer, sent = {}, []

    def store(song, folder, progress):
        for name in PARTS:
            (folder / name).write_text('{"lines": []}' if name == "lyrics.json" else "x")
        return dict(answer)
    was = {k: globals()[k] for k in ("put", "requests")}, addons.fetch, make.WORK, library.path_of, library.FORMATS
    with tempfile.TemporaryDirectory() as tmp:
        try:
            globals().update(put=lambda song, name, path: sent.append(name),
                             requests=types.SimpleNamespace(delete=lambda url, **k: types.SimpleNamespace(raise_for_status=lambda: None)))
            addons.fetch, make.WORK = store, Path(tmp)
            answer.update(title="Kept", artist="Store", duration=1, lyrics="none", stats={}, files=list(PARTS), made_at="2026-01-02 03:04:05",
                          id="other0000ab", type="failed", timingOnly=True, error="x")
            done = run_job({"id": "sStore00000"}, lambda step: None)
            assert done == {"type": "done", "id": "sStore00000", "title": "Kept", "artist": "Store", "duration": 1, "lyrics": "none", "stats": {},
                            "made_at": "2026-01-02 03:04:05"} and sent == list(PARTS), done
            for bad in ({"files": [*PARTS, "../evil"]}, {"files": [*PARTS, "bvox.m4a"]}, {"title": 7},  # bvox.m4a: listed, never written
                        {"duration": float("nan")}, {"title": "x" * 20_000}):  # not JSON the party reads, too long for its message
                sent.clear()
                answer.update(bad)
                done = run_job({"id": "sStore00000"}, lambda step: None)
                assert done == {"type": "failed", "id": "sStore00000", "error": {"code": "song.badCopy"}} and sent == [], (bad, done)
                answer.update(files=list(PARTS), title="Kept", duration=1)
            # A finished song an add-on's file type hands over is made now, by no model of ours. A store's copy, above, keeps what it says.
            addons.fetch, library.path_of = lambda *a: None, lambda folder, song: Path(tmp) / "x.fin"
            library.FORMATS = {".fin": {"name": "fin", "read": store}}
            for stats, kept in (({"from": "x"}, {"from": "x", "models": [], "maker": make.MAKER}), (None, {"models": [], "maker": make.MAKER}),
                                ({"models": ["mine"], "maker": 1}, {"models": ["mine"], "maker": make.MAKER})):
                answer.pop("stats", None)
                answer.update({"stats": stats} if stats else {})
                done = run_job({"id": "fFinished00", "folder": tmp}, lambda step: None)
                assert done["type"] == "done" and done["stats"] == kept, done
        finally:
            globals().update(was[0])
            addons.fetch, make.WORK, library.path_of, library.FORMATS = was[1:]
    # A page of the music folder always fits whole, however long its names: songs are never skipped.
    pages, library.browse = library.browse, lambda folder, page: ([{"id": "f" + "a" * 10, "title": "歌" * 500, "artist": "名" * 300, "duration": 1, "kind": "audio"}
                                                                for _ in range(library.PAGE)], True)
    try:
        items, more, error = folder_page("x", 0)
        assert len(items) == library.PAGE and more and not error and len(json.dumps(items)) <= addons.BROWSE_ROOM, len(json.dumps(items))
        assert items[0]["title"].startswith("歌") and items[0]["artist"].startswith("名")
    finally:
        library.browse = pages
    # A song asked for while OpenSing is still getting ready (#168) waits, says how long, and goes on once it's ready;
    # after that no song waits or asks again.
    global _ready
    import firstrun
    real_ready, real_files, real_sleep, real_state = firstrun.missing_packages, firstrun.missing_files, time.sleep, firstrun.STATE
    missing, said = [["torch"], [], []], []
    with tempfile.TemporaryDirectory() as tmp:
        firstrun.STATE = Path(tmp) / "state.json"
        firstrun.STATE.write_text(json.dumps({"text": "Downloading", "left": 400}), encoding="utf-8")
        firstrun.missing_packages, firstrun.missing_files = lambda: missing.pop(0), lambda: []
        time.sleep = lambda s: None
        try:
            _ready = False
            wait_ready(said.append)
            assert said == ["Waits for OpenSing to finish getting ready, about 7 min"], said
            assert _ready and len(missing) == 1
            wait_ready(said.append)
            assert len(missing) == 1 and len(said) == 1, "not asked again"
        finally:
            firstrun.missing_packages, firstrun.missing_files, time.sleep, firstrun.STATE = real_ready, real_files, real_sleep, real_state
    # A card PyTorch can't run (#89) is named with what that means, not as if songs used it.
    import importlib.util
    if importlib.util.find_spec("torch") and __import__("torch").cuda.is_available():
        real_kernels, make.has_kernels = make.has_kernels, lambda capability, archs: False
        try:
            assert make.wire(graphics_card())["code"] == "card.unusable", graphics_card()
        finally:
            make.has_kernels = real_kernels
        assert isinstance(make.wire(graphics_card()), str)
    print("helper: ok")


if __name__ == "__main__":
    if "--check" in sys.argv:
        check()
        raise SystemExit(0)
    sys.stdout.reconfigure(encoding="utf-8")
    GPU = graphics_card()
    # The voice mix is its own program, so making a song can't make a voice stutter. It stops when its pipe closes.
    # Its token lets this helper alone tell it the song (VOICE_TOKEN).
    VOICE = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice.py")],
                             stdin=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                             env={**os.environ, "OPENSING_VOICE_TOKEN": VOICE_TOKEN})
    print(f"Graphics card: {GPU}.", flush=True)
    logging.basicConfig(level=logging.WARNING)
    try:  # the libraries of add-ons removed or updated while their program had them in use (Windows)
        __import__("libraries").tidy({json.loads((p / "addon.json").read_text(encoding="utf-8")).get("name")
                                      for p in addons.folders()[0]})  # every add-on, switched off ones too
    except (OSError, ValueError):
        pass
    addons.SUPERVISED = True  # each code add-on in a program of its own (supervisor.py); the voice mix keeps its own
    seen = addons.signature()  # before they load, which takes seconds: one added meanwhile is a change too (#270)
    addons.load()  # optional extras (addons.py); OpenSing ships none
    make.OWN_LYRICS, library.FORMATS = addons.lyrics, addons.formats()
    print(f"Add-ons: {', '.join(addons.loaded) or 'none'}", flush=True)
    try:
        asyncio.run(Helper(seen).run())
    except KeyboardInterrupt:
        pass
