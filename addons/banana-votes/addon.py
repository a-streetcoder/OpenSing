"""Banana votes: an example of moving songs in the queue (move_queue), straight away or with the host's OK.

Guests press Ripe! on a song waiting in the queue (queue_button), once each, and not on their own. When a song has
enough votes (the card says how many: 3 to start with) it moves up one place: once the host accepts the move, or
straight away with "Ask the host first" off. Its votes start again when it moves up or the host is asked, and go when
it leaves the queue. move_answered says when the host turned a move down.

Its words are in i18n/: en.json, and Italian and Japanese (opensing.text). Each phone, the TV and admin say them in their
own language.

Try it:  python helper/addons.py try addons/banana-votes event queue_changed songs=3 --then queue qid=3 as=Bob --then queue qid=3 as=Cat --then queue qid=3 as=Dan
         python helper/addons.py try addons/banana-votes event move_answered qid=3 accepted=no
"""
import threading

VOTES = 3  # how many make a song ripe, until the host says otherwise


def setup(opensing):
    queue, votes, lock = [], {}, threading.Lock()  # the qids waiting, in order (queue_changed); who voted for each
    fresh = threading.Event()  # just started: votes are kept in memory only, so the labels the party still has are old

    def need():
        return int(opensing.settings.get("votes", VOTES))

    def ask():
        return bool(opensing.settings.get("ask", True))

    say = opensing.text

    def rule(key):  # "status" or "saved": how many votes, and whether the host is asked
        return say(f"{key}.{'ask' if ask() else 'now'}", n=need())

    def changed(now):
        if fresh.is_set():  # the first queue since it started: take its old labels off
            fresh.clear()
            for x in now:
                if x["qid"] not in votes:  # a vote since it started keeps its label
                    opensing.label(x["qid"], "")
        with lock:
            queue[:] = [x["qid"] for x in now]
            for qid in [q for q in votes if q not in queue]:  # sung or taken out: its votes go with it
                del votes[qid]

    def ripe(entry, guest):
        qid = entry["qid"]
        if entry.get("singer_id") == guest["id"]:
            return say("ripe.own")
        with lock:
            mine = votes.setdefault(qid, set())
            if guest["id"] in mine:
                return say("ripe.twice")
            mine.add(guest["id"])
            place = queue.index(qid) if qid in queue else -1
            if len(mine) < need() or place <= 0:
                opensing.label(qid, say("label.votes", n=len(mine)))
                return say("ripe.first") if place == 0 else say("ripe.more", n=max(0, need() - len(mine)))
            del votes[qid]  # it moves up, or the host is asked: the count starts again
        opensing.label(qid, "")
        opensing.move_queue(qid, place - 1, ask=ask())
        return say("ripe.asked") if ask() else say("ripe.moved")

    def answered(answer):
        if answer["why"] == "turned down":
            opensing.label(answer["qid"], say("label.no"))

    def save(values):
        n = int(float(values.get("votes") or VOTES))
        if not 1 <= n <= 20:
            raise opensing.Problem(say("votes.range"))
        opensing.settings.set("votes", n)
        opensing.settings.set("ask", bool(values.get("ask")))
        return rule("saved")

    opensing.on("ready", fresh.set)
    opensing.on("queue_changed", changed)
    opensing.on("party_started", lambda: votes.clear())
    opensing.on("move_answered", answered)
    opensing.queue_button(say("button"), ripe)
    opensing.card(
        note=say("card.note"),
        fields=[{"name": "votes", "label": say("card.votes"), "kind": "slider", "min": 1, "max": 20, "step": 1},
                {"name": "ask", "label": say("card.ask"), "kind": "switch"}],
        actions=[{"name": "save", "label": say("card.save"), "primary": True, "run": save}],
        status=lambda: {"text": rule("status"), "values": {"votes": need(), "ask": ask()}},
    )
