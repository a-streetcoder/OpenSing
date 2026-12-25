# Building an OpenSing add-on: one page for AI assistants

You are helping someone build an add-on for OpenSing, a karaoke app that makes karaoke songs from the host's own music.
This page is complete: you need nothing else to build one. The longer guide for people is [addons.md](addons.md).
It describes OpenSing 0.2.7. A part marked "since 0.2.7" needs `"opensing": "0.2.7"` in `addon.json` (below), so an
older OpenSing says the add-on needs an update instead of failing in `setup`.

## The rules

The parts below are things to build with, not kinds of add-on: one add-on may register any number of them.

Add-ons belong to the host. Only the host installs, switches or removes one, in the OpenSing app on their own
computer. Guests never can: a part that shows on the guests' page or the TV is the host's add-on changing that
page, not a way for the people using that page to add to it.

1. An add-on is a **folder** with `addon.json` and `addon.py` (a pack, below, has only `addon.json`). Other files may sit next to them, in that folder only
   (no subfolders), with names made of letters, digits, `.`, `-` and `_`, starting with a letter, digit or `_`, 60
   characters at most; 30 files at most, each up to 5 MB, to be installed from a marketplace. Python's own `__pycache__` folder doesn't
   count: ignore it, and don't publish it.
2. `addon.py` defines `setup(opensing)`. OpenSing calls it when its helper starts, and again
   whenever the add-on is loaded or woken. Everything the add-on offers
   is registered there, by calling methods on `opensing`. Do nothing slow in `setup`.
3. It is Python 3.10+, running on the host's computer, since 0.2.8 in a program of its own that OpenSing's helper starts. No sandbox, but since 0.2.8 OpenSing refuses what
   `"permissions"` in `addon.json` doesn't list: `internet`, `songs` (`opensing.server`, `auth`, `songs`, `update_song`,
   `keep`, `remove`, `lists`, `set_lists`), `party` (`move_queue`, `swap_queue`, `request_gate`, `join_address`),
   `microphones` (`effect`, `mix_effect`, `listener`, `output`, `driver`), `keychain` (`opensing.secrets`). Always write
   the field, with only what the code uses, `[]` for nothing. Without it the host is told it can use everything.
4. It can only do what is listed under **The API**. It cannot set a rule for whose turn it is, skip or remove songs in the
   queue, run its own code on the TV, phone or admin pages outside the sealed frame of `opensing.page`, or restyle the phone and admin
   pages, which always keep OpenSing's look. (It can restyle the TV page with CSS, add a card for guests on their phones, has its
   own card in admin, and since 0.2.7 can turn requests away with `request_gate` and move waiting songs with
   `move_queue`.) What is planned and not built, such as turn rules, is on the [roadmap](addons-roadmap.md). Say so if asked for one.
5. Check every change with the `try` command (**Check your work**). Don't say it works until `try` on each part says
   `That has the right shape.` (A plain `try <folder>` only lists what it offers.)
6. Passwords, tokens and passes go in `opensing.secrets`, never in `opensing.settings`, a file, or the log.
7. To tell someone something went wrong, `raise opensing.Problem("Plain words.")` from any function you register:
   whoever was waiting sees those words. Any other exception is logged and treated as no answer: from `find`, no
   results; from `fetch`, as if the store didn't have the song; from an event handler, nothing; from a button, a
   plain "That didn't work".

## How it behaves (read this once)

- **Where your code runs.** `setup`, events, and every function you register for a source, store, file type, lyrics,
  last step, step, maker, song effect, request gate, guest card, host card and button run in your
  add-on's own program, in threads (before 0.2.8, inside OpenSing's helper; where this page says "in the helper", it
  means there). A `card` action (the Add-ons tab) runs in a **separate process**. An effect, a driver, a
  listener and an output run in the **voice mix**, another process.
  They share nothing in memory: only `opensing.settings` and `opensing.secrets`.
- **`opensing.tv_css(css)` and `opensing.scene(name, seconds=5, text="", solid=False)`: an animation of your own on the TV.**
  `solid=True` makes the scene a screen of its own (the page beneath is covered while it shows): use it at
  `song_ended`, or the page's own "who is next" shows through your scene. Scenes and bursts show wherever the TV
  page is: the TV window, a Chromecast, and admin's preview.
  `tv_css` (call it in `setup`; 100,000 characters at most, a second call replaces the first) adds styles to the TV
  page whatever look it wears; every add-on's are added. A scene's `name` is lower-case letters, digits and hyphens;
  `text` is cut to 60 characters. `scene`
  puts `<div class="scene scene-NAME">` over the page for `seconds` (30 at most), holding `<b>text</b>` when there
  is text and forty empty `<i>` elements (`i:nth-of-type(n)`), then takes it away. Your styles draw and move it:
  fireworks, confetti, a curtain. One scene at a time; a new one replaces the last. No scripts, as for a look, and
  the join code must stay clear: styles or a scene that cover it take all added styles off. Prefix your class and
  keyframe names with the add-on's name. `addons/fireworks` is one, with applause when a song starts.
- **`opensing.show(where, text, seconds=8)`**: with `seconds` (no default) the words go away again by themselves
  after that long.
- **`opensing.burst(text, by=None, where="right", phones=False)`**: `where` is `"right"` (the strip beside the
  lyrics), `"left"` or `"across"` the whole width; `phones=True` floats it up every guest's phone too. It floats something up the TV that fades in about three seconds, like a reaction
  in a video call: `text` is an emoji or a word (8 characters at most), `by` a name written small under it (14).
  OpenSing draws and moves it, in a strip on the right clear of the lyrics. It passes on a dozen a second and shows
  thirty at once; the rest are dropped, so call it once for each tap and don't batch. Nothing is kept. A look can
  restyle it as `.burst`. Under `try` it prints `burst('🔥', by='Bob')`.
- **`opensing.now_buttons_on(False)`** hides this add-on's `now_buttons` on every phone, and `True` shows them
  again: a host's off switch. It lasts until changed, also across a restart and a new party.
- **OpenSing lays out every place add-ons share, and you can't change that.** Each add-on gets a part of its
  own there, in the order the add-ons were loaded, and parts never overlap: each host card on the Live tab is one
  line (its title, the first line of your `show("host", ...)` words, its fields and buttons; the note and all your
  words open behind an (i) at its end); guests' cards are stacked under More;
  the guests' line shows two lines from each of four add-ons at most; the TV's box shows six lines from one add-on,
  or three lines each from up to three, and cuts the rest. So put what matters first, keep lines short, and don't
  count on being the only add-on. A crowd of add-ons is part of OpenSing's own checks.
- **All `show`, `label` and `burst` text is drawn as plain text.** Each `show` goes to every screen at once: keep
  it to a few a second. A guest's name is 20 characters at most. OpenSing only calls a `now_buttons` `run` with one
  of your choices' values. A label is 12 characters at most, a value 30 (an emoji counts as its code points).
- **`show`, `label`, `burst` and `join_address` work from anywhere in the helper once it is `ready`**: an event handler, any
  `run`, a maker at work, a thread of your own, as often as you like. They do nothing in a `card` action or under a
  plain `try` (where `try` prints what would have been shown).
- **Who may `raise opensing.Problem`:** every function you register. Its words reach whoever was waiting: the host
  for a `card`, `host_card`, `host_button`, source, store, file type or maker; the guest for a `guest_card`,
  `queue_button` or `now_buttons`; whoever pressed it for a `song_button`. A song whose maker or source raised it is marked failed, with Try again.
- **One of each per add-on:** `card`, `guest_card`, `host_card`, `queue_button`, `host_button`, `song_button`, `now_buttons`,
  `tv_look`, `tv_css`, `request_fields` (one call, up to four fields), `request_gate`, `song_effect`. A second call
  replaces the first, except `song_effect`, which raises `opensing.Problem`. **As many as you like:** makers, effects,
  listeners, outputs, presets, file types, sound cards, drivers; `colours` takes up to six.
- **Button labels** are cut to 20 characters (`queue_button`, `host_button`, `song_button`); `now_buttons` labels to 12.
- **Fields** everywhere are dicts with `"name"`, `"label"`, and `"kind"`: `"text"` (default) or `"choice"` with
  `"options": [...]`, and on a `card` also `"secret"`, `"switch"`, `"slider"`, `"folder"`, `"list"`. An option is a text, or
  `{"value", "label"}` (`value` 30 characters at most for buttons and effects, 60 in a field): people see the label, your code gets the value. On
  a guest or host card it starts on the first option; on a request it starts empty.
- **A guest** is `{"name", "id"}`. Names are what guests typed and are not unique. `id` is theirs for the whole
  party: count "one vote each" by `id`.
- **`qid`** is a number, unique for the whole party and never reused. `label` on one that has left the queue does
  nothing.
- **An entry** (a song in the queue or being sung) is `{"qid", "song", "title", "artist", "singer", "singer_id"}`.
  `singer_id` is the singer's guest id: it equals `guest["id"]` when that guest is the one singing, so "no voting
  for yourself" is `guest["id"] == entry["singer_id"]`.
- **A new party** is the `party_started` event. Settings last until you clear them: clear scores there.
- **`needs`** are installed into the helper's own Python when the add-on is added from a marketplace, and
  `sys.executable -m <package>` then works in the helper and in card actions. They are *not* installed for an
  add-on loaded from a folder: install them yourself while building, or its card will show the import error. The helper already has `requests`,
  `websockets`, `keyring` and (in the voice mix) `numpy`.
- **`opensing.closed`** becomes `True` when the add-on is loaded again because its files changed. The old threads
  and the new `setup` overlap for a moment, so anything that must be single (a tunnel) should expect to be replaced.
  When OpenSing quits or the helper restarts, the process simply ends.
- **`opensing.refresh()`** asks OpenSing to look at the add-on again now: the helper reconnects to the party, so
  `status()` and every maker's `ready()` are asked afresh and admin redraws. Use it when something changed by itself
  (a link dropped, a download ended) or after a button changed what `status()` says. Called from a button's `run` (or
  a source's search, a store's `find` or `browse`, or a request gate), the answer is sent first and the helper reconnects after it. From the
  helper only (it does nothing in a `card` action; under `try` it prints `refresh()`); at most once every 3 seconds,
  calls closer together are dropped.
