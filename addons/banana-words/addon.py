"""A file type that needs making: an audio file with its words in a .txt file of the same name next to it
("Artist - Song.mp3" and "Artist - Song.txt"), one line of the song per line. The add-on hands over the music and
the words, and OpenSing makes the song as it makes any other, but doesn't look the words up. A .txt with no music
next to it isn't listed. See docs/addons.md.

    python helper/addons.py try addons/banana-words read "C:/Music/Artist - Song.txt"
"""
MOST = 1_000_000  # characters of words read at most: far more than any song's


def setup(opensing):
    def music_for(path):
        """The audio file with the same name, in any case, of a kind the music folder takes (the kind it prefers, if
        there are several), or None."""
        # ponytail: one look through the folder per .txt; a folder with thousands of both is slow to list the first time.
        kinds = opensing.audio_types
        found = [p for p in path.parent.iterdir() if p.stem.lower() == path.stem.lower() and p.suffix.lower() in kinds and p.is_file()]
        return min(found, key=lambda p: (kinds.index(p.suffix.lower()), p.name), default=None)

    def about(path):
        music = music_for(path)  # one song with its music, under the music's name; False: not a song, not listed
        return {"music": str(music)} if music else False

    def read(path, folder, progress):
        music = music_for(path)
        if not music:
            raise opensing.Problem(f"There is no music next to {path.name}. It needs an audio file with the same name")
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            text = f.read(MOST + 1)
        if len(text) > MOST:
            raise opensing.Problem(f"{path.name} is too big for a song's words")
        words = [line.strip() for line in text.splitlines() if line.strip()]
        if not words:
            raise opensing.Problem(f"{path.name} has no words")
        return {"audio": str(music), "words": words}

    opensing.format([".txt"], read=read, name="music with .txt words", about=about)
