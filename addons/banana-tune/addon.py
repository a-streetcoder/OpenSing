"""Banana tune: an example of a voice effect that follows the song (opensing.effect with song=True). See docs/addons.md,
A voice effect.

Every few milliseconds it measures the singer's pitch (autocorrelation over the last 40 ms) and the guide vocal's at the
same moment of the song. It pulls the voice toward the guide's note, in whichever octave is nearest, or toward the
nearest semitone when the guide has no clear pitch (or no song plays); the slider sets how much of the way. The shift is
a simple one: the voice is read back from a 20 ms delay line a little faster or slower, by two read points half a window
apart that fade into each other, so it adds about 10 ms of delay. All its pitch code is here, in its folder.

Try it:  python helper/addons.py try addons/banana-tune effect
Check:   python addons/banana-tune/addon.py
"""
WINDOW = 0.02  # seconds: the delay line each read point sweeps across
EVERY = 0.005  # seconds between pitch measurements
GLIDE = 0.02  # seconds the shift takes to follow a new note, so it never jumps


def pitch(x, rate, np):
    """The pitch of x in Hz, by autocorrelation, or None when it is too quiet or has no clear pitch."""
    x = x - x.mean()
    if float(np.dot(x, x)) < len(x) * 1e-5:  # quieter than about -50 dB
        return None
    n = len(x)
    f = np.fft.rfft(x, 2 * n)
    ac = np.fft.irfft(f * np.conj(f))[:n]
    lo, hi = int(rate / 1000), min(n - 2, int(rate / 70))  # from 1000 Hz down to 70
    below = np.nonzero(ac[lo:hi] < 0)[0]  # past the first dip, so the peak at no delay at all isn't taken
    if not len(below):
        return None
    start = lo + int(below[0])
    lag = start + int(np.argmax(ac[start:hi]))
    if ac[lag] < 0.5 * ac[0]:  # no clear repeat: a breath, a consonant, a noise
        return None
    a, b, c = ac[lag - 1], ac[lag], ac[lag + 1]
    bend = 0.5 * (a - c) / (a - 2 * b + c) if a - 2 * b + c else 0.0
    return rate / (lag + bend)


def create(rate):
    import numpy as np
    width, heard = int(WINDOW * rate), 1 << int(np.ceil(np.log2(0.04 * rate)))  # samples looked at for the pitch: 40 ms or more
    size = 1 << int(np.ceil(np.log2(width + heard + 8192)))  # the delay line, room for the largest blocks too
    line, written, phase, ratio, want, measured = np.zeros(size, np.float32), 0, 0.0, 1.0, 1.0, -rate
    note = lambda hz: 12 * np.log2(hz / 440)
    for n in (2 * heard, 2 * int(heard / rate * 44100)):  # numpy's first FFT of a size is slow: here, not in the first block
        np.fft.irfft(np.fft.rfft(np.zeros(n)))

    def process(samples, amount, now):
        nonlocal written, phase, ratio, want, measured
        n = len(samples)
        line[(written + np.arange(n)) % size] = samples
        written += n
        if written - measured >= EVERY * rate:  # where the voice is, and where it should be
            measured = written
            hz = pitch(line[(written - heard + np.arange(heard)) % size], rate, np)
            want = 1.0
            if hz:
                sung = note(hz)
                target = round(sung)  # the nearest semitone
                if now:
                    gr = now["guide_rate"]
                    guide = pitch(now["guide"](now["pos"], now["pos"] + heard / rate, now["part"]), gr, np)
                    if guide:  # the guide's note, in the octave nearest the voice
                        target = sung + (note(guide) - sung + 6) % 12 - 6
                want = 2 ** ((target - sung) * amount / 12)
        ratio += (want - ratio) * (1 - np.exp(-n / (GLIDE * rate)))
        # Two read points, half a window apart, each sweeping the window at the speed that moves the pitch by ratio and
        # faded out as it jumps back: sin² and cos², which add up to one.
        # ponytail: the two points can colour a held note a little (a comb); syncing the window to the pitch's period
        # (PSOLA) would be cleaner if anyone hears it
        sweep = (phase + (1 - ratio) / width * np.arange(1, n + 1)) % 1.0
        phase = float(sweep[-1])
        out = np.zeros(n)
        for p in (sweep, (sweep + 0.5) % 1.0):
            at = written - n + np.arange(n) - (2 + p * width)
            first = np.floor(at).astype(np.int64)
            a, b = line[first % size], line[(first + 1) % size]
            out += (a + (b - a) * (at - first)) * np.sin(np.pi * p) ** 2
        return out.astype(np.float32)

    return process


def setup(opensing):
    opensing.effect("banana-tune", label="Banana tune", create=create, song=True,
                    tip="Pulls wobbly notes toward the guide voice's, or the nearest note. More pulls harder.")


def check():
    """A note a little flat moves to the guide's note, or with no song to the nearest semitone. Silence stays silent.
    Quick enough for live sound on 128 and 512 sample blocks at 48 kHz."""
    import time
    import numpy as np
    rate, gr = 48000, 44100
    note = lambda hz: 12 * np.log2(hz / 440)

    def sung(hz, seconds=2.0):
        t = np.arange(int(rate * seconds)) / rate
        return (0.3 * sum(np.sin(2 * np.pi * hz * n * t) / n for n in (1, 2, 3))).astype(np.float32)

    def through(x, now, block=128, amount=1.0):
        process, out, slow, worst = create(rate), [], 0, 0
        for at in range(0, len(x) - block + 1, block):
            began = time.perf_counter()
            out.append(process(x[at:at + block], amount, now))
            took = (time.perf_counter() - began) / (block / rate)
            slow, worst = slow + 1 if took > 0.5 else 0, max(worst, slow)
        return np.concatenate(out), worst

    def heard(y):  # its pitch over the last half second, frame by frame
        frames = [pitch(y[i:i + 2048], rate, np) for i in range(len(y) - rate // 2, len(y) - 2048, 1024)]
        return float(np.median([note(f) for f in frames if f]))

    def song(hz):
        t = np.arange(gr * 4) / gr
        lead = (0.3 * np.sin(2 * np.pi * hz * t)).astype(np.float32)
        return {"pos": 1.0, "lines": [], "part": None, "guide_rate": gr, "guide": lambda a, b, part=None: lead[int(a * gr):int(b * gr)]}

    flat = 220 * 2 ** (-0.3 / 12)  # A, a third of a semitone flat
    a, b = note(220), note(220 * 2 ** (1 / 12))
    alone = heard(through(sung(flat), None)[0])
    assert abs(alone - a) < 0.1, f"with no song, to the nearest semitone: {alone - a:+.2f}"
    followed = heard(through(sung(flat), song(220 * 2 ** (1 / 12)))[0])  # the guide sings A sharp
    assert abs(followed - b) < 0.1, f"to the guide's note: {followed - b:+.2f}"
    half = heard(through(sung(flat), None, amount=0.5)[0])
    assert abs(half - (a - 0.15)) < 0.1, f"at half, half the way: {half - a:+.2f}"
    assert not through(np.zeros(rate, np.float32), song(220))[0].any(), "silence stays silent"
    for block in (128, 512):
        _, worst = through(sung(flat), song(233.08), block)
        assert worst < 10, f"too slow at {block} samples: {worst} blocks in a row over half their time"
    print(f"ok | alone {alone - a:+.2f} | to the guide {followed - b:+.2f} | at half {half - a:+.2f}")


if __name__ == "__main__":
    check()
