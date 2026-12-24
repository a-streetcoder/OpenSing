# Add-ons

An add-on gives OpenSing more to do: another place to find songs, somewhere to keep finished ones, something that
happens when a song is made. OpenSing ships none and works without any. This page is for people who want to build one.

What an add-on can reach today is listed under [What an add-on can offer](#what-an-add-on-can-offer). Where this is
going (sound cards, file types, voice effects, and in time every part of the app) is in the [roadmap](addons-roadmap.md).

Building one with an AI assistant? Give it [this page](addons-for-assistants.md): everything on one page, written for it.

## Before you start: what an add-on is allowed to do

What it lists in [`permissions`](#permissions), as far as OpenSing can hold it to that. This isn't a sandbox: a pack runs nothing, but any other add-on is code, and can reach the host's files whatever it lists. An add-on is Python code that runs on the host's computer, in a program of its own that OpenSing's helper starts (since 0.2.8; its voice effects, listeners and outputs run in the voice mix). It has the same access
to the computer as OpenSing itself. Its own program keeps a crash or a hang from stopping the party, but it is not a sandbox. That is why OpenSing installs none by itself, asks before installing one, and checks every downloaded file against a fingerprint. Tell your users what
yours does, and keep it readable.

## Who is in charge: the host

Add-ons are the host's. Only the host adds, switches off, updates or removes one, and only in the OpenSing app on
their own computer: not from admin on another device, and never from a guest's phone.

So when this guide says an add-on changes a page, it means the host chose an add-on that does. A guest can't add
anything to the guests' page, and nobody can add anything to the TV from the TV. Guests only see and use what the
host's add-ons put in front of them: a card under More, a different look on the TV.

## Try the example

Each of these is a complete add-on:

| Example | What it shows |
|---|---|
| `examples/addons/hello` | A card with a setting, a store with one short song, an event |
| `addons/fireworks` | Applause when a song starts and fireworks when it ends: events, bursts, an animation of its own on the TV |
| `addons/banana-split` | Separates the voices in a second, the old way: `opensing.step("separate", ...)` |
| `addons/banana-credits` | Tidies a song's credits before it is made, so a duet is known for one: `opensing.step("credits", ...)` |
| `addons/banana-smoothie` | Cleans up a song's separated tracks before they are kept: `opensing.step("tracks", ...)` |
| `addons/banana-welcome` | A banana for every new singer and a count of the songs waiting: `singer_joined`, `queue_changed`, words on the TV |
| `addons/tremolo` | A voice effect, a preset that uses it, a slider on its card |
| `addons/banana-limiter` | An effect on the whole mix: a limiter for everyone |
| `addons/banana-tune` | A voice effect that follows the song (`song=True`): it pulls each note toward the guide voice's |
| `addons/banana-pitch` | A listener: scores each singer's pitch against the guide voice, shown on the TV after the song |
| `addons/banana-room` | An output: the song and the singers on another of this computer's speakers |
| `addons/lrc-songs` | Several parts in one: a file type, a place to find lyrics, a last step, two switches |
| `addons/banana-pack` | [A pack](#a-pack-an-add-on-with-no-code): presets and a song list, with no code |
| `addons/banana-desk` | A pack with a sound card's layout: a Focusrite Scarlett 2i2 |
| `addons/banana-language` | [A language](#a-language): the guests' phones in banana-speak |
| `addons/language-…` | Languages: admin, the TV and the guests' phones in Italian, Japanese, Korean, Filipino, Chinese (Simplified and Traditional), Vietnamese, Spanish, Brazilian Portuguese, Thai and Indonesian |
| `addons/banana-mic` | A driver: a pretend microphone that sings a tune, to try the voice mix without a microphone |
| `addons/banana-words` | A file type that needs making: music with a `.txt` of its words next to it |
| `addons/banana-folders` | A card with a folder and a list: it counts the bananas in the folder and looks for your words |
| `addons/banana-peel` | A button on each saved song: `song_button` and `update_song` |
| `addons/banana-crate` | A store with `browse`, kept in [a song folder](#a-song-folder), and a button on saved songs that writes to it |
| `addons/banana-lounge` | Music between songs: `break_started` and `break_music` |
| `addons/banana-key` | An effect on one song in the queue: `song_effect` |
| `addons/banana-bouncer` | A party rule for requests: `request_gate` |
| `addons/banana-bar` | A request field that fills itself in with the singer's usual, and a card behind a PIN: `request_fields` with `fill`, `guest_card` with `pin` |
| `addons/banana-skip` | A demo of taking payments, in test money: a guest pays on Stripe's page to put their song next up. [A page for one guest to open](#a-page-for-one-guest-to-open), `queue_button`, `move_queue` and `opensing.secrets` |
| `addons/banana-votes` | A vote button on waiting songs that moves the winner up: `queue_button`, `move_queue`, `move_answered`. In English, Italian and Japanese: [your words in other languages](#your-words-in-other-languages) |
| `addons/banana-twins` | [Libraries of its own](#libraries-of-its-own): finds songs saved twice with `xxhash`, which OpenSing doesn't have |
| `addons/banana-trivia` | [Permissions](#permissions): something about the next song's artist on the TV, looked up on Wikipedia, and again when another song is up next (`break_changed`). Guests say if they knew: [choices](#choices-in-another-language) with a value and a label |
| `addons/banana-catch` | [Pages of its own](#a-page-of-your-own): a game on the phones, its scores on the TV and for the host |

Start with `hello`.

In OpenSing:

1. Open the **Add-ons** tab.
2. Choose **Add new** at the top right, then **From folder**, and pick `examples/addons/hello`.
3. Hello appears under "On their own". Click it to open it, type a greeting and choose Save.
4. Open Add a song, search for "hello", and add the result. It plays, with its words.

A folder loaded this way is read from where it is, and OpenSing watches it: save a change to any of its files and
the add-on is loaded again within a second or two, with nothing restarted. Its card redraws, and an effect changes
while the microphones stay on. If the change breaks it, its card says why, and mending the file brings it back.

While you build it, its card also keeps, under **Advanced**, how long each of its parts last took (a search, its details, a find,
a fetch, an original, a file read, the last step, each event) and its last 20 log lines, as many as fit in its share
of about 12,000 characters, split among the add-ons being built: what it passed to `opensing.log`, a line each, and each part that failed, with the error's name
but not its text. They are as they were when the helper last told admin about its add-ons: when one is loaded again, or
calls `opensing.refresh()`. Add `addons/banana-welcome` this way, join the party from a phone, then save any of its
files: its card shows how long `singer_joined` took. An add-on installed from a marketplace shows neither; its lines
go to the helper's log only.

Without the app, from a copy of this repo. Any Python 3.10 or later will do (add `pip install requests` if your add-on
uses it); nothing else of OpenSing needs to be installed or running:

```
python helper/addons.py try examples/addons/hello                       what it offers
python helper/addons.py try examples/addons/hello find hello            a store's search
python helper/addons.py try examples/addons/hello fetch hello-addon     a store's song, written to a temporary folder
python helper/addons.py try examples/addons/hello browse 0              a page of a store's songs
python helper/addons.py try examples/addons/hello card                  its card, as admin gets it
python helper/addons.py try examples/addons/hello save greeting=Ciao             one of its card's buttons
python helper/addons.py try addons/tremolo effect                       a voice effect, timed on small blocks
python helper/addons.py try addons/lrc-songs read "Artist - Song.lrc"   a file type
python helper/addons.py try addons/banana-words read "Artist - Song.txt" a file type that needs making
python helper/addons.py try addons/lrc-songs lyrics "Artist - Song.mp3" a place to find lyrics
python helper/addons.py try my-addon guest vote for=Ann as=Bob                   a guests' card button, as the guest Bob
python helper/addons.py try my-addon host go say=Hello                           a host card button
python helper/addons.py try my-addon now 5 singer=Ann as=Bob                     a choice on the song being sung
python helper/addons.py try my-addon event song_started singer=Ann               as if it happened at the party
python helper/addons.py try addons/banana-welcome event singer_joined singer=Ann --then event queue_changed songs=1
```

The last runs two steps in one go: put `--then` between them. They run in order on the add-on loaded once, so what it
keeps in memory carries over from one step to the next, as at a party, and each step's result is printed under its
number.

A source has `search <text>` and `get <id>` in the same way. Each one prints what the add-on answered and checks its
shape: a line starting `WRONG:` says what to fix, and the command then ends with an error. `try` doesn't start
OpenSing, so `opensing.server` is not set and the `ready` event doesn't happen. The add-on's settings are real under
`try` and stay between runs (`helper/addon-settings/<name>.json`).

## Start one

```
python helper/addons.py new my-addon card effect
```

writes a working add-on into a new folder `my-addon`, with the parts you name: any of `card`, `effect`, `format`,
`lyrics`, `finish`, `store`, `source`, `maker`, `soundcard`, `look`, `request`, `colours`, `vote`, `guest`,
`host`, `wayin`, `events`. Each part is a few lines, ready to change. Then try it:

```
python helper/addons.py try my-addon
python helper/addons.py try my-addon effect
```

Trying an effect tells you how long it takes, how much it changes the sound (one that changes nothing is reported as
wrong), and saves a short sound file to listen to: a voice as it was, then through the effect.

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
  "permissions": ["internet"],
  "libraries": ["some-package==1.2.3"]
}
```

| Field | What it is |
|---|---|
| `name` | Lower-case letters, digits and hyphens, up to 40. It identifies the add-on, so don't change it. |
| `title`, `description` | What the host sees, as you write them, up to 60 and 600 characters. |
| `version` | Any text. A marketplace offers an update when its version differs from the installed one. |
| `api` | `1`. OpenSing refuses an add-on written for another number, and says so on its card. |
| `permissions` | What it uses, from 0.2.8: a list, `[]` for nothing. Without it, it can use everything, and the host is told so. See [Permissions](#permissions). |
| `libraries` | Optional, from 0.2.8. Python libraries of its own, as exact versions (`"xxhash==3.6.0"`). See [Libraries of its own](#libraries-of-its-own). Put `"opensing": "0.2.8"` with it, so an older OpenSing doesn't install it without them. |
| `sleeps` | Optional, from 0.2.8. `true` when your add-on keeps nothing only in memory, so OpenSing may stop its program while nobody uses it. See [Sleeping](#sleeping). |
| `needs` | Optional, the older way. Python packages installed with pip into OpenSing's own Python, where they can change what OpenSing itself uses. Use `libraries` instead. |
| `opensing` | Optional. The oldest OpenSing it works with, as three numbers such as `"0.2.6"`, for an add-on that uses parts added then. From 0.2.6 on, an older OpenSing won't install or load it, and says it needs a newer OpenSing, instead of failing on what it lacks; 0.2.5 and earlier don't read this field. |
| `category` | Optional. The section of the marketplace card it is offered in: `"core"` (Core), `"languages"` (Languages) or `"examples"` (Examples). Anything else, or none, is Other. A marketplace's `addons.json` carries it (see [Publishing](#publishing-a-marketplace)). |

### Sleeping

Each add-on's program takes about 11 MB of memory, more with big libraries. With `"sleeps": true`, OpenSing stops it
after a minute in which nothing of it was used. Its cards, buttons and other parts stay where they are, and the first
use starts the program again, in a fraction of a second. Older versions of OpenSing ignore the field.

Say it only if all of this is true:

- **Nothing is kept only in memory** between two calls: no counts in a variable, no list of who voted. Keep them in
  `opensing.settings` or `opensing.party`.
- **`setup` only adds parts, the same ones each time**, and may run many times in an evening. If it adds others, say
  because of a setting, they take the old ones' place, but the event or press that woke it is lost. `"ready"` is still
  sent once, when OpenSing starts.
- **It does nothing by itself**: no thread, timer or connection of its own. One that calls OpenSing by itself is left
  running, and the log says so.

Events wake it too, so an add-on that listens for something frequent, such as `queue_changed`, gains little.
Your effects, listeners and outputs run in the voice mix, not in this program, so they never sleep.

### Permissions

`permissions` says what your add-on uses. The host sees it, in words, before installing the add-on and on its card.
OpenSing refuses an add-on what it didn't list.

| Permission | What needs it |
|---|---|
| `internet` | Reaching any address but this computer, the home network included |
| `songs` | `opensing.server`, `opensing.auth`, `songs`, `update_song`, `keep`, `remove`, `lists`, `set_lists` |
| `party` | `move_queue`, `swap_queue`, `request_gate`, `join_address` |
| `microphones` | `effect`, `mix_effect`, `listener`, `output`, `driver` |
| `keychain` | `opensing.secrets` |

- **Everything else needs none:** cards, settings, looks, events, sources, stores, file types, steps and buttons.
- **What a refusal looks like:** `opensing.Problem`, saying which permission to add. In `setup` the add-on doesn't
  start; later, only that call fails. Either way the add-on's card says so.
- **An add-on without the field** (made before 0.2.8) keeps working and can use everything. The host reads "It
  doesn't say what it uses, so it can use everything". List `[]` when you use nothing.
- **An update that asks for more** than the installed version is asked about again.
- **A permission this OpenSing doesn't know** stops the add-on from installing or loading.
- **It isn't a lock.** The songs, party, microphones and keychain calls are OpenSing's own, and it refuses them itself.
  The internet is watched from inside your add-on's program: it catches Python code, not another program you start or
  compiled code that connects by itself. The part of an add-on that runs in the voice mix, and `try`, aren't watched
  for the internet. Files can't be held back at all, so say in the description when your add-on reads or writes them.

### Libraries of its own

An add-on can use a Python library OpenSing doesn't have. List it in `libraries`, with its exact version. OpenSing
installs it when the add-on is installed (never during a party), for this add-on alone, into its own folder, and
deletes it when the add-on is removed.

- **Only ready-made builds.** A library needs a build for Windows and for Macs with Apple silicon (a wheel on PyPI).
  Nothing is compiled on the host's computer: an add-on whose library has no build there isn't installed, and its
  card says why.
- **OpenSing's own copies are used when they fit.** If your library needs numpy and OpenSing's numpy fits, nothing
  more is installed. If it needs a version OpenSing doesn't have, your add-on gets its own copy, which only it sees.
- **Your add-on finds its libraries first** in its own program. Your voice effects, listeners and outputs run in the
  voice mix, where OpenSing's own libraries come first: keep those parts to what OpenSing has.
- **Check it works everywhere** from your computer, for both platforms: `python helper/libraries.py check <folder>`.
  OpenSing's own marketplace does the same each time it is built (`node addons/market.mjs`).
- **Offline:** `python helper/libraries.py bundle <folder>` puts a `wheels` folder in yours, with the builds for
  both platforms and their fingerprints. Copy the folder to the host's computer and add it with **Add new**, **From
  folder**: it installs from there, with no internet.
- **Trying it without the app:** `python helper/libraries.py install <folder>` first, then the `try` commands.

`addon.py` (every add-on but a pack has one) has one function, which OpenSing calls once when the helper starts:

```python
def setup(opensing):
    ...
```

Inside it you tell OpenSing what the add-on offers. You can keep more code in other files next to `addon.py` and
import them as usual.

## A pack: an add-on with no code

A pack is a folder with only `addon.json`. It carries data instead of code, so it can't run anything, and the host
installs it with no warning. Its presets and song lists appear exactly like the built-in ones, and its sound-card
layouts are used like a code add-on's.

```json
{
  "name": "banana-pack",
  "title": "Banana pack",
  "description": "Three banana presets, and a banana song list.",
  "version": "1.0.0",
  "api": 1,
  "pack": true,
  "presets": {
    "Ripe": {"rev": 35, "echo": 15, "bass": 60}
  },
  "lists": [
    {"name": "Bananas", "songs": [{"title": "Banana Pancakes", "artist": "Jack Johnson"}, {"title": "Yes! We Have No Bananas"}]}
  ]
}
```

| Field | What it is |
|---|---|
| `pack` | `true`. Without it, OpenSing looks for `addon.py`. |
| `presets` | Optional. Up to 20 ready-made mixes for the Sound tab, by name, as for [a preset](#a-preset). |
| `lists` | Optional. Up to 20 song lists, shown under Songs after the host's own. A song is named by its `title` and, if you want, its `artist`, so the list works with anyone's library: it holds the songs this computer has with that title and artist (letters and digits compared, case and punctuation ignored), and fills as more are added. The host can hide one from guests, nothing more; switching the pack off takes it away. Mind the size: all packs' lists travel to the party in one message of about 28,000 characters, which is roughly 500 songs with short names (fewer with long ones). Lists that don't fit are left out whole, from the last pack first, and that pack's card says so. |
| `sound_cards` | Optional. Up to 20 [sound card layouts](#a-sound-cards-layout), each with the same fields: `match` (required), `inputs`, `outputs`, `latency`, `blocksize`, `rate`, and nothing else. For example `{"match": "Scarlett 2i2", "inputs": [1, 2], "outputs": [1, 2], "latency": "low", "rate": 48000}`. A layout doesn't choose the card's driver type: the voice mix does. |

### A language

*New in 0.2.8: say `"opensing": "0.2.8"`.* Only English is built in. Any other language is a pack with a `language`:

```json
"language": {
  "code": "it",
  "name": "Italiano",
  "texts": {
    "guest.turn.add": {"text": "Aggiungi una canzone per cantare."}
  }
}
```

The keys are the ones in `public/i18n/en.json`, and [Translating OpenSing](translating.md) says how to write the texts.
Phones in that language use it by themselves, and any guest can choose it where they enter their name. A text that is
missing or broken is shown in English. At most 3,000 texts of 2,000 characters, 500,000 in all. It changes admin, the
guests' phones, the TV and the casting page.

A pack can only fill in those texts, as plain words. OpenSing's name, logo, colours and layout stay as they are.

`addons/banana-pack`, `addons/banana-desk` and `addons/banana-language` are packs, and so are the `addons/language-...` ones. `python helper/addons.py try <folder>` checks a pack too. An OpenSing older than 0.2.6
doesn't know packs: it doesn't list them in a marketplace, and won't load one from a folder.

## What an add-on can offer

These are parts to build with, not kinds of add-on. One add-on may offer any number of them, and the best ones do:
`addons/lrc-songs` is a file type, a place to find lyrics, a last step in making a song and two settings,
all around one idea. Its card says what it adds.

| Part | What it changes |
|---|---|
| [A source](#a-source-somewhere-songs-come-from) | Where songs come from |
| [A store](#a-store-somewhere-finished-songs-are-kept) | Where finished songs are kept |
| [A file type](#a-file-type-a-kind-of-file-in-the-music-folder) | What the music folder can hold |
| [A place to find lyrics](#a-place-to-find-lyrics) | How a song is made |
| [A last step](#a-last-step-when-a-song-is-made) | How a song is made |
| [A step of making a song](#a-step-of-making-a-song-separating-the-voices) | How a song is made: separating the voices |
| [A maker](#somewhere-else-to-make-songs) | Where songs are made |
| [A sound card's layout](#a-sound-cards-layout) | Which inputs are microphones |
| [A sound device of your own](#a-sound-device-of-your-own) | A device the sound library can't open |
| [A look for the TV](#a-look-for-the-tv) | Everything on the TV but the join code |
| [Another way in](#another-way-in-for-guests) | Where guests join, and what the TV writes for it |
| [Music between songs](#music-between-songs) | What the room hears in a break |
| [An effect on one song](#an-effect-on-one-song) | How one song in the queue sounds: its key, say |
| [A party rule for requests](#a-party-rule-for-requests) | Which guests' requests get in |
| [Moving songs in the queue](#moving-songs-in-the-queue) | The queue's order, straight away or with the host's OK |
| [More to fill in with a request](#more-to-fill-in-with-a-request), [more colours](#more-colours), [a button](#a-button-on-each-song-in-the-queue) and [a label](#a-label-on-a-song-in-the-queue) in the queue, [a card](#something-more-for-guests-to-do) | The guests' page, in its own places |
| [A voice effect](#a-voice-effect) and [a preset](#a-preset) | The microphones |
| [An effect on the whole mix](#an-effect-on-the-whole-mix) | All the voices together |
| [A listener](#a-listener) | What is heard while a song plays: a score at the end |
| [An output](#an-output) | Where else the party's sound plays: another room |
| [Events](#events) | Things that happen at the party |
| [A card](#a-card) | Its own settings |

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
opensing.store(find, fetch, browse=browse)
```

- `find(text)` returns songs the store has: `{"id", "title", "artist", "duration", "kind"}`, with `kind` one of
  `audio`, `cdg` or `video`. It is called as the host types (at least 2 characters), so keep it fast. Its results
  are added to what Add a song finds, after the music folder's, and OpenSing leaves out the songs this computer
  already has. A store works with or without a music folder chosen.
- `fetch(id, folder, progress)` writes a finished song's files into `folder` and returns
  `{"title", "artist", "duration", "lyrics", "stats", "files": [names]}`, or `None` if it doesn't have that song, and
  OpenSing makes it as usual. Call `progress("a few words")` to say what is happening. If the store has the song
  but can't hand it over, raise `opensing.Problem` with the reason, and the host sees it.
- `browse(page)`, optional, lists everything the store has, a page at a time, from page `0`: it returns
  `{"items": songs as find returns them, "more": True}` while there are more pages, or a plain list for the last.
  How many songs a page has is the store's choice; at most 50 of a page are shown, and a song without an id or a
  title is left out. A page too long to send (about 30,000 characters, long names in other scripts count more) loses
  songs from its end, and Next goes on to your next page. In Add a song, with nothing typed, each store that can be browsed has a Browse button, on
  admin, on the host's phone and on the guests' phones, wherever the store's search results show: its songs then
  show a page at a time, with Previous and Next, and are added as a search's are. If it fails, or raises
  `opensing.Problem`, a short line says so, in its words for a Problem. The hello example has one. Since 0.2.7.
  The host's music folder, once one is chosen, is browsed the same way, before the stores: 50 songs a page, by
  artist then title.

Several stores can be installed at once: all are searched, and the first that has a song supplies it. A store that
keeps original recordings can pass `original=` too: it is asked when the host presses Make again on a song whose
original isn't on this computer.

A song from a store comes to this computer when someone asks for it. A store that wants them all here, listed
under Songs and playable without the internet, calls `opensing.keep(id)` for each: the helper brings them in one
at a time, through `fetch`, when it isn't making a song.

A store shared by several computers can keep them the same. `opensing.songs()` says when each song here was
made, `opensing.keep(id, again=True)` replaces one with the store's newer copy, the `song_removed` event and
`opensing.remove(id)` pass a deletion on, and `opensing.lists()`, the `lists_changed` event and
`opensing.set_lists()` do the same for the host's lists.

[A finished song](#a-finished-song) says what those files are. The simplest store keeps the files OpenSing made,
unchanged, and gets them from [OpenSing on this computer](#opensing-on-this-computer). [A song folder](#a-song-folder)
is a way to keep them on disk that other stores can read too; the `banana-crate` add-on keeps its songs so.

OpenSing checks what `fetch` returns before the song is saved, as `try` does, and a fault fails the song (the
helper's log says why): a name in `files` that isn't in the table, or a file it didn't write; anything that isn't
plain JSON (no NaN); more than 16,000 characters as JSON, or `stats` over 4,000; a `stats` `"maker"` that isn't a
number; a `lyrics.json` over 2 MB. Only `title`, `artist`, `duration`, `lyrics`, `stats`, `files` and `made_at` are
kept; anything else is dropped.

### A file type: a kind of file in the music folder

```python
opensing.format([".xyz"], read=read, name="XYZ karaoke", about=about)
```

- `read(path, folder, progress)` writes a finished song into `folder` and returns the same as a store's `fetch`
  ([A finished song](#a-finished-song)). Raise `opensing.Problem` if the file can't be used.
- Or, for a file that needs making, `read` returns `{"audio": path, "words": [lines]}`: the path of an audio file
  (in `folder`, or anywhere it can be read) and the song's words as a list of lines, plain or timed the `.lrc` way
  (`"[00:12.40] Hello"`), at most 2,000 lines of 500 characters; an item with line breaks counts as that many lines.
  Either every line has a whole time (`[mm:ss]` or `[mm:ss.xx]`) or none has: `.lrc` tags such as `[ar:...]` don't
  count, and timed lines with no words, which mark where a line ends, are fine among the others. OpenSing then makes the song
  as it makes a new one, taking the singer out and timing the words, but uses these words instead of looking them
  up, as with [a place to find lyrics](#a-place-to-find-lyrics). The words are saved with the song, so Make again,
  and audio the host uploads for it, use them too. It is made on this computer even when a maker is chosen, and
  [last steps](#a-last-step-when-a-song-is-made) run as for any song made here. If the shape is wrong, the song
  fails with what is wrong, and `try ... read` says so. `opensing.audio_types` lists the kinds of audio file the
  music folder takes (`".mp3"`, ...), the preferred first, for finding the music beside a file. `addons/banana-words` does this. Since 0.2.6.
- `about(path)`, optional, returns `{"title", "artist", "duration"}` for the list in Add a song. Without it, or for
  any it leaves out, the file's name is used ("Artist - Title"). It returns `False` for a file that isn't a song
  (words with no music beside them, say): that file isn't listed, and is asked again when a file beside it is added,
  removed or renamed. A file it listed is only asked again when it changes itself. It may also return `"music"`, the
  path of the audio file the file goes with (the one `read` uses): the list then shows the two as one song, under
  the add-on's kind, with the music's title, artist and length where `about` gives none, as a `.cdg` beside its
  music does. A karaoke disc or video of that name stays listed too. Since 0.2.6.
- `name` is shown next to each such file in the list.

Files with those extensions in the host's music folder are then listed, and adding one calls `read` instead of making
the song. The first add-on to name an extension has it.

### A place to find lyrics

```python
opensing.lyrics(find)
def find(song):   # {"title", "artist", "duration", "file": the audio's path or None}
    return "[00:12.40] Hello from an add-on\n[00:16.00] the second line"   # or plain lines, or None to pass
```

When a song is made on this computer, each add-on's `find` is asked before OpenSing looks the words up itself. Return
the song's words as text, one line of the song per line. With times (`[mm:ss.xx]` before a line, as in an `.lrc`
file) OpenSing uses your line times as its guide and finds each word by listening; without, it times everything
itself. Your words are never swapped for ones it looks up.

### A last step when a song is made

```python
opensing.finish(function)
def function(folder, song):   # song: {"id", "title", "artist", "duration", "lyrics", "file": where it came from, or None}
    ...
```

Called when a song has been made on this computer and before it is saved, with its finished files in `folder`
(`backing.m4a`, `lead.m4a`, `lyrics.json`, and `bvox.m4a` if it has one). It may change those files in place: write
the new file beside the old one and swap it in, so a failure leaves the song whole. Not called for songs that a
store or a file type supplied finished.

### A step of making a song: separating the voices

```python
opensing.step("separate", split)
def split(wav, folder, progress):   # wav: the song's audio, 44.1 kHz stereo; progress(text) says what it is doing
    ...                             # writes folder / "voices.wav", and folder / "lead.wav" if it can
```

Making a song on this computer is a list of steps, each with a name: `audio`, `credits`, `separate`, `lyrics`,
`timing`, `duet`, `tracks` and `save`. OpenSing does each itself unless an add-on does it instead; `credits` and
`tracks` (below) and `separate` are the ones an add-on can do so far (the lyrics have their own part, above). The song's details say who
did each step.

`split` writes `voices.wav` (every voice: the same length and sample rate as `wav`, mono or stereo) and, if it can
tell the lead singer from the others, `lead.wav`. OpenSing works out the music and the backing vocals from those and
saves them all at one volume. Without `lead.wav`, every voice is the lead and the song has no backing vocals track.
If `split` fails, or writes no `voices.wav`, OpenSing separates the song itself and its details say that too. The
first add-on switched on that does a step has it. Try one with `python helper/addons.py try <folder> separate
<audio file>` (the first minute).

### A step of making a song: the credits

```python
opensing.step("credits", tidy)
def tidy(song):   # song: {"title", "artist", "singers", "duet", "source"}
    return {"title": "...", "artist": "...", "singers": ["...", "..."]}   # any of them, or None for no change
```

Before the voices are separated, `tidy` can fill in or correct the song's names and who sings it. `song["singers"]`
are the singers OpenSing reads in its credits (in lower case, without accents), `song["duet"]` is the host's choice
on Make again (`True` a duet, `False` one singer, `None` not chosen) and `song["source"]` is `"search"` for a song
from a source, with its details, or `"file"` for an uploaded file, a music-folder file or Make again.

What it returns is used from then on as if the song's source had said it: the lyrics are looked up with the new
names (a new artist without the video's channel), the song is saved with the names it gave, as it gave them, even
when a lyrics site names the song differently (names it didn't give are tidied as any song's are), and its singers
are counted as it gave them, each once: two make it a duet, three or more a group. A title is up to 150 characters and may not be
empty, an artist up to 100, and `singers` up to 10 names of up to 60. Make again keeps the names the song has (you or
an add-on may have changed them since), so then only the lookup and the singers change. The host's own choice of a
duet or one singer always wins: the step can change the names but not that.

If `tidy` fails or returns something else, OpenSing carries on with its own credits and the song's details say so.
Try one with `python helper/addons.py try <folder> credits title=.. artist=..` (also `singers=A,B` for what OpenSing
reads, and `duet=yes` or `duet=no` for the host's choice).

### A step of making a song: the tracks

```python
opensing.step("tracks", smooth)
def smooth(tracks, song, progress):   # tracks: {"backing": path, "lead": path, ...}; song: {"title", "artist", "duet", "duration"}
    ...                               # changes the WAV files where they are; may return a short note for the log
```

After the voices are separated and the words timed, and before the tracks are saved, `smooth` can change them: take
out noise, even them out, fade them. `tracks` has the ones this song keeps, each a WAV file: `backing` (the music),
`lead`, and if the song has them `bvox` (the backing vocals) and `lead1` and `lead2` (a duet's two singers, for the
lines they sing together). It changes the files where they are and keeps each one's length, sample rate and channels.
It works on copies, and OpenSing saves the song from them only if each is a plain file (not a link), still there, can
be read, is the same length (to within 10 ms), rate and channels, and has no NaN, infinity or sample louder than 4.0.
Otherwise, or if `smooth` fails, or the copies can't be saved, the song is saved from OpenSing's own tracks, which are
never changed, and its details say so. A text it returns goes in the helper's log; anything else is ignored.
The words were timed on the tracks as they were. Try one with `python helper/addons.py try <folder> tracks` (a
few seconds of tracks made for it), or `tracks <audio file>` (its first minute as every track).

### Somewhere else to make songs

```python
opensing.maker("my-server", label="My server", make=make, ready=ready)
def make(folder, progress, original, info, title, artist):
    ...
def ready():          # optional
    return True if opensing.secrets.get("key") else "Paste your key first"
```

OpenSing makes songs on this computer. A maker is another choice: a machine of your own, a service that rents
graphics cards. It appears under Making songs in Settings, and gets each new song while it is chosen.

- `ready()` says whether it can be used now: `True`, or a line saying why not. While it can't, the choice is greyed
  out with that line, and songs are made on this computer.
- When a song fails, admin offers "Try again on" each maker that is ready, as well as on this computer.
- `opensing.helper` is the folder of OpenSing's own helper, for a maker that runs OpenSing's own song making
  somewhere else: `make.py`, `firstrun.py` and `requirements.txt` are in it.

`make` is given the song's audio (`original`, a path), what is known about it (`info`, a dict or `None`; `title` and
`artist`, which may be empty), and `progress("a few words")`. It writes the finished song into `folder`
(`backing.m4a`, `lead.m4a`, `lyrics.json`, and `bvox.m4a` if it separates backing vocals: see
[A finished song](#a-finished-song)) and returns `{"title", "artist", "duration", "lyrics", "stats"}`. Raise
`opensing.Problem` if it can't. If the add-on is removed, songs are made on this computer again.

### A sound card's layout

```python
opensing.sound_card("UMC1820", inputs=[9, 10], outputs=[3, 4])
```

The voice mix takes a card's first four inputs as microphones and sends the voices to its first two outputs. That is
wrong for many cards: the microphones are on other inputs, or the speakers on other outputs. A layout says how a card
is wired, for anyone who has that card:

- `match`: text in the card's name as the Sound tab lists it, in any case.
- `inputs`: the input numbers that are microphones, counted from 1 as printed on the card, four at most.
- `outputs`: the output numbers the voices go to.
- `latency`, `blocksize`, `rate`, optional: what the card needs to open with a low delay, when the usual tries
  don't manage it. `latency` is `"low"`, `"high"` or seconds (up to 1), `blocksize` whole samples up to 8192 (0: the
  card's own choice), `rate` Hz from 8000 to 384000. A layout outside these stops the add-on loading, with the reason.

The Sound tab says when a layout is in use and which add-on it came from. One that names an input or output the card
doesn't have is left unused. A card that the system's sound library can't open at all needs more than a layout:
[a sound device of your own](#a-sound-device-of-your-own).

### A sound device of your own

```python
opensing.driver("Banana mic (pretend)", open, inputs=1, outputs=2)
```

For a device the system's sound library can't open, the add-on opens it itself. The Sound tab lists it by its name
with the sound cards (in place of a card with the same name), even when the sound library finds none, and when the
host chooses it, the voice mix calls `open(callback)` instead of the sound library. `inputs` and `outputs` say how
many the device has (1 to 64). A [layout](#a-sound-cards-layout) whose `match` is in its name only says which of
them are the microphones and where the voices go: its `latency`, `blocksize` and `rate` don't apply, as the driver
opens the device its own way.

- `open(callback)` opens the device and returns its stream: something with `samplerate` (Hz, 8000 to 384000),
  `start()` and `close()`, and, if it can say, `latency` (one number, seconds, up to 1; without it the Sound tab says the
  delay isn't known). Nothing should play before `start()`. The voice mix reads `samplerate` and `latency` once,
  when it opens, and calls nothing else of the stream.
- Once started, the driver calls `callback(heard, out, frames, time, status)` for each block, as the sound library
  would: `heard` is a numpy float32 array of `frames` rows and `inputs` columns, what the device heard; `out` is one
  of `outputs` columns that the voice mix fills with the voices, for the driver to play. `time` and `status` may be
  `None`.
- It runs in the voice mix, like an effect, and is watched like a sound card. Its `open`, `start` and `close` take
  turns on a thread of its own. One that raises, or takes more than five seconds, gets the message a card that won't
  start gets ("Banana mic (pretend) didn't start: ..."); the voice mix carries on, and closes it once it answers. Until
  then no device is opened, this one or any other: the Sound tab says it is still busy, to try again in a moment. After the voice mix gives up on it or closes it, `callback` mixes nothing and gives
  back silence. A block it can't mix (`heard` of the wrong shape, say), or no block for two seconds, and the Sound
  tab says "The sound card stopped", with why when there is a reason. A `close` that fails is reported there too.

`addons/banana-mic` is a pretend one: its microphone sings a tune made in code, and the voices go to the computer's
usual speakers through the sound library's output stream, so `callback` is called whenever the speakers want a block.
`try <folder>` shows that the driver is registered; only choosing it in the Sound tab opens it.

### A look for the TV

```python
opensing.tv_look(css=css, logo="Neon Bar")
```

A look is CSS that is added to the TV page after its own, so it can change anything: colours, type, sizes, where
things are, the lyrics, the logo. `logo`, if given, replaces the word "OpenSing".

OpenSing has no setting for this, on purpose: its own look is the only one it offers. A look exists because someone
built an add-on for it, and the TV wears it for as long as that add-on is on, wherever the TV page is shown: the TV
window, a Chromecast, and the preview in admin. If the add-on wants to offer a choice (two colour schemes, say), it
does that with fields on its own card and builds its CSS from them. With several add-ons that bring a look, the
first is worn, and the others' rows say so.

A look brings its own pictures and fonts: since 0.2.8 the TV loads none from other addresses for it, but for Google's fonts, which it uses itself.
The admin page and the guests' page can't be restyled: those keep OpenSing's own look. To use a picture from the add-on's folder, put `opensing.image("logo.png")` into the CSS:
`f'#logo {{ background: url("{opensing.image("logo.png")}") }}'`.

**The join code and the words being sung stay.** The QR code is drawn where a look's CSS can't reach. If, with the
look on, it is hidden, off the screen, faded, filtered, covered, or much smaller than it would otherwise be, the TV
goes back to its own look and the add-on's row in the Add-ons tab says why. The same goes for the words while a song
is sung: the lyrics, or a karaoke disc's or video's picture, must not be hidden, faded, filtered, covered or shrunk by
more than a third. It is tried again once the add-on changes. Since 0.2.6 for the words.

The page's parts:

| Part | What it is |
|---|---|
| `body` | The background |
| `#logo` | The logo, in the footer |
| `#lyrics` | The lines of the song. Each word is a `.w`; a backing-vocal word is `.w.bg`. A word fills with `--fill` as it is sung |
| `#stage` | The middle of the screen. `#now` and `#after` are who sings now and next between songs; `#label` and `#clock` sit above and below |
| `#count` | The countdown before a line ("Sing in 6") |
| `#guide` | The duet colours: 1, 2, Together |
| `footer`, `#singer`, `#song` | Who is singing, and what |
| `#bar` | The progress bar at the bottom |
| `#join` | The join box: `#joinAt` and `#joinCode` can be restyled; `#qr` must stay visible |
| `.box` | The boxed labels, with their offset shadow |
| `--gel`, `--gel2`, `--both`, `--deep`, `--pale` | The colours: singer 1, singer 2, both, the dark ground, the pale text. Set on `:root` |

`body:has(.singing)` is true while a song plays, when the join box moves to its corner; `.duet` is on during a duet.
A look reloads on the TV as soon as its add-on's file is saved.

### A page of your own

Since 0.2.8. When the parts OpenSing draws aren't enough (a game, a chart, an animation that follows the party), an
add-on can bring a page with its own code:

```python
def played(data, guest):                     # its page called opensing.send({"caught": 12})
    return {"best": 12, "place": 1}          # what that call gets back; opensing.Problem("...") refuses it

html = lambda name: (opensing.folder / name).read_text(encoding="utf-8")
opensing.page("guests", html("phone.html"), title="Banana catch", run=played, height=440)   # on the phones, under More
opensing.page("host", html("host.html"), title="Banana catch", run=new_round)               # for the host, on the Live tab
opensing.page("tv", html("tv.html"))         # over the whole TV, under the words and the join code; it only listens
opensing.page_send({"top": scores})          # to all of them, any time: any JSON, 4,000 characters at most
opensing.page_send({"votes": votes}, "host")  # to the host's alone
```

In the page, `opensing` is there from the start:

```html
<p id="now"></p> <button id="go">Cheer</button>
<script>
opensing.on('party', (p) => { now.textContent = p.now ? `${p.now.singer} is singing` : 'A break'; });   // at once, and on every change
opensing.on('data', (d) => { /* what page_send last sent, also to a page opened later */ });
go.onclick = () => opensing.send({ cheer: true }).then((said) => { go.textContent = said; }, (e) => { go.textContent = e.message; });
</script>
```

`p` is `{now, playing, next, waiting, me}`: the song being sung (`{title, artist, singer}`, or `null`), whether it
has started, the next five, how many are waiting, and on a phone `me.name`.

**It runs in a sealed frame.** A page can't read or change the page around it, OpenSing's keys, anything the browser
keeps, or another add-on's page, and it can't open windows or go to another site. It is told what `opensing.on` says
and nothing else. So:

- Everything it uses is in the page: styles and scripts in the HTML, pictures and sounds as `data:` addresses
  (`opensing.image("banana.png")` makes one). 300,000 characters at most.
- With `internet` in the add-on's [permissions](#permissions) it can reach `https:` and `wss:` addresses for data,
  pictures, sounds and fonts. Without it, nothing. A `<script src>` doesn't load either way: keep the code in the page,
  where the host's copy is the one that was checked. Calls between browsers (WebRTC) aren't covered by the browser's
  own rules, so OpenSing takes them out of the page, which is a weaker lock than the rest.
- **Any guest can read what `page_send` sends to `"guests"`, or to all.** Send the host's things to `"host"`.
- `alert`, `localStorage`, cookies and forms that go somewhere don't work in it. Keep things in the helper.
- A page can send twice a second, 4,000 characters at a time (either way, nested 20 deep at most). **Anyone can send anything from a phone**, so check what
  arrives in `run`: `addons/banana-catch` refuses a score higher than its game can give.
- What the pages were last told is forgotten when a new party begins: clear your own scores on `party_started`.
- Every add-on is loaded again when the host switches any of them on or off, so what `setup` keeps in a variable is
  gone. Keep scores in [`opensing.party`](#saved-values-secrets-and-problems), as `addons/banana-catch` does.

**OpenSing's look stays.** On the phones and in admin, OpenSing draws the title and the add-on's name above the frame,
and `height` (120 to 600) is the room it gets. The page can look as it likes inside. On the TV it is see-through where
it draws nothing, and stays under the words and the join code. While someone sings, the words are what people look at:
keep a TV page still until `playing` is false.

A page is loaded again only when it changes, so saving the add-on's other files doesn't end a guest's game.
`try <folder> page guests '{"caught": 12}' as=Ann` sends something as its page would.

### More to fill in with a request

```python
opensing.request_fields([{"name": "note", "label": "A note for the host", "placeholder": "Anything to say?"}])
opensing.on("song_requested", lambda request: ...)   # {"song", "title", "artist", "singer", "by", "notes": {"note": "..."}}
```

When a guest asks for a song, the sheet that asks who is singing also has these fields (`text` or `choice`, four at
most). What they fill in is kept with the request: the host sees it on that song in the queue, the guest who asked
sees it too, and `song_requested` carries it to the add-on.

Since 0.2.8 your add-on can fill them in first, with what it knows of the singer and the song:

```python
def usual(request, guest):    # request: {"song", "title", "artist", "singer"}; guest: {"name", "id"}, who holds the phone
    return {"key": opensing.settings.get("keys", {}).get(f"{request['singer']}|{request['song']}", "")}

opensing.request_fields([{"name": "key", "label": "Key", "kind": "choice", "options": ["-1", "0", "+1"]}], fill=usual)
```

It is asked when a guest opens the sheet, and again when they change who is singing. A `choice` is filled in with its
value. What the guest has typed is never replaced. It has about two seconds; a late or failing answer fills in nothing,
and the guest can send the request meanwhile. **Anyone can type anyone's name as the singer**, so fill in nothing
private. Try it with `python helper/addons.py try <folder> fill singer=Ann title=Hello`.

### A party rule for requests

```python
def decide(request, party):
    if any(x["song"] == request["song"] for x in party["queue"]):
        return "no", "That one is already in the queue. Pick another!"   # turned down: the guest reads the reason
    return "in"                                    # or "host": the host says yes or no

opensing.request_gate(decide)
```

A request gate sees each guest's request before it is queued and answers one question from what it is handed:
let it in (`"in"`), send it to the host (`"host"`), or turn it down (`("no", "the reason")`).

- `request` is `{"song", "title", "artist", "singer", "by", "notes"}`, as `song_requested`'s: names, not ids.
- `party` is `{"queue", "now", "history", "waiting", "deciding"}`: the songs waiting in order, the song being sung
  (or None), the last songs played or taken out, newest first, each with `"how"` (`"sung"`, `"skipped"`, `"removed"`)
  and `"at"` (as `time.time()`), the requests waiting for the host, and other requests the gates are deciding right
  now (so two asked for at once can't both slip past). Each song is `{"song", "title", "artist", "singer"}`.
- With several add-ons' gates, all are asked at once: any no wins (the first reason), then any host, else it gets in.
  The host's own setting only makes it stricter: with requests set to ask first when it was asked for, what a gate lets
  in still goes to them.
  Closed requests and the five songs a guest may have waiting are checked before any gate.
- The gates have about 3 seconds together. One that is slower, raises, or answers anything else sends the request to
  the host, never lost and never let in by mistake; the host sees why on it ("banana-bouncer didn't answer in time").
  So does a helper that stops or starts again meanwhile, and a request made while the helper is off. A gate still stuck
  on an earlier request isn't asked again until it returns.
- The guest hears once it is decided: in the queue, waiting for the host, or the reason, cut to 200 characters.
  `song_requested` comes for a request that got in or went to the host, not for one turned down; a name that is new to
  the party joins (`singer_joined`) only then too.
- Only guests' requests are asked about: what the host adds goes in. Under `try`:
  `python helper/addons.py try <folder> gate title=Respect singer=Ann queue=Hello,Respect:Bob sung=Other`.

`addons/banana-bouncer` turns away a song waiting or sung lately (its card sets how lately; 0 lets one come back once
sung), and sends the host a second song from a guest while
someone else has none. Since 0.2.7.

### More colours

```python
opensing.colours([{"name": "Hot pink", "c": "#ff4fa3", "deep": "#3a0a22", "pale": "#ffe6f2"}])
```

Singers choose a colour, and it follows them to the queue and the TV. An add-on can add to OpenSing's six: `c` is the
colour, `deep` a dark shade of it for backgrounds, `pale` a light one for text on that dark. A colour stays once a
party has it, even if the add-on goes, because singers may be wearing it.

### A button on each song in the queue

```python
opensing.queue_button("Vote", vote)
def vote(entry, guest):     # entry: {"qid", "song", "title", "artist", "singer"}; guest: {"name", "id"}
    return f"Voted for {entry['singer']}"
```

On the guests' phones, each song waiting in the queue gets the button. A press calls `run` in the helper, and what it
returns is shown to that guest. `qid` is that song's place in the queue: it stays the same while the song waits.
A guest's `id` is theirs for the whole party, which their name need not be: count "one each" by `id`. An entry's
`singer_id` is the singer's id, so a guest is the singer when the two are equal.

### Choices on the song being sung

```python
opensing.now_buttons(["1", "2", "3", "4", "5"], rate, title="Rate this singer")
def rate(entry, guest, choice):
    return f"You gave {entry['singer']} {choice}."
```

While someone sings, every guest's page shows these buttons with the singer's name: a rating, a cheer or a boo.
With `song_started` and `song_ended`, that is everything a "rate the performance" add-on needs.
`opensing.now_buttons_on(False)` hides them, for a host's off switch. A guest sees the buttons of three add-ons at most at
once, so hide yours when they have nothing to ask.

### Your words in other languages

*New in 0.2.8: say `"opensing": "0.2.8"`.* What you write in `addon.py` is shown as it is, to everyone. To have it said
in each reader's language, put your words in a folder called `i18n`, beside `addon.py`: `en.json`, and a file for each
language you have, named after its code (`it.json`, `pt-BR.json`).

```json
{
  "button": {"text": "Ripe!", "note": "The button on each waiting song. 20 characters at most"},
  "label.votes": {"text": "{n, plural, one {# vote} other {# votes}}"}
}
```

```python
opensing.queue_button(opensing.text("button"), vote)
opensing.label(entry["qid"], opensing.text("label.votes", n=3))   # "3 votes", "3 voti", "3票"
```

One party can have an Italian TV and an English phone, so your code never knows the language: it hands over the text and
each page says it. A text that is missing in a language is said in English, and so is all of it where the host hasn't
added that [language pack](#a-language).

- **Where it works:** wherever people read your words: titles, notes, labels, choices and buttons, the line a button
  answers with, `label`, `show`, `scene`, the card with its `status`, a party rule's reason, a maker's name, and
  `raise opensing.Problem(opensing.text("..."))`. Voice effects, listeners, outputs, colours, `burst` and `join_address`
  show the English, and a page of your own has its own words.
- **Whole sentences.** In your code a text is its English, so one put together (`text("a") + "!"`) stays English. Put the
  names and numbers in as values, five at most: text or numbers, with names of up to 20 letters (a to z), digits and
  `_` that aren't `code`, `en`, `most` or `lines`.
- **Choices:** give `{"value": "boo", "label": opensing.text("boo")}`, so what your function gets never changes.
- **The format** is OpenSing's own ([Translating OpenSing](translating.md)): a text, or `{"text", "note"}`, with ICU's
  plurals. Keys are letters, digits, `_` and dots, up to 60. At most 200 texts of 500 characters.
- `python helper/addons.py try <folder>` says how much of each language is there. A file that isn't right stops the
  add-on from loading, with the reason.

### Choices in another language

Anywhere an add-on offers choices (`now_buttons`, `song_effect`, a field of the kind `"choice"`), each is a text, or
since 0.2.8 `{"value": "boo", "label": "Buuu!"}`: people see the label, and your function gets the value. Give both when the
words may change or be translated, so your code never depends on them. For an Off and On switch on a `host_card`, leave
the two labels out (`{"name": "off", "switch": "off", ...}`).

### A label on a song in the queue

```python
opensing.label(entry["qid"], "3 votes")     # "" takes it off
```

A few words on a song in the queue, shown to the host in admin and to the guests. Together with the button, that is
a vote on who sings next: guests press, the add-on counts and labels, and the host moves a song up if they agree, or
the add-on [moves it itself](#moving-songs-in-the-queue).

### Moving songs in the queue

```python
opensing.move_queue(entry["qid"], 0)                # straight away: 0 is next up
opensing.swap_queue(qid_a, qid_b, ask=True)         # ask the host first: nothing moves until they accept
opensing.on("move_answered", lambda answer: ...)    # {"qid", "to" or "with", "accepted": True or False, "why"}
```

Two ways, and the add-on chooses which:

- **Straight away** (`ask=False`, the usual): the song moves at once. On that song in admin the host sees which
  add-on moved it ("Moved by Banana votes"), and the add-on's row in the Add-ons tab says what it moved last. The host can move it back,
  or switch the add-on off as any other.
- **Ask the host first** (`ask=True`): nothing changes yet. Admin shows the move with the requests waiting, which
  add-on asks, which song and from where to where (both songs for a swap), with Accept and Turn down; the host's
  phone can answer too. Accepted, the song moves as many places as asked from where it is then (songs ahead may have
  left), within the queue; one that would stay where it is doesn't move. Turned down, or left unanswered while a song
  in it leaves the queue (it is sung, removed, or a new party begins), nothing changes. An add-on has one open move per
  song: asking again for the same song replaces the last, without an answer for that one.

`to` is a place in the order guests see (the same as `queue_changed`), from 0 for next up. A moved song joins the
round it lands in, as when the host drags it; two swapped songs trade places and rounds. So turns stay fair. Both calls return at once and raise
`opensing.Problem` for a `qid` that isn't waiting (the song being sung isn't) or a place the queue hasn't got.
`move_answered` comes only to the add-on that asked, after the queue it changed: `"why"` is `"accepted"`
(`"to"` is where it went), `"already there"` (accepted, nothing to move), `"turned down"` or `"left the queue"`. From the helper, once it is ready; under `try` they print what they would ask:
`python helper/addons.py try <folder> move qid=2 to=0 ask` also sends the host's yes, and
`event move_answered qid=2 accepted=no` a no.

`addons/banana-votes` puts a Ripe! button on each waiting song: enough votes move it up one place, once the host
accepts or straight away, as its card says. Since 0.2.7.

### A button for the host on each song

```python
opensing.host_button("Star", run)
def run(entry):      # {"qid", "song", "title", "artist", "singer"}
    return f"Starred {entry['title']}"
```

In admin, each song in the queue gets the button, next to the host's own. What `run` returns is shown to the host.

### A button on each saved song

```python
opensing.song_button("Peel", peel)              # guests=True puts it on the guests' phones too
def peel(song, guest):     # song: {"id", "title", "artist"}; guest: {"name", "id"}, or None when the host pressed it
    opensing.update_song(song["id"], song["title"].replace(" (Official Video)", ""), song["artist"])
    return "Peeled."
```

In admin, each saved song gets the button: under Songs and in Played and removed. With `guests=True`,
the songs guests can pick on their phones get it too. What `run` returns is shown to whoever pressed it.

`opensing.update_song(id, title, artist)` changes a saved song's names. OpenSing cleans them as it does a made song's
(spaces, length), and the pages and the queue show them at once. It raises `opensing.Problem` for a song that isn't
saved or an empty title. From the helper, once it is ready; under `try` it prints what it would save.

### A card for the host, on the Live tab

```python
opensing.host_card("Quiz", note="Run a quiz between songs.",
                   fields=[{"name": "question", "label": "Question"}],
                   actions=[{"name": "ask", "label": "Ask everyone", "run": ask, "primary": True}])
def ask(values):
    opensing.show("guests", values["question"])
    return "Asked."
```

A card for the host to use during the party. It is on the Live tab, so it is also in admin on the host's phone,
which the add-on's card in the Add-ons tab is not: that one is for setting the add-on up, on the computer.

Each card is one line: its title, the first line of what `opensing.show("host", ...)` says, and its fields and
buttons. The note, and all the lines the add-on showed, open behind the (i) at the end of the line.

```python
opensing.host_card("Party link", note="Guests from outside your Wi-Fi come in through the cloud.",
                   actions=[{"name": "close", "label": "Wi-Fi only", "run": close, "switch": "off"},
                            {"name": "open", "label": "Open to anywhere", "run": open_up, "switch": "on"}])
```

Two actions marked `"switch": "off"` and `"switch": "on"` are one control, drawn by OpenSing like its own: labelled
just `Off` and `On`, the app's on/off switch; with words of their own (as above), a choice of the two, the side that
is on lit. When a
press of either works (its `run` doesn't raise `opensing.Problem`), that side shows as on. The add-on can also say
which side is on itself, at `"ready"` or whenever it changes by other means:

```python
opensing.show("switch", "off")
```

Until something says, the switch shows the side marked `"active": True`, else `"on"`. Older OpenSing shows the two
actions as two buttons, as before.

### Words for everybody

```python
opensing.show("guests", "Voting closes in 2 minutes")   # a line at the top of every guest's page
opensing.show("tv", "Votes\nNonna 3\nLuca 1")           # a box on the TV, six short lines at most
opensing.show("host", "12 votes so far")                # words on this add-on's host card: up to twenty lines
opensing.show("more", "Ann 14\nBob 9")                  # words on this add-on's guests' card, for every guest
opensing.show("card", "3 songs made")                   # a line on this add-on's row in the Add-ons tab
opensing.show("switch", "on")                           # which side of this add-on's host card switch is on
opensing.show("tv", "")                                 # takes it away
```

```python
opensing.burst("🔥", by="Ann")    # floats up the TV and fades in a few seconds, like a reaction in a video call
```

```python
opensing.burst("👏", where="across", phones=True)   # anywhere across the TV (or "left"), and on every phone too
opensing.show("tv", "Ann: 42 reactions", seconds=8)  # words that go away by themselves
```

### An animation of your own on the TV

```python
opensing.tv_css(css)                                     # in setup: styles for the TV, on top of any look
opensing.scene("fireworks", seconds=5, text="Bravo!")    # when the moment comes
```

A scene is an empty layer OpenSing puts over the TV for a few seconds: `<div class="scene scene-fireworks">` with
the text in a `<b>` and forty empty `<i>` elements. Your styles turn those into sparks, confetti or a curtain and
move them with CSS animations. Nothing of the add-on's runs on the TV but CSS, and the join code stays on top: a
scene that covers it takes the add-on's styles off. With `solid=True` the scene is a screen of its own for those
seconds, covering what the page was showing: the way to say something when a song ends, before the page says who
is next. While a song is sung, its words stay on top of any scene. `addons/fireworks` shows the whole thing.

`burst` is for what happens in the moment: a reaction, a cheer. OpenSing draws and moves it, behind the lyrics,
and drops the extra ones when too many come at once, so the screen stays readable.

Other add-ons may be showing things too. OpenSing lays out every shared place, gives each add-on a part of its own
and cuts what doesn't fit (on the TV: six lines for one add-on, three each when several share the box), so nothing
ever sits on top of anything else. Put what matters first.

`show` is how an add-on tells everyone something that stays: a score, a tally, the question of a quiz. OpenSing draws it, and it stays
until the add-on changes it or is switched off. Call it from anywhere in the helper: an event, a press, a maker at
work, a thread of your own. On the TV the box sits clear of the join code; while a song is sung it is one short line
under the lyrics, each add-on's part cut to fit, so keep the first words the ones that matter. A
[look](#a-look-for-the-tv) can restyle it as `#extra`, but not over the words.

### Music between songs

```python
opensing.on("break_started", lambda b: opensing.break_music("lounge.mp3", loop=True))   # a file in the add-on's folder
opensing.break_music("C:/Music/song.flac")    # or a whole path: the host's own music, a file the add-on made
opensing.break_music(None)                    # stops this add-on's music
```

A break is the time between songs: from a song ending, or being skipped, until the next one starts
([events](#events): `break_started`, `break_ended`). `break_music` plays an audio file wherever the sound plays (the
computer or the TV) during that break: mp3, m4a, ogg, wav or flac, up to 50 MB. With `loop=True` it plays again and
again until the break ends; without, once.

- The host's volume applies to it. It fades out when the next song starts, when the break ends, or when the host
  presses **Stop the music** on the Live tab, which also says which add-on's music is playing.
- One add-on's music at a time: the latest call wins. `None` stops only this add-on's own.
- Outside a break it raises `opensing.Problem("Not between songs.")`, as it does for a file it can't play.
- The helper sends the file to OpenSing on this computer. The same file again (a loop every break) isn't sent again.
  The music belongs to the break it was asked for in: one that arrives after that break ended (a slow upload) isn't played.
- From the helper, once it is ready. Under `try`, after `event break_started`, it prints what it would play.

`addons/banana-lounge` plays a random track from a folder each break, or a little loop it makes itself. Since 0.2.7.

### An effect on one song

```python
opensing.song_effect("Key", render, ["-2", "-1", "+1", "+2"])
def render(tracks, choice, song, progress):   # tracks: {"backing": path, "lead": path, ...}; song: {"id", "title", "artist"}
    ...                                       # changes every WAV file where it is, at the same length
```

The host gets a list on each song in the queue, in admin: **Key: Off**, then your choices (one to six short labels,
eight characters each; the label is cut to 20). Once they choose one, OpenSing gets that song ready while it waits:
the helper fetches its tracks, gives `render` a WAV copy of each one the song has (`backing`, `lead`, and if it has
them `bvox`, `lead1`, `lead2`), encodes what comes back as a song's tracks are, and keeps it beside the song. The song
row says **Key +2: getting ready**, then **ready**, or **failed** with why. When the song comes up, the sound plays
from your tracks; the words, the video and the pictures stay the song's own.

- Change the files where they are, and keep each one's length (to within 10 ms), sample rate and channels, so the
  words stay in time: no tempo change. The copies are checked as [the tracks step's](#a-step-of-making-a-song-the-tracks)
  are; if one fails the checks, or `render` raises (`opensing.Problem` with your own words, or anything else), the
  song plays as it is.
- One song at a time, on a thread of its own, so it never holds up songs being made. A song still being made waits.
- Not ready when the song comes up: it plays as it is, and admin says so. The song up now can't be switched.
- The host's latest choice wins, and Off takes it away. One effect per song, one per add-on, and the first three
  add-ons' are offered.
- A render is kept and used again for the same song and choice, until the song is made again or deleted, or your
  add-on's version changes.

Try one with `python helper/addons.py try <folder> song-effect [choice]` (a few seconds of tracks made for it), or
`song-effect <choice> <audio file>` (its first minute as every track). It says how the lead's strongest frequency
moved, to check a key change by. `addons/banana-key` moves a song by up to three semitones. Since 0.2.7.

### Something more for guests to do

```python
opensing.guest_card("Cheer", note="Cheer for whoever is singing.",
                    fields=[{"name": "for", "label": "Who for"}],
                    actions=[{"name": "cheer", "label": "Cheer", "run": cheer, "primary": True}])

def cheer(values, guest):     # values: the fields; guest: {"name": the name they joined with}
    return f"{guest['name']} cheers for {values['for']}!"
```

When what you want doesn't belong in one of the page's own [places](#places-on-the-pages), the guests' page gets a
**More** tab with the card on it: a request to the bar, a quiz, a sign-up. A
field is `text` or `choice`. When a guest presses a button, `run` is called in the helper, and what it returns is
shown to that guest alone. Raise `opensing.Problem` to refuse.

The guests' page and the admin page keep OpenSing's own look: an add-on describes what it wants there and OpenSing
draws it. That is the hook for adding features to those two pages. On the guests' page it is this card; on the admin
page it is [the add-on's own card](#a-card), with its fields, buttons and status. Neither page can be restyled. An add-on's own
code runs there only in [a page of its own](#a-page-of-your-own), sealed in a frame.

Guests are whoever has the party's code: treat what they type as you would anything from a stranger, and keep `run`
quick, because many can press at once.

#### A card behind a PIN

Since 0.2.8 a card can stay closed until a guest types its PIN, for something only some of them should use:

```python
opensing.guest_card("Banana bar", note="For whoever is behind the bar.", fields=[...], actions=[...],
                    pin=lambda: opensing.settings.get("pin"))
```

`pin` is 4 to 12 digits, or a function that returns them, so the host can choose it on your add-on's card. `""` is no
PIN: the card is open to everyone. If the function fails or returns anything else, `None` included, the card stays
closed. Until the PIN is typed, a phone is only sent the title and the note: not the fields, the buttons or what
`show("more", ...)` says, and no press reaches your add-on. It then stays open on that guest's phone until a new party
or another PIN; after changing it from the helper, call `opensing.refresh()` so the card closes at once. After five wrong ones a phone waits up to ten minutes. The note is for everyone, so keep secrets out of
it, and `opensing.show("guests", ...)` still goes to every guest. `addons/banana-bar` uses both. Try it with
`python helper/addons.py try <folder> pin 2468`.

### A page for one guest to open

A press on a guest card's button, or on a `queue_button`, can answer with a page for that guest to open, such as where to
pay (from 0.2.8, with the `internet` permission):

```python
def skip(entry, guest):
    payment = create_payment(entry["title"])          # yours to write: ask the payment service for one
    return {"text": "Next up for 1.00 EUR.", "link": payment["url"]}
```

Only that guest gets it. Their phone shows your line and a button that says which site it opens, in a tab of its own, so
the party stays where it was. The link must be a whole `https` address. The page can't tell OpenSing anything: ask the
service itself how it went, every few seconds, and act once. Never ask for card details in a field of OpenSing's.
`addons/banana-skip` does all of this with Stripe's test keys.

### Another way in for guests

```python
def setup(opensing):
    def open_up():
        address = start_my_tunnel(opensing.door)      # yours to write: a tunnel, a relay, a server of your own
        opensing.join_address(address, shown="party.example.com")
    opensing.on("ready", open_up)
```

Guests join over the host's Wi-Fi, at this computer's own address. An add-on can bring them in another way, from
anywhere it likes, and say where:

- `opensing.door` is an address on this computer (`http://127.0.0.1:` and a port) that OpenSing opens for this. The
  add-on sends its guests there, by whatever means it has.
- `opensing.join_address(url, shown=None)` tells OpenSing where guests now join. `url` is the whole address: the QR
  code on the TV opens it. `shown` is what the TV and admin write for it, if you want something shorter or friendlier
  than the address itself. `""` gives the Wi-Fi address back.

What OpenSing does on its side: everyone who comes through the door is a guest from outside. They need the party's
code like any guest. Nobody can be admin through it, not with the host's key and not with the password for admin on
another device, and the host's pages aren't served there. Wrong guesses at the code are limited for each visitor;
send the header `X-OpenSing-Guest` with each guest's address so they are told apart, and drop one a guest sent. Everything else is the add-on's: how guests
get to the door, who can, and how that connection is kept safe. Say so plainly on its card, because whoever installs
it is opening their party beyond their Wi-Fi and is trusting you with that.

### A voice effect

```python
opensing.effect("chorus", label="Chorus", create=create, tip="Thickens the voice, like two people singing.")

def create(rate):                      # once for each microphone, when the microphones are turned on
    def process(samples, amount):      # samples: a numpy float32 array, one small block; amount: above 0, up to 1
        return samples * (1 - amount / 2)
    return process
```

The effect gets a slider on every microphone, under Effects in the Sound tab, after the built-in ones. Keep what the
effect must remember between blocks (a delay line, a phase) in `create`, so each microphone has its own.

`process` runs hundreds of times a second while someone sings, in the voice mix, which is a separate program from the
helper. So:

- Be quick. Use numpy on the whole block; don't loop over samples in Python, read files, or call `opensing.settings`
  inside `process` (read settings once, in `create`).
- If it raises, returns a different number of samples, or takes more than half the time a block lasts ten times in a
  row, it is switched off for every microphone, and its slider says why. It comes back when its add-on's files
  change or OpenSing starts again.
- When the add-on's settings change, `create` is called again for each microphone, so a setting read there takes
  effect at once, without the microphones going off.
- While an effect is turned up and its microphone hears something, the Sound tab shows "working" beside it, or
  "no change heard" if what it returns is the same as what it was given.
- It shares nothing with the add-on's code in the helper except `settings` and `secrets`.

An effect can follow the song (since 0.2.7): with `song=True`, `process` is called as `process(samples, amount, now)`.

```python
opensing.effect("tune", label="Tune", create=create, song=True)

def create(rate):
    def process(samples, amount, now):   # now: None while no song plays
        if now:
            sound = now["guide"](now["pos"], now["pos"] + 0.04, now["part"])   # the guide voice, at now["guide_rate"]
        return samples
    return process
```

`now` is `None` while no song plays (or it is paused), else:

- `pos`: the song's time at the block's first sample, as the room hears it: the TV's clock, with the TV sound delay
  from the Sound tab allowed for. Expect it to be tens of milliseconds out on Wi-Fi.
- `lines`: the song's lines as in `lyrics.json` (`t`, `e`, `words`, and `who` in a duet). Don't change them.
- `guide(start, end, part=None)` and `guide_rate` (44100): the guide voice between two song times, as for
  [a listener](#a-listener). It is in memory, so it only slices an array and is quick enough to call in `process`.
- `part`: this microphone's singer in a duet (0 for microphone 1, 1 for microphone 2), else `None`.

Effects made the old way are called as before. It is watched the same way: too slow, the wrong length, or an error,
and it is off. OpenSing gives the song, nothing more: an effect that tunes the voice brings its own pitch code, in its
own folder, with what OpenSing already has (numpy, scipy). `try <folder> effect` gives it a made-up song whose guide
sings a semitone above the made-up voice. `addons/banana-tune` pulls each note toward the guide's (or the nearest
semitone), and adds about 10 ms of delay doing it.

### A listener

```python
opensing.listener("score", create, label="Score", tip="A score for each singer at the end of the song.")

def create(rate, song):            # when a song starts with the microphones on, on the listener's own thread
    heard = []
    def hear(mics, pos):           # mics: (frames, microphones) float32, before effects; pos: song time, None while paused
        heard.append(float(abs(mics).max()))
    def done():                    # the song ended or was stopped
        return f"Loudest: {max(heard, default=0):.2f}"
    return {"hear": hear, "done": done}
```

A listener hears the microphones while a song plays, without changing the sound: a pitch score, a count of who sang.
The host switches it on in the Sound tab, under Listeners (off until they do, three at most at once).

- `song` is `{"id", "title", "artist", "singers", "lines", "guide", "guide_rate"}`. `singers` are the names singing it,
  as the queue has them ("Ann & Ben" is two). `lines` are as in `lyrics.json` (`t`, `e`, `words`, and `who` in a duet:
  0, 1, or 2 for both). `guide(start, end, part=None)` returns the guide voice between two song times as mono
  float32 at `guide_rate` (44100), silence outside the song; `part=0` or `1` gives that singer's own part in a duet
  that has one, else the lead. With a song effect playing (a key change), the guide is the effect's, as the room
  hears it.
- `hear(mics, pos)` gets every block, as a copy: one column per microphone, before effects. `pos` is the song's time
  at its first frame as the room hears it (the TV's clock, with the TV sound delay allowed for). Allow for tens of
  milliseconds of error.
- `done()` is called when the song ends or is stopped. What it returns is shown on the TV for 30 seconds and on your
  [host card](#a-card-for-the-host-on-the-live-tab), if you have one. Name singers only when the microphones that sang
  are 1 to the number of singers (microphone 1 is the first); otherwise say "Mic 1: 82, Mic 2: 74".
- It runs in the voice mix, on a thread of its own, never in the sound card's callback: each block is put on its
  queue, which drops the oldest when full. If it raises, or falls ten blocks behind (from the moment it is made, so a slow
  `create` counts), it is switched off for the rest of the song and the Sound tab says why. A song interrupted by OpenSing starting again may get no `done()`.

`try <folder> listener` feeds it a made-up singer who sings with the guide; `listener [singers=Ann,Ben] <recording>
[<guide>]` feeds it a recording, a microphone per channel (four at most), with the guide from another file or the same
one, the whole recording as one line. `addons/banana-pitch` scores each singer's notes against the guide. Since 0.2.7.

`opensing.listener(..., mix=True)` also hears the party's sound: `hear(mics, pos, mix)`, `mix` a (frames, 2) float32
copy of the song as the TV plays it with the voices after every effect, as [an output](#an-output) gets it at full
volumes. Listeners without it are called as before.

### An output

```python
opensing.output("room", open, label="Another room", tip="The song and the singers on other speakers.")

def open(rate, channels):          # switched on, with the microphones on; on the output's own thread
    ring = []                      # a device of your own reads from here
    def play(block):               # (frames, 2) float32: the party's sound
        ring.append(block)         # hand it on quickly: never wait for a device here
    def close():                   # switched off, the microphones off, or the add-on loaded again
        ring.clear()
    return {"play": play, "close": close}
```

An output sends the party's sound somewhere else: speakers in another room, a recorder. The host switches it on in the
Sound tab, under Outputs (off until they do, two at most at once), and gives each its own volume for the song and for
the voices, and its timing.

- `play(block)` gets every block, as a copy: the song's tracks where the TV's clock says, at the TV's sliders (lead,
  backing vocals, a duet's singers line by line, as the TV does) but not its master volume, plus the voices after every
  effect, each part at the output's volume. Between songs, the voices alone (music between songs plays on the TV page,
  not here). When the host ends a song early it fades out over 4 seconds, as on the TV.
- Timing is how far ahead of the TV the output plays the song (-500 to +500 ms, +150 to start with), because an output is
  always a little behind: its queue, its thread, its own device's delay, more over Bluetooth. The voices can't be early,
  so they come as they are.
- `rate` is the voice mix's, the sound card's rate. A device of your own has a clock of its own, and the two drift apart
  (a few samples a minute): keep your device's buffer near a fill you choose by dropping or repeating a sample now and
  then, as `addons/banana-room` does.
- It runs in the voice mix, on a thread of its own, never in the sound card's callback: each block is put on its queue,
  which drops the oldest when full. If `open`, `play` or `close` raises, or it falls ten blocks behind (a slow `open`
  counts), it is switched off and the Sound tab says why, until the host switches it off and on again or your add-on is
  loaded again. One still stuck in `close` isn't opened again until it returns. The voices carry on either way.
- The song comes to the voice mix decoded at the card's rate. If the card opens at another rate, the song is silent on
  outputs for a few seconds while the helper decodes it again.

`try <folder> output [recording]` hands `play` a recording (or a made-up chord) block by block, as fast as it takes them,
then calls `close`: it opens what your `open` opens. `addons/banana-room` plays on another of this computer's speakers,
chosen on its card, and its own check (`python addons/banana-room/addon.py`) uses a pretend device. Since 0.2.7.

### An effect on the whole mix

```python
opensing.mix_effect("limiter", label="Limiter", create=create, tip="Keeps the whole room under a ceiling.")
```

Written like [a voice effect](#a-voice-effect), with the same `create` and `process`, but it runs once, on all the
voices together: after each microphone's own effects and the shared reverb and echo, just before the voices reach
the speakers. A limiter, a reverb for everyone. `create` is called once, not for each microphone.

In the Sound tab, under the microphones, a Whole mix list appears when an add-on brings one: the host picks one (or
Off) and sets its amount with a slider. It is watched the same way as a voice effect: one that raises, returns the wrong
number of samples, or is too slow is switched off, its name in the list says so, and the voices carry on without it.
`try <folder> effect` tries it like a voice effect. The song itself doesn't go through it: the song plays on the
page, not through the voice mix. `song=True` works here too, with `part` always `None`.

### A preset

```python
opensing.preset("Wobbly", {"rev": 20, "tremolo": 60})
```

A ready-made mix in the Sound tab's preset list: amounts from 0 to 100 for the built-in effects (`rev`, `echo`,
`retro`, and `bass` and `treble`, which are flat at 50) and for add-ons' effects by name. One it doesn't name is flat.

### Events

```python
opensing.on("ready", lambda: ...)            # the helper has started; opensing.server and opensing.auth are set; once for each time it is loaded,
                                             # and before any other event (one sent earlier waits until then)
opensing.on("party_started", lambda: ...)        # the host began a new party: clear scores and votes
opensing.on("song_started", lambda entry: ...)   # a song has begun: {"qid", "song", "title", "artist", "singer", "singer_id"}
opensing.on("song_ended", lambda entry: ...)     # it is over; entry also has "how": "sung" or "skipped"
opensing.on("break_started", lambda b: ...)  # a break between songs: a song ended or was skipped (since 0.2.7)
# b is {"id": this break's, "next": the song up next, as song_started's entry, or None; "seconds": left before it starts
# by itself, or None when the host starts it}. Once per break: more time, or skipping the song up next, is the same break
opensing.on("break_changed", lambda b: ...)  # another song is up next in it: the host skipped one. b as above (since 0.2.8)
opensing.on("break_ended", lambda b: ...)    # it is over: {"next": the song starting, or None when a new party began}
opensing.on("singer_joined", lambda singer: ...) # someone new: {"singer", "singer_id"}; not a phone coming back
opensing.on("queue_changed", lambda queue: ...)  # added, removed, moved, or gone up to sing: the songs waiting, in order
# queue is [{"qid", "song", "title", "artist", "singer"}], without anyone's id
opensing.on("song_requested", lambda request: ...)   # a guest asked for one (see the request, below), once any gate let it in or sent it to the host
opensing.on("song_made", lambda song: ...)   # a song was just made, or supplied by a store
opensing.on("move_answered", lambda answer: ...)  # a move it asked the host for is over (see moving songs, above)
# song is {"id", "title", "artist", "duration", "lyrics"}; its files can be read from opensing.server now
```

Handlers run in the helper's own threads, so start a thread of your own for anything slow.

A name the host added who later joins from their own phone is a second `singer_joined`, as the party keeps them as
two. A singer who joins while the helper is off isn't told again later. A helper that starts during a song hears
`song_started`, and during a break `break_started` with the same id, unless music is playing or the host stopped
the music in that break. The party's events reach add-ons one at a time, in the order they happened.

### A card

Each add-on has a row in the Add-ons tab that opens to show its card: what it is, its settings and its buttons.

```python
opensing.card(
    note="What this add-on is, in a sentence or two.",
    fields=[{"name": "address", "label": "Address", "placeholder": "example.com"},
            {"name": "password", "label": "Password", "kind": "secret"},
            {"name": "quality", "label": "Quality", "kind": "choice", "options": ["small", {"value": "big", "label": "Big files"}]},
            {"name": "backup", "label": "Back up new songs", "kind": "switch"},
            {"name": "keep", "label": "Days to keep", "kind": "slider", "min": 1, "max": 30, "step": 1},
            {"name": "folder", "label": "Folder", "kind": "folder"},
            {"name": "skip", "label": "Names to skip", "kind": "list", "placeholder": "A name"}],
    actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
    status=status,
)
```

OpenSing draws the card; none of your code runs in the page, and everything you return is shown as plain text.

A field's `kind` is `text` (the usual), `secret`, `choice`, `switch`, `slider`, `folder` or `list`. An action gets
text for the first three, `True` or `False` for a switch, a number for a slider, a path for a folder and a list of
text for a list.

A folder and a list are checked before any of the card's buttons runs your action. If one is wrong, the host is told
under the card which field and why, your action isn't run, and what they typed stays on the card.

- A **folder** is a path. In the app the host picks it with **Choose…**, the way they pick the music folder, or types
  it. Your action gets `""` (none) or a folder that is there. A folder can go later (an unplugged drive), so check it
  again when you use it. Keep `status()` quick: count or look through a folder in the action, and save what you
  found. Since 0.2.6.
- A **list** is text items the host adds (with **Add** or Enter) and removes; the same item can be there twice. Your
  action gets a list of text, blank items left out: at most 100 items of up to 100 characters each, and no more than
  6,000 characters for the whole list as OpenSing sends it (a letter outside English can take 6 of those). In
  `status()`, `values` gives the list to show. A longer one there isn't sent: the card says the list is too long to
  show, and its buttons leave that field out of `values`, so keep what you have when it's missing. Since 0.2.6.

- An action's `run(values)` gets the fields as a dict and returns a line to show. It runs in a process of its own, so
  it may take minutes (waiting for someone to sign in, say), and it shares nothing with the helper except
  `settings` and `secrets`. When it succeeds, that add-on alone is loaded afresh (after the song being made, if it makes or finds songs), so `ready`
  happens again.
- `opensing.refresh()` has `status()` asked again now, for when something changed by itself. Called from a button's
  `run`, the button's answer is sent first.
- `status()` runs when the helper connects to the party: as OpenSing starts and after an action that succeeded.
  Keep it quick. For something that changes by itself, `opensing.show("card", "...")` puts a line under it that
  you can change at any time.
- An action that takes minutes can say how far it has got: write it as `run(values, progress)` and call
  `progress("Getting the models ready", done=3, total=10)`. It shows under the card as it goes.
- `status()` returns a dict, every key optional:

| Key | What it does |
|---|---|
| `text` | The line under the note. |
| `values` | `{field: text}` to fill the fields with. |
| `hide` | Names of actions, or of fields, to leave out for now. (Fields since 0.2.7; an older app hides only actions.) |
| `labels` | `{action: label}` to rename a button for now. |
| `attention` | `{"text": ..., "action": name}`: shown in a box when OpenSing opens, with that action's button. For "you need to sign in again". |

A field or an action with `"advanced": True` waits under an **Advanced** heading, closed until the host opens it,
and `opensing.card(..., guide="https://...")` adds a link to your instructions. `steps=[...]` is how to set it up, a
line each, shown as a numbered list under **How to set it up**, also closed until opened. Use them to keep the card
to a short note and one main button: `addons/party-link` does.

### Saved values, secrets, and problems

```python
opensing.settings.get("key", default)      opensing.settings.set("key", value)     # a JSON file of the add-on's own
opensing.party.get("key", default)         opensing.party.set("key", value)        # the same, until a new party begins (0.2.8)
opensing.secrets.get("key")                opensing.secrets.set("key", "value")    # the computer's keychain
opensing.secrets.delete("key")
raise opensing.Problem("Words for the host.")     # shown as it is; anything else is logged and shown as a failure
opensing.log("for the helper's log")       # and, while you build it, its card (under Advanced)
```

Put passwords, tokens and passes in `secrets`, never in `settings`. Each can have up to 10,000 characters. When the keychain won't let OpenSing read one
(the host chose Deny on a Mac), `get` returns `""`, as for one not saved, and doesn't ask again until OpenSing starts
again or the add-on saves it again. Your card says so for you.

### The helper's own code

`addon.py` runs inside the helper, so it can import the helper's modules (`make`, `library`). They are not part of the
add-on API and change between versions. If you need something from them, say so in an issue, and it can become a
proper part of `opensing`.

## Places on the pages

An add-on isn't given a corner of a page to itself. Each page has places where an add-on can put something, and an
add-on uses whichever it needs. OpenSing draws what goes there, in its own look on the guests' page and in admin.

| Page | Place | What an add-on puts there | |
|---|---|---|---|
| Guests' phones | The song being sung | [Choices](#choices-on-the-song-being-sung): a rating, a cheer | Built |
| | The request, when someone asks for a song | [More to fill in](#more-to-fill-in-with-a-request): a note, a dedication | Built |
| | The colours to choose from | [More colours](#more-colours) | Built |
| | Each song in the queue | [A button](#a-button-on-each-song-in-the-queue): a vote, a cheer | Built |
| | Each song in the queue | [A label](#a-label-on-a-song-in-the-queue): "3 votes" | Built |
| | The queue's order | [A song moved](#moving-songs-in-the-queue) by the add-on, or with the host's OK | Built |
| | Each saved song | [A button](#a-button-on-each-saved-song), if the add-on lets guests have it | Built |
| | A tab of its own, More | [A page of its own](#a-page-of-your-own), in a frame: a game | Built |
| | A tab of its own, More | [A card](#something-more-for-guests-to-do): anything else to do, and [words it keeps there](#words-for-everybody) | Built |
| | The top of the page | [A line for everybody](#words-for-everybody) | Built |
| | The song lists | A list of songs | Later |
| Admin | Each song in the queue | What was filled in with the request, and add-ons' labels | Built |
| | Each request waiting for the host | Why [a party rule](#a-party-rule-for-requests) sent it there | Built |
| | With the requests waiting | [A move it asks for](#moving-songs-in-the-queue), to accept or turn down | Built |
| | Each song in the queue | Which add-on [moved it](#moving-songs-in-the-queue) | Built |
| | The Add-ons tab | [The add-on's own card](#a-card) | Built |
| | Settings, Making songs | [A maker](#somewhere-else-to-make-songs) as one more choice | Built |
| | The Sound tab, each microphone | [An effect](#a-voice-effect)'s slider, [a preset](#a-preset) | Built |
| | The Sound tab, the whole mix | [An effect on the whole mix](#an-effect-on-the-whole-mix), picked from a list | Built |
| | Each song in the queue | [A button for the host](#a-button-for-the-host-on-each-song) | Built |
| | Each song in the queue | [An effect on one song](#an-effect-on-one-song), picked from a list: its key | Built |
| | The Live tab, and admin on a phone | [A card for the host](#a-card-for-the-host-on-the-live-tab) to use during the party | Built |
| | Each saved song: Songs, and Played and removed | [A button](#a-button-on-each-saved-song) | Built |
| | The Live tab, and admin on a phone | [A page of its own](#a-page-of-your-own), in a frame: a chart, scores | Built |
| The TV | The whole page but the join code | [A look](#a-look-for-the-tv) | Built |
| | The join address and its QR code | [Another way in](#another-way-in-for-guests), written as the add-on likes | Built |
| | Colours of the singers | [More colours](#more-colours) | Built |
| | On top of the page | [A box of words](#words-for-everybody): scores, a tally | Built |
| | Its speakers, between songs | [Music between songs](#music-between-songs) | Built |
| | The whole screen, under the words and the join code | [A page of its own](#a-page-of-your-own): pictures, or anything that moves | Built |

If the place you need isn't here, that is worth an issue: places are added as real add-ons need them.

## A finished song

A song is a folder of files with fixed names. A store's `fetch` writes them, and lists the ones it wrote in `files`.

| File | What it is | |
|---|---|---|
| `backing.m4a` | The music without the lead singer. AAC audio in an MP4 file. | Always |
| `lead.m4a` | The lead singer alone, the same length. The host can turn it up or down. With no singer to offer, write a silent track of the song's length. | Always |
| `lyrics.json` | The words and when each is sung (below). | Always |
| `bvox.m4a` | Backing vocals alone. | If the song has them |
| `lead1.m4a`, `lead2.m4a` | The two singers separated for lines they sing together (optional). | Duets with shared lines |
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

## A song folder

A way to keep finished songs on disk, so one store can read what another wrote. A crate is a folder of song folders.

- Each song folder is named by the song's id (11 letters, digits, `-` or `_`).
- It holds the song's files, named as in [A finished song](#a-finished-song), and `song.json`: what `fetch` returns,
  plus `"format": 1`.

```json
{"format": 1, "title": "Banana Boat", "artist": "Ann", "duration": 182.4, "lyrics": "aligned", "stats": {},
 "files": ["backing.m4a", "lead.m4a", "lyrics.json"]}
```

Reading one:

- Leave out a folder whose name isn't an id, whose `song.json` is missing, can't be read or is bigger than 64 KB,
  or whose `files` lists a name that isn't in the table or a file that isn't there.
- Use a name from `song.json` as a path only after that check.
- In a folder others write to, also leave out a song whose folder or any of its files is a link, or is really
  somewhere outside the crate, a `lyrics.json` bigger than 2 MB and any other file bigger than 2 GB.
- Pass `stats` on only if OpenSing would take them (below); otherwise hand over `{}`.

Writing one: write into `<id>.part` and rename it into place, so a reader never sees half a song. To replace a
song, rename the old folder to `<id>.old` first, then rename `.part` in, then delete `.old`. A `.part` or `.old`
folder with nothing changed in it for an hour is from a write that stopped: delete a `.part`, and rename an `.old`
back to `<id>` if that is missing, or delete it. A newer one may be another computer's write, still going.

## OpenSing on this computer

Once `ready` has happened, `opensing.server` is the address of OpenSing's own server on this computer (such as
`http://127.0.0.1:8787`) and `opensing.auth` is the headers its requests need. Use any HTTP library; the helper has
`requests`.

| Request | Answer |
|---|---|
| `GET {server}/api/songs` | Every song on this computer: a list of `{"id", "title", "artist", "duration", "lyrics"}`, with `opensing.auth` also `"mode"` (`"fast"`, `"ultra"`, `"standard"`, or `"old"`), and `"old": true` and `"duet": true` when so. |
| `GET {server}/api/files/<id>/<name>` | One file of a song, by the names in the table above. Also `original`: the recording the song was made from, when it was kept. `404` if the song doesn't have that file, which is also how to find out which optional files it has. |

```python
import requests
songs = requests.get(f"{opensing.server}/api/songs", headers=opensing.auth, timeout=30).json()
audio = requests.get(f"{opensing.server}/api/files/{songs[0]['id']}/backing.m4a", headers=opensing.auth, timeout=120).content
```

These only answer on the host's own computer, and only these two: since 0.2.8 `opensing.server` leads to a door in the
helper that answers them for your add-on's own key, and refuses anything else. To add a song, be a source or a store,
and let OpenSing put the files in place.

## When something goes wrong

- An add-on that fails in `setup` is left out. Its card shows the reason.
- When an add-on is loaded again (its files changed), `setup` runs afresh and what the old one registered is dropped.
  A thread the old one started carries on: have it check `opensing.closed`, which becomes `True`, and stop.
- A source, store or event handler that fails is logged, and the party carries on without its answer.
- Your add-on runs in a program of its own. If that program stops (a crash) or stops answering for 15 seconds (a
  hang), it is started again and `setup` runs afresh. So is one whose part gives no sign of life for too long: 60
  seconds for an event, a button or a rule, 2 minutes for a file type or lyrics, 10 minutes for a source, a store, a
  last step or a card's action, and no limit for making a song or a step of it. Each progress line, and each
  `opensing` call made while the part runs, is a sign of life. After 3 stops in 10 minutes it is switched off, with the
  reason on its card, until OpenSing starts again or its files change.
- What crosses between your add-on and OpenSing is plain data: text, numbers, lists, dicts, paths, bytes, and
  functions. Hand over a numpy array and it arrives as a list; an object of your own class can't cross.
- `print` goes to the helper's log.
- The helper's log (in the OpenSing window's error screen, or the terminal in a development copy) has the details.

Try your add-on from its folder as you build it, with the `try` commands under [Try the example](#try-the-example):
they check the shape of every answer. `python helper/addons.py --check` tests the loader itself with the example.

## Publishing: a marketplace

OpenSing's own marketplace is the [`addons`](../addons) folder of its repo, and is in the Add-ons tab from the start:
Modal as a place to make songs, a link for guests anywhere, live reactions, a banana party. Also fireworks on the TV, a tremolo for the
microphones, a limiter for everyone, `.lrc` song files, songs with their words beside them, a banana crate of finished songs in a folder and a banana pack. They are built on the parts described here and nothing else, so each is also an
example to read; `examples/addons/hello` is the one that is only an example. `node addons/market.mjs` writes its list.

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
      "category": "examples",
      "permissions": ["internet"],
      "path": "my-addon",
      "files": {
        "addon.json": "<sha256 of the file>",
        "addon.py": "<sha256 of the file>"
      }
    }
  ]
}
```

- `path` is the add-on's folder, relative to `addons.json`. Files are plain names in that folder, and
  `i18n/<language>.json` (with an `i18n/en.json`): up to 30 of them in all.
- `files` must list `addon.json` and `addon.py`, and any other file the add-on needs. A pack lists `addon.json`
  alone and has `"pack": true` beside `files` (`node addons/market.mjs` does that for OpenSing's own), which an older
  OpenSing skips.
- `category` is the section of the card the add-on is offered in, the same as in its `addon.json`: `core`,
  `languages` or `examples`, shown in that order. Anything else, no `category`, or a list from before categories
  puts it under Other, after them. Each section opens and closes; what a host has installed stays above them.
- `permissions`, `libraries` and `needs` are the same as in its `addon.json`, so the tab can show them before the
  add-on is added; `download` is the bytes its libraries are (`python helper/libraries.py check <folder>` says).
  What the host is asked to agree to comes from `addon.json` itself.
- The fingerprint is of the file exactly as it is downloaded. Git on Windows may change line endings, which changes
  the fingerprint: add a `.gitattributes` file with the line `* -text` to the repo, and compute fingerprints with
  `sha256sum` (or `Get-FileHash` in PowerShell) on the files you commit.
- To release a new version: change the files, the `version` in both `addon.json` and `addons.json`, and the
  fingerprints. Hosts are offered the update on the add-on's card; nothing updates by itself.

When a host installs your add-on, OpenSing downloads each file, refuses any that doesn't match its fingerprint,
installs its `libraries` (and what `needs` asks for), and puts the folder in its data folder. Removing the add-on
deletes that folder and its libraries.
