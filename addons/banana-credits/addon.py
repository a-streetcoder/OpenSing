"""Banana credits: an example of the step that fills in or corrects a song's credits before it is made
(opensing.step("credits", ...)).

Four rules, a switch each on its card:
  - Featured singers (on): "A feat. B", "A ft. B" and "A featuring B" make B one of the song's singers, so with two
    it is made as a duet, with more as a group.
  - Groups too (off): "A & B", "A x B" and "A, B and C" are split as well. Bands such as "Mumford & Sons" or
    "Earth, Wind & Fire" are split too, which is why it is off.
  - Guests out of the title (on): "Song (feat. B)" becomes "Song", B joins the singers and the artist becomes "A ft. B".
  - Capitals (on): a TITLE IN CAPITALS becomes "A Title In Capitals".
It only gives OpenSing singers when it found one OpenSing didn't already have, so a credit OpenSing left out on
purpose (a producer, a chorus) stays out. "A, Jr.", "A, III" and "A and the Bs" stay one name. OpenSing keeps the
host's own choice of a duet or one singer (Make again) whatever this says.

Try it:  python helper/addons.py try addons/banana-credits credits "title=HELLO (feat. Bob)" "artist=Ann"
"""
import re
import unicodedata

NOT_A_NAME = r"(?!\s*(?:the|jr|sr|ii|iii|iv)\b)"   # "Hootie and the Blowfish", "Tyler, The Creator", "Ray Parker, Jr."
FEAT = re.compile(r"\s+[(\[]?(?:feat\.?|ft\.?|featuring)\s+", re.I)
LIST = re.compile(rf"\s*,\s*(?:and\s+)?{NOT_A_NAME}|\s+(?:&|and|x)\s+{NOT_A_NAME}", re.I)   # featured singers: "B & C"
GROUP = re.compile(rf"\s*,\s*(?:and\s+)?{NOT_A_NAME}|\s+(?:&|x)\s+{NOT_A_NAME}", re.I)     # a bare "and" only in a list
AND = re.compile(rf"\s+and\s+{NOT_A_NAME}", re.I)
GUEST = re.compile(r"\s*[(\[]\s*(?:feat\.?|ft\.?|featuring)\s+([^)\]]+)[)\]]", re.I)
RULES = {"featured": ("Featured singers (feat., ft.) are singers", True),
         "groups": ("Split \"A & B\", \"A x B\" and \"A, B and C\" too (bands as well)", False),
         "guests": ("Take a (feat. B) out of the title", True),
         "caps": ("Small letters for a TITLE IN CAPITALS", True)}


def key(name):
    """A name as OpenSing compares singers: lower case, no accents or punctuation."""
    name = "".join(c for c in unicodedata.normalize("NFKD", name).casefold() if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w]+", " ", name.replace("'", "").replace("’", "")).split())


def names(text, pattern=LIST):
    return [x.strip(" ()[]") for x in pattern.split(text) if x.strip(" ()[]")]


def group(text):
    if not re.search(r"&|\band\b|, the\b", text, re.I):   # OpenSing already split its commas, and kept out who it meant to
        return names(text, re.compile(rf"\s+x\s+{NOT_A_NAME}", re.I))
    parts = names(text, GROUP)
    return [y for x in parts for y in names(x, AND)] if "," in text else parts


def setup(opensing):
    on = lambda rule: bool(opensing.settings.get(rule, RULES[rule][1]))

    def tidy(song):
        title, artist = song["title"], song["artist"]
        main, *rest = FEAT.split(artist) if on("featured") else [artist]
        featured = [y for x in rest for y in names(x)]
        parts = group(main) if on("groups") else [main]
        guest = GUEST.search(title) if on("guests") else None
        if guest and (title[:guest.start()] + title[guest.end():]).strip():
            title = (title[:guest.start()] + title[guest.end():]).strip()
            guests = names(guest[1])
            new = [g for g in guests if key(g) not in key(artist)]
            if new:
                artist = f"{artist} ft. {', '.join(new)}" if artist else ", ".join(new)
            featured += guests
        split = len(parts) > 1 or bool(featured)
        have = [s for s in song["singers"] if not split or s != key(song["artist"])]  # the whole credit read as one name
        known = {key(s) for s in have}
        added = list({key(x): x for x in (parts if split else []) + featured if key(x) and key(x) not in known}.values())
        letters = [c for c in title if c.isalpha()]
        if on("caps") and len(letters) >= 4 and all(c.isupper() for c in letters):
            title = re.sub(r"\w[\w']*", lambda m: m[0].capitalize(), title)
        changed = {**({"title": title} if title != song["title"] else {}), **({"artist": artist} if artist != song["artist"] else {}),
                   **({"singers": have + added} if added else {})}  # nobody new: OpenSing's own reading stays
        return changed or None

    def save(values):
        for rule in RULES:
            opensing.settings.set(rule, bool(values.get(rule)))
        return "Saved. The bunch is in order."

    opensing.step("credits", tidy)
    opensing.card(
        note="Peels a song's credits before it is made, so a duet with a featured singer is a duet and a shouted "
             "title calms down. Your own choice of a duet or one singer on Make again always wins.",
        fields=[{"name": rule, "label": label, "kind": "switch"} for rule, (label, _) in RULES.items()],
        actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
        status=lambda: {"values": {rule: on(rule) for rule in RULES}},
    )
