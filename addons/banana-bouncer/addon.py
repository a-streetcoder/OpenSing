"""Banana bouncer: an example of a party rule (request_gate) that decides each guest's request before it is queued.

It turns down a song that is already waiting, being sung or being decided, or was sung in the last hour (the card sets
how long; 0 lets a song come back once it has been sung), and sends to the host a second song from a guest while
someone who sang lately has none waiting. Anything else gets in.

Try it:  python helper/addons.py try addons/banana-bouncer gate title=Respect singer=Ann queue=respect:Bob
         python helper/addons.py try addons/banana-bouncer gate title=Respect singer=Ann queue=Hello sung=Other:Bob
"""
import time

MINUTES = 60  # how long a sung song stays fresh, until the host says otherwise


def setup(opensing):
    def minutes():
        return int(opensing.settings.get("minutes", MINUTES))

    def decide(request, party):
        waiting = party["queue"] + party["waiting"] + party["deciding"] + ([party["now"]] if party["now"] else [])
        if any(x["song"] == request["song"] for x in waiting):
            return "no", f"{request['title']} is already in the bunch. Pick another banana!"
        lately = [h for h in party["history"] if h["how"] == "sung" and minutes() and time.time() - h["at"] < minutes() * 60]  # skipped or removed: not sung
        if any(h["song"] == request["song"] for h in lately):
            return "no", f"{request['title']} was sung not long ago. Let it ripen a little, then ask again!"
        singer = request["singer"].lower()
        has = {x["singer"].lower() for x in waiting}
        others = {h["singer"].lower() for h in lately} - {singer}
        if singer in has and others - has:  # someone who sang lately has nothing waiting: their turn first
            return "host"
        return "in"

    def save(values):
        given = values.get("minutes", MINUTES)
        n = int(float(MINUTES if given in ("", None) else given))  # 0: a song may come back once sung
        if not 0 <= n <= 180:
            raise opensing.Problem("Minutes: from 0 to 180")
        opensing.settings.set("minutes", n)
        return f"Saved. A song sung rests {n} minutes." if n else "Saved. Only songs waiting are turned away."

    def status():
        lately = f", or sung in the last {minutes()} minutes" if minutes() else ""
        return {"text": f"Turns away a song already waiting{lately}. A second song while others have none goes to you.",
                "values": {"minutes": minutes()}}

    opensing.request_gate(decide)
    opensing.card(
        note="Keeps the bunch fresh: no song twice in a row, and everyone gets a turn before anyone gets two.",
        fields=[{"name": "minutes", "label": "Minutes before a song can come back", "kind": "slider", "min": 0, "max": 180, "step": 15}],
        actions=[{"name": "save", "label": "Save", "primary": True, "run": save}],
        status=status,
    )
