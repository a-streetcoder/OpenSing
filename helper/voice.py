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

The helper also tells this program which song the TV plays (its words and guide vocal, in memory) and the TV's clock,
on a route of its own (/helper, with the token it started this program with). From them, add-ons' listeners
(opensing.listener) hear the microphones while a song plays, each on a thread of its own: the sound card's callback only
puts a copy of each block on a listener's queue, which drops the oldest when full and never waits. One that raises or
falls too far behind is switched off for the rest of the song. What a listener says when the song ends goes back to the
helper, which shows it. Effects made with song=True get the song's clock and guide with each block too.

When an add-on's output (opensing.output) is switched on, the helper also hands over the song's tracks, decoded at the
card's rate, and this program makes the party's sound: the tracks where the TV's clock says (each output a little ahead,
its timing), at the TV's volumes and its duet rule, with the voices after every effect, each part at the output's own
volume. The callback only puts a copy on each output's queue, as for a listener; a thread per output plays it.
Listeners made with mix=True get the same sound.

Check the echo:  python voice.py --check
"""
import bisect
import contextlib
import copy
import hmac
import json
import logging
import os
import queue
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

PORT = int(os.environ.get("OPENSING_VOICE_PORT", 8791))  # another port is for tests
TOKEN = os.environ.get("OPENSING_VOICE_TOKEN", "")  # the helper's, for /helper: without one, that route is refused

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
EARS, EAR_BLOCKS = 3, 512  # listeners on at once; blocks a listener's queue holds before it drops the oldest
heard_by, ears_on = [], []  # add-ons' listeners, and the ids of those the host switched on (three at most)
ears, ear_broken = [], {}  # the listeners hearing the song now (Ear), and why any was switched off for this song
now_song = None  # the song the TV plays, from the helper: {"details", "guides" (arrays), "song" (as add-ons get it)}
clock = None  # the TV's clock, from the helper: (playing, song time, when that was, as time.time())
tv_delay = 0.0  # seconds the TV set itself adds before the room hears the song (its HDMI, a soundbar): the Sound tab's
results = []  # what listeners said at the end of a song, for the helper: {"addon", "text"}
lingering, held = [], set()  # listeners that ended or were switched off, until their threads return (Ear.let_go); ids held back
CLOCK_STALE = 6.0  # seconds without a report from the TV before its clock counts as paused (a TV page closed, say)
OUTS, OUT_BLOCKS = 2, 256  # outputs on at once; blocks an output's queue holds before it drops the oldest
sent_by, outs_on, sending = [], [], []  # add-ons' outputs; those switched on ({"id", "song", "voices": 0 to 1, "lead": seconds}); those playing (Out)
out_broken = {}  # why an output was switched off, by id: (why, the open() it was made with): one loaded again may work
TRACKS = ("backing", "lead", "bvox", "lead1", "lead2")  # a song's tracks, as the TV plays them
tv_vols = {"lead": 15, "lead1": 15, "lead2": 15, "bvox": 100}  # the TV's sliders (0 to 100), from the clock
fade_pos = None  # where in the song the host ended it early (song seconds): it fades out over FADE seconds of song, as on the TV
clock_qid = None  # the queue entry the clock is for: tracks of another (a song change missed) are silent until the right ones come
retired = []  # (blocks_done then, things holding a song's tracks): let go of here once the callback is past them, never in it
blocks_done = 0  # blocks the sound card's callback has finished, counted at its very end
FADE, FOLLOW, XFADE = 4.0, 0.04, 0.02  # seconds: the early end's fade; how far out a song may be before it jumps; the jump's crossfade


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
    global extras, added, layouts, mixes, broken, drivers, heard_by, sent_by
    try:
        import addons
        addons.reload()
        layouts = addons.sound_cards()  # used the next time the microphones are turned on
        drivers = addons.drivers()  # listed at the next look; one in use carries on until the microphones are turned off
        heard_by = addons.listeners()  # one hearing a song carries on as it was made until the song ends
        sent_by = addons.outputs()  # one playing is opened again as it is now (tune_outs): its settings may have changed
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
        self.song = effect.get("song", False)  # it is given the song too (song=True): process(x, amount, now)
        try:
            self.process = effect["create"](rate)
        except Exception as e:
            self.process = None
            self.broken[self.id] = f"it didn't start: {e}"[:150]

    def __call__(self, x, amount, now=None):
        broken = self.broken
        if self.id in broken or not self.process:
            return x
        began = time.perf_counter()
        try:  # it is given a copy, so one that changes the block and then fails leaves the voice as it was
            y = np.asarray(self.process(x.copy(), amount, now) if self.song else self.process(x.copy(), amount), np.float32)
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


def mixed(voice, now=None):
    """All the voices together, through the whole-mix effect if one is picked and turned up. Watched like the others:
    one that fails or is too slow gives the voices back as they were. now: the song, for one made with song=True."""
    global heard_whole
    effect, amount = whole, levels["whole"]  # once: a change at this moment is for the next block, not half of this one
    on = bool(effect and amount)
    if not on and not (heard_whole and effect):
        heard_whole = False
        return voice
    out = effect(voice, amount or heard_whole, now)  # fading out: at the last amount it had, as 0 isn't one it takes
    if on != bool(heard_whole) and out is not voice:  # turned up from zero or down to it: faded across this block, as a jump would click
        fade = np.linspace(0, 1, len(voice), dtype=np.float32)
        out = voice + (out - voice) * (fade if on else 1 - fade)
    heard_whole = amount if on else False
    return out


def listed(effects):
    """Effects as the Sound tab gets them: with why any was switched off."""
    return [{"id": e["id"], "label": e["label"], "tip": e["tip"], "error": e["broken"].get(e["id"], "")} for e in effects]


def song_pos(at):
    """The song's time the room hears at `at` (as time.time()), from the TV's last report: its position then, plus the
    time since while it plays, less the TV set's own delay. None while paused, when no report has come, or when none has
    come for CLOCK_STALE seconds (the TV reports every 2 while playing: one that went away isn't followed for ever)."""
    c = clock
    if not c or not c[0] or time.time() - c[2] > CLOCK_STALE:
        return None
    return c[1] + (at - c[2]) - tv_delay


def captured(info, frames, rate):
    """When a block's first frame reached the microphones, as time.time(): the sound card says how long ago (its callback's
    time), else a block's length is taken."""
    lag = frames / rate
    with contextlib.suppress(Exception):  # a driver's stream may give no times at all
        took = info.currentTime - info.inputBufferAdcTime
        if 0 <= took < 1:
            lag = took
    return time.time() - lag


def moment(pos, part=None):
    """What an effect made with song=True gets with a block: None while no song plays, else the song at pos. Built from
    what is in memory: nothing here waits or reads a file."""
    song = now_song
    if pos is None or not song:
        return None
    s = song["song"]
    return {"pos": pos, "lines": s["lines"], "guide": s["guide"], "guide_rate": s["guide_rate"], "part": part if song["duet"] and part in (0, 1) else None}


class Ear:
    """One add-on's listener for one song, on a thread of its own, so it holds up neither the sound nor the other
    listeners. The sound card's callback only appends each block to its queue (put), which drops the oldest when full:
    no lock, no wake-up, nothing that can wait; the thread looks at the queue every few milliseconds. It is switched
    off for the rest of the song if it raises, or if its queue overflows ten blocks in a row, from the moment it is made
    (a create() that takes too long counts). Once ended it lets go of the song; a thread still stuck in the add-on's
    code is kept in `lingering`, and that listener isn't started again until it returns."""

    def __init__(self, listener, rate, song):
        self.id, self.addon, self.rate, self.song = listener["id"], listener["addon"], rate, song
        self.mix = listener.get("mix", False)  # made with mix=True: hear(mics, pos, mix) gets the party's sound too
        self.blocks, self.over, self.dropped, self.hearing, self.ending = deque(maxlen=EAR_BLOCKS), 0, 0, False, None
        self.broken, self.said = ear_broken, results  # this song's record of listeners switched off; this party's words
        # The song goes in a holder that run() empties, so the thread's own arguments don't keep it (and its guide) alive.
        self.thread = threading.Thread(target=self.run, args=(listener["create"], [song["song"]]), daemon=True)
        self.thread.start()

    def put(self, mics, pos, mix=None):
        """In the sound card's callback: mics (and mix) are this listener's own copies. Nothing here waits."""
        if self.ending or self.id in self.broken:
            return
        if len(self.blocks) == EAR_BLOCKS:  # the append below drops the oldest
            self.dropped += 1
            self.over += 1
            if self.over >= 10:
                self.broken[self.id] = "it is too slow to keep up with the singing" if self.hearing else "it took too long to start"
                self.let_go()
                return
        else:
            self.over = 0
        self.blocks.append((mics, pos, mix))

    def end(self, how):
        """how: "done" (the song is over: done() is called) or "off" (switched off: it isn't)."""
        self.ending = self.ending or how
        self.let_go()

    def let_go(self):
        """Drops what it holds of the song (its guide, in memory), and keeps its thread in mind until it returns."""
        if self.song is not None:
            self.song, self.ended = None, time.monotonic()
            lingering.append(self)

    def run(self, create, holder):
        song = holder.pop()
        try:
            made = create(self.rate, {**song, "lines": copy.deepcopy(song["lines"])})
            del song  # the add-on keeps what it needs; this thread lets go of the rest
            hear, done = (made.get("hear"), made.get("done")) if isinstance(made, dict) else (getattr(made, "hear", None), getattr(made, "done", None))
            if not callable(hear):
                raise ValueError("it must return something with hear(mics, pos)")
        except Exception as e:
            self.broken[self.id] = f"it didn't start: {e}"[:150]
            return
        self.hearing = True
        while self.id not in self.broken:
            if not self.blocks:
                if self.ending:
                    break
                time.sleep(0.005)
                continue
            try:
                mics, pos, mix = self.blocks.popleft()
            except IndexError:  # cleared meanwhile
                continue
            try:
                hear(mics, pos, mix) if self.mix else hear(mics, pos)
            except Exception as e:
                self.broken[self.id] = f"it failed: {e}"[:150]
        if self.ending == "done" and self.id not in self.broken and callable(done):
            try:
                said = done()
                if said:
                    self.said.append({"addon": self.addon, "text": str(said)[:300]})  # a party since reset doesn't get it
            except Exception as e:
                self.broken[self.id] = f"it failed at the end of the song: {e}"[:150]


def tune_ears():
    """The listeners the host switched on hear the song now while the microphones are on; the others stop. One already
    hearing it carries on through the microphones going off, and on again at the same rate."""
    global ears
    # Tracks let go are freed here once the callback has finished a whole block since (the one under way then may still
    # hold them, until it returns), or when no card is open to call it.
    retired[:] = [r for r in retired if stream and blocks_done <= r[0] + 1]
    rate = stream.samplerate if stream else None
    known = {e["id"]: e for e in heard_by}
    keep = []
    for ear in ears:
        if ear.song is not None and ear.song is now_song and ear.id in ears_on and ear.id in known and rate in (None, ear.rate):
            keep.append(ear)
        else:
            ear.end("off")
    lingering[:] = [ear for ear in lingering if ear.thread.is_alive()]  # those that have returned are done with
    # One still inside the add-on's code two seconds after it ended (a hear() or done() that hangs): no other is made
    # for that listener until it returns, so each song doesn't leave another thread behind.
    held.clear()
    held.update(e.id for e in lingering if time.monotonic() - e.ended > 2)
    if now_song and rate:
        for id in ears_on:
            if id in known and id not in ear_broken and id not in held and not any(e.id == id for e in keep):
                keep.append(Ear(known[id], rate, now_song))
    ears = keep  # a new list: the callback may be going through the old one
    tune_outs()


def song_over(how="done"):
    """The song ended or was stopped: each listener says what it heard (done), on its own thread. how="off": a new
    party, so they say nothing. The song's tracks are let go (retire_tracks)."""
    global ears, now_song, fade_pos
    for ear in ears:
        ear.end(how)
    retire_tracks()
    ears, now_song, fade_pos = [], None, None


def retire_tracks():
    """The song's tracks are about to change or go: every reader is new, and what held the old ones is kept in `retired`
    until the callback has finished a block after the one under way, so the last reference goes here (tune_ears), never
    in the sound card's callback, where freeing a hundred megabytes could hold up a block."""
    global ear_reader
    retired.append((blocks_done, [ear_reader, now_song, now_song and now_song.get("play")] + [o.reader for o in sending]))
    ear_reader = Reader()
    for out in sending:
        out.reader = Reader()


def duet_parts(lines):
    """A duet's singers, and when they change, as the TV works them out (party.js voices): [(seconds, [0], [1] or
    [0, 1]), ...], each change lasting until the next. A line shared (2) or without a label counts as both."""
    start = lambda line: max(0, line["t"] - 0.1)  # just before the first word
    changes = []
    for at in sorted({x for line in lines for x in (start(line), line["e"])}):
        now = [line for line in lines if start(line) <= at < line["e"]]
        if now:
            changes.append((at, [n for n in (0, 1) if any(line.get("who") != 1 - n for line in now)]))
    return changes


def song_gains(play, pos, scale=1.0):
    """Each track's volume at the song time pos, as the TV sets it (player.js mix): the backing track as it is (the TV's
    master volume is left out: each output has its own), backing vocals and the lead at their sliders; in a duet, line by
    line, the lead at the slider of whoever sings, or, where both sing and the song has their own tracks, lead1 and lead2
    at theirs and the lead silent. All times scale (the host's early end: fading)."""
    v, parts = tv_vols, play["parts"]
    gains = {"backing": 1.0, "bvox": v["bvox"] / 100, "lead": v["lead"] / 100, "lead1": 0.0, "lead2": 0.0}
    if parts:
        who = parts[max(0, bisect.bisect_right(play["times"], pos) - 1)][1]
        if play["split"] and len(who) > 1:
            gains.update(lead=0.0, lead1=v["lead1"] / 100, lead2=v["lead2"] / 100)
        else:
            gains["lead"] = max(v[f"lead{n + 1}"] for n in who) / 100
    return {k: g * scale for k, g in gains.items()}


class Reader:
    """Where one output (or the listeners' mix) is in the song's tracks. It moves on a block at a time, as the card plays;
    when the clock puts the song more than FOLLOW seconds elsewhere (a seek, a pause, a reconnect, or the card's clock and
    this computer's drifting apart), it jumps there, crossfading over XFADE seconds so it doesn't click. Silence (None) is
    a place too: paused, stale, no song. A track's volume that changed is ramped across the block. Nothing here waits: it
    only slices arrays in memory."""

    def __init__(self):
        self.play = self.at = self.was = None
        self.left, self.gains, self.was_gains = 0, {}, {}

    def __call__(self, play, target, frames, gains_at):
        """play: the song's tracks (now_song["play"]) or None; target: the sample this block starts at by the clock, or None
        for silence; gains_at(song seconds): each track's volume there (song_gains), asked where it actually reads, so a
        gap it leaves alone can't unmute the wrong singer early. Returns a (frames, 2) float32 block."""
        if play is not self.play:  # another song, or none: it comes in from silence
            self.play, self.at, self.left = play, None, 0
        jumped = (target is None) != (self.at is None) or (target is not None and abs(target - self.at) > FOLLOW * play["rate"])
        if jumped:  # what it leaves fades out at the volumes it had
            self.was, self.at, self.left, self.was_gains = self.at, target, int(XFADE * play["rate"]), self.gains
        before = self.gains
        if self.at is not None:
            self.gains = gains_at(self.at / play["rate"])
            if jumped:  # where it lands fades in at its own volumes, not ramped from where it was
                before = self.gains
        out = self.read(self.at, frames, before, self.gains)
        if self.left:
            total, n = int(XFADE * play["rate"]), min(frames, self.left)
            fade = ((total - self.left + np.arange(n, dtype=np.float32)) / total)[:, None]
            out[:n] = out[:n] * fade + self.read(self.was, n, self.was_gains, self.was_gains) * (1 - fade)
            self.left -= n
            self.was = None if self.was is None else self.was + frames
        if self.at is not None:
            self.at += frames
        return out

    def read(self, at, frames, before, gains):
        out = np.zeros((frames, 2), np.float32)
        if at is None:
            return out
        for name, track in self.play["tracks"].items():
            g = gains.get(name, 0.0)
            b = before.get(name, g)
            a, z = max(0, at), min(len(track), at + frames)
            if (g or b) and a < z:
                if g == b:
                    out[a - at:z - at] += track[a:z] * np.float32(g / 32768)
                else:
                    ramp = (b + (g - b) * np.arange(a - at, z - at, dtype=np.float32) / frames) / np.float32(32768)
                    out[a - at:z - at] += track[a:z] * ramp[:, None]
        return out


ear_reader = Reader()  # where the listeners' mix (mix=True) is in the song


def song_block(reader, play, pos, frames, rate):
    """The song's part of the party's sound for one block: its tracks at the song time pos (None: silence), through reader."""
    target = None if pos is None or play is None else int(round(pos * rate))
    return reader(play, target, frames, lambda at: song_gains(play, at, fading(at)))


def fading(at):
    """How loud the song is at song time `at` after the host ended it early: down over FADE seconds of song from where the
    TV began its fade, so a pause mid-fade pauses it, as on the TV. In the reader's volumes, so the part a crossfade
    leaves keeps the fade it had."""
    ending = fade_pos
    return 1.0 if ending is None else min(1.0, max(0.0, 1 - (at - ending) / FADE))


class Out:
    """One add-on's output (opensing.output), switched on in the Sound tab, on a thread of its own: the sound card's
    callback only appends each block of the party's sound to its queue (put), as for a listener, and the thread hands
    them to play(). It is switched off, and the Sound tab says why, if open(), play() or close() raises, or its queue
    overflows ten blocks in a row (a play() too slow, or an open() that takes too long). Once ended, a thread still
    stuck in the add-on's code is kept in `lingering`, and that output isn't opened again until it returns."""

    def __init__(self, output, rate, want):
        self.id, self.open, self.rate, self.want, self.reader = output["id"], output["open"], rate, want, Reader()
        self.blocks, self.over, self.dropped, self.playing, self.ending = deque(maxlen=OUT_BLOCKS), 0, 0, False, False
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def broke(self, why):
        out_broken.setdefault(self.id, (why[:150], self.open))
        self.end()

    def put(self, block):
        """In the sound card's callback: block is this output's own copy. Nothing here waits."""
        if self.ending:
            return
        if len(self.blocks) == OUT_BLOCKS:  # the append below drops the oldest
            self.dropped += 1
            self.over += 1
            if self.over >= 10:
                return self.broke("it is too slow to keep up with the sound" if self.playing else "it took too long to open")
        else:
            self.over = 0
        self.blocks.append(block)

    def end(self):
        if not self.ending:
            self.ending, self.ended = True, time.monotonic()
            lingering.append(self)

    def run(self):
        try:
            made = self.open(self.rate, 2)
            play, close = (made.get("play"), made.get("close")) if isinstance(made, dict) else (getattr(made, "play", None), getattr(made, "close", None))
            if not callable(play) or not callable(close):
                raise ValueError("it must return something with play(block) and close()")
        except Exception as e:
            return self.broke(f"it didn't open: {e}")
        self.playing = True
        try:
            while not self.ending:
                try:
                    block = self.blocks.popleft()
                except IndexError:
                    time.sleep(0.002)  # a block lasts about 3 ms at 128 frames
                    continue
                play(block)
        except Exception as e:
            self.broke(f"it failed: {e}")
        try:
            close()
        except Exception as e:
            self.broke(f"it failed closing: {e}")


def tune_outs():
    """The outputs the host switched on play while the microphones are on; the others stop, and so do those made before
    their add-on was loaded again (its settings may have changed) or the card opened at another rate. Why one was
    switched off is forgotten once the host switches it off, or its add-on is loaded again: it may work now."""
    global sending
    rate = stream.samplerate if stream else None
    known, want = {o["id"]: o for o in sent_by}, {o["id"]: o for o in outs_on}
    for id, (why, made_with) in list(out_broken.items()):
        if id not in want or known.get(id, {}).get("open") is not made_with:
            out_broken.pop(id, None)
    keep = []
    for out in sending:
        if out.rate == rate and out.id in want and not out.ending and out.id not in out_broken and known.get(out.id, {}).get("open") is out.open:
            out.want = want[out.id]  # its volumes and timing, as the host set them now
            keep.append(out)
        else:  # retired: a thread stuck in the add-on's code mustn't keep the song (its reader) or its queue
            out.end()
            retired.append((blocks_done, [out.reader]))
            out.reader = None  # the callback skips it from now on: nothing can fill a reader again
            out.blocks.clear()
    # One is opened again only once the last thread for it has returned (its close() done): never two at a time on a
    # device that may take only one.
    busy = {x.id for x in lingering if isinstance(x, Out) and x.thread.is_alive()}
    if rate:
        for id, w in want.items():
            if id in known and id not in out_broken and id not in busy and not any(o.id == id for o in keep):
                keep.append(Out(known[id], rate, w))
    sending = keep  # a new list: the callback may be going through the old one


def from_helper(m):
    """The helper's route: {"song": {...} and "guides": {name: path to raw mono float32 at 44.1 kHz}} when a song
    starts, {"song": None} when it ends, {"clock": {"playing", "pos", "at"}} as the TV reports, {"reset": True} for a
    new party (no song, no clock, listeners stopped and what they said dropped), any of them or none. Answers whether
    any listener is switched on or an effect follows the song (so the helper only gets a song's guide ready when
    something uses it), and, only when asked with {"poll": True}, what listeners said since the last poll: so words
    that come with any other message wait for the next poll instead of being lost."""
    global now_song, clock, ear_broken, results, fade_pos, clock_qid
    if m.get("reset"):
        song_over("off")
        clock, results, clock_qid = None, [], None  # a new list: a listener of the last party still finishing writes to the old one
    # A song handed over again under the same id (the helper didn't hear the answer and tries again) is the song
    # already playing: its listeners carry on.
    again = isinstance(m.get("song"), dict) and m.get("qid") is not None and now_song and now_song.get("qid") == m["qid"]
    if "song" in m and not again:
        song_over()
        if isinstance(m["song"], dict):
            import addons
            # Read into memory once, here, off the sound card's callback: guide() then only slices.
            guides = {name: np.fromfile(path, np.float32) for name, path in (m.get("guides") or {}).items() if name in ("lead", "lead1", "lead2")}
            details = {k: m["song"].get(k) for k in ("id", "title", "artist")} | {"singers": [str(s) for s in m["song"].get("singers") or []],
                                                                                 "lines": list(m["song"].get("lines") or [])}
            ear_broken = {}
            duet = any("who" in line for line in details["lines"] if isinstance(line, dict))
            now_song = {"qid": m.get("qid"), "details": details, "duet": duet, "song": addons.song_for(details, guides),
                        "parts": duet_parts([x for x in details["lines"] if isinstance(x, dict)]) if duet else []}
    # The clock after the song: a new song (song_over) doesn't undo an early end that comes with its first clock.
    if "clock" in m:
        c = m["clock"]
        # Its age counts from the TV's report (at), not from when it got here: a clock handed over again (with a guide,
        # after a reconnect) doesn't start a TV that has gone quiet again.
        clock = (bool(c["playing"]), float(c["pos"]), float(c["at"])) if isinstance(c, dict) else None
        if isinstance(c, dict):  # the TV's sliders, where the host ended the song early (outputs fade with the TV), its entry
            tv_vols.update({k: max(0.0, min(100.0, float(v))) for k, v in (c.get("vol") or {}).items() if k in tv_vols})
            fade_pos = float(c["fade"]) if isinstance(c.get("fade"), (int, float)) else None
            clock_qid = c.get("qid")
    # The song's tracks for the party's sound, int16 stereo at the card's rate, read into memory here: with the song, or
    # afterwards under its id (an output switched on later, or the card opened at another rate). The same ones again (a
    # retried delivery) are left as they are.
    have = now_song and now_song.get("play")
    if isinstance(m.get("tracks"), dict) and now_song and now_song.get("qid") == m.get("qid") and not (have and have["rate"] == float(m["tracks_rate"])):
        tracks = {name: np.fromfile(path, np.int16).reshape(-1, 2) for name, path in m["tracks"].items() if name in TRACKS}
        retire_tracks()  # the ones at the old rate, let go off the callback
        parts = now_song["parts"]
        now_song["play"] = {"rate": float(m["tracks_rate"]), "tracks": tracks, "parts": parts, "times": [t for t, _ in parts],
                            "split": "lead1" in tracks and "lead2" in tracks}
    tune_ears()
    said = []
    while m.get("poll") and results:
        said.append(results.pop(0))
    # mix: the card's rate, while an output or a listener with mix=True is on, so the helper decodes the tracks at it.
    mixing = stream and (outs_on or any(e.get("mix") for e in heard_by if e["id"] in ears_on))
    return {"results": said, "wanted": bool(ears_on) or any(e.get("song") for e in extras + mixes), "mix": float(stream.samplerate) if mixing else None}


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
    mics, hall, repeat, tones, radios, rate = count, None, None, None, None, None

    def play(heard, out, frames, time, status):
        global blocks_done
        get =lambda name: np.array([levels[f"{name}{k + 1}"] for k in range(mics)], np.float32)
        vol, retro = get("mic") * (get("mute") == 0), get("retro")
        listening, feeding, song = ears, sending, now_song  # once: the lists are replaced, never changed, when they come and go
        when = captured(time, frames, rate) if song or feeding else None
        pos = song_pos(when) if song else None  # where the song is, as the room hears it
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
                    x = extra(x, amount, moment(pos, k) if extra.song else None)
            clean[:, k] = x
        # One hall and one echo for everyone. Each microphone sends them its share.
        effect = whole
        voice = mixed(clean @ vol + hall(clean @ (vol * get("rev"))) + repeat(clean @ (vol * get("echo"))), moment(pos) if effect and effect.song else None)
        voice = np.clip(voice, -1, 1)
        out[:] = 0
        out[:, outs] = voice[:, None]  # the same in each of the outputs the voices go to
        if listening or feeding:  # the singers heard first; then copies for listeners and outputs, which run elsewhere
            with contextlib.suppress(Exception):
                hearing = [ear for ear in listening if ear.mix]
                tracks = song.get("play") if song else None
                # At another rate, or another song's (a song change the helper missed): silent until the right ones come.
                tracks = tracks if tracks and tracks["rate"] == rate and (clock_qid is None or song.get("qid") == clock_qid) else None
                mixed_in = np.clip(song_block(ear_reader, tracks, pos, frames, rate) + voice[:, None], -1, 1) if hearing else None
                for ear in listening:  # each gets its own copy of the microphones before effects
                    ear.put(heard[:, ins], pos, mixed_in.copy() if ear.mix else None)
                for o in feeding:  # each at its own volumes, the song as far ahead as its timing says
                    w, reader = o.want, o.reader  # once: a retired one's is let go (None) on the control thread
                    if reader is None:
                        continue
                    song_part = song_block(reader, tracks, None if pos is None else pos + w["lead"], frames, rate)
                    o.put(np.clip(song_part * w["song"] + voice[:, None] * w["voices"], -1, 1))
        blocks_done += 1  # a block done: tracks let go before the one before it are no longer in use here (retire_tracks)

    def ready():  # the effects, at the rate it opened at, before it starts
        nonlocal hall, repeat, tones, radios, rate
        global added
        rate = stream.samplerate
        hall, repeat = Hall(stream.samplerate), Repeat(stream.samplerate)
        tones = [(Tone(stream.samplerate, False), Tone(stream.samplerate, True)) for _ in range(mics)]
        radios = [Radio(stream.samplerate) for _ in range(mics)]
        added = [[Extra(e, stream.samplerate) for e in extras] for _ in range(mics)]
        pick()
        tune_ears()  # before it starts: a driver may call back at once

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
    global ears_on, tv_delay, outs_on
    for k in levels:
        if k in want:
            levels[k] = max(0.0, min(1.0, float(want[k]) / 100))
    if "tv_delay" in want:  # milliseconds, as the Sound tab says it
        tv_delay = max(0.0, min(2000.0, float(want["tv_delay"]))) / 1000
    error, found = None, {}
    def said(*parts):  # what went wrong, each thing in turn
        parts = [p for p in parts if p]
        return " ".join(p if p.endswith(".") or p is parts[-1] else p + "." for p in parts) or None
    if isinstance(want.get("ears"), list):  # the listeners the host switched on
        on = list(dict.fromkeys(str(x) for x in want["ears"]))
        if len(on) > EARS:
            error = f"Only {EARS} listeners can be on at once"
        ears_on = on[:EARS]
    if isinstance(want.get("outputs"), list):  # the outputs switched on, each with its volumes (0-100) and timing (ms ahead)
        between = lambda x, low, high: max(low, min(high, float(x)))
        on = {}
        for o in want["outputs"]:
            if isinstance(o, dict) and isinstance(o.get("id"), str):
                on.setdefault(o["id"], {"id": o["id"], "song": between(o.get("song", 100), 0, 100) / 100, "voices": between(o.get("voices", 100), 0, 100) / 100,
                                        "lead": between(o.get("timing", 150), -500, 500) / 1000})
        if len(on) > OUTS:
            error = said(error, f"Only {OUTS} outputs can be on at once")
        outs_on = list(on.values())[:OUTS]
    try:
        if "whole_fx" in want and want["whole_fx"] != picked:
            pick(str(want["whole_fx"] or ""))
        if stream and not stream.active:  # the card was unplugged, or the sound failed
            why = getattr(stream, "why", "")  # an add-on's driver says why
            error = said(f"The sound card stopped{': ' + why if why else ''}. Turn the microphones on again.", close())
        # Not afresh while an output may still be closing a device of its own: the sound library would start again under it.
        found = cards(again=not stream and not any(isinstance(x, Out) and x.thread.is_alive() for x in sending + lingering))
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
    tune_ears()  # switched on or off, or the microphones came on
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
            # Add-ons' listeners, with why one was switched off for this song; those switched on; the TV's sound delay.
            "listeners": [{"id": e["id"], "label": e["label"], "tip": e["tip"],
                           "error": ear_broken.get(e["id"]) or ("it is stuck: the last one hasn't returned, so no other is started" if e["id"] in held else ""),
                           "dropped": sum(x.dropped for x in ears if x.id == e["id"])} for e in heard_by],
            "ears": ears_on, "tv_delay": round(tv_delay * 1000),
            # Add-ons' outputs, with why one was switched off; those switched on, with their volumes and timing.
            "outputs": [{"id": o["id"], "label": o["label"], "tip": o["tip"],
                         "error": out_broken.get(o["id"], ("",))[0] or ("it is stuck: the last one hasn't returned, so it isn't opened again" if o["id"] in held else ""),
                         "dropped": sum(x.dropped for x in sending if x.id == o["id"])} for o in sent_by],
            "outs": [{"id": o["id"], "song": round(o["song"] * 100), "voices": round(o["voices"] * 100), "timing": round(o["lead"] * 1000)} for o in outs_on],
            "follows": any(e.get("song") for e in extras + mixes),  # an effect follows the song: the TV's sound delay matters to it too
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

    # The helper's own route: only with the token it started this program with, which no web page can know.
    def helper(self):
        return bool(TOKEN) and hmac.compare_digest(self.headers.get("X-OpenSing-Token", "").encode(), TOKEN.encode())

    def do_POST(self):
        mine = urlparse(self.path).path == "/helper"
        if not (self.helper() if mine else self.local()):
            return self.answer(403)
        try:
            want = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            want = want if isinstance(want, dict) else {}
            body = from_helper(want) if mine else apply(want)
        except ValueError:
            return self.answer(400)
        except (KeyError, TypeError, OSError) as e:  # the helper's message wasn't right, or a guide file couldn't be read
            if not mine:
                raise
            logging.warning("The voice mix couldn't take the helper's message: %s", e)
            return self.answer(400)
        self.answer(200, body)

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
    sys.modules["addons"] = types.SimpleNamespace(reload=lambda: None, sound_cards=lambda: [], presets=lambda: {}, drivers=lambda: {}, listeners=lambda: [], outputs=lambda: [],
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
    # The clock: the TV's position plus the time since, while it plays, less the TV set's own delay; None while
    # paused. Each report replaces the last.
    global clock, tv_delay, now_song, ears_on, heard_by, TOKEN
    import tempfile
    T = float(int(time.time()))  # reports from just now: an old one counts as stale
    from_helper({"clock": {"playing": True, "pos": 10.0, "at": T}})
    assert abs(song_pos(T + 1.5) - 11.5) < 1e-9 and moment(11.5) is None, "no song: an effect with song=True hears None"
    tv_delay = 0.2
    assert abs(song_pos(T + 1.5) - 11.3) < 1e-9
    from_helper({"clock": {"playing": True, "pos": 30.0, "at": T + 1}})
    assert abs(song_pos(T + 1.5) - 30.3) < 1e-9, "it follows the reports"
    from_helper({"clock": {"playing": False, "pos": 31.0, "at": T + 2}})
    assert song_pos(T + 3) is None, "paused"
    tv_delay = 0.0
    # A song, from the helper: its guide read into memory, sliced by guide() (silence outside it; a duet's own part).
    lead, part2 = (np.arange(44100 * 2, dtype=np.float32) / 88200), np.full(44100 * 2, 0.5, np.float32)
    with tempfile.TemporaryDirectory() as tmp:
        for name, track in (("lead", lead), ("lead2", part2)):
            track.tofile(os.path.join(tmp, f"{name}.f32"))
        lines = [{"t": 0.0, "e": 1.0, "who": 0}, {"t": 1.0, "e": 2.0, "who": 1}]
        said = from_helper({"song": {"id": "AAAAAAAAAAA", "title": "A Song", "artist": "X", "singers": ["Ann", "Ben"], "lines": lines},
                            "guides": {"lead": os.path.join(tmp, "lead.f32"), "lead2": os.path.join(tmp, "lead2.f32")}})
    assert said == {"results": [], "wanted": False, "mix": None}, said
    guide = now_song["song"]["guide"]
    assert len(guide(0.5, 1.0)) == 22050 and guide(0.5, 1.0)[0] == lead[22050] and not guide(-1, -0.5).any() and not guide(5, 6).any()
    assert guide(1.0, 1.5, part=1)[0] == 0.5 and guide(1.0, 1.5, part=0)[0] == lead[44100], "part 2's own; part 1 has none: the lead"
    assert len(guide(1.9, 2.1)) == 8820 and not guide(1.9, 2.1)[4410:].any(), "past its end: silence"
    # An effect with song=True gets the song with each block: where it is, its lines and guide, the microphone's part.
    # One made the old way is called as before.
    seen = []
    tuned = Extra({"broken": broken, "id": "fx-tuned", "song": True, "create": lambda rate: lambda x, amount, now: (seen.append(now), x * 0.5)[1]}, rate)
    old = Extra({"broken": broken, "id": "fx-old", "create": lambda rate: lambda x, amount: x * 0.5}, rate)
    from_helper({"clock": {"playing": True, "pos": 1.25, "at": time.time()}})
    assert np.allclose(tuned(block, 1.0, moment(1.25, 1)), block * 0.5) and np.allclose(old(block, 1.0), block * 0.5) and "fx-old" not in broken
    assert seen[0]["pos"] == 1.25 and seen[0]["part"] == 1 and seen[0]["lines"] == lines and seen[0]["guide"](1.0, 1.5, seen[0]["part"])[0] == 0.5
    # A listener: create() and hear() on its own thread, fed copies; done() at the end of the song, its words for the
    # helper once. The queue drops the oldest and never waits; one that falls ten blocks behind, or raises, is off.
    got, gone = [], threading.Event()

    def counting(rate, song):
        assert song["singers"] == ["Ann", "Ben"] and song["guide_rate"] == 44100 and song["lines"] == lines and song["lines"] is not lines
        return {"hear": lambda mics, pos: got.append((mics, pos, threading.current_thread())), "done": lambda: f"Heard {len(got)}"}
    heard_by[:] = [{"id": "ear-count", "addon": "counter", "label": "Count", "tip": "", "create": counting}]
    ears_on[:] = ["ear-count"]
    stream = type("Card", (), {"samplerate": rate})()
    assert from_helper({})["wanted"] and len(ears) == 1
    mine = np.ones((128, 2), np.float32)
    for n in range(5):
        ears[0].put(mine.copy(), n / 10)
    finished = lambda check: any(check() or time.sleep(0.05) for _ in range(100))  # waits up to 5 seconds for it
    assert finished(lambda: len(got) == 5) and got[0][2] is not threading.current_thread() and [g[1] for g in got] == [0, 0.1, 0.2, 0.3, 0.4]
    assert from_helper({"song": None})["results"] == [], "words come only to a poll"
    assert finished(lambda: results) and from_helper({"clock": {"playing": False, "pos": 0, "at": time.time()}})["results"] == []
    assert from_helper({"poll": True})["results"] == [{"addon": "counter", "text": "Heard 5"}] and from_helper({"poll": True})["results"] == [], "kept for the poll, once"
    # A new party: the listener stops without a word, and the song and clock go.
    got.clear()
    from_helper({"song": {"id": "AAAAAAAAAAA", "title": "A Song", "artist": "X", "singers": ["Ann", "Ben"], "lines": lines}, "guides": {},
                 "clock": {"playing": True, "pos": 1, "at": time.time()}})
    ears[0].put(mine.copy(), 1.0)
    assert finished(lambda: got)
    from_helper({"reset": True})
    time.sleep(0.2)
    assert now_song is None and clock is None and not ears and from_helper({"poll": True})["results"] == [], "nothing said, nothing kept"
    # A clock the TV stopped sending (its page closed) counts as paused after CLOCK_STALE seconds, counted from its
    # report: handing the same clock over again (with a guide, after a reconnect) doesn't bring it back.
    quiet = {"playing": True, "pos": 10.0, "at": time.time() - CLOCK_STALE - 1}
    from_helper({"clock": quiet})
    assert song_pos(time.time()) is None
    from_helper({"clock": quiet})
    assert song_pos(time.time()) is None, "replayed, still stale"
    from_helper({"clock": {**quiet, "at": time.time()}})
    assert song_pos(time.time()) is not None
    clock = None
    # The same song handed over again under the same id (its answer was lost) carries on: no done(), same listener.
    got.clear()
    first = {"song": {"id": "AAAAAAAAAAA", "singers": ["Ann", "Ben"], "lines": lines}, "guides": {}, "qid": 7}
    from_helper(first)
    same = ears[0]
    from_helper(first)
    time.sleep(0.2)
    assert ears == [same] and same.song is not None and from_helper({"poll": True})["results"] == [], "not started again"
    # A listener of the last party still in done() when the new party starts: what it says isn't shown at the new one.
    late = threading.Event()
    heard_by[:] = [{"id": "ear-count", "addon": "counter", "label": "Count", "tip": "", "create": lambda rate, song: {
        "hear": lambda m, p: None, "done": lambda: (late.wait(5), "From the last party")[1]}}]
    from_helper({"song": {"id": "BBBBBBBBBBB", "lines": []}, "guides": {}, "qid": 8})
    ending = ears[0]
    from_helper({"song": None})
    from_helper({"reset": True})
    late.set()
    assert finished(lambda: not ending.thread.is_alive()) and from_helper({"poll": True})["results"] == [], "the old party's words are dropped"
    heard_by[:] = [{"id": "ear-count", "addon": "counter", "label": "Count", "tip": "", "create": counting}]
    from_helper({"song": {"id": "AAAAAAAAAAA", "lines": []}, "guides": {}})
    stall, started = threading.Event(), threading.Event()
    heard_by[:] = [{"id": "ear-slow", "addon": "slow", "label": "Slow", "tip": "", "create": lambda rate, song: (started.set(), {"hear": lambda m, p: stall.wait(5), "done": lambda: "never"})[1]},
                   {"id": "ear-fails", "addon": "fails", "label": "Fails", "tip": "", "create": lambda rate, song: {"hear": lambda m, p: 1 / 0, "done": lambda: "never"}}]
    ears_on[:] = ["ear-slow", "ear-fails"]
    from_helper({})
    assert started.wait(5) and finished(lambda: ears[0].hearing and ears[1].hearing)
    ears[1].put(mine.copy(), None)
    assert finished(lambda: "ear-fails" in ear_broken) and ear_broken["ear-fails"] == "it failed: division by zero"
    began = time.perf_counter()
    for _ in range(EAR_BLOCKS + 20):
        ears[0].put(mine.copy(), None)
    assert time.perf_counter() - began < 0.5, "putting never waits"
    assert ear_broken["ear-slow"] == "it is too slow to keep up with the singing" and ears[0].dropped >= 10
    stall.set()
    from_helper({"song": None})
    time.sleep(0.2)
    assert from_helper({"poll": True})["results"] == [], "one switched off says nothing at the end"
    # One whose create() takes too long overflows like one that is slow, and is switched off. One that hangs in hear()
    # lets go of the song when switched off; no other is started for it while its thread is still stuck, and once it
    # returns, the next one is.
    hang, release = threading.Event(), threading.Event()
    heard_by[:] = [{"id": "ear-late", "addon": "late", "label": "Late", "tip": "", "create": lambda rate, song: (release.wait(5), {"hear": lambda m, p: None})[1]},
                   {"id": "ear-hangs", "addon": "hangs", "label": "Hangs", "tip": "", "create": lambda rate, song: {"hear": lambda m, p: (hang.set(), release.wait(5))}}]
    ears_on[:] = ["ear-late", "ear-hangs"]
    from_helper({"song": {"id": "AAAAAAAAAAA", "lines": []}, "guides": {}})
    for _ in range(EAR_BLOCKS + 10):
        ears[0].put(mine.copy(), None)
    assert ear_broken["ear-late"] == "it took too long to start" and ears[0].song is None
    ears[1].put(mine.copy(), None)
    assert hang.wait(5)
    hung = ears[1]
    from_helper({"song": {"id": "BBBBBBBBBBB", "lines": []}, "guides": {}})
    assert hung.song is None and hung in lingering and [e.id for e in ears] == ["ear-late", "ear-hangs"], "within two seconds of ending, a new one is made"
    ears[1].end("off")
    from_helper({"song": None})
    for ear in lingering:
        ear.ended -= 3  # as if they ended three seconds ago
    from_helper({"song": {"id": "CCCCCCCCCCC", "lines": []}, "guides": {}})
    assert "ear-hangs" in held and not any(e.id == "ear-hangs" for e in ears), "still stuck: not another"
    release.set()
    assert finished(lambda: not hung.thread.is_alive())
    from_helper({})
    assert any(e.id == "ear-hangs" for e in ears) and "ear-hangs" not in held, "back once it returned"
    song_over("off")
    # In a duet only microphones 1 and 2 have a part.
    now_song = {"duet": True, "song": {"lines": [], "guide": None, "guide_rate": 44100}}
    assert [moment(1.0, k)["part"] for k in range(4)] == [0, 1, None, None]
    now_song = None
    ears_on[:], heard_by[:], tv_delay, clock, stream = [], [], 0.0, None, None
    # The TV's lead volumes, line by line in a duet: the same cases as the page's own check (test/turns.test.js).
    shared = json.loads((Path(__file__).resolve().parent.parent / "test" / "duet-gains.json").read_text(encoding="utf-8"))
    tv_vols.update(shared["set"])
    for s in shared["songs"]:
        parts = duet_parts(s["lines"]) if any("who" in line for line in s["lines"]) else []
        for c in s["cases"]:
            g = song_gains({"parts": parts, "times": [t for t, _ in parts], "split": c["split"]}, c["pos"])
            assert all(abs(g[k] - c[k]) < 1e-9 for k in ("lead", "lead1", "lead2")) and g["backing"] == 1.0, (c, g)
    tv_vols.update(lead=15, lead1=15, lead2=15, bvox=100)
    # The song reader: a track whose every sample says where it is, at 48 kHz. It follows the clock a block at a time;
    # a gap under 40 ms is left alone, a bigger one jumps with a 20 ms crossfade; paused (None) fades to silence; another
    # song comes in from silence; a volume that changes is ramped across the block, not stepped.
    where = (np.arange(48000 * 4) % 30000).astype(np.int16)
    play = {"rate": 48000.0, "tracks": {"backing": np.stack([where, where], axis=1)}, "parts": [], "times": [], "split": False}
    at = lambda block: np.round(block[:, 0] * 32768).astype(int)  # which samples a block came from
    r, one = Reader(), lambda at: {"backing": 1.0}
    first = r(play, 1000, 128, one)
    assert abs(first[0, 0]) < 1e-6 and abs(first[-1, 0] - 1127 / 32768 * 127 / 960) < 1e-6, "in from silence, over 20 ms"
    for _ in range(8):
        last = r(play, r.at, 128, one)
    assert list(at(last)) == list(range(r.at - 128, r.at)), "then the track itself, a block at a time"
    near = r.at + int(0.03 * 48000)
    assert list(at(r(play, near, 128, one))) == list(range(r.at - 128, r.at)), "30 ms out: left alone"
    far, was = r.at + 4800, r.at
    jumped = r(play, far, 128, one)
    fade = np.arange(128) / 960
    assert np.allclose(jumped[:, 0], (was + np.arange(128)) / 32768 * (1 - fade) + (far + np.arange(128)) / 32768 * fade, atol=1e-6), "100 ms out: a crossfade"
    for _ in range(8):
        last = r(play, r.at, 128, one)
    assert list(at(last)) == list(range(far + 8 * 128, far + 9 * 128)), "where the clock said"
    for _ in range(9):
        quiet = r(play, None, 128, one)
    assert not quiet.any(), "paused: silence, once faded"
    other = {**play, "tracks": {"backing": np.stack([where, where], axis=1)}}
    assert abs(r(other, 5000, 128, one)[0, 0]) < 1e-6, "another song: in from silence"
    for _ in range(8):
        r(other, r.at, 128, one)
    loud = r(other, r.at, 128, lambda at: {"backing": 0.5})
    assert abs(loud[0, 0] - (r.at - 128) / 32768) < 1e-4 and abs(loud[-1, 0] - (r.at - 1) / 32768 * (1 - 0.5 * 127 / 128)) < 1e-4, "a volume ramped, no step"
    # A duet whose first singer's slider is at 0 and the second's at 100, the lead changing hands at 1 s. The volumes are
    # those where the reader actually is: 30 ms short of the change, asked for just past it, it stays silent. A jump from
    # the muted singer to the other crossfades with the outgoing part at its own (muted) volume: nothing leaks.
    tv_vols.update(lead1=0, lead2=100)
    duet = {"rate": 48000.0, "tracks": {"lead": np.full((48000 * 3, 2), 16384, np.int16)}, "parts": [(0.0, [0]), (1.0, [1])], "times": [0.0, 1.0], "split": False}
    gains = lambda at: song_gains(duet, at)
    r = Reader()
    for k in range(10):
        r(duet, 46000 + 128 * k, 128, gains)  # in from silence, settled
    short = r.at
    held_back = r(duet, short + int(0.03 * 48000), 128, gains)
    assert short + 128 < 48000 and not held_back.any(), "short of the change, the first singer stays muted"
    r = Reader()
    for k in range(10):
        r(duet, 24000 + 128 * k, 128, gains)  # half a second in: the first singer, muted
    landed = r(duet, 96000, 128, gains)  # two seconds in: the second singer
    assert np.allclose(landed[:, 0], 0.5 * np.arange(128) / 960, atol=1e-6), "only the incoming part, fading in at its own volume"
    tv_vols.update(lead=15, lead1=15, lead2=15, bvox=100)
    # The host's early end at 18 s: never louder than the song (an output playing early with a negative timing), half at
    # 20 s, gone at 22 s. Paused 3 s into it, the part the crossfade leaves keeps its fade, it doesn't come back loud.
    global fade_pos
    fade_pos = 18.0
    assert fading(10.0) == 1.0 and fading(20.0) == 0.5 and fading(30.0) == 0.0
    steady = {"rate": 48000.0, "tracks": {"backing": np.full((48000 * 25, 2), 16384, np.int16)}, "parts": [], "times": [], "split": False}
    r = Reader()
    for k in range(10):
        song_block(r, steady, 21 + 128 * k / 48000, 128, 48000.0)
    leaving = song_block(r, steady, None, 128, 48000.0)
    assert 0 < np.abs(leaving).max() <= 0.5 * 0.25 + 1e-4, np.abs(leaving).max()
    fade_pos = None
    # The helper's route takes only its token; admin's route stays local only.
    TOKEN = "check-token"
    server = HTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        import urllib.error
        import urllib.request

        def post(path, headers):
            try:
                with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{server.server_port}{path}", data=b"{}", headers=headers), timeout=5) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, None
        assert post("/helper", {})[0] == post("/helper", {"X-OpenSing-Token": "wrong"})[0] == post("/", {"X-OpenSing-Token": "check-token"})[0] == 403
        assert post("/helper", {"X-OpenSing-Token": "check-token"}) == (200, {"results": [], "wanted": False, "mix": None})
        TOKEN = ""
        assert post("/helper", {"X-OpenSing-Token": ""})[0] == 403, "without a token of its own, nobody gets in"
    finally:
        server.shutdown()
        server.server_close()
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
    try:
        addons.loaded.clear()
        mic = addons.load_folder(Path(__file__).resolve().parent.parent / "addons" / "banana-mic")
        drivers = addons.drivers()
        addons.loaded.clear()
        assert not mic.error and list(drivers) == ["Banana mic (pretend)"], (mic.error, drivers)
        # With a song playing: listeners hear the card's blocks off its callback, with where the song is, and one that
        # raises is switched off while the voices carry on. An effect with song=True gets the song in the callback.
        blocks, nows = [], []
        heard_by[:] = [{"id": "ear-count", "addon": "counter", "label": "Count", "tip": "", "create": lambda rate, song: {"hear": lambda m, p: blocks.append((m.shape, p))}},
                       {"id": "ear-fails", "addon": "fails", "label": "Fails", "tip": "", "create": lambda rate, song: {"hear": lambda m, p: 1 / 0}}]
        ears_on[:] = ["ear-count", "ear-fails"]
        from_helper({"song": {"id": "AAAAAAAAAAA", "lines": []}, "guides": {}, "clock": {"playing": True, "pos": 10.0, "at": time.time()}})
        extras[:] = [{"id": "fx-now", "label": "Now", "tip": "", "song": True, "broken": broken, "create": lambda rate: lambda x, amount, now: (nows.append(now), x)[1]}]
        levels["fx-now1"] = 1.0
        said = apply({"on": True})
        assert said["devices"] == ["Banana mic (pretend)"] and said["on"] and said["device"] == "Banana mic (pretend)" and not said["error"], said
        assert said["mics"] == 1 and said["peaks"][0] > 0.1 and said["ms"] == 10, "it heard the tune, through the driver's stream"
        assert finished(lambda: len(blocks) == 40) and all(s == (480, 1) and 9.9 < p < 10.5 for s, p in blocks), blocks[:3]
        assert finished(lambda: ear_broken.get("ear-fails") == "it failed: division by zero")
        assert [x["error"] for x in apply({})["listeners"]] == ["", "it failed: division by zero"]
        assert len(nows) == 40 and all(9.9 < n["pos"] < 10.5 and n["part"] is None and n["lines"] == [] for n in nows), nows[:2]
        song_over()
        extras[:], heard_by[:], ears_on[:] = [], [], []
        added[:] = [[] for _ in added]
        del levels["fx-now1"]
        # Three listeners at most: a fourth is refused, and the Sound tab told. The TV's sound delay is in milliseconds.
        said = apply({"ears": ["a", "b", "c", "d", "a"], "tv_delay": 120})
        assert ears_on == ["a", "b", "c"] and said["error"] == "Only 3 listeners can be on at once" and said["tv_delay"] == 120 and tv_delay == 0.12, said
        ears_on[:], tv_delay, clock = [], 0.0, None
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
        # Outputs: the party's sound, made in the callback and handed over off it. Clocked is a driver whose stream calls
        # back when told (feed), 128 frames at 48 kHz. Microphone 1 plain and at full volume, so the voices are what it hears.
        STALL = 60.0

        class Clocked:
            def __init__(self, callback):
                self.samplerate, self.latency, self.callback = 48000.0, 0.003, callback

            def start(self):
                pass

            def close(self):
                pass

            def feed(self, n=1):
                for _ in range(n):
                    out = np.zeros((128, 2), np.float32)
                    self.callback(np.full((128, 1), 0.2, np.float32), out, 128, None, None)
                return out
        drivers["Clocked"] = {"name": "Clocked", "inputs": 1, "outputs": 2, "open": lambda callback: made.setdefault("Clocked", Clocked(callback))}
        levels.update(mic1=1.0, rev1=0.0, echo1=0.0)
        got, opened, gate = {}, [], {name: threading.Event() for name in ("open", "close")}

        def output(name, play=None, open_wait=None, close_wait=None):
            def open(rate, channels):
                opened.append((name, rate, channels))
                assert not open_wait or open_wait.wait(10)
                got[name] = []
                return {"play": play or got[name].append, "close": lambda: (not close_wait or close_wait.wait(10), got[name].append("closed"))}
            return {"id": f"out-{name}", "addon": name, "label": name.title(), "tip": "", "open": open}
        mixes_heard = []
        heard_by[:] = [{"id": "ear-mixed", "addon": "mixed", "label": "Mixed", "tip": "", "mix": True,
                        "create": lambda rate, song: {"hear": lambda m, p, mix: mixes_heard.append((p, mix))}}]
        ears_on[:] = ["ear-mixed"]
        sent_by[:] = [output("room"), output("ahead")]
        said = apply({"on": True, "device": "Clocked", "outputs": [{"id": "out-room", "song": 50, "voices": 25, "timing": 0}, {"id": "out-ahead", "voices": 0, "timing": 500}]})
        assert said["on"] and said["outs"] == [{"id": "out-room", "song": 50, "voices": 25, "timing": 0}, {"id": "out-ahead", "song": 100, "voices": 0, "timing": 500}], said
        assert [o["error"] for o in said["outputs"]] == ["", ""] and from_helper({})["mix"] == 48000.0, said
        card = made["Clocked"]
        assert finished(lambda: len(sending) == 2 and all(o.playing for o in sending)) and sorted(opened) == [("ahead", 48000.0, 2), ("room", 48000.0, 2)]
        # Between songs: the voices alone, at each output's volume. The card gets the voices as before.
        assert np.allclose(card.feed(), 0.2)
        assert finished(lambda: got["room"] and got["ahead"]) and np.allclose(got["room"][-1], 0.05) and not got["ahead"][-1].any()
        # A song: its tracks at the card's rate, int16 stereo. The backing is silent until 10.25 s; the lead is 0.25 left and
        # -0.25 right, at the TV's lead slider (40). At 10 s the output with no timing hasn't reached the backing; the one
        # 500 ms ahead has. A track that isn't one of the song's is left out.
        n = 48000 * 30
        backing = np.zeros((n, 2), np.int16)
        backing[int(10.25 * 48000):] = 16384
        with tempfile.TemporaryDirectory() as tmp:
            backing.tofile(os.path.join(tmp, "backing.s16"))
            np.tile(np.array([[8192, -8192]], np.int16), (n, 1)).tofile(os.path.join(tmp, "lead.s16"))
            said = from_helper({"song": {"id": "AAAAAAAAAAA", "lines": []}, "qid": 9, "guides": {}, "tracks_rate": 48000.0,
                                "tracks": {name: os.path.join(tmp, f"{name}.s16") for name in ("backing", "lead")} | {"other": os.path.join(tmp, "lead.s16")},
                                "clock": {"playing": True, "pos": 10.0, "at": time.time(), "vol": {"lead": 40, "loud": 5}}})
        assert said["mix"] == 48000.0 and sorted(now_song["play"]["tracks"]) == ["backing", "lead"] and tv_vols["lead"] == 40 and "loud" not in tv_vols
        playing = now_song["play"]
        last = lambda name: got[name][-1]

        def settle():  # ten blocks, past any crossfade, each output's last one in hand
            heard = len(mixes_heard)
            for name in got:
                got[name].clear()
            card.feed(10)
            assert finished(lambda: all(len(got[o.id[4:]]) >= 10 for o in sending) and (not ears or len(mixes_heard) >= heard + 10))
        settle()
        assert np.allclose(last("room"), [[0.5 * 0.1 + 0.05, 0.5 * -0.1 + 0.05]], atol=1e-4), last("room")[0]
        assert np.allclose(last("ahead"), [[0.5 + 0.1, 0.5 - 0.1]], atol=1e-4), last("ahead")[0]
        # Later in the song: the mix is the tracks at the TV's volumes, at the output's song volume, plus the voices at
        # theirs. A listener with mix=True hears the same at full volumes, with where the song is.
        from_helper({"clock": {"playing": True, "pos": 20.0, "at": time.time(), "vol": {"lead": 40}}})
        settle()
        assert np.allclose(last("room"), [[0.5 * 0.6 + 0.05, 0.5 * 0.4 + 0.05]], atol=1e-4), last("room")[0]
        assert np.allclose(mixes_heard[-1][1], [[0.6 + 0.2, 0.4 + 0.2]], atol=1e-4) and 19.9 < mixes_heard[-1][0] < 20.5, mixes_heard[-1]
        # Paused: the song fades to silence, the voices carry on. Ended early by the host: it fades out over 4 s, as on the TV.
        from_helper({"clock": {"playing": False, "pos": 20.0, "at": time.time()}})
        settle()
        assert np.allclose(last("room"), 0.05, atol=1e-4), last("room")[0]
        # The fade counts in song time from where it started: paused two seconds into it and played again, it carries on
        # from there, as on the TV, whose fade pauses with its sound.
        from_helper({"clock": {"playing": True, "pos": 20.0, "at": time.time(), "fade": 18.0}})
        settle()
        assert np.allclose(last("room"), [[0.5 * 0.6 * 0.5 + 0.05, 0.5 * 0.4 * 0.5 + 0.05]], atol=0.02), last("room")[0]
        from_helper({"clock": {"playing": False, "pos": 20.0, "at": time.time() - 5, "fade": 18.0}})
        from_helper({"clock": {"playing": True, "pos": 20.0, "at": time.time(), "fade": 18.0}})
        settle()
        assert np.allclose(last("room"), [[0.5 * 0.6 * 0.5 + 0.05, 0.5 * 0.4 * 0.5 + 0.05]], atol=0.02), last("room")[0]
        # A clock for another queue entry (the helper missed a song change): this song's tracks stay silent.
        from_helper({"clock": {"playing": True, "pos": 20.0, "at": time.time(), "qid": 10}})
        settle()
        assert np.allclose(last("room"), 0.05, atol=1e-4), last("room")[0]
        from_helper({"clock": {"playing": True, "pos": 20.0, "at": time.time(), "qid": 9}})
        settle()
        assert np.allclose(last("room"), [[0.5 * 0.6 + 0.05, 0.5 * 0.4 + 0.05]], atol=1e-4), last("room")[0]
        # The same tracks delivered again (a retry) are left as they are; replaced ones are let go a second later, here.
        with tempfile.TemporaryDirectory() as tmp:
            backing.tofile(os.path.join(tmp, "backing.s16"))
            from_helper({"qid": 9, "tracks": {"backing": os.path.join(tmp, "backing.s16")}, "tracks_rate": 48000.0})
        assert now_song["play"] is playing
        # Tracks at another rate than the card's (it opened again elsewhere): silent until the helper decodes them again.
        with tempfile.TemporaryDirectory() as tmp:
            backing.tofile(os.path.join(tmp, "backing.s16"))
            said = from_helper({"qid": 9, "tracks": {"backing": os.path.join(tmp, "backing.s16")}, "tracks_rate": 44100.0,
                                "clock": {"playing": True, "pos": 20.0, "at": time.time()}})
        # The old ones are let go here only once the callback has finished a whole block after the one under way then.
        kept = lambda: any(x is playing for r in retired for x in r[1])
        assert said["mix"] == 48000.0 and now_song["play"]["rate"] == 44100.0 and kept()
        card.feed(1)
        tune_ears()
        assert kept(), "the block under way when they were let go may still hold them"
        card.feed(1)
        tune_ears()
        assert not kept(), "a whole block since: let go here, off the callback"
        settle()
        assert np.allclose(last("room"), 0.05, atol=1e-4), last("room")[0]
        # A song whose first clock already says the host ended it early (the helper was away): it fades, not full volume.
        with tempfile.TemporaryDirectory() as tmp:
            backing.tofile(os.path.join(tmp, "backing.s16"))
            np.tile(np.array([[8192, -8192]], np.int16), (n, 1)).tofile(os.path.join(tmp, "lead.s16"))
            from_helper({"song": {"id": "BBBBBBBBBBB", "lines": []}, "qid": 12, "guides": {}, "tracks_rate": 48000.0,
                         "tracks": {name: os.path.join(tmp, f"{name}.s16") for name in ("backing", "lead")},
                         "clock": {"playing": True, "pos": 20.0, "at": time.time(), "fade": 18.0, "qid": 12}})
        assert fade_pos == 18.0
        settle()
        assert np.allclose(last("room"), [[0.5 * 0.6 * 0.5 + 0.05, 0.5 * 0.4 * 0.5 + 0.05]], atol=0.02), last("room")[0]
        ears_on[:], heard_by[:] = [], []
        # Its add-on loaded again (its settings changed): opened again as it is now.
        sent_by[:] = [output("room"), output("ahead")]
        opened.clear()
        # Each only once its last thread has returned, at the next request after that (the Sound tab's poll, a clock).
        assert finished(lambda: apply({}) and sorted(opened) == [("ahead", 48000.0, 2), ("room", 48000.0, 2)] and len(sending) == 2 and all(o.playing for o in sending)), opened
        # One that is too slow, and one that raises, are switched off with why; the voices carry on. Three at once are too many.
        sent_by[:] = [output("room"), output("slow", play=lambda b: time.sleep(0.05)), output("raises", play=lambda b: 1 / 0)]
        said = apply({"outputs": [{"id": "out-slow"}, {"id": "out-raises"}, {"id": "out-room"}]})
        assert said["error"] == "Only 2 outputs can be on at once" and [o["id"] for o in said["outs"]] == ["out-slow", "out-raises"], said
        assert finished(lambda: all(o.playing for o in sending))
        assert np.allclose(card.feed(OUT_BLOCKS + 40), 0.2), "the voices carry on"
        said = apply({})
        assert [o["error"] for o in said["outputs"]] == ["", "it is too slow to keep up with the sound", "it failed: division by zero"], said["outputs"]
        assert not sending and sum(o["dropped"] for o in said["outputs"]) == 0, "switched off: not playing, nothing more dropped"
        # One whose open() hangs overflows and is switched off; one whose close() hangs, switched off, isn't opened again
        # while its thread is stuck, and is once it returns. Switching one off and on again tries it afresh.
        sent_by[:] = [output("late", open_wait=gate["open"]), output("sticky", close_wait=gate["close"])]
        apply({"outputs": [{"id": "out-late"}, {"id": "out-sticky"}]})
        assert finished(lambda: any(o.id == "out-sticky" and o.playing for o in sending))
        card.feed(OUT_BLOCKS + 40)
        assert apply({})["outputs"][0]["error"] == "it took too long to open"
        sticky = next(o for o in sending if o.id == "out-sticky")
        apply({"outputs": []})
        assert sticky.ending and sticky in lingering and "out-late" not in out_broken, "switched off: why is forgotten"
        assert sticky.reader is None and not sticky.blocks, "stuck, it keeps neither the song nor its queue"
        assert not any(o.id == "out-sticky" for o in apply({"outputs": [{"id": "out-sticky"}]}) and sending), "not opened again while its close() runs"
        sticky.ended -= 3  # as if it had been stuck for three seconds: the Sound tab says so
        said = apply({"outputs": [{"id": "out-sticky"}]})
        assert said["outputs"][1]["error"].startswith("it is stuck") and not sending, said["outputs"]
        gate["close"].set()
        gate["open"].set()
        assert finished(lambda: not sticky.thread.is_alive())
        assert apply({})["outputs"][1]["error"] == "" and finished(lambda: sending and sending[0].playing), "back once it returned"
        # Late blocks: the card calls back in real time from a thread of its own, 128 frames at 48 kHz, for two seconds,
        # with the song playing and two outputs on, one copying each block into a ring as an output with a device of its
        # own does. A block is late if its callback hasn't finished when the next one is due (a card with two buffers
        # would click). Then again with the second output's play() keeping Python busy for 1.5 ms of every block (a
        # pure-Python loop, holding Python's lock), at Python's usual switch interval and at the voice mix's: shown, not
        # checked, as how late that is depends on this computer.
        ring = np.zeros((48000, 2), np.float32)

        def copying(block):
            ring[:len(block)] = block
        spins = 200000
        began = time.perf_counter()
        for _ in range(spins):
            pass
        spins = int(spins * 0.0015 / (time.perf_counter() - began))

        def busy(block):
            for _ in range(spins):
                pass

        def realtime(blocks):
            period, late, heard = 128 / 48000, 0, np.full((128, 1), 0.2, np.float32)
            start = time.perf_counter()
            for i in range(blocks):
                due = start + i * period
                if due > time.perf_counter():
                    time.sleep(due - time.perf_counter())
                card.callback(heard, np.zeros((128, 2), np.float32), 128, None, None)
                late += time.perf_counter() > due + period
            return late
        from_helper({"clock": {"playing": True, "pos": 20.0, "at": time.time()}})
        now_song["play"] = playing  # the tracks at the card's rate again
        lates = {}
        for second, interval in (("copying", 0.001), ("busy", 0.005), ("busy", 0.001)):
            sent_by[:] = [output("room"), output(second, play=copying if second == "copying" else busy)]
            apply({"outputs": [{"id": "out-room"}, {"id": f"out-{second}"}]})
            assert finished(lambda: apply({}) and len(sending) == 2 and all(o.playing for o in sending))
            sys.setswitchinterval(interval)
            done_in = {}
            t = threading.Thread(target=lambda: done_in.setdefault("late", realtime(750)))
            t.start()
            t.join(30)
            lates[second, interval] = done_in["late"]
            assert [o["error"] for o in apply({})["outputs"]] == ["", ""], "neither fell behind"
        print(f"Late blocks at 128 frames with two outputs on: {lates['copying', 0.001]} of 750. With one keeping Python busy 1.5 ms a block: "
              f"{lates['busy', 0.001]} of 750 at a 1 ms switch interval, {lates['busy', 0.005]} at Python's usual 5 ms.")
        assert lates["copying", 0.001] <= 750 // 20, lates
        apply({"on": False, "outputs": []})
        assert not sending
    finally:
        sd, STALL, OPENING, drivers = real_sd, real_stall, real_opening, {}
        sys.modules["sounddevice"] = real_sd
        close()
    print("ok")


if __name__ == "__main__":
    # A thread holding Python's lock (an output's or a listener's) lets go after 1 ms rather than 5, so the sound card's
    # callback, which needs it, isn't held up past a block of 128 frames (2.7 ms).
    sys.setswitchinterval(0.001)
    if "--check" in sys.argv:
        demo()
    else:
        # The helper holds a pipe to this program. When the helper stops, the pipe closes and so does this.
        threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
        PRESETS = load_extras()
        threading.Thread(target=watch_extras, daemon=True).start()
        # One request at a time, on the main thread: an ASIO driver only loads on the thread that started first.
        HTTPServer(("127.0.0.1", PORT), Page).serve_forever()
