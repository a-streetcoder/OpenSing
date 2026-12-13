"""The voice mix: this computer's microphones, mixed and played with the song with as little delay as it can.

A browser passes a voice through about 60 ms late (measured 2026-12-06), which sounds like an echo, so the helper
starts this as its own small program and it talks to the sound card directly:
- a sound card with an ASIO driver (most audio interfaces, on Windows): about 10 ms, set by the card's buffer size;
- a Mac with a USB sound card: Core Audio, under 10 ms. The built-in microphone alone takes about 50 ms;
- Windows without an ASIO driver: WASAPI, which is no quicker than the browser. A click through the speakers came
  back 71 ms later (a USB microphone and the motherboard's output, 2026-12-06; miniaudio's low-latency shared mode
  was no better). The tab says so.
Bluetooth is always too late to sing with.

Admin's Sound tab sends the settings to http://127.0.0.1:8791 and remembers them; this program keeps none.
The first four inputs of the card are one microphone each, with a volume, a mute, and its own amount of each effect:
reverb (a hall), echo (the words repeat), retro (an old radio), bass and treble.
Each answer also carries how loud every input has been since the last one, so the tab can show which input a
microphone is on.

Add-ons may bring more effects (addons.py: opensing.effect). Each gets a slider on every microphone, and is switched
off for the rest of the run if it fails or is too slow for live sound. An add-on may also bring an effect on the whole
mix (opensing.mix_effect): the host picks one, with a slider, and it runs on all the voices together, after each
microphone's own effects, watched the same way.

An add-on may also open a sound device itself, one the sound library can't (opensing.driver): it is listed with the
cards, and when it is chosen its stream is used in place of the sound library's, with the same callback. It is watched
like a card (Driven): one that fails, hangs or stops calling back gets the same message a card would.

Check the echo:  python voice.py --check
"""
import contextlib
import json
import logging
import os
import queue
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

PORT = int(os.environ.get("OPENSING_VOICE_PORT", 8791))  # another port is for tests

os.environ["SD_ENABLE_ASIO"] = "1"  # must be set before sounddevice loads
try:
    import numpy as np
    import sounddevice as sd
    from scipy.signal import butter, lfilter
    missing = ""
except Exception as e:  # not installed: the tab says so
    np = sd = None
    missing = str(e)

MICS = 4
PRESETS = {}  # add-ons' ready-made mixes, for the Sound tab's list
# Each from 0 to 1. Bass and treble are flat at a half; mute is on above 0.
START = {"mic": 0.8, "rev": 0.2, "echo": 0.15, "retro": 0.0, "bass": 0.5, "treble": 0.5, "mute": 0.0}
levels = {f"{name}{k}": v for k in range(1, MICS + 1) for name, v in START.items()} | {"whole": 0.5}  # whole: the mix effect's slider
stream = opened = None
count, peaks = 0, [0.0] * MICS
extras, broken = [], {}  # add-ons' effects, and why any of them was switched off since they were last loaded
added = []  # those effects for each microphone that is on: added[microphone] = [Extra, ...]
mixes, picked, whole = [], "", None  # add-ons' effects on the whole mix, the one the host picked, and it running
heard_whole = False  # the whole-mix effect's amount in the last block, or False when it wasn't heard
picking, chosen = threading.Lock(), 0  # chosen counts the picks, so a slow create() for an older one is dropped
layouts, layout = [], None  # what add-ons know about sound cards, and the plan for the card that is open
drivers = {}  # sound devices add-ons open themselves, by name
STALL = 2.0  # seconds without a block from a driver before it counts as stopped, as a card that stopped would
OPENING = 5.0  # seconds a driver may take to open, start or close
seen, left, leaving = {}, "", threading.Lock()  # the cards last listed; what went wrong closing a driver, for the next answer
working = None  # the card open now, and the settings it opened with, to go back to if another won't start
BOOT = os.urandom(8).hex()  # in every answer: a new one tells the Sound tab the helper started again


def keep(problem):
    """Keeps what went wrong closing a driver, for the next answer to say."""
    global left
    if problem:
        with leaving:
            left = problem


def plan(name, ins, outs, api):
    """Which of a card's inputs are microphones, which outputs the voices go to, and how to open it. An add-on that
    knows the card says (addons.py: opensing.sound_card); otherwise its first four inputs and first two outputs.
    Channel numbers here count from 0. A layout that asks for a channel the card hasn't got is left unused."""
    usual = [("low", 0)] if api == "ASIO" else [(0.0, 128), (0.0, 128), ("low", 0)]
    found = {"inputs": list(range(min(MICS, ins))), "outputs": [0, 1][:max(1, min(2, outs))], "tries": usual, "rates": [], "from": "", "problem": ""}
    known = next((c for c in layouts if c["match"] in name.lower()), None)
    if not known:
        return found
    want_in = [n - 1 for n in known["inputs"]] or found["inputs"]
    want_out = [n - 1 for n in known["outputs"]] or found["outputs"]
    if min(want_in + want_out) < 0 or max(want_in) >= ins or max(want_out) >= outs:
        return {**found, "problem": f"{known['from']} describes a card with more inputs or outputs than this one has, so its layout isn't used"}
    first = [(known["latency"] if known["latency"] is not None else usual[0][0], known["blocksize"] if known["blocksize"] is not None else usual[0][1])] \
        if known["latency"] is not None or known["blocksize"] is not None else []
    return {"inputs": want_in[:MICS], "outputs": want_out, "tries": first + usual, "rates": [float(known["rate"])] if known["rate"] else [],
            "from": known["from"], "problem": ""}


def load_extras():
    """Add-ons' effects and presets. An add-on that can't be loaded here is left out; the voices carry on."""
    global extras, added, layouts, mixes, broken, drivers
    try:
        import addons
        addons.reload()
        layouts = addons.sound_cards()  # used the next time the microphones are turned on
        drivers = addons.drivers()  # listed at the next look; one in use carries on until the microphones are turned off
        # Each effect comes with its load's own record of failures: one of the last load that fails late marks
        # that record, not the one loaded now.
        broken = {}
        extras, mixes = [{**e, "broken": broken} for e in addons.effects()], [{**e, "broken": broken} for e in addons.effects(mix=True)]
        for e in extras:
            for k in range(1, MICS + 1):
                levels.setdefault(f"{e['id']}{k}", 0.0)
        if stream:  # the microphones are on: each gets the effects as they are now, and the singing carries on
            added = [[Extra(e, stream.samplerate) for e in extras] for _ in range(count)]
        pick()
        return addons.presets()
    except Exception as e:
        logging.warning("The voice mix couldn't load the add-ons: %s", e)
        return {}


