"""Banana peel: an example of a button on each saved song (song_button) that changes the song's names (update_song).

The host presses Peel on a song in Songs or Played and removed, and the skin that came with the video
it was made from is peeled off: "(Official Video)", "[Karaoke Version]", "(Lyrics)", "HD" on the title, and a
trailing " - Topic" on the artist. Only the host has the button.

Try it:  python helper/addons.py try addons/banana-peel song-button "title=Respect (Official Video) HD"
"""
import re

SKIN = r"official(?: music| lyric)? (?:video|audio)|official|lyrics?(?: video)?|karaoke(?: version)?|hd|hq|4k|audio|video|visuali[sz]er"
PEELS = [re.compile(rf"\s*[(\[]\s*(?:{SKIN})\s*[)\]]", re.I), re.compile(r"\s+(?:hd|hq|4k)\s*$", re.I), re.compile(r"\s+-\s+topic\s*$", re.I)]


def peeled(text):
    """text without its skin, peeled until none is left; text as it was if nothing would be left of it."""
    now = text
    while True:
        fresh = now
        for p in PEELS:
            fresh = p.sub("", fresh).strip()
        if fresh == now:
            return now or text
        now = fresh


def setup(opensing):
    def peel(song, guest):
        title, artist = peeled(song["title"]), peeled(song["artist"])
        if (title, artist) == (song["title"], song["artist"]):
            return "Nothing to peel."
        opensing.update_song(song["id"], title, artist)
        return f"Peeled: {title}" + (f", by {artist}" if artist != song["artist"] else "")

    opensing.song_button("Peel", peel)
