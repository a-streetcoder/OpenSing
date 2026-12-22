"""Banana trivia: an example of an add-on that asks for a permission ("permissions" in addon.json, docs/addons.md).

In the break before a song, it looks its artist up on Wikipedia and puts a line about them on the TV. That needs the
internet, so addon.json lists "internet", and the host reads that before installing it. Take the word out of the list
and the lookup is refused, with the reason on the add-on's row.

Try it:  python helper/addons.py try addons/banana-trivia event break_started artist="Aretha Franklin"
"""
import textwrap
import threading
import urllib.parse

MUSIC = ("singer", "band", "music", "rapper", "group", "songwriter", "duo", "composer", "vocal", "dj")  # so Queen isn't a chess piece


def about(artist):
    """A sentence about an artist from Wikipedia, or "" when it has none that is about music."""
    import requests
    for title in (artist, f"{artist} (band)", f"{artist} (singer)"):
        r = requests.get("https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(title.replace(" ", "_"), safe=""),
                         headers={"User-Agent": "opensing-banana-trivia"}, timeout=5)
        if not r.ok:
            continue
        page = r.json()
        if page.get("type") == "standard" and any(w in page.get("description", "").lower() for w in MUSIC):
            return f"{page['title']}: {page['description']}."
    return ""


def setup(opensing):
    now = {"break": None}  # the break on now, so a slow answer doesn't land on the song after it

    def started(brk):
        now["break"] = brk["id"]
        # On a thread of its own: the other add-ons hear of the break after this returns, and Wikipedia may be slow.
        threading.Thread(target=look_up, args=(brk,), daemon=True).start()

    def look_up(brk):
        import requests  # here, not above: slow to load, and only needed now
        artist = ((brk.get("next") or {}).get("artist") or "").strip()
        try:
            said = about(artist) if artist else ""
        except requests.RequestException as e:  # no internet, or not allowed it: a break without trivia
            return opensing.log(f"Wikipedia couldn't be asked: {e}")
        if said and now["break"] == brk["id"]:
            opensing.show("tv", "\n".join(textwrap.wrap("🍌 " + said, 40)[:4]))

    def ended(_):
        now["break"] = None
        opensing.show("tv", "")

    opensing.on("break_started", started)
    opensing.on("break_ended", ended)
