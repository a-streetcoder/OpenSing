# Building an OpenSing add-on: one page for AI assistants

You are helping someone build an add-on for OpenSing, a karaoke app that makes karaoke songs from the host's own music.
This page is complete: you need nothing else to build one. The longer guide for people is [addons.md](addons.md).

## The rules

1. An add-on is a **folder** with `addon.json` and `addon.py`. Other files may sit next to them, in that folder only
   (no subfolders), with names made of letters, digits, `.`, `-` and `_`.
2. `addon.py` defines `setup(opensing)`. OpenSing calls it once, when its helper starts. Everything the add-on offers
   is registered there, by calling methods on `opensing`. Do nothing slow in `setup`.
3. It is Python 3.10+, running inside OpenSing's helper process, on the host's computer, with full access. No sandbox.
4. It can only do what is listed under **The API**. It cannot add voice effects, file types, sound cards, or anything
   on the TV, phone or admin pages. Those are on the [roadmap](addons-roadmap.md), not built. Say so if asked for one.
5. Check every change with the `try` command (**Check your work**). Don't say it works until `try` says
   `That has the right shape.`
6. Passwords, tokens and passes go in `opensing.secrets`, never in `opensing.settings`, a file, or the log.
7. To tell the host something went wrong, `raise opensing.Problem("Plain words.")`. Any other exception is logged and
   shown as a general failure.

## addon.json

```json
{
  "name": "my-addon",
  "title": "My add-on",
  "description": "One line that says what it does.",
  "version": "1.0.0",
  "api": 1,
  "needs": ["some-package==1.2.3"]
}
```

`name`: lower-case letters, digits, hyphens; starts with a letter or digit; at most 40. `api` must be `1`. `needs` is
optional: pip packages (a name, optional `[extras]`, optional `==`, `>=`, `<=` or `~=` version; nothing else). The
helper already has `requests`.

## The API

Everything is a method or attribute of the `opensing` object given to `setup`. Keep a reference to it.

### `opensing.source(search, get, details=None)`: somewhere songs come from

```python
def search(text):            # -> [{"id", "title", "artist", "duration"}]  or  {"items": [...], "note": "a line above the results"}
def get(song_id, folder):    # save the audio in folder (a pathlib.Path); -> (path_of_the_file, details_or_None)
def details(song_id):        # optional; -> {"title", "artist", "album", "duration"} without the audio
```

OpenSing then removes the vocals from that audio and finds and times the lyrics. Only the first source loaded is used.

### `opensing.store(find, fetch)`: somewhere finished songs are kept

```python
def find(text):                       # -> [{"id", "title", "artist", "duration", "kind"}]   kind: "audio", "cdg" or "video"
def fetch(song_id, folder, progress): # write the song's files into folder; -> the dict below, or None if this store hasn't got it
```

