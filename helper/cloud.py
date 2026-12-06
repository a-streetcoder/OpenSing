"""A song library of the host's own, on their Cloudflare account, shared by their computers. Off until the host signs
in to one in Settings (the hidden card, which calls it the fruit bowl), so most people never meet this file.

The library is a small Worker behind Cloudflare Access (Zero Trust) that the host sets up themselves. Each computer
keeps its own copies of the songs it has used, and the library has them all:
- upload: every two minutes, songs this computer has that the library doesn't are sent up;
- search: Add a song also finds songs that are only in the library;
- fetch: adding one of those downloads it (seconds) in place of making it (minutes), and it stays on this computer.
Deleting a song is not passed on. Saved lists are not shared.

Signing in happens in the app (main.mjs): the host logs in on their Zero Trust page in the browser, and the pass that
comes back is kept in this computer's keychain (Windows Credential Manager, or the Mac's Keychain), with the library's
address. Access decides how long a pass lasts, a month at most; after that the host signs in again.
    python cloud.py --save       reads the address and the pass (two lines), checks them, and keeps them
    python cloud.py --sign-out   forgets them
    python cloud.py --check      tests this file without a library
"""
import base64
import json
import logging
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests

from make import norm

KEYRING = "OpenSing Library"
# Windows keeps at most 1280 characters under one name, and a pass can be longer, so it is kept in two halves.
PARTS = ("TOKEN", "TOKEN2")
HALF = 1000
# Everything a song may have. The original recording is kept in the library but not fetched: only making a song again
# needs it, and it is the largest file.
NAMES = ("backing.m4a", "lead.m4a", "bvox.m4a", "lyrics.json", "video.mp4", "graphics.cdg", "original")
_cloud = {"at": 0.0, "songs": []}
_here = set()  # the songs this computer has, from the last look
_lock = threading.Lock()
_party = {}  # the address and key of OpenSing on this computer, from start()


def expires(token):
    """When a pass stops working, in seconds since 1970. 0 if it can't be read."""
    try:
        body = token.split(".")[1]
        return int(json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))["exp"])
    except (IndexError, KeyError, ValueError, TypeError):
        return 0


def saved():
    """(address, pass) from the keychain; ("", "") when the host hasn't signed in on this computer."""
    try:
        import keyring
        return keyring.get_password(KEYRING, "URL") or "", "".join(keyring.get_password(KEYRING, p) or "" for p in PARTS)
    except Exception:  # no keychain on this computer
        return "", ""


def status():
    """For Settings: the library's name and when the pass ends, or None with no library."""
    url, token = saved()
    return {"at": urlsplit(url).netloc, "until": expires(token)} if url else None


def ask(method, path, token=None, url=None, **more):
    """One request to the library. Without a pass that still works, or with an answer that isn't OK, it raises."""
    if not token:
        url, token = saved()
    if expires(token) < time.time():
        raise RuntimeError("signed out of the song library")
    # Access answers a pass it doesn't accept by sending the browser to its login page: that isn't followed.
    r = requests.request(method, url + path, headers={"Cookie": f"CF_Authorization={token}"}, allow_redirects=False, **more)
    if r.status_code in (301, 302, 303, 307, 401, 403):
        raise RuntimeError("the song library didn't accept this computer's sign-in")
    return r


def catalogue(fresh=60):
    """Every song in the library. Asked at most once a minute."""
    with _lock:
        if time.time() - _cloud["at"] > fresh:
            r = ask("GET", "/bananas", timeout=30)
            r.raise_for_status()
            _cloud.update(at=time.time(), songs=r.json())
        return _cloud["songs"]


def matches(songs, query, have=()):
    words = norm(query).split()
    hits = []
    for s in songs:
        text = norm(f"{s['title']} {s['artist']}").split()
        if words and s["id"] not in have and all(any(x.startswith(w) for x in text) for w in words):
            hits.append({"id": s["id"], "title": s["title"], "artist": s["artist"], "duration": s["duration"],
                         "kind": s["lyrics"] if s["lyrics"] in ("cdg", "video") else "audio"})
    return hits


def find(query, limit=20):
    """Songs in the library that this computer doesn't have, whose title or artist has every word of the query."""
    if not saved()[0]:
        return []
    try:
        return matches(catalogue(), query, _here)[:limit]
    except Exception as e:  # no internet, or signed out: the search carries on without the library
        logging.warning("Song library: %s", e)
        return []


