# Add-ons: the roadmap

OpenSing can't know every sound card, every karaoke file type, or every effect someone wants on their voice. Add-ons
are how those get supported without waiting for us: someone who has the card, the files or the idea builds it, and
anyone who trusts them installs it.

The aim is simple to state. **Wherever OpenSing has a fixed list today, an add-on should be able to add to it**, and
in time every part of Settings should be something an add-on can extend. The first add-ons were about songs (where
they come from and where they are kept) because that is what we needed first. The list below is everything else.

## Where things stand

| Part of OpenSing | The fixed list today | What an add-on adds | Status |
|---|---|---|---|
| Where songs come from | The music folder, uploaded files | A source: search and audio | **0.2** |
| Where finished songs are kept | This computer | A store: find and fetch | **0.2** |
| Things that happen at a party | None | Events: ready, song made | **0.2**, more to come |
| Settings | The built-in cards | A card: text, fields, buttons | **0.2**, more to come |
| Voice effects | Reverb, Echo, Retro, Bass, Treble | An effect: a slider on every microphone | Next |
| Karaoke file types | Audio files, CD+G, video | A format: read a file into something OpenSing plays | Next |
| Sound cards | What the system's sound library finds | Known-good settings for a card, then whole drivers | Next |
| Finding lyrics | One lyrics service | A lyrics provider | Later |
| Where songs are made | This computer, Modal | A maker | Later |
| Removing vocals, timing words | The built-in models | A step in making a song | Later |
| Where sound plays | This computer, a TV | An output | Later |
| The TV, admin and phone pages | The built-in look | Themes, overlays, tabs | Later, needs a sandbox |

## Next: the things we can't test ourselves

These three come first because they are exactly the "things we don't know".

### Voice effects

The Sound tab mixes each microphone through a fixed set of effects. An add-on will be able to add one:

```python
opensing.effect("chorus", label="Chorus", tip="Thickens the voice, like two people singing.", process=process)
# process(samples, rate, amount) -> samples, called for each small block of sound, for each microphone
```

It shows up as one more slider in every microphone's Effects list and can be used in presets. The voice mix runs as
its own program so that making a song never makes a voice stutter, so effects are loaded there, and one that is too
slow for live sound is switched off with a note on its card.

### Karaoke file types

OpenSing plays ordinary audio (it makes the lyrics), CD+G discs and karaoke videos. There are many more formats. An
add-on will be able to read one:

```python
opensing.format([".kar", ".xyz"], read=read)
# read(path, folder) -> the same files a finished song has: the backing track, and timed lyrics or the picture
```

The library then lists those files with their type, like the others.

### Sound cards

The voice mix works well on the cards we own and passably on the rest. Two steps:

1. **Profiles**: an add-on says what works for a card it knows (which driver, buffer size, channels), so a host with
   that card gets a low delay without tuning anything.
2. **Drivers**: an add-on supplies the whole connection to a device the built-in library can't open.

## Later

- **More events**: a song starts or ends, a singer joins, the queue changes. For lights, scoreboards, a second screen.
- **More kinds of field on a card**: a choice, a switch, a slider. The built-in Settings cards are then rebuilt on
  the same parts, so there is one way to describe a setting, and add-ons can extend any of them.
- **Lyrics providers, makers, steps in making a song, outputs**: each is a fixed list today and becomes a list
  add-ons can add to, in the order people ask for them.
- **Pages**: themes and overlays for the TV, tabs in admin. Today nothing from an add-on runs in a page, on purpose.
  This waits until add-on page code can be kept in a box of its own.

## How a new point is added

1. Someone has a real add-on that needs it. We don't add a point for an add-on nobody is building.
2. It is added to `helper/addons.py` (or the voice mix), documented in [the guide](addons.md), and the example
   add-on or a new one uses it, with a check that runs it.
3. If add-ons written for the old API would stop working, the API number goes up, and OpenSing says so on the card
   of any add-on that needs updating.

## What stays the same

- OpenSing has no marketplace of its own. The host adds the ones they trust.
- Nothing installs or updates by itself, and every downloaded file is checked against its marketplace's list.
- An add-on that fails is left out, and the party carries on.
