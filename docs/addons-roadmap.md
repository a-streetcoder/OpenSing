# Add-ons: the roadmap

OpenSing can't know every sound card, every karaoke file type, or every effect someone wants on their voice. Add-ons
are how those get supported without waiting for us: someone who has the card, the files or the idea builds it, and
anyone who trusts them installs it.

The aim goes further than that. **OpenSing should be a platform: wherever the working app has a fixed list (of
effects, file types, places songs come from, rules for whose turn it is, things on the TV), an add-on can change it or
add to it.** Two things stay ours: how admin and the guests' page look, and the join code on the TV.

This page says what is built, in which version, and what comes next. [The guide](addons.md) says how each built part
works.

## Where add-ons can run

OpenSing is four programs working together, and each needs its own way in.

| Place | What it does | What an add-on there can change | Way in |
|---|---|---|---|
| **The helper** (Python) | Finds and makes songs, reads files | Songs: where they come from, how they are made and kept | Built: `setup(opensing)`. Since 0.2.8 this part of an add-on runs in a program of its own beside the helper |
| **The voice mix** (Python, live sound) | Mixes the microphones and plays them; the song plays on the page, not here | Effects, sound cards, listeners, where the sound goes | Built |
| **The party** (the server) | The queue, turns, requests, settings | The rules of the party | Built for requests and for moving songs (0.2.7). An add-on's rule runs in its own program and the party asks it. Turns and breaks: 0.2.9, slice 6 |
| **The pages** (TV, phones, admin) | Everything people see | Extra screens and controls; the TV's look | Built: OpenSing draws what an add-on describes. Since 0.2.8 an add-on can also bring a page with code of its own, in a sealed frame |

## Three weights of add-on

Not everything needs code, and what needs no code needs no trust.

| Weight | What it is | Examples | Trust |
|---|---|---|---|
| **A pack** | Data only: a file of values | Effect presets, song lists, sound-card layouts (0.2.6), languages (0.2.8). TV themes and lyric styles are next | None needed: it can't do anything |
| **Helper code** | Python on the host's computer | Sources, stores, file types, effects, steps in making a song | Full: it can reach the host's files. Since 0.2.8 it can say what else it uses, and the host reads that before installing |
| **Page code** | Code shown on a screen (0.2.8) | A game on the phones, a chart for the host, moving pictures on the TV | Boxed in: it sees only what it is given. It comes with helper code, so installing it needs the same trust |

Packs come first wherever they are enough, because anyone can make one and nobody has to be warned about installing it.

These are weights, not kinds. **An add-on is not one slice of the app**: it is built from parts, and one add-on can
change how songs are made, what the music folder holds, the microphones and Settings together. OpenSing's side of
the bargain is to stay neutral: it provides the parts and the places to plug them in, and has no opinion about what
gets built from them.

## The map