- **`status()`** is asked when the helper connects: as OpenSing starts, after a `card` action that succeeded
  (that add-on alone is loaded again then), after a lost connection, and on `opensing.refresh()`. Not after one that raised. For anything that changes on its own, use
  `opensing.show("card", "...")`: a line on the add-on's row, updated whenever you call it.
- `opensing.settings.get` is fine in `setup`. "Nothing slow in `setup`" means no network and no long work.

## addon.json

```json
{
  "name": "my-addon",
  "title": "My add-on",
  "description": "One line that says what it does.",
  "version": "1.0.0",
  "api": 1,
  "permissions": ["internet"],
  "sleeps": true,
  "needs": ["some-package==1.2.3"]
}
```

`name`: lower-case letters, digits, hyphens; starts with a letter or digit; at most 40. `api` must be `1`. `needs` is
optional: pip packages (a name, optional `[extras]`, optional `==`, `>=`, `<=` or `~=` version; nothing else). The
helper already has `requests`, so don't list it; but import it inside the functions that use it, not at the top of
`addon.py`, because `try` may run on a Python without it. `opensing` is optional: the oldest OpenSing version the
add-on works with, exactly three numbers (`"0.2.6"`); from 0.2.6 on, an older one refuses it with a message saying so,
instead of failing (0.2.5 and earlier ignore the field). `category` is optional: `"core"`, `"languages"` or `"examples"`, the section
of the marketplace card it is offered in; anything else, or none, is Other. Copy it into the marketplace's `addons.json`.
`sleeps` is optional (0.2.8; older ones ignore it): `true` lets OpenSing stop the add-on's program after a minute unused
and start it again at the next use, its parts staying in place. Only when `setup` just adds parts, nothing is kept only in
memory between calls (use `opensing.settings` or `opensing.party`), and it has no thread, timer or connection of its own.
`"ready"` isn't sent again when it wakes. Leave the field out when unsure.

### A pack: `addon.json` alone, no code

When all the add-on brings is presets, song lists, sound-card layouts or a language, make it a pack: no `addon.py`, nothing runs, no install warning.

```json
{
  "name": "banana-pack", "title": "Banana pack", "description": "One line.", "version": "1.0.0", "api": 1,
  "pack": true,
  "presets": {"Ripe": {"rev": 35, "echo": 15, "bass": 60}},
  "lists": [{"name": "Bananas", "songs": [{"title": "Banana Pancakes", "artist": "Jack Johnson"}, {"title": "Yes! We Have No Bananas"}]}],
  "sound_cards": [{"match": "Scarlett 2i2", "inputs": [1, 2], "outputs": [1, 2], "latency": "low", "rate": 48000}]
}
```

`sound_cards`: up to 20, each with the fields of `opensing.sound_card` (below) and no others; `match` is required.
They don't choose the driver type: the voice mix does. Example: `addons/banana-desk`.

`language` (0.2.8, so add `"opensing": "0.2.8"`): `{"code": "it", "name": "Italiano", "texts": {"<key of public/i18n/en.json>": {"text": "..."}}}`,
one per pack, not English. ICU messages, with the values of the English. Missing or broken texts show in English, and so
does one that drops the name OpenSing. Example: `addons/banana-language`.

`presets` are as for `opensing.preset`, up to 20. `lists`: up to 20, each a `name` and `songs` of `{"title", "artist"}`
(`artist` optional). The party matches them to the host's library by title and artist, case and punctuation ignored,
so a list holds what this computer has and grows as songs are added. A list with no songs that match is not shown to
guests. Size: all packs' lists go to the party in one message of about 28,000 characters (roughly 500 short
songs); lists past that are left out whole, last pack first, and the pack's card says so. `python helper/addons.py try <folder>` checks a pack. Example: `addons/banana-pack`.

## The API

Everything is a method or attribute of the `opensing` object given to `setup`. Keep a reference to it.

### `opensing.source(search, get, details=None)`: somewhere songs come from

```python
def search(text):            # -> [{"id", "title", "artist", "duration"}]  or  {"items": [...], "note": "a line above the results"}
def get(song_id, folder):    # save the audio in folder (a pathlib.Path); -> (path_of_the_file, details_or_None)
def details(song_id):        # optional; -> {"title", "artist", "album", "duration"} without the audio
```

OpenSing then removes the vocals from that audio and finds and times the lyrics. Only the first source loaded is used.
`search` gets what the person typed, at least 2 characters, when they press the search button.

### `opensing.store(find, fetch, original=None, browse=None)`: somewhere finished songs are kept

```python
def find(text):                       # -> [{"id", "title", "artist", "duration", "kind"}]   kind: "audio", "cdg" or "video"
def fetch(song_id, folder, progress): # write the song's files into folder; -> the dict below, or None if this store hasn't got it
def browse(page):                     # optional; page 0, 1, ... -> {"items": songs as find's, "more": True if there's another page}, or a plain list for the last page
```

`fetch` returns `{"title", "artist", "duration", "lyrics", "stats", "files"}`. `files` is the list of names it wrote.
`progress("a few words")` shows on screen. Return `None` for a song you don't have: OpenSing then makes it itself.
OpenSing checks the answer as `try` does, and a fault fails the song with "A store's copy of it couldn't be used"
(the log has why): a name in `files` outside the table below (or not text), or one not written; not plain JSON
(`json.dumps(allow_nan=False)`); over 16,000 characters as JSON or `stats` over 4,000; `stats["maker"]` not a
number; `lyrics.json` over 2 MB or without a `lines` list. Keys other than those and `made_at` are dropped.

About `find`:

- It is called as the host types in Add a song, with what they have typed so far (at least 2 characters, never
  empty). Keep it fast: cache a catalogue; don't make a request per call.
- Matching is yours. The usual rule: every word typed appears in the title or the artist, ignoring case and accents.
- Return your best matches first. OpenSing shows the music folder's results, then every store's, 20 in all.
- OpenSing adds `"store"`, your add-on's `title`, to each result, and Add a song shows it as "from <title>" (admin
  and phones): don't add it yourself, and give the add-on a title that says where the songs come from.
- You may return songs this computer already has: OpenSing leaves those out itself.
- `kind` is `"cdg"` for a song whose `lyrics` word is `cdg`, `"video"` for `video`, and `"audio"` for everything else.
- Several stores can be installed at once. All are searched, and for `fetch` the first that has the song supplies it.
- `browse(page)` (since 0.2.7) is asked when someone presses Browse in Add a song with nothing typed (admin, the
  host's phone, guests' phones): one store's songs a page at a time, Previous and Next. Page size is yours; at most 50
  of a page are shown (fewer if their names add up to more than about 30,000 characters: the end of the page is cut), songs without a valid `id` or a non-blank `title` are dropped, and songs this computer has stay in (shown
  as ready). Order is yours too: alphabetical is what people expect. The music folder, when chosen, is listed
  before the stores with a Browse button of its own (by artist then title); your store's id is never `-folder`. An exception shows a short line; an
  `opensing.Problem` shows its text. Test it with `python helper/addons.py try <folder> browse 1`.
- `original(song_id, folder)`, if you keep original recordings: write that song's into `folder` and return its path,
  or `None`. It is asked when the host presses Make again on a song whose original isn't on this computer.
- A song's `stats` may carry `"maker"`, the generation of song making that made it. Pass a song's `stats` on
  unchanged when you store and hand back a song, so every computer agrees on which songs were made the old way.
  (`/api/songs?full=1`, as the host, gives them, with its mode: `banana-crate`'s Put in crate stores them so.)
- **A store that several computers share** has what it needs to keep them the same:
  `opensing.songs()` lists this computer's songs with `made_at` ("YYYY-MM-DD HH:MM:SS", UTC), `stats` and `old`
  (made by an earlier generation of song making than this OpenSing's), and `mode` (its mode id, or `"old"` for a
  song made before modes; not there for a karaoke file or video, or a song an add-on separated) and `duet: True`
  when its two singers were told apart; `opensing.keep(id, again=True)` replaces a song here with
  your store's copy, and your `fetch` may return `"made_at"` so it keeps the time it was made; the `song_removed`
  event says the host deleted one (`{"id", "title", "artist"}`) and `opensing.remove(id)` deletes one here (never
  one in the queue; not passed back as an event); `opensing.lists()` gives the host's own lists
  (`[{"name", "songs", "hidden"}]`), the `lists_changed` event their changes, and `opensing.set_lists(lists)`
  replaces them (not passed back). Deleting is for good: keep your own copy if the host may want it back.
- **`opensing.keep(song_id)`** brings one of your store's songs into this computer's library now, without anyone
  asking for it: for a store that wants its whole collection listed under Songs and playable with no internet. The
  helper takes them one at a time, through your `fetch`, and never while a song is being made; a song already here
  is left alone. Call it once for each song (from a thread started at `ready`, say), not on every pass.

### `opensing.format(extensions, read, name, about=None)`: a kind of file in the music folder

```python
opensing.format([".xyz"], read=read, name="XYZ karaoke", about=about)
def read(path, folder, progress):   # path: pathlib.Path of the file; write a finished song into folder; -> same dict as a store's fetch
                                    #   or, for a file that needs making: -> {"audio": path of an audio file, "words": [lines]}
def about(path):                    # optional; -> {"title", "artist", "duration"} for the list; missing keys come from the file's name; False: not listed
```

Files with those extensions in the host's music folder are listed in Add a song with `name` beside them, and adding
one calls `read` instead of making the song. `read` may raise `opensing.Problem`. `about` is called once per file
when the folder is scanned (results are cached), so it may open the file but should not be slow.

Since 0.2.6 `read` may instead return `{"audio": path, "words": [lines]}`: an audio file that can be read (a `str` or
`Path`, in `folder` or anywhere) and a non-empty list of the song's lines as text, plain or timed the `.lrc` way, at
most 2,000 lines of 500 characters each (an item with line breaks is that many lines). Every line timed, or none:
mixed is refused, and so is a time that isn't whole (`[mm:ss]` or `[mm:ss.xx]`); `.lrc` tags such as `[ar:...]` don't count. OpenSing then makes the song on this computer (even when
a maker is chosen): it separates the voices and times those words, as for words from `opensing.lyrics`, and never
looks the words up. The words are saved with the song and used again by Make again and by audio the host uploads for it. Last steps run. A wrong shape
fails the song with what is wrong (`try ... read` shows it as WRONG). `opensing.audio_types` is the tuple of audio
extensions the music folder takes (lower case, with the dot), the preferred first. `about` returning `False` leaves a file out of the list;
it is asked again when its folder changes (a listed file only when it changes itself). `about` may also return
`"music"`, the path of the audio file the file goes with (the one `read` uses): the list then shows the two as one
song, under your `name`, with the music's title, artist and length where `about` gives none. Example: `addons/banana-words` (an audio file with a `.txt` of its words
beside it, listed only when the audio is there).

