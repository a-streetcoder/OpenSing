"""An example add-on that changes several parts of OpenSing at once, around one idea: .lrc files, the small text
files of timed lyrics that many music collections have next to their songs ("Artist - Song.mp3" and
"Artist - Song.lrc"). See docs/addons.md.

  1. A file type. An .lrc file with its music next to it is a song that plays as it is: nothing is made.
     Use it for instrumental tracks you already have words for.
  2. A place to find lyrics. When OpenSing makes a song from a file that has an .lrc next to it, it uses those
     words and their timing, not the ones it would look up.
  3. A last step. After OpenSing has made a song and timed its words, it can write them as an .lrc next to the
     song's file, for other players. Off until the host turns it on, because it writes into their music folder.
  4. A card with a switch for each.

    python helper/addons.py try addons/lrc-songs
    python helper/addons.py try addons/lrc-songs read "C:/Music/Artist - Song.lrc"
    python helper/addons.py try addons/lrc-songs lyrics "C:/Music/Artist - Song.mp3"
"""
import json
import re
import subprocess
from pathlib import Path

AUDIO = (".mp3", ".m4a", ".flac", ".wav", ".ogg", ".opus")
STAMP = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")
TAG = re.compile(r"^\[(ti|ar|length):(.*)\]\s*$", re.I | re.M)


def music_for(lrc):
    """The audio file with the same name as an .lrc file, or None."""
    return next((lrc.with_suffix(ext) for ext in AUDIO if lrc.with_suffix(ext).is_file()), None)


def lines_of(text):
    """[(seconds, words)] from an .lrc file's text, in order. A line may carry several times."""
    found = []
    for line in text.splitlines():
        words = STAMP.sub("", line).strip()
        found += [(int(m[1]) * 60 + float(m[2]), words) for m in STAMP.finditer(line) if words]
    return sorted(found)


def seconds_of(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True).stdout.strip()
    return round(float(out), 1) if out else 0


def setup(opensing):
    on = lambda name, default: bool(opensing.settings.get(name, default))

    # --- 1. The file type.
    def about(path):
        """For the list in Add a song. Without this, the file's name is used."""
        tags = {m[1].lower(): m[2].strip() for m in TAG.finditer(path.read_text(encoding="utf-8", errors="replace"))}
        music = music_for(path)
        return {"title": tags.get("ti"), "artist": tags.get("ar"), "duration": seconds_of(music) if music else 0}

    def read(path, folder, progress):
        """Writes a finished song into folder, from the .lrc at path and the music next to it."""
        music = music_for(path)
        if not music:
            raise opensing.Problem(f"There is no music next to {path.name}. It needs an audio file with the same name")
        lines = lines_of(path.read_text(encoding="utf-8", errors="replace"))
        if not lines:
            raise opensing.Problem(f"{path.name} has no timed lines")
        progress("Saving the song")
        length = seconds_of(music)
        ffmpeg = ["ffmpeg", "-y", "-v", "error"]
        subprocess.run([*ffmpeg, "-i", str(music), "-vn", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(folder / "backing.m4a")], check=True)
        # Every song has a lead track. This music has no singer to take out, so its lead is silence.
        subprocess.run([*ffmpeg, "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", str(length), "-c:a", "aac", "-b:a", "32k", str(folder / "lead.m4a")], check=True)
        out = []
        for i, (start, text) in enumerate(lines):
            # An .lrc times lines, not words: spread each line's words evenly until the next line, 6 seconds at most.
            end = min(lines[i + 1][0] if i + 1 < len(lines) else length, start + 6)
            words, step = text.split(), (end - start) / max(1, len(text.split()))
            out.append({"i": i, "t": round(start, 2), "e": round(end, 2),
                        "words": [{"w": w, "t": round(start + n * step, 2), "e": round(start + (n + 1) * step, 2)} for n, w in enumerate(words)]})
        (folder / "lyrics.json").write_text(json.dumps({"timing": 2, "lines": out}, ensure_ascii=False), encoding="utf-8")
        said, (artist, _, title) = about(path), path.stem.partition(" - ")  # what its tags don't say, its name may: "Artist - Song"
        return {"title": said["title"] or title or path.stem, "artist": said["artist"] or (artist if title else ""), "duration": length, "lyrics": "aligned",
                "stats": {"from": ".lrc"}, "files": ["backing.m4a", "lead.m4a", "lyrics.json"]}

    opensing.format([".lrc"], read=read, name="music with .lrc words", about=about)

    # --- 2. A place to find lyrics, asked first whenever a song is made on this computer.
    def find(song):
        lrc = Path(song["file"]).with_suffix(".lrc") if song.get("file") else None
        if on("use", True) and lrc and lrc.is_file():
            return lrc.read_text(encoding="utf-8", errors="replace")
        return None  # pass: OpenSing looks the words up as usual

    opensing.lyrics(find)

    # --- 3. A last step when a song is made: the files are finished and in folder, and may be changed. This one
    # only reads them.
    def write_lrc(folder, song):
        if not on("write", False) or not song.get("file"):
            return
        target = Path(song["file"]).with_suffix(".lrc")
        lines = json.loads((folder / "lyrics.json").read_text(encoding="utf-8"))["lines"]
        if target.exists() or not lines:
            return  # never over one the host already has
        stamp = lambda t: f"[{int(t // 60):02d}:{t % 60:05.2f}]"
        target.write_text(f"[ti:{song['title']}]\n[ar:{song['artist']}]\n" + "".join(
            f"{stamp(line['t'])}{' '.join(w['w'] for w in line['words'])}\n" for line in lines), encoding="utf-8")

    opensing.finish(write_lrc)

    # --- 4. The card: a switch for each.
    def save(values):
        opensing.settings.set("use", bool(values.get("use")))
        opensing.settings.set("write", bool(values.get("write")))
        return "Saved."

    opensing.card(
        note="An example. Music with an .lrc file of the same name next to it shows in Add a song and plays as it is.",
        fields=[{"name": "use", "label": "Use a song’s .lrc for its words when it is made", "kind": "switch"},
                {"name": "write", "label": "Write an .lrc next to each song I make", "kind": "switch"}],
        actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
        status=lambda: {"values": {"use": on("use", True), "write": on("write", False)}},
    )
