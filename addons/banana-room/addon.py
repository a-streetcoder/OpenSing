"""Banana room: an example of an output (opensing.output). See docs/addons.md, An output.

It plays the party's sound (the song as the TV plays it, and the singers) on another of this computer's sound devices:
speakers in another room, say. It opens that device itself with the sound library OpenSing ships (sounddevice), at the
voice mix's rate, and fills a ring that the device reads from. play() only copies into the ring, so it never waits for
the device; the device's callback only reads from it, and plays silence when the ring runs dry. The voice mix and the
device each have a clock of their own, which never quite agree, so the ring is kept near TARGET seconds full by dropping
or repeating a frame in every 128 of a block now and then, spread out. How early or late it plays is the output's Timing, in the Sound tab.

Try it:  python helper/addons.py try addons/banana-room output    (plays a chord on the speakers chosen on its card)
Check:   python addons/banana-room/addon.py                        (a pretend device: nothing is played)
"""
TARGET, SLACK, RING = 0.08, 0.02, 1.0  # seconds: how full the ring is kept, how far it may stray first, how much it holds


def usual(sd):
    """The host API whose devices are offered: WASAPI on Windows (MME is far too slow), else the usual one."""
    apis = sd.query_hostapis()
    return next((i for i, h in enumerate(apis) if h["name"] == "Windows WASAPI"), sd.default.hostapi), apis


def speakers(sd):
    """The names of this computer's output devices, in that host API."""
    api, apis = usual(sd)
    every = sd.query_devices()
    return [every[i]["name"] for i in apis[api]["devices"] if every[i]["max_output_channels"] > 0]