### `opensing.lyrics(find)`: where a song's words come from when it is made

```python
def find(song):   # {"title", "artist", "duration", "file": path of the audio or None}; -> text, or None to pass
```

Asked first, before OpenSing looks the words up. Return one line of the song per line of text. Lines may start with a
time, `[mm:ss.xx]` (the `.lrc` way): then OpenSing uses your line times as its guide and places each word by
listening to the singer. Without times it times the words itself. Only used for songs OpenSing makes itself on this
computer: not for a song an add-on's maker made.

### `opensing.finish(function)`: a last step when a song is made

```python
def function(folder, song):   # song: {"id", "title", "artist", "duration", "lyrics", "file": source path or None}
```

Called after a song is made on this computer and before it is saved. `folder` holds `backing.m4a`, `lead.m4a`,
`lyrics.json`, and `bvox.m4a` if the song has one. Change them in place if you want (write a new file, then replace
the old one). Not called for songs a store or a file type supplied finished. An exception is logged and the song is saved as
it is.

### `opensing.step(name, function)`: a step of making a song, done instead of OpenSing

Since 0.2.7.

```python
opensing.step("separate", split)
def split(wav, folder, progress):   # wav: pathlib.Path, 44.1 kHz stereo float WAV; progress(text) -> None
```

Steps, in order: `audio`, `credits`, `separate`, `lyrics`, `timing`, `duet`, `tracks`, `save`. Only `"credits"`,
`"tracks"` (below) and `"separate"` can be replaced (another name raises `opensing.Problem`). `split` must write `folder / "voices.wav"` (every voice, same length and rate as
`wav`, 1 or 2 channels) and may write `folder / "lead.wav"` (the lead singer). OpenSing derives `backing` (song minus
voices) and `bvox` (voices minus lead); without `lead.wav` the lead is every voice and there is no `bvox`. Any exception,
or no `voices.wav`, makes OpenSing separate the song with its own models; the song's stats record `"steps":
{"separate": "<add-on title>"}` or `"OpenSing (<title> failed)"`. Only for songs made on this computer. The first loaded
add-on with a step has it. numpy and soundfile are in the helper to read and write the audio. Example: `addons/banana-split`. Try: `python helper/addons.py try <folder> separate <audio file>`.

```python
opensing.step("credits", tidy)
def tidy(song):   # {"title": str, "artist": str, "singers": [str], "duet": True | False | None, "source": "search" | "file"}
    return {"title": str, "artist": str, "singers": [str]}   # any subset, or None for no change
```

`"credits"` runs before `separate`. `singers` are OpenSing's reading of the credits (normalised: lower case, no
accents); `duet` is the host's explicit choice on Make again; `source` is `"search"` (a source add-on's song, with its
details) or `"file"` (upload, music folder, Make again). The answer is applied as if the source said it: lyrics lookup
uses the new title and artist (a changed artist without the video's channel); the saved names are exactly the ones it
returned, never replaced by a lyrics match (names it didn't return are tidied as usual); `singers`, counted as given
(case-insensitively de-duplicated, not run through OpenSing's credit heuristics), decide duet (exactly 2) or group (3+). Cleaned: title 150 chars, non-empty; artist 100; singers up to 10
names of 60, de-duplicated; other keys ignored. Make again keeps the song's saved names (the server does), so there
only the lookup and singers change. A host's `duet` True/False is never overridden. Any exception or an answer of the
wrong shape: OpenSing keeps its own credits; stats record `"steps": {"credits": "<add-on title>"}` or `"OpenSing
(<title> failed)"`. Example: `addons/banana-credits`. Try: `python helper/addons.py try <folder> credits title=..
artist=.. [singers=A,B] [duet=yes|no]`.

```python
opensing.step("tracks", smooth)
def smooth(tracks, song, progress):   # tracks: {name: pathlib.Path to a WAV}; song: {"title", "artist", "duet": bool, "duration": float}
    ...                               # edits the files in place; returns None or a short str for the log
```

`"tracks"` runs after `duet`, just before the tracks are encoded to `.m4a`. `tracks` holds the parts this song keeps:
`backing` and `lead` always, `bvox`, `lead1`, `lead2` when it has them (float WAVs at 44.1 kHz, as separated; a duet
whose lead is every voice has no `bvox`). Timing is already done on the unedited tracks. The step gets copies in a
folder of their own; the song is encoded from them only if every entry there is a regular file (no symlink or
junction) and each copy still exists, opens with soundfile, has the same rate and channels, a length within 10 ms, is
finite and has no |sample| > 4.0. Otherwise, on any exception, or if encoding the copies fails, it is encoded from the
original tracks, which are never overwritten; a non-str return is ignored; stats
record `"steps": {"tracks": "<add-on title>"}` or `"OpenSing (<title> failed)"`. Example: `addons/banana-smoothie`.
Try: `python helper/addons.py try <folder> tracks [audio file]` (without a file, 4 seconds of made-up tracks; with
one, its first minute as every track, nothing separated).

### `opensing.song_effect(label, render, choices)`: an effect on one song

```python
opensing.song_effect("Key", render, ["-1", "+1"])   # once per add-on (a second call raises Problem); label cut to 20
def render(tracks, choice, song, progress):          # tracks: {name: pathlib.Path to a WAV}; song: {"id", "title", "artist"}
    ...                                              # edits every file in place; the return is ignored
```

`choices`: the first 6, each a text or `{"value", "label"}`, whitespace-collapsed, a label cut to 8 code points and a value to 30 (the party cuts the same way), empty and repeated values dropped; none left
raises `Problem`. Hello field `effects`: `[{id, label, choices, version}]`, the first three add-ons with one. Admin
shows a select (Off plus the choices) on each queue entry; the party stores `fx: {addon, choice, version, key,
state}` on it (`making`, `ready`, `failed` with `error`), key = `<addon>/<version>/<rev>/<choice>`, `rev` the song's
audio revision (party state `audioRev`), version and choice made path-safe (letters and digits kept, every other UTF-8 byte `~` and two hex digits). The party hands one render at a
time to the helper (`{type: "fx", qid, song, title, artist, addon, choice, key}`, from `commit()`; not while the
song's job exists unless it is a remake; a render in progress goes back to waiting on every helper hello). The helper
keeps the latest request per qid and renders on its own thread, outside the song-making lock: `GET /api/fx/<id>/<key>/done`
200 reuses it; else it fetches the song's `.m4a` tracks (`backing` and `lead` required, others if present), decodes
them to float WAV, runs `render` through `make.edit_tracks` (same checks as the `"tracks"` step), encodes with
`make.encode` (AAC 192k), PUTs each to `/api/fx/<id>/<key>/<name>.m4a` and `done` last (host key, from this computer;
R2 `songs/<id>/fx/<key>/`), and answers `{type: "fxDone", qid, addon, choice, key, ok, error}` (`Problem`/check text
cut to 120, else a generic line). The party accepts it only while that entry still has that addon, choice and key at
`making`. At `advance()`, a non-ready fx is dropped (the entry gets `missed`, admin says it plays as it is) and the
current song's fx never changes. The player loads the fx tracks instead of `/api/files` when `current.fx.state` is
`ready`; lyrics, video and pictures stay the song's. A `done` replacing a song's audio (any but the helper's timing
recheck, which sends `timingOnly: true`; a maker's own `timingOnly` is dropped), or deleting it, raises its revision: entries with an fx on it get the new key
at `making`, so a render or answer of the old audio still under way is never used. Then, best effort after the state
is saved (a failure is logged and retried at the next cleanup), renders of revisions older than the song's as the
cleanup starts are deleted, except the one the current song plays, which goes once that song is no longer up (it
ended, or a new party began). A helper hello drops fx
whose add-on or choice is gone, and renders again one whose version changed. Example: `addons/banana-key`
(ffmpeg `asetrate,aresample,atempo`, padded and trimmed to the exact length). Try: `python helper/addons.py try
<folder> song-effect [choice] [audio file]`. Since 0.2.7.

### `opensing.maker(name, label, make, ready=None)`: somewhere else songs are made

```python
def make(folder, progress, original, info, title, artist):   # original: pathlib.Path of the audio; info: dict or None
    # write backing.m4a, lead.m4a, lyrics.json (and bvox.m4a if you have it) into folder
    return {"title": title, "artist": artist, "duration": 215.0, "lyrics": "aligned", "stats": {}}
