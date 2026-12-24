"""Banana bar: an example of request fields that fill themselves in (request_fields' fill), and of a guest card behind a
PIN (guest_card's pin).

A guest who asks for a song can order something from the bar with it. What a singer ordered with a song is remembered,
and filled in the next time they ask for it; with another song, what they ordered last. The orders are on a card on the
guests' phones, under More, that only opens with the PIN: whoever is behind the bar types it once on their own phone.
The PIN is on this add-on's card in admin, for the host to read out. It is changed on its card on the Live tab; another
PIN closes the guest card again. The Live card's button runs in the helper, as the orders do, so the two can't write over each other's settings.

Try it:  python helper/addons.py try addons/banana-bar event song_requested singer=Ann order=split --then fill singer=Ann --then guest served n=1
         python helper/addons.py try addons/banana-bar event ready --then host save pin=2468 --then pin 2468 --then pin 1111
"""
import secrets
import threading

MENU = [{"value": "smoothie", "label": "Banana smoothie"}, {"value": "split", "label": "Banana split"},
        {"value": "neat", "label": "A banana, neat"}, {"value": "rocks", "label": "A banana, on the rocks"}]
NAMES = {x["value"]: x["label"] for x in MENU}
SONGS = 50     # how many songs' orders are kept for each singer
SINGERS = 200  # and for how many singers


def setup(opensing):
    lock = threading.Lock()  # guests order at the same time
    kept, tonight = opensing.settings, opensing.party  # tonight: gone with the party

    def show(orders):
        opensing.show("more", "\n".join(f"{o['n']}. {NAMES[o['order']]} for {o['singer']}" for o in orders[:20]) or "No orders. Have a banana yourself.")

    def ready():
        if not kept.get("pin"):  # nobody has set one yet: the card must not be open to everyone meanwhile
            set_pin(f"{secrets.randbelow(10000):04d}")
        opensing.show("host", f"The PIN is {kept.get('pin')}.")
        show(tonight.get("orders", []))

    def set_pin(pin):
        with lock:
            kept.set("pin", pin)
        opensing.refresh()  # the card closes for whoever typed the one before
        opensing.show("host", f"The PIN is {pin}.")

    def usual(request, guest):
        """What this singer had with this song, or else last time: a guest's form is filled in with it."""
        had = kept.get("usual", {}).get(request["singer"].lower(), {})
        return {"order": had.get(request["song"], had.get("last", ""))}

    def requested(request):
        order = request["notes"].get("order", "")
        with lock:
            everyone = kept.get("usual", {})
            had = everyone.pop(request["singer"].lower(), {})  # and back in at the end: the oldest go first
            had.pop(request["song"], None)
            had.update({request["song"]: order, "last": order})
            for old in [s for s in had if s != "last"][:-SONGS]:
                del had[old]
            everyone[request["singer"].lower()] = had
            for old in list(everyone)[:-SINGERS]:
                del everyone[old]
            kept.set("usual", everyone)
            if order in NAMES:
                n = tonight.get("n", 0) + 1
                tonight.set("n", n)
                orders = [*tonight.get("orders", []), {"n": n, "order": order, "singer": request["singer"]}]
                tonight.set("orders", orders)
                show(orders)

    def served(values, guest):
        with lock:
            orders = tonight.get("orders", [])
            done = next((o for o in orders if str(o["n"]) == values.get("n", "").strip()), None)
            if not done:
                raise opensing.Problem("There's no order with that number.")
            orders.remove(done)
            tonight.set("orders", orders)
            show(orders)
        return f"Served: {NAMES[done['order']]} for {done['singer']}."

    def save(values):
        pin = str(values.get("pin") or "").strip()
        if not (pin.isascii() and pin.isdigit() and 4 <= len(pin) <= 12):
            raise opensing.Problem("The PIN must be 4 to 12 digits.")
        set_pin(pin)
        return "Saved. Whoever is behind the bar types it once more."

    opensing.on("ready", ready)
    opensing.on("song_requested", requested)
    opensing.on("party_started", ready)  # what was shown went with the last party
    opensing.request_fields([{"name": "order", "label": "From the banana bar", "kind": "choice", "options": MENU}], fill=usual)
    opensing.guest_card("Banana bar", note="For whoever is behind the bar.",
                        fields=[{"name": "n", "label": "Order number", "placeholder": "3"}],
                        actions=[{"name": "served", "label": "Served", "primary": True, "run": served}],
                        pin=lambda: kept.get("pin"))
    opensing.card(note="Change the PIN on the Live tab.", status=lambda: {"text": f"The PIN is {kept.get('pin') or 'on its way'}."})
    opensing.host_card("Banana bar", note="Guests can order from the banana bar with their song. Whoever is behind the bar opens Banana bar under More on their own phone, and types the PIN.",
                       fields=[{"name": "pin", "label": "Another PIN (4 to 12 digits)"}],
                       actions=[{"name": "save", "label": "Save", "primary": True, "run": save}])
