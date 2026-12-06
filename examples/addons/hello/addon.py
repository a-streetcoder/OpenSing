"""The example add-on from docs/addons.md. Copy this folder, rename it, and change it.

To try it: Settings, Add-ons, Load from a folder, and choose this folder.
"""


def setup(opensing):
    def status():
        return {"text": f"It says: {opensing.settings.get('greeting', 'Hello')}",
                "values": {"greeting": opensing.settings.get("greeting", "Hello")}}

    def save(values):
        greeting = values.get("greeting", "").strip()
        if not greeting:
            raise opensing.Problem("Type a greeting first.")
        opensing.settings.set("greeting", greeting)
        return "Saved."

    opensing.card(
        note="An example. It keeps a greeting, and adds one result to Add a song when you search for it.",
        fields=[{"name": "greeting", "label": "Greeting", "placeholder": "Hello"}],
        actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
        status=status,
    )

    # A store: somewhere finished songs are kept. This one has nothing to give, so fetch always passes.
    def find(text):
        if "hello" not in text.lower():
            return []
        return [{"id": "hello-addon", "title": f"{opensing.settings.get('greeting', 'Hello')} from an add-on",
                 "artist": "OpenSing", "duration": 0, "kind": "audio"}]

    def fetch(song, folder, progress):
        return None

    opensing.store(find, fetch)

    # Events: count the songs made on this computer.
    opensing.on("song_made", lambda song: opensing.settings.set("made", opensing.settings.get("made", 0) + 1))