```

`name`: lower-case letters, digits, hyphens; not `computer` (OpenSing's own). It becomes a choice
under Making songs in Settings and gets every new song while chosen.

- `make` runs in the helper, in a thread, one song at a time, and may take minutes. It must write the three files
  and return the dict: there is no "pass". Extra keys in the dict are ignored. On failure raise `opensing.Problem`:
  the song is marked failed with those words, and the host can try again, here or on another maker.
- `ready()`, optional, returns `True` or a line saying why not (`"Paste your key first"`). While it isn't ready the
  choice is greyed out with that line and songs are made on this computer. It is asked when the helper connects
  (so after a `card` action that succeeded); keep it quick, like `status()`. If `make` fails while `ready()` says
  `True`, that song is marked failed with your words, and nothing else changes.
- For a failed song, admin offers "Try again on <label>" for every maker that is ready.
- `info` is whatever the song's source knew about it, or `None`: treat it as opaque and pass it on.
- `opensing.helper` is the folder of OpenSing's own helper (a `pathlib.Path`), for a maker that runs OpenSing's own
  song making somewhere else: `make.py` (`make.make(folder, progress, original, info, title=, artist=, mode=)` is
  what makes a song here), `firstrun.py` (the models) and `requirements.txt` are in it, as plain files, in the
  installed app too. Read them; don't change them.
- **Modes** are how this computer separates the voices, chosen in Settings (or for one song with Make again). Their
  ids, in `make.make(mode=)` and in a song's `stats["mode"]`, are `"fast"` (shown as Standard, the default),
  `"ultra"` (Fast, marked beta) and `"standard"` (High quality). A maker's `make` is not told the mode: a maker that
  runs `make.make` elsewhere chooses its own.
- OpenSing sets `stats["maker"]` on what `make` returns to its own generation of song making, whatever you put there.
- `finish` steps and `song_made` happen for a maker's songs too. `lyrics` providers don't: the maker finds its own.
- Try it with `try <folder> make <audio file>`.

### `opensing.sound_card(match, inputs=None, outputs=None, latency=None, blocksize=None, rate=None)`

`opensing.sound_card("UMC1820", inputs=[9, 10], outputs=[3, 4])`. Data only, no functions. `match` is text in the
card's name (any case). `inputs`: which input numbers are microphones, counted from 1, four at most (default: the
first four). `outputs`: where the voices go (default 1 and 2). The rest are optional opening settings: `latency`
("low", "high" or seconds), `blocksize` (samples; 0 lets the card choose), `rate` (Hz). Checked as it is given: `match` non-blank text, `latency` "low", "high" or seconds (above 0, up to 1), `blocksize` a
whole number 0 to 8192, `rate` 8000 to 384000; anything else raises `opensing.Problem`. It can't be tried without the
card: say so. It can't make a card work that the system's sound library can't open: that is `opensing.driver`.

### `opensing.driver(name, open, inputs=1, outputs=2)`: a sound device the add-on opens itself

For a device the sound library can't open. `name` (text, 60 characters at most) is listed in the Sound tab with the
sound cards, replacing a card of the same name; `inputs` and `outputs` are how many it has, 1 to 64. When the host
chooses it, the voice mix (another process, like effects) calls `open(callback)`, which returns a stream with
`samplerate` (Hz, 8000 to 384000), `start()` and `close()`, and optionally `latency` (one number, seconds, up to 1; without
it the delay shows as not known). `samplerate` and `latency` are read once, at open; nothing else of the stream is.
After `start()` the driver calls `callback(heard, out, frames, time, status)` for every block, the sound library's
own shape: `heard` is numpy float32 `(frames, inputs)`, `out` is `(frames, outputs)` and is filled with the voices for
the driver to play; `time` and `status` may be `None`. A layout from `opensing.sound_card` whose `match` is in `name`
only routes its channels: its `latency`, `blocksize` and `rate` don't apply to a driver. Watched like a card: open,
start and close run in turn on a thread of the driver's own; raising, or taking over five seconds, shows
"<name> didn't start: <error>", and one still busy is closed when it answers; until then no device is opened ("<name> is still busy. Try again in a moment.").
After that, `callback` mixes nothing and returns silence. A block that can't be mixed, or no block for two seconds,
shows "The sound card stopped" with the reason; a failed `close` is reported too. Anything else wrong raises
`opensing.Problem` at registration. `try <folder>` lists it but can't open it. Example: `addons/banana-mic`, a
pretend microphone playing a tune through the usual speakers with `sounddevice.OutputStream`, mixed down for one.

### `opensing.tv_look(css, logo=None)`: how the TV page looks

`css` is text (300,000 characters at most) added after the page's own styles. `logo` replaces the word "OpenSing".
One look per add-on. There is no setting for it: the TV (and a Chromecast, and admin's preview) wears it while the
add-on is switched on. For variants, put fields on the add-on's card, save them in `opensing.settings`, and build
the css from them in `setup`. Only the TV page can be restyled: never the admin page or the guests' page.
`opensing.image("file.png")` returns a `data:` address for a picture in the add-on's folder, to use in the css.

- `#qr` carries the class `.box`; `#join` does not. Restyling `.box` is fine (under a look the QR code brings its own
  white), as long as nothing hides or shrinks `#qr`.
- Parts to style: `body`, `#logo`, `#lyrics` (words are `.w`, backing-vocal words `.w.bg`, sung colour is `--fill`),
  `#stage`, `#now`, `#after`, `#label`, `#clock`, `#count`, `#guide`, `footer`, `#singer`, `#song`, `#bar`, `#join`,
  `#joinAt`, `#joinCode`, `.box`, `#extra` (the box `show("tv")` fills: between songs a row of its own at the bottom left, under the footer and above `#bar`, so it never covers the countdown; at the right while a song
  plays), `.burst`. With two add-ons that bring a look, the first is worn. Colours on `:root`: `--gel`, `--gel2`, `--both`, `--deep`, `--pale`.
  `body:has(.singing)` while a song plays; `.duet` during a duet.
- **Never hide, cover, fade, filter, clip or shrink `#qr` or `#join`.** The TV checks: if the QR code stops being
  clearly visible, or gets a third smaller than without the look, the look is removed and the host is told. The QR
  code's own squares can't be styled.
- No scripts: only CSS. The TV loads no pictures for it from the internet, and no fonts but Google's (since 0.2.8).
  Embed pictures with `opensing.image`.
- `try <folder> look` checks the css is there; how it looks can only be seen on the TV page, with the add-on added
  in OpenSing. A problem with the join code shows on the add-on's row in the Add-ons tab.

### `opensing.page(where, html, title="", run=None, height=320)`: a page of your own, with its own code

Since 0.2.8. `where`: `"guests"` (phones, under More), `"host"` (admin's Live tab), `"tv"` (over the whole TV, see-through,
under the lyrics and the join code). One page in each place. Prefer the parts OpenSing draws (below); use a page for what
they can't do: a game, a chart, an animation. Example: `addons/banana-catch`.

- `html`: text, 300,000 characters at most. Everything is inline: `<style>`, `<script>`, pictures as `data:` addresses.
  No `<script src>`, no CDN, no imports. Keep it in a file of the add-on's folder and read it with `opensing.folder`.
- In the page: `opensing.on("party", f)`: `{now: {title, artist, singer} or null, playing, next: [up to 5], waiting, me: {name} on phones}`;
  `opensing.on("data", f)`: the latest `page_send`; `await opensing.send(data)`: calls `run`, gives its answer, throws an
  `Error` with the words of an `opensing.Problem`. Twice a second at most, 4,000 characters of JSON, 20 levels deep.
- `run(data, guest)`: in the helper. `guest` is `{"name", "id"}`, or `None` for the host. Returns JSON. **Check `data`: a
  guest can send anything.** Not for `"tv"`: a TV page only listens, and `run` there raises `opensing.Problem`.
- `opensing.page_send(data, where=None)`: any JSON, 4,000 characters and 20 levels deep at most, to this add-on's page there, or to all of them; the latest
  is kept for pages opened later, until a new party begins (clear your own state on `party_started`). Variables in `setup`
  are lost whenever the host switches any add-on on or off: keep scores in `opensing.party`. **Guests can read
  what goes to `"guests"` or to all:** send the host's things with `where="host"`.
- The frame is sealed: no access to the page around it, `localStorage`, cookies, `alert`, pop-ups, navigation or form
  targets. Internet only with the `internet` permission, `https:`/`wss:` only; `<script src>` never loads.
- Phones and admin: OpenSing draws the title and the add-on's name; `height` is 120 to 600 pixels. Text is pale on dark by default.
- TV: no clicks or keys reach it. Keep it still while `playing` is true, so the words can be read.
- `try <folder> page guests '{"score": 3}' as=Ann` calls `run`; how it looks can only be seen in OpenSing.

### Places inside the guests' page and admin

Prefer these to a card: they put the feature where it belongs on the page.

```python
opensing.request_fields([{"name": "note", "label": "A note for the host"}])   # extra fields when a guest asks for a song (text or choice, 4 at most)
opensing.request_fields([...], fill=fill) # since 0.2.8: fill(request, guest) -> {field: value}, filled in before the guest does
opensing.on("song_requested", handler)    # handler(request): {"song", "title", "artist", "singer", "by", "notes": {field: text}}
opensing.request_gate(decide)             # a party rule: decide(request, party) -> "in", "host" or ("no", "reason the guest sees")
opensing.colours([{"name": "Hot pink", "c": "#ff4fa3", "deep": "#3a0a22", "pale": "#ffe6f2"}])   # more singer colours, all #rrggbb, 6 at most
opensing.queue_button("Vote", run)        # a button on each waiting song on guests' phones; run(entry, guest) -> a line for that guest
opensing.label(qid, "3 votes")            # a few words (30 characters) on a queue entry, for host and guests; "" removes it
opensing.move_queue(qid, 0, ask=False)    # moves a waiting song to a place (0: next up); ask=True: the host accepts or turns it down
opensing.swap_queue(qid_a, qid_b, ask=False)   # two waiting songs change places; ask as for move_queue
```

```python
opensing.host_button("Star", run)         # a button for the host on each queue row in admin; run(entry) -> a line for the host
opensing.song_button("Peel", run, guests=False)   # since 0.2.7: a button on each saved song in admin (Songs, Played and removed),
                                          # and on guests' phones with guests=True; run(song, guest or None for the host) -> a line
opensing.update_song(song_id, "Title", "Artist")  # since 0.2.7: a saved song's names, cleaned as a made song's; Problem if no such song or no title
opensing.host_card("Quiz", note="...", fields=[...], actions=[{"name", "label", "run", "primary"}])
                                          # a card on admin's Live tab (also on the host's phone); run(values) -> a line for the host
opensing.show("guests", "text")           # a line at the top of every guest's page
opensing.show("tv", "line 1\nline 2")     # a box on the TV: 6 short lines at most
opensing.show("host", "text")             # words on this add-on's host_card: up to 20 lines
opensing.show("more", "text")             # words on this add-on's guest_card, for every guest: up to 20 lines
opensing.show("card", "text")             # a line on this add-on's own row in the Add-ons tab
opensing.now_buttons(["1", "2", "3", "4", "5"], run, title="Rate")   # choices on the song being sung, on guests' phones; each a text or {"value", "label"}, run gets the value (also song_effect's choices, since 0.2.8);
                                          # run(entry, guest, choice) -> a line for that guest. Twelve labels at most, 12 characters each.
```

