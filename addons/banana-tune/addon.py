"""Banana tune: an example of a voice effect that follows the song (opensing.effect with song=True). See docs/addons.md,
A voice effect.

Every 10 ms it measures the singer's pitch (autocorrelation over the last 40 ms, at a quarter of the sample rate) and
the guide vocal's over the same stretch of the song; in between, the shift glides to the last measurement. Each
microphone's effect measures at its own moment, so four never measure in the same block. It pulls the voice toward
the guide's note, in whichever octave is nearest, or toward the nearest semitone when the guide has no clear pitch (or
no song plays); the slider sets how much of the way. The shift is
a simple one: the voice is read back from a 20 ms delay line a little faster or slower, by two read points half a window
apart that fade into each other, so it adds about 10 ms of delay. All its pitch code is here, in its folder.

Try it:  python helper/addons.py try addons/banana-tune effect
Check:   python addons/banana-tune/addon.py
"""
import math

WINDOW = 0.02  # seconds: the delay line each read point sweeps across
EVERY = 0.01  # seconds between pitch measurements: the shift glides between them anyway
HEARD = 0.04  # seconds of voice each measurement looks at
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


def coarse(x, by):
    """x with every `by` samples averaged into one: a quarter of the samples (about 12 kHz) is plenty to find a voice's
    pitch, and the measurement costs a quarter as much."""
    return x[:len(x) // by * by].reshape(-1, by).mean(axis=1)


# Each microphone's effect measures in its own block: the effects count the voice mix's blocks together (the first one
# called in a block moves the count on) and each holds a slot of its own: the lowest not held by one called in this
# block, so one made again takes over the slot of the one it replaces.
blocks, slots = [0], {}  # slot: (its effect, the block it was last called in)


def create(rate):
    import numpy as np
    by = max(1, int(rate // 11025))
    width, heard = int(WINDOW * rate), int(HEARD * rate) // by * by  # samples looked at for the pitch
    size = 1 << int(np.ceil(np.log2(width + heard + 8192)))  # the delay line, room for the largest blocks too
    me, slot = object(), None
    line, written, phase, ratio, want, mine = np.zeros(size, np.float32), 0, 0.0, 1.0, 1.0, blocks[0]
    note = lambda hz: 12 * np.log2(hz / 440)
    for n in (2 * (heard // by), 2 * (int(HEARD * 44100) // 4)):  # numpy's first FFT of a size is slow: here, not in the first block
        np.fft.irfft(np.fft.rfft(np.zeros(n)))

    def process(samples, amount, now):
        nonlocal written, phase, ratio, want, mine, slot
        n = len(samples)
        line[(written + np.arange(n)) % size] = samples
        written += n
        if mine == blocks[0]:  # the first effect called in this block
            blocks[0] += 1
        mine = blocks[0]
        if slot is None or slots[slot][0] is not me:  # new, or its slot taken over while it wasn't called
            slot = next(s for s in range(len(slots) + 1) if s not in slots or slots[s][1] < mine)
        slots[slot] = (me, mine)
        every = math.ceil(EVERY * rate / n)  # blocks between measurements: 4 at 128 samples, so four microphones take turns
        if blocks[0] % every == slot % every:  # where the voice is, and where it should be; between times, as it was
            hz = pitch(coarse(line[(written - heard + np.arange(heard)) % size], by), rate / by, np)
            want = 1.0
            if hz:
                sung = note(hz)
                target = round(sung)  # the nearest semitone
                if now:  # the guide over the same stretch of the song as the voice just measured: up to this block's end
                    gr = now["guide_rate"]
                    gby, end = max(1, int(gr // 11025)), now["pos"] + n / rate
                    guide = pitch(coarse(now["guide"](end - heard / rate, end, now["part"]), gby), gr / gby, np)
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

    def through(x, now, block=128, amount=1.0, mics=1):
        """x through the effect on each of `mics` microphones, as the voice mix calls them one after another in one
        block; returns the first microphone's sound and, per block, the time all of them took as a share of the block."""
        made, out, shares = [create(rate) for _ in range(mics)], [], []
        for at in range(0, len(x) - block + 1, block):
            began = time.perf_counter()
            sound = [process(x[at:at + block], amount, now) for process in made]
            shares.append((time.perf_counter() - began) / (block / rate))
            out.append(sound[0])
        return np.concatenate(out), np.array(shares)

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
    # Four microphones, all four effects together in each block (the voice mix watches each alone, so the sum is ours
    # to keep down): most blocks well under a quarter of their time, and hardly any over half.
    # At 128 samples the four take turns: never two measuring the voice in one block, even after one is made again.
    global coarse
    real, voices = coarse, []
    coarse = lambda x, by: (voices.append(blocks[0]), real(x, by))[1] if len(x) == int(HEARD * rate) // by * by else real(x, by)
    try:
        mics = [create(rate) for _ in range(4)]
        x = sung(flat)
        for k, at in enumerate(range(0, rate, 128)):
            if k == 100:
                mics[1] = create(rate)  # mic 2 switched off and on: a new one, in the slot it gave back
            for process in mics:
                process(x[at:at + 128], 1.0, None)
    finally:
        coarse = real
    assert voices and max(voices.count(b) for b in set(voices)) == 1, "two microphones measured in one block"
    del mics
    speed = []
    for block in (128, 512):
        _, shares = through(sung(flat, 4.0), song(233.08), block, mics=4)
        typical, over = float(np.median(shares)), float(np.mean(shares > 0.5))
        assert typical < 0.25 and over < 0.01, f"four microphones at {block} samples: median {typical:.0%} of a block, {over:.1%} of blocks over half"
        speed.append(f"4 mics at {block}: median {typical:.0%}, 99th {np.percentile(shares, 99):.0%}")
    print(f"ok | alone {alone - a:+.2f} | to the guide {followed - b:+.2f} | at half {half - a:+.2f} | " + " | ".join(speed))


if __name__ == "__main__":
    check()
