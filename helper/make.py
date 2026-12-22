"""Turns a song into a karaoke song: audio -> vocals split off -> every word timed.

Run on one song:   python make.py VIDEO_ID   (needs the external search add-on, banana.py)
Run the checks:    python make.py --check
"""
import argparse
import contextlib
import errno
import functools
import importlib.util
import json
import logging
import os
import platform
import re
import statistics
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

HERE = Path(__file__).parent
# Songs being made, the models and temporary files. Installed, in the user's app data folder (runtime-paths.mjs), so
# an update or uninstall leaves them; otherwise here.
DATA = Path(os.environ["OPENSING_DATA"]) / "helper" if os.environ.get("OPENSING_DATA") else HERE
WORK = DATA / "work"
MODELS = DATA / "models"
TMP = DATA / ".tmp"
# Which generation of song making this is. Raise it when songs made now are worth more than the ones made before (a
# better model, a backing-vocals track, better timing): songs with a lower number, or none, are then shown as made the
# old way, with Make again beside them. 1: the first releases. 2: since 0.2, with the backing-vocals track.
MAKER = 2
KARAOKE = "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt"  # takes out the lead, keeps backing vocals
VOCALS = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"  # takes out every voice
OVERLAP = 2  # how many times each moment is processed. 4 is the karaoke model's own setting, but takes about twice as long
LIGHT = "vocals_mel_band_roformer.ckpt"  # takes out every voice in about half the time (MIT); for Fast and Ultra fast
# How songs are made (#83, #91): the every-voice model, how many times each moment is processed, and the crossfade at
# the joins (seconds) when it is processed once. The lead model is the same in every mode, at the same settings.
# Shown as High quality, Standard and Fast since 0.2.7 (admin.html MODES); the ids stay as songs and settings know them.
MODES = {"standard": (VOCALS, OVERLAP, 0), "fast": (LIGHT, OVERLAP, 0), "ultra": (LIGHT, 1, 1.0)}
# Standard on a Mac with Apple silicon runs the MLX port of the same models (#92): about 30% faster, the same backing
# track. Its packages start at macOS 14. PyTorch everywhere else, and for any song MLX fails on.
MLX = sys.platform == "darwin" and platform.machine() == "arm64" and int(platform.mac_ver()[0].split(".")[0] or 0) >= 14
MLX_STEP = 4  # seconds from one 8 s chunk to the next: each moment twice, as OVERLAP
VOICEPRINT = (  # tells two singers apart (WeSpeaker ResNet34, CC BY 4.0): fixed version, SHA-256
    "https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM/resolve/"
    "f0c48c298fd835726c27956a5d617bad7115627e/voxceleb_resnet34_LM.onnx",
    "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068")
# Finds where two people sing together. It has no licence, so it's only for personal use: don't share its files or put
# them in a public app. They're downloaded, not kept with our code. One fixed version, and a SHA-256 for each file.
UNMIXX = "https://raw.githubusercontent.com/jihoojung0106/unmixx/8e750521b5942f4717656cac86a23cf0bd90dea5/"
UNMIXX_FILES = {
    "look2hear/models/unmixx_model.py": "225c7a9e2ebb63cfe42be9737fa32fe86426bf0455f04aeb7cfb947281b9403b",
    "look2hear/models/layers/activations.py": "bc3707fd81e8783007b1dfe7fd23f9cdde5fc5c087028a62e7c1415e70d3cfc1",
    "look2hear/models/layers/normalizations.py": "5d8305d3b45afde0ff635fd7ebd3fa31a92ff6047ed610a19b9090896cba73b9",
    "ckpt/best.ckpt": "edd8bd0782f85ebb8a6b26bec47808b3130d15c2ccd49c741d2ff5983cb6c359",
}
UNMIXX_RATE = 24000
MAX_SECONDS = 10 * 60
TIMING = 2  # saved with each song's lyrics. Raise it when timing improves, and the helper rechecks songs marked "check"
# Saved in each song's stats as "audio", with the models that made it. Raise it when a model or the separation changes,
# so songs made before can be offered to be made again.
AUDIO = 2
VIDEO_ID = re.compile(r"[\w-]{11}", re.ASCII)


@functools.cache
def english():
    try:
        return json.loads((Path(__file__).parent.parent / "public/i18n/en.json").read_text(encoding="utf-8"))
    except OSError:  # on Modal, which only has this file
        return {}


FAR = "opensing-said:"  # before a sentence sent as its key and values, so no add-on's own text is taken for one


class Said(str):
    """One of OpenSing's own sentences: a key of public/i18n/en.json with its values, so each page can say it in its
    reader's language (wire). As text it is in English, for the log and for add-ons. Without that file it is the key and
    values as JSON (FAR), which wire reads too: so a song made on Modal says what happens in every language as well."""

    def __new__(cls, code, **values):
        said = {"code": code, **values}
        text = english()[code]["text"] if english() else None
        fill = lambda m: f"{values[m[1]]:,}" if isinstance(values[m[1]], int) else str(values[m[1]])
        self = super().__new__(cls, FAR + json.dumps(said) if text is None else re.sub(r"\{(\w+)\}", fill, text))
        self.wire = said
        return self

    def __reduce__(self):  # to another computer or program it goes as its text
        return str, (str(self),)


class Theirs(Said):
    """A text of an add-on's own i18n/ folder (addons.py, Addon.text): sent with its English, so a page always has words
    for it. given: the key and values, for the add-on's own program (supervisor.py)."""

    def __new__(cls, addon, key, en, /, **values):
        self = str.__new__(cls, plain(en, values))
        self.wire = {"code": f"addon.{addon}.{key}", "en": en, **values}
        self.given = [key, values]
        return self


def plain(text, values):
    """An English text with its values, for the log: names and simple plurals ({n, plural, one {# vote} other {# votes}})."""
    def form(m):
        n = values.get(m[1])
        forms = dict(re.findall(r"(=\d+|\w+)\s*\{((?:[^{}]|\{\w+\})*)\}", m[2]))
        return forms.get(f"={n}", forms.get("one" if n == 1 else "other", forms.get("other", ""))).replace("#", f"{n:,}" if isinstance(n, (int, float)) else str(n))
    text = re.sub(r"\{(\w+),\s*plural,((?:\s*(?:=\d+|\w+)\s*\{(?:[^{}]|\{\w+\})*\})+)\s*\}", form, text)
    fill = lambda m: m[0] if m[1] not in values else f"{values[m[1]]:,}" if isinstance(values[m[1]], (int, float)) else str(values[m[1]])
    return re.sub(r"\{(\w+)\}", fill, text).replace("''", "'")


def sent(text):
    """An add-on's answer printed for the app: a text of its i18n/ folder as its key, English and values (app/words.mjs)."""
    return FAR + json.dumps(text.wire) if isinstance(text, Theirs) else text


def words(x):
    """A message for the party, with each text of an add-on's i18n/ folder in it as its key, English and values."""
    if isinstance(x, Theirs):
        return x.wire
    if isinstance(x, dict):
        return {k: words(v) for k, v in x.items()}
    return [words(v) for v in x] if isinstance(x, (list, tuple)) else x


def wire(text):
    """What the party is sent for words: a key with its values, or an add-on's text as it is. An error's are its own."""
    if isinstance(text, Exception):
        text = next((x for x in text.args[:1] if isinstance(x, Said)), str(text))
    if isinstance(text, Said):
        return {k: wire(v) if isinstance(v, Said) else v for k, v in text.wire.items()}
    text = str(text)
    if text.startswith(FAR):
        with contextlib.suppress(ValueError):
            return json.loads(text[len(FAR):])
    return text


def in_english(wired):
    """What wire gave, as text for the log."""
    if not isinstance(wired, dict):
        return wired
    values = {k: in_english(v) for k, v in wired.items() if k not in ("code", "en")}
    return plain(wired["en"], values) if "en" in wired else Said(wired["code"], **values)  # en: an add-on's own text


class SongError(Exception):
    """A problem the host can understand. The text is shown on screen."""


# ---------- song details (from a banana or an uploaded file) ----------

def artists_of(info):
    """Each credited artist once, without the web addresses some tracks list as artists."""
    return list(dict.fromkeys(a for a in info.get("artists") or [info.get("artist") or ""] if a and "://" not in a))


def credits(info):
    """(artist names, main artist)"""
    artists = artists_of(info)
    return ", ".join(artists), artists[0] if artists else ""


def singers_of(info):
    """The credited artists, without those who clearly aren't another singer. Anyone else counts, because missing a
    second singer leaves their voice in the music."""
    roles = {}
    for role, people in re.findall(r"^([^:\n]+): (.+)$", info.get("description") or "", re.M):
        roles.setdefault(norm(people), []).append(role)
    names = []
    for a in artists_of(info):
        # Some tracks put every singer in one name. One act can have commas too, such as "Earth, Wind & Fire",
        # and so can one person, such as "Ray Parker, Jr.".
        names += [a] if re.search(r"&|\band\b|, the\b", a, re.I) else re.split(r", (?!(?:jr|sr|ii|iii)\.?(?:,|$))", a, flags=re.I)
    keys = [norm(name) for name in names]
    singers = []
    for key in keys:
        mine = roles.get(key, [])
        studio = key == "disney" or re.search(r"\b(cast|chorus|choir|ensemble|company|orchestra|coro|cori|students|motion picture)\b", key)
        behind = singers and mine and all(re.fullmatch(r"(\w+ )?(producer|engineer)", r.strip(), re.I) for r in mine)
        again = any(f"{key} ".startswith(f"{s} ") or f"{s} ".startswith(f"{key} ") for s in singers)  # such as a short and a full name
        if key and not (studio or behind or again or joined(key, keys)):
            singers.append(key)
    return singers


def joined(key, keys):
    """Whether a one-word name is other names in the same credit run together, such as "MinaCelentano" next to
    "Adriano Celentano" and "Mina"."""
    words = {w for k in keys if k != key for w in k.split()}
    return " " not in key and bool(words) and bool(re.fullmatch(f"(?:{'|'.join(map(re.escape, words))}){{2,}}", key))


def tagged(artist):
    """A music-folder file's artist tag, such as "RAYE feat. Al Green", as credits: it has nothing else to go by."""
    return {"artist": re.sub(r"\s+[(\[]?(?:feat|ft|featuring)\.?\s+", ", ", artist, flags=re.I).strip("()[] ")}


def is_duet(info):
    """Exactly two credited singers: three or more is a group number, and two colours can't be right for it. Known
    before the voices are separated, unlike who sings each line."""
    return len(singers_of(info)) == 2


def credits_from(got):
    """An add-on's credits step's answer, cleaned: only the "title", "artist" and "singers" it gave, {} for None.
    The title and artist are cut as the server cuts a saved song's (names() in the Worker); singers are up to 10
    names of up to 60 characters. Raises ValueError for an answer that can't be used."""
    if got is None:
        return {}
    if not isinstance(got, dict):
        raise ValueError(f"it returned {type(got).__name__}, not a dict or None")
    out = {}
    for key, most in (("title", 150), ("artist", 100)):
        if key in got:
            if not isinstance(got[key], str):
                raise ValueError(f"{key} must be text")
            out[key] = " ".join(got[key].split())[:most]
    if out.get("title") == "":
        raise ValueError("the title is empty")
    if "singers" in got:
        if not isinstance(got["singers"], (list, tuple)) or not all(isinstance(x, str) for x in got["singers"]):
            raise ValueError("singers must be a list of names")
        out["singers"] = list(dict.fromkeys(x for x in (" ".join(x.split())[:60] for x in got["singers"]) if x))[:10]
    return out


def how_many(singers, credited):
    """How many sing: a credits step's singers as it gave them (each once, whatever the case), or else OpenSing's
    reading of the credits."""
    return len({norm(x) for x in singers} - {""}) if singers is not None else len(singers_of(credited))


# ---------- audio ----------

def ffmpeg(*args):
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode:
        logging.error("ffmpeg: %s", r.stderr[-800:])
        raise SongError(Said("song.audio"))


_separator = {"name": None, "sep": None}  # name: the model and its settings


_halved = set()  # (file, size, mtime, recorded sha) checked this run, as audio-separator keeps its own


def halved(models, f):
    """Before each load of a model (f: its entry in firstrun.FILES): whether it's the file firstrun.py saved at half
    precision (shrink, #133), from the version FILES names, with the size and SHA-256 recorded then. One that doesn't
    match is deleted, so it's downloaded again: by audio-separator, MLX or torchaudio when they load it, or by setup.
    False, and nothing deleted, for a file at full size (each library checks it as before), one of an older version
    (setup replaces it at the next start), or one recorded at half size before its own checksum was (#137; firstrun.py
    adds it at the next start)."""
    import hashlib
    p = models / f[0]
    try:
        rec = json.loads((models / "downloaded.json").read_text(encoding="utf-8")).get(f[0], "")
        if not isinstance(rec, str) or not rec.startswith("fp16:") or not p.is_file():
            return False
        rec, stat = rec.split(":"), p.stat()
        if rec[1] != f[3] or len(rec) == 3 or stat.st_size == f[2]:
            return False  # an older version, which setup downloads again, or as said above
        if (key := (str(p), stat.st_size, stat.st_mtime_ns, rec[-1])) in _halved:
            return True
        if len(rec) == 4 and stat.st_size == int(rec[2]):
            digest = hashlib.sha256()
            with open(p, "rb") as file:
                for block in iter(lambda: file.read(1 << 20), b""):
                    digest.update(block)
            if digest.hexdigest() == rec[3]:
                _halved.add(key)
                return True
    except (OSError, ValueError):
        return False
    logging.warning("%s isn't the model OpenSing saved at half size, so it's downloaded again", f[0])
    try:
        p.unlink()
    except OSError as e:  # in use on Windows: never loaded as it is
        raise SongError(Said("song.modelDamaged")) from e
    return False


def half(name):
    """halved() for a model in MODELS by its name there (checkpoints/model.pt for word timing)."""
    from firstrun import FILES  # the version of each model OpenSing downloads
    f = next((f for f in FILES if f[0] == name), None)
    return bool(f) and halved(MODELS, f)


def separate(wav, model, folder, overlap=OVERLAP, fade=0):
    """Writes vocals.wav in folder. overlap: how many times each moment is processed; with 1, fade is the crossfade at
    the joins, in seconds. The model stays loaded, with its settings, for the next song."""
    import torch
    from audio_separator.separator import Separator
    compiled = gpu() == "mps"  # 16 to 29% faster on the Mac with the same output; nothing gained with CUDA (#83)
    if _separator["name"] != (model, overlap, fade, compiled):
        _separator.update(name=None, sep=None)
        free_gpu()
        # normalization 1.0: don't change the stem's volume, because we subtract it from the song.
        sep = Separator(log_level=logging.WARNING, model_file_dir=str(MODELS), output_dir=str(folder),
                        output_format="WAV", output_single_stem="Vocals", normalization_threshold=1.0,
                        use_autocast=True, use_torch_compile=compiled,
                        mdxc_params={"segment_size": 256, "override_model_segment_size": False, "batch_size": 1,
                                     "overlap": overlap, "pitch_shift": 0})
        if gpu() != "cuda" and sep.torch_device.type == "cuda":
            # audio_separator goes by torch.cuda.is_available() alone, so on a card this torch has no kernels for it
            # would fail the first split. It takes the device from this, so put it where the rest of the helper goes.
            sep.torch_device = torch.device("cpu")
        ok, verify = half(model), sep.verify_model_file_checksum  # its own checksum in place of the library's
        sep.verify_model_file_checksum = lambda path, filename=None: (ok and Path(path).name == model) or verify(path, filename)
        sep.load_model(model_filename=model)
        if overlap == 1 and fade:  # each moment once; the library's own windowed overlap-add fades the chunks together
            starts = sep.model_instance._roformer_chunk_starts
            sep.model_instance._roformer_chunk_starts = lambda n, chunk, _step: starts(n, chunk, chunk - int(fade * 44100))
        _separator.update(name=(model, overlap, fade, compiled), sep=sep)
    sep = _separator["sep"]
    sep.output_dir = str(folder)
    if sep.model_instance:
        sep.model_instance.output_dir = str(folder)
    sep.separate(str(wav), custom_output_names={"Vocals": "vocals", "vocals": "vocals"})


