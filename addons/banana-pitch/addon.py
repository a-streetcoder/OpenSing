"""Banana pitch: an example of a listener (opensing.listener). See docs/addons.md, A listener.

While a song plays, each microphone's pitch is measured every 40 ms (autocorrelation) during the lines its singer
sings, and compared with the guide vocal's notes within 150 ms either side (the clock can be that far out), ignoring the
octave: within half a semitone is a hit. At the end of the song it says "Pitch: Ann 82, Ben 74", a score out of 100
for each microphone that sang. Microphone 1 is the first singer, 2 the second; the names are used only when the
microphones that sang are 1 to the number of singers, else "Pitch: Mic 1: 82, Mic 2: 74". All its pitch code is here, in its folder.

Try it:  python helper/addons.py try addons/banana-pitch listener
Check:   python addons/banana-pitch/addon.py
"""
FRAME = 0.04  # seconds of sound in each pitch measured
STEP = 0.02  # the guide's notes are measured this often
SLACK = 0.15  # seconds either side of a moment where the guide's notes count, as the clock may be that far out
CLOSE = 0.5  # semitones from the guide's note that still count as a hit
ENOUGH = 25  # notes measured on a microphone (a second of singing) before it counts as one that sang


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
    bend = 0.5 * (a - c) / (a - 2 * b + c) if a - 2 * b + c else 0.0  # between two samples, from the peak's shape
    return rate / (lag + bend)


def create(rate, song):
    import numpy as np
    lines, singers = song["lines"], song["singers"]
    duet = any("who" in line for line in lines)
    grid = int((max([line["e"] for line in lines] + [0]) + 1) / STEP) + 1
    size, guide_rate = int(FRAME * rate), song["guide_rate"]
    note = lambda hz: 12 * np.log2(hz / 440)
    apart = lambda a, b: abs((a - b + 6) % 12 - 6)  # semitones between two notes, whatever their octaves
    masks, batches, total, hits = {}, {}, {}, {}
    buf, start = None, 0.0

    def sung(k):
        """Where microphone k's singer sings, on the STEP grid, SLACK either side. In a duet, microphone 1 has singer 1's
        lines and those for both, microphone 2 singer 2's and those for both; other microphones, every line."""
        mask = np.zeros(grid, bool)
        for line in lines:
            if duet and k < 2 and line.get("who") in (0, 1) and line["who"] != k:
                continue
            mask[max(0, int((line["t"] - SLACK) / STEP)):int((line["e"] + SLACK) / STEP) + 1] = True
        return mask

    def guided(part, at):
        """The guide's notes within SLACK of at, measured a second at a time and kept."""
        found = []
        for i in range(max(0, int((at - SLACK) / STEP)), int((at + SLACK) / STEP) + 1):
            second, j = divmod(i, 50)
            if (part, second) not in batches:
                sound = song["guide"](second, second + 1 + FRAME, part)
                every = [pitch(sound[int(s * STEP * guide_rate):int(s * STEP * guide_rate) + int(FRAME * guide_rate)], guide_rate, np) for s in range(50)]
                batches[(part, second)] = [None if hz is None else note(hz) for hz in every]
            if batches[(part, second)][j] is not None:
                found.append(batches[(part, second)][j])
        return found

    def judge(frame, at):
        i = int(round(at / STEP))
        for k in range(frame.shape[1]):
            if k not in masks:
                masks[k] = sung(k)
            if not 0 <= i < grid or not masks[k][i]:
                continue
            hz = pitch(frame[:, k], rate, np)
            want = guided(k if duet and k < 2 else None, at) if hz else []
            if want:
                total[k] = total.get(k, 0) + 1
                hits[k] = hits.get(k, 0) + (min(apart(note(hz), g) for g in want) <= CLOSE)

    def hear(mics, pos):
        nonlocal buf, start
        if pos is None:  # paused
            buf = None
            return
        if buf is not None and abs(start + len(buf) / rate - pos) > 0.05:  # a seek, or blocks it missed
            buf = None
        buf, start = (mics, pos) if buf is None else (np.concatenate([buf, mics]), start)
        while len(buf) >= size:
            frame, at = buf[:size], start
            buf, start = buf[size:], start + size / rate
            judge(frame, at)

    def done():
        sang = [k for k in sorted(total) if total[k] >= ENOUGH]
        if not sang:
            return None
        scores = [round(100 * hits[k] / total[k]) for k in sang]
        if singers and sang == list(range(len(singers))):  # microphones 1, 2... sang, one for each singer, in order
            return "Pitch: " + ", ".join(f"{name} {score}" for name, score in zip(singers, scores))
        return "Pitch: " + ", ".join(f"Mic {k + 1}: {score}" for k, score in zip(sang, scores))

    return {"hear": hear, "done": done}


