"""Banana credits: an example of the step that fills in or corrects a song's credits before it is made
(opensing.step("credits", ...)).

Three rules, a switch each on its card:
  - Split the artist: "A feat. B", "A ft. B", "A & B", "A x B" and "A, B and C" become the song's singers, so with
    two it is made as a duet, with more as a group. "A and the Bs" and "A, Jr." stay one name; a band with "&" in
    its name, such as Earth, Wind & Fire, is split too.
  - Guests out of the title: "Song (feat. B)" becomes "Song", B joins the singers and the artist becomes "A ft. B".
  - Capitals: a TITLE IN CAPITALS becomes "A Title In Capitals".
OpenSing keeps the host's own choice of a duet or one singer (Make again) whatever this says.

Try it:  python helper/addons.py try addons/banana-credits credits "title=HELLO (feat. Bob)" "artist=Ann & Cat"
"""
import re

NOT_A_NAME = r"(?!\s*(?:the|jr|sr)\b)"   # "Hootie and the Blowfish", "Tyler, The Creator", "Ray Parker, Jr."
SPLIT = re.compile(rf"\s+(?:feat\.?|ft\.?|featuring|x|&|and)\s+{NOT_A_NAME}|\s*,\s*(?:and\s+)?{NOT_A_NAME}", re.I)
GUEST = re.compile(r"\s*[(\[]\s*(?:feat\.?|ft\.?|featuring)\s+([^)\]]+)[)\]]", re.I)
RULES = {"split": "Split the artist into its singers", "guests": "Take a (feat. B) out of the title",
         "caps": "Small letters for a TITLE IN CAPITALS"}


def names(text):
    return [x.strip() for x in SPLIT.split(text) if x.strip()]


def setup(opensing):
    on = lambda rule: bool(opensing.settings.get(rule, True))

    def tidy(song):
        title, artist = song["title"], song["artist"]
        singers = names(artist) if on("split") else [artist] if artist else []
        guest = GUEST.search(title) if on("guests") else None
        if guest and (title[:guest.start()] + title[guest.end():]).strip():
            title = (title[:guest.start()] + title[guest.end():]).strip()
            new = [g for g in names(guest[1]) if g.casefold() not in artist.casefold()]
            if new:
                artist, singers = f"{artist} ft. {', '.join(new)}" if artist else ", ".join(new), singers + new
        letters = [c for c in title if c.isalpha()]
        if on("caps") and len(letters) >= 4 and all(c.isupper() for c in letters):
            title = re.sub(r"\w[\w']*", lambda m: m[0].capitalize(), title)
        changed = {**({"title": title} if title != song["title"] else {}), **({"artist": artist} if artist != song["artist"] else {}),
                   **({"singers": singers} if len(singers) > 1 else {})}  # one name: OpenSing's own reading stays
        return changed or None

    def save(values):
        for rule in RULES:
            opensing.settings.set(rule, bool(values.get(rule)))
        return "Saved. The bunch is in order."

    opensing.step("credits", tidy)
    opensing.card(
        note="Peels a song's credits before it is made, so a duet is a duet and a shouted title calms down. "
             "Your own choice of a duet or one singer on Make again always wins.",
        fields=[{"name": rule, "label": label, "kind": "switch"} for rule, label in RULES.items()],
        actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
        status=lambda: {"values": {rule: on(rule) for rule in RULES}},
    )