def watch_extras():
    """While someone builds an effect, or changes one's settings: when an add-on's files or saved settings change,
    the effects are made again from them, without the microphones going off."""
    global PRESETS
    import addons
    seen = addons.signature(settings=True)
    while True:
        time.sleep(1)
        try:
            now = addons.signature(settings=True)
            if now != seen:
                seen = now
                PRESETS = load_extras()
        except Exception as e:
            logging.warning("The voice mix couldn't look at the add-ons: %s", e)


class Extra:
    """One add-on effect on one microphone. It is watched: a failure, a wrong answer, or taking more than half the
    time a block lasts ten times over, and the effect is off for every microphone until OpenSing starts again."""

    def __init__(self, effect, rate):
        self.id, self.rate, self.slow, self.did, self.broken = effect["id"], rate, 0, 0.0, effect["broken"]  # its load's
        try:
            self.process = effect["create"](rate)
        except Exception as e:
            self.process = None
            self.broken[self.id] = f"it didn't start: {e}"[:150]

    def __call__(self, x, amount):
        broken = self.broken
        if self.id in broken or not self.process:
            return x
        began = time.perf_counter()
        try:  # it is given a copy, so one that changes the block and then fails leaves the voice as it was
            y = np.asarray(self.process(x.copy(), amount), np.float32)
            if y.shape != x.shape or not np.isfinite(y).all():
                raise ValueError("it must return as many samples as it was given, all of them numbers")
        except Exception as e:
            broken[self.id] = f"it failed: {e}"[:150]
            return x
        self.slow = self.slow + 1 if time.perf_counter() - began > 0.5 * len(x) / self.rate else 0
        heard = float(np.abs(x).max())
        if heard > 0.003:  # how much of the voice it changed, for the Sound tab to show that it is working
            self.did = max(self.did, float(np.abs(y - x).max()) / heard)
        if self.slow >= 10:
            broken[self.id] = "it is too slow for live sound"
            return x
        return y


def pick(id=None):
    """Starts the whole-mix effect the host picked ("" for none; None for the one picked already, as add-ons change),
    while the microphones are on. One no add-on brings any more is none. Only the newest pick is kept: one whose
    create() finishes after the host chose another is dropped."""
    global picked, whole, chosen
    with picking:
        e = next((e for e in mixes if e["id"] == (picked if id is None else id)), None)
        picked, chosen = e["id"] if e else "", chosen + 1
        mine = chosen
    made = Extra(e, stream.samplerate) if e and stream else None  # outside the lock: create() may be slow
    with picking:
        if mine == chosen:
            whole = made


def mixed(voice):
    """All the voices together, through the whole-mix effect if one is picked and turned up. Watched like the others:
    one that fails or is too slow gives the voices back as they were."""
    global heard_whole
    effect, amount = whole, levels["whole"]  # once: a change at this moment is for the next block, not half of this one
    on = bool(effect and amount)
    if not on and not (heard_whole and effect):
        heard_whole = False
        return voice
    out = effect(voice, amount or heard_whole)  # fading out: at the last amount it had, as 0 isn't one it takes
    if on != bool(heard_whole) and out is not voice:  # turned up from zero or down to it: faded across this block, as a jump would click
        fade = np.linspace(0, 1, len(voice), dtype=np.float32)
        out = voice + (out - voice) * (fade if on else 1 - fade)
    heard_whole = amount if on else False
    return out


def listed(effects):
    """Effects as the Sound tab gets them: with why any was switched off."""
    return [{"id": e["id"], "label": e["label"], "tip": e["tip"], "error": e["broken"].get(e["id"], "")} for e in effects]


def cards(again=False):
    """The choices, as name: (input, output, the way to reach them). Sound cards with an ASIO driver come first: they are the
    quickest, and play through their own outputs. Every other microphone plays through the usual speakers. again: look
    afresh, for cards plugged in since (not possible while one is in use). Add-ons' drivers are listed too, even when the
    sound library can't list anything; one takes the place of a card with its name."""
    global seen
    if any(lane.busy() for lane in lanes.values()):  # a driver still at work may be inside the sound library: leave it be
        return seen | {name: (None, None, "driver") for name in drivers}
    found = {}
    try:
        if again:
            sd._terminate()
            sd._initialize()
        apis, every = sd.query_hostapis(), sd.query_devices()
        for i, d in enumerate(every):
            if apis[d["hostapi"]]["name"] == "ASIO" and d["max_input_channels"] and d["max_output_channels"] >= 2:
                found[d["name"]] = (i, i, "ASIO")
        usual = next((h for h in apis if h["name"] == "Windows WASAPI"), apis[sd.default.hostapi])  # not MME: far too slow
        if usual["default_output_device"] >= 0:
            for i in usual["devices"]:
                if every[i]["max_input_channels"]:
                    found.setdefault(every[i]["name"], (i, usual["default_output_device"], usual["name"]))
    except Exception as e:
        if not drivers:
            raise
        logging.warning("The sound library couldn't list the sound cards: %s", e)
    seen = found
    return found | {name: (None, None, "driver") for name in drivers}


class LaneTimeout(Exception):
    """A driver's lane didn't answer in time: the driver may still be at work there."""


class Lane:
    """One driver's own thread, kept for the run. Its open, start and close take turns there, so a close waits for a start
    still under way, and a driver that hangs holds up only itself: the voice mix waits OPENING seconds, then carries on."""

    def __init__(self):
        self.jobs, self.last, self.lock = queue.Queue(), None, threading.Lock()
        threading.Thread(target=self.work, daemon=True).start()

    def work(self):
        while True:
            job, done = self.jobs.get()
            try:
                done["value"] = job()
            except BaseException as e:  # whatever the driver raises, this thread carries on
                done["error"] = e if isinstance(e, Exception) else RuntimeError(f"it raised {type(e).__name__}")
            with self.lock:
                gone = done.get("gone")
                if not gone:
                    done["ready"].set()
            if gone:  # nobody waits for it any more: what went wrong is kept before the lane counts as free
                if "error" in done and done["late"]:
                    with contextlib.suppress(Exception):
                        done["late"](done["error"])
                done["ready"].set()

    def busy(self):
        return self.last is not None and not self.last["ready"].is_set()

    def call(self, job, wait=True, late=None):
        """job's answer, waiting OPENING seconds at most (or not at all). late(error): told if it fails after that."""
        self.last = done = {"ready": threading.Event(), "late": late}
        self.jobs.put((job, done))
        if not wait or not done["ready"].wait(OPENING):
            with self.lock:
                if not done["ready"].is_set():
                    done["gone"] = True
                    if wait:
                        raise LaneTimeout("it took too long to answer")
                    return None
        if "error" in done:
            raise done["error"]
        return done.get("value")