- `show` text stays until changed (also across a restart of the helper); `""` removes it; it goes away when the
  add-on is switched off. Longer text is cut: 300 characters for `guests`, `tv` and `card`, 1000 for `host` and
  `more`. Each add-on has one line for guests; several add-ons' lines are shown together.
- Use `host_card` for what the host does during the party (it reaches their phone). Use `card` (the Add-ons tab,
  computer only) for setting the add-on up. Their actions differ: a `host_card` action runs in the helper; a `card`
  action runs in a separate process.
- `entry` is `{"qid", "song", "title", "artist", "singer", "singer_id"}`; `guest` is `{"name", "id"}`. `qid` is a number that
  identifies that request for the whole party.
- `fill`: `request` is `{"song", "title", "artist", "singer"}`, `guest` `{"name", "id"}` (who holds the phone). Asked when a guest
  opens the request form and again when they change the singer; about 2 seconds, else nothing is filled in. A choice's
  value must be one of its options. It never replaces what the guest typed. Any guest can type any singer's name:
  return nothing private. A second `request_fields` call without `fill` drops it.
- What a guest filled in for `request_fields` is shown to the host on that song in the queue automatically.
- `request_gate`: `request` is as `song_requested`'s; `party` is `{"queue": [song], "now": song or None, "history":
  [song + "how", "at" (seconds, as time.time())], newest first, "waiting": [song], "deciding": [song]}` (waiting: for
  the host; deciding: other requests the gates are deciding now), each song
  `{"song", "title", "artist", "singer"}`. All add-ons' gates run at once, about 3 seconds in all: any no wins (the first
  reason, cut to 200 characters), then any host; with the host's Ask first an "in" still goes to the host. Slow,
  raising, or any other answer, or the helper off: the request goes to the host with a note saying why, never lost; a
  gate stuck on an earlier request isn't asked again until it returns. Closed requests and
  the 5-songs limit are checked first; the host's own adds aren't asked about. `song_requested` follows only a request
  that got in or went to the host. Since 0.2.7.
- `move_queue` / `swap_queue`: places count in the order guests see (`queue_changed`'s), 0 for next up; a moved song
  joins the round it lands in, as when the host drags it; two swapped trade places and rounds. Both return at once, and raise `opensing.Problem` for a
  `qid` not waiting (the song being sung isn't) or a place the queue hasn't got. Straight away (`ask=False`): done
  now, and the host sees "Moved by <add-on>" on the song, and the line on the add-on's row in the Add-ons tab and in its log.
  An accepted move goes as many places as asked from where the song is then, within the queue. `ask=True`: nothing moves
  until the host accepts it in admin (or on their phone); turned down, or a song in it leaving the queue first (sung,
  removed, a new party), changes nothing. One open move per song per add-on: asking again for the same song replaces
  it, with no answer for the old one. The outcome comes as `move_answered`, to that add-on only. From the helper.
  Since 0.2.7.
- To rate or react to the song being sung, use `now_buttons` (the guest sees them while someone sings) with
  `song_started` / `song_ended` to open and close the count. `queue_button` is for songs still waiting.
  The buttons don't show which one a guest pressed, and the singer sees them too: say so in your answer, and
  refuse a self-vote if you want to (`guest["id"] == entry["singer_id"]`). `run` is only called while
  that song is the one being sung. A song skipped before it started gets `song_ended` without a `song_started`.
- A guest card or host card may have no fields and no actions: then it is only its title, note and `show` words.
- **A switch on a host card** (since 0.2.7; older OpenSing shows two buttons): two actions with `"switch": "off"` and `"switch": "on"` are one control in
  the app's own look (since 0.2.8): labelled just `Off` and `On`, the app's on/off switch; with words of their own, a
  choice of the two, the side that is on lit. When a press of either works (its `run` doesn't raise), that side shows as on.
  `opensing.show("switch", "on")` or `"off"` says which side is on yourself (at `ready`, or when it changes by other
  means); until something says, the side marked `"active": True` shows, else `"on"`. `addons/party-link` has one, like this:
  `actions=[{"name": "close", "label": "Wi-Fi only", "run": close, "switch": "off"}, {"name": "open", "label": "Open to anywhere", "run": open_up, "switch": "on"}]`.
- Before `ready`, `show` and `label` do nothing (no error). Several add-ons' TV boxes are shown one under another.
- An add-on cannot skip songs or remove them: only the host can. It can move a waiting song with `move_queue`
  (since 0.2.7). To build "vote for who sings next", count presses in `run`, show the count with `label` (and a
  tally with `show("tv", ...)`), then move the song, with `ask=True` to leave the host the last word:
  `addons/banana-votes` does.
- `run` is called from several threads at once: guard shared state with a `threading.Lock`.
- Colours are permanent for a party once added. `c` must be readable as text on `deep`, and `pale` on `deep`.

### `opensing.door` and `opensing.join_address(url, shown=None)`: another way in for guests

```python
opensing.door                                   # "http://127.0.0.1:18788" (None under try): send your guests' traffic here
opensing.join_address("https://party.example.com/tonight", shown="party.example.com")   # QR opens url; TV and admin write shown
opensing.join_address("")                       # back to this computer's Wi-Fi address
```

For add-ons that make the party reachable from somewhere other than the host's Wi-Fi (a tunnel, a relay, the
builder's own server). OpenSing only provides the door and shows the address; you build and secure the route to it.

- Forward plain HTTP and WebSocket traffic to `opensing.door`, keeping the `Host` header your guests used, port
  included (the page opens a WebSocket to the same host, and OpenSing refuses one whose `Origin` host differs from
  `Host`).
- What goes through the door: the guests' page (`/`, a few small files), `GET /api/songs` (the song list, JSON),
  `GET /api/languages` and `/api/languages/<code>` (language packs, 0.2.8), `GET /api/addon-page/...` (add-ons' own pages), and
  one WebSocket at `/api/party` carrying small JSON text messages, with no subprotocol. Guests never download audio.
  The page uses relative addresses and picks `wss:` when it was loaded over `https:`, so serving it over https
  while the door is plain http is fine. No cookies are used.
- Give `join_address` the address that reaches the door's `/`. OpenSing adds the party's code to the QR code itself
  (`<address>/#code=ABC123`).
