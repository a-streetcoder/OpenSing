"""Banana twins: an example of an add-on with a library of its own ("libraries" in addon.json, docs/addons.md).

It fingerprints each saved song's music (backing.m4a) with xxhash, a library OpenSing doesn't have: OpenSing installs
it for this add-on alone, from a ready-made build, and removes it with the add-on. Two songs with the same
fingerprint are the same recording saved twice. The files are read from OpenSing on this computer (opensing.server).

Try it:  python helper/libraries.py install addons/banana-twins   then   python helper/addons.py try addons/banana-twins card
"""
import requests
import xxhash

MOST = 300  # songs looked at, at most


def setup(opensing):
    def find(values, progress):
        if not opensing.server:
            raise opensing.Problem("OpenSing isn't running, so there are no songs to look at.")
        songs = requests.get(f"{opensing.server}/api/songs", headers=opensing.auth, timeout=30).json()[:MOST]
        seen, twins = {}, []
        for n, song in enumerate(songs, 1):
            progress(f"Peeling {n} of {len(songs)}", round(100 * n / max(1, len(songs))))
            h = xxhash.xxh3_64()
            with requests.get(f"{opensing.server}/api/files/{song['id']}/backing.m4a", headers=opensing.auth, stream=True, timeout=120) as r:
                if not r.ok:
                    continue  # no music file: not a song to compare
                for chunk in r.iter_content(1 << 16):
                    h.update(chunk)
            name = f"{song['title']} by {song['artist']}" if song.get("artist") else song["title"]
            if h.digest() in seen:
                twins.append(f"{seen[h.digest()]} and {name}")
            else:
                seen[h.digest()] = name
        if not twins:
            return f"No twins: {len(seen)} songs, each its own banana."
        return f"{len(twins)} {'pair' if len(twins) == 1 else 'pairs'} of twins: " + "; ".join(twins[:5]) + ("; and more." if len(twins) > 5 else ".")

    opensing.card(
        note="Looks for songs saved twice: the same music under two names. It reads each song's music, so it takes a moment with many songs.",
        actions=[{"name": "find", "label": "Find twins", "run": find, "primary": True}])
