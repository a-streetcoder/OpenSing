"""Banana skip: an example of sending a guest to a page of their own (a "link" in a press's answer), here to pay.

A guest presses Skip the queue on their own waiting song. Their phone shows what it costs and a button to Stripe's
checkout page, where they pay. This add-on asks Stripe every few seconds whether they have, and then moves the song to
next up (move_queue), or asks the host first. No server is needed, and no card number ever comes near OpenSing.

It is a demo: it takes Stripe's test keys only, and Stripe's test card is 4242 4242 4242 4242, any date to come and any
CVC. One for real would also need what a shop needs (terms, receipts, refunds). A payment is refunded in Stripe's
dashboard, not here.

It has a thread that asks Stripe while someone is paying, so it doesn't say "sleeps".

Try it:  python helper/addons.py try addons/banana-skip event queue_changed songs=3 --then queue qid=3 as=Bob
"""
import threading
import time

API = "https://api.stripe.com/v1/checkout/sessions"
TEST = ("sk_test_", "rk_test_")
CURRENCIES = [{"value": "eur", "label": "Euro"}, {"value": "gbp", "label": "Pounds"}, {"value": "usd", "label": "US dollars"}]
OPEN = 31 * 60  # seconds a payment page stays open: Stripe wants 30 minutes at least
EVERY = 3       # seconds between two looks at Stripe