- The party's code is 6 letters and digits, and wrong guesses are limited per visitor. Through the door all your
  guests look like one visitor unless you say who each is: add the header `X-OpenSing-Guest: <their address>` to
  what you forward, and each is limited on their own (a card's PIN too). Drop that header when a guest sent it: with
  their own they would get new tries.
- Calling `join_address("")` when none is set is harmless. The Wi-Fi address keeps working while another is shown.
- Never forward to OpenSing's main port instead of the door: the door is what marks visitors as from outside.
  Through it nobody can be admin, a TV or the helper: not with the host key, and not with the password for admin
  on another device.
- Things the host deploys elsewhere (a Worker's source, a README) can't be subfolders of the add-on: put them
  flat next to `addon.py`, or in the repo beside the add-on's folder.
- Call `join_address` from the helper only (the `ready` event, a `host_card` action), with a whole `http(s)://`
  address. It is dropped when the add-on is switched off.
- Start your tunnel in a thread from `ready`; stop it when `opensing.closed` becomes true.
- State on the add-on's card, in plain words, that it opens the party beyond the Wi-Fi and how.

### `opensing.guest_card(title, note="", fields=(), actions=(), pin=None)`: more for guests to do, on their phones

```python
def cheer(values, guest):   # values: {field: text}; guest: {"name": "Ann", "id": "g1x2y3"}; -> a line shown to that guest only
    if not values.get("for"):
        raise opensing.Problem("Say who for.")
    return f"{guest['name']} cheers for {values['for']}!"

opensing.guest_card("Cheer", note="Cheer for whoever is singing.", fields=[{"name": "for", "label": "Who for"}],
                    actions=[{"name": "cheer", "label": "Cheer", "run": cheer, "primary": True}])
```

One per add-on. The guests' page shows it under a More tab, drawn by OpenSing. Fields: `text` (default) or `choice`
(with `options`: each a text or `{"value", "label"}`); at most 6 fields and 4 actions; values arrive as text, 300 characters at most.
`run` executes in the helper (not a separate process, unlike the admin card's actions), in a thread, possibly for
several guests at once: keep it fast and thread-safe, and never trust the values. To keep words on the card for every
guest (standings, a table of scores), call `opensing.show("more", text)`: up to twenty lines.
Try it: `try <folder> guest` (the card) and `try <folder> guest <action> field=value`.

`pin` (since 0.2.8, needs `"opensing": "0.2.8"`): text of 4 to 12 digits, or a function returning it, called from several
threads and at every reconnect, so keep it to reading `opensing.settings`. `""`: no PIN, open to all. A function that
fails or returns anything else (`None`: not set yet) keeps the card closed. Until a guest types the PIN their phone gets only the title
and note; OpenSing checks it, refuses presses and `show("more")` text to the others, and makes a phone wait after five
wrong ones. It stays open for that guest until a new party or another PIN. This PIN is a shared party code the host
reads out: it may be in `opensing.settings` and on the add-on's `card`. Call `opensing.refresh()` after setting one from the helper. Example: `addons/banana-bar`.

A link (since 0.2.8, needs `"opensing": "0.2.8"` and the `internet` permission): `run` of a `guest_card` action or of
`queue_button` may return `{"text": "...", "link": "https://..."}`. That guest alone sees the line and a button naming the
site, which opens it in a new tab. `https` only, at most 2,000 characters, no user name in it; else the press fails and
the log says why. OpenSing hears nothing back: poll the service, act once, and keep what is open in `opensing.party` for a
restart. Never collect card details yourself. Example: `addons/banana-skip` (Stripe, test keys only).

### `opensing.effect(name, label, create, tip="", song=False)`: a voice effect

```python
opensing.effect("chorus", label="Chorus", create=create, tip="One sentence for the tooltip.")
def create(rate):                    # once per microphone, each time the microphones are turned on
    state = ...                      # anything remembered between blocks lives here, per microphone
    def process(samples, amount):    # samples: numpy float32, 1-D, one block (often 128 samples); amount: 0 < amount <= 1
        return samples               # the same length, finite numbers
    return process
```

`name`: lower-case letters, digits, hyphens. The effect gets a slider on every microphone in the Sound tab.

- **`create` and `process` run in the voice mix, a different process from the helper.** `setup` runs there too, but
  `ready` doesn't, and nothing in memory is shared with the helper: use `opensing.settings`, read **in `create`**,
  never in `process`.
- `process` must be fast: vectorised numpy only, no Python loop over samples, no files, no network, no locks. It is
  switched off (until its files change or OpenSing restarts) if it raises, returns the wrong length or a non-finite value, or takes more
  than half a block's duration ten times running.
- `import numpy` inside `create`, not at the top of `addon.py`: the voice mix has numpy, `try` may not.
- `create` is called again for every microphone whenever the add-on's files or its `settings` change, with the
  microphones still on. So a setting read in `create` applies as soon as it is saved, and state kept in `create`
  starts again then.
- The Sound tab shows "working" next to an effect that is turned up and changing the voice, and "no change heard"
  when its output equals its input.
- **`song=True`** (since 0.2.7, needs `"opensing": "0.2.7"`): `process(samples, amount, now)`. `now` is `None` while
  no song plays or it is paused, else `{"pos": song seconds at the block's first sample as the room hears it (TV
  clock, TV sound delay allowed for; tens of ms out on Wi-Fi), "lines": as in lyrics.json, read only, "guide":
  guide(start, end, part=None), "guide_rate": 44100, "part": 0 or 1 for microphones 1 and 2 in a duet, else None}`.
  `guide` is the same as a listener's and only slices an array in memory: fine inside `process`. Without `song=True`,
  `process(samples, amount)` as before. A tune effect brings its own pitch code, in its own folder, with numpy or
  scipy only: OpenSing has no pitch helper and adds no library for it. Example: `addons/banana-tune`.

### `opensing.listener(name, create, label="", tip="")`: listens to the microphones while a song plays

Since 0.2.7.

```python
opensing.listener("score", create, label="Score", tip="One sentence for the Sound tab.")
def create(rate, song):              # a song started with the microphones on; runs on the listener's own thread
    def hear(mics, pos):             # mics: (frames, microphones) float32 copy, before effects; pos: song seconds, None while paused
        ...
    def done():                      # the song ended or was stopped
        return "Pitch: Ann 82"       # or None: nothing shown
    return {"hear": hear, "done": done}   # or an object with hear and done
```

- `song`: `{"id", "title", "artist", "singers": [names, "Ann & Ben" split in two], "lines": as in lyrics.json (`t`, `e`,
  `words`, `who` 0/1/2 in a duet), "guide": guide(start, end, part=None), "guide_rate": 44100}`. `guide` returns
  mono float32 at 44.1 kHz between two song times, zeros outside the song; `part=0|1` is that singer's own part
  where the song has one (lead1/lead2), else the lead. With a ready song effect it is the effect's lead.
- Runs in the voice mix (like an effect), on its own thread, never in the sound card's callback. Blocks reach it
  through a queue of 512 that drops the oldest; ten overflows in a row (counted from create on), or an exception, switch it off for the rest of
  the song (the Sound tab says why). It can't change the sound.
- The host switches it on under Listeners in the Sound tab; off by default, three at most at once.
- `done()`'s text goes on the TV for 30 seconds and on the add-on's host card (declare one with `host_card` to have it
  on the Live tab). Name singers only when the mics that sang are 1 to the number of singers (mic 1 is the first);
  otherwise `"Mic 1: 82, Mic 2: 74"`.
- `pos` comes from the TV's clock: allow ±150 ms. A song cut short by a helper restart may get no `done()`.
- `try <folder> listener [singers=Ann,Ben] [recording] [guide]`: a made-up singer, or a recording (a microphone per
  channel) with its guide. Example: `addons/banana-pitch`.
- `opensing.listener(..., mix=True)` (0.2.7): `hear(mics, pos, mix)`, `mix` a (frames, 2) float32 copy of the party's
  sound (the song as the TV plays it plus the voices after every effect, as an output gets it at full volumes).

### `opensing.output(name, open, label="", tip="")`: somewhere else the party's sound plays

Since 0.2.7.

```python
opensing.output("room", open, label="Another room", tip="One sentence for the Sound tab.")
def open(rate, channels):            # switched on, microphones on; on the output's own thread; channels is 2
    def play(block):                 # (frames, 2) float32 copy of the party's sound: hand it on quickly (a ring), never wait
        ...
    def close():                     # switched off, microphones off, or the add-on loaded again
        ...
    return {"play": play, "close": close}   # or an object with play and close
```

- The block: the song's tracks at the TV's clock and sliders (lead, backing vocals, a duet's line-by-line rule; not the
  master volume), plus the voices after every effect, each at the output's own volume (Song, Voices in the Sound tab).
  Between songs, the voices alone; break music is not included. An early end fades the song out over 4 s, as the TV does.
- Timing (Sound tab, -500 to +500 ms, default +150): the song is read that far ahead, as an output is always behind the TV.
- `rate` is the voice mix's. Your own device's clock drifts from it: keep your buffer near a fill by dropping or repeating
  a sample now and then (`addons/banana-room` does). Open devices with `sounddevice` (OpenSing ships it); add no library.
- Runs in the voice mix on its own thread, never in the sound card's callback: a queue of 256 blocks that drops the
  oldest. `open`, `play` or `close` raising, or ten overflows in a row (a slow `open` counts), switch it off with the
  reason in the Sound tab until the host switches it off and on, or the add-on is loaded again. Two on at most.
- Only while the microphones are on (the voice mix's card drives it). If the card opens at another rate, the song is
  silent on outputs until the helper decodes it again.
- `try <folder> output [recording]`: plays a recording (or a chord) through `play`, then `close`; it opens what `open`
  opens. Example: `addons/banana-room` (its own check uses a pretend device).

### `opensing.mix_effect(name, label, create, tip="")`: an effect on the whole mix

Same signature, `create` and `process` rules as `opensing.effect`, but it runs once on all the voices mixed together,
after each microphone's own effects (and the shared reverb and echo), before the output. `create` is called once, not
per microphone. The host picks at most one in the Sound tab's Whole mix list, with one slider (`amount`). Watched the
same way: it raises, returns the wrong length or a non-finite value, or is slow ten blocks running, and it is bypassed
(the voices pass through unchanged) until its files change or OpenSing restarts. The song never goes through it.
`try <folder> effect [name]` tries it like a voice effect. `song=True` works the same, with `part` always `None`.
Example: `addons/banana-limiter`.

### `opensing.preset(name, amounts)`: a ready-made mix of effects

`opensing.preset("Wobbly", {"rev": 20, "tremolo": 60})`. Amounts are 0 to 100. Built-in effects: `rev`, `echo`,
`retro`, `bass`, `treble` (the last two are flat at 50). Add-ons' effects go by their `name`. Unnamed ones are flat.

### `opensing.on(event, function)`

| Event | Arguments | When |
|---|---|---|
| `"ready"` | none | The helper has started. `opensing.server` and `opensing.auth` are now set. |
| `"song_removed"` | `song`: `{"id", "title", "artist"}` | The host deleted a song from the library (Songs tab, Delete). Not sent for `opensing.remove()`. |
| `"lists_changed"` | `lists`: `[{"name", "songs", "hidden"}]` | The host changed their lists under Songs. Not sent for `opensing.set_lists()`. |
| `"party_started"` | none | The host began a new party: the queue, the singers and everything add-ons were showing are gone. Clear your scores and votes here. |
| `"song_started"` | `entry`: `{"qid", "song", "title", "artist", "singer", "singer_id"}` | A song has begun to play. Also sent when the helper starts in the middle of one, so the same `qid` can come twice: it is the same performance. |
| `"song_ended"` | `entry`, plus `"how"`: `"sung"` or `"skipped"` | It is over. |
| `"break_started"` | `b`: `{"id": number, "next": entry or None, "seconds": number or None}` | A break between songs began: a song ended or was skipped. `id` is this break's; `next` is the song up next, if one is ready; `seconds` is left before it starts by itself, None when the host starts it. Once per break: more time, a changed countdown or skipping the song up next is the same break. Also sent, with the same id, when the helper starts during one, unless music is playing or the host stopped the music in that break (`break_music` still works in it). `break_music` belongs to the break it is called in: music that arrives after that break ended isn't played. The moment for `break_music`. Since 0.2.7. |
| `"break_changed"` | `b`, as `"break_started"` has it | Since 0.2.8. Another song is up next in the same break, because the host skipped the one before: same `id`, new `next`. For something shown or looked up about the next song. Not sent for more time or a changed countdown. |
| `"break_ended"` | `b`: `{"next": entry or None}` | The break is over: `next` is the song starting (its `song_started` follows), or None when the host began a new party. Any `break_music` has stopped. |
| `"singer_joined"` | `singer`: `{"singer", "singer_id"}` | Someone new is at the party: a guest joining from their phone, or a name the host or a guest added a song for. Once per singer: not when a phone comes back. A new party starts the count again. |
| `"queue_changed"` | `queue`: `[{"qid", "song", "title", "artist", "singer"}]` | A song was added, removed or moved, or left the queue to be sung. `queue` is the songs waiting, in order, without anyone's id. Also sent when the helper starts, and it can come again with the same queue. A name the host added who later joins from their phone is a second `singer_joined`; one that comes while the helper is off isn't sent later. These events from the party (with `party_started`, `song_started`, `song_ended` and the two break events) arrive one at a time, in order, so the last queue is the queue now. |
| `"song_requested"` | `request`: `{"song", "title", "artist", "singer", "by", "notes"}` | A guest asked for a song, and any `request_gate` let it in or sent it to the host. `singer` and `by` (who asked) are names. It has no `qid` yet. `notes` has what was filled in for this add-on's `request_fields`. |
| `"move_answered"` | `answer`: `{"qid", "to" or "with", "accepted": bool, "why"}` | A move this add-on asked the host for (`move_queue` / `swap_queue` with `ask=True`) is over. `why`: `"accepted"` (done: as many places as asked from where the song was then; `to` is where it went), `"already there"` (accepted, but it would stay where it is: nothing moved), `"turned down"`, or `"left the queue"` (a song in it was sung or removed, or a new party began: nothing changed). Only to the add-on that asked, after the `queue_changed` it caused. Not sent while the helper is off. Since 0.2.7. |
| `"song_made"` | `song`: `{"id", "title", "artist", "duration", "lyrics"}` | A song was just made (here, or by an add-on's maker), or supplied by a store's `fetch` (your own included). Its files can be read from `opensing.server` now. It appears in `/api/songs` a moment later, so use the dict you are given. |

Handlers are called from the helper's threads. Start your own `threading.Thread(daemon=True)` for anything slow or
repeating.

### `opensing.card(note="", fields=(), actions=(), status=None)`: the add-on's card, in the Add-ons tab

```python
opensing.card(
    note="A sentence or two.",
    fields=[{"name": "address", "label": "Address", "placeholder": "example.com"},                # kind "text" is the default
            {"name": "password", "label": "Password", "kind": "secret"},
            {"name": "quality", "label": "Quality", "kind": "choice", "options": ["small", {"value": "big", "label": "Big files"}]},
            {"name": "backup", "label": "Back up new songs", "kind": "switch"},
            {"name": "keep", "label": "Days to keep", "kind": "slider", "min": 1, "max": 30, "step": 1},
            {"name": "folder", "label": "Folder", "kind": "folder"},                                  # since 0.2.6
            {"name": "skip", "label": "Names to skip", "kind": "list", "placeholder": "A name"}],      # since 0.2.6
    actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
    status=status,
)
def save(values):   # {"address": "text", "password": "text", "quality": "big", "backup": True, "keep": 7, "folder": "C:/Music", "skip": ["Ann"]}; -> a line to show, or raise opensing.Problem
def save(values, progress):   # or take a second argument for work that takes minutes: progress("Deploying", done=3, total=10)
                              # shows under the card as it goes; done and total are optional and may be None
def status():       # -> {"text", "values", "hide", "labels", "attention"}, every key optional
```

- An action's name is lower-case letters, digits and hyphens, 30 at most. The card shows 12 fields and 6 actions at
  most.
- **An action runs in a separate process**, not in the helper: `setup` is called again there, but `ready` is not, so
  `opensing.server` is `None` and module-level state from the helper is not there. Share state through
  `opensing.settings` and `opensing.secrets`. It may take minutes.
- The line an action returns is shown under the card. Then, if the action succeeded, the helper restarts: `setup`
  runs afresh and `ready` happens again, so a setting an action saved is picked up there. (If a song is being made
  at that moment the helper doesn't restart, and the change waits for the next start of OpenSing.)
- `status()` runs in the helper each time the helper connects to the party: when OpenSing starts, after a card
  action that succeeded, and after a lost connection. Not on a timer, and not after an action that raised. Keep it
  under a second (cache anything slow). `opensing.show("card", ...)` adds a second line under it that you can
  change at any time. Keys: `text` (the line under the note), `values`
  (`{field: text}` to fill the fields), `hide` (names of actions, or since 0.2.7 of fields, to leave out for now), `labels` (`{action: label}`),
  `attention` (`{"text": ..., "action": name}`, shown in a box when OpenSing opens).
- `"advanced": True` on a field or an action keeps it under an **Advanced** heading that is closed until the host
  opens it: the manual way, the rarely needed. `opensing.card(..., guide="https://...")` shows a link, Instructions
  (inside Advanced when there is one). `steps=["...", "..."]` is how to set it up, a line each: a numbered list
  under **How to set it up**, closed until opened (ten steps at most). Keep `note` to a sentence or two on what the
  add-on does, and the card's first view to what most hosts need: one main button.
- Everything is shown as plain text. Field kinds: `text`, `secret`, `choice`, `switch`, `slider`, `folder`, `list`.
  In `status()`, `values` fills them: text for the first three, `True`/`False` for a switch, a number for a slider, a
  path for a folder, a list of text for a list.
- Folder and list values are checked before any of the card's buttons runs its action; a wrong one is refused with a
  message under the card naming the field, the action isn't run, and the host's edits stay.
- `folder` (since 0.2.6): a path, picked in the app or typed. The action gets `""` or a folder that exists (as given,
  or trimmed if only that exists). A drive can go: check it again when you use it, not by scanning in `status()`.
- `list` (since 0.2.6): text items the host adds and removes, repeats allowed. The action gets a list of strings,
  stripped, blanks dropped. Refused: more than 100 items, an item over 100 characters, or over 6,000 characters for
  `json.dumps(the list)` (non-English letters take 6 each). A list over that in `status()` `values` isn't sent; the
  card says it is too long to show, and its actions get `values` without that key: keep the stored list then. A
  `folder` or `list` field without a `name` stops the add-on loading, with the error on its card.
- The card also lists, by itself, what the add-on adds ("It adds: the effect Tremolo, …").

### The rest

```python
opensing.settings.get("key", default)     opensing.settings.set("key", value)    # JSON values, in a file of the add-on's own (see below)
opensing.party.get("key", default)        opensing.party.set("key", value)       # the same, wiped when a new party begins: scores, votes (since 0.2.8)
opensing.secrets.get("key")               opensing.secrets.set("key", "text")    opensing.secrets.delete("key")   # the keychain
opensing.server      # e.g. "http://127.0.0.1:8787"; None until "ready"
opensing.auth        # headers for requests to opensing.server; None until "ready"
opensing.Problem     # the exception whose text is shown to the host
opensing.log("text") # the helper's log; also, for one loaded from a folder, its card under Advanced
opensing.name, opensing.title, opensing.version, opensing.folder   # from addon.json; folder is a pathlib.Path
opensing.closed      # True once this add-on has been loaded again: threads you started should stop
opensing.refresh()   # have status() and ready() asked again now
opensing.keep(song_id)   # bring one of your store's songs into this computer's library now (again=True replaces)
opensing.songs()         # this computer's songs, with made_at, stats and old
opensing.remove(song_id) # delete a song here
opensing.lists(); opensing.set_lists(lists)   # the host's own lists
opensing.burst("🔥", by="Ann")   # floats up the TV and fades; where="across", phones=True
opensing.tv_css(css)             # styles for the TV, on top of any look
opensing.scene("fireworks", seconds=5, text="Bravo!")   # your own animation, drawn by those styles
opensing.now_buttons_on(False)   # hide this add-on's now_buttons
opensing.break_music("tune.mp3", loop=False)   # since 0.2.7: music where the sound plays, in this break only (else Problem "Not between songs.");
                                 # in the add-on's folder or a whole path; mp3/m4a/ogg/wav/flac, 50 MB at most; None stops yours.
                                 # The host's volume and Stop the music apply; it stops when the next song starts; the latest call wins.
                                 # The same file again isn't uploaded again. Under try, after event break_started, it is printed.
opensing.helper      # the folder of OpenSing's own helper (see maker)
opensing.image("logo.png")   # a picture in the add-on's folder (png, jpg, svg, webp, gif) as a data: address, for css
```

`settings` re-reads its file on every `get` and rewrites the whole file on every `set`, so the helper and a card's
action see each other's changes. It is safe to call from threads, but two `set` calls at the same instant from two
processes can lose one of them: don't use it as a counter that both write.

## A song's id

Exactly 11 characters from `A-Z a-z 0-9 - _`. Every `id` you return must match, and must always mean the same song.
If your own ids are different, derive one: for example the first 11 characters of
`base64.urlsafe_b64encode(hashlib.sha256(your_id.encode()).digest()).decode()`.

## A finished song (what a store's `fetch` writes)

| File | What | Needed |
|---|---|---|
| `backing.m4a` | The music without the lead singer (AAC in MP4) | Always |
| `lead.m4a` | The lead singer alone, same length; a silent track if there is none | Always |
| `lyrics.json` | The words and their timing | Always |
| `bvox.m4a` | Backing vocals alone | Optional |
| `lead1.m4a`, `lead2.m4a` | The two singers apart, for lines they sing together | Optional, duets |
| `video.mp4` | A karaoke video's picture (H.264, no sound) | Karaoke videos |
| `graphics.cdg` | A karaoke disc's pictures (CD+G) | Karaoke discs |

```json
{ "timing": 2, "lines": [
  { "i": 0, "t": 12.4, "e": 15.9,
    "words": [ { "w": "Hello", "t": 12.4, "e": 12.9 }, { "w": "(hello)", "t": 13.0, "e": 13.4, "bg": true } ] } ] }
```

`t` and `e` are seconds from the start. `i` is the line's number. `bg: true` marks a backing-vocal word. For duets
only, each line has `"who"`: `0`, `1`, or `2` for both. A karaoke video's file is `{"lines": [], "video": true}`, a
disc's `{"lines": [], "graphics": true}`, and a song with no words `{"lines": []}`.

In what `fetch` returns, `lyrics` is one of `"aligned"`, `"check"`, `"none"`, `"cdg"`, `"video"`: the same word
`/api/songs` and `song_made` give for a song, so keep it and return it unchanged. `duration` is seconds. `stats` is
any small dict that is kept with the song for the record; the original can't be read back, so `{}` or
`{"from": "my store"}` is fine.

**The usual store keeps OpenSing's own files unchanged**: copy them out when a song is made, copy them back in
`fetch`. Then nothing needs converting, and you also keep each song's title, artist, duration and `lyrics` word (a
small JSON file of your own next to the song's files is the simple way).

## A song folder (finished songs on disk, readable by any store)

A crate is a folder of song folders, each named by the song's id, holding its files under the names above and
`song.json`: `{"format": 1, "title", "artist", "duration", "lyrics", "stats", "files"}` (what `fetch` returns, plus
`format`). Readers skip a folder whose name isn't an id, whose `song.json` is missing, invalid or over 64 KB, or
whose `files` has a name outside the table or a file that isn't there; a name from `song.json` becomes a path only
after that check. In a shared folder, also skip links, anything whose real path is outside the crate, a
`lyrics.json` over 2 MB and other files over 2 GB; pass `stats` on only if they pass OpenSing's check, else `{}`.
Writers write `<id>.part`, rename an existing `<id>` to `<id>.old`, rename `.part` to `<id>`, then delete `.old`. A
`.part`/`.old` unchanged for an hour is stale: delete a `.part`; rename an `.old` back to `<id>` if that is missing,
else delete it. `addons/banana-crate` reads and writes this format.

## OpenSing on this computer (after `"ready"`)

```python
import requests
songs = requests.get(f"{opensing.server}/api/songs", headers=opensing.auth, timeout=30).json()
# -> [{"id", "title", "artist", "duration", "lyrics"}], every song on this computer, by artist then
#    title; with opensing.auth also "mode", and "old": True and "duet": True when so (see opensing.songs())
r = requests.get(f"{opensing.server}/api/files/{song_id}/{name}", headers=opensing.auth, timeout=120)
# name: one of the files above, or "original" (the recording it was made from). 404 if the song has no such file.
```

There is no list of which files a song has: ask for each optional name and treat `404` as "it has none".

Read only. Never write to these addresses.

## Start from the template

`python helper/addons.py new <folder> <parts...>` writes a working add-on with the parts named (`card`, `effect`,
`format`, `lyrics`, `finish`, `store`, `source`, `maker`, `soundcard`, `look`, `request`, `colours`, `vote`, `rate`,
`guest`, `host`, `wayin`, `events`). Start there and change it, so the shape is right from
the first line.

## Check your work

From a copy of the OpenSing repo, with any Python 3.10+ (OpenSing itself need not be installed or running):

```
python helper/addons.py try <your folder>                      what it offers; fails if setup() fails
python helper/addons.py try <your folder> search "some text"   a source
python helper/addons.py try <your folder> get <id>
python helper/addons.py try <your folder> find "some text"     a store
python helper/addons.py try <your folder> fetch <id>
python helper/addons.py try <your folder> browse [page]        a store's browse (page 0 without a number)
python helper/addons.py try <your folder> read <a file>        a file type: what about() and read() give for that file
python helper/addons.py try <your folder> lyrics <audio file>  a place to find lyrics
python helper/addons.py try <your folder> make <audio file>    a maker: what it writes and returns
python helper/addons.py try <your folder> credits title=.. artist=.. [singers=A,B] [duet=yes|no]   a "credits" step
python helper/addons.py try <your folder> separate <audio file>                 a "separate" step, on its first minute
python helper/addons.py try <your folder> tracks [audio file]                   a "tracks" step
python helper/addons.py try <your folder> song-effect [choice] [audio file]     a song effect
python helper/addons.py try <your folder> look                 a TV look: that its css is there
python helper/addons.py try <your folder> effect [name]        a voice or whole-mix effect: shape, time per block, how much it changes
python helper/addons.py try <your folder> listener [singers=Ann,Ben] [recording] [guide]   a listener: what done() says, how fast it hears
                                                               the sound, and a .wav to listen to (needs numpy)
python helper/addons.py try <your folder> output [recording]   an output: a recording through play(), then close(); how fast it takes them
python helper/addons.py try <your folder> card                 the card and its status, as the app gets them
python helper/addons.py try <your folder> guest <action> field=value as=Bob      a guest card's button, as the guest Bob
python helper/addons.py try <your folder> host <action> field=value              a host card's button
python helper/addons.py try <your folder> now <choice> singer=Ann as=Bob         a choice on the song being sung
python helper/addons.py try <your folder> queue singer=Ann as=Bob                its button on a waiting song
python helper/addons.py try <your folder> host-button singer=Ann                 its button for the host on a song
python helper/addons.py try <your folder> song-button title=Hello artist=Ann     its button on a saved song, as the host
python helper/addons.py try <your folder> song-button title=Hello as=Bob         ... as the guest Bob
python helper/addons.py try <your folder> event song_started singer=Ann qid=2    as if it happened (any event it listens for)
python helper/addons.py try <your folder> event break_started seconds=30          a break, so break_music can play (artist=, title=: the next song's)
python helper/addons.py try <your folder> event queue_changed songs=3 singer=Ann  three songs waiting, all Ann's
python helper/addons.py try <your folder> gate title=Respect singer=Ann queue=Hello,Respect:Bob sung=Other
                                          its request gate on a request; queue= and sung= (a minute ago) are titles, Title:Name for another singer
python helper/addons.py try <your folder> fill singer=Ann title=Hello as=Bob     what it fills in on Bob's request form for Ann
python helper/addons.py try <your folder> pin 2468                               a guest types its guest card's PIN
python helper/addons.py try <your folder> move qid=2 to=0 ask                    as if it called move_queue; with ask, the host's yes (move_answered)
python helper/addons.py try <your folder> event move_answered qid=2 accepted=no  the host's no

In these, `singer=`, `qid=` (default 1: give each song its own), `as=Name` (a guest; `id=` too, for two guests with
one name) and, for `song_ended`, `how=skipped` change what the add-on is told.
python helper/addons.py try <your folder> <action> field=value other="two words"
python helper/addons.py try <your folder> event singer_joined singer=Ann --then queue as=Ann --then queue as=Ann
```

Several steps go in one call with `--then` between them: they run in order on the add-on loaded once, so state kept in
memory carries over between them, and each step's result is printed under `Step 1: ...`, `Step 2: ...` (with no
values: `field=•••`, and `{…}` for JSON). A step that fails, a choice that isn't there, or a press that crashes
is wrong, the next steps still run, and the exit code is 1. A refusal with `opensing.Problem` is not wrong.

Each prints the add-on's answer and checks its shape. `WRONG: ...` lines say what to fix, and the exit code is 1.
An action that refuses with `opensing.Problem` prints its words and still counts as the right shape (exit code 0).

Each `try` is a fresh process: state kept only in memory is gone by the next one, so keep what must last in
`opensing.settings`. `try` prints every `show(...)`, `label(...)` and `join_address` the add-on calls, each `progress` line of a card
action or a maker, and (with nothing after the folder) whether each maker says it is ready. A `status()`
that fails, or an action name that doesn't exist, is reported as wrong.

Under `try`, the add-on's settings are real and stay between runs: they are in `helper/addon-settings/<name>.json` of
the repo copy (delete it to start clean). Secrets go to this computer's keychain if this Python has `keyring`;
otherwise `try` keeps them in a plain temporary file and says so. `try` writes nothing into the add-on's folder.
`try` does not start OpenSing: `"ready"` never happens, `opensing.server` is `None`, and `song_made` is never sent.
So code that needs the server can only be tried in the app: tell the person to open the Add-ons tab and choose **Add new**,
then **From folder** (before 0.2.8: **Add one from a folder**). After that, saving a file reloads the add-on in the running app within a second or two; no restart.
Its card then shows under Advanced how long each part last took (search, get, details, find, fetch, original, read,
lyrics, last step, make, each event; a generator until it is done or closed) and its last 20 log lines (a line each, as many of
the newest as fit in its share of about 12,000 characters, split among the add-ons being built), failures included by the part and the error's name only, as of the last time admin was told (a reload or
`opensing.refresh()`). Installed add-ons don't show these.

`examples/addons/hello` is the one to read first (a card, a setting, a store, an event). OpenSing's own add-ons,
in the `addons` folder, are working examples of the rest:
`fireworks` (events, bursts, and a scene of its own on the TV), `live-reactions` (`now_buttons`, bursts and a host card), `banana-party` (a TV look, request fields, a guest card and ratings), `party-link` (`door`, `join_address` and a host card switch), `modal-maker` (a maker that runs `opensing.helper`'s song making elsewhere), `banana-peel` (`song_button` and `update_song`), `banana-welcome` (`singer_joined`, `queue_changed` and words on the TV), `banana-split` (a step of making a song: separating the voices), `tremolo` (an effect, a preset, a slider field), `banana-limiter` (an effect on the whole mix), `lrc-songs` (a file type, lyrics, a last step and two switches in
one add-on), `banana-words` (a file type that hands over music and words to be made), `banana-folders` (a folder field and a list field on a card), `banana-crate` (a store with `browse` kept in a song folder, and a `song_button` that writes to it), `banana-lounge` (`break_started` and `break_music`), `banana-key` (`song_effect`), `banana-tune` (an effect with `song=True`), `banana-pitch` (`listener`), `banana-room` (`output`), `banana-bouncer` (`request_gate`), `banana-bar` (`request_fields` with `fill`, `guest_card` with `pin`) and `banana-votes` (`queue_button`, `move_queue` and `move_answered`). A last step (`finish`) and `song_made` can't be run by `try`: they need a song being made in the app.
Under `try`, a switch is given as `name=yes` or `name=no`, a slider as `name=7`, and a list as `name=one,two`.

## Common mistakes

- Doing network or disk work at import time or in `setup`. Do it in a handler, a thread, or lazily.
- An effect that changes nothing, or far too little to hear. `try ... effect` says by how much it changes the sound
  with the slider at the top: aim for something a person would notice, and tell the person to listen to the file.
- Returning ids that aren't 11 characters, or leaving `lead.m4a` out of a song.
- Expecting `opensing.server` inside a card action, or inside `try`. It is only set in the helper, after `"ready"`.
- Looking a new song up in `/api/songs` inside `song_made`. It may not be listed yet: use the dict the handler gets.
- Keeping state in module variables and expecting a card action to see it. Actions run in another process.
- A background thread that never ends. The add-on is loaded again whenever its files change, and each load would
  start another: loop `while not opensing.closed:`.
- Making a request on every `find` call.
- Subfolders in the add-on's folder, or files it writes there. Write to a folder the host chose, or keep small values
  in `opensing.settings`.
- Importing the helper's own modules (`make`, `library`) in `addon.py`. They work today and are not part of the
  API. (A maker that sends OpenSing's song-making files somewhere else to run is different, and supported: see
  `opensing.helper`.)

## Publishing

A marketplace is an `addons.json` at the top of a GitHub repo, which hosts add as `owner/repo` (or an https address
of an `addons.json`). OpenSing's own, `a-streetcoder/OpenSing`, is there from the start:

```json
{ "name": "My add-ons", "addons": [ {
  "name": "my-addon", "title": "My add-on", "description": "One line.", "version": "1.0.0", "category": "examples", "path": "my-addon",
  "files": { "addon.json": "<sha256>", "addon.py": "<sha256>" } } ] }
```

`files` lists every file in the add-on's folder (at most 30, each under 5 MB) with the SHA-256 of its exact bytes as
downloaded. A pack lists `addon.json` alone and says `"pack": true` next to `files`. Add a `.gitattributes` containing `* -text` to the repo so git doesn't change line endings, and recompute
the fingerprints whenever a file changes. Raise `version` in both files to offer an update. `category` (`core`,
`languages` or `examples`, any case; anything else or none is Other) picks the card's section, in that order, then Other. The first
100 add-ons of a list are read.