def has_kernels(capability, archs):
    """Whether a build of torch that lists these kernels can run this card at all. torch.cuda.is_available() says yes
    for cards it has none for: the CUDA 12.6 build we ship starts at Pascal (sm_61) and stops at Hopper (sm_90), so
    Maxwell (sm_52) and Blackwell (sm_100, sm_120) cards fail the first tensor with "CUDA error: no kernel image is
    available for execution on the device". Kernels of a lower small version of their own major version run too
    (sm_50 on a sm_52 card), and PTX runs on anything not older than it."""
    if not archs:  # a build that doesn't say what it has: nothing to go by, so trust it, as before
        return True
    for arch in archs:
        kind, _, digits = arch.partition("_")
        suffix = digits[-1:] if digits[-1:].isalpha() else ""
        only = suffix == "a"  # sm_90a: made for that exact card; sm_100f: for its family, like a plain sm_100
        digits = digits[:-1] if suffix else digits
        if len(digits) < 2 or not digits.isdigit():  # sm_52, sm_120, compute_52, or it's not one of them
            continue
        built = int(digits[:-1]), int(digits[-1])  # the last digit is the small version: sm_120 is 12.0
        if only:
            if built == capability:
                return True
            continue
        if (kind == "sm" or suffix == "f") and built <= capability and built[0] == capability[0]:
            return True
        if kind == "compute" and built <= capability:
            return True
    return False


_told = set()  # the cards the log has already complained about, so it complains once a run


def gpu():
    """NVIDIA first, then Apple's GPU (Metal), then the processor."""
    import torch
    if torch.cuda.is_available():
        capability, archs = torch.cuda.get_device_capability(), torch.cuda.get_arch_list()
        if torch.version.hip or has_kernels(capability, archs):  # an AMD build lists gfx targets: trust it, as before
            return "cuda"
        card = "sm_%d%d" % capability
        if card not in _told:
            _told.add(card)
            logging.warning("%s needs %s kernels and this build of torch has %s, so songs are made on the processor: "
                            "hours for each of them. A torch build with %s kernels takes minutes.",
                            torch.cuda.get_device_name(), card, ", ".join(archs) or "none", card)
    return "mps" if torch.backends.mps.is_available() else "cpu"


def free_gpu():
    import gc
    import torch
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    elif torch.backends.mps.is_available():
        torch.mps.empty_cache()


def settings(mode, duet=False):
    """The settings for each model in a mode: {"voices": (model, overlap, fade), "lead": (...)}. A duet keeps the
    lead model's double pass in Ultra fast: processed once, the two singers drift apart in the guide vocal (#83)."""
    model, overlap, fade = MODES[mode]
    return {"voices": (model, overlap, fade), "lead": (KARAOKE, OVERLAP, 0) if duet else (KARAOKE, overlap, fade)}


@contextlib.contextmanager
def making(wait=True, lock=None):
    """Held while OpenSing's own models separate a song, and while firstrun.py frees a mode's models (#133), so neither
    happens during the other. A lock on a file: it goes with the process that held it, even one that crashed. wait=False
    raises BlockingIOError when it's held, and OSError when it can't be taken at all (making carries on without it)."""
    f = None
    try:
        lock = Path(lock or DATA / "making.lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        f = open(lock, "a+b")
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if e.errno not in LOCKED:
                    raise
                if not wait:
                    raise BlockingIOError("held") from None
                time.sleep(.2)  # freeing takes a moment
    except OSError as e:
        if f:
            f.close()
        if not wait:
            raise
        logging.warning("Making this song without the lock that keeps its models from being freed meanwhile: %s", e)
        f = None
    try:
        yield
    finally:
        if f:
            if sys.platform == "win32":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            f.close()


# What a lock someone else holds says: msvcrt's EACCES or EDEADLOCK, flock's EAGAIN (EWOULDBLOCK)
LOCKED = {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, getattr(errno, "EDEADLOCK", errno.EDEADLK)}


def chosen(mode, exact=False):
    """The mode a song is made in: the one asked for if its models are here, else one that is, Standard first. A new
    install has only Fast's, and a mode whose download failed or hasn't finished leaves the one before in use (#93).
    exact (a Make again, which asked for this way): SongError rather than another, as its models were freed (#133)."""
    mode = mode if mode in MODES else "standard"
    here = [m for m in (mode, *MODES)  # each model with its settings file: without it, the library would download it
            if (MODELS / MODES[m][0]).is_file() and (MODELS / MODES[m][0]).with_suffix(".yaml").is_file()]
    if exact and here[:1] != [mode]:
        raise SongError(Said(f"song.noModel.{mode}"))
    return here[0] if here else mode


# Runs the MLX separator's command line, and stops it when the helper stops: quitting OpenSing ends only the helper.
MLX_RUN = """import os, runpy, sys, threading, time
parent = int(os.environ["OPENSING_MLX_PARENT"])
def watch():
    while os.getppid() == parent:
        time.sleep(2)
    os._exit(1)
threading.Thread(target=watch, daemon=True).start()
from mlx_audio_separator.separator.models.roformer import loader  # models kept at half precision (#133) back to
load = loader._load_state_dict  # float32, so MLX computes in float32 as before: only the storage changes
loader._load_state_dict = lambda path: {k: v.float() if v.is_floating_point() else v for k, v in load(path).items()}
sys.argv[0] = "mlx-audio-separator"
runpy.run_module("mlx_audio_separator.utils.cli", run_name="__main__")"""


def mlx(*args):
    """The MLX separator, in a process of its own, so a crash or its memory goes with it. Only our models folder: with
    every file there, it goes online for nothing. Raises with its last words."""
    r = subprocess.run([sys.executable, "-c", MLX_RUN, "--model_file_dir", str(MODELS), *map(str, args)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**os.environ, "OPENSING_MLX_PARENT": str(os.getpid())})
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[-500:] or f"stopped with code {r.returncode}")


def mlx_models(wav, folder, progress):
    """two_models for High quality (id standard), with MLX. It converts each model to its format in memory, in seconds,
    rather than keep a 1.5 GB copy of both (#136)."""
    import numpy as np
    import soundfile as sf
    mix = sf.info(str(wav))
    _separator.update(name=None, sep=None)  # PyTorch's model would only take memory from it
    free_gpu()
    for model, text in ((VOCALS, Said("making.voices")), (KARAOKE, Said("making.lead"))):
        progress(text)
        half(model)  # at half size, checked, as separate() does
        out = folder / "mlx"
        mlx(wav, "-m", model, "--output_dir", out, "--output_format", "WAV", "--single_stem", "Vocals",
            "--normalization", "1.0", "--mdxc_overlap", MLX_STEP)
        found = list(out.glob("*.wav"))
        if len(found) != 1:
            raise RuntimeError(f"it wrote {len(found)} vocal tracks")
        out_audio, rate = sf.read(found[0], dtype="float32", always_2d=True)
        if (rate != mix.samplerate or abs(len(out_audio) - mix.frames) > rate // 10
                or out_audio.shape[1] != mix.channels or not np.isfinite(out_audio).all()):
            raise RuntimeError("its vocal track came back at the wrong rate, length or channels, or broken")
        found[0].replace(folder / ("voices.wav" if model == VOCALS else "lead.wav"))


# ponytail: make() takes making() around this, so an add-on calling two_models directly runs outside it; none does.
def two_models(wav, folder, progress, mode="standard", duet=False):
    """OpenSing's own separation step: voices.wav (every voice), then lead.wav (the lead singer), a model each."""
    if mode == "standard" and MLX and importlib.util.find_spec("mlx_audio_separator"):
        try:
            return mlx_models(wav, folder, progress)
        except Exception as e:  # the whole song again, so its tracks come from one kind of separation
            logging.warning("The Apple-chip separation failed, so this song is made with PyTorch: %s", e)
    use = settings(mode, duet)
    progress(Said("making.voices"))
    model, overlap, fade = use["voices"]
    separate(wav, model, folder, overlap, fade)
    (folder / "vocals.wav").replace(folder / "voices.wav")
    progress(Said("making.lead"))
    model, overlap, fade = use["lead"]
    separate(wav, model, folder, overlap, fade)
    (folder / "vocals.wav").replace(folder / "lead.wav")


def split(wav, folder, progress, step=two_models):
    """Writes backing.wav (only music), lead.wav (the lead singer) and bvox.wav (backing vocals: the other voices),
    which together add up to the original, and voices.wav (every voice) for timing a duet and telling its singers apart.

    step(wav, folder, progress) is the separation itself: it writes voices.wav, and lead.wav if it can tell the lead
    from the other voices (without it, every voice is the lead and there is no bvox.wav). It works in a folder of its
    own, so whatever else it leaves there is not kept. The rest is worked out here from those, checked, at one shared
    volume."""
    import shutil
    import tempfile
    import numpy as np
    import soundfile as sf
    mix, rate = sf.read(wav, dtype="float32", always_2d=True)
    for name in ("backing.wav", "lead.wav", "bvox.wav", "voices.wav"):
        (folder / name).unlink(missing_ok=True)
    work = Path(tempfile.mkdtemp(prefix="separate-", dir=folder))   # a new one each time: an old one may be locked
    try:
        step(wav, work, progress)

        def stem(name):
            out, out_rate = sf.read(work / name, dtype="float32", always_2d=True)
            if out_rate != rate:
                raise SongError(Said("song.vocalRate"))
            if abs(len(mix) - len(out)) > rate // 10:
                raise SongError(Said("song.vocalLength"))
            if out.shape[1] not in (1, mix.shape[1]) or not np.isfinite(out).all():
                raise SongError(Said("song.vocalBroken"))
            return np.broadcast_to(out, (len(out), mix.shape[1])) if out.shape[1] == 1 else out

        if not (work / "voices.wav").is_file():
            raise SongError(Said("song.noVoices"))
        voices = stem("voices.wav")
        lead = stem("lead.wav") if (work / "lead.wav").is_file() else None
    finally:
        shutil.rmtree(work, ignore_errors=True)
    n = min(len(mix), len(voices), len(voices if lead is None else lead))
    mix, voices = mix[:n], voices[:n]
    tracks = {"backing": mix - voices, "lead": voices if lead is None else lead[:n], "voices": voices}
    if lead is not None:
        tracks["bvox"] = voices - lead[:n]
    # One shared gain keeps the tracks in balance and stops clipping.
    gain = 0.98 / max(0.98, *(float(np.abs(t).max()) for t in tracks.values()))
    for name, t in tracks.items():
        sf.write(folder / f"{name}.wav", t * gain, rate, subtype="FLOAT")
    return n / rate


def encode(wav, m4a):
    """A track as songs keep it: AAC at 192 kbit/s, ready to stream. Also an add-on's effect on one song (helper.py)."""
    ffmpeg("-i", wav, "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", m4a)


def edit_tracks(step, tracks, song, progress, work):
    """An add-on's tracks step: step(tracks, song, progress) edits copies of the tracks ({name: path to a WAV}), made
    in the folder work, in place. Returns ({name: path of its copy}, its note) if every entry in work is a regular
    file and each copy is still there, readable, at the same rate and channels, within 10 ms of its length, with no
    NaN or infinity and no sample past 4.0; else raises. The tracks themselves are never changed. The note is the
    step's answer if it is text, else None."""
    import shutil
    import stat
    import numpy as np
    import soundfile as sf
    copies = {name: Path(shutil.copyfile(path, work / path.name)) for name, path in tracks.items()}
    note = step(dict(copies), song, progress)
    for entry in work.iterdir():  # no links or junctions: what is encoded must be the copy itself
        if not stat.S_ISREG(os.lstat(entry).st_mode):
            raise SongError(Said("song.notPlain", file=entry.name))
    for name, path in tracks.items():
        was, now = sf.info(str(path)), sf.info(str(copies[name]))  # raises for a file that is gone or unreadable
        if (now.samplerate, now.channels) != (was.samplerate, was.channels) or abs(now.frames - was.frames) > was.samplerate // 100:
            raise SongError(Said("song.trackShape", track=name))
        for b in sf.blocks(str(copies[name]), blocksize=1 << 18, dtype="float32"):
            if not np.isfinite(b).all() or (b.size and np.abs(b).max() > 4.0):  # far too loud breaks the encoder
                raise SongError(Said("song.trackBroken", track=name))
    return copies, note if isinstance(note, str) else None


def singers_in_lead(lead, bvox, rate, lines, margin=6):
    """In a duet, the singer sliders turn the lead track up and down line by line. That only works if the karaoke model
    kept both singers in the lead. It's checked on each singer's own lines: their voice must be at least margin dB
    louder in the lead than in the backing vocals."""
    import numpy as np

    def db(x):
        return 20 * float(np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9))

    for who in (0, 1):
        spans = [(int(l["t"] * rate), int(l["e"] * rate)) for l in lines if l.get("who") == who]
        if spans and db(np.concatenate([lead[a:b] for a, b in spans])) - db(np.concatenate([bvox[a:b] for a, b in spans])) < margin:
            return False
    return True


# ---------- finding lyrics ----------

def norm(text):
    text = unicodedata.normalize("NFKD", text).casefold()
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w]+", " ", text.replace("'", "").replace("’", "")).split())


def tidy(title):
    """Removes extras such as (Official Video) from a banana's title, but keeps (Live)."""
    junk = r"official|video|lyrics?|audio|hd|hq|4k|remaster(ed)?|m/?v|visuali[sz]er|explicit|clip|testo"
    title = re.sub(rf"[(\[【][^)\]】]*\b({junk})\b[^)\]】]*[)\]】]", " ", title, flags=re.I)
    return " ".join(title.split("|")[0].split())


def song_name(hit):
    """LRCLIB's song name, without the artist before or after it ("Adele - ..." or "... - Bon Jovi")."""
    name, artist = hit["trackName"].strip(), re.escape(hit["artistName"].strip())
    return re.sub(rf"^{artist}\s*[-–—:]\s*(?=\S)|(?<=\S)\s+[-–—]\s*{artist}$", "", name, flags=re.I)


def first_artist(names):
    return norm(re.split(r",|&|/| feat| ft\.? | x ", names, flags=re.I)[0])


