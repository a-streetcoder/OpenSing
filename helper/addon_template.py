"""What `python addons.py new <folder> <parts...>` writes: a working add-on with the parts asked for, each one small
enough to read and ready to change. docs/addons.md says what each part is for."""
import json

PARTS = {
    "card": '''
    # --- Its card, in the Add-ons tab. OpenSing draws it; status() fills it in each time the helper starts.
    def save(values):
        opensing.settings.set("note", values.get("note", "").strip())
        return "Saved."

    opensing.card(
        note="What this add-on does, in a sentence or two.",
        fields=[{"name": "note", "label": "A setting", "placeholder": "Type something"}],
        actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
        status=lambda: {"text": f"The setting is: {opensing.settings.get('note', '') or 'not set'}.",
                        "values": {"note": opensing.settings.get("note", "")}},
    )
''',
    "effect": '''
    # --- A voice effect: a slider on every microphone, in the Sound tab. create(rate) runs once for each microphone;
    # process runs for every small block of its sound, so it must be quick (numpy on the whole block, no files).
    def create(rate):
        import numpy as np

        def process(samples, amount):   # amount is the slider: above 0, up to 1
            return np.tanh(samples * (1 + amount * 20)) * 0.3   # a fuzzy, overdriven voice, held to a safe loudness

        return process

    opensing.effect("fuzz", label="Fuzz", create=create, tip="The voice breaks up, like a small speaker turned up too far.")
    opensing.preset("Fuzzy", {"rev": 15, "fuzz": 50})   # a ready-made mix that uses it
''',
    "format": '''
    # --- A file type: files with this extension in the music folder are listed, and play without being made.
    def read(path, folder, progress):
        # Write backing.m4a, lead.m4a and lyrics.json into folder, then say what the song is (docs/addons.md,
        # "A finished song"). Until this is written, say why the file can't be used.
        raise opensing.Problem(f"{path.name} can't be read yet: read() in this add-on isn't written")

    opensing.format([".xyz"], read=read, name="XYZ karaoke")
''',
    "lyrics": '''
    # --- A place to find lyrics, asked first when a song is made. Return the words as text, or None to pass.
    def find(song):   # {"title", "artist", "duration", "file"}
        return None

    opensing.lyrics(find)
''',
    "finish": '''
    # --- A last step when a song is made: its finished files are in folder and may be changed in place.
    def last_step(folder, song):   # {"id", "title", "artist", "duration", "lyrics", "file"}
        opensing.log(f"made {song['title']}: {sorted(p.name for p in folder.iterdir())}")

    opensing.finish(last_step)
''',
    "store": '''
    # --- A store: somewhere finished songs are kept. find is asked as the host types in Add a song; fetch when one
    # of its songs is added. Return None from fetch for a song this store doesn't have. browse lists them all, a
    # page at a time, when the host browses the store with nothing typed.
    def find(text):
        return []   # [{"id", "title", "artist", "duration", "kind": "audio"}]; an id is 11 letters, digits, - or _

    def fetch(song, folder, progress):
        return None

    def browse(page):
        return {"items": [], "more": False}   # page 0 first; songs as find returns them, more=True if there's another page

    opensing.store(find, fetch, browse=browse)
''',
    "source": '''
    # --- A source: somewhere songs come from. search is asked when the host searches; get saves a song's audio.
    def search(text):
        return []   # [{"id", "title", "artist", "duration"}]; an id is 11 letters, digits, - or _

    def get(song, folder):
        raise opensing.Problem("get() in this add-on isn't written yet")   # save the audio in folder; return (its path, None)

    opensing.source(search, get)
''',
    "maker": '''
    # --- A maker: somewhere else songs are made (another machine, a service). It becomes a choice under Making
    # songs, in Settings. make() gets the song's audio and writes the finished song into folder.
    def make(folder, progress, original, info, title, artist):
        # Write backing.m4a, lead.m4a and lyrics.json into folder, then return
        # {"title", "artist", "duration", "lyrics", "stats"} (docs/addons.md, "A finished song").
        raise opensing.Problem("make() in this add-on isn't written yet")

    opensing.maker("my-maker", label="My maker", make=make)
''',
    "soundcard": '''
    # --- A sound card's layout, for the voice mix: which of its inputs are microphones and which outputs the voices
    # go to, counted from 1 as printed on the card. match is text in the card's name as the Sound tab lists it.
    opensing.sound_card("Name Of The Card", inputs=[1, 2], outputs=[1, 2])
''',
    "look": '''
    # --- A look for the TV, worn while this add-on is on: css added after the page's own. It can restyle everything
    # except the join code, which must stay where guests can scan it (docs/addons.md lists the page's parts).
    opensing.tv_look(logo="My party", css="""
        :root { --gel: #7df9ff; --gel2: #ff7ad9; --deep: #0b0b2a; --pale: #e8e8ff; }
        body { background: radial-gradient(circle at 30% 20%, #23235e, #0b0b2a 70%) !important; }
        #lyrics { font-family: Georgia, serif; }
    """)
''',
    "request": '''
    # --- More to fill in when a guest asks for a song. The host sees it on that song in the queue.
    opensing.request_fields([{"name": "note", "label": "A note for the host", "placeholder": "Anything to say?"}])
    opensing.on("song_requested", lambda request: opensing.log(f"{request['singer']} asked for {request['title']}: {request['notes']}"))
''',
    "colours": '''
    # --- More colours for singers to choose: the colour, a dark shade for backgrounds, a pale one for text.
    opensing.colours([{"name": "Hot pink", "c": "#ff4fa3", "deep": "#3a0a22", "pale": "#ffe6f2"}])
''',
    "vote": '''
    # --- Voting on who sings next: a button on each song in the guests' queue, and a label the host sees on it.
    # The host moves a song up if they agree: the order of the queue stays theirs.
    import threading
    votes, lock = {}, threading.Lock()   # {qid: the names that voted}; guests press from several threads at once

    def vote(entry, guest):
        with lock:
            names = votes.setdefault(entry["qid"], set())
            if guest["name"] in names:
                raise opensing.Problem("You've voted for this one already.")
            names.add(guest["name"])
            count = len(names)
        opensing.label(entry["qid"], f"{count} vote{'' if count == 1 else 's'}")
        return f"Voted for {entry['singer']}."

    opensing.queue_button("Vote", vote)
''',
    "host": '''
    # --- For the host, during the party: a card on admin's Live tab (it is on their phone too), a button on each
    # song in the queue, and words shown to everybody.
    def announce(values):
        text = values.get("say", "").strip()
        opensing.show("guests", text)   # a line at the top of every guest's page; "" takes it away
        opensing.show("tv", text)       # a box on the TV
        opensing.show("host", f"Showing: {text}" if text else "Nothing is showing.")
        return "Everyone can see it." if text else "Taken away."

    opensing.host_card("Announce", note="Tell everyone something. Leave it empty to take it away.",
                       fields=[{"name": "say", "label": "What to say"}],
                       actions=[{"name": "go", "label": "Announce", "run": announce, "primary": True}])
    opensing.host_button("Shout out", lambda entry: (opensing.show("tv", f"Next up: {entry['singer']}!"), "On the TV.")[1])
''',
    "wayin": '''
    # --- Another way in for guests than the host's Wi-Fi. OpenSing gives a door on this computer (opensing.door) and
    # shows the address you say. Getting guests to that door, and keeping that safe, is this add-on's job.
    def open_up():
        if not opensing.door:
            return
        # Start your tunnel or relay here, sending its traffic to opensing.door and keeping the Host header guests
        # used. Then say where guests join: the QR code opens the address, and the TV writes `shown`.
        address = opensing.settings.get("address", "")   # e.g. "https://party.example.com"
        if address:
            opensing.join_address(address, shown=address.split("//", 1)[-1])

    opensing.on("ready", open_up)
''',
    "rate": '''
    # --- Rating the song being sung: a few choices on every guest's page while someone sings, counted per song and
    # shown to everyone on this add-on's guest card (the More tab).
    import threading
    scores, lock = {}, threading.Lock()   # {qid: {guest id: stars}}

    def rate(entry, guest, choice):   # guest: {"name", "id"}; choice: the label pressed
        with lock:
            scores.setdefault(entry["qid"], {})[guest["id"]] = int(choice)   # pressing again changes their vote
            mine = scores[entry["qid"]]
            text = f"{entry['singer']}: {sum(mine.values()) / len(mine):.1f} from {len(mine)} vote{'' if len(mine) == 1 else 's'}"
        opensing.show("more", text)
        return f"You gave {entry['singer']} {choice}."

    opensing.now_buttons(["1", "2", "3", "4", "5"], rate, title="Rate")
    opensing.guest_card("Ratings", note="How everyone is voting.")
    opensing.on("song_started", lambda entry: opensing.show("more", f"{entry['singer']} is singing. No votes yet."))
''',
    "guest": '''
    # --- Something more for guests to do, on their phones (a More tab on their page). OpenSing draws the card in
    # its own look; a press runs here, in the helper, and the answer goes back to that guest.
    def cheer(values, guest):   # guest: {"name": the name they joined with}
        who = values.get("for", "").strip()
        if not who:
            raise opensing.Problem("Say who for.")
        return f"{guest['name']} cheers for {who}!"

    opensing.guest_card("Cheer", note="Cheer for whoever is singing.", fields=[{"name": "for", "label": "Who for"}],
                        actions=[{"name": "cheer", "label": "Cheer", "run": cheer, "primary": True}])
''',
    "events": '''
    # --- Events. ready: the helper has started, and opensing.server and opensing.auth are set.
    opensing.on("ready", lambda: opensing.log("ready"))
    opensing.on("song_made", lambda song: opensing.log(f"a song was made: {song['title']}"))
''',
}