class Room:
    """The ring between the voice mix's thread (play) and the device's callback (pull). Only play moves `wrote` and only
    pull moves `read` (frames ever written and read), each after its copy, so neither waits for the other."""

    def __init__(self, rate, channels):
        import numpy as np
        self.np, self.channels = np, channels
        self.ring = np.zeros((int(RING * rate), 2), np.float32)
        self.wrote = self.read = 0
        self.target, self.slack = int(TARGET * rate), int(SLACK * rate)
        self.level, self.primed, self.dropped, self.short, self.fixed = float(self.target), False, 0, 0, 0
        self.stream = None

    def play(self, block):
        """On the output's thread: a (frames, 2) float32 block of the party's sound."""
        np = self.np
        fill = self.wrote - self.read
        self.level += (fill - self.level) * 0.01  # how full the ring has been lately: a device reads in bursts
        # A frame in every 128, spread across the block: enough for any drift a sound device has, at any block length.
        k = -(-len(block) // 128)
        spread = (np.arange(k) * 2 + 1) * len(block) // (2 * k)
        if self.primed and self.level > self.target + self.slack and len(block) > k:  # the device plays slower: frames less
            block, self.fixed = np.delete(block, spread, axis=0), self.fixed + k
        elif self.primed and self.level < self.target - self.slack and len(block):  # quicker: frames again
            block, self.fixed = np.insert(block, spread, block[spread], axis=0), self.fixed + k
        n, size = len(block), len(self.ring)
        if fill + n > size:  # full: the device has stopped reading. Dropped, never waited for
            self.dropped += n
            return
        at = self.wrote % size
        first = min(n, size - at)
        self.ring[at:at + first] = block[:first]
        self.ring[:n - first] = block[first:]
        self.wrote += n

    def pull(self, out):
        """The device's callback: fills out (frames, its channels) from the ring, and silence where the ring runs dry. After
        running dry it waits to be TARGET full again, so it doesn't stutter."""
        fill, frames = self.wrote - self.read, len(out)
        if not self.primed and fill < self.target:
            out[:] = 0
            return
        self.primed = True
        n, size = min(frames, fill), len(self.ring)
        at = self.read % size
        first = min(n, size - at)
        part = self.np.concatenate([self.ring[at:at + first], self.ring[:n - first]])
        out[:n] = part if self.channels == 2 else part.mean(axis=1, keepdims=True)  # one speaker: mixed down
        out[n:] = 0
        self.read += n
        if n < frames:
            self.short, self.primed = self.short + 1, False

    def close(self):
        if self.stream is not None:
            try:
                self.stream.stop()
            finally:
                self.stream.close()


def open_room(rate, name, sd):
    """Opens the device called name ("" for the usual speakers) at rate, and starts it reading a new Room."""
    api, apis = usual(sd)
    every = sd.query_devices()
    if name:
        found = [i for i in apis[api]["devices"] if every[i]["name"] == name and every[i]["max_output_channels"] > 0]
        if not found:
            raise RuntimeError(f"{name} isn't there: is it plugged in?")
        device = found[0]
    else:
        device = apis[api]["default_output_device"]
    room = Room(rate, min(2, every[device]["max_output_channels"]))
    room.stream = sd.OutputStream(device=device, samplerate=rate, channels=room.channels, dtype="float32",
                                  callback=lambda out, frames, time, status: room.pull(out),
                                  extra_settings=sd.WasapiSettings(auto_convert=True) if apis[api]["name"] == "Windows WASAPI" else None)
    try:
        room.stream.start()
    except BaseException:
        room.stream.close()  # opened but not started: let the device go
        raise
    return room


def setup(opensing):
    def found():  # the devices to choose from, asked when the card is drawn; none if the sound library can't say
        try:
            import sounddevice as sd
            return speakers(sd)
        except Exception:
            return []

    def open(rate, channels):  # in the voice mix, on the output's own thread, when it is switched on
        import sounddevice as sd
        return open_room(rate, str(opensing.settings.get("device", "")), sd)

    opensing.output("room", open, label="Another room", tip="The song and the singers on other speakers of this computer, chosen on the Banana room card.")

    def save(values):
        opensing.settings.set("device", str(values.get("device") or ""))
        return "Saved. If it is on, it opens the new speakers at once."

    usual_one = {"value": "", "label": "This computer's usual speakers"}
    opensing.card(
        note="Sends the whole bunch, the song and the singers, to other speakers of this computer. Switch it on under Outputs in the Sound tab.",
        fields=[{"name": "device", "label": "Plays on", "kind": "choice", "options": [usual_one] + [{"value": n, "label": n} for n in found()]}],
        actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
        status=lambda: {"text": f"Plays on {opensing.settings.get('device', '') or 'the usual speakers'}.", "values": {"device": opensing.settings.get("device", "")}},
    )


def check():
    """With a pretend device: nothing is opened. Silence before the ring is full and when it runs dry; play never waits,
    even when nobody reads; the ring stays near TARGET full when the device's clock runs 0.2% fast or slow; the device is
    found by its name, a mono one gets the sound mixed down, and one that isn't there says so."""
    import time
    import types
    import numpy as np
    rate = 48000
    room = Room(rate, 2)
    out = np.ones((480, 2), np.float32)
    room.pull(out)
    assert not out.any(), "silence before it has anything"
    block = np.full((128, 2), 0.5, np.float32)
    began, slowest = time.perf_counter(), 0.0
    for _ in range(1000):  # 2.7 s of sound, and nobody reading
        one = time.perf_counter()
        room.play(block)
        slowest = max(slowest, time.perf_counter() - one)
    assert room.dropped > 0 and room.wrote <= len(room.ring) and slowest < 0.01, (room.dropped, slowest)
    for _ in range(rate // 480 + 2):  # read it all, and past the end
        room.pull(out)
    assert room.short == 1 and not out.any() and not room.primed, "run dry: silence, and it waits to fill again"
    # Two clocks: the voice mix hands over 128 (or 1024) frames a block, the device reads 480 at a time, 0.2% quicker or
    # slower. Ten minutes of it, as numbers: after the first seconds the ring stays near TARGET and never runs dry.
    kept = []
    for size in (128, 1024):
        big = np.full((size, 2), 0.5, np.float32)
        for drift in (1.002, 0.998):
            room, t_play, t_pull, fills = Room(rate, 2), 0.0, 0.0, []
            while t_play < 600:
                if t_play <= t_pull:
                    room.play(big)
                    t_play += size / rate
                else:
                    room.pull(out)
                    t_pull += 480 / (rate * drift)
                    if t_pull > 10:
                        fills.append(room.wrote - room.read)
            low, high, give = min(fills) / rate, max(fills) / rate, 0.02 + size / rate
            assert room.short == 0 and TARGET - SLACK - give < low and high < TARGET + SLACK + give and room.fixed > 0, (size, drift, low, high, room.short)
            assert abs(out[0, 0] - 0.5) < 1e-6, "the sound itself"
            kept.append(f"{size}-frame blocks, device {drift - 1:+.1%}: ring {low * 1000:.0f}-{high * 1000:.0f} ms, {room.fixed} frames dropped or repeated in 10 minutes")
    # The device, chosen by name among WASAPI's (not MME's), at the voice mix's rate; a mono one; one that's gone.
    opened = []

    class Stream:
        def __init__(self, **kw):
            self.kw, self.running = kw, False
            opened.append(self)

        def start(self):
            self.running = True

        def stop(self):
            self.running = False

        def close(self):
            self.closed = True
    devices = [{"name": "Speakers", "max_output_channels": 2}, {"name": "Kitchen", "max_output_channels": 2}, {"name": "Kitchen", "max_output_channels": 1},
               {"name": "Mic", "max_output_channels": 0}]
    sd = types.SimpleNamespace(query_hostapis=lambda: [{"name": "MME", "devices": [0, 1], "default_output_device": 0},
                                                       {"name": "Windows WASAPI", "devices": [2, 3], "default_output_device": 2}],
                               query_devices=lambda: devices, default=types.SimpleNamespace(hostapi=0), OutputStream=Stream, WasapiSettings=lambda **kw: kw)
    assert speakers(sd) == ["Kitchen"], "WASAPI's, with outputs"
    room = open_room(44100.0, "Kitchen", sd)
    kw = opened[-1].kw
    assert kw["device"] == 2 and kw["samplerate"] == 44100.0 and kw["channels"] == 1 and kw["extra_settings"] == {"auto_convert": True} and opened[-1].running
    room.primed, mono = True, np.zeros((4, 1), np.float32)
    room.play(np.array([[0.2, 0.4]] * 4, np.float32))
    kw["callback"](mono, 4, None, None)
    assert np.allclose(mono, 0.3), "one speaker: both channels mixed"
    room.close()
    assert not opened[-1].running and opened[-1].closed
    open_room(48000.0, "", sd)
    assert opened[-1].kw["device"] == 2, "the usual speakers"
    try:
        open_room(48000.0, "Garden", sd)
        raise AssertionError("a device that isn't there")
    except RuntimeError as e:
        assert "isn't there" in str(e)
    # A device that opens but won't start is closed again; one whose stop() raises is closed all the same.
    Stream.start = lambda self: 1 / 0
    try:
        open_room(48000.0, "", sd)
        raise AssertionError("a device that won't start")
    except ZeroDivisionError:
        assert opened[-1].closed
    Stream.start, Stream.stop = lambda self: None, lambda self: 1 / 0
    room = open_room(48000.0, "", sd)
    try:
        room.close()
    except ZeroDivisionError:
        pass
    assert opened[-1].closed
    print("ok | " + " | ".join(kept))


if __name__ == "__main__":
    check()
