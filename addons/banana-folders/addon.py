"""An example of a card with a folder and a list: pick a folder, list some words, and the card counts the music files
in the folder and says which words are in their names. See docs/addons.md, A card.

    python helper/addons.py try addons/banana-folders save "folder=C:/Music" words=ripe,peel
    python helper/addons.py try addons/banana-folders card
"""
import os

MOST = 5000  # files looked at, at most: status() must stay quick, even for a big folder


def tally(folder, words, kinds):
    """(how many music files, the words found in their names, whether the count stopped at MOST)."""
    count, seen, names = 0, 0, []
    for top, _, files in os.walk(folder):
        for f in files:
            seen += 1
            if seen > MOST:
                return count, [w for w in words if any(w.lower() in n for n in names)], True
            if os.path.splitext(f)[1].lower() in kinds:
                count += 1
                names.append(f.lower())
    return count, [w for w in words if any(w.lower() in n for n in names)], False


def setup(opensing):
    def save(values):
        # The folder and the list are checked by OpenSing before they get here: "" or a folder that is there, and text.
        opensing.settings.set("folder", values.get("folder", ""))
        opensing.settings.set("words", values.get("words", []))
        return "Saved. The card counts again."

    def status():
        folder, words = opensing.settings.get("folder", ""), opensing.settings.get("words", [])
        values = {"folder": folder, "words": words}
        if not folder:
            return {"text": "Pick a folder to count its bananas.", "values": values}
        if not os.path.isdir(folder):
            return {"text": f"The folder {folder} can't be found. Is its drive plugged in?", "values": values}
        count, found, more = tally(folder, words, opensing.audio_types)
        text = f"{count}{'+' if more else ''} banana{'' if count == 1 else 's'} in the folder."
        if words:
            text += f" Found: {', '.join(found)}." if found else " None of your words is in their names."
        return {"text": text, "values": values}

    opensing.card(
        note="An example card with a folder and a list. It counts the bananas (music files) in a folder and looks for your words in their names.",
        fields=[{"name": "folder", "label": "Folder", "kind": "folder"},
                {"name": "words", "label": "Words to look for", "kind": "list", "placeholder": "A word, such as ripe"}],
        actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
        status=status,
    )
