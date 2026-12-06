"""Add-ons: optional Python files that give the helper more to do. OpenSing ships none, and works without any.

An add-on is one file in the add-on folder: helper/addon in a development copy, or the same folder in OpenSing's data
folder once installed. The app puts it there (app/main.mjs has the list: each add-on's name, where its file is
downloaded from, and the SHA-256 it must have), or you copy one in yourself while you build it. The helper loads every
file there when it starts, and calls whichever of these the file has:

    find(query)                     More songs for Add a song, as the host types. Returns a list of
                                    {"id", "title", "artist", "duration", "kind"}; kind is audio, cdg or video.
    fetch(song, folder, progress)   A song's finished files, so it needn't be made. Writes them into folder and returns
                                    {"title", "artist", "duration", "lyrics", "stats", "files": [their names]}.
                                    Returns None for a song it doesn't have; the helper then makes it as usual.
                                    progress("a few words") shows on screen meanwhile.
    start(server, auth)             Called once as the helper starts, with the address of OpenSing on this computer
                                    and the headers its requests need. For work of its own, in its own thread.
    status()                        A few plain values (text, numbers, yes or no) for the add-on's card in Settings.
                                    Admin gets them as state.machine.addons[name], each time the helper connects.
    ACTIONS = {"word": function}    What its card can ask for. The app runs  python addons.py <name> <word>  with the
                                    card's text on stdin. The function prints its answer, or returns what went wrong.

The names are the file's: cloud.py is the add-on "cloud". An add-on that fails is logged and skipped, so the party
carries on without it. Its card is in public/admin.html, and talks to it through window.opensing.addon (preload.cjs).

    python addons.py --check
"""
import importlib
import logging
import sys
from pathlib import Path

import make

FOLDERS = list(dict.fromkeys([Path(__file__).resolve().parent / "addon", make.DATA / "addon"]))
loaded = {}


def load():
    """Imports the add-ons that aren't loaded yet. Returns them all, by name."""
    importlib.invalidate_caches()
    for folder in FOLDERS:
        if str(folder) not in sys.path:
            sys.path.append(str(folder))
        for file in sorted(folder.glob("*.py")):
            if file.stem not in loaded:
                try:
                    loaded[file.stem] = importlib.import_module(file.stem)
                except Exception as e:
                    logging.warning("The %s add-on didn't load: %s", file.stem, e)
    return loaded


def call(hook, *args):
    """Asks every add-on that has this hook. Returns [(name, answer)], without those that answered None or failed."""
    answers = []
    for name, module in loaded.items():
        if callable(getattr(module, hook, None)):
            try:
                answer = getattr(module, hook)(*args)
            except Exception as e:
                logging.warning("The %s add-on's %s failed: %s", name, hook, e)
                continue
            if answer is not None:
                answers.append((name, answer))
    return answers


def check():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "zz_good.py").write_text("def find(q):\n    return [q]\ndef fetch(*a):\n    return None\ndef status():\n    return {'on': True}\n")
        Path(tmp, "zz_bad.py").write_text("raise RuntimeError('broken')\n")
        Path(tmp, "zz_fails.py").write_text("def find(q):\n    raise RuntimeError('no')\n")
        FOLDERS[:] = [Path(tmp)]
        loaded.clear()
        logging.disable(logging.WARNING)
        assert sorted(load()) == ["zz_fails", "zz_good"], "a broken add-on is skipped"
        assert call("find", "abba") == [("zz_good", ["abba"])], "a failing hook is skipped"
        assert call("fetch", "id", tmp, print) == [] and dict(call("status")) == {"zz_good": {"on": True}}
        assert call("start", "http://x", {}) == [], "a hook nobody has"
    print("addons.py: ok")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--check" in sys.argv:
        raise SystemExit(check())
    name, word = sys.argv[1:3]
    action = getattr(load().get(name), "ACTIONS", {}).get(word)
    raise SystemExit(action() if action else f"The {name} add-on can't do that.")