`fetch` returns `{"title", "artist", "duration", "lyrics", "stats", "files"}`. `files` is the list of names it wrote.
`progress("a few words")` shows on screen. Return `None` for a song you don't have: OpenSing then makes it itself.
`find` is called on every keystroke in Add a song, so keep it fast (cache a catalogue; don't make a request per call).

### `opensing.on(event, function)`

| Event | Arguments | When |
|---|---|---|
| `"ready"` | none | The helper has started. `opensing.server` and `opensing.auth` are now set. |
| `"song_made"` | the song's id | A song was just made or added on this computer. Its files can be read now. |

Handlers are called from the helper's threads. Start your own `threading.Thread(daemon=True)` for anything slow or
repeating.

### `opensing.card(note="", fields=(), actions=(), status=None)`: the add-on's card in Settings

```python
opensing.card(
    note="A sentence or two.",
    fields=[{"name": "address", "label": "Address", "placeholder": "example.com"},
            {"name": "password", "label": "Password", "secret": True}],
    actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
    status=status,
)
def save(values):   # values: {"address": "...", "password": "..."}; -> a line to show, or raise opensing.Problem
def status():       # -> {"text", "values", "hide", "labels", "attention"}, every key optional
```

- An action's name is lower-case letters, digits and hyphens.
- **An action runs in a separate process**, not in the helper: `setup` is called again there, but `ready` is not, so
  `opensing.server` is `None` and module-level state from the helper is not there. Share state through
  `opensing.settings` and `opensing.secrets`. It may take minutes. When it ends, the helper restarts and reloads the
  add-on.
- `status()` runs in the helper each time it connects. Keys: `text` (the line under the note), `values`
  (`{field: text}` to fill the fields), `hide` (action names to leave out), `labels` (`{action: label}`),
  `attention` (`{"text": ..., "action": name}`, shown in a box when OpenSing opens).
- Everything is shown as plain text. There are only text and password fields and buttons: no choices, switches or
  sliders yet. For a choice, use two buttons.

### The rest

```python
opensing.settings.get("key", default)     opensing.settings.set("key", value)    # JSON values, in a file of the add-on's own
opensing.secrets.get("key")               opensing.secrets.set("key", "text")    opensing.secrets.delete("key")   # the keychain
opensing.server      # e.g. "http://127.0.0.1:8787"; None until "ready"
opensing.auth        # headers for requests to opensing.server; None until "ready"
opensing.Problem     # the exception whose text is shown to the host
opensing.log("text") # the helper's log
opensing.name, opensing.title, opensing.version, opensing.folder   # from addon.json; folder is a pathlib.Path
```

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

In what `fetch` returns, `lyrics` is one of `"aligned"`, `"check"`, `"none"`, `"cdg"`, `"video"`; `duration` is
seconds; `stats` is any small dict (`{}` is fine).

**The usual store keeps OpenSing's own files unchanged**: copy them out when a song is made, copy them back in
`fetch`. Then nothing needs converting, and you also keep each song's title, artist, duration and `lyrics` word (a
small JSON file of your own next to the song's files is the simple way).

## OpenSing on this computer (after `"ready"`)

```python
import requests
songs = requests.get(f"{opensing.server}/api/songs", headers=opensing.auth, timeout=30).json()
# -> [{"id", "title", "artist", "duration", "lyrics"}], every song on this computer
r = requests.get(f"{opensing.server}/api/files/{song_id}/{name}", headers=opensing.auth, timeout=120)
# name: one of the files above, or "original" (the recording it was made from). 404 if the song has no such file.
```

Read only. Never write to these addresses.

## Check your work

From a copy of the OpenSing repo, with any Python 3.10+ (OpenSing itself need not be installed or running):

```
python helper/addons.py try <your folder>                      what it offers; fails if setup() fails
python helper/addons.py try <your folder> search "some text"   a source
python helper/addons.py try <your folder> get <id>
python helper/addons.py try <your folder> find "some text"     a store
python helper/addons.py try <your folder> fetch <id>
python helper/addons.py try <your folder> card                 the card and its status, as the app gets them
python helper/addons.py try <your folder> <action> '{"field": "value"}'
```

Each prints the add-on's answer and checks its shape. `WRONG: ...` lines say what to fix, and the exit code is 1.
`try` does not start OpenSing: `"ready"` never happens, `opensing.server` is `None`, and `song_made` is never sent.
So code that needs the server can only be tried in the app: tell the person to use Settings, Add-ons, **Load from a
folder**, and restart OpenSing after each change.

`examples/addons/hello` is a working add-on with a card, a setting, a store and an event. Read it first.

## Common mistakes

- Doing network or disk work at import time or in `setup`. Do it in a handler, a thread, or lazily.
- Returning ids that aren't 11 characters, or leaving `lead.m4a` out of a song.
- Expecting `opensing.server` inside a card action, or inside `try`. It is only set in the helper, after `"ready"`.
- Keeping state in module variables and expecting a card action to see it. Actions run in another process.
- Making a request on every `find` call.
- Subfolders in the add-on's folder, or files it writes there. Write to a folder the host chose, or keep small values
  in `opensing.settings`.
- Importing the helper's own modules (`make`, `library`). They work today and are not part of the API.

## Publishing

A marketplace is an `addons.json` at the top of a GitHub repo, which hosts add as `owner/repo`:

```json
{ "name": "My add-ons", "addons": [ {
  "name": "my-addon", "title": "My add-on", "description": "One line.", "version": "1.0.0", "path": "my-addon",
  "files": { "addon.json": "<sha256>", "addon.py": "<sha256>" } } ] }
```

`files` lists every file in the add-on's folder (at most 30, each under 5 MB) with the SHA-256 of its exact bytes as
downloaded. Add a `.gitattributes` containing `* -text` to the repo so git doesn't change line endings, and recompute
the fingerprints whenever a file changes. Raise `version` in both files to offer an update.