def setup(opensing):
    kept, party, Problem = opensing.settings, opensing.party, opensing.Problem
    lock, creating = threading.Lock(), threading.Lock()
    payments = {}  # Stripe's id: {"qid", "title", "singer", "url", "paid"}; in opensing.party too, for a restart
    queue = {"now": None}  # the qids waiting, in order, once known
    looking, news = threading.Event(), []

    def price():
        return f"{kept.get('price', 100) / 100:.2f} {kept.get('currency', 'eur').upper()}"

    def stripe(method, path="", key=None, **data):
        import requests
        r = requests.request(method, API + path, data=data or None, auth=(key or opensing.secrets.get("key"), ""), timeout=15)
        r.raise_for_status()
        said = r.json()
        if said.get("livemode") is not False:
            raise ValueError("Stripe says this is not a test")
        return said

    def tell(line):
        opensing.log(line)
        news.append(line)
        opensing.show("host", "\n".join(news[-5:][::-1]))

    def keep():  # with the lock
        party.set("payments", payments)

    def forget(sid):
        with lock:
            payments.pop(sid, None)
            keep()

    def skip(entry, guest):
        if entry.get("singer_id") != guest["id"]:
            raise Problem("You can only skip the queue with your own song.")
        if not opensing.secrets.get("key"):
            raise Problem("The host hasn't set this up yet.")
        if (queue["now"] or [None])[0] == entry["qid"]:
            return "You're next already. Keep your bananas."
        with creating:  # two presses at once make one payment
            with lock:
                mine = next((p for p in payments.values() if p["qid"] == entry["qid"] and not p.get("gone")), None)
            if mine and mine["paid"]:
                return "It's paid. Your song is on its way up."
            if not mine:
                try:
                    said = stripe("POST", mode="payment", success_url="https://opensing.app/", expires_at=int(time.time()) + OPEN, **{
                        "line_items[0][quantity]": 1, "line_items[0][price_data][currency]": kept.get("currency", "eur"),
                        "line_items[0][price_data][unit_amount]": kept.get("price", 100),
                        "line_items[0][price_data][product_data][name]": f"Skip the queue: {entry['title']}"[:200]})
                except Exception as e:
                    opensing.log(f"Stripe didn't make a payment: {type(e).__name__}")
                    raise Problem("The payment page can't be reached now. Your song stays where it is.")
                mine = {"qid": entry["qid"], "title": entry["title"], "singer": entry["singer"], "url": said["url"], "paid": False}
                with lock:
                    payments[said["id"]] = mine
                    keep()
                look()
        return {"text": f"Next up for {price()}. This is a test, so no real money. You need internet on this phone. Pay, then come back to this tab.", "link": mine["url"]}

    def land(sid, p):
        """It is paid: up it goes, once. Kept as paid until then, so a restart in between still moves it."""
        with lock:
            p["paid"] = True
            keep()
        if p.get("gone"):
            tell(f"{p['singer']} paid for {p['title']}, but that party is over. Refund it in Stripe.")
        else:
            ask = kept.get("ask", False)
            try:
                opensing.move_queue(p["qid"], 0, ask=ask)
                tell(f"{p['singer']} paid to skip the queue with {p['title']}." + (" It waits for your OK." if ask else ""))
            except Problem:  # sung or taken out meanwhile
                tell(f"{p['singer']} paid for {p['title']}, but it has left the queue. Refund it in Stripe.")
        forget(sid)

    def one(sid, p):
        if p["paid"]:
            return land(sid, p)
        said = stripe("GET", f"/{sid}")
        if said["payment_status"] == "paid":
            return land(sid, p)
        if said["status"] == "expired":
            return forget(sid)
        if said["status"] == "open" and (p.get("gone") or (queue["now"] is not None and p["qid"] not in queue["now"])):
            stripe("POST", f"/{sid}/expire")  # its song has left: nobody should pay for it any more
            forget(sid)

    def watch():
        while True:
            with lock:
                now = list(payments.items())
                if not now:
                    looking.clear()
                    return
            for sid, p in now:
                try:
                    one(sid, p)
                except Exception as e:  # no internet for a moment, or paid just as it was closed: the next look sees
                    opensing.log(f"Asking Stripe again: {type(e).__name__}")
            time.sleep(EVERY)

    def look():
        with lock:
            if looking.is_set() or not payments:
                return
            looking.set()
        threading.Thread(target=watch, daemon=True).start()

    def ready():
        with lock:
            payments.update(party.get("payments", {}))
        look()

    def changed(now):
        queue["now"] = [x["qid"] for x in now]

    def new_party():
        queue["now"] = None
        news.clear()
        with lock:
            for p in payments.values():
                p["gone"] = True  # the same qid is another song now
            keep()

    def answered(answer):
        if answer["why"] == "turned down":
            tell("You turned down a song that was paid for. Refund it in Stripe.")

    def save(values):
        key = str(values.get("key") or "").strip()
        if key and not key.startswith(TEST):
            raise Problem("This is a demo: it takes a Stripe test key only. One starts with sk_test_ or rk_test_.")
        try:
            cents = round(float(str(values.get("price") or "1").replace(",", ".")) * 100)
        except (ValueError, OverflowError):
            cents = 0
        if not 50 <= cents <= 9900:
            raise Problem("The price must be from 0.50 to 99.")
        if key:
            opensing.secrets.set("key", key)
        kept.set("price", cents)
        kept.set("currency", values.get("currency") if values.get("currency") in [c["value"] for c in CURRENCIES] else "eur")
        kept.set("ask", bool(values.get("ask")))
        return f"Saved. A skip costs {price()}, in test money."

    def status():
        has = bool(opensing.secrets.get("key"))
        return {"text": f"On. A skip costs {price()}, in test money." if has else "Add a Stripe test key.",
                "values": {"price": f"{kept.get('price', 100) / 100:.2f}", "currency": kept.get("currency", "eur"), "ask": kept.get("ask", False)}}

    opensing.on("ready", ready)
    opensing.on("queue_changed", changed)
    opensing.on("party_started", new_party)
    opensing.on("move_answered", answered)
    opensing.queue_button("Skip the queue", skip)
    opensing.host_card("Banana skip", note="Who paid to skip the queue. A demo: only test money. Set the price in the Add-ons tab.")
    opensing.card(note="The test key is in Stripe's dashboard, under Developers. It is kept in this computer's keychain.",
                  fields=[{"name": "key", "label": "Stripe test key", "kind": "secret"},
                          {"name": "price", "label": "Price", "placeholder": "1.00"},
                          {"name": "currency", "label": "Currency", "kind": "choice", "options": CURRENCIES},
                          {"name": "ask", "label": "Ask me before a song moves", "kind": "switch"}],
                  actions=[{"name": "save", "label": "Save", "primary": True, "run": save}], status=status)
