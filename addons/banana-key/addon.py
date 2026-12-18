"""Banana key: an example of an effect on one song (opensing.song_effect).

The host chooses Key on a song in the queue, -3 to +3 semitones, and every track of that song moves by as much: the
music, and the guide voice too, so it still matches. The length stays the same to the sample, so the words stay in
time. ffmpeg does it, with no other library: the track is resampled (faster and higher, or slower and lower), then
stretched back to its length without moving the pitch again.

Try it:  python helper/addons.py try addons/banana-key song-effect +2
         python helper/addons.py try addons/banana-key song-effect -3 "C:/Music/a song.mp3"
"""
import os
import subprocess

CHOICES = ("-3", "-2", "-1", "+1", "+2", "+3")


def shifted(path, semitones):
    """Moves the WAV at path by that many semitones, in place, at the same length, rate and channels."""
    import soundfile as sf
    info = sf.info(str(path))
    rate, frames = info.samplerate, info.frames
    fast = round(rate * 2 ** (semitones / 12))  # played at this rate, it is that much higher (and shorter)
    out = path.with_name(path.stem + "-key.wav")
    # ponytail: atempo's stretch is plain; ffmpeg's rubberband filter sounds better where ffmpeg has it
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(path), "-af",
                    f"asetrate={fast},aresample={rate},atempo={rate / fast:.6f},apad=whole_len={frames},atrim=end_sample={frames}",
                    "-c:a", "pcm_f32le", str(out)], check=True, capture_output=True)
    os.replace(out, path)


def setup(opensing):
    def render(tracks, choice, song, progress):
        if choice not in CHOICES:
            raise opensing.Problem(f"There's no key {choice}")
        for name, path in tracks.items():
            progress(f"Moving the {name} track {choice}")
            shifted(path, int(choice))

    opensing.song_effect("Key", render, CHOICES)