lanes = {}  # each driver's Lane, by its name


class WontStart(RuntimeError):
    """A card that refused every rate and buffer size tried, or a driver that raised (not one whose lane didn't answer)."""


class Driven:
    """An add-on's driver (addons.py: opensing.driver) in place of the sound library's stream, with the same callback. Only
    its open, start and close are called, on its Lane; the rest is ours. Once started, a block must be mixed every STALL
    seconds, or it is no longer active and the voice mix says the card stopped; a block that fails says why."""

    def __init__(self, driver, play):
        self.name, self.play, self.own, self.last, self.why, self.retired = driver["name"], play, None, None, "", False
        if self.name not in lanes:
            lanes[self.name] = Lane()
        self.lane = lanes[self.name]

        def opening():  # on the lane: what the driver's stream says about itself is read there too
            self.own = driver["open"](self.block)
            latency = getattr(self.own, "latency", None)
            return float(self.own.samplerate), None if latency is None else float(latency)
        try:
            self.samplerate, self.latency = self.lane.call(opening)
            if not 8000 <= self.samplerate <= 384000:
                raise ValueError(f"its samplerate must be 8000 to 384000 Hz, not {self.samplerate:g}")
            if self.latency is not None and not 0 <= self.latency <= 1:
                raise ValueError("its latency must be seconds, from 0 to 1")
        except Exception as e:
            close = self.close()  # one that opens late is closed when it does
            raise (RuntimeError if isinstance(e, LaneTimeout) else WontStart)(f"{self.name} didn't start: {e}" + (f". {close}" if close else "")) from e

    def block(self, heard, out, *rest):
        if not self.retired and not self.why:
            try:
                self.play(heard, out, *rest)
                if not self.retired:  # closed meanwhile: silence, below
                    self.last = time.monotonic()
                    return
            except Exception as e:
                self.why = f"its sound failed: {e}"[:150]
        with contextlib.suppress(Exception):  # closed, or failed: silence
            out[:] = 0

    def start(self):
        try:
            self.lane.call(lambda: self.own.start())
        except Exception as e:  # the voice mix closes it, as it does a card that won't start
            raise (RuntimeError if isinstance(e, LaneTimeout) else WontStart)(f"{self.name} didn't start: {e}") from e
        self.last = time.monotonic()  # the wait for its first block starts now

    @property
    def active(self):
        return not self.retired and not self.why and self.last is not None and time.monotonic() - self.last < STALL

    def close(self):
        """Stops the voices reaching it at once, and closes it on its lane, after whatever is still under way there.
        Returns what went wrong, for the Sound tab, or ""."""
        self.retired = True
        stuck = self.lane.busy()
        try:
            self.lane.call(lambda: self.own is None or self.own.close(), wait=not stuck,
                           late=lambda e: keep(f"{self.name} didn't close: {e}."))  # after its answer: the next one says so
        except Exception as e:
            logging.warning("%s didn't close: %s", self.name, e)
            return f"{self.name} didn't close: {e}."
        return f"{self.name} is still busy, and is closed once it answers." if stuck else ""


class Hall:
    """Reverb: a small hall (Schroeder's: four echoes side by side, then two that smear them). Every delay is longer than
    the piece it works on, so numpy does a whole piece at once."""

    def __init__(self, rate):
        size = lambda n: int(n * rate / 44100)
        self.combs = [[np.zeros(size(n), np.float32), 0] for n in (1116, 1188, 1277, 1356)]
        self.passes = [[np.zeros(size(n), np.float32), 0] for n in (556, 441)]
        self.piece = size(441)

    def __call__(self, x):
        out = np.empty_like(x)
        for a in range(0, len(x), self.piece):
            part = x[a:a + self.piece]
            y = np.zeros_like(part)
            for line in self.combs:
                at = (line[1] + np.arange(len(part))) % len(line[0])
                old = line[0][at]
                line[0][at] = part + old * 0.84
                line[1] = (line[1] + len(part)) % len(line[0])
                y += old
            y *= 0.25
            for line in self.passes:
                at = (line[1] + np.arange(len(part))) % len(line[0])
                old = line[0][at]
                line[0][at] = y + old * 0.5
                line[1] = (line[1] + len(part)) % len(line[0])
                y = old - y
            out[a:a + self.piece] = y
        return out


class Repeat:
    """Echo: the voice again a fifth of a second later, and again, quieter each time."""

    def __init__(self, rate):
        self.line, self.at = np.zeros(int(rate * 0.22), np.float32), 0

    def __call__(self, x):
        out = np.empty_like(x)
        for a in range(0, len(x), len(self.line)):
            part = x[a:a + len(self.line)]
            at = (self.at + np.arange(len(part))) % len(self.line)
            old = self.line[at]
            self.line[at] = part + old * 0.45
            self.at = (self.at + len(part)) % len(self.line)
            out[a:a + len(part)] = old
        return out


class Tone:
    """Bass or treble for one microphone: up to 12 dB more or less below 200 Hz, or above 4 kHz (a shelving filter,
    from Robert Bristow-Johnson's Audio EQ Cookbook). It keeps its place between pieces, so there are no clicks."""

    def __init__(self, rate, treble):
        self.rate, self.treble, self.amount, self.zi = rate, treble, None, np.zeros(2)

    def __call__(self, x, amount):
        if amount == 0.5:
            return x
        if amount != self.amount:
            self.amount = amount
            A = 10 ** ((amount - 0.5) * 24 / 40)
            w = 2 * np.pi * (4000 if self.treble else 200) / self.rate
            cos, alpha, sign = np.cos(w), np.sin(w) / 2 * np.sqrt(2), 1 if self.treble else -1
            beta = 2 * np.sqrt(A) * alpha
            b = [A * ((A + 1) + sign * (A - 1) * cos + beta), -sign * 2 * A * ((A - 1) + sign * (A + 1) * cos), A * ((A + 1) + sign * (A - 1) * cos - beta)]
            a = [(A + 1) - sign * (A - 1) * cos + beta, sign * 2 * ((A - 1) - sign * (A + 1) * cos), (A + 1) - sign * (A - 1) * cos - beta]
            self.b, self.a = np.array(b) / a[0], np.array(a) / a[0]
        y, self.zi = lfilter(self.b, self.a, x, zi=self.zi)
        return y.astype(np.float32)


