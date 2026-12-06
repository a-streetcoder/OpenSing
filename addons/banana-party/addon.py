"""Banana party: an OpenSing add-on.

A banana look for the TV, a "banana note" on every request, and a vote: while someone sings, guests give them
1 to 5 bananas. The votes show on the guests' More tab and on the host's card on the Live tab, and the host can
announce the top three to everybody.
"""
import threading

BANANAS = {"1": 1, "2": 2, "3": 3, "4": 4, "5": 5}


def clean(text, limit=40):
    """A name, made safe to show: no control or direction characters, one line, short."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(text or ""))
    return " ".join(text.split())[:limit]


def blank():
    return {"names": {},      # {singer's name, lower-cased: the name as first written}
            "votes": {},      # {singer: {"<qid>|<guest id>": bananas}}: one vote per guest per performance
            "stage": None,    # {"qid", "singer"} while a song is being sung
            "announce": False, "last": ""}


def standings(state):
    """[(bananas, votes, name)], most bananas first."""
    rows = [(sum(v.values()), len(v), state["names"].get(k, k)) for k, v in state["votes"].items() if v]
    return sorted(rows, key=lambda r: (-r[0], r[2].casefold()))


def setup(opensing):
    banana = opensing.image("banana.svg")
    opensing.tv_look(logo="Banana Party", css=f"""
        :root {{ --gel: #ffd60a; --gel2: #8fd14f; --both: #ff9f1c; --deep: #2a1b06; --pale: #fff4c2; }}
        body {{ background: radial-gradient(circle at 25% 15%, #7a5410, #2a1b06 70%) !important; }}
        #logo {{ color: #ffd60a; }}
        #logo::before {{ content: ""; display: inline-block; width: 1.3em; height: 1.3em; margin-right: .3em;
                         vertical-align: -.3em; background: url("{banana}") center / contain no-repeat; }}
        #extra, .box {{ background: #ffd60a; color: #2a1b06; border-color: #2a1b06; }}
    """)   # nothing here moves, hides or shrinks #join or #qr

    opensing.request_fields([{"name": "banana", "label": "Banana note", "placeholder": "A few words with your song"}])

    lock = threading.Lock()   # guests press at the same time, and events arrive on other threads
    saved = opensing.settings.get("state", None)
    state = {**blank(), **saved} if isinstance(saved, dict) else blank()

    def changed():
        """Save, and tell everybody. Call with the lock held, so the newest state is the one shown last."""
        # ponytail: the whole state is rewritten on every vote; fine for a party, split it if one ever gets huge
        opensing.settings.set("state", state)
        rows = standings(state)
        top = [f"{i}. {name[:20]} {bananas}" for i, (bananas, _, name) in enumerate(rows[:3], 1)]
        table = [f"{i}. {name}: {bananas} banana{'' if bananas == 1 else 's'} from {votes} vote{'' if votes == 1 else 's'}"
                 for i, (bananas, votes, name) in enumerate(rows, 1)]

        now = "Nobody is singing."
        stage = state["stage"]
        if stage:
            got = [n for b, n in state["votes"].get(stage["singer"], {}).items() if b.startswith(f"{stage['qid']}|")]
            now = f"Singing now: {state['names'].get(stage['singer'], '')}. "
            now += "No votes yet." if not got else (
                f"{len(got)} vote{'' if len(got) == 1 else 's'}, average {sum(got) / len(got):.1f} ("
                + ", ".join(f"{got.count(n)} gave {n}" for n in (5, 4, 3, 2, 1) if got.count(n)) + ").")

        opensing.show("more", "\n".join([now, "Bananas in all:" if table else "No bananas yet."] + table[:18]))
        opensing.show("host", "\n".join([now] + ([f"Last: {state['last']}."] if state["last"] else [])
                                        + (table[:17] or ["No bananas yet."])
                                        + ["The top three is being announced." if state["announce"] else ""]).strip())
        said = state["announce"]
        opensing.show("guests", ("Top three bananas: " + (" · ".join(top) or "no votes yet") + ".") if said else "")
        opensing.show("tv", "\n".join(["Top bananas"] + (top or ["No votes yet"])) if said else "")

    def singer_of(entry):
        """The key of the entry's singer, remembering the name. Call with the lock held."""
        name = clean(entry.get("singer")) or "Somebody"
        return state["names"].setdefault(name.casefold(), name).casefold()

    # --- Guests: five choices on the song being sung.
    def rate(entry, guest, choice):
        bananas = BANANAS.get(str(choice).strip())
        if bananas is None:
            raise opensing.Problem("Choose 1 to 5 bananas.")
        who = clean(guest.get("name")) or "A guest"
        with lock:
            key = singer_of(entry)
            name = state["names"][key]
            if who.casefold() == key:
                raise opensing.Problem("You can't give bananas to yourself.")
            ballots = state["votes"].setdefault(key, {})
            ballot = f"{entry['qid']}|{guest['id']}"   # the id, not the name: names are not unique
            again = ballot in ballots
            ballots[ballot] = bananas                  # voting again replaces the vote
            state["last"] = f"{who} gave {name} {bananas}"
            changed()
            total = sum(ballots.values())
        return f"{'Changed to' if again else 'You gave'} {bananas} banana{'' if bananas == 1 else 's'} for {name}, who has {total} in all."

    opensing.now_buttons(["1", "2", "3", "4", "5"], rate, title="Bananas for the singer")
    opensing.guest_card("Banana votes", note="While someone sings, give them 1 to 5 bananas on the song at the top "
                                             "of your page. Press again to change your mind. The count is below.")

    def started(entry):   # can come twice for one song (a restart in the middle): the same qid, the same performance
        with lock:
            state["stage"] = {"qid": entry["qid"], "singer": singer_of(entry)}
            changed()

    def ended(entry):
        with lock:
            key = singer_of(entry)
            got = [n for b, n in state["votes"].get(key, {}).items() if b.startswith(f"{entry['qid']}|")]
            state["last"] = f"{state['names'][key]} got {sum(got)} from {len(got)} vote{'' if len(got) == 1 else 's'} for that song"
            if state["stage"] and state["stage"]["qid"] == entry["qid"]:
                state["stage"] = None
            changed()

    opensing.on("song_started", started)
    opensing.on("song_ended", ended)

    # --- The host: a card on the Live tab. The votes are written on it as they arrive.
    def announce(on):
        def run(values):
            with lock:
                state["announce"] = on
                changed()
            return "The top three is on the guests' phones and the TV, and follows the votes." if on else "Taken away."
        return run

    def reset(values):
        if str(values.get("confirm", "")).strip().upper() != "CLEAR":
            raise opensing.Problem("Nothing was cleared. Write CLEAR in the box first.")
        with lock:   # a song may be playing: keep who is singing, and whether the top three is announced
            stage, said = state["stage"], state["announce"]
            name = state["names"].get(stage["singer"]) if stage else None
            state.clear()
            state.update(blank(), stage=stage, announce=said)
            if stage:
                state["names"][stage["singer"]] = name
            changed()
        return "All votes are cleared."

    opensing.host_card(
        "Banana votes",
        note="Guests give 1 to 5 bananas to whoever is singing. The votes show here as they arrive.",
        fields=[{"name": "confirm", "label": "To clear all votes for a new party, write CLEAR"}],
        actions=[{"name": "announce", "label": "Announce the top three", "run": announce(True), "primary": True},
                 {"name": "hide", "label": "Stop announcing", "run": announce(False)},
                 {"name": "reset", "label": "Clear all votes", "run": reset}])
