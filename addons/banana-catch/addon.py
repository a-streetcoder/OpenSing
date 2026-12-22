"""Banana catch: an example of an add-on with pages of its own (opensing.page, docs/addons.md).

Three pages, one in each place: phone.html is the game, on the guests' phones; tv.html drops bananas down the TV and
shows the best three; host.html is the host's list, with New round. Each runs in a sealed frame. They send this file
something with opensing.send, and it tells them all the scores with page_send.

Try it without the app:
    python helper/addons.py try addons/banana-catch page guests '{"caught": 12}' as=Ann
"""
import threading
import time

MOST = 30  # bananas one game drops (DROPS in phone.html): a page can send anything, so a score above it isn't one


def setup(opensing):
    # Each guest's best of this round, by their id: two guests may share a name. Kept until a new party begins
    # (opensing.party), as this file is loaded again whenever the host switches any add-on on or off.
    best, lock = opensing.party.get("best", {}), threading.Lock()

    def tell(caught=0):
        top = sorted(best.values(), key=lambda b: -b["score"])[:20]
        opensing.page_send({"top": top, "caught": caught, "at": time.time()})  # at: a page may be told the same twice

    def played(data, guest):
        score = data.get("caught") if isinstance(data, dict) else None
        if type(score) is not int or not 0 <= score <= MOST:
            raise opensing.Problem("That's not a score any monkey would believe.")
        with lock:
            was = best.get(guest["id"], {"score": 0})["score"]
            best[guest["id"]] = {"name": guest["name"], "score": max(was, score)}
            opensing.party.set("best", best)
            place = 1 + sum(b["score"] > max(was, score) for b in best.values())
            tell(score)
        return {"best": max(was, score), "place": place, "record": score > was}

    def new_round(data, guest):
        with lock:
            best.clear()
            opensing.party.set("best", best)
            tell()
        return True

    read = lambda name: (opensing.folder / name).read_text(encoding="utf-8")
    opensing.page("guests", read("phone.html"), title="Banana catch", run=played, height=440)
    opensing.page("tv", read("tv.html"))
    opensing.page("host", read("host.html"), title="Banana catch", run=new_round, height=220)
    opensing.on("ready", tell)
    opensing.on("party_started", lambda: new_round(None, None))