def clean_names(title, channel, track, artist, hit, artists):
    """The song and artist to show. Anyone can edit LRCLIB, so its names are only a fallback.

    artists: the artist named in every matching LRCLIB result. They vote on which side of "A - B" is the artist.
    """
    channel = re.sub(r"( - Topic|VEVO| Official)$", "", channel).strip()
    text = tidy(title)
    if hit and norm(song_name(hit)) == norm(hit["artistName"]):
        hit = None  # the song name was also entered as the artist, so it can't help with the names
    parts = re.split(r"\s+[-–—]\s+", text, maxsplit=1)
    if track and artist:
        song, singer = tidy(track), artist
    else:
        song = singer = None
        if len(parts) == 2:
            left, right = map(first_artist, parts)
            votes = [first_artist(a) for a in artists]
            if first_artist(channel) in (left, right):
                swap = first_artist(channel) == right
            else:
                swap = votes.count(right) > votes.count(left)
            # If nobody recognises either side, it may be "Song - Live at ...", so trust the LRCLIB match instead.
            if not hit or first_artist(channel) in (left, right) or left in votes or right in votes:
                singer, song = reversed(parts) if swap else parts
        elif channel and text.casefold().startswith(channel.casefold() + " "):
            singer, song = channel, text[len(channel):]
        if not song:
            song, singer = (song_name(hit), hit["artistName"]) if hit else (text, channel)
    song = re.sub(r"\s*[(\[]from\b[^)\]]*[)\]]|\s+-\s+from\b.*$|\s+M/?V$", "", song, flags=re.I)
    song = re.sub(r"\s*\([^()A-Za-z0-9]+\)", "", song)  # the name again in another alphabet
    guest = re.search(r"\s+[(\[]?(?:ft|feat|featuring)\b\.?\s+([^()\[\]]+)[)\]]?", song, re.I)
    if guest:
        song = song[:guest.start()] + song[guest.end():]
        if norm(guest[1]) not in norm(singer):
            singer = f"{singer} ft. {guest[1].strip()}"
    song = re.sub(r"(?<=\S)\(", " (", song).replace("  (", " (")
    return song.strip() or text, singer.strip()


def latin_share(lyrics):
    """How much of the lyrics is in European letters, from 0 to 1."""
    letters = [c for c in re.sub(r"\[[^\]]*\]", "", lyrics) if c.isalpha()]
    return sum(unicodedata.name(c, "").startswith("LATIN") for c in letters) / len(letters) if letters else 0


def rank(hit, title, channel, duration):
    """How well an LRCLIB result matches a video, or None if it's a different song."""
    text = f" {norm(title)} {norm(channel)} "
    if not hit.get("trackName") or not hit.get("artistName"):
        return None
    name, artist = norm(song_name(hit)), norm(hit["artistName"])
    if name == artist and re.search(r"\s[-–—]\s", hit["trackName"]):
        return None  # a badly filled-in entry with "Song - Artist" in both fields
    if not name or not artist or f" {name} " not in text or hit.get("instrumental"):
        return None
    squashed = text.replace(" ", "")
    first = first_artist(hit["artistName"])
    known = artist.replace(" ", "") in squashed or (first and first.replace(" ", "") in squashed)
    if not known or not (hit.get("syncedLyrics") or hit.get("plainLyrics")):
        return None
    latin = latin_share(hit.get("syncedLyrics") or hit["plainLyrics"])
    if latin < 0.8:
        return None  # e.g. Gangnam Style in Korean: use a version people can read and sing
    # Timed lyrics within 2 seconds of our length come first, because they're most likely for this recording.
    # Then longer names ("Song (Live)" beats "Song" for a live upload), European letters, timed lyrics and length.
    timed, gap = bool(hit.get("syncedLyrics")), abs((hit.get("duration") or 0) - duration)
    return (timed and gap <= 2, len(name), latin == 1, timed, -gap)


def ask_lrclib(path, **params):
    """Asks LRCLIB. Returns its answer, or an empty list if it has no such song."""
    import requests
    try:
        r = requests.get(f"https://lrclib.net/api/{path}", params=params, timeout=20,
                         headers={"User-Agent": "karaoke-helper/0.1"})
        if r.status_code == 404:
            return []
        r.raise_for_status()
        return r.json()
    except (requests.RequestException, ValueError) as e:
        logging.warning("LRCLIB: %s", e)
        # Don't save a song without lyrics just because the lyrics site was down.
        raise SongError(Said("song.lyricsSite")) from e


def exact_lyrics(info):
    """LRCLIB's timed lyrics for this song, artist, album and length (the lookup LRCGET uses), or None."""
    hit = ask_lrclib("get", track_name=info["track"], artist_name=credits(info)[1], album_name=info["album"],
                     duration=info["duration"])
    fits = hit and hit.get("syncedLyrics") and abs((hit.get("duration") or 0) - info["duration"]) <= 2
    return hit if fits and latin_share(hit["syncedLyrics"]) >= 0.8 else None


def find_lyrics(title, channel, duration):
    """The best LRCLIB match (or None), and the artist named in every match."""
    wanted = tidy(title)
    song, singer = clean_names(title, channel, None, None, None, [])
    tries = [{"q": wanted}, {"q": f"{wanted} {re.sub(r'( - Topic|VEVO)$', '', channel)}"}]
    parts = re.split(r"\s+[-–—]\s+", wanted, maxsplit=1)
    if len(parts) == 2:
        tries += [{"artist_name": parts[0], "track_name": parts[1]}, {"artist_name": parts[1], "track_name": parts[0]}]
    tries += [{"q": f"{singer} {song}"}, {"q": song}]
    best, failed = None, None
    for params in tries:
        try:
            hits = ask_lrclib("search", **params)
        except SongError as e:
            failed = e
            continue
        scored = [(s, i) for i, h in enumerate(hits) if (s := rank(h, wanted, channel, duration))]
        if scored and (best is None or max(scored)[0] > best[0]):
            best = (max(scored)[0], hits[max(scored)[1]], [
                hits[i]["artistName"] for _, i in scored if norm(song_name(hits[i])) != norm(hits[i]["artistName"])])
        if best and best[0][0]:
            break  # timed lyrics of the right length, so stop looking
    if failed and not best:
        raise failed
    return best[1:] if best else (None, [])


OWN_LYRICS = None  # the helper sets this: a function that asks the add-ons for a song's words (addons.py)


def own_entry(text, wanted, duration):
    """Words this computer already has (an add-on's), timed the LRC way or not, in the shape of an LRCLIB entry."""
    timed = bool(re.search(r"^\s*\[\d+:\d", text, re.M))
    return {"own": True, "syncedLyrics": text if timed else None, "plainLyrics": text, "trackName": wanted[0], "artistName": wanted[1],
            "duration": duration}


def lyrics_for(info, wanted, duration, original=None):
    """(LRCLIB's entry or None, whether it's for exactly this recording, the artist named in every match)
    An add-on's words come first, in the shape of an LRCLIB entry, and count as being for exactly this recording."""
    own = OWN_LYRICS and OWN_LYRICS({"title": wanted[0], "artist": wanted[1], "duration": duration, "file": str(original) if original else None})
    if own:
        return own_entry(own, wanted, duration), True, []
    exact = exact_lyrics(info) if info else None
    hit, artists = (exact, []) if exact else find_lyrics(*wanted, duration)
    return hit, bool(exact), artists


def other_timings(hit, duration):
    """Up to 5 other LRCLIB entries for this song, of about the same length. The most common timings come first."""
    def times(h):
        return tuple(round(t) for t, words in parse_lrc(h["syncedLyrics"]) if words)

    groups = {}
    for h in ask_lrclib("search", track_name=hit["trackName"], artist_name=hit["artistName"]):
        if (h.get("syncedLyrics") and abs((h.get("duration") or 0) - duration) <= 5
                and rank(h, hit["trackName"], hit["artistName"], duration)):
            groups.setdefault(times(h), []).append(h)
    groups.pop(times(hit), None)
    return [g[0] for g in sorted(groups.values(), key=len, reverse=True)[:5]]


def parse_lrc(text):
    """Timed lyrics -> [(seconds, line)]. Blank lines are kept because they mark where a line ends."""
    rows = []
    offset = re.search(r"\[offset:\s*([+-]?\d+)\]", text, re.I)
    shift = int(offset[1]) / 1000 if offset else 0
    for raw in text.splitlines():
        stamps = re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", raw)
        words = re.sub(r"\[[^\]]*\]|<\d+:\d+(?:\.\d+)?>", "", raw).strip()
        rows += [(int(m) * 60 + float(s) - shift, words.strip("♪♫ ")) for m, s in stamps]
    return sorted(rows, key=lambda r: r[0])


# ---------- timing words ----------

def words_of(line):
    """[(word shown, letters the aligner can hear)]. English, Italian and Spanish only need their accents removed."""
    return [(w, re.sub(r"[^a-z']", "", unicodedata.normalize("NFKD", w.lower().replace("’", "'")))) for w in line.split()]


