"""A file type that needs making: an audio file with its words in a .txt file of the same name next to it
("Artist - Song.mp3" and "Artist - Song.txt"), one line of the song per line. The add-on hands over the music and
the words, and OpenSing makes the song as it makes any other, but doesn't look the words up. See docs/addons.md.

    python helper/addons.py try addons/banana-words read "C:/Music/Artist - Song.txt"
"""
AUDIO = (".mp3", ".m4a", ".flac", ".wav", ".ogg", ".opus")


def setup(opensing):
    def read(path, folder, progress):
        music = next((path.with_suffix(ext) for ext in AUDIO if path.with_suffix(ext).is_file()), None)
        if not music:
            raise opensing.Problem(f"There is no music next to {path.name}. It needs an audio file with the same name")
        words = [line.strip() for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
        if not words:
            raise opensing.Problem(f"{path.name} has no words")
        return {"audio": str(music), "words": words}

    opensing.format([".txt"], read=read, name="music with .txt words")
