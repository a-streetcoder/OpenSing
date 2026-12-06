# Add-ons

An add-on gives OpenSing more to do: another place to find songs, somewhere to keep finished ones, something that
happens when a song is made. OpenSing ships none and works without any. This page is for people who want to build one.

What an add-on can reach today is listed under [What an add-on can offer](#what-an-add-on-can-offer). Where this is
going (sound cards, file types, voice effects, and in time every part of the app) is in the [roadmap](addons-roadmap.md).

Building one with an AI assistant? Give it [this page](addons-for-assistants.md): everything on one page, written for it.

## Before you start: what an add-on is allowed to do

Everything. An add-on is Python code that runs inside OpenSing's helper, on the host's computer, with the same access
as OpenSing itself: files, the internet, the keychain. There is no sandbox. That is why OpenSing has no marketplace of
its own, asks before installing one, and checks every downloaded file against a fingerprint. Tell your users what
yours does, and keep it readable.

## Try the example

`examples/addons/hello` is a complete add-on: a card in Settings, one saved value, and a store with one short song.

In OpenSing:

1. Open Settings and go to **Add-ons** at the end.
2. Choose **Load from a folder** and pick `examples/addons/hello`.
3. A card called Hello appears. Type a greeting and choose Save.
4. Open Add a song, search for "hello", and add the result. It plays, with its words.

A folder loaded this way is read from where it is, so you can edit it and see the change the next time the helper
starts (restart OpenSing, or switch the add-on off and on).

Without the app, from a copy of this repo. Any Python 3.10 or later will do (add `pip install requests` if your add-on
uses it); nothing else of OpenSing needs to be installed or running:

```
python helper/addons.py try examples/addons/hello                       what it offers
python helper/addons.py try examples/addons/hello find hello            a store's search
python helper/addons.py try examples/addons/hello fetch hello-addon     a store's song, written to a temporary folder
python helper/addons.py try examples/addons/hello card                  its card, as admin gets it
python helper/addons.py try examples/addons/hello save greeting=Ciao             one of its card's buttons
```

A source has `search <text>` and `get <id>` in the same way. Each one prints what the add-on answered and checks its
shape: a line starting `WRONG:` says what to fix, and the command then ends with an error. `try` doesn't start
OpenSing, so `opensing.server` is not set and the `ready` event doesn't happen. The add-on's settings are real under
`try` and stay between runs (`helper/addon-settings/<name>.json`).

## The two files

```
my-addon/
  addon.json
  addon.py
```

`addon.json`:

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

| Field | What it is |
|---|---|
| `name` | Lower-case letters, digits and hyphens, up to 40. It identifies the add-on, so don't change it. |
| `title`, `description` | What the host sees. |
| `version` | Any text. A marketplace offers an update when its version differs from the installed one. |
| `api` | `1`. OpenSing refuses an add-on written for another number, and says so on its card. |
| `needs` | Optional. Python packages to install with pip: a name, with extras and a version if you want. |

`addon.py` has one function, which OpenSing calls once when the helper starts:

```python
def setup(opensing):
    ...
```

Inside it you tell OpenSing what the add-on offers. You can keep more code in other files next to `addon.py` and
import them as usual.

## What an add-on can offer

### A source: somewhere songs come from

```python
opensing.source(search, get, details=None)
```

- `search(text)` returns a list of `{"id", "title", "artist", "duration"}`. An `id` is exactly 11 letters, digits,
  `-` or `_`. To show a line above the results, return `{"items": [...], "note": "..."}`.
- `get(id, folder)` saves that song's audio in `folder` and returns `(path, details)`. OpenSing then removes the
  vocals and times the lyrics as it does for any file. `details` may be `None`, or a dict with what you know
  (`title`, `artist`, `album`, `duration`), which helps find the lyrics.
- `details(id)`, optional, returns those details without the audio.

One source is used at a time: the first one loaded.

### A store: somewhere finished songs are kept

```python
opensing.store(find, fetch)
```

- `find(text)` returns songs the store has: `{"id", "title", "artist", "duration", "kind"}`, with `kind` one of
  `audio`, `cdg` or `video`. It is called as the host types (at least 2 characters), so keep it fast. Its results
  are added to what Add a song finds, after the music folder's, and OpenSing leaves out the songs this computer
  already has. A store works with or without a music folder chosen.
- `fetch(id, folder, progress)` writes a finished song's files into `folder` and returns
  `{"title", "artist", "duration", "lyrics", "stats", "files": [names]}`, or `None` if it doesn't have that song, and
  OpenSing makes it as usual. Call `progress("a few words")` to say what is happening. If the store has the song
  but can't hand it over, raise `opensing.Problem` with the reason, and the host sees it.

Several stores can be installed at once: all are searched, and the first that has a song supplies it.

[A finished song](#a-finished-song) says what those files are. The simplest store keeps the files OpenSing made,
unchanged, and gets them from [OpenSing on this computer](#opensing-on-this-computer).

### Events

```python
opensing.on("ready", lambda: ...)            # the helper has started; opensing.server and opensing.auth are set
opensing.on("song_made", lambda song: ...)   # a song was just made here, or supplied by a store
# song is {"id", "title", "artist", "duration", "lyrics"}; its files can be read from opensing.server now
```

Handlers run in the helper's own threads, so start a thread of your own for anything slow.

### A card in Settings

```python
opensing.card(
    note="What this add-on is, in a sentence or two.",
    fields=[{"name": "address", "label": "Address", "placeholder": "example.com"},
            {"name": "password", "label": "Password", "secret": True}],
    actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
    status=status,
)
```

OpenSing draws the card; none of your code runs in the page, and everything you return is shown as plain text.

- An action's `run(values)` gets the fields as a dict and returns a line to show. It runs in a process of its own, so
  it may take minutes (waiting for someone to sign in, say), and it shares nothing with the helper except
  `settings` and `secrets`. When it succeeds, the helper starts again and loads the add-on afresh, so `ready`
  happens again.
- `status()` runs when the helper connects to the party: as OpenSing starts and after an action. Keep it quick.
- `status()` returns a dict, every key optional:

| Key | What it does |
|---|---|
| `text` | The line under the note. |
| `values` | `{field: text}` to fill the fields with. |
| `hide` | Names of actions to leave out for now. |
| `labels` | `{action: label}` to rename a button for now. |
| `attention` | `{"text": ..., "action": name}`: shown in a box when OpenSing opens, with that action's button. For "you need to sign in again". |

### Saved values, secrets, and problems

```python
opensing.settings.get("key", default)      opensing.settings.set("key", value)     # a JSON file of the add-on's own
opensing.secrets.get("key")                opensing.secrets.set("key", "value")    # the computer's keychain
opensing.secrets.delete("key")
raise opensing.Problem("Words for the host.")     # shown as it is; anything else is logged and shown as a failure
opensing.log("for the helper's log")
```

Put passwords, tokens and passes in `secrets`, never in `settings`.

### The helper's own code

`addon.py` runs inside the helper, so it can import the helper's modules (`make`, `library`). They are not part of the
add-on API and change between versions. If you need something from them, say so in an issue, and it can become a
proper part of `opensing`.

## A finished song

A song is a folder of files with fixed names. A store's `fetch` writes them, and lists the ones it wrote in `files`.

| File | What it is | |
|---|---|---|
| `backing.m4a` | The music without the lead singer. AAC audio in an MP4 file. | Always |
| `lead.m4a` | The lead singer alone, the same length. The host can turn it up or down. With no singer to offer, write a silent track of the song's length. | Always |
| `lyrics.json` | The words and when each is sung (below). | Always |
| `bvox.m4a` | Backing vocals alone. | If the song has them |
| `video.mp4` | A karaoke video's picture, H.264, without sound. Its sound is `backing.m4a`. | Karaoke videos |
| `graphics.cdg` | A karaoke disc's lyric pictures (CD+G). | Karaoke discs |

`lyrics.json`:

```json
{
  "timing": 2,
  "lines": [
    { "i": 0, "t": 12.4, "e": 15.9, "who": 0,
      "words": [ { "w": "Hello", "t": 12.4, "e": 12.9 }, { "w": "(hello)", "t": 13.0, "e": 13.4, "bg": true } ] }
  ]
}
```

- `lines` are in order. `t` and `e` are when a line, or a word, starts and ends, in seconds from the start of the song.
- `i` is the line's number in the original lyrics. `bg` marks a word sung by the backing vocals; it is shown smaller.
- `who` is only for duets: `0` or `1` for each singer, `2` for both. Leave it out of every line otherwise.
- `timing` is the version of OpenSing's timing rules that made the file. Write `2`, or copy what you were given.
- A karaoke video has `{"lines": [], "video": true}`, and a karaoke disc `{"lines": [], "graphics": true}`: their words
  are in the picture.
- A song with no words at all has `{"lines": []}`.

What `fetch` returns, besides `files`:

| Key | What it is |
|---|---|
| `title`, `artist` | Text. |
| `duration` | Seconds. |
| `lyrics` | How the words were made: `aligned` (timed, trusted), `check` (timed, but the host should look), `none`, `cdg` or `video`. |
| `stats` | Any small dict about how the song was made, kept with it. `{}` is fine. |

## OpenSing on this computer

Once `ready` has happened, `opensing.server` is the address of OpenSing's own server on this computer (such as
`http://127.0.0.1:8787`) and `opensing.auth` is the headers its requests need. Use any HTTP library; the helper has
`requests`.

| Request | Answer |
|---|---|
| `GET {server}/api/songs` | Every song on this computer: a list of `{"id", "title", "artist", "duration", "lyrics"}`. |
| `GET {server}/api/files/<id>/<name>` | One file of a song, by the names in the table above. Also `original`: the recording the song was made from, when it was kept. `404` if the song doesn't have that file, which is also how to find out which optional files it has. |

```python
import requests
songs = requests.get(f"{opensing.server}/api/songs", headers=opensing.auth, timeout=30).json()
audio = requests.get(f"{opensing.server}/api/files/{songs[0]['id']}/backing.m4a", headers=opensing.auth, timeout=120).content
```

These only answer on the host's own computer. Don't write to them: to add a song, be a source or a store, and let
OpenSing put the files in place.

## When something goes wrong

- An add-on that fails in `setup` is left out for that run. Its card shows the reason.
- A source, store or event handler that fails is logged, and the party carries on without its answer.
- The helper's log (in the OpenSing window's error screen, or the terminal in a development copy) has the details.

Try your add-on from its folder as you build it, with the `try` commands under [Try the example](#try-the-example):
they check the shape of every answer. `python helper/addons.py --check` tests the loader itself with the example.

## Publishing: a marketplace

A marketplace is a file called `addons.json` that lists add-ons and the fingerprint (SHA-256) of each of their files.
Put it at the top of a GitHub repo, and hosts add your marketplace as `owner/repo`. Any `https` address of such a file
works too.

```json
{
  "name": "My add-ons",
  "addons": [
    {
      "name": "my-addon",
      "title": "My add-on",
      "description": "One line that says what it does.",
      "version": "1.0.0",
      "path": "my-addon",
      "files": {
        "addon.json": "<sha256 of the file>",
        "addon.py": "<sha256 of the file>"
      }
    }
  ]
}
```

- `path` is the add-on's folder, relative to `addons.json`. Files are plain names in that folder, up to 30 of them.
- `files` must list `addon.json` and `addon.py`, and any other file the add-on needs.
- The fingerprint is of the file exactly as it is downloaded. Git on Windows may change line endings, which changes
  the fingerprint: add a `.gitattributes` file with the line `* -text` to the repo, and compute fingerprints with
  `sha256sum` (or `Get-FileHash` in PowerShell) on the files you commit.
- To release a new version: change the files, the `version` in both `addon.json` and `addons.json`, and the
  fingerprints. Hosts are offered the update on the add-on's card; nothing updates by itself.

When a host installs your add-on, OpenSing downloads each file, refuses any that doesn't match its fingerprint,
installs what `needs` asks for, and puts the folder in its data folder. Removing the add-on deletes that folder.
