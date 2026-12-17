"""Live reactions: guests tap an emoji while someone sings, and it floats up the TV with their name.

Parts used: now_buttons (the emoji), burst (one per tap; OpenSing draws, moves, fades and caps them),
song_started / song_ended (count, then a total on the TV), host_card + now_buttons_on (the host's off switch).

OpenSing only passes one of our labels and draws all text plain, so the one thing left to guard is a single
guest flooding the TV's dozen-a-second allowance: each guest id gets TAPS reactions per PER seconds.
"""
import threading
import time
from collections import Counter, deque

EMOJI = ["👏", "🔥", "😂", "❤️", "🙌", "🎤"]   # six labels at most
TAPS, PER = 6, 3.0                            # per guest


def setup(opensing):
    lock = threading.Lock()
    s = {"qid": None, "total": Counter(), "taps": {}}   # the song being sung, its count, {guest id: recent tap times}

    def reset(qid=None):   # call with `lock` held
        s.update(qid=qid, total=Counter(), taps={})

    def react(entry, guest, choice):
        now = time.monotonic()
        with lock:
            if entry["qid"] != s["qid"]:      # song_started was missed (the add-on was loaded mid-song)
                reset(entry["qid"])
            mine = s["taps"].setdefault(guest["id"], deque())
            while mine and now - mine[0] > PER:
                mine.popleft()
            if len(mine) >= TAPS:
                raise opensing.Problem("Easy! Give it a second.")
            mine.append(now)
            s["total"][choice] += 1
        opensing.burst(choice, by=guest["name"][:14])   # once per tap; OpenSing drops what the TV can't take
        return f"{choice} is floating up the TV for {entry['singer']}."

    opensing.now_buttons(EMOJI, react, title="React")

    def started(entry):
        with lock:
            if entry["qid"] != s["qid"]:      # the same qid twice is the same performance: keep its count
                reset(entry["qid"])
        opensing.show("tv", "")               # the last singer's total goes

    def ended(entry):
        with lock:
            total = s["total"] if entry["qid"] == s["qid"] else Counter()
            reset()
        n = sum(total.values())
        if n and entry.get("how") == "sung":
            # ponytail: stays until the next song starts (or a new party, or Switch off); add a timer if that's too long
            opensing.show("tv", f"{entry['singer']}: {n} reaction{'' if n == 1 else 's'}\n"
                                + "  ".join(f"{e}×{k}" for e, k in total.most_common()))

    def new_party():
        with lock:
            reset()
        opensing.show("tv", "")

    opensing.on("song_started", started)
    opensing.on("song_ended", ended)
    opensing.on("party_started", new_party)
    # Each start begins with the reactions on, and the host card's switch says so.
    def start_on():
        opensing.now_buttons_on(True)
        opensing.show("host", "")
        try:
            opensing.show("switch", "on")
        except opensing.Problem:
            pass   # an OpenSing before 0.2.7 shows two buttons instead
    opensing.on("ready", start_on)

    # --- For the host during the party (Live tab, and their phone).
    def switch(on):
        def run(values):
            opensing.now_buttons_on(on)
            if not on:
                opensing.show("tv", "")
            opensing.show("host", "Reactions are on." if on else "Reactions are off: the buttons are hidden.")
            return "Reactions are on." if on else "Reactions are off."
        return run

    opensing.host_card("Live reactions", note="Guests' emoji float up the TV while someone sings.",
                       actions=[{"name": "off", "label": "Off", "run": switch(False), "switch": "off"},
                                {"name": "on", "label": "On", "run": switch(True), "switch": "on"}])