def fetch(song, folder, progress):
    """If the library has this song, downloads its files into folder and returns what the helper reports when a song
    is made, plus "files": their names. Otherwise None, and the helper makes the song."""
    if not saved()[0]:
        return None
    try:
        entry = next((s for s in catalogue() if s["id"] == song), None)
    except Exception as e:
        logging.warning("Song library: %s", e)
        return None
    if not entry:
        return None
    progress("Taking it from the fruit bowl")
    names = [n for n in entry["files"] if n != "original"]
    for name in names:
        with ask("GET", f"/files/{song}/{name}", stream=True, timeout=120) as r:
            r.raise_for_status()
            with open(folder / name, "wb") as f:
                for block in r.iter_content(1 << 20):
                    f.write(block)
    _here.add(song)
    return {"title": entry["title"], "artist": entry["artist"], "duration": entry["duration"], "lyrics": entry["lyrics"],
            "stats": {"from": "library"}, "files": names}


def upload(s):
    """Sends one of this computer's songs to the library. It is listed there only once its files have arrived."""
    sent = []
    with tempfile.TemporaryDirectory() as tmp:
        for name in NAMES:
            r = requests.get(f"{_party['server']}/api/files/{s['id']}/{name}", headers=_party["auth"], stream=True, timeout=120)
            if r.status_code == 404:
                continue
            r.raise_for_status()
            path = Path(tmp) / name
            with open(path, "wb") as f:
                for block in r.iter_content(1 << 20):
                    f.write(block)
            with open(path, "rb") as f:  # from a file, so its size is sent first: the library's storage needs to know it
                up = ask("PUT", f"/files/{s['id']}/{name}", data=f, timeout=600)
            if up.status_code == 413 and name == "original":  # over Cloudflare's upload limit: the song works without it
                continue
            up.raise_for_status()
            sent.append(name)
    if not {"backing.m4a", "lyrics.json"} <= set(sent):
        raise RuntimeError("its files are incomplete on this computer")
    ask("PUT", f"/bananas/{s['id']}", timeout=60,
        json={k: s[k] for k in ("title", "artist", "duration", "lyrics")} | {"files": sent}).raise_for_status()


def sync():
    """One pass: uploads the songs the library doesn't have."""
    r = requests.get(f"{_party['server']}/api/songs", headers=_party["auth"], timeout=30)
    r.raise_for_status()
    local = r.json()
    _here.clear()
    _here.update(s["id"] for s in local)
    have = {s["id"] for s in catalogue(0)}
    for s in local:
        if s["id"] in have:
            continue
        try:
            upload(s)
            print(f"Song library: saved {s['title']}", flush=True)
        except Exception as e:  # one bad song doesn't stop the rest; it's tried again on the next pass
            logging.warning("Song library: couldn't save %s: %s", s["title"], e)
    _cloud["at"] = 0


def start(server, auth):
    """The helper calls this once. From then on, while signed in, this computer's songs are kept in the library."""
    _party.update(server=server, auth=auth)

    def keep_in_step():
        time.sleep(30)  # the helper is still starting
        while True:
            try:
                url, token = saved()
                if url and expires(token) > time.time():
                    sync()
            except Exception as e:
                logging.warning("Song library: %s", e)
            time.sleep(120)
    threading.Thread(target=keep_in_step, daemon=True).start()


def save():
    """The app sends the address and the pass on two lines, so the pass is never on a command line."""
    import keyring
    url, token = sys.stdin.readline().strip().rstrip("/"), sys.stdin.readline().strip()
    try:
        r = ask("GET", "/bananas", token, url, timeout=30)
        r.raise_for_status()
        songs = len(r.json())
    except Exception:
        return "There's no fruit bowl at that address. Check it and try again."
    keyring.set_password(KEYRING, "URL", url)
    for i, name in enumerate(PARTS):
        keyring.set_password(KEYRING, name, token[i * HALF:(i + 1) * HALF])
    print(f"The doorman knows you. The bowl has {songs} banana{'' if songs == 1 else 's'}.")


def sign_out():
    import keyring
    for name in ("URL", *PARTS):
        try:
            keyring.delete_password(KEYRING, name)
        except keyring.errors.PasswordDeleteError:
            pass
    print("Signed out.")


def check():
    body = base64.urlsafe_b64encode(json.dumps({"exp": 1900000000}).encode()).decode().rstrip("=")
    assert expires(f"x.{body}.y") == 1900000000 and expires("nonsense") == 0 and expires("") == 0
    songs = [{"id": "a", "title": "Dancing Queen", "artist": "ABBA", "duration": 230, "lyrics": "words"},
             {"id": "b", "title": "Waterloo", "artist": "ABBA", "duration": 160, "lyrics": "cdg"}]
    assert [s["id"] for s in matches(songs, "abba")] == ["a", "b"] and matches(songs, "abba", {"a"})[0]["kind"] == "cdg"
    assert [s["id"] for s in matches(songs, "danc que")] == ["a"] and matches(songs, "") == [] and matches(songs, "queen beatles") == []
    try:
        ask("GET", "/bananas", "expired", "https://library.invalid")
        raise AssertionError("an expired pass was used")
    except RuntimeError:
        pass
    print("cloud.py: ok")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(save() if "--save" in sys.argv else sign_out() if "--sign-out" in sys.argv else check())
