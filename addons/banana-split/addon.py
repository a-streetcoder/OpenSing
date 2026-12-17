"""Banana split: an example of an add-on that does a step of making a song instead of OpenSing (opensing.step).

It separates the voices the way karaoke machines did before models: in most songs the singer is mixed in the middle,
the same in both speakers, so what differs between the speakers is the music. Take that away from the song and what
is left is roughly the voice. It takes a second and downloads nothing, but it is rough: a bass or a drum in the middle
stays with the voice, and a song in mono has no music left. It writes voices.wav only, so the lead is every voice.

While it is switched on, songs made on this computer are separated by it; the song's details say so. Switch it off
to go back to OpenSing's own models.

Try it:  python helper/addons.py try addons/banana-split separate <audio file>
"""


def setup(opensing):
    def split(wav, folder, progress):
        import soundfile as sf
        progress("Splitting the banana")
        mix, rate = sf.read(wav, dtype="float32", always_2d=True)
        side = (mix[:, :1] - mix[:, 1:2]) / 2   # what differs between the speakers: the music
        if abs(side).max() < 1e-4:   # a song in mono (made stereo) has no sides: OpenSing separates it instead
            raise opensing.Problem("This song is in mono: there are no sides to tell the music from")
        music = side * [1, -1]                   # back in stereo, each speaker as it was
        sf.write(folder / "voices.wav", mix[:, :2] - music, rate, subtype="FLOAT")

    opensing.step("separate", split)
