"""An example of a card with a folder and a list: pick a folder, list some words, and on Save the card counts the
music files in the folder and says which words are in their names. See docs/addons.md, A card.

    python helper/addons.py try addons/banana-folders save "folder=C:/Music" words=ripe,peel
    python helper/addons.py try addons/banana-folders card
"""
import os

MOST = 5000  # files looked at, at most, so Save doesn't take long even for a big folder


def tally(folder, words, kinds):
    """The card's line: how many music files are in the folder, and which words are in their names."""
    count, seen, names, more = 0, 0, [], False
    for top, _, files in os.walk(folder):
        for f in files:
            seen += 1
            more = seen > MOST
            if more:
                break
            if os.path.splitext(f)[1].lower() in kinds:
                count += 1
                names.append(f.lower())
        if more:
            break
    found = [w for w in words if any(w.lower() in n for n in names)]
    text = f"{count}{'+' if more else ''} banana{'' if count == 1 else 's'} in the folder."
    if words:
        text += f" Found: {', '.join(found)}." if found else " None of your words is in their names."
    return text


def as_list(words):
    """The words as a list. An OpenSing older than list fields sends, and so kept, them as text: that is one item."""
    if isinstance(words, str):
        return [words.strip()] if words.strip() else []
    return words if isinstance(words, list) else []


def setup(opensing):
    def save(values):
        # OpenSing checks both before they get here: "" or a folder that is there, and a list of text. An OpenSing
        # older than folder and list fields sends them as text: the folder is checked here, a list is one item.
        # A list it couldn't show (too long to send) isn't sent: what is kept stays.
        folder = values.get("folder", "")
        words = as_list(values["words"]) if "words" in values else as_list(opensing.settings.get("words", []))
        if any(len(w) > 100 for w in words):
            raise opensing.Problem("Words to look for: an item can have up to 100 characters")
        if folder and not os.path.isdir(folder):
            raise opensing.Problem(f"Folder: there is no folder at {folder}")
        said = tally(folder, words, opensing.audio_types) if folder else ""
        opensing.settings.set("folder", folder)
        opensing.settings.set("words", words)
        opensing.settings.set("said", said)  # counted now, so the card never waits for a count
        return f"Saved. {said}" if said else "Saved."

    def status():
        folder, words = opensing.settings.get("folder", ""), as_list(opensing.settings.get("words", []))
        return {"text": opensing.settings.get("said", "") if folder else "Pick a folder to count its bananas.",
                "values": {"folder": folder, "words": words}}

    opensing.card(
        note="An example card with a folder and a list. On Save it counts the bananas (music files) in a folder and looks for your words in their names.",
        fields=[{"name": "folder", "label": "Folder", "kind": "folder"},
                {"name": "words", "label": "Words to look for", "kind": "list", "placeholder": "A word, such as ripe"}],
        actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
        status=status,
    )
