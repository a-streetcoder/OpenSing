"""Banana lounge: an example of music between songs (break_started and break_music).

Each break, a track plays on the TV until the next song starts: a random one from a folder of the host's own music,
picked afresh every break, or with no folder a short marimba loop it makes itself the first time (with numpy) and
keeps beside its settings. No audio comes with it.

Try it:  python helper/addons.py try addons/banana-lounge event break_started
         python helper/addons.py try addons/banana-lounge save "folder=C:/Music"
"""
import os
import random
import wave

KINDS = (".mp3", ".m4a", ".ogg", ".wav", ".flac")  # what break_music plays
MOST = 5000  # files looked at, at most, so a big music folder doesn't hold the break up
BIGGEST = 50 * 1024 * 1024  # bytes: break_music takes no more


def tracks(folder):
    """The music in the folder and its folders that break_music can play."""
    found, seen = [], 0
    for top, _, files in os.walk(folder):
        for f in files:
            seen += 1
            if seen > MOST:
                return found
            path = os.path.join(top, f)
            if f.lower().endswith(KINDS) and os.path.getsize(path) <= BIGGEST:
                found.append(path)
    return found


def ripen(path, rate=22050):
    """Writes a gentle marimba-ish loop: four chords, each a bar of eighth notes, three times round (24 seconds),
    as a mono wav that loops without a click."""
    import numpy as np
    chords = [(60, 64, 67, 71), (57, 60, 64, 67), (53, 57, 60, 64), (55, 59, 62, 65)]  # Cmaj7, Am7, Fmaj7, G7
    step = int(rate * 0.25)  # an eighth note at 120 beats a minute
    t = np.arange(int(rate * 1.2)) / rate

    def note(midi, loud):
        f = 440 * 2 ** ((midi - 69) / 12)
        return loud * np.exp(-t * 4) * (np.sin(2 * np.pi * f * t) + 0.3 * np.exp(-t * 25) * np.sin(2 * np.pi * 4 * f * t))  # and the mallet's knock

    length = 3 * len(chords) * 8 * step
    out = np.zeros(length + len(t))
    for n in range(length // step):
        chord, at = chords[n // 8 % len(chords)], n * step
        out[at:at + len(t)] += note(chord[(0, 1, 2, 3, 2, 1, 2, 3)[n % 8]] + 12, 0.5)
        if n % 8 in (0, 4):
            out[at:at + len(t)] += note(chord[0] - 12, 0.7)  # a soft bass on the beat
    out[:len(t)] += out[length:]  # the tail rings on into the start, so it loops
    out = out[:length] / np.abs(out[:length]).max() * 0.4
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((out * 32767).astype("<i2").tobytes())


def setup(opensing):
    def play(_):
        folder = opensing.settings.get("folder", "")
        found = tracks(folder) if folder and os.path.isdir(folder) else []
        if found:
            return opensing.break_music(random.choice(found))
        own = opensing.settings.file.with_suffix(".wav")  # beside its settings, made once
        if not own.is_file():
            ripen(own)
        opensing.break_music(own, loop=True)

    def save(values):
        folder = values.get("folder", "")
        if folder and not os.path.isdir(folder):
            raise opensing.Problem(f"Folder: there is no folder at {folder}")
        opensing.settings.set("folder", folder)
        return "Saved. A banana from there each break." if folder else "Saved. Its own marimba loop each break."

    def status():
        folder = opensing.settings.get("folder", "")
        return {"text": "A random track from your folder plays between songs." if folder else "No folder: its own little marimba loop plays between songs.",
                "values": {"folder": folder}}

    opensing.on("break_started", play)
    opensing.card(
        note="Music on the TV between songs, at your volume, until the next singer starts. Pick a folder of your own music for a random track each break; leave it empty for a marimba loop it ripens itself.",
        fields=[{"name": "folder", "label": "Music folder", "kind": "folder"}],
        actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
        status=status,
    )