class Radio:
    """Retro: only the middle of the voice, pushed until it crackles a little, like an old radio or a telephone."""

    def __init__(self, rate):
        self.b, self.a = butter(2, [500, 3000], btype="band", fs=rate)
        self.zi = np.zeros(max(len(self.a), len(self.b)) - 1)

    def __call__(self, x):
        y, self.zi = lfilter(self.b, self.a, x, zi=self.zi)
        return (np.tanh(y * 4) * 0.7).astype(np.float32)


def close():
    """Turns the microphones off. Returns what went wrong closing an add-on's driver, for the Sound tab, or ""."""
    global stream, opened, count
    problem = stream.close() if stream else None
    stream = opened = None
    count = 0
    return problem or ""


def open_card(name, card, kept=None):
    """kept: the rate, latency and buffer size it opened with before, to open it with those only."""
    global stream, opened, working
    close()
    mic, speakers, api = card
    global count, added, layout
    driver = drivers[name] if api == "driver" else None
    layout = plan(name, driver["inputs"], driver["outputs"], api) if driver else \
        plan(name, sd.query_devices(mic)["max_input_channels"], sd.query_devices(speakers)["max_output_channels"], api)
    ins, outs = layout["inputs"], layout["outputs"]
    count = len(ins)
    mics, hall, repeat, tones, radios = count, None, None, None, None

    def play(heard, out, frames, time, status):
        get = lambda name: np.array([levels[f"{name}{k + 1}"] for k in range(mics)], np.float32)
        vol, retro = get("mic") * (get("mute") == 0), get("retro")
        clean = np.empty((frames, mics), np.float32)
        for k in range(mics):
            x = heard[:, ins[k]]
            peaks[k] = max(peaks[k], float(np.abs(x).max()))
            if retro[k]:
                x = x * (1 - retro[k]) + radios[k](x) * retro[k]
            x = tones[k][1](tones[k][0](x, levels[f"bass{k + 1}"]), levels[f"treble{k + 1}"])
            for extra in (added[k] if k < len(added) else ()):  # add-ons' effects, each with its own slider
                amount = levels[f"{extra.id}{k + 1}"]
                if amount:
                    x = extra(x, amount)
            clean[:, k] = x
        # One hall and one echo for everyone. Each microphone sends them its share.
        voice = mixed(clean @ vol + hall(clean @ (vol * get("rev"))) + repeat(clean @ (vol * get("echo"))))
        out[:] = 0
        out[:, outs] = np.clip(voice, -1, 1)[:, None]  # the same in each of the outputs the voices go to

    def ready():  # the effects, at the rate it opened at, before it starts
        nonlocal hall, repeat, tones, radios
        global added
        hall, repeat = Hall(stream.samplerate), Repeat(stream.samplerate)
        tones = [(Tone(stream.samplerate, False), Tone(stream.samplerate, True)) for _ in range(mics)]
        radios = [Radio(stream.samplerate) for _ in range(mics)]
        added = [[Extra(e, stream.samplerate) for e in extras] for _ in range(mics)]
        pick()

    if driver:  # the add-on opens it, at the rate it chooses
        stream = Driven(driver, play)
        marked = set(broken)
        try:
            ready()
            stream.start()
        except Exception:
            for fx in set(broken) - marked:  # as for a card: an effect that failed here may work on the next one opened
                broken.pop(fx, None)
            raise
    else:
        tries = layout["tries"]
        # The rate the card says it uses, then the two usual ones: a virtual card (Voicemeeter) named one it refused.
        rates = list(dict.fromkeys(layout["rates"] + [sd.query_devices(speakers)["default_samplerate"], 48000.0, 44100.0]))
        problem = None
        # Opening and starting can each fail (a card's driver may refuse only at the start): either way, the next is tried.
        for kept in [kept] if kept else [(r, *t) for r in rates for t in tries]:
            rate, latency, pieces = kept
            try:
                stream = sd.Stream(device=(mic, speakers), samplerate=rate, channels=(max(ins) + 1, max(outs) + 1), dtype="float32",
                                   latency=latency, blocksize=pieces, callback=play,
                                   extra_settings=sd.WasapiSettings(auto_convert=True) if api == "Windows WASAPI" else None)
            except sd.PortAudioError as e:
                problem = problem or e
                continue
            marked = set(broken)
            try:
                ready()
                stream.start()
                break
            except sd.PortAudioError as e:
                problem = problem or e
                with contextlib.suppress(Exception):
                    stream.close()
                stream = None
                for fx in set(broken) - marked:  # an effect that failed at this rate may work at the next
                    broken.pop(fx, None)
        else:
            raise WontStart(f"{name} wouldn't start ({problem}).")
    opened, working = name, (name, card, None if driver else kept)