def setup(opensing):
    opensing.listener("banana-pitch", create, label="Banana pitch",
                      tip="Checks each singer's notes against the guide voice, and shows a score on the TV at the end of the song.")
    opensing.host_card("Banana pitch", note="The last song's pitch scores. Switch it on under Listeners in the Sound tab.")


def check():
    """A melody sung with the guide scores high, even a little late or an octave down; a semitone off scores low. A duet's
    microphones are each judged on their own singer's lines. Names only when as many microphones sang as there are singers."""
    import numpy as np
    rate, guide_rate = 48000, 44100
    # A, C, E, G, a note every half second: a semitone off any of them is none of the others
    tune = lambda t: np.select([t % 2 < 0.5, t % 2 < 1, t % 2 < 1.5], [220.0, 261.63, 329.63], 196.0)

    def voice(t, hz):
        phase = 2 * np.pi * np.cumsum(hz) / (len(t) / (t[-1] - t[0] + 1 / len(t)))
        return (0.3 * sum(np.sin(n * phase) / n for n in (1, 2, 3))).astype(np.float32)

    def guide_of(tracks):  # as OpenSing gives it: silence outside the track, a duet's own part where there is one
        def guide(start, end, part=None):
            track = tracks.get(part, tracks[None])
            a, n = int(round(start * guide_rate)), int(round((end - start) * guide_rate))
            out = np.zeros(n, np.float32)
            got = track[max(0, a):max(0, a + n)]
            out[max(0, -a):max(0, -a) + len(got)] = got
            return out
        return guide

    g = np.arange(guide_rate * 6) / guide_rate
    lead = voice(g, tune(g))

    def scored(mics, singers=("Ann",), lines=None, tracks=None, pause=False):
        ear = create(rate, {"lines": lines or [{"t": 0.0, "e": 6.0}], "singers": list(singers), "guide_rate": guide_rate,
                            "guide": guide_of(tracks or {None: lead})})
        for at in range(0, len(mics) - 480 + 1, 480):
            ear["hear"](mics[at:at + 480], None if pause else at / rate)
        return ear["done"]()

    t = np.arange(rate * 6) / rate
    late = voice(t, tune(t - 0.1))  # sung 100 ms behind the guide
    right, off, low = scored(late[:, None]), scored(voice(t, tune(t) * 2 ** (1 / 12))[:, None]), scored(voice(t, tune(t) / 2)[:, None])
    score = lambda said: int(said.rsplit(" ", 1)[1])
    assert right.startswith("Pitch: Ann ") and score(right) >= 80, right
    assert score(off) <= 20, off
    assert score(low) >= 80, low
    assert scored(np.zeros((rate * 6, 1), np.float32)) is None and scored(late[:, None], pause=True) is None, "silence, or paused, says nothing"
    two = scored(np.stack([late, voice(t, tune(t) * 2 ** (1 / 12))], axis=1))
    assert two.startswith("Pitch: Mic 1: ") and ", Mic 2: " in two and score(two) <= 20, two
    quiet = np.zeros(len(t), np.float32)
    later = scored(np.stack([quiet, late, late], axis=1), singers=("Ann", "Ben"))
    assert later.startswith("Pitch: Mic 2: ") and ", Mic 3: " in later, f"two singers on microphones 2 and 3 aren't named: {later}"
    # A duet: singer 1 alone for three seconds, then singer 2. Each microphone sings its own part all through; only its
    # own lines count, against its own part of the guide.
    hi = voice(g, np.full(len(g), 330.0))
    both = scored(np.stack([voice(t, np.full(len(t), 220.0)), voice(t, np.full(len(t), 330.0))], axis=1), singers=("Ann", "Ben"),
                  lines=[{"t": 0.0, "e": 3.0, "who": 0}, {"t": 3.0, "e": 6.0, "who": 1}],
                  tracks={None: lead, 0: np.where(g < 3, voice(g, np.full(len(g), 220.0)), 0), 1: np.where(g >= 3, hi, 0)})
    assert both.startswith("Pitch: Ann ") and ", Ben " in both and all(int(x.rsplit(" ", 1)[1]) >= 80 for x in both[7:].split(", ")), both
    print("ok", right, off, low, both, sep=" | ")


if __name__ == "__main__":
    check()