def listen(lead_wav):
    """What the model hears: a score for every letter, every 20 ms."""
    import soundfile as sf
    import torch
    import torchaudio
    from torchaudio.pipelines import MMS_FA
    torch.hub.set_dir(str(MODELS))
    audio, rate = sf.read(lead_wav, dtype="float32", always_2d=True)
    mono = torchaudio.functional.resample(torch.from_numpy(audio.mean(axis=1)), rate, MMS_FA.sample_rate)
    step, hop, pad = 20 * 16000, 320, 2 * 16000  # 20 s pieces with 2 s of context on each side
    length = -(-len(mono) // step) * step
    mono = torch.nn.functional.pad(mono, (pad, length - len(mono) + pad + 400))
    device = gpu()
    with making():  # firstrun.py doesn't make the timing model smaller while it's read (#133)
        half("checkpoints/model.pt")  # at half size (#137), checked, as separate() does; torchaudio checks nothing
        model = MMS_FA.get_model().to(device).eval()
    pieces = []
    with torch.inference_mode():
        for at in range(0, length, step):
            heard, _ = model(mono[at:at + step + 2 * pad + 400][None].to(device))
            pieces.append(heard[0, pad // hop:(pad + step) // hop].float().cpu())
    del model
    free_gpu()
    # How loud the singing is in each 20 ms frame, used to find where held notes end.
    body = mono[pad:pad + length].unfold(0, hop, hop)
    return torch.cat(pieces), body.pow(2).mean(dim=1).sqrt()


def place(heard, lines, first=0):
    """Places every word of these lines, in order. Returns {(line, word): (start, end, score)} in frames."""
    import torch
    from torchaudio.functional import forced_align, merge_tokens
    from torchaudio.pipelines import MMS_FA
    letters, star = MMS_FA.get_dict(), MMS_FA.get_dict()["*"]
    tokens, owner = [star], [None]  # the star soaks up intros, solos and ad-libs between lines
    for i, line in enumerate(lines):
        for j, (_, sound) in enumerate(line):
            for c in sound:
                tokens.append(letters[c])
                owner.append((i, j))
        tokens.append(star)
        owner.append(None)
    repeats = sum(a == b for a, b in zip(tokens, tokens[1:]))
    if len(tokens) < 3 or len(tokens) + repeats > len(heard):
        return {}
    path, scores = forced_align(heard[None].contiguous(), torch.tensor([tokens], dtype=torch.int32), blank=0)
    spans = merge_tokens(path[0], scores[0].exp())
    found = {}
    for who, s in zip(owner, spans, strict=True):
        if who is not None:
            found.setdefault(who, []).append(s)
    return {k: (first + v[0].start, first + v[-1].end, sum(s.score * len(s) for s in v) / sum(len(s) for s in v))
            for k, v in found.items()}


def agree(starts, stamps, within=1.0):
    """Compares our line starts with LRCLIB's. Returns (shift, share of lines that agree).

    Uses the biggest group of lines that agree, so badly placed lines can't pull the shift off."""
    gaps = [a - b for a, b in zip(starts, stamps) if a is not None and b is not None]
    if len(gaps) < 4:
        return 0.0, 0.0
    groups = [[g for g in gaps if abs(g - centre) <= within / 2] for centre in gaps]
    shift = statistics.median(max(groups, key=len))
    return shift, sum(abs(g - shift) <= within for g in gaps) / len(gaps)


def follow_lrclib(heard, lines, found, stamps, ends, shift):
    """Keeps lines that start and finish near LRCLIB's times, and redoes the rest between them.

    Returns (found, line starts to use when no word could be placed, lines redone)."""
    n, frames = len(lines), len(heard)
    windows = [(max(0, int((stamps[i] + shift) * 50)),
                min(frames, int(((ends[i] if ends[i] is not None else stamps[i] + 8) + shift) * 50))) for i in range(n)]
    spans = []
    for i in range(n):
        at = [found[(i, j)][0] for j in range(len(lines[i])) if (i, j) in found]
        # Check the last word too: a line can start on time and still finish seconds late.
        fits = at and abs(at[0] - windows[i][0]) <= 50 and at[-1] <= windows[i][1] + 50
        spans.append((at[0], at[-1]) if fits else None)
    out, starts, floor = {}, {}, 0
    for i in range(n):
        if spans[i]:
            out.update({(i, j): found[(i, j)] for j in range(len(lines[i])) if (i, j) in found})
            floor = spans[i][1] + 1
            continue
        ceiling = next((x[0] for x in spans[i + 1:] if x), frames)
        a, b = max(floor, windows[i][0] - 35), min(ceiling, windows[i][1] + 25)
        redo = place(heard[a:b], [lines[i]], a) if b - a > 5 else {}
        if redo and min(v[0] for v in redo.values()) > windows[i][0] + 75:
            redo = {}  # over 1.5 s late: LRCLIB's time is safer (Smells Like Teen Spirit's "Hello, hello")
        # LRCLIB can be wrong about single lines, even by 17 s (Lùnapop's "Se ci sarai"). Keep the voice's own time
        # if it fits between the lines around it, its score is good and it's clearly better than LRCLIB's.
        own = {j: found[(i, j)] for j in range(len(lines[i])) if (i, j) in found}
        # A repeated line mustn't take the next one's place (Shakira's "Despedida").
        limit = min(ceiling, windows[i + 1][0]) if i + 1 < n else ceiling
        if own and min(v[0] for v in own.values()) >= floor and max(v[0] for v in own.values()) < limit:
            sure, other = (statistics.mean(v[2] for v in x.values()) if x else 0 for x in (own, redo))
            if sure >= 0.5 and sure >= other + 0.2:
                redo = {(0, j): v for j, v in own.items()}
        out.update({(i, j): v for (_, j), v in redo.items()})
        starts[i] = max(floor, min(windows[i][0], ceiling - 1))
        floor = max([v[0] + 1 for v in redo.values()], default=starts[i] + 1)
    return out, starts, sum(x is None for x in spans)


def spread(begin, low, high, gap=4):
    """Keeps word starts in order and at least gap frames apart (80 ms), between low and high.

    If there isn't room, the words share what there is. A late word moves back instead of pushing others on."""
    gap = min(gap, max(0, high - low) // max(1, len(begin)))
    out = list(begin)
    for j in range(len(out)):
        out[j] = max(out[j], low + j * gap, out[j - 1] + gap if j else low)
    for j in reversed(range(len(out))):
        out[j] = min(out[j], (out[j + 1] if j + 1 < len(out) else high) - gap)
    return out


def build(lines, found, starts, loud):
    """Turns placed words into the TV's lines.

    Returns (lines, average word score, share of rushed words)."""
    import torch
    total = len(loud)
    quiet = float(torch.quantile(loud, 0.95)) * 0.12
    placed, scores = [], []
    for i, line in enumerate(lines):
        n = len(line)
        begin = [found[(i, j)][0] if (i, j) in found else None for j in range(n)]
        if all(x is None for x in begin):
            if i not in starts:
                continue  # nothing tells us when this line is sung
            begin[0] = starts[i]
        scores += [found[(i, j)][2] for j in range(n) if (i, j) in found]
        # Words with no sound we can place (such as numbers) share the gap between their neighbours.
        known = [j for j in range(n) if begin[j] is not None]
        for j in range(known[0] - 1, -1, -1):
            begin[j] = max(0, begin[j + 1] - 10)
        for a, b in zip(known, known[1:] + [None]):
            right = begin[b] if b is not None else None
            gap = (b if b is not None else n) - a
            for k in range(1, gap):
                begin[a + k] = begin[a] + (k * (right - begin[a]) // gap if right is not None else k * 20)
        placed.append((i, begin))

    out, rushed, words_total, low = [], 0, 0, 0
    for at, (i, begin) in enumerate(placed):
        line, n = lines[i], len(begin)
        high = max(low + 1, placed[at + 1][1][0] if at + 1 < len(placed) else total)
        rushed += sum(b - a < 4 for a, b in zip(begin, begin[1:]))
        words_total += n
        begin = spread(begin, low, high)
        low = begin[-1] + 1
        words = []
        for j in range(n):
            limit = begin[j + 1] if j + 1 < n else min(total, high, begin[j] + 400)
            stop = found[(i, j)][1] if (i, j) in found else begin[j] + 20
            end = max(begin[j] + 1, min(max(stop, begin[j] + 4), limit))
            while end < limit and float(loud[end]) > quiet:  # keep going while the note is held
                end += 1
            words.append({"w": line[j][0], "t": round(begin[j] / 50, 2), "e": round(end / 50, 2)})
        out.append({"i": i, "t": words[0]["t"], "e": words[-1]["e"], "words": words})
    return out, statistics.mean(scores) if scores else 0.0, rushed / max(1, words_total)


def in_brackets(line):
    """[True for each word inside brackets], which is how lyrics usually mark backing vocals."""
    out, depth = [], 0
    for w, _ in line:
        depth += w.count("(")
        out.append(depth > 0)
        depth = max(0, depth - w.count(")"))
    return out


def time_lines(tracks, loud, lines, stamps, ends, exact):
    """Times these lines. Returns (TV lines, good enough to trust, stats). stamps is None if LRCLIB has no times.

    tracks: {"lead": ..., "full song": ...}, functions that return what the model hears."""
    heard = tracks["lead"]()
    found = place(heard, lines)
    share, shift, redone, source, audio = 0.0, 0.0, 0, "voice", "lead"
    if stamps:
        def compare(found):
            first = [min((found[(i, j)][0] / 50 for j in range(len(x)) if (i, j) in found), default=None)
                     for i, x in enumerate(lines)]
            return agree(first, stamps)

        shift, share = compare(found)
        if share < 0.9:
            # When a group sings, those words aren't in the lead vocal (Bohemian Rhapsody's "Scaramouche"),
            # so try the full song. Keep the lead unless the full song is clearly better.
            full = tracks["full song"]()
            found_full = place(full, lines)
            shift_full, share_full = compare(found_full)
            if share_full >= share + 0.1:
                heard, found, shift, share, audio = full, found_full, shift_full, share_full, "full song"
    out, score, rushed = build(lines, found, {}, loud)
    # LRCLIB fits this recording if most lines agree. If fewer do, only try it when the model is unsure.
    if share >= 0.6 or (score < 0.4 and share >= 0.2):
        guided, starts, n = follow_lrclib(heard, lines, found, stamps, ends, shift)
        out2, score2, rushed2 = build(lines, guided, starts, loud)
        if exact or share >= 0.6 or rushed2 < rushed:
            out, score, rushed, redone, source = out2, score2, rushed2, n, "lrclib"
    good = bool(out) and (score >= 0.5 or (source == "lrclib" and share >= 0.6))
    return out, good, {"lrclib_agrees": round(share, 2) if stamps else None, "shift": round(shift, 2) if stamps else None,
                       "lines_redone": redone, "word_score": round(score, 2), "timed_by": source, "heard_on": audio,
                       "rushed": round(rushed, 3)}


def add_backing(tracks, lines, marks, out, stamps, shift, total):
    """Puts the bracketed words back, timed on their own so they can overlap the lead.

    Returns (TV lines, phrases timed word by word, phrases that light up all at once)."""
    sung = {x["i"]: x for x in out}
    result, precise, whole = [], 0, 0
    for i, line in enumerate(lines):
        lead = list(sung[i]["words"]) if i in sung else []
        if not lead and not all(marks[i]):
            continue  # its lead words couldn't be placed
        before = max((x["words"][-1]["e"] for k, x in sung.items() if k < i), default=0.0)
        after = min((x["t"] for k, x in sung.items() if k > i), default=total)
        begin = stamps[i] + shift if stamps else lead[0]["t"] if lead else before
        words, j, used = [], 0, 0
        while j < len(line):
            if not marks[i][j]:
                words.append(lead[used])
                used += 1
                j += 1
                continue
            k = j
            while k < len(line) and marks[i][k]:
                k += 1
            # Where the phrase should be: after the word before it, and before the word after it.
            low = words[-1]["e"] if words else begin
            high = lead[used]["t"] if used < len(lead) else after
            if not words and used < len(lead):
                low = min(low, high - 0.3 * (k - j))
            low = min(max(0.0, low), total - 0.1)
            high = min(total, max(high, low + 0.3 * (k - j)), low + 8)
            a, b = max(0, int((low - 0.5) * 50)), int((high + 0.5) * 50)
            tries = []
            for track in tracks.values():
                got = place(track()[a:b], [line[j:k]], a) if any(w for _, w in line[j:k]) else {}
                if len(got) == k - j:
                    tries.append((statistics.mean(v[2] for v in got.values()), [got[(0, n)] for n in range(k - j)]))
            best = max(tries, key=lambda x: x[0], default=(0, None))
            if best[0] >= 0.3:
                precise += 1
                words += [{"w": w, "t": round(x / 50, 2), "e": round(max(y, x + 4) / 50, 2), "bg": True}
                          for (w, _), (x, y, _) in zip(line[j:k], best[1])]
            else:
                # Not sure of each word, so light the phrase all at once and keep it lit for about as long as it's sung.
                whole += 1
                end = round(min(high, low + 0.45 * (k - j)), 2)
                words += [{"w": w, "t": round(low, 2), "e": end, "bg": True, "all": True} for w, _ in line[j:k]]
            j = k
        t = max(min(w["t"] for w in words), result[-1]["t"] if result else 0)  # the TV needs lines in order
        result.append({"i": i, "t": t, "e": max(w["e"] for w in words), "words": words})
    return result, precise, whole


def time_words(hear, lead_wav, mix_wav, rows, synced, exact=False):
    """rows: [(seconds or None, text)] -> (lines for the TV, how they were timed, stats)

    hear: listen(), or a version that remembers what it heard.
    exact: LRCLIB has these lyrics for this song, artist, album and length."""
    kept = [(i, t) for i, (_, t) in enumerate(rows) if t]
    lines = [words_of(t) for _, t in kept]
    stamps = [rows[i][0] for i, _ in kept] if synced else None
    ends = [rows[i + 1][0] if i + 1 < len(rows) else None for i, _ in kept]  # the next row's time
    # Held notes are always found on the lead vocal, because the full song is never quiet between words.
    heard, loud = hear(lead_wav)
    tracks = {"lead": lambda: heard, "full song": lambda: hear(mix_wav)[0]}
    out, good, stats = time_lines(tracks, loud, lines, stamps, ends, exact)

    marks = [in_brackets(x) for x in lines]
    asides = [w for x in out for w, m in zip(x["words"], marks[x["i"]]) if m]
    if asides and any(not all(m) for m in marks):
        import torch
        quiet = float(torch.quantile(loud, 0.95)) * 0.12
        by_lead = statistics.mean(float((loud[int(w["t"] * 50):int(w["t"] * 50) + 10] > quiet).float().mean()) >= 0.5 for w in asides)
        stats["brackets_on_lead"] = round(by_lead, 2)
        # ponytail: one answer per song. If the lead is usually singing then, brackets are ad-libs (as in Despacito).
        if by_lead < 0.7:
            main = [i for i, m in enumerate(marks) if not all(m)]
            part = [[w for w, m in zip(lines[i], marks[i]) if not m] for i in main]
            out2, good2, stats2 = time_lines(tracks, loud, part, [stamps[i] for i in main] if synced else None,
                                             [ends[i] for i in main], exact)
            if out2 and (good2 or not good):
                for x in out2:
                    x["i"] = main[x["i"]]
                out, precise, whole = add_backing(tracks, lines, marks, out2, stamps, stats2["shift"] or 0, len(loud) / 50)
                good = good2
                stats.update(stats2, backing_by_word=precise, backing_whole=whole)
    for x in out:
        del x["i"]
    # "check" tells the host to look at the timing.
    stats = {"lines": len(lines), "shown": len(out), "exact_lyrics": exact, **stats}
    return out, ("aligned" if good else "check" if out else "none"), stats


def by_line(rows, duration):
    """[(seconds, line)] -> the TV's lines, timed by line only: each lights up whole at its time, until the next row
    (a blank one marks where a line ends), 8 s at most."""
    out = []
    for k, (t, text) in enumerate(rows):
        if not text:
            continue
        t = min(max(0.0, t), duration)
        # Until the next row, however soon; the last line half a second at least, even past the end of the song.
        e = round(max(t, min(duration, t + 8, rows[k + 1][0])) if k + 1 < len(rows) else min(t + 8, max(duration, t + 0.5)), 2)
        t = round(max(t, out[-1]["t"] if out else 0), 2)  # the TV needs lines in order
        out.append({"t": t, "e": e, "words": [{"w": w, "t": t, "e": e, "all": True} for w in text.split()]})
    return out


def time_song(lead_wav, mix_wav, hit, exact, duration):
    """Times a song with LRCLIB's entry. If that doesn't fit the voice, tries the song's other entries.

    LRCLIB can have bad times even for the exact album and length (Alice Cooper's "School's Out").
    Returns the same as time_words. stats["other_entry"] is set if another entry fits clearly better."""
    hear = functools.lru_cache(listen)  # only for this song, because the next one can use the same file names

    def attempt(h, exact):
        synced = bool(h.get("syncedLyrics"))
        rows = parse_lrc(h["syncedLyrics"]) if synced else [(None, t.strip()) for t in h["plainLyrics"].splitlines()]
        return time_words(hear, lead_wav, mix_wav, rows, synced, exact)

    first = attempt(hit, exact)
    if hit.get("own") and hit.get("syncedLyrics"):
        # Words handed over with their line times: if the voice places too few lines to compare, each line lights up
        # whole at its own time, rather than a song with hardly any words.
        rows = parse_lrc(hit["syncedLyrics"])
        if len(first[0]) < min(4, sum(bool(t) for _, t in rows)):
            return by_line(rows, duration), "check", {**first[2], "shown": sum(bool(t) for _, t in rows), "timed_by": "line times"}
    fit = first[2]["lrclib_agrees"]
    if fit is None or fit >= 0.6 or hit.get("own"):  # an add-on's words aren't swapped for LRCLIB's
        return first
    try:
        others = other_timings(hit, duration)
    except SongError:
        return first  # the lyrics site has just gone down, but we already have the first entry
    tries = [(h, attempt(h, False)) for h in others]
    h, best = max(tries, key=lambda x: x[1][2]["lrclib_agrees"] or 0, default=(None, first))
    if not best[0] or (best[2]["lrclib_agrees"] or 0) < fit + 0.1:
        return first
    best[2].update(other_entry=h["id"], first_agreed=fit)
    return best


# ---------- duets ----------

def ward_two(e):
    """Rows of e -> [group of each row]: joins the two closest groups (Ward linkage) until two groups are left.

    The same groups as scipy's fcluster(linkage(e, "ward"), 2, "maxclust"), without needing scipy."""
    import numpy as np
    e = np.asarray(e, dtype=np.float64)  # float32 prints lose the distance between nearly equal lines
    n = len(e)
    d = np.stack([((e - row) ** 2).sum(1) for row in e])  # squared distances, which Ward's update keeps exact
    np.fill_diagonal(d, np.inf)
    size, group = np.ones(n), np.arange(n)
    for _ in range(n - 2):  # ponytail: n³ steps, fine for a few hundred lines
        i, j = np.unravel_index(d.argmin(), d.shape)
        ni, nj = size[i], size[j]
        d[i] = d[:, i] = ((ni + size) * d[i] + (nj + size) * d[j] - size * d[i, j]) / (ni + nj + size)
        d[i, i] = np.inf
        d[j] = d[:, j] = np.inf
        size[i] += nj
        group[group == j] = i
    return group


def two_voices(prints, force=False):
    """prints: one voiceprint per line -> [0 or 1], or None unless there are two voices.

    force: the host chose "Make as duet", so it's split whenever there are enough lines. Voice 0 is whoever sings first."""
    import numpy as np
    if len(prints) < 8:
        return None
    e = np.stack(prints)
    if (e == e[0]).all():
        return None  # all the same, so there are no two groups
    group = ward_two(e)
    who = (group != group[0]).astype(int)
    if not force:
        centre = np.stack([e[who == k].mean(0) for k in (0, 1)])
        centre /= np.linalg.norm(centre, axis=1, keepdims=True)
        # ponytail: both limits come from 43 songs. A guest with one verse is about 5% of the lines; one singer's
        # loud and soft lines can make two groups, but their centres stay more alike than two singers'.
        if np.bincount(who).min() < 0.05 * len(e) or float(centre[0] @ centre[1]) > 0.6:
            return None
    return [int(w) for w in who]


def who_sings(prints, together, force=False):
    """One voiceprint (or None if too short) and one "both at once" flag per line -> [0, 1 or 2 per line], or None.

    One singer's hook with their own harmonies is flagged too, so a flagged line is 2 only if it sounds like both
    singers, and never if that leaves its singer with no line of their own. A flagged line too short to tell is 2.
    Any other line too short to tell goes to whoever sang alone last."""
    import numpy as np
    used = [i for i, p in enumerate(prints) if p is not None]
    groups = two_voices([prints[i] for i in used], force)
    if not groups:
        return None
    e, g = np.stack([prints[i] for i in used]), np.array(groups)
    c = np.stack([e[g == k].mean(0) for k in (0, 1)])
    c /= np.linalg.norm(c, axis=1, keepdims=True)
    # ponytail: chosen on 43 songs, where it kept 76% of the lines really sung together and gave back most one-singer
    # lines the flag took. Lower keeps fewer shared lines, higher takes more one-singer lines.
    both = [together[i] and m < 0.45 for i, m in zip(used, np.abs((e @ c.T) @ np.array([1, -1])))]
    who = [2 if flagged else None for flagged in together]
    own = {k for k, b in zip(groups, both) if not b}
    for i, k, b in zip(used, groups, both):
        if not b or k not in own:
            who[i] = k
    if next(who[i] for i in used if who[i] != 2) == 1:  # voice 0 is still whoever sings first on their own
        who = [{0: 1, 1: 0}.get(w, w) for w in who]
    last = 0
    for i, w in enumerate(who):
        if w is None:
            who[i] = last
        elif w != 2:
            last = w
    return who


def fetch(url, sha256, path):
    """Downloads a file once. It's checked every time, because some of these files are code we run."""
    import hashlib
    import requests
    if not path.exists():
        r = requests.get(url, timeout=120)
        r.raise_for_status()
        if hashlib.sha256(r.content).hexdigest() != sha256:
            raise ValueError(f"The download of {path.name} doesn't match its checksum")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r.content)
    elif hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        raise ValueError(f"{path.name} has changed since it was downloaded. Delete it to download it again")
    return path


def load_unmixx(device):
    import contextlib
    import io
    import types
    from unittest import mock
    import torch
    import torch.autograd  # its files import this, so load it before the stand-ins are in place
    files = {Path(n).stem: fetch(UNMIXX + n, h, MODELS / "unmixx" / Path(n).name) for n, h in UNMIXX_FILES.items()}

    class BaseModel(torch.nn.Module):
        def __init__(self, sample_rate, in_chan=1):
            super().__init__()

    def stand_in(name, **things):
        m = types.ModuleType(name)
        m.__dict__.update(things)
        return m

    def load(name):  # runs the checked file itself, never a saved .pyc copy, which wouldn't be checked
        module = stand_in(f"unmixx.{name}", __package__="unmixx")
        exec(compile(files[name].read_bytes(), str(files[name]), "exec"), module.__dict__)
        return module

    # Small stand-ins for what it imports, so its training tools aren't needed. They're removed again afterwards.
    pad = lambda x, y: torch.nn.functional.pad(x, [0, y.shape[-1] - x.shape[-1]])
    stand_ins = {
        "unmixx": stand_in("unmixx", __path__=[]),
        "unmixx.base_model": stand_in("unmixx.base_model", BaseModel=BaseModel),
        "look2hear.models.layers": stand_in("layers", activations=load("activations"), normalizations=load("normalizations")),
        "asteroid.utils.torch_utils": stand_in("torch_utils", pad_x_to_y=pad),
    }
    with mock.patch.dict(sys.modules, stand_ins), contextlib.redirect_stdout(io.StringIO()):
        net = load("unmixx_model").UNMIXX(sample_rate=UNMIXX_RATE, out_channels=128, in_channels=256, num_blocks=8,
                                          upsampling_depth=5, win=960, stride=240, num_sources=2)
    weights = torch.load(files["best"], map_location="cpu", weights_only=True)["state_dict"]
    net.load_state_dict({k.removeprefix("audio_model."): v for k, v in weights.items()})
    return net.to(device).eval()


def unmixx_on_mps():
    """Two things UNMIXX does that Apple's GPU can't, worked around so its own files stay as downloaded: it converts
    tensors with x.type(other.type()), and the name torch.mps.FloatTensor isn't one Tensor.type knows; and it pools to
    sizes that don't divide evenly, which Apple's GPU hasn't implemented, so that one step runs on the processor."""
    import torch
    import torch.nn.functional as F
    if getattr(torch.Tensor.type, "mps_names", False):
        return
    pool = F.adaptive_avg_pool1d

    def pool_(x, output_size):
        if x.device.type == "mps" and x.shape[-1] % (output_size if isinstance(output_size, int) else output_size[0]):
            return pool(x.cpu(), output_size).to(x.device)
        return pool(x, output_size)

    F.adaptive_avg_pool1d = pool_
    plain = torch.Tensor.type
    kinds = {"FloatTensor": torch.float32, "HalfTensor": torch.float16, "BFloat16Tensor": torch.bfloat16,
             "LongTensor": torch.int64, "IntTensor": torch.int32, "BoolTensor": torch.bool}

    def type_(self, dtype=None, *args, **kwargs):
        if isinstance(dtype, str) and dtype.startswith("torch.mps."):
            return self.to(device="mps", dtype=kinds[dtype.removeprefix("torch.mps.")])
        return plain(self, dtype, *args, **kwargs) if dtype is not None else plain(self)

    type_.mps_names = True
    torch.Tensor.type = type_


def split_singers(mono):
    """All the voices (one channel at UNMIXX_RATE) -> the two voices it hears. Works in 10 s pieces that overlap by 2 s."""
    import torch
    device = gpu()
    if device == "mps":
        unmixx_on_mps()
    net = load_unmixx(device)
    size, step = 10 * UNMIXX_RATE, 8 * UNMIXX_RATE
    over = size - step
    fade = torch.ones(size)
    fade[:over] = torch.linspace(0.001, 1, over)
    fade[step:] = torch.linspace(1, 0.001, over)
    out, weight = torch.zeros(2, len(mono)), torch.zeros(len(mono))
    for at in range(0, len(mono), step):
        piece = mono[at:at + size]
        n = len(piece)
        if n < UNMIXX_RATE:
            break  # too short for the model, and the piece before covers most of it
        voices = torch.zeros(2, n)
        if float(piece.abs().max()) > 1e-3:
            with torch.inference_mode():
                voices = net(piece[None, None].to(device))[0][0, :, :n].float().cpu()
        if at:  # its two outputs can swap between pieces, so match them where the pieces overlap
            k = min(over, n)
            before = out[:, at:at + k] / weight[at:at + k].clamp(min=1e-6)
            if (before * voices[:, :k]).sum() < (before * voices.flip(0)[:, :k]).sum():
                voices = voices.flip(0)
        out[:, at:at + n] += voices * fade[:n]
        weight[at:at + n] += fade[:n]
    del net
    free_gpu()
    return (out / weight.clamp(min=1e-6)).numpy()


def sung_together(voices, rate, lines):
    """[True for each line where both voices are strong for at least half of it]. voices: two tracks from split_singers."""
    import numpy as np
    hop = rate // 50  # 20 ms frames
    n = voices.shape[1] // hop
    loud = np.sqrt((voices[:, :n * hop].reshape(2, n, hop) ** 2).mean(2) + 1e-12)
    strong, weak = loud.max(0), loud.min(0)
    quiet = np.quantile(strong, 0.95) * 0.1
    out = []
    for line in lines:
        at = np.concatenate([np.arange(int(w["t"] * 50), min(n, int(w["e"] * 50))) for w in line["words"]])
        at = at[strong[at] > quiet]
        # ponytail: one limit, checked on two songs. It got 98 of 102 made-up clips right, and all 23 real solo lines we
        # know. One singer's recorded harmonies can still count as a second voice. Let the host correct lines if needed.
        out.append(len(at) >= 10 and float((weak[at] > strong[at] * 10 ** -0.5).mean()) >= 0.5)  # within 10 dB
    return out


def mark_duet(all_wav, lines, force=False):
    """Adds "who" to each line if there are clearly two lead singers: 0 or 1 for one singer, 2 for both together.

    Returns whether it did."""
    import numpy as np
    import onnxruntime
    import soundfile as sf
    import torch
    import torchaudio
    path = fetch(*VOICEPRINT, MODELS / "voxceleb_resnet34_LM.onnx")
    net = onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    audio, rate = sf.read(all_wav, dtype="float32", always_2d=True)
    voices = torch.from_numpy(audio.mean(axis=1))
    unmix = split_singers(torchaudio.functional.resample(voices, rate, UNMIXX_RATE))
    together = sung_together(unmix, UNMIXX_RATE, lines)
    mono = torchaudio.functional.resample(voices, rate, 16000)
    def voiceprint(sound):
        if len(sound) < 8000 or not float(sound.abs().max()):
            return None
        f = torchaudio.compliance.kaldi.fbank(sound[None] * 32768, num_mel_bins=80, sample_frequency=16000, window_type="hamming")
        v = net.run(None, {net.get_inputs()[0].name: (f - f.mean(0, keepdim=True))[None].numpy()})[0][0]
        return v / np.linalg.norm(v)

    prints = []
    for line in lines:  # "both at once" lines too: one singer's harmonies are flagged as well, and the grouping sorts it out
        pieces = [mono[int(w["t"] * 16000):int(w["e"] * 16000)] for w in line["words"] if not w.get("bg")]
        prints.append(voiceprint(torch.cat(pieces) if pieces else mono[:0]))
    who = who_sings(prints, together, force)
    if not who:
        return False
    for line, w in zip(lines, who):
        line["who"] = w
    # Align UNMIXX's two separated channels to singer 0 and singer 1, and save them for overlapping (who == 2) lines.
    if any(line.get("who") == 2 for line in lines):
        def energy(ch, who_val):
            total = 0.0
            for l in lines:
                if l.get("who") != who_val:
                    continue
                for w in l["words"]:
                    s = unmix[ch, int(w["t"] * UNMIXX_RATE):int(w["e"] * UNMIXX_RATE)]
                    total += float((s * s).sum())
            return total
        if energy(0, 0) + energy(1, 1) < energy(1, 0) + energy(0, 1):
            unmix = unmix[[1, 0]]
        # UNMIXX can swap channels across silent/instrumental breaks, so align each overlapping (who == 2) block by voiceprint.
        c0 = np.mean([p for p, w in zip(prints, who) if p is not None and w == 0], axis=0)
        c1 = np.mean([p for p, w in zip(prints, who) if p is not None and w == 1], axis=0)
        c0 /= np.linalg.norm(c0)
        c1 /= np.linalg.norm(c1)
        idx = 0
        while idx < len(lines):
            if lines[idx].get("who") != 2:
                idx += 1
                continue
            end_idx = idx
            while end_idx + 1 < len(lines) and lines[end_idx + 1].get("who") == 2:
                end_idx += 1
            s0 = max(0, int(lines[idx]["words"][0]["t"] * UNMIXX_RATE))
            s1 = min(unmix.shape[1], int(lines[end_idx]["words"][-1]["e"] * UNMIXX_RATE))
            if s1 > s0:
                seg = torchaudio.functional.resample(torch.from_numpy(unmix[:, s0:s1].copy()), UNMIXX_RATE, 16000)
                v0, v1 = voiceprint(seg[0]), voiceprint(seg[1])
                if v0 is not None and v1 is not None and float(v0 @ c0 + v1 @ c1) < float(v1 @ c0 + v0 @ c1):
                    unmix[:, s0:s1] = unmix[[1, 0], s0:s1]
            idx = end_idx + 1
        # Use UNMIXX as a 44.1 kHz stereo STFT soft mask on voices.wav so shared lines keep full stereo & >12 kHz highs.
        n_samples = audio.shape[0]
        u = torchaudio.functional.resample(torch.from_numpy(unmix), UNMIXX_RATE, rate)
        if u.shape[1] < n_samples:
            u = torch.nn.functional.pad(u, (0, n_samples - u.shape[1]))
        else:
            u = u[:, :n_samples]
        win = torch.hann_window(2048)
        U = torch.stft(u, 2048, 512, window=win, return_complex=True)
        V = torch.stft(torch.from_numpy(audio.T.copy()), 2048, 512, window=win, return_complex=True)
        p0, p1 = U[0].abs() ** 2, U[1].abs() ** 2
        m0 = (p0 + 1e-7) / (p0 + p1 + 2e-7)
        m1 = 1.0 - m0
        lead1 = torch.istft(V * m0[None], 2048, 512, window=win, length=n_samples).T.numpy()
        lead2 = torch.istft(V * m1[None], 2048, 512, window=win, length=n_samples).T.numpy()
        sf.write(all_wav.parent / "lead1.wav", lead1, rate, subtype="FLOAT")
        sf.write(all_wav.parent / "lead2.wav", lead2, rate, subtype="FLOAT")
    return True


# ---------- everything together ----------

# The steps of making a song, in order, by name. OpenSing does each itself unless an add-on does it (opensing.step);
# the song's details say who did which ("steps" in its stats).
STEPS = ("audio", "credits", "separate", "lyrics", "timing", "duet", "tracks", "save")


def make(folder, progress, original, info=None, title="", artist="", duet=None, words=None, steps=None, mode="standard",
         exact=False):
    """Makes one song in folder from the audio file original. info is the banana's details for it (banana.download), or
    None for an uploaded file, named title and artist. words, if given, are its lines (timed the LRC way or not), and
    then they aren't looked for. steps: {name: (who, function)} for the steps an add-on does instead ("credits",
    "separate" and "tracks" so far). duet: the host's choice, True or False, which a credits step can't change;
    None to go by the credits. mode: how OpenSing separates it, "standard", "fast" or "ultra" (MODES); exact: only that
    way (a Make again), else one whose models are here when its aren't (chosen). Returns its details, or
    raises SongError. Never picks a banana itself; the only internet it needs is LRCLIB."""
    steps, who = steps or {}, {}
    took, t0 = {}, time.perf_counter()

    def lap(name):
        nonlocal t0
        took[name] = round(time.perf_counter() - t0, 1)
        t0 = time.perf_counter()

    folder.mkdir(parents=True, exist_ok=True)
    wav = folder / "mix.wav"
    # Uploads can be any length, so stop just past the limit instead of filling the disk.
    ffmpeg("-i", original, "-map", "0:a:0", "-t", MAX_SECONDS + 1, "-ar", 44100, "-ac", 2, "-c:a", "pcm_f32le", wav)
    if wav.stat().st_size > (MAX_SECONDS + 0.5) * 44100 * 8:
        raise SongError(Said("song.tooLong"))
    lap("audio")

    singers, got = None, {}
    if "credits" in steps:  # an add-on's names and singers, used from here on as if the song's source had said so
        who["credits"], step = steps["credits"]
        song = {"title": info["track"] if info else title, "artist": credits(info)[0] if info else artist,
                "singers": singers_of(info or tagged(artist)), "duet": duet, "source": "search" if info else "file"}
        try:
            got = credits_from(step(song))
        except Exception as e:  # a failure or an answer that can't be used: OpenSing's own credits, and the details say so
            logging.warning("%s couldn't do the credits, so OpenSing keeps its own: %s", who["credits"], e)
            who["credits"], got = f"OpenSing ({who['credits']} failed)", {}
        if info:
            info = {**info, **({"track": got["title"]} if "title" in got else {}), **({"artists": [got["artist"]]} if "artist" in got else {})}
        else:
            title, artist = got.get("title", title), got.get("artist", artist)
        singers = got.get("singers")
        lap("credits")

    if not info:
        info = {}
        video = wanted = (title, artist)
    else:  # names a credits step changed replace the video's too, and a changed artist goes without the old channel
        video = (got.get("title", info.get("title") or title), got.get("artist", info.get("channel") or artist))
        wanted = (info["track"], credits(info)[0] if "artist" in got else f"{credits(info)[0]} {video[1]}")
    # The host's own choice (duet True or False) wins over the credits, an add-on's too.
    force_duet, n = duet is True, how_many(singers, info or tagged(artist))
    # Any song with more than one singer is timed on every voice. Only two singers are told apart.
    every_voice = duet is not False and (force_duet or n > 1)
    duet = duet is not False and (force_duet or n == 2)
    duration = None
    if "separate" in steps:
        who["separate"], step = steps["separate"]
        theirs = who["separate"]
        try:
            duration = split(wav, folder, progress, step)
        except Exception as e:  # an add-on's step that fails: OpenSing's own does it, and the details say so
            logging.warning("%s couldn't separate the voices, so OpenSing will: %s", who["separate"], e)
            who["separate"] = f"OpenSing ({who['separate']} failed)"
    if duration is None:  # outside the except, so the failed step's memory can go before the models load
        if "separate" in who:
            progress(Said("making.own", addon=theirs))
        with making():  # chosen inside it: a mode freed meanwhile (#133) is one that isn't here
            mode = chosen(mode, exact)
            duration = split(wav, folder, progress, functools.partial(two_models, mode=mode, duet=duet))
        built_in = True
    else:
        built_in = False
    lap("separate")

    if words:  # handed over with the audio, by an add-on's file type
        hit, exact, artists = own_entry("\n".join(words), wanted, duration), True, []
    else:
        progress(Said("making.lyrics"))
        hit, exact, artists = lyrics_for(info, wanted, duration, original)
    lap("lyrics")

    lines, timed, checks = [], "none", {}
    if hit:
        progress(Said("making.timing"))
        # A duet or a group is timed on every voice, because the karaoke model may miss some of the other singers.
        lines, timed, checks = time_song(folder / ("voices.wav" if every_voice else "lead.wav"), wav, hit, exact, duration)
        lap("timing")
        if duet:
            progress(Said("making.duet"))
            try:
                checks["duet"] = mark_duet(folder / "voices.wav", lines, force=force_duet)
            except Exception as e:  # the song still works without its parts marked
                logging.warning("Couldn't mark the duet: %s", e)
            lap("duet")
    (folder / "lyrics.json").write_text(json.dumps({"timing": TIMING, "lines": lines}, ensure_ascii=False), encoding="utf-8")

    parts = ["backing", "lead"] + (["bvox"] if (folder / "bvox.wav").is_file() else [])  # no bvox: the lead is every voice
    if checks.get("duet"):
        import soundfile as sf
        if "bvox" in parts:
            lead, rate = sf.read(folder / "lead.wav", dtype="float32", always_2d=True)
            bvox, _ = sf.read(folder / "bvox.wav", dtype="float32", always_2d=True)
        checks["duet_lead"] = "karaoke" if "bvox" in parts and singers_in_lead(lead, bvox, rate, lines) else "all voices"
        if checks["duet_lead"] == "all voices" and "bvox" in parts:
            # The karaoke model put a singer in the backing vocals. Then the lead is every voice, as duets were made
            # before backing vocals had their own track, and there's no backing vocals track.
            (folder / "voices.wav").replace(folder / "lead.wav")
            parts.remove("bvox")
        # Only use UNMIXX lead1/lead2 when duet_lead == "all voices" (bvox is not playing separately).
        if checks.get("duet_lead") == "all voices" and (folder / "lead1.wav").is_file() and (folder / "lead2.wav").is_file():
            parts += ["lead1", "lead2"]
        else:
            for p in ("lead1.wav", "lead2.wav"):
                (folder / p).unlink(missing_ok=True)

    shown, singer = clean_names(*video, info.get("track"), credits(info)[0] if info else None, hit, artists)
    shown, singer = got.get("title", shown), got.get("artist", singer)  # a credits step's names win over any lyrics match
    own = sources = {part: folder / f"{part}.wav" for part in parts}
    work = None
    try:
        if "tracks" in steps:  # an add-on's touch on copies of the tracks about to be kept; if it goes wrong, OpenSing's
            import tempfile
            who["tracks"], step = steps["tracks"]
            work = Path(tempfile.mkdtemp(prefix="tracks-", dir=folder))
            try:
                sources, note = edit_tracks(step, own, {"title": shown, "artist": singer, "duet": duet, "duration": duration}, progress, work)
                if note:
                    logging.info("%s on the tracks: %s", who["tracks"], note[:200])
            except Exception as e:
                logging.warning("%s couldn't work on the tracks, so OpenSing keeps its own: %s", who["tracks"], e)
                who["tracks"] = f"OpenSing ({who['tracks']} failed)"
            lap("tracks")

        progress(Said("making.saving"))

        def encode_all(wavs):
            for part, path in wavs.items():
                encode(path, folder / f"{part}.m4a")
        try:
            encode_all(sources)
        except Exception as e:  # the add-on's tracks can't be encoded: OpenSing's own, untouched, are
            if sources is own:
                raise
            logging.warning("%s's tracks couldn't be saved, so OpenSing keeps its own: %s", who["tracks"], e)
            who["tracks"] = f"OpenSing ({who['tracks']} failed)"
            encode_all(own)
    finally:
        if work:
            import shutil
            shutil.rmtree(work, ignore_errors=True)
    lap("encode")
    took["total"] = round(sum(took.values()), 1)
    return {"title": shown, "artist": singer, "duration": round(duration, 1), "lyrics": timed, "original": str(original),
            "stats": {"audio": AUDIO, "models": [KARAOKE, MODES[mode][0]] if built_in else [], **({"mode": mode} if built_in else {}),
                      **({"steps": who} if who else {}), "credited_duet": duet, "backing_vocals": "bvox" in parts,
                      "seconds": took, **checks}}


def recheck(folder, duration, info):
    """Times a saved song again from the lead.m4a, backing.m4a and bvox.m4a (if it has one) in folder, without
    separating it again. info is the banana's details for it (banana.details).

    Returns (lines, "aligned" or "check", stats) if another LRCLIB entry fits clearly better, or None."""
    if not info.get("track") or abs((info.get("duration") or 0) - duration) > 3:
        return None  # older or uploaded audio, so these details may be for another recording
    hit, exact, _ = lyrics_for(info, (info["track"], f"{credits(info)[0]} {info.get('channel') or ''}"), duration)
    if not hit or not hit.get("syncedLyrics"):
        return None
    lead, mix = folder / "lead.wav", folder / "mix.wav"
    ffmpeg("-i", folder / "lead.m4a", "-c:a", "pcm_f32le", lead)
    # Together, the saved tracks are the whole song.
    parts = [p for p in ("lead.m4a", "backing.m4a", "bvox.m4a") if (folder / p).exists()]
    ffmpeg(*(a for p in parts for a in ("-i", folder / p)), "-filter_complex", f"amix=inputs={len(parts)}:normalize=0",
           "-c:a", "pcm_f32le", mix)
    lines, timed, stats = time_song(lead, mix, hit, exact, duration)
    return (lines, timed, stats) if "other_entry" in stats else None


def check():
    import tempfile
    import numpy as np
    # A duet with each singer alone for 5 s (100 samples a second here). The lead is loud, the backing vocals quiet.
    rate, quiet, loud = 100, np.full((1000, 2), 0.01, "float32"), np.full((1000, 2), 0.5, "float32")
    lines = [{"t": 0, "e": 5, "who": 0}, {"t": 5, "e": 10, "who": 1}, {"t": 0, "e": 10, "who": 2}]
    assert singers_in_lead(loud, quiet, rate, lines)
    assert not singers_in_lead(loud, np.concatenate([quiet[:500], loud[500:]]), rate, lines), "the second singer went to bvox"
    assert singers_in_lead(loud, quiet, rate, [{"t": 0, "e": 10, "who": 0}]), "a singer with no lines alone"
    assert is_duet({"artists": ["Gigi D'Alessio", "Anna Tatangelo"]})
    assert not is_duet({"artists": ["Queen", "Queen"]}) and not is_duet({})
    assert credits_from({"title": "é" * 200, "artist": " ", "singers": [" A ", "", "B" * 99] + list("CDEFGHIJKL"), "duet": True}) == {
        "title": "é" * 150, "artist": "", "singers": ["A", "B" * 60] + list("CDEFGHIJ")}, "cut to size; anything else is left out"
    # The modes: Standard is today's models and settings; Ultra fast processes once with a crossfade, except a duet's lead.
    assert settings("standard") == {"voices": (VOCALS, 2, 0), "lead": (KARAOKE, 2, 0)}
    assert settings("fast") == settings("fast", duet=True) == {"voices": (LIGHT, 2, 0), "lead": (KARAOKE, 2, 0)}
    assert settings("ultra") == {"voices": (LIGHT, 1, 1.0), "lead": (KARAOKE, 1, 1.0)}
    assert settings("ultra", duet=True) == {"voices": (LIGHT, 1, 1.0), "lead": (KARAOKE, 2, 0)}
    global MODELS
    kept = MODELS
    with tempfile.TemporaryDirectory() as tmp:
        MODELS = Path(tmp)
        (MODELS / LIGHT).touch()
        (MODELS / LIGHT).with_suffix(".yaml").touch()
        assert chosen("standard") == chosen(None) == "fast" and chosen("ultra") == "ultra", "a new install has Fast's only"
        for p in (MODELS / LIGHT, MODELS / LIGHT.replace(".ckpt", ".yaml"), MODELS / VOCALS):
            p.unlink(missing_ok=True)
        (MODELS / VOCALS).touch()
        (MODELS / VOCALS).with_suffix(".yaml").touch()
        assert chosen("fast") == chosen("ultra") == chosen("best") == chosen(None) == "standard", "no light model here yet"
        (MODELS / LIGHT).touch()
        assert chosen("fast") == "standard", "its settings file isn't here"
        (MODELS / LIGHT).with_suffix(".yaml").touch()
        assert chosen("fast") == "fast" and chosen("ultra") == "ultra" and chosen("standard") == "standard"
        assert chosen("standard", exact=True) == "standard"
        (MODELS / VOCALS).unlink()
        try:  # freed (#133): a Make again that asked for it fails, rather than overwrite the song made another way
            chosen("standard", exact=True)
            raise AssertionError("made another way than asked")
        except SongError as e:
            assert str(e).startswith("High quality’s model was removed") and chosen("standard") == "fast"
    MODELS = kept
    # Standard on an Apple-silicon Mac: MLX, and when it fails PyTorch makes the whole song (#92). Fast never uses it.
    global MLX, mlx_models, separate
    kept, ran = (MLX, mlx_models, separate, importlib.util.find_spec, MODELS), []

    def broken(*_):
        ran.append("mlx")
        raise RuntimeError("a test failure")

    def pytorch(wav, model, folder, *_):
        ran.append(model)
        (folder / "vocals.wav").touch()

    try:
        MLX, mlx_models, separate, importlib.util.find_spec = True, broken, pytorch, lambda name: True
        with tempfile.TemporaryDirectory() as tmp:
            MODELS = Path(tmp)  # a failure deletes the converted models: not this computer's
            two_models("mix.wav", Path(tmp), lambda m: None)
            assert ran == ["mlx", VOCALS, KARAOKE], ran
            ran.clear()
            two_models("mix.wav", Path(tmp), lambda m: None, "fast")
            assert ran == [LIGHT, KARAOKE], ran
    finally:
        MLX, mlx_models, separate, importlib.util.find_spec, MODELS = kept
    # An add-on's separation step: only voices.wav, in mono, and the rest is worked out from it.
    import soundfile as sf
    with tempfile.TemporaryDirectory() as tmp:
        tmp, mix = Path(tmp), np.stack([np.linspace(-0.5, 0.5, 4410), np.full(4410, 0.25)], 1).astype("float32")
        sf.write(tmp / "mix.wav", mix, 44100, subtype="FLOAT")
        sf.write(tmp / "lead.wav", mix, 44100, subtype="FLOAT")  # an older song's: not the step's

        def mono_voices(wav, folder, progress):
            progress("Peeling")
            sf.write(folder / "voices.wav", np.full((4410, 1), 0.25, "float32"), 44100, subtype="FLOAT")
        said = []
        assert split(tmp / "mix.wav", tmp, said.append, mono_voices) == 0.1 and said == ["Peeling"]
        back, lead = (sf.read(tmp / f"{n}.wav", dtype="float32", always_2d=True)[0] for n in ("backing", "lead"))
        assert np.allclose(back + lead, mix, atol=1e-6) and np.allclose(lead, 0.25), "lead is every voice"
        assert not (tmp / "bvox.wav").exists() and not list(tmp.glob("separate-*")), "no backing vocals, and its folder gone"
        try:
            split(tmp / "mix.wav", tmp, said.append, lambda wav, folder, progress: None)
            raise AssertionError("a step that wrote nothing")
        except SongError:
            pass
    assert is_duet(tagged("RAYE feat. Al Green")) and is_duet(tagged("Mina, Celentano")) and is_duet(tagged("Eminem (ft. Rihanna)"))
    assert not is_duet(tagged("Earth, Wind & Fire")) and not is_duet(tagged("Sublime")) and not is_duet(tagged(""))
    assert not is_duet({"artists": ["http://www.example.com/", "Frank Sinatra"]})
    assert not is_duet({"artists": ["Idina Menzel", "Disney"]})
    assert is_duet({"artists": ["Adriano Celentano, Mina, MinaCelentano"]}) and is_duet({"artists": ["Prince", "Princess Nokia"]})
    assert not is_duet({"artists": ["Earth, Wind & Fire"]}) and not is_duet({"artists": ["Tyler, The Creator"]})
    assert not is_duet({"artists": ["Jose Alfredo Jimenez", "José Alfredo Jiménez Sandoval"]})
    assert not is_duet({"artists": ["Oasis", "Noel Gallagher"], "description": "x\nProducer: Owen Morris\nProducer: Noel Gallagher"})
    # Producers who also write or perform might sing, and so might anyone with no listed role.
    assert is_duet({"artists": ["Bradley Cooper", "Lady Gaga"], "description": "Producer, Composer Lyricist: Lady Gaga"})
    assert is_duet({"artists": ["Lea Salonga", "Brad Kane", "Disney"], "description": "Producer: Tim Rice"})
    assert is_duet({"artists": ["Kid Rock", "Sheryl Crow"], "description": "Producer: Sheryl Crow\nVocals: Sheryl Crow"})
    # "Jr." belongs to the name before it, a chorus or cast isn't a singer, and three or more singers aren't a duet.
    assert not is_duet({"artists": ["Ray Parker, Jr."]}) and is_duet({"artists": ["Ray Parker, Jr., Sheryl Crow"]})
    for one in ["Cliff Edwards, Disney Studio Chorus", "Donny Osmond, Chorus - Mulan, Disney", "Ilene Woods, Cinderella's Mice Chorus",
                "Jonathan Groff, Original Broadway Cast of Hamilton", "Ben Platt, Original Broadway Cast of Dear Evan Hansen",
                "Daveed Diggs, Cast - The Little Mermaid, Disney", "Christina Aguilera, Lil' Kim, Mya, P!nk",
                "2Pac, Roger Troutman, Dr. Dre", "Al Bano & Romina Power"]:
        assert not is_duet({"artists": [one]}), one
    assert len(singers_of({"artists": ["2Pac, Roger Troutman, Dr. Dre"]})) == 3, "a group is still timed on every voice"
    for two in ["Lea Salonga, Brad Kane, Disney", "Mandy Moore, Zachary Levi, Disney", "Lady Gaga, Bradley Cooper"]:
        assert is_duet({"artists": [two]}), two
    # A card this build of torch has no kernels for must not be used, whatever torch.cuda.is_available() says.
    assert not has_kernels((5, 2), ["sm_61", "sm_70", "sm_75", "sm_80", "sm_86", "sm_90"])  # the CUDA 12.6 builds
    assert has_kernels((5, 2), ["sm_37", "sm_50", "sm_60", "sm_61", "sm_70", "sm_90", "compute_37"])  # CUDA 11.8
    assert has_kernels((6, 1), ["sm_60", "sm_70"]) and has_kernels((8, 9), ["sm_80", "sm_86"])
    assert not has_kernels((7, 5), ["sm_80", "sm_90"]), "a newer major version doesn't run backwards"
    assert not has_kernels((5, 2), ["compute_70"]), "PTX is compiled for its own version or newer"
    assert has_kernels((7, 5), ["compute_70"]) and has_kernels((9, 0), []), "a build that doesn't say what it has"
    assert has_kernels((12, 0), ["sm_75", "sm_80", "sm_90", "sm_100", "sm_120"]), "three digits: sm_120 is 12.0"
    assert has_kernels((10, 0), ["sm_100"]) and has_kernels((9, 0), ["sm_90a"])
    assert not has_kernels((12, 0), ["sm_90a", "compute_90a"]) and not has_kernels((10, 3), ["sm_100a"]), "exact card only"
    assert has_kernels((10, 3), ["sm_100f"]) and not has_kernels((12, 0), ["sm_100f"]), "a family runs on its own family"
    assert not has_kernels((12, 0), ["sm_61", "sm_70", "sm_75", "sm_80", "sm_86", "sm_90"]), "12.6 on a 50 series"
    assert tidy("Adele - Someone Like You (Official Music Video)") == "Adele - Someone Like You"
    assert tidy("Eagles - Hotel California (Live) [Official Video]") == "Eagles - Hotel California (Live)"
    assert norm("Livin’ On A Prayer!") == "livin on a prayer"
    hit = {"trackName": "Believe", "artistName": "Cher", "syncedLyrics": "x", "duration": 238}
    assert rank(hit, "Cher - Believe", "CherVEVO", 240)
    assert rank(hit, "Imagine Dragons - Believer", "ImagineDragonsVEVO", 204) is None
    assert rank({**hit, "artistName": "Brooks & Dunn"}, "Cher - Believe", "Cher", 240) is None
    for got, want in [
        (clean_names("In the End", "Linkin Park", "In the End", "Linkin Park",
                     {"trackName": "Linkin Park", "artistName": "In The End"}, ["In The End"]), ("In the End", "Linkin Park")),
        (clean_names("Linkin Park - In the End", "Linkin Park", None, None, None, ["In The End"] * 2),
         ("In the End", "Linkin Park")),
        (clean_names("Believe - Cher (Lyrics)", "Some Channel", None, None, hit, ["Cher"]), ("Believe", "Cher")),
        (clean_names("Believe - Live at Home", "Some Channel", None, None, hit, ["Cher"]), ("Believe", "Cher")),
        (clean_names("Luis Fonsi Despacito ft. Daddy Yankee (audio)", "Luis Fonsi", None, None, None, []),
         ("Despacito", "Luis Fonsi ft. Daddy Yankee")),
        (clean_names("My Song", "Some Band - Topic", None, None, None, []), ("My Song", "Some Band")),
    ]:
        assert got == want, (got, want)
    dirty = {**hit, "trackName": "Cher - Believe"}
    assert song_name(dirty) == "Believe" and rank(dirty, "Cher - Believe", "Cher", 238) == rank(hit, "Cher - Believe", "Cher", 238)
    assert song_name({**hit, "trackName": "Believe - Cher"}) == "Believe"
    both = {**hit, "trackName": "Believe - Cher", "artistName": "Believe - Cher"}
    assert rank(both, "Believe - Cher", "Cher", 238) is None
    live = {**hit, "trackName": "Believe (Live)"}
    assert rank(live, "Cher - Believe (Live)", "Cher", 250) > rank(hit, "Cher - Believe (Live)", "Cher", 250)
    assert parse_lrc("[ar:X]\n[00:12.50]Hello <00:13.00>there\n[00:20.00]\n[01:05.0][00:30.0]Again") == [
        (12.5, "Hello there"), (20.0, ""), (30.0, "Again"), (65.0, "Again")]
    shift, share = agree([12, 22, 32, 45, None], [10, 20, 30, 40, 50])
    assert shift == 2 and share == 0.75
    assert agree([1], [1]) == (0.0, 0.0)
    # LRCLIB's time for the middle line is wrong. Keep the voice's time only if its score is good.
    # It also mustn't run into the next line.
    for score, after, kept in ((0.8, 10.4, True), (0.3, 10.4, False), (0.8, 9.9, False)):
        voice = {(0, 0): (50, 60, 0.9), (1, 0): (500, 510, score), (2, 0): (520, 530, 0.9)}
        out, _, _ = follow_lrclib(range(1000), [[("a", "a")]] * 3, voice, [1.0, 19.0, after], [None] * 3, 0.0)
        assert ((1, 0) in out) == kept and out[(2, 0)] == voice[(2, 0)], (score, after, out)
    # Another LRCLIB entry is only tried if the first doesn't fit, and only used if it fits clearly better.
    def lrc(at, n=1, **more):
        return [{**hit, "id": at, "syncedLyrics": f"[00:{at:02}.00]x", "plainLyrics": "x", **more}] * n

    real = {k: globals()[k] for k in ("ask_lrclib", "time_words")}
    try:
        entries = [*lrc(2), *lrc(3), *lrc(4, 2), *lrc(5, duration=300), *lrc(6, trackName="Believe (Live)")]
        globals()["ask_lrclib"] = lambda *a, **k: entries
        assert [h["id"] for h in other_timings(lrc(2)[0], 238)] == [4, 3]
        for fits, want, used in (({2: 0.6, 3: 1, 4: 1}, 2, [2]), ({2: 0.19, 3: 0.2, 4: 0.37}, 4, [2, 4, 3]),
                                 ({2: 0.5, 3: 0.55, 4: 0.4}, 2, [2, 4, 3])):
            tried = []

            def stand_in(hear, lead, mix, rows, synced, exact):
                at = int(rows[0][0])
                tried.append(at)
                return [at], "check", {"lrclib_agrees": fits[at]}

            globals()["time_words"] = stand_in
            lines, _, stats = time_song("lead", "mix", lrc(2)[0], True, 238)
            assert (lines, tried, stats.get("other_entry")) == ([want], used, None if want == 2 else want), (fits, lines, tried)
        # Words handed over with line times that the voice can't place: each line at its own time, to be checked.
        own = own_entry("[00:01.00]Sing a line\n[00:03.50]and another\n[00:05.00]\n[00:09.00]last one", ("Tune", "Me"), 10)
        globals()["time_words"] = lambda *a: ([], "none", {"lrclib_agrees": 0.0, "lines": 3, "shown": 0})
        lines, timed, stats = time_song("lead", "mix", own, True, 10)
        assert (timed, stats["timed_by"], stats["shown"]) == ("check", "line times", 3), (timed, stats)
        assert [(x["t"], x["e"], " ".join(w["w"] for w in x["words"])) for x in lines] == \
            [(1.0, 3.5, "Sing a line"), (3.5, 5.0, "and another"), (9.0, 10, "last one")], lines
        assert all(w["all"] for x in lines for w in x["words"]), "lit whole: no word is timed"
        assert [(x["t"], x["e"]) for x in by_line([(1.0, "a"), (1.25, "b"), (9.8, "c")], 10)] == [(1.0, 1.25), (1.25, 9.25), (9.8, 10.3)], \
            "a supplied end, however soon, and 8 s at most; the last line half a second"
        placed = [{"t": 1.0, "e": 2.0, "words": []}] * 3  # every line placed (a short song): kept as the voice timed it
        globals()["time_words"] = lambda *a: (placed, "aligned", {"lrclib_agrees": 0.0})
        assert time_song("lead", "mix", own, True, 10)[:2] == (placed, "aligned")
    finally:
        globals().update(real)
    # A late word must not squash the words after it.
    assert spread([0, 10, 900], 0, 100) == [0, 10, 96]
    assert spread([50, 50, 50], 0, 100) == [50, 54, 58]
    tight = spread([5, 5, 5, 5], 10, 12)
    assert tight == sorted(tight) and tight[0] >= 10 and tight[-1] <= 12
    assert [w[1] for w in words_of("Don’t stop 99")] == ["don't", "stop", ""]
    assert words_of("Così corazón niño") == [("Così", "cosi"), ("corazón", "corazon"), ("niño", "nino")]
    same = {"trackName": "Gangnam Style", "artistName": "Gangnam Style"}
    assert clean_names("PSY - GANGNAM STYLE(강남스타일) M/V", "officialpsy", None, None, same, []) == ("GANGNAM STYLE", "PSY")
    korean = {**hit, "syncedLyrics": "[00:01.00]나는 사나이"}
    assert rank(korean, "Cher - Believe", "Cher", 238) is None
    assert clean_names("PSY - GANGNAM STYLE(강남스타일) M/V", "officialpsy", None, None, None, []) == ("GANGNAM STYLE", "PSY")
    # The right length beats a longer name.
    assert rank(hit, "Cher - Believe (Live)", "Cher", 239) > rank({**live, "duration": 250}, "Cher - Believe (Live)", "Cher", 239)
    assert credits({"artists": ["http://www.example.com/", "Frank Sinatra", "Frank Sinatra"]}) == ("Frank Sinatra", "Frank Sinatra")
    assert in_brackets(words_of("Stay (oh, (yeah) baby) with (me)")) == [False, True, True, True, False, True]
    import torch
    deaf = {"lead": lambda: torch.zeros(500, 29)}  # hears nothing useful, so the backing phrase lights up all at once
    text = words_of("Sing (la la)")
    lead_line = {"i": 0, "t": 2.0, "e": 3.0, "words": [{"w": "Sing", "t": 2.0, "e": 3.0}]}
    real, globals()["place"] = place, lambda *a: {}
    try:
        got, precise, whole = add_backing(deaf, [text], [in_brackets(text)], [lead_line], [2.0], 0, 10)
    finally:
        globals()["place"] = real
    assert (precise, whole) == (0, 1) and [w["t"] for w in got[0]["words"]] == [2.0, 3.0, 3.0] and got[0]["e"] == 3.9
    assert [bool(w.get("bg")) for w in got[0]["words"]] == [False, True, True]
    import numpy as np
    one, two = np.eye(8)[0], np.eye(8)[1]
    assert two_voices([two, two, two, one, one, one, two, one]) == [0, 0, 0, 1, 1, 1, 0, 1]
    assert two_voices([one] * 9) is None and two_voices([one, two]) is None and two_voices([one, two], force=True) is None
    assert two_voices([one] * 9, force=True) is None  # all the same: no two groups, even when forced
    close = np.array([[1, 0]] * 4 + [[1, 1e-4]] * 4, dtype=np.float32)  # nearly equal float32 prints stay apart
    close /= np.linalg.norm(close, axis=1, keepdims=True)
    assert two_voices(list(close), force=True) == [0, 0, 0, 0, 1, 1, 1, 1]
    guest = [one] * 9 + [two] + [one] * 8 + [two, one]  # a guest with 2 lines out of 20 is found
    assert two_voices(guest) == [int(p is two) for p in guest]
    rng = np.random.default_rng(1)
    solo = [v / np.linalg.norm(v) for v in rng.normal(0, 0.15, (20, 8)) + one]  # one singer, louder and softer lines
    assert two_voices(solo) is None and len(set(two_voices(solo, force=True))) == 2
    near = (0.8 * one + 0.6 * two)  # unlike groups, but too alike or too small to split unless the host asked
    for prints in ([one, near] * 5, [one] * 24 + [two]):
        assert two_voices(prints) is None and two_voices(prints, force=True) == [int(p is not one) for p in prints]
    # Every line of the first singer (forced, as their voice is near the second's) is flagged and sounds like both,
    # but marking them both would leave that singer no line of their own, so they stay theirs. The second singer has
    # lines of their own, so their flagged line, which sounds like both, is both. The last line is too short to tell.
    toward = (0.4 * one + two) / np.linalg.norm(0.4 * one + two)
    prints = [near, two, two, two, near, two, two, near, toward, None]
    together = [True, False, False, False, True, False, False, True, True, False]
    assert who_sings(prints, together, force=True) == [0, 1, 1, 1, 0, 1, 1, 0, 2, 0]
    # The first line is flagged and sounds like both, so voice 0 is whoever sings first on their own.
    mid = (one + two) / np.sqrt(2)
    assert who_sings([mid, two, two, one, one, two, one, two], [True] + [False] * 7) == [2, 0, 0, 1, 1, 0, 1, 0]
    # Lines too short to tell: after singer 1 and a shared line, an unflagged one is singer 1's, and a flagged one is both.
    prints = [mid, two, two, one, one, two, one, two, one, mid, None, None]
    together = [True] + [False] * 8 + [True, False, True]
    assert who_sings(prints, together) == [2, 0, 0, 1, 1, 0, 1, 0, 1, 2, 1, 2]
    # A flagged line that clearly sounds like one singer keeps that singer.
    assert who_sings([one, two, two, one, one, two, one, two], [True] + [False] * 7) == [0, 1, 1, 0, 0, 1, 0, 1]
    # The first voice sings both lines, and the second only joins in on the second line.
    noise = np.random.default_rng(0).normal(0, 0.1, (2, 100000))
    noise[1, :50000] = 0
    words = [{"words": [{"w": "a", "t": t, "e": t + 1}]} for t in (0.5, 4.0)]
    assert sung_together(noise, 16000, words) == [False, True]
    assert sung_together(noise * [[1], [0.1]], 16000, words) == [False, False]  # faint traces don't count
    # A file type's music and words, through the helper's job: the words are timed and never looked up, the original
    # saved is the reader's audio as it was, and Make again uses the same words. Models and the server are stood in for.
    import shutil
    import tempfile
    import types
    import requests
    os.environ["HOST_KEY"] = "check"  # nothing is sent anywhere
    import helper as h  # its own copy of this file, as make
    m, tmp, saved, deleted, broken, looked = h.make, Path(tempfile.mkdtemp()), {}, [], set(), []

    def put(song, name, path):
        saved[song, name] = Path(path).read_bytes()

    def get(song, name, path, most=None):
        if name in broken or (song, name) not in saved:
            raise requests.HTTPError(response=types.SimpleNamespace(status_code=500 if name in broken else 404))
        Path(path).write_bytes(saved[song, name])
        return Path(path)

    def copied(wav, folder, progress, step=None):  # no models: each track is the clip itself
        if step is None or getattr(step, "func", None) is m.two_models:  # OpenSing's own: models can't be freed meanwhile (#133)
            try:
                with m.making(wait=False):
                    raise AssertionError("separated without holding making()")
            except BlockingIOError:
                pass
        for name in ("backing", "lead", "bvox", "voices"):
            shutil.copyfile(wav, folder / f"{name}.wav")
        return 1.0

    def lookup(info, wanted, duration, original=None):  # finds nothing, and says it was asked
        looked.append(wanted[0])
        return None, False, []

    def time_words(hear, lead, mix, rows, synced, exact=False):  # each line where it says, or at 0
        return [{"t": t or 0, "e": (t or 0) + 1, "words": [{"w": w, "t": t or 0, "e": (t or 0) + 1} for w in text.split()]}
                for t, text in rows if text], "aligned", {"lrclib_agrees": None}

    def no_video(*a, **k):
        raise AssertionError("made as a karaoke video")

    def store(song, folder, progress):  # a store that has one song, and replaces it
        if song != "sStore00000":
            return None
        for name in h.PARTS:
            (folder / name).write_text('{"lines": []}' if name == "lyrics.json" else "x")
        return {"title": "Kept", "artist": "Store", "duration": 1, "lyrics": "none", "stats": {}, "files": list(h.PARTS)}

    def mixer(path, folder, progress):  # writes its audio where the maker writes its own: in the way, if they shared
        shutil.copyfile(music / "Tune.wav", folder / "mix.wav")
        return {"audio": folder / "mix.wav", "words": ["Hi there"]}

    def run(job):
        done = h.run_job({"title": "Tune", "artist": "Me", **job}, lambda step: None)
        lines = json.loads(saved.pop((job["id"], "lyrics.json")))["lines"] if done["type"] == "done" else None
        return done, lines and [(x["t"], " ".join(w["w"] for w in x["words"])) for x in lines]

    real = [(m, {k: getattr(m, k) for k in ("split", "lyrics_for", "time_words", "WORK", "DATA")}), (h.addons, {k: getattr(h.addons, k) for k in ("fetch", "original")}),
            (h, {k: getattr(h, k) for k in ("put", "get", "requests", "karaoke_video")}), (h.library, {k: getattr(h.library, k) for k in ("FORMATS", "path_of")})]
    try:
        m.WORK, m.DATA, m.split, m.lyrics_for, m.time_words = tmp / "work", tmp, copied, lookup, time_words
        h.put, h.get, h.karaoke_video, h.addons.fetch = put, get, no_video, store
        h.addons.original = lambda song, folder: Path(shutil.copyfile(music / "Other.wav", folder / "kept.wav"))  # a store's original
        h.requests = types.SimpleNamespace(HTTPError=requests.HTTPError, delete=lambda url, **k: deleted.append(url) or types.SimpleNamespace(raise_for_status=lambda: None))
        music = tmp / "music"
        music.mkdir()
        ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=1", music / "Tune.wav")  # a short clip, made here
        ffmpeg("-f", "lavfi", "-i", "sine=frequency=880:duration=1", music / "Other.wav")  # and another recording of it
        (music / "Tune.txt").write_text("Sing a line\nand another one\n", encoding="utf-8")
        (music / "Timed.wav").write_bytes((music / "Tune.wav").read_bytes())
        (music / "Timed.txt").write_text("[ar:Me]\n[00:00.20]Sing a line\n[00:00.60]and another one\n", encoding="utf-8")
        (music / "Clip.mp4").write_bytes(b"")
        words = h.addons.load_folder(HERE.parent / "addons" / "banana-words")._formats[0]
        gone = {"name": "gone", "read": lambda path, folder, progress: {"audio": str(folder / "missing.wav"), "words": ["Hi"]}}
        h.library.FORMATS = {".txt": words, ".mp4": {"name": "mixer", "read": mixer}, ".gone": gone}
        h.library.path_of = lambda folder, song: {"fTune000000": music / "Tune.txt", "fTimed00000": music / "Timed.txt",
                                                  "fClip000000": music / "Clip.mp4", "fGone000000": music / "x.gone"}.get(song)
        clip = (music / "Tune.wav").read_bytes()
        done, lines = run({"id": "fTune000000"})
        assert done["type"] == "done" and lines == [(0, "Sing a line"), (0, "and another one")], (done, lines)
        assert saved["fTune000000", "original"] == clip and saved["fTune000000", "words.txt"] == b"Sing a line\nand another one"
        (music / "Tune.txt").unlink()  # the music folder is gone: Make again needs only what was saved
        assert run({"id": "fTune000000", "remake": True})[1] == lines
        assert run({"id": "fTimed00000"})[1] == [(0.2, "Sing a line"), (0.6, "and another one")]
        assert run({"id": "fClip000000"})[1] == [(0, "Hi there")], "an .mp4 a file type reads is not a karaoke video"
        assert saved["fClip000000", "original"] == clip, "the reader's own mix.wav, as it wrote it"
        done = run({"id": "fGone000000", "where": "elsewhere"})[0]
        assert done == {"type": "failed", "id": "fGone000000", "error": {"code": "song.typeAudio", "type": "gone"}, "here": True}, done
        assert looked == [], "songs with their words never look them up"
        # Audio the host uploads comes before the music folder and any store. It is the same song, so it is made with
        # the words saved with it, which stay as they are; a song with none has its words looked up as usual.
        other, kept = (music / "Other.wav").read_bytes(), saved["fTune000000", "words.txt"]
        saved["fTune000000", "upload"] = saved["sStore00000", "upload"] = other
        assert run({"id": "fTune000000", "upload": True})[1] == lines and saved["fTune000000", "original"] == other
        assert saved["fTune000000", "words.txt"] is kept and looked == []
        # A file type's song whose first make fails keeps its words, so audio uploaded for it then is made with them.
        def fails(*a, **k):
            raise SongError("Couldn't separate it")
        saved.pop(("fTimed00000", "words.txt"))
        m.split = fails
        assert run({"id": "fTimed00000"})[0]["type"] == "failed"
        m.split = copied
        saved["fTimed00000", "upload"] = other
        assert run({"id": "fTimed00000", "upload": True})[1] == [(0.2, "Sing a line"), (0.6, "and another one")] and looked == []
        # Made later as plain audio (its file type switched off): the saved words aren't its own any more.
        paths, h.library.path_of = h.library.path_of, lambda folder, song: music / "Tune.wav"
        deleted.clear()
        assert run({"id": "fTimed00000"})[0]["type"] == "done" and looked == ["Tune"] and deleted[-1].endswith("/fTimed00000/words.txt"), deleted
        # A song still listed while its music folder is gone (an unplugged disk) says so.
        h.library.path_of = lambda folder, song: music / "Unplugged.wav"
        assert run({"id": "fTimed00000"})[0]["error"] == {"code": "song.noFile"}
        # One of OpenSing's own sentences is text here, and a key with values for the pages: also from a song made on
        # Modal, which has no words (en.json) and sends it back pickled.
        import pickle
        own = Said("files.reading", done=1200, total=3000)
        assert own == "Reading your music: 1,200 of 3,000 new files" and wire(SongError(own)) == {"code": "files.reading", "done": 1200, "total": 3000}
        assert wire("An add-on's words") == "An add-on's words" == wire(SongError("An add-on's words")) and wire(OSError(28, "Disk full")) == "[Errno 28] Disk full" and pickle.loads(pickle.dumps(own)) == own
        words, globals()["english"] = english, lambda: {}
        try:
            far = pickle.dumps(Said("song.trackShape", track="lead")), str(SongError(Said("song.tooLong")))
        finally:
            globals()["english"] = words
        assert wire('{"code": "BUSY"}') == '{"code": "BUSY"}' and in_english(wire(own)) == own and in_english("Busy") == "Busy"
        assert wire(pickle.loads(far[0])) == {"code": "song.trackShape", "track": "lead"} and wire(far[1]) == {"code": "song.tooLong"}, far
        h.library.path_of = paths
        looked.clear()
        done = run({"id": "sStore00000", "upload": True})[0]
        assert done["title"] == "Tune" and looked == ["Tune"] and ("sStore00000", "words.txt") not in saved, done
        # Make again of a song whose original only its store keeps.
        done = run({"id": "sOrig000000", "remake": True})[0]
        assert done["type"] == "done" and saved["sOrig000000", "original"] == other, done
        # Saved words that are empty, or that can't be fetched, fail it here: they are never looked up instead.
        saved["fTune000000", "words.txt"] = b""
        assert run({"id": "fTune000000", "remake": True})[0]["error"] == {"code": "song.savedWords", "why": "it is empty"}
        broken.add("words.txt")
        done = run({"id": "fTune000000", "remake": True, "where": "elsewhere"})[0]
        assert done == {"type": "failed", "id": "fTune000000", "error": {"code": "song.savedFetch"}, "here": True}, done
        # A store's copy of a song takes away words saved with an older one.
        assert run({"id": "sStore00000"})[0]["type"] == "done" and deleted[-1].endswith("/sStore00000/words.txt"), deleted
        # A credits step: what it says is used as if the source had said it, a failure or junk changes nothing (and
        # the details say so), and the host's own choice of a duet or not is kept.
        seen = []

        def made(answer, duet=None, info=None):
            looked.clear()
            step = lambda song: seen.append(song) or (answer(song) if callable(answer) else answer)
            done = m.make(tmp / "credits", lambda s: None, music / "Tune.wav", info, "Tune", "Me", duet=duet, steps={"credits": ("Tidy", step)})
            return done["title"], done["artist"], done["stats"]["credited_duet"], done["stats"]["steps"]["credits"], looked and looked[0]

        assert made({"title": "  New   Tune ", "singers": ["Ann", "Bob", "Ann"]}) == ("New Tune", "Me", True, "Tidy", "New Tune")
        assert seen[-1] == {"title": "Tune", "artist": "Me", "singers": ["me"], "duet": None, "source": "file"}, seen
        assert made({"artist": "Ann & Bob"})[1:3] == ("Ann & Bob", False), "one act, as a source's artist would be"
        assert made({"singers": ["Ann", "Bob"]}, duet=False)[2] is False, "the host said one singer"
        assert made({"singers": ["Ann"]}, duet=True)[2] is True, "the host said a duet"
        assert made(None) == ("Tune", "Me", False, "Tidy", "Tune")
        for junk in ("Tune", {"title": ""}, {"title": 3}, {"singers": "Ann, Bob"}, lambda song: 1 / 0):
            assert made(junk) == ("Tune", "Me", False, "OpenSing (Tidy failed)", "Tune"), junk
        info = {"track": "Tune", "artists": ["Me"], "title": "Me - Tune (Official Video)", "channel": "MeVEVO", "album": "", "duration": 1}
        assert made({"title": "Tune (feat. Bob)"}, info=info)[:3] == ("Tune (feat. Bob)", "Me ft. Bob", False), "its title as it said; the artist tidied as ever"
        assert seen[-1]["source"] == "search" and seen[-1]["artist"] == "Me"
        assert made({"singers": ["Cher", "Cher Lloyd", "cher"]})[2] is True, "its singers are counted as given, each once"
        assert made({"title": "Right"}, info={**info, "artists": []})[:2] == ("Right", "Me"), "no artist: the new title still"
        # With a lyrics match: a changed artist is looked up without the old channel, and the step's names are kept.
        asked = []
        m.lyrics_for = lambda info, wanted, duration, original=None: asked.append(wanted) or (
            {"trackName": "Tune", "artistName": "Ann", "syncedLyrics": "[00:00.10]La la", "plainLyrics": "La la", "duration": 1}, False, ["Ann"])
        assert m.make(tmp / "credits", lambda s: None, music / "Tune.wav", None, "Tune", "Me")["artist"] == "Ann", "a match renames it without a step"
        assert made({"artist": "Ann ft. Bob"}, info=info)[:2] == ("Tune", "Ann ft. Bob") and asked[-1] == ("Tune", "Ann ft. Bob"), asked
        assert made({"title": "Tuned"}, info=info)[:2] == ("Tuned", "Me") and asked[-1] == ("Tuned", "Me MeVEVO"), asked
        assert made({"artist": "Bob"})[:2] == ("Tune", "Bob") and asked[-1] == ("Tune", "Bob"), "an upload's too"
        # A tracks step: it gets the tracks about to be kept and the song; an edit is saved, and a bad one (another
        # length, NaN, far too loud, a file gone or not a plain file, a failure, or tracks the encoder refuses) leaves
        # OpenSing's own tracks saved, and the details say so. OpenSing's tracks are never changed.
        import numpy as np
        import soundfile as sf
        given, m.lyrics_for, encoder = [], lookup, m.ffmpeg

        def touched(edit, refuse=False):
            def step(tracks, song, progress):
                given.append((sorted(tracks), song))
                lead, rate = sf.read(tracks["lead"], dtype="float32", always_2d=True)
                return edit(tracks, lead, rate)

            def picky(*args):  # an encoder that refuses the step's copies
                if refuse and any("tracks-" in str(x) for x in args):
                    raise SongError(Said("song.audio"))
                return encoder(*args)
            m.ffmpeg, song = picky, tmp / "tracks"
            try:
                done = m.make(song, lambda s: None, music / "Tune.wav", None, "Tune", "Me", steps={"tracks": ("Clean", step)})
            finally:
                m.ffmpeg = encoder
            assert np.array_equal(sf.read(song / "lead.wav")[0], sf.read(song / "mix.wav")[0]), "OpenSing's own lead as it was"
            assert not list(song.glob("tracks-*")), "the copies gone"
            for part in ("lead", "backing"):
                ffmpeg("-i", song / f"{part}.m4a", song / f"{part}-heard.wav")
            lead, back = (sf.read(song / f"{p}-heard.wav")[0] for p in ("lead", "backing"))
            return done["stats"]["steps"]["tracks"], round(float(np.sqrt(np.mean(lead ** 2) / np.mean(back ** 2))), 1)

        assert touched(lambda tracks, lead, rate: sf.write(tracks["lead"], lead / 2, rate, subtype="FLOAT") or "halved") == ("Clean", 0.5)
        assert given[-1] == (["backing", "bvox", "lead"], {"title": "Tune", "artist": "Me", "duet": False, "duration": 1.0}), given
        assert touched(lambda tracks, lead, rate: sf.write(tracks["lead"], lead / 2, rate, subtype="FLOAT") or lead) == ("Clean", 0.5), "a note that isn't text"
        for bad in (lambda tracks, lead, rate: sf.write(tracks["lead"], lead[:len(lead) // 2], rate),
                    lambda tracks, lead, rate: sf.write(tracks["lead"], lead * np.nan, rate, subtype="FLOAT"),
                    lambda tracks, lead, rate: sf.write(tracks["lead"], lead * 1e25, rate, subtype="FLOAT"),
                    lambda tracks, lead, rate: sf.write(tracks["lead"], lead[:, :1], rate, subtype="FLOAT"),
                    lambda tracks, lead, rate: sf.write(tracks["bvox"], lead, rate // 2, subtype="FLOAT"),
                    lambda tracks, lead, rate: sf.write(tracks["lead"], lead / 2, rate, subtype="FLOAT") or tracks["bvox"].unlink(),
                    lambda tracks, lead, rate: sf.write(tracks["lead"], lead / 2, rate, subtype="FLOAT") or (tracks["lead"].parent / "x").mkdir(),
                    lambda tracks, lead, rate: sf.write(tracks["lead"], lead / 2, rate, subtype="FLOAT") or 1 / 0):
            assert touched(bad) == ("OpenSing (Clean failed)", 1.0), bad
        assert touched(lambda tracks, lead, rate: sf.write(tracks["lead"], lead / 2, rate, subtype="FLOAT"), refuse=True) == ("OpenSing (Clean failed)", 1.0)
    finally:
        for module, values in real:
            for k, v in values.items():
                setattr(module, k, v)
        h.addons.loaded.pop("banana-words", None)
        shutil.rmtree(tmp, ignore_errors=True)
    print("All checks passed")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING)
    ap = argparse.ArgumentParser()
    ap.add_argument("video_id", nargs="?")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        check()
    elif a.video_id and VIDEO_ID.fullmatch(a.video_id):
        import banana
        folder = WORK / f"{a.video_id}-test"  # not the folder the helper uses, because it deletes that one
        folder.mkdir(parents=True, exist_ok=True)
        done = make(folder, lambda s: print("...", s, flush=True), *banana.download(a.video_id, folder))
        print(json.dumps(done, ensure_ascii=False, indent=2))
    else:
        ap.error("give a banana's id (put -- first if it starts with a dash), or --check")