def write(folder, parts):
    """Writes addon.json and addon.py into a new folder. Returns the lines to print."""
    unknown = [p for p in parts if p not in PARTS]
    if unknown or not parts:
        return [f"Choose parts from: {', '.join(PARTS)}. For example:  new my-addon card effect"], False
    name = "".join(c if c.isalnum() else "-" for c in folder.name.lower()).strip("-")[:40] or "my-addon"
    if folder.exists() and any(folder.iterdir()):
        return [f"{folder} already has files in it. Choose a new folder."], False
    folder.mkdir(parents=True, exist_ok=True)
    title = name.replace("-", " ").capitalize()
    code, needs = "".join(PARTS[p] for p in parts), {"songs": ("server", "auth"), "keychain": ("secrets",)}
    import addons
    used = "\n".join(x for x in code.splitlines() if not x.lstrip().startswith("#"))
    asks = [p for p, (_, calls) in addons.PERMISSIONS.items() if any(f"opensing.{c}" in used for c in (*calls, *needs.get(p, ())))]
    (folder / "addon.json").write_text(json.dumps({"name": name, "title": title, "description": "One line that says what it does.",
                                                   "version": "0.1.0", "api": 1, "permissions": asks}, indent=2) + "\n", encoding="utf-8")
    (folder / "addon.py").write_text(f'"""{title}: an OpenSing add-on. docs/addons.md says what each part below is for."""\n\n\n'
                                     "def setup(opensing):" + code, encoding="utf-8")
    return [f"Made {folder} with: {', '.join(parts)}.", f"Next:  python helper/addons.py try {folder}",
            "In OpenSing: the Add-ons tab, Add one from a folder."], True