def apply(want):
    """Makes the sound match the settings that were sent, and says how things are. Without "on", nothing opens or
    closes: a page asks that way when it loads."""
    if sd is None:
        return {"error": f"The sound library is missing ({missing}).", "boot": BOOT}
    for k in levels:
        if k in want:
            levels[k] = max(0.0, min(1.0, float(want[k]) / 100))
    error, found = None, {}
    def said(*parts):  # what went wrong, each thing in turn
        parts = [p for p in parts if p]
        return " ".join(p if p.endswith(".") or p is parts[-1] else p + "." for p in parts) or None
    try:
        if "whole_fx" in want and want["whole_fx"] != picked:
            pick(str(want["whole_fx"] or ""))
        if stream and not stream.active:  # the card was unplugged, or the sound failed
            why = getattr(stream, "why", "")  # an add-on's driver says why
            error = said(f"The sound card stopped{': ' + why if why else ''}. Turn the microphones on again.", close())
        found = cards(again=not stream)
        back = working if stream else None  # the card that is working, if another won't start
        if "on" in want:
            if not want["on"]:
                error = said(error, close())
            elif not found:
                raise RuntimeError("No microphone found.")
            else:
                name = want.get("device") if want.get("device") in found else next(iter(found))
                busy = lambda: next((n for n, lane in lanes.items() if lane.busy()), None)
                if name != opened and not busy():
                    error = said(error, close())  # the device switched from: told in this answer if it didn't close
                if name != opened and busy():  # a driver at work may be inside the sound library: nothing opens until it is done
                    error = said(error, f"{busy()} is still busy. Try again in a moment.")
                elif name != opened:
                    try:
                        open_card(name, found[name])
                    except WontStart as e:  # closed first: a driver may then still be busy, and nothing opens until it is done
                        error = said(error, str(e), close())
                        if back and not busy():
                            try:
                                open_card(*back)
                                error = said(error, f"The microphones are back on {back[0]}.")
                            except Exception as again:
                                error = said(error, f"{back[0]} didn't open again either: {again}", close())
    except Exception as e:  # the cards found are still listed, so another can be chosen
        error = said(error, str(e), close())
    global left
    with leaving:
        error, left = said(error, left), ""
    heard = [round(p, 3) for p in peaks[:count]]
    peaks[:] = [0.0] * MICS
    doing = {}  # for each add-on effect that is on: the most it has changed a voice since the last answer
    for k, mine in enumerate(added if stream else []):
        for extra in mine:
            if levels[f"{extra.id}{k + 1}"]:
                doing[f"{extra.id}{k + 1}"], extra.did = round(extra.did, 2), 0.0
    effect = whole
    if effect and levels["whole"]:
        doing["whole"], effect.did = round(effect.did, 2), 0.0
    return {"boot": BOOT, "devices": list(found), "on": bool(stream), "device": opened, "error": error, "mics": count, "peaks": heard,
            "ms": None if not stream or stream.latency is None else round(float(np.sum(stream.latency)) * 1000),  # None: not known
            "effects": listed(extras),
            "presets": PRESETS, "doing": doing, "whole_fx": picked,
            "mixes": listed(mixes),
            # Which inputs are the microphones and where the voices go, counted from 1, and the add-on that said so.
            "layout": {"inputs": [n + 1 for n in layout["inputs"]], "outputs": [n + 1 for n in layout["outputs"]], "from": layout["from"],
                       "problem": layout["problem"]} if stream and layout else None,
            **{k: round(v * 100) for k, v in levels.items()}}


class Page(BaseHTTPRequestHandler):
    timeout = 5  # requests are answered one at a time, so a browser's idle connection mustn't hold up the next

    # Only admin on this computer may ask: another website open in a browser here must not turn the microphones on.
    def local(self):
        return urlparse(self.headers.get("Origin", "")).hostname in ("localhost", "127.0.0.1")

    def answer(self, code, body=None):
        self.send_response(code)
        if self.local():
            self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        if body is not None:
            self.wfile.write(json.dumps(body).encode())

    def do_OPTIONS(self):
        self.answer(204)

    def do_POST(self):
        if not self.local():
            return self.answer(403)
        try:
            want = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            self.answer(200, apply(want if isinstance(want, dict) else {}))
        except ValueError:
            self.answer(400)

    def log_message(self, *a):
        pass