Every part of the app, what OpenSing does by itself, and what an add-on can do about it. **Built** alone means it came
in the first releases (0.2.0 to 0.2.5), and **Built in 0.2.6** or later says when: an older OpenSing doesn't have it. **Slice**
is a numbered step of 0.2.9, [below](#next-029), and isn't built yet.

### Songs

| Part | OpenSing alone | What an add-on adds | When |
|---|---|---|---|
| Where songs come from | The music folder, uploaded files | A **source**: search, and a song's audio | Built |
| Where finished songs are kept | This computer | A **store**: find and fetch. One that keeps two computers the same can also be handed each song as it is made, list what it holds, and remove a song | Built |
| Browsing a store | Searching it | A store that lists what it holds, a page at a time, before anything is typed. By letter, or in an order the guest asks for (also in #55), isn't built or planned: it waits for an add-on that needs it | Built in 0.2.7 |
| Karaoke file types | Audio files, CD+G discs, karaoke videos | A **file type**: read a file into a song OpenSing plays, or into music and words for OpenSing to make into one | Built; music and words in 0.2.6 |
| Song lists | The built-in lists by country, and the host's own | Read the host's lists and set them, so they can be shared between computers. A list **pack**, with no code | Built; packs in 0.2.6 |
| A list that updates itself | Nothing | A **list of the add-on's own** that it keeps fresh, without touching the host's | Slice 8 |
| Labels on saved songs | None | A **label** an add-on puts on songs, and the song list filtered by it | Slice 7 |
| Reading names from files | Tags, then the file's name | A **namer**: title and artist from a collection's own naming | Slice 4 |

### Making a song

A song is made in named steps: `audio`, `credits`, `separate`, `lyrics`, `timing`, `duet`, `tracks`, `save`. An
add-on can replace `credits`, `separate` and `tracks` so far. The song's details say which steps an add-on did, and if
one fails, OpenSing does that step itself.

| Part | OpenSing alone | What an add-on adds | When |
|---|---|---|---|
| Before making | What the song's source says | The **credits** step: fill in or correct a song's title, artist and singers before it is made | Built in 0.2.7 |
| Separating voices | The built-in models | The **separate** step: another way to take the singer out | Built in 0.2.7 |
| Finding lyrics | One lyrics service | A **place to find lyrics**, asked first | Built |
| Timing the words | The built-in method | A **timer** | Slice 5 |
| Who sings each line | The built-in duet check | A **duet detector** | Slice 5 |
| The separated tracks | Kept as they are | The **tracks** step: change the singer and the backing before they are kept | Built in 0.2.7 |
| After a song is made | Nothing | A **last step**: change the key or tempo, add a count-in, write other files | Built |
| Where songs are made | This computer | A **maker**: another machine or service that does all of it | Built |

### Sound

| Part | OpenSing alone | What an add-on adds | When |
|---|---|---|---|
| Voice effects | Reverb, Echo, Retro, Bass, Treble | An **effect**: one more slider on every microphone. It can follow the song's clock and guide voice (0.2.7) | Built |
| Effects on the whole mix | The shared reverb and echo | A **whole-mix effect** on all the voices together: a limiter, a reverb for everyone | Built in 0.2.6 |
| Effects on one song | Nothing | An **effect on one song's audio**, which the host chooses on a song in the queue, such as its key | Built in 0.2.7 |
| Effect presets | Six built-in | A **preset**, from code or as a pack | Built; packs in 0.2.6 |
| Sound cards | The first four inputs, the first two outputs | A card's **layout**: which inputs are microphones, where the voices go. A **driver**, for cards the sound library can't open | Layout built; as a pack, and the driver, in 0.2.6 |
| Where the song plays | This computer, a TV | An **output**: other speakers, other rooms. The voice mix makes the party's sound (the song and the voices) and hands it over | Built in 0.2.7 |
| Music between songs | None | **Music between songs** on the TV, which the add-on brings | Built in 0.2.7 |
| Listening to the singer | Nothing | A **listener**: pitch, scoring, applause | Built in 0.2.7 |
| Our own CD+G and effects | Always there | The same parts add-ons use, so each can be switched off | Slice 10 |

### The party

| Part | OpenSing alone | What an add-on adds | When |
|---|---|---|---|
| Things that happen | None | **Events**: ready, a song made, requested, started, ended and removed, a new party, the lists changed, a singer joins, the queue changes, the host answers a move, a break starts, changes and ends | Built; singers and the queue in 0.2.6, breaks and moves in 0.2.7, a break's next song changing in 0.2.8 |
| Telling the outside world | Nothing | An event's function can call lights, a chat or a scoreboard | Built, with the events |
| What a request carries | A song and a singer | **More to fill in**: a note, a dedication. **Filled in already** with what the add-on knows of the singer and the song | Built; filled in already in 0.2.8 |
| Who may ask for a song | Open, ask the host, closed | A **request rule**: it sees each request before it is queued, and lets it in, sends it to the host, or turns it down with a reason | Built in 0.2.7 |
| The order of the queue | The host drags songs | A **move** or a **swap** of waiting songs, straight away or with the host's OK | Built in 0.2.7 |
| Whose turn it is | One song per singer per round | A **turn rule**. A song the host drags stays where the host put it | Slice 6 |
| How long a break lasts | A set length | A **break rule** | Slice 6 |
| Voting on who sings next | Nothing | A **button** on each song in the guests' queue and a **label** on it | Built |
| How guests reach the party | This computer's address on the Wi-Fi | **Another way in**: the add-on brings guests to a door OpenSing opens for it, and says what address to show. How it gets them there is its own | Built |

### Screens

| Part | OpenSing alone | What an add-on adds | When |
|---|---|---|---|
| How the TV looks | One look | A **look**: CSS for everything but the join code, which always stays | Built; as a pack, slice 3 |
| How lyrics are shown | Lines with a wipe | A look's CSS can restyle them. A **lyric style** of their own, which goes with any look | Slice 3 |
| On top of the TV | The join code | A **box of words**: scores, a tally. **Bursts**: an emoji or a word that floats up and fades. **Scenes**: an animation of the add-on's own for a few seconds, drawn by its CSS | Built |
| The whole TV, between songs or during one | Who's next, the words | A **page of its own**, under the words and the join code | Built in 0.2.8; a between-songs demo, slice 3 |
| Admin | Live, Songs, Sound, Add-ons | A **card** in the Add-ons tab, a **card for the host** on the Live tab, a **button** on each song in the queue, in OpenSing's own look. A **page of its own** on the Live tab | Built; the page in 0.2.8 |
| Phones | Queue and search | Fields on the request, colours, a button and a label on each song in the queue, choices on the song being sung, a **line for everybody** at the top, a **card** under a More tab, in OpenSing's own look. A **page of its own** under More | Built; the page in 0.2.8 |
| A card for some guests only | Nothing | A **PIN** before a guest's card | Built in 0.2.8 |
| A web page for one guest | Nothing | A **link** in a button's answer, such as where to pay | Built in 0.2.8 |
| Saved songs on the screens | OpenSing's own buttons | A **button** on each saved song, for the host (under Songs, and in Played and removed) or for guests too, and a way to **change a song's title and artist** everywhere it shows | Built in 0.2.7 |
| Language | English | A **language pack**. An add-on can also say its own words in other languages | Built in 0.2.8 |

### Settings

| Part | OpenSing alone | What an add-on adds | When |
|---|---|---|---|
| An add-on's own card, in the Add-ons tab | Drawn by OpenSing | Text boxes, passwords, choices, switches, sliders, buttons, a guide, steps to follow, and a part kept under Advanced. A folder picker and a list | Built; a folder and a list in 0.2.6 |
| Our own cards | Written by hand | A **field of its own** added to one of them. It can't change or hide ours, and our special controls (model downloads, folders, the password) stay as they are | Slice 9 |
| What a setting applies to | The whole party | A setting **per singer, per song, or per microphone** | Slice 9 |

### Installing, and trust

| Part | What there is | When |
|---|---|---|
| Marketplaces | Anyone can run one. Every downloaded file is checked against its list, and the app says when an installed add-on has a newer version | Built |
| The oldest OpenSing an add-on needs | An older one won't install or load it, and says why. Versions before 0.2.6 don't look | Built in 0.2.6 |
| What an add-on uses | It lists the internet, songs, the party, the microphones and the keychain. The host reads that before installing, and OpenSing refuses it the rest. It isn't a lock: [the guide](addons.md#permissions) says where it stops, and an add-on without the list can use everything, which the host is told | Built in 0.2.8 |
| A program of its own | A crash or a hang stays in that add-on. One that says it can sleep is stopped while nobody uses it. Its effects, drivers, listeners and outputs aren't in it: they run in the voice mix, which switches off an effect that is too slow | Built in 0.2.8 |
| Libraries of its own | Python libraries, at exact versions, installed for that add-on alone | Built in 0.2.8 |
| Old add-ons keep working | [A promise](#the-promise), and a check on every build | Slice 2 |
| Signed marketplaces | A marketplace can sign its list. OpenSing remembers its key and warns if it changes. Unsigned ones work as today | Slice 11 |

## Built so far

- **The first releases, 0.2.0 to 0.2.5:** sources, stores, file types, lyrics, a last step and makers; voice effects,
  presets and card layouts; events; the TV's look, words, bursts and scenes; buttons, labels and cards for guests and
  the host; another way in; cards with settings; marketplaces.
- **0.2.6, the things we can't test ourselves:** packs, effects on the whole mix, drivers, files that need making, a
  folder and a list on cards.
- **0.2.7, making songs and where sound goes:** three steps of making a song, an effect on one song, listeners,
  outputs, music between songs, stores you can browse, a rule for requests, moving songs, buttons on saved songs.
- **0.2.8, a safer home and more screens:** a program for each add-on, permissions, libraries, pages with code of
  their own, languages, fields that fill themselves in, PINs, links for one guest.

Many of these came from people building with OpenSing: outside pull requests, and the list in #55.

## Next: 0.2.9

The rest of the map, one slice at a time, each peeled and tried before the next. A slice that adds a part
ends with it in [the guide](addons.md), a banana add-on that uses it, and a check that runs it on every build.

1. **This page**, brought up to date (#288).
2. **Old add-ons keep working** (#289): the promise below, and 0.2.7's add-ons tried on every build, 0.2.8's too
   once it is out. A maker gets an
   official way to what it needs, so none of our add-ons borrows the helper's own code. An add-on made for another
   version of the API is refused before it is installed, with the reason.
3. **TV themes and lyric styles as packs** (#290), and a between-songs screen to learn from.
4. **A namer** (#291): titles and artists read from a collection's own file names.
5. **Word timing and duet detection** (#292), two more steps of making a song an add-on can
   replace.
6. **Rules for turns and breaks** (#293). A song the host drags beats the rule, and a slow or missing add-on never
   holds up a song.
7. **Labels on saved songs**, with a filter (#294).
8. **Song lists that update themselves** (#295).
9. **Settings** (#296): simple fields of our own cards described as data, so an add-on can add one, and settings per
   song, singer or microphone.
10. **CD+G and the voice effects on the add-on parts** (#297), so they can be switched off. The sound must not change.
11. **Signed marketplaces** (#298), and each release tried against the marketplaces that ask for it.
12. **The leftovers** (#169), **Auto-Tune** as an add-on (#1), and a test of every add-on together, those
    made for 0.2.7 and 0.2.8 included (#299).

After that comes 0.3.0, which rewrites parts of OpenSing underneath, the party's server first. The promise is what
keeps add-ons working through it.

## The promise

**When we replace something in the `opensing` API, the old way keeps working for six months.** It is decided, and
slice 2 builds the check that holds us to it. It covers what [the guide](addons.md) documents on `opensing`, not the
helper's own files (`make`, `library`), which can change with any version.

## How a new point is added

1. It comes with an add-on that needs it: someone's real one, or a small banana one of ours that shows what the part
   is for.
2. It is built into the helper, the voice mix, the party or the pages, documented in [the guide](addons.md) and
   [the page for AI assistants](addons-for-assistants.md), with a check that runs it.
3. If add-ons written for the old API would stop working, the API number goes up, and OpenSing says so on the card
   of any add-on that needs updating.

## What stays the same

- OpenSing's own marketplace holds only add-ons built on the public parts (one, `modal-maker`, still borrows
  the helper's own code, until slice 2), and can be removed like any other. The host adds the others they trust.
- Nothing installs or updates by itself, and every downloaded file is checked against its marketplace's list.
- An add-on that fails is left out, and the party carries on.
- Admin and the guests' page keep OpenSing's own look, whatever is installed.
- OpenSing works with no add-ons at all.
