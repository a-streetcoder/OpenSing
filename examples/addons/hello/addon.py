"""The example add-on from docs/addons.md: a card with one saved value, and a store with one song.
Copy this folder, rename it, and change it.

Try it in OpenSing: the Add-ons tab, Add one from a folder, and choose this folder. Then search for "hello" in
Add a song. Or from the command line, without the app:

    python helper/addons.py try examples/addons/hello
    python helper/addons.py try examples/addons/hello find hello
    python helper/addons.py try examples/addons/hello fetch hello-addon
    python helper/addons.py try examples/addons/hello browse
    python helper/addons.py try examples/addons/hello save greeting=Ciao
"""
import shutil
from pathlib import Path

HERE = Path(__file__).parent
SONG = "hello-addon"  # a song's id: exactly 11 letters, digits, - or _


def setup(opensing):
    # --- Its card, in the Add-ons tab. OpenSing draws it from this description; status() fills it in.
    def status():
        greeting = opensing.settings.get("greeting", "Hello")
        return {"text": f"It says: {greeting}. Songs made since it was installed: {opensing.settings.get('made', 0)}.",
                "values": {"greeting": greeting}}

    def save(values):
        greeting = values.get("greeting", "").strip()
        if not greeting:
            raise opensing.Problem("Type a greeting first.")
        opensing.settings.set("greeting", greeting)
        return "Saved."

    opensing.card(
        note="An example. It keeps a greeting, and has one short song: search for “hello” in Add a song.",
        fields=[{"name": "greeting", "label": "Greeting", "placeholder": "Hello"}],
        actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
        status=status,
    )

    # --- A store: somewhere finished songs are kept. This one keeps a single song, in this folder.
    def song():
        return {"id": SONG, "title": opensing.settings.get("greeting", "Hello"), "artist": "The Add-ons", "duration": 12, "kind": "audio"}

    def find(text):
        """Called as the host types in Add a song."""
        return [song()] if "hello" in text.lower() else []

    def browse(page):
        """Called when the host browses this store in Add a song, a page at a time: page 0 first."""
        return {"items": [song()] if page == 0 else [], "more": False}

    def fetch(song, folder, progress):
        """Called when a song is added. Return None for a song this store doesn't have: OpenSing then makes it."""
        if song != SONG:
            return None
        progress("Getting it from the example add-on")
        for name in ("backing.m4a", "lead.m4a", "lyrics.json"):  # the three files every song has
            shutil.copyfile(HERE / f"hello-{name}", folder / name)
        return {"title": opensing.settings.get("greeting", "Hello"), "artist": "The Add-ons", "duration": 12, "lyrics": "aligned",
                "stats": {"from": "hello add-on"}, "files": ["backing.m4a", "lead.m4a", "lyrics.json"]}

    opensing.store(find, fetch, browse=browse)

    # --- Events: count the songs made or added on this computer.
    opensing.on("song_made", lambda song: opensing.settings.set("made", opensing.settings.get("made", 0) + 1))
