"""A driver: a sound device the add-on opens itself. This one is a pretend microphone that sings a short tune, made
here in code, and plays the voices through the computer's usual speakers. See docs/addons.md, A sound device of your own.

    python helper/addons.py try addons/banana-mic
"""

# Twinkle, twinkle, little star (a folk tune): each note's pitch in Hz and how many beats it lasts; 0 is a rest.
NOTES = [(262, 1), (262, 1), (392, 1), (392, 1), (440, 1), (440, 1), (392, 2),
         (349, 1), (349, 1), (330, 1), (330, 1), (294, 1), (294, 1), (262, 2), (0, 2)]


def tune(rate):
    """The whole tune, as numpy float32 samples at rate: a soft voice-like tone for each note, faded in and out."""
    import numpy as np
    parts = []
    for hz, beats in NOTES:
        t = np.arange(int(rate * 0.35 * beats)) / rate
        fade = np.minimum(1, np.minimum(t / 0.02, (t[-1] - t) / 0.05))
        parts.append((np.sin(2 * np.pi * hz * t) + 0.3 * np.sin(4 * np.pi * hz * t)) * fade * 0.25 * bool(hz))
    return np.concatenate(parts).astype(np.float32)


def setup(opensing):
    def open(callback):  # in the voice mix, when the host chooses this device and turns the microphones on
        import numpy as np
        import sounddevice as sd
        speakers = sd.query_devices(kind="output")
        rate, channels = speakers["default_samplerate"], min(2, speakers["max_output_channels"])
        song, at = tune(rate), 0

        def play(outdata, frames, time, status):  # the speakers want a block: the tune's next one is what the mic "heard"
            nonlocal at
            heard, voices = song[(at + np.arange(frames)) % len(song)][:, None], np.zeros((frames, 2), np.float32)
            at += frames
            callback(heard, voices, frames, time, status)  # the voice mix writes the voices into both outputs
            outdata[:] = voices if channels == 2 else voices.mean(axis=1, keepdims=True)  # one speaker: mixed down

        return sd.OutputStream(samplerate=rate, channels=channels, dtype="float32", callback=play)

    opensing.driver("Banana mic (pretend)", open, inputs=1, outputs=2)