def demo():
    """The hall keeps its length, starts silent and rings on, fading. The echo repeats 0.22 s later, quieter each
    time. Bass and treble leave a flat setting alone, and turned up make their own range louder, not the other.
    The radio keeps the middle of a voice and drops the bass."""
    global broken, Extra
    rate = 48000
    click = np.zeros(4800, np.float32)
    click[0] = 1
    e = Hall(rate)
    first, later = e(click), e(np.zeros(rate, np.float32))
    assert first.shape == click.shape and abs(first[:1000]).max() == 0 and abs(first).max() > 0
    assert 0 < abs(later[-4800:]).max() < abs(later[:4800]).max() < 1
    again = Repeat(rate)(np.concatenate([click, np.zeros(rate, np.float32)]))
    assert again[0] == 0 and again[10560] == 1 and abs(again[21120] - 0.45) < 1e-6
    t = np.arange(rate) / rate
    low, high = np.sin(2 * np.pi * 80 * t).astype(np.float32), np.sin(2 * np.pi * 8000 * t).astype(np.float32)
    loud = lambda x: float(np.sqrt(np.mean(x[rate // 2:] ** 2)))
    assert Tone(rate, False)(low, 0.5) is low
    assert loud(Tone(rate, False)(low, 1.0)) > 3 * loud(low) and abs(loud(Tone(rate, False)(high, 1.0)) - loud(high)) < 0.05
    assert loud(Tone(rate, True)(high, 1.0)) > 3 * loud(high) and abs(loud(Tone(rate, True)(low, 1.0)) - loud(low)) < 0.05
    assert loud(Tone(rate, True)(high, 0.0)) < loud(high) / 3
    mid = np.sin(2 * np.pi * 1200 * t).astype(np.float32) * 0.1
    assert loud(Radio(rate)(mid)) > loud(mid) and loud(Radio(rate)(low * 0.1)) < loud(low * 0.1) / 3  # the middle only
    # A card's layout: the first four inputs and two outputs, unless an add-on that knows the card says otherwise.
    assert plan("Any Card", 8, 8, "ASIO") == {"inputs": [0, 1, 2, 3], "outputs": [0, 1], "tries": [("low", 0)], "rates": [], "from": "", "problem": ""}
    assert plan("USB Mic", 1, 2, "Windows WASAPI")["inputs"] == [0] and plan("Mono Out", 2, 1, "ASIO")["outputs"] == [0]
    layouts[:] = [{"match": "big desk", "inputs": [9, 10], "outputs": [3, 4], "latency": "low", "blocksize": 64, "rate": 96000, "from": "Wide"}]
    desk = plan("BIG Desk 1820 ASIO", 18, 20, "ASIO")
    assert desk["inputs"] == [8, 9] and desk["outputs"] == [2, 3] and desk["tries"][0] == ("low", 64) and desk["rates"] == [96000.0] and desk["from"] == "Wide"
    small = plan("Big Desk Mini", 4, 4, "ASIO")
    assert small["inputs"] == [0, 1, 2, 3] and "isn't used" in small["problem"], "a layout for a bigger card is left alone"
    assert plan("Other", 18, 20, "ASIO")["from"] == ""
    # A pack's layout (the marketplace's banana-desk, data only) is matched by the card's name and used the same way.
    import addons
    from pathlib import Path
    addons.loaded.clear()
    desk = addons.load_folder(Path(__file__).resolve().parent.parent / "addons" / "banana-desk")
    layouts[:] = addons.sound_cards()
    addons.loaded.clear()
    assert not desk.error and [(c["inputs"], c["outputs"]) for c in layouts] == [([1, 2], [1, 2])], (desk.error, layouts)
    scarlett = plan("Scarlett 2i2 USB", 2, 4, "Core Audio")
    assert scarlett["inputs"] == [0, 1] and scarlett["outputs"] == [0, 1] and scarlett["from"] == "Banana desk" and not scarlett["problem"], scarlett
    assert scarlett["tries"][0][0] == "low" and scarlett["rates"][0] == 48000.0, "the first opening tried: low latency, at 48 kHz"
    assert plan("Other", 2, 2, "ASIO")["from"] == ""
    layouts[:] = []
    # An add-on's effect is used while it behaves, and switched off when it fails, answers wrongly, or is too slow.
    block = low[:128]
    half = Extra({"broken": broken, "id": "fx-half", "create": lambda rate: lambda x, amount: x * (1 - amount / 2)}, rate)
    assert abs(half(block, 1.0)).max() < abs(block).max() and "fx-half" not in broken
    for name, create in (("fails", lambda rate: lambda x, amount: 1 / 0), ("short", lambda rate: lambda x, amount: x[:5]),
                         ("slow", lambda rate: lambda x, amount: (time.sleep(0.004), x)[1]), ("unborn", lambda rate: 1 / 0)):
        bad = Extra({"broken": broken, "id": f"fx-{name}", "create": create}, rate)
        for _ in range(12):
            assert bad(block, 0.5) is block or name == "slow"
        assert f"fx-{name}" in broken, name
    # One that changes the block it was given and then fails: the voice comes out as it was.
    before = block.copy()
    spoils = Extra({"broken": broken, "id": "fx-spoils", "create": lambda rate: lambda x, amount: (x.fill(0), 1 / 0)}, rate)
    assert np.array_equal(spoils(block, 0.5), before) and np.array_equal(block, before)
    assert "too slow" in broken["fx-slow"] and "didn't start" in broken["fx-unborn"]
    # The whole-mix effect: the voices go through it while it behaves, and come out as they were when it fails or is slow.
    global whole
    whole = Extra({"broken": broken, "id": "mix-half", "create": lambda rate: lambda x, amount: x * 0.5}, rate)
    assert abs(mixed(block)).max() < abs(block).max()
    levels["whole"] = 0.0
    seen = []
    whole = Extra({"broken": broken, "id": "mix-half", "create": lambda rate: lambda x, amount: (seen.append(amount), x * 0.5)[1]}, rate)
    gone = mixed(block)
    assert seen == [0.5], "it fades out at the amount it had, never at 0"
    assert abs(gone[0] - block[0] * 0.5) < 1e-6 and abs(gone[-1] - block[-1]) < 1e-6, "turned down to zero, it fades out over a block"
    assert mixed(block) is block, "then it is skipped"
    levels["whole"] = 0.5
    for name, create in (("fails", lambda rate: lambda x, amount: 1 / 0), ("slow", lambda rate: lambda x, amount: (time.sleep(0.004), x * 0)[1])):
        whole = Extra({"broken": broken, "id": f"mix-{name}", "create": create}, rate)
        heard = [mixed(block) for _ in range(12)]
        assert f"mix-{name}" in broken and all(h is block for h in heard[9 if name == "slow" else 0:]), f"a {name} whole-mix effect gives the voices back"
    assert not heard[8].any(), "a slow one is heard until the block that switches it off, which is dry"
    # The newest pick wins: Off, chosen while the one picked before is still starting, stays Off. One that is gone is Off.
    global stream, mixes
    started, go = threading.Event(), threading.Event()
    late = lambda rate: (started.set(), go.wait(5), lambda x, amount: x)[2]
    stream, mixes = type("Card", (), {"samplerate": rate})(), [{"id": "mix-late", "create": late, "broken": broken}]
    first = threading.Thread(target=pick, args=("mix-late",), daemon=True)
    first.start()
    assert started.wait(5)
    pick("")
    go.set()
    first.join(5)
    assert not first.is_alive() and whole is None and picked == ""
    pick("mix-late")
    assert whole and picked == "mix-late"
    # Its add-on is mended and loaded again (load_extras, as when its files change) while a pick of the old one waits
    # to make it; the old one is then made, and fails. The mended one is used, not switched off by that failure.
    import types
    real, waiting = Extra, threading.Event()
    go.clear()
    old, offer = (lambda rate: 1 / 0), []

    def paused(effect, rate):  # the old one's pick stops just before it makes the effect
        if effect["create"] is old:
            waiting.set()
            assert go.wait(5)
        return real(effect, rate)
    sys.modules["addons"] = types.SimpleNamespace(reload=lambda: None, sound_cards=lambda: [], presets=lambda: {}, drivers=lambda: {},
                                                  effects=lambda mix=False: list(offer) if mix else [])
    Extra, offer = paused, [{"id": "mix-late", "label": "Late", "tip": "", "create": old}]
    first = threading.Thread(target=load_extras, daemon=True)
    first.start()
    assert waiting.wait(5)
    offer = [{"id": "mix-late", "label": "Late", "tip": "", "create": lambda rate: lambda x, amount: x * 0.5}]
    load_extras()
    go.set()
    first.join(5)
    Extra = real
    del sys.modules["addons"]
    assert not first.is_alive() and picked == "mix-late" and "mix-late" not in broken and abs(mixed(block)).max() < abs(block).max()
    mixes = []
    pick()
    assert whole is None and picked == "", "an effect no add-on brings any more is Off"
    stream = None
    # A driver: an add-on's own sound device. Here the marketplace's banana-mic, with a sound library that has no host
    # APIs and one mono speaker, which plays 40 blocks at once when started. The device is listed all the same, opened
    # through the driver, and its tune is heard; a look at the cards meanwhile leaves it playing; when it stops
    # calling back, the voice mix says the card stopped, as it does for a card.
    global sd, drivers, STALL, OPENING
    real_sd, real_stall, real_opening = sd, STALL, OPENING

    class Speakers:
        def __init__(self, samplerate, channels, dtype, callback, **more):
            self.samplerate, self.latency, self.channels, self.play, self.active, self.blocks = samplerate, 0.01, channels, callback, False, []

        def start(self):
            self.active = True
            for _ in range(40):
                self.blocks.append(np.zeros((480, self.channels), np.float32))
                self.play(self.blocks[-1], 480, None, None)

        def close(self):
            self.active = False

    class Card:  # a card's stream, opened by the sound library: start fails as its device's "refuses" says
        def __init__(self, device, samplerate, latency, blocksize, **more):
            self.device, self.samplerate, self.latency, self.active, self.closed = devices[device[0]], samplerate, 0.01, False, False
            self.name, self.kept = self.device["name"], (samplerate, latency, blocksize)

        def start(self):
            if self.device["refuses"](self.samplerate):
                raise OSError("Error starting stream: Internal PortAudio error [PaErrorCode -9986]")
            self.active = True

        def close(self):
            self.active, self.closed = False, True
    every = []
    remember = lambda **kw: every.append(Speakers(**kw)) or every[-1]
    native = []
    looks, hostapis, devices = [], [], []  # each time the sound library is asked for its cards; what it has
    sd = types.SimpleNamespace(query_hostapis=lambda: hostapis, default=types.SimpleNamespace(hostapi=0), _terminate=lambda: None, _initialize=lambda: None,
                               query_devices=lambda *a, kind=None: {"default_samplerate": 48000.0, "max_output_channels": 1} if kind
                               else devices[a[0]] if a else (looks.append(1), devices)[1],
                               OutputStream=remember, Stream=lambda **kw: native.append(Card(**kw)) or native[-1], WasapiSettings=lambda **kw: None,
                               PortAudioError=OSError)
    sys.modules["sounddevice"], STALL, OPENING = sd, 1.0, 1.0
    finished = lambda check: any(check() or time.sleep(0.05) for _ in range(100))  # waits up to 5 seconds for it
    try:
        addons.loaded.clear()
        mic = addons.load_folder(Path(__file__).resolve().parent.parent / "addons" / "banana-mic")
        drivers = addons.drivers()
        addons.loaded.clear()
        assert not mic.error and list(drivers) == ["Banana mic (pretend)"], (mic.error, drivers)
        said = apply({"on": True})
        assert said["devices"] == ["Banana mic (pretend)"] and said["on"] and said["device"] == "Banana mic (pretend)" and not said["error"], said
        assert said["mics"] == 1 and said["peaks"][0] > 0.1 and said["ms"] == 10, "it heard the tune, through the driver's stream"
        voices = np.concatenate(every[0].blocks)
        assert voices.shape[1] == 1 and np.abs(voices).max() > 0.1, "the tune reached the voices, mixed down for one speaker"
        assert apply({})["on"], "a look at the cards, which the sound library can't list, leaves it playing"
        time.sleep(1.1)
        said = apply({})
        assert said["error"] == "The sound card stopped. Turn the microphones on again." and not said["on"] and not every[0].active, said
        # Drivers that go wrong get the message a card would; the devices stay listed, and the voice mix carries on.

        class Fake:  # a driver's stream: start mixes three blocks, after a wait if it is given one
            def __init__(self, callback, rate=48000.0, heard=None, wait=None, close_fails=False, latency=None, close_wait=None):
                self.samplerate, self.callback, self.heard, self.wait, self.close_fails, self.close_wait = rate, callback, heard, wait, close_fails, close_wait
                self.outs, self.closed = [], False
                if latency is not None:
                    self.latency = latency

            def start(self):
                assert not self.wait or self.wait.wait(5)
                for _ in range(3):
                    self.outs.append(np.ones((480, 2), np.float32))
                    self.callback(np.full((480, 1), 0.5, np.float32) if self.heard is None else self.heard, self.outs[-1], 480, None, None)

            def close(self):
                assert not self.close_wait or self.close_wait.wait(5)
                self.closed = True
                if self.close_fails:
                    raise OSError("stuck")
        made, go, hold, shut = {}, threading.Event(), threading.Event(), threading.Event()

        def refuse():
            raise OSError("no start")

        def driver(name, **kw):
            return {"name": name, "inputs": 1, "outputs": 2, "open": lambda callback: made.setdefault(name, Fake(callback, **kw))}
        late = types.SimpleNamespace(closed=False, samplerate=48000.0, close=lambda: setattr(late, "closed", True))
        drivers = {"Raises": {"name": "Raises", "open": lambda play: 1 / 0, "inputs": 1, "outputs": 2},
                   "Hangs": {"name": "Hangs", "open": lambda play: (hold.wait(5), late)[1], "inputs": 1, "outputs": 2},
                   "Odd": driver("Odd", rate=5.0), "Fails": driver("Fails", heard=np.ones((480, 0), np.float32), close_fails=True),
                   "Late": driver("Late", wait=go, close_fails=True), "Laggy": driver("Laggy", latency=1e308),
                   "Sticky": driver("Sticky", close_fails=True), "Fine": driver("Fine", latency=0.02),
                   "Slow to close": driver("Slow to close", close_wait=shut), "Spare": driver("Spare"),
                   "Throws": {**driver("Throws"), "open": lambda callback: types.SimpleNamespace(samplerate=48000.0, start=refuse, close=lambda: None)}}
        said = apply({"on": True, "device": "Raises"})
        assert said["error"] == "Raises didn't start: division by zero" and not said["on"] and said["devices"] == list(drivers), said
        # While one hangs, nothing is opened and the sound library isn't asked anything: a card it listed before stays.
        hostapis.append({"name": "Windows WASAPI", "default_output_device": 0, "devices": [0]})
        # Desk refuses to start at 44.1 kHz, the rate it says it uses, and starts at 48.
        devices.append({"name": "Desk", "hostapi": 0, "max_input_channels": 2, "max_output_channels": 2, "default_samplerate": 44100.0,
                        "refuses": lambda rate: rate == 44100.0})
        assert apply({})["devices"] == ["Desk", *drivers]
        said = apply({"on": True, "device": "Hangs"})
        assert said["error"] == "Hangs didn't start: it took too long to answer. Hangs is still busy, and is closed once it answers." and not said["on"], said
        before = len(looks)
        assert apply({})["devices"] == ["Desk", *drivers] and len(looks) == before, "a look meanwhile answers from the last list"
        for device in ("Hangs", "Desk"):
            said = apply({"on": True, "device": device})
            assert said["error"] == "Hangs is still busy. Try again in a moment." and not said["on"] and len(looks) == before, said
        hold.set()
        assert finished(lambda: late.closed), "one that opens after it was given up on is closed"
        assert finished(lambda: not lanes["Hangs"].busy()) and apply({})["devices"] and len(looks) > before, "then it looks afresh again"
        said = apply({"on": True, "device": "Laggy"})
        assert said["error"] == "Laggy didn't start: its latency must be seconds, from 0 to 1" and made["Laggy"].closed, said
        # Switching from a driver that doesn't close to another: the new one plays, and the Sound tab hears why.
        assert apply({"on": True, "device": "Sticky"})["on"]
        said = apply({"on": True, "device": "Fine"})
        assert said["on"] and said["device"] == "Fine" and said["ms"] == 20 and said["error"] == "Sticky didn't close: stuck.", said
        assert not apply({"on": False})["on"]
        # Switching from one whose close hangs: the answer says it is busy, and the other isn't opened.
        assert apply({"on": True, "device": "Slow to close"})["on"]
        said = apply({"on": True, "device": "Spare"})
        assert said["error"] == "Slow to close didn't close: it took too long to answer. Slow to close is still busy. Try again in a moment." \
            and not said["on"] and "Spare" not in made, said
        shut.set()
        assert finished(lambda: not lanes["Slow to close"].busy())
        said = apply({"on": True, "device": "Odd"})
        assert said["error"] == "Odd didn't start: its samplerate must be 8000 to 384000 Hz, not 5" and made["Odd"].closed, said
        # Its blocks fail (it hears no inputs): they are silence, and the next look says why, and that closing it failed.
        said = apply({"on": True, "device": "Fails"})
        assert said["on"] and said["ms"] is None and not np.concatenate(made["Fails"].outs).any(), said
        said = apply({})
        assert said["error"].startswith("The sound card stopped: its sound failed: index 0 is out of bounds") and not said["on"], said
        assert said["error"].endswith("Turn the microphones on again. Fails didn't close: stuck."), said
        # A start that answers after the voice mix gave up on it: nothing it plays is mixed, and it is closed after.
        said = apply({"on": True, "device": "Late"})
        assert said["error"] == "Late didn't start: it took too long to answer. Late is still busy, and is closed once it answers." and not said["on"], said
        go.set()
        assert finished(lambda: made["Late"].closed) and len(made["Late"].outs) == 3 and not np.concatenate(made["Late"].outs).any()
        assert finished(lambda: not lanes["Late"].busy()) and apply({})["error"] == "Late didn't close: stuck.", "its close failed after: the next answer says so"
        assert apply({})["error"] is None, "once"
        # From a driver that works, one that raises opening or starting (or answers wrongly) gives the microphones back
        # to it. One that takes too long doesn't: its lane is busy, so nothing opens until it is done.
        assert apply({"on": True, "device": "Fine"})["on"]
        # Its own TimeoutError, raised at once, is a failure like any other. An effect that failed with the one that
        # wouldn't start isn't switched off for the one the microphones go back to.
        drivers["Own timeout"] = {"name": "Own timeout", "open": lambda play: (_ for _ in ()).throw(TimeoutError("no answer from the box")), "inputs": 1, "outputs": 2}
        once = []

        def first_fails(rate):  # made first for Throws, which then won't start
            once.append(rate)
            return 1 / 0 if len(once) == 1 else lambda x, amount: x * 0.5
        extras[:] = [{"id": "fx-once", "label": "Once", "tip": "", "create": first_fails, "broken": broken}]
        levels["fx-once1"] = 1.0
        for device, why in (("Throws", "no start"), ("Raises", "division by zero"), ("Odd", "its samplerate must be 8000 to 384000 Hz, not 5"),
                            ("Own timeout", "no answer from the box")):
            said = apply({"on": True, "device": device})
            assert said["on"] and said["device"] == "Fine" and said["error"] == f"{device} didn't start: {why}. The microphones are back on Fine.", said
        assert "fx-once" not in broken and np.allclose(added[0][0](block, 1.0), block * 0.5), broken
        extras[:] = []
        del levels["fx-once1"]
        stuck = threading.Event()
        drivers["Stuck"] = {"name": "Stuck", "open": lambda play: (stuck.wait(5), late)[1], "inputs": 1, "outputs": 2}
        said = apply({"on": True, "device": "Stuck"})
        assert not said["on"] and said["error"] == "Stuck didn't start: it took too long to answer. Stuck is still busy, and is closed once it answers.", said
        stuck.set()
        assert finished(lambda: not lanes["Stuck"].busy())
        assert not apply({"on": False})["on"]
        # A card that opens but won't start (a Traktor S4 on a Mac): the next settings are tried, and each one that
        # opened is closed. Desk starts at the next rate after refusing its own. An add-on's effect that can't be made at
        # the rate refused is made again at the next, and works there.
        extras[:] = [{"id": "fx-rate", "label": "Rate", "tip": "", "create": lambda rate: 1 / 0 if rate == 44100.0 else lambda x, amount: x * 0.5, "broken": broken}]
        levels["fx-rate1"] = levels["fx-rate2"] = 1.0
        said = apply({"on": True, "device": "Desk"})
        assert said["on"] and said["device"] == "Desk" and not said["error"], said
        assert [c.kept for c in native] == [(44100.0, 0.0, 128), (44100.0, 0.0, 128), (44100.0, "low", 0), (48000.0, 0.0, 128)], [c.kept for c in native]
        assert all(c.closed for c in native[:3]) and native[3].active
        assert "fx-rate" not in broken and np.allclose(added[0][0](block, 1.0), block * 0.5), broken
        extras[:] = []
        del levels["fx-rate1"], levels["fx-rate2"]
        # S4 refuses every one: the Sound tab says so, and Desk is back on, opened once, with the settings it had.
        hostapis[0]["devices"].append(1)
        devices.append({"name": "S4", "hostapi": 0, "max_input_channels": 4, "max_output_channels": 4, "default_samplerate": 48000.0, "refuses": lambda rate: True})
        native.clear()
        said = apply({"on": True, "device": "S4"})
        assert said["on"] and said["device"] == "Desk" and said["error"] == "S4 wouldn't start (Error starting stream: Internal PortAudio error "             "[PaErrorCode -9986]). The microphones are back on Desk.", said
        assert [c.name for c in native] == ["S4"] * 6 + ["Desk"] and all(c.closed for c in native[:6]), [c.name for c in native]
        assert native[-1].kept == (48000.0, 0.0, 128) and native[-1].active
        # With nothing working before, they stay off, with the message.
        assert not apply({"on": False})["on"]
        said = apply({"on": True, "device": "S4"})
        assert not said["on"] and said["error"].startswith("S4 wouldn't start (") and not any(c.active for c in native), said
    finally:
        sd, STALL, OPENING, drivers = real_sd, real_stall, real_opening, {}
        sys.modules["sounddevice"] = real_sd
        close()
    print("ok")


if __name__ == "__main__":
    if "--check" in sys.argv:
        demo()
    else:
        # The helper holds a pipe to this program. When the helper stops, the pipe closes and so does this.
        threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
        PRESETS = load_extras()
        threading.Thread(target=watch_extras, daemon=True).start()
        # One request at a time, on the main thread: an ASIO driver only loads on the thread that started first.
        HTTPServer(("127.0.0.1", PORT), Page).serve_forever()
