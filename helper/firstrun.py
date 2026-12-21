"""First run: installs what makes songs on this computer (PyTorch, audio-separator) and downloads the models.

The app runs this before anything else and shows its progress, so OpenSing isn't used half set up. It carries on where
it stopped: a model that was half downloaded continues from there.

  python firstrun.py --status   says quickly whether anything is missing (one JSON line)
  python firstrun.py --base     installs only what the party needs, so OpenSing can open while the rest comes (#168)
  python firstrun.py            installs and downloads what's missing, one JSON line per update
  python firstrun.py --mode fast   the same, and that mode's models if they aren't here (Settings, make.MODES)
  python firstrun.py --check
"""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from make import DATA, HERE, KARAOKE, LIGHT, MLX, MODELS, MODES, UNMIXX, UNMIXX_FILES, VOCALS, VOICEPRINT, making

MIRROR = "https://github.com/nomadkaraoke/python-audio-separator/releases/download/model-configs/"
UVR = "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/"
KARAOKE_YAML = KARAOKE.replace(".ckpt", "_config.yaml")
VOCALS_YAML = VOCALS.replace(".ckpt", ".yaml")
LIGHT_YAML = LIGHT.replace(".ckpt", ".yaml")
# The same file as LIGHT (same SHA-256), from its author, at a fixed version
LIGHT_HF = "https://huggingface.co/KimberleyJSN/melbandroformer/resolve/ac9b0614ab3cd7f77219e18ba494dfd93956c348/MelBandRoformer.ckpt"
# (where it goes in models, where it comes from, its size, SHA-256, what to call it on screen)
TIMING, FULL_TIMING = "checkpoints/model.pt", 1262047414  # torchaudio's MMS_FA, in torch.hub's folder (make.py)
FILES = [
    (KARAOKE, [MIRROR + KARAOKE, UVR + KARAOKE], 913096801,
     "1de20d459332fe8869aeb01327a31df0032262706e1365114e852dc271779813", "the lead vocal model"),
    (VOCALS, [MIRROR + VOCALS, UVR + VOCALS], 639331213,
     "5b84f37e8d444c8cb30c79d77f613a41c05868ff9c9ac6c7049c00aefae115aa", "the vocals model"),
    (LIGHT, [MIRROR + LIGHT, LIGHT_HF], 913106900,
     "87201f4d31afb5bc79993230fc49446918425574db48c01c405e44f365c7559e", "the lighter vocals model"),
    (TIMING, ["https://dl.fbaipublicfiles.com/mms/torchaudio/ctc_alignment_mling_uroman/model.pt"],
     FULL_TIMING, "20ef12963ab4924bef49ac4fc7f58ad5da2ee43b2c11bc8c853c9b90ecdbc680", "the word timing model"),
    ("voxceleb_resnet34_LM.onnx", [VOICEPRINT[0]], 26530309, VOICEPRINT[1], "the duet voice model"),
    (KARAOKE_YAML, [MIRROR + KARAOKE_YAML, UVR + "mdx_model_data/mdx_c_configs/" + KARAOKE_YAML], 1726,
     "b35077d94861f068097cce1a5e54633c055e7dcc2613eade4e4dc7c7c9c3f48b", "a model's settings"),
    (VOCALS_YAML, [MIRROR + VOCALS_YAML, UVR + "mdx_model_data/mdx_c_configs/" + VOCALS_YAML], 2273,
     "2bfdd16c656bd9519aba757cc4f8834b7ede675eb1e00ec4772d74ae1c41af7f", "a model's settings"),
    (LIGHT_YAML, [MIRROR + LIGHT_YAML], 944,
     "b958b29c8f7195f0d86bee6759a33980db675c4ecaf2fcaa80fa125828e6cd38", "a model's settings"),
    *[(f"unmixx/{Path(n).name}", [UNMIXX + n], None, h, "the duet model") for n, h in UNMIXX_FILES.items()],
    # audio-separator looks for this list before loading a model. It changes upstream, so it has no checksum.
    ("download_checks.json", ["https://raw.githubusercontent.com/TRvlvr/application_data/main/filelists/download_checks.json"],
     None, None, "the models list"),
]
# MLX only makes Standard faster (#92), so a Mac it won't install on carries on without it: why is kept here, and it's
# tried again a day later (an update installed offline, a download that broke).
NO_MLX = MODELS.parent / "mlx-not-installed.txt"
NO_SWITCH = MODELS.parent / "pytorch-not-switched.txt"  # Windows' other PyTorch build failed to install (#134)
RETRY = 24 * 3600  # either is tried again a day later, and meanwhile the app starts with what it has


def waited(failed, now=None):
    return not failed.exists() or (now or time.time()) - failed.stat().st_mtime > RETRY


def mlx_wanted(mode=None, now=None):
    """MLX makes High quality (id standard) on an Apple-chip Mac, so it's installed when that mode is chosen or its model
    is here: not by every Mac at setup."""
    return MLX and waited(NO_MLX, now) and (mode == "standard" or (MODELS / VOCALS).is_file())


PACKAGES = ["torch", "torchaudio", "audio_separator", "keyring", "sounddevice", "uv"]  # uv: add-ons' libraries (libraries.py)
# What the party itself needs (#168): the helper, add-ons' secrets and the voice mix. Installed first, in a minute or
# so, then OpenSing opens and the rest (PyTorch, the models) comes in the background.
BASE = ["websockets", "requests", "keyring", "sounddevice", "numpy", "scipy"]
# The background run's latest line, for the helper: a song asked for meanwhile says how far it is (helper.wait_ready).
STATE = MODELS.parent / "getting-ready.json"


def say(**update):
    print(json.dumps(update), flush=True)
    if "text" in update:
        try:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps(update), encoding="utf-8")
        except OSError:
            pass  # only a nicer message


def missing_base():
    importlib.invalidate_caches()
    return [p for p in BASE if importlib.util.find_spec(p) is None]


def install_base():
    """BASE, at the versions the full install uses (the platform's list as constraints), so it replaces none of them."""
    say(stage="packages", text="Getting ready. This takes a minute or two")
    reqs = HERE / ("requirements-mac.txt" if sys.platform == "darwin" else "requirements-win.txt")
    p = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-c", str(reqs), *BASE],
                       capture_output=True, text=True, encoding="utf-8")
    if p.returncode:
        raise RuntimeError("Installing the packages failed:\n" + "\n".join((p.stdout + p.stderr).splitlines()[-15:]))


RECORD = "downloaded.json"  # in the models folder: each model OpenSing downloaded, with its checksum


def record(models):
    try:
        return json.loads((models / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_record(models, done):
    tmp = models / (RECORD + ".new")  # replaced whole, so --status never reads it half written
    tmp.write_text(json.dumps(done, indent=1), encoding="utf-8")
    for wait in (.05, .2, 1, None):  # Windows refuses while --status is reading it, for a moment
        try:
            return tmp.replace(models / RECORD)
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def note(models, changes):
    """Changes entries of the record ({name: its checksum, or None to remove it}), read again and written whole under a
    lock of its own, so two setups at once (an admin reload) keep each other's. Returns the record as it is now."""
    models.mkdir(parents=True, exist_ok=True)
    with making(lock=models / (RECORD + ".lock")):
        done = record(models)
        for name, value in changes.items():
            if value is None:
                done.pop(name, None)
            else:
                done[name] = value
        save_record(models, done)
        return done


def mode_files(mode):
    """A mode's every-voice model and its settings file. The other models are the same in every mode."""
    return {MODES[mode][0], MODES[mode][0].replace(".ckpt", ".yaml")}


VOICE_FILES = set().union(*map(mode_files, MODES))


def stale(models, f, done):
    """Not there, not at full size, or a different version from the one in FILES. Checksums are checked when a file is
    downloaded and recorded then, so this is quick. A model at half size (shrink) counts as its full-size self."""
    if f[3] and (packed := done.get(f[0], "")).startswith(f"fp16:{f[3]}:"):  # fp16:sha:size[:its own sha], at half
        # precision, or still full size, checked when downloaded, if shrink stopped between its record and the file
        return not (p := models / f[0]).exists() or p.stat().st_size not in (int(packed.split(":")[2]), f[2])
    return not (p := models / f[0]).exists() or (f[2] and p.stat().st_size != f[2]) or (f[3] and done.get(f[0]) != f[3])


HALF = [TIMING, KARAOKE, VOCALS, LIGHT]  # the models shrink saves at half precision


def shrink(models=MODELS, lock=None):
    """Each model in HALF saved at half precision, once, after it's downloaded and checked. The word timing model: 631 MB
    less, none of its weights changes (checked here) (#137). The separation models: half their size (#133), their tracks
    within 62 dB of the full-size ones on the bench; their rotary angles stay full, as audio-separator's own fp16 keeps
    them. Each loads back at full precision (into PyTorch's float32 weights, and make.MLX_RUN for MLX), so only the
    storage changes. Not hosted smaller: the timing model's licence doesn't allow passing it on (CC-BY-NC), and the
    separation models come from audio-separator's mirrors. Recorded as fp16:<its sha in FILES>:<size>:<sha of the
    smaller file>, which make.halved checks at each load instead of audio-separator's checksum."""
    held = making(wait=False, lock=lock)
    try:
        held.__enter__()  # two setups at once (an admin reload) don't share a .new file, nor convert during a song
    except OSError:  # held, or the lock can't be taken: tried again at the next start
        return
    try:
        _shrink(models)
    finally:
        held.__exit__(None, None, None)


def _shrink(models):
    done = record(models)  # read with the lock held: another setup may have just converted
    for name, _, size, sha, what in [f for f in FILES if f[0] in HALF]:
        p, rec = models / name, done.get(name, "")
        if rec.startswith(f"fp16:{sha}:") and rec.count(":") == 2 and p.is_file() and p.stat().st_size == int(rec.split(":")[2]):
            note(models, {name: f"{rec}:{sha256_of(p)}"})  # made smaller before #133: its checksum, for make.halved
            continue
        if not (rec == sha or rec.startswith(f"fp16:{sha}:")) or not p.is_file() or p.stat().st_size != size:
            continue  # only the file FILES names, checked when downloaded, still at full size
        import torch
        say(stage="models", text=f"Making {what} smaller. Only the first time")
        tmp = p.with_name(p.name + ".new")
        try:
            if sha256_of(p) != sha:  # changed since it was checked: downloaded again, not made smaller
                note(models, {name: None})
                continue
            full = torch.load(p, map_location="cpu", weights_only=True)
            half = {k: v.half() if v.is_floating_point() and not k.endswith("rotary_embed.freqs") else v
                    for k, v in full.items()}
            if name == TIMING and any(not torch.equal(half[k].to(v.dtype), v) for k, v in full.items()):
                continue  # a different file: kept as it is
            del full
            torch.save(half, tmp)
            note(models, {name: f"fp16:{sha}:{tmp.stat().st_size}:{sha256_of(tmp)}"})  # first: stale() takes either size
            tmp.replace(p)
        except Exception as e:  # a full disk, a file in use: the full-size one still works, and it's tried next start
            say(stage="models", text=f"{what.capitalize()} stays full size for now: {e}")
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def modes_here(models=MODELS):
    """The modes whose models are downloaded, the ones every mode uses included."""
    done = record(models)
    return [m for m in MODES if not any(stale(models, f, done) for f in FILES
                                        if f[0] not in VOICE_FILES or f[0] in mode_files(m))]


def missing_files(models=MODELS, mode=None):
    """Models to download. Of the every-voice models, those of the modes this computer has, and mode's: a new install
    gets Fast's (#93). On disk at full size counts as having a mode, so models from before the record was kept are
    checked and recorded rather than replaced. The model itself is what counts: a missing settings file is just fetched."""
    done = record(models)
    file = {f[0]: f for f in FILES}
    have = [m for m in MODES if (p := models / MODES[m][0]).is_file() and p.name in file  # or made smaller (shrink),
            and (file[p.name][2] in (None, p.stat().st_size) or done.get(p.name, "").startswith("fp16:"))]  # any version
    want = set().union(*map(mode_files, have + [mode or ("fast" if not have else have[0])]))
    return [f for f in FILES if (f[0] not in VOICE_FILES or f[0] in want) and stale(models, f, done)]


def only_old(old, new, models=MODELS):
    """The files on disk that old's models use and new's don't, after the host switched from old to new (#133):
    {name: bytes}. Fast and Ultra fast share theirs, so between those it's nothing."""
    return {n: p.stat().st_size for n in sorted(mode_files(old) - mode_files(new)) if (p := models / n).is_file()}


def free(old, new, models=MODELS, lock=None):
    """Deletes only_old(old, new), and returns the bytes it frees. Refuses while a song is being separated (make.making)
    and unless new's models are all here, so songs always have a mode to be made in. Choosing old again, or making a song
    again with it, downloads them again (missing_files counts only the modes on disk)."""
    held = making(wait=False, lock=lock)
    try:
        held.__enter__()  # first: two frees at once can't each delete the other's mode
    except BlockingIOError:
        raise RuntimeError("A song is being made. Try again when it’s done.") from None
    except OSError as e:  # the lock itself: nothing is deleted unless it's sure no song is being made
        raise RuntimeError(f"Couldn’t check whether a song is being made, so nothing was removed: {e}") from None
    try:
        done = record(models)
        if any(stale(models, f, done) for f in FILES if f[0] in mode_files(new)):  # at the size downloaded, too
            raise RuntimeError("The models of the way songs are made now aren't all here yet, so nothing was removed.")
        files, freed = only_old(old, new, models), 0
        try:
            for name, size in files.items():
                note(models, {name: None})  # first: a file left half removed is downloaded again, not trusted
                for p in (models / name, models / (name + ".part")):
                    p.unlink(missing_ok=True)
                freed += size
        except OSError as e:
            raise RuntimeError(f"Couldn’t remove {name}: {e}") from None
        return freed
    finally:
        held.__exit__(None, None, None)


def losing(old, new, models=MODELS):
    """The modes whose every-voice model free(old, new) deletes, as admin names them: Standard and Fast share one."""
    gone = only_old(old, new, models)
    return [m for m in MODES if MODES[m][0] in gone]


def old_files(models=MODELS):
    """Models OpenSing downloaded before that it no longer uses, after an update replaced them. Only ever these."""
    return [name for name in record(models) if name not in {f[0] for f in FILES}]


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 24):
            h.update(chunk)
    return h.hexdigest()


def missing_packages(mode=None):
    importlib.invalidate_caches()
    missing = [p for p in PACKAGES + ["mlx_audio_separator"] * mlx_wanted(mode) if importlib.util.find_spec(p) is None]
    failed = not waited(NO_SWITCH) and NO_SWITCH.read_text(encoding="utf-8").startswith("Kept")
    wait = not waited(NO_SWITCH) and not (failed and sys.platform == "win32" and torch_mixed())
    return missing + ["torch"] if "torch" not in missing and not wait and torch_args() else missing


def nvidia():
    """True for an NVIDIA card the CUDA 12.6 build runs (6.1 to 9.0, as has_kernels in make.py), "cu128" for a Blackwell
    card (RTX 50 series: 10.0 and up), which only the CUDA 12.8 build runs (#89), False when there's no driver or no
    such card (a GTX 900 series card is made on the processor), None when the driver is there but doesn't answer."""
    import shutil
    exe = shutil.which("nvidia-smi")
    if not exe:
        return False
    try:
        out = subprocess.run([exe, "--query-gpu=compute_cap", "--format=csv,noheader"], capture_output=True, text=True,
                             timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        caps = [float(c) for c in out.split()]
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if caps and any(c >= 10 for c in caps):
        return "cu128"
    return any(6.1 <= c <= 9.0 for c in caps) if caps else None


# Windows' PyTorch. torch 2.8 for CUDA 12.6 still supports older cards such as the GTX 1060; Blackwell cards (RTX 50
# series) need its CUDA 12.8 build, 0.5 GB bigger, so only they get it (#89); the processor's build is the same versions
# from PyPI. Installs from before #133 also have torchvision, which nothing OpenSing runs loads.
TORCH = ["torch==2.8.0", "torchaudio==2.8.0"]
BUILD = {True: "cu126", "cu128": "cu128"}  # what nvidia() says: the build for it


def torch_args(card=..., have=None):
    """pip's arguments to give this Windows PC its PyTorch build, or None when it has it (#134): CUDA 12.6 for an NVIDIA
    card it runs, CUDA 12.8 for a Blackwell card (#89), else the processor's build, 6 GB smaller. A PC that can't tell
    keeps what it has, and a new one gets CUDA 12.6, as before. pip replaces nothing until it has downloaded it all.
    card (... asks nvidia-smi) and have (the installed version): for the checks."""
    if sys.platform != "win32" and card is ...:
        return None
    have = torch_versions(have)
    card = nvidia() if card is ... else card
    if have["torch"] and not build(have["torch"]):  # the processor's: CUDA only for a card it's sure of
        want = BUILD.get(card, "")
    elif card is False:
        want = ""
    else:
        want = BUILD.get(card) or build(have["torch"]) or "cu126"
    if all(have.values()) and {build(v) for v in have.values()} == {want}:
        return None  # both, of the build it wants: a missing one or the other build's is installed again
    index = ["--extra-index-url", f"https://download.pytorch.org/whl/{want}"] if want else []
    pins = [f"{p}+{want}" for p in TORCH] if want else TORCH
    return [*index, *(["--force-reinstall", "--no-deps"] if any(have.values()) else []), *pins]


def build(version):
    """cu126, cu128, or "" for the processor's (which can say +cpu)."""
    return m[1] if (m := re.search(r"\+(cu\d+)", version)) else ""


def torch_versions(have=None):
    """{torch, torchaudio: the version installed or ""}. have: one version for both, or this, for the checks."""
    import importlib.metadata
    if isinstance(have, dict):
        return have
    importlib.invalidate_caches()  # pip may have just changed them
    out = {}
    for name in (p.split("==")[0] for p in TORCH):
        try:
            out[name] = importlib.metadata.version(name) if have is None else have
        except importlib.metadata.PackageNotFoundError:
            out[name] = ""
    return out


def torch_mixed():
    """One of the two, or both builds at once, as a switch cut short by a full disk leaves them: repaired at the next
    start rather than a day later."""
    have = torch_versions()
    return any(have.values()) and (not all(have.values()) or len({build(v) for v in have.values() if v}) > 1)


def prune_torch(lib=None):
    """Deletes the libraries PyTorch keeps for building extensions, 2.6 GB on Windows (#134): OpenSing builds none, and
    compiling runs only on the Mac. torch*.lib and c10*.lib stay, the ones an extension links first."""
    if lib is None:
        spec = importlib.util.find_spec("torch")
        if not spec or not spec.submodule_search_locations:
            return
        lib = Path(spec.submodule_search_locations[0]) / "lib"
    for f in lib.glob("*.lib"):
        if not f.name.lower().startswith(("torch", "c10")):
            try:
                f.unlink()
            except OSError:
                pass  # in use or read-only: next time


# Packages installs before 0.2.7 got and 0.2.7 dropped (#175), about 140 MB: only these are ever removed (#194).
DROPPED = ["scikit-learn", "narwhals", "threadpoolctl", "onnx-weekly", "ml-dtypes", "onnx2torch-py313", "torchvision",
           "pillow", "Cython", "julius", "resampy", "samplerate", "diffq" if sys.platform == "darwin" else "diffq-fixed"]
# Installed without their requirements (install_packages), so what they list keeps nothing, unless an add-on needs them
NO_DEPS = ["audio-separator", "librosa", "mlx-audio-separator"]
PRUNED = MODELS.parent / "old-packages-removed.txt"  # tried once, and never again: what stays only takes disk space


def own_python():
    """Whether this is the helper's own Python (runtime-paths.mjs): the data folder's once installed, else helper/.venv."""
    want = Path(os.environ["OPENSING_DATA"]) / "python" if os.environ.get("OPENSING_DATA") else HERE / ".venv"
    return sys.prefix != sys.base_prefix and Path(sys.prefix).resolve() == want.resolve()


def addon_needs(data=DATA):
    """What every add-on here asks pip for ("needs", app/addons.mjs), off ones too. Raises when the list of add-ons, or
    the addon.json of one it names (installed or local), can't be read: then nothing is removed."""
    state = data / "addons.json"
    state = json.loads(state.read_text(encoding="utf-8")) if state.exists() else {}
    root = data / "addons"
    listed = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")] if root.exists() else []  # raises
    folders = {root / n for n in state.get("installed", {})} | set(map(Path, state.get("local", [])))  # must be there
    needs = []
    for folder in folders | {p for p in listed if (p / "addon.json").exists()}:
        about = json.loads((folder / "addon.json").read_text(encoding="utf-8"))
        n = [] if about.get("pack") is True or about.get("needs") is None else about["needs"]  # a pack installs nothing
        needs += n if isinstance(n, list) else [n]
    if not all(isinstance(n, str) for n in needs):
        raise ValueError("an add-on's needs aren't package names")
    return needs


def dropped(dists, needs):
    """The packages of DROPPED installed (dists: [(name, [requirement], [file] or None)]) that nothing kept needs. Kept:
    every other package, the add-ons' needs, and all they require in turn, with the extras asked for, and a package of
    DROPPED that shares a file with a kept one (onnx-weekly installs onnx's own files), with what it requires too.
    Raises on anything it can't read, or two copies of a package, so that nothing is removed then."""
    from packaging.requirements import Requirement

    def name(n):
        if not isinstance(n, str) or not n.strip():
            raise ValueError("a package without a name")
        return re.sub(r"[-_.]+", "-", n).lower()
    requires = {name(n): [Requirement(r) for r in rs] for n, rs, _ in dists}
    if len(requires) != len(dists):
        raise ValueError("a package is installed twice")
    files = {name(n): fs for n, _, fs in dists}

    def owned(n):
        if files[n] is None:
            raise ValueError(f"{n} doesn't list its files")
        return {str(f).replace("\\", "/").lower() for f in files[n]}
    listed = {name(n) for n in DROPPED + NO_DEPS}
    todo = [(n, "") for n in requires if n not in listed]
    for r in map(Requirement, needs):
        if r.marker is None or r.marker.evaluate({"extra": ""}):
            todo += [(name(r.name), e) for e in ("", *r.extras)]
    done = set()
    while True:  # until nothing more is kept
        while todo:
            n, extra = todo.pop()
            if (n, extra) not in done:
                done.add((n, extra))
                for r in requires.get(n, []):
                    if r.marker.evaluate({"extra": extra}) if r.marker else not extra:
                        todo += [(name(r.name), e) for e in ("", *r.extras)]
        kept = {n for n, _ in done}
        gone = [name(n) for n in DROPPED if name(n) in requires and name(n) not in kept]
        shared = set().union(*(owned(n) for n in requires if n not in gone))
        todo = [(n, "") for n in gone if owned(n) & shared]  # kept for its files: what it requires is kept too
        if not todo:
            return [n for n in DROPPED if name(n) in gone]


def prune_packages(dists=None, needs=None, lock=None, run=subprocess.run):
    """Uninstalls dropped() once, at the first start after an update to 0.2.7 or later, from the helper's own Python
    only, and never during a song. A new install has nothing from before, so it's only marked. Whatever happens, it
    isn't tried again, and the app starts. dists, needs, lock and run: for the checks."""
    try:
        if PRUNED.exists() or (dists is None and not own_python()):
            return
    except OSError:
        return
    held = making(wait=False, lock=lock)
    try:
        held.__enter__()
    except OSError:  # a song is being made, or the lock can't be taken: next start
        return
    try:
        try:
            PRUNED.parent.mkdir(parents=True, exist_ok=True)
            mark = open(PRUNED, "x", encoding="utf-8")  # only one setup goes on, even two at once
        except OSError:
            return
        try:
            import importlib.metadata
            import sysconfig
            if dists is None:  # where pip looks, and only there
                here = list(dict.fromkeys(sysconfig.get_paths()[k] for k in ("purelib", "platlib")))
                dists = [(d.metadata["Name"], d.requires or [], d.files) for d in importlib.metadata.distributions(path=here)]
            new = not any(isinstance(n, str) and re.sub(r"[-_.]+", "-", n).lower() == "audio-separator" for n, *_ in dists)
            names, why = ([], "nothing, a new install") if new else (dropped(dists, addon_needs() if needs is None else needs), "")
        except Exception as e:  # anything unclear: all kept
            names, why = [], f"nothing, as it couldn't tell what still needs them: {e}"
            say(stage="packages", text=f"Packages OpenSing no longer uses stay, as it couldn't tell what still needs them: {e}")
        try:
            with mark:
                mark.write(f"Tried once to remove the packages OpenSing no longer uses: {', '.join(names) or why or 'none here'}\n")
        except OSError:
            return
        if names:
            say(stage="packages", text="Removing packages OpenSing no longer uses")
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PIP_")} | {"PIP_CONFIG_FILE": os.devnull}
            try:  # -I and no pip settings: nothing from outside chooses another Python or adds packages to remove
                p = run([sys.executable, "-I", "-m", "pip", "uninstall", "-y", "-q", "--disable-pip-version-check", *names],
                        env=env, capture_output=True, text=True, timeout=60,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                lines = ((p.stderr or "") + (p.stdout or "")).split()
                problem = p.returncode and (" ".join(lines)[-300:] or f"pip stopped ({p.returncode})")
            except Exception as e:
                problem = str(e)
            if problem:
                say(stage="packages", text=f"Some packages OpenSing no longer uses stay: {problem}")
    finally:
        held.__exit__(None, None, None)


def install_packages(mode=None):
    """pip, with progress. Mac and Windows need different PyTorch builds (requirements-mac.txt says why), and
    audio-separator and librosa come without their own requirements (requirements-win.txt says why)."""
    mac = sys.platform == "darwin"
    torch = torch_args()
    runs = [torch] if torch else []  # first, so the rest finds it and doesn't fetch another build
    runs.append(["-r", HERE / ("requirements-mac.txt" if mac else "requirements-win.txt")])
    runs.append(["--no-deps", "audio-separator==0.49.0", "librosa==1.0.1"])
    if mlx_wanted(mode) and importlib.util.find_spec("mlx_audio_separator") is None:  # last, so it's the only one that can fail without stopping the setup
        runs.append(["--no-deps", "--require-hashes", "-r", HERE / "requirements-mlx.txt"])
    for args in runs:
        p = subprocess.Popen([sys.executable, "-m", "pip", "install", "--progress-bar", "raw", "--disable-pip-version-check",
                              *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
        name, tail = "", []
        for line in p.stdout:
            tail = (tail + [line.rstrip()])[-15:]
            if m := re.match(r"\s*Downloading (\S+?)(?:-\d[^ ]*)?\.(?:whl|tar\.gz)\b", line):
                name = m[1]
            elif m := re.match(r"Progress (\d+) of (\d+)", line):
                say(stage="packages", text=f"Downloading {name}", done=int(m[1]), total=int(m[2]))
            elif line.startswith("Installing collected packages"):
                say(stage="packages", text="Installing the packages. This takes a few minutes")
        if p.wait() and args[-1] == HERE / "requirements-mlx.txt":
            NO_MLX.parent.mkdir(parents=True, exist_ok=True)
            NO_MLX.write_text("Standard is made with PyTorch, because installing MLX failed:\n" + "\n".join(tail), encoding="utf-8")
        elif p.returncode and "--force-reinstall" in args and not torch_mixed():  # a switch: pip replaces nothing until it has it all
            NO_SWITCH.parent.mkdir(parents=True, exist_ok=True)
            NO_SWITCH.write_text("Kept this PyTorch build, because installing the other failed:\n" + "\n".join(tail), encoding="utf-8")
        elif p.returncode:  # a repair that failed too (only torch, or both builds): no song can be timed without it
            raise RuntimeError("Installing the packages failed:\n" + "\n".join(tail))
        elif args[-1] == HERE / "requirements-mlx.txt":
            NO_MLX.unlink(missing_ok=True)
        elif "--force-reinstall" in args and torch_args():  # pip chose another build (its own settings): a day later
            NO_SWITCH.write_text("pip installed a PyTorch build other than the one asked for", encoding="utf-8")
        elif "--force-reinstall" in args:
            NO_SWITCH.unlink(missing_ok=True)


def download(urls, dest, size, sha256, report):
    """Into dest.part, carrying on from what's already there, then checked and renamed."""
    import requests
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    problem = None
    for url in urls:
        have = part.stat().st_size if part.exists() else 0
        try:
            with requests.get(url, stream=True, timeout=60, headers={"Range": f"bytes={have}-"} if have else {}) as r:
                if r.status_code != 416:  # 416: there's nothing more to get
                    r.raise_for_status()
                    if r.status_code != 206:
                        have = 0  # this server starts again from the beginning
                    total = size or have + int(r.headers.get("Content-Length") or 0)
                    with open(part, "ab" if have else "wb") as f:
                        for chunk in r.iter_content(1 << 20):
                            f.write(chunk)
                            have += len(chunk)
                            report(have, total)
            problem = None
            break
        except requests.RequestException as e:
            problem = e
    if problem:
        print(problem, file=sys.stderr)  # the details, for the log on the setup screen
        raise RuntimeError(f"Couldn't download {dest.name}.")
    if sha256:
        if sha256_of(part) != sha256:
            part.unlink()
            raise RuntimeError(f"The download of {dest.name} was damaged. Try again")
    for wait in range(20):  # Windows' antivirus reads a big new file for a moment after it's written (#168)
        try:
            return part.replace(dest)
        except PermissionError:
            if wait == 19:
                raise
            time.sleep(1)


def download_models(models=MODELS, mode=None):
    """What's missing (missing_files), and mode's models if they aren't here."""
    for name in old_files(models):
        say(stage="models", text="Removing a model OpenSing no longer uses")
        for p in (models / name, models / (name + ".part")):
            p.unlink(missing_ok=True)
        note(models, {name: None})
    done = note(models, {})
    # Models already here from before the record was kept: checked once, then recorded, instead of downloaded again.
    for name, _, size, sha, what in missing_files(models, mode):
        p = models / name
        if p.exists() and (not size or p.stat().st_size == size) and name not in done:
            say(stage="models", text=f"Checking {what}")
            if not sha or sha256_of(p) == sha:
                note(models, {name: sha})
    # Small files first: a mode's model is then the last of it to arrive, so a cut leaves no mode half there.
    todo = sorted(missing_files(models, mode), key=lambda f: f[2] or 0)
    total = sum(f[2] or 0 for f in todo)
    before = 0
    began, last = time.monotonic(), [0.0]
    for i, (name, urls, size, sha, what) in enumerate(todo, 1):
        def report(done, file_total, what=what, i=i):
            now = time.monotonic()
            if now - last[0] < 0.5 and done < file_total:
                return  # twice a second is plenty, and STATE is written each time
            last[0] = now
            got = before + min(done, file_total) if total else done
            # Seconds left at the speed so far, over every model in this run (#168). A download carried on from a cut
            # makes it a little hopeful at first.
            left = round((total - got) * (now - began) / got) if total and got and now - began > 5 else None
            say(stage="models", text=f"Downloading {what}" + (f" ({i} of {len(todo)})" if len(todo) > 1 else ""),
                done=got, total=total or file_total, left=left)
        download(urls, models / name, size, sha, report)
        note(models, {name: sha})
        before += size or 0


def get_models(mode=None, models=MODELS, lock=None):
    """download_models, then shrink. A model shrink finds damaged is downloaded again in the same run."""
    for _ in range(3):  # each shrink may find one damaged, the first may skip a busy lock
        download_models(models, mode)
        shrink(models, lock)
        if not missing_files(models, mode):
            return
    raise RuntimeError("A model was damaged after it was downloaded. Try again")


def check():
    global FILES, NO_SWITCH, torch_mixed, torch_args
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    try:
        # A half-downloaded file carries on from where it stopped, and the result is checked.
        name, urls, size, sha, _ = next(f for f in FILES if f[0] == KARAOKE_YAML)
        full = tmp / "full.yaml"
        download(urls, full, size, sha, lambda d, t: None)
        (tmp / (name + ".part")).write_bytes(full.read_bytes()[:500])
        seen = []
        download(urls, tmp / name, size, sha, lambda d, t: seen.append((d, t)))
        assert (tmp / name).read_bytes() == full.read_bytes() and seen[0][0] > 500 and seen[-1] == (size, size), seen
        # A damaged download is thrown away.
        (tmp / "bad.yaml.part").write_bytes(b"x" * size)
        try:
            download(urls, tmp / "bad.yaml", size, sha, lambda d, t: None)
            raise AssertionError("a damaged file was kept")
        except RuntimeError:
            assert not (tmp / "bad.yaml.part").exists() and not (tmp / "bad.yaml").exists()
        # No connection: a plain message, for the setup screen.
        try:
            download(["http://127.0.0.1:9/x"], tmp / "x", None, None, lambda d, t: None)
            raise AssertionError("a failed download passed")
        except RuntimeError as e:
            assert str(e).startswith("Couldn't download x")
        assert any(f[0] == KARAOKE_YAML for f in missing_files(tmp / "empty"))
        # Updates: a model changed in FILES is downloaded again, and one no longer in FILES is deleted, but nothing
        # OpenSing didn't download. Here with the small settings files, in a folder of their own.
        real, models = FILES, tmp / "models"
        FILES = [f for f in real if f[0] in (KARAOKE_YAML, VOCALS_YAML)]
        try:
            (models / "mine.txt").parent.mkdir()
            (models / "mine.txt").write_text("the host's own file")
            (models / VOCALS_YAML).write_bytes(full.read_bytes())  # wrong content, but no record of it yet
            download_models(models, "standard")  # its settings file is one of Standard's
            assert not missing_files(models, "standard") and (models / VOCALS_YAML).read_bytes() != full.read_bytes(), "checked, then replaced"
            assert set(record(models)) == {KARAOKE_YAML, VOCALS_YAML}
            changed = list(FILES[0]); changed[3] = "0" * 64
            FILES = [tuple(changed), FILES[1]]
            assert [f[0] for f in missing_files(models)] == [KARAOKE_YAML], "a new version of a model is downloaded again"
            FILES = FILES[1:]
            assert old_files(models) == [KARAOKE_YAML]
            download_models(models)
            assert not (models / KARAOKE_YAML).exists() and (models / "mine.txt").exists() and not old_files(models)
        finally:
            FILES = real
        # Modes: a new install gets Fast's every-voice model, one with Standard's keeps it, and a mode asked for is added.
        FILES = [(n, [], None, None, "") for n in [*VOICE_FILES, KARAOKE_YAML]]
        try:
            mine = tmp / "modes"
            assert {f[0] for f in missing_files(mine)} == mode_files("fast") | {KARAOKE_YAML}
            mine.mkdir()
            (mine / VOCALS).write_text("x")
            assert {f[0] for f in missing_files(mine)} == {VOCALS_YAML, KARAOKE_YAML}, "Standard's settings, not Fast"
            (mine / VOCALS_YAML).write_text("x")
            assert {f[0] for f in missing_files(mine)} == {KARAOKE_YAML} and modes_here(mine) == [], "the lead's is missing"
            (mine / KARAOKE_YAML).write_text("x")
            assert modes_here(mine) == ["standard"]
            assert {f[0] for f in missing_files(mine, "ultra")} == mode_files("ultra")
        finally:
            FILES = real
        # Freeing a mode's models after a switch (#133): only the files the old mode uses and the new one doesn't.
        both, voices = tmp / "both", VOICE_FILES | {KARAOKE, KARAOKE_YAML}
        both.mkdir()
        for n in voices:
            (both / n).write_bytes(b"x" * 3)
        save_record(both, {n: "sha" for n in voices})
        FILES = [(n, [], 3, "sha", "") for n in voices]  # 3 bytes each, as downloaded
        assert set(only_old("standard", "fast", both)) == set(only_old("standard", "ultra", both)) == {VOCALS, VOCALS_YAML}
        assert set(only_old("fast", "standard", both)) == set(only_old("ultra", "standard", both)) == {LIGHT, LIGHT_YAML}
        assert only_old("fast", "ultra", both) == only_old("ultra", "fast", both) == only_old("fast", "fast", both) == {}, "the same model"
        assert losing("standard", "fast", both) == ["standard"] and losing("fast", "standard", both) == ["fast", "ultra"], "both named"
        lock = tmp / "making.lock"
        with making(lock=lock):
            try:
                free("standard", "fast", both, lock)
                raise AssertionError("freed while a song is being made")
            except RuntimeError as e:
                assert "being made" in str(e)
        with making(lock=tmp):  # a lock that can't be taken at all: a song is still made, but nothing is freed
            try:
                free("standard", "fast", both, tmp)
                raise AssertionError("freed without the lock")
            except RuntimeError as e:
                assert str(e).startswith("Couldn’t check")
        (both / LIGHT).write_bytes(b"x" * 2)
        try:
            free("standard", "fast", both, lock)
            raise AssertionError("freed with the new mode's model cut short")
        except RuntimeError as e:
            assert "aren't all here" in str(e)
        (both / LIGHT).write_bytes(b"x" * 3)
        assert (both / VOCALS).is_file()
        (both / (VOCALS + ".part")).write_bytes(b"x")
        assert free("standard", "fast", both, lock) == 6  # the model and its settings, 3 bytes each
        left = {p.name for p in both.iterdir()}
        assert not left & {VOCALS, VOCALS_YAML, VOCALS + ".part"} and {LIGHT, LIGHT_YAML, KARAOKE, KARAOKE_YAML} <= left
        assert VOCALS not in record(both) and LIGHT in record(both) and KARAOKE in record(both)
        try:
            assert not missing_files(both), "a freed mode isn't fetched at the next start"
            assert {f[0] for f in missing_files(both, "standard")} == mode_files("standard"), "but is when chosen again"
            try:
                free("fast", "standard", both, lock)
                raise AssertionError("freed with the new mode's models missing")
            except RuntimeError as e:
                assert "aren't all here" in str(e) and (both / LIGHT).is_file(), "songs always have a mode"
        finally:
            FILES = real
        assert not missing_packages(), "this computer has the packages"
        # Windows' PyTorch build (#134): CUDA for a card it runs, the processor's otherwise, and unsure keeps what's there.
        cu, cpu = "2.8.0+cu126", "2.8.0"
        assert torch_args(True, cu) is None and torch_args(None, cu) is None and torch_args(False, cpu) is None
        assert torch_args(False, "2.8.0+cpu") is None and torch_args(None, cpu) is None and torch_args(True, "") [:1] == ["--extra-index-url"], "unsure keeps it; new gets CUDA"
        assert torch_args(None, "")[:1] == ["--extra-index-url"], "a new PC that can't tell gets CUDA, as before"
        assert torch_args(True, {"torch": cu, "torchaudio": ""})[-2:] == [p + "+cu126" for p in TORCH], "one missing"
        assert torch_args(None, {"torch": cpu, "torchaudio": cu})[-2:] == TORCH, "a mixed build follows torch's"
        new = torch_args(False, "")
        assert new == ["torch==2.8.0", "torchaudio==2.8.0"], new
        switch = torch_args(False, cu)
        assert switch[:2] == ["--force-reinstall", "--no-deps"] and switch[2:] == new, switch
        assert torch_args(True, cpu)[0] == "--extra-index-url" and "torch==2.8.0+cu126" in torch_args(True, cpu), "a card added"
        # Blackwell (#89): CUDA 12.8, for a new PC, a switch from 12.6 or the processor's, and back for an older card.
        b = "2.8.0+cu128"
        assert torch_args("cu128", "") == ["--extra-index-url", "https://download.pytorch.org/whl/cu128", "torch==2.8.0+cu128",
                                           "torchaudio==2.8.0+cu128"], torch_args("cu128", "")
        assert torch_args("cu128", cu)[1:4] == ["https://download.pytorch.org/whl/cu128", "--force-reinstall", "--no-deps"]
        assert "torch==2.8.0+cu128" in torch_args("cu128", cpu)
        assert torch_args("cu128", b) is None and torch_args(None, b) is None, "unsure keeps 12.8"
        assert "torch==2.8.0+cu126" in torch_args(True, b) and torch_args(False, b)[-2:] == TORCH
        assert not torch_mixed() and build(b) == "cu128" and build("2.8.0+cpu") == build(cpu) == ""
        failed = tmp / "pytorch-not-switched.txt"
        assert waited(failed)
        failed.write_text("offline")
        assert not waited(failed) and waited(failed, time.time() + RETRY + 1), "a failed switch waits a day"
        # A failed PyTorch run (#133): a switch keeps the build there, but a repair of half an install stops the setup.
        kept = NO_SWITCH, torch_mixed, torch_args, subprocess.Popen

        class Pip:
            def __init__(self, cmd, **_):
                self.stdout, self.returncode = iter(["no network\n"]), int("--force-reinstall" in cmd)

            def wait(self):
                return self.returncode
        try:
            NO_SWITCH, subprocess.Popen = tmp / "switch.txt", Pip
            torch_args = lambda: ["--force-reinstall", "--no-deps", *TORCH]
            for mixed in (False, True):
                torch_mixed = lambda: mixed
                try:
                    install_packages()
                    assert not mixed, "only torch, and the setup said it was ready"
                    assert NO_SWITCH.read_text(encoding="utf-8").startswith("Kept"), "a failed switch keeps the build"
                except RuntimeError:
                    assert mixed, "a failed switch stopped the setup"
        finally:
            NO_SWITCH, torch_mixed, torch_args, subprocess.Popen = kept
        timing = next(f for f in FILES if f[0] == TIMING)
        (tmp / TIMING).parent.mkdir(parents=True, exist_ok=True)
        (tmp / TIMING).write_bytes(b"x" * 5)
        assert stale(tmp, timing, {TIMING: f"fp16:{timing[3]}:10"}) and not stale(tmp, timing, {TIMING: f"fp16:{timing[3]}:5"}), "a cut file"
        assert not stale(tmp, (TIMING, [], 5, timing[3], ""), {TIMING: f"fp16:{timing[3]}:3"}), "still full size: recorded, not yet replaced"
        # Models at half size (#133, #137), with small tensors: once, after the checksum, rotary angles kept full, the
        # timing model only if no weight changes, and still a mode that's here.
        import torch
        from make import SongError, halved
        small = tmp / "small"
        (small / TIMING).parent.mkdir(parents=True)
        torch.save({"w": torch.tensor([.1, .5]), "l.rotary_embed.freqs": torch.tensor([.1]), "n": torch.tensor([3])},
                   small / VOCALS)
        torch.save({"w": torch.tensor([.1])}, small / TIMING)  # .1 isn't exact at half precision
        FILES = [(n, [], (small / n).stat().st_size, sha256_of(small / n), "a model") for n in (VOCALS, TIMING)]
        FILES.append((LIGHT, [], 9, "light", "a model"))
        try:
            lock, sha = tmp / "shrink.lock", FILES[0][3]
            save_record(small, {f[0]: f[3] for f in FILES[:2]} | {VOCALS: "other"})
            shrink(small, lock)
            assert (small / VOCALS).stat().st_size == FILES[0][2], "only the file FILES names"
            save_record(small, {f[0]: f[3] for f in FILES[:2]})
            with making(lock=lock):  # another setup converting, or a song being made: left for the next start
                shrink(small, lock)
            assert (small / VOCALS).stat().st_size == FILES[0][2] and record(small)[VOCALS] == sha, "not while locked"
            original = (small / VOCALS).read_bytes()
            (small / VOCALS).write_bytes(original[:-1] + bytes([original[-1] ^ 1]))  # damaged since it was checked
            shrink(small, lock)
            assert VOCALS not in record(small) and stale(small, FILES[0], record(small)), "downloaded again, not converted"
            (small / VOCALS).write_bytes(original)
            save_record(small, {f[0]: f[3] for f in FILES[:2]})
            timing_bytes = (small / TIMING).read_bytes()
            shrink(small, lock)
            w = torch.load(small / VOCALS, weights_only=True)
            assert [w[k].dtype for k in w] == [torch.float16, torch.float32, torch.int64], w
            size = (small / VOCALS).stat().st_size
            assert record(small)[VOCALS] == f"fp16:{sha}:{size}:{sha256_of(small / VOCALS)}" and halved(small, FILES[0])
            assert (small / TIMING).read_bytes() == timing_bytes and record(small)[TIMING] == FILES[1][3], "changed: kept"
            assert not any(stale(small, f, record(small)) for f in FILES[:2]) and not (small / (VOCALS + ".new")).exists()
            assert [f[0] for f in missing_files(small)] == [], "High quality's model at half size is still High quality"
            shrink(small, lock)
            assert torch.load(small / VOCALS, weights_only=True)["w"].dtype == torch.float16, "once"
            net = torch.nn.Linear(2, 1)
            net.load_state_dict({"weight": w["w"][None], "bias": w["l.rotary_embed.freqs"]})
            assert net.weight.dtype == torch.float32, "loads back at full precision"
            assert not halved(small, FILES[1]) and not halved(small, FILES[2]), "full size, or not there: as before"
            half = (small / VOCALS).read_bytes()
            FILES[0] = (VOCALS, [], FILES[0][2], "0" * 64, "a model")  # a new version of the model in FILES
            assert not halved(small, FILES[0]) and (small / VOCALS).is_file() and stale(small, FILES[0], record(small))
            assert [f[0] for f in missing_files(small)] == [VOCALS], "that model again, not another mode's"
            assert modes_here(small) == [], "the old version doesn't count as here"
            FILES[0] = (VOCALS, [], len(original), sha, "a model")
            (small / VOCALS).write_bytes(half[:-1] + bytes([half[-1] ^ 1]))  # the same size, a bit flipped
            assert not halved(small, FILES[0]) and not (small / VOCALS).exists(), "damaged: deleted, so it's fetched again"
            (small / VOCALS).write_bytes(half[:-1] + bytes([half[-1] ^ 1]))
            kept_unlink, Path.unlink = Path.unlink, lambda *a, **k: (_ for _ in ()).throw(PermissionError("in use"))
            try:
                halved(small, FILES[0])
                raise AssertionError("a damaged file that couldn't be deleted was loaded")
            except SongError as e:
                assert "Restart OpenSing" in str(e)
            finally:
                Path.unlink = kept_unlink
            assert not stale(tmp, timing, {TIMING: f"fp16:{timing[3]}:5:{'1' * 64}"}), "both forms of the record"
            # The timing model, in its folder: a record from #137 gets its checksum at the next start, then it's checked.
            exact = tmp / "exact"
            (exact / TIMING).parent.mkdir(parents=True)
            torch.save({"w": torch.tensor([.5])}, exact / TIMING)
            FILES[1] = (TIMING, [], (exact / TIMING).stat().st_size, sha256_of(exact / TIMING), "a model")
            save_record(exact, {TIMING: FILES[1][3]})
            shrink(exact, lock)
            old = record(exact)[TIMING].rsplit(":", 1)[0]
            save_record(exact, {TIMING: old})  # as #137 recorded it
            assert not halved(exact, FILES[1]) and (exact / TIMING).is_file(), "no checksum yet: loaded as before"
            shrink(exact, lock)
            assert record(exact)[TIMING] == f"{old}:{sha256_of(exact / TIMING)}" and halved(exact, FILES[1])
            # A damaged full model that shrink finds is downloaded again in the same run, even after a first shrink
            # that skipped a busy lock.
            fetch, got, shrinks = tmp / "fetch", [], []
            fetch.mkdir()
            (fetch / VOCALS).write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
            save_record(fetch, {VOCALS: sha})
            kept_download, kept_shrink = download, shrink
            globals()["download"] = lambda urls, dest, size, sha, report: got.append(dest.write_bytes(original))
            globals()["shrink"] = lambda *a: shrinks.append(1) if not shrinks else kept_shrink(*a)
            try:
                FILES = [FILES[0]]
                get_models("standard", fetch, lock)  # busy: ready, with the full file as downloaded
                assert not got and shrinks
                get_models("standard", fetch, lock)  # the next start's finds it damaged
            finally:
                globals()["download"], globals()["shrink"] = kept_download, kept_shrink
            assert len(got) == 1 and halved(fetch, FILES[0]) and not missing_files(fetch, "standard")
            # Two setups at once: each change is made to the record as it is then, so neither loses the other's.
            note(fetch, {"a": "1"})
            save_record(fetch, record(fetch) | {"b": "2"})  # the other setup
            now = note(fetch, {"a": None, "c": "3"})
            assert {"b", "c", VOCALS} <= set(now) and "a" not in now and now == record(fetch)
        finally:
            FILES = real
        lib = tmp / "torchlib"
        lib.mkdir()
        for name in ("dnnl.lib", "torch_cpu.lib", "c10.lib", "torch_cpu.dll"):
            (lib / name).write_text("x")
        prune_torch(lib)
        assert sorted(f.name for f in lib.iterdir()) == ["c10.lib", "torch_cpu.dll", "torch_cpu.lib"]
        # Packages 0.2.7 dropped (#194): once, only those on the list that nothing kept needs, never a crash.
        global PRUNED

        def dist(n, *requires, files=None):
            return n, list(requires), files or [f"{n}/__init__.py", f"{n}.dist-info/RECORD"]
        dists = [dist("audio-separator", "julius (>=0.2)", "resampy (>=0.4)", "onnx-weekly"), dist("librosa", "scikit-learn>=1"),
                 dist("julius"), dist("resampy"), dist("scikit-learn", "narwhals>=1"), dist("narwhals"), dist("Pillow"),
                 dist("torchvision", "pillow (>=5.3.0)"), dist("networkx", 'pillow>=10; extra == "doc"'), dist("numpy"),
                 dist("some-addon-package", "Resampy>=0.4"), dist("samplerate"), dist("Cython"),
                 dist("onnx-weekly", "ml_dtypes>=0.5", files=["onnx/__init__.py"]), dist("ml-dtypes"),
                 dist("onnx2torch-py313", "torchvision>=0.9", "onnx-weekly")]
        everything = ["scikit-learn", "narwhals", "onnx-weekly", "ml-dtypes", "onnx2torch-py313", "torchvision", "pillow", "Cython", "julius", "samplerate"]
        assert dropped(dists, []) == everything, dropped(dists, [])
        assert dropped(dists, ["onnx2torch-py313>=1"]) == ["scikit-learn", "narwhals", "Cython", "julius", "samplerate"], "an add-on's, and what it needs"
        extra = dists + [dist("some-thing", 'Pillow; extra == "img"')]
        assert "pillow" in dropped(extra, []) and dropped(extra, ["some-thing[img]"]) == [n for n in everything if n != "pillow"], "with the extra asked for"
        assert dropped(dists + [dist("onnx", files=["onnx/__init__.py"])], []) == [n for n in everything if n not in ("onnx-weekly", "ml-dtypes")], "shares onnx's files, and keeps what it needs"
        for bad in ([dist(None)], [dist("numpy", "samplerate(((")], [("numpy", [], None)], [dist("numpy", 'pillow; os_name ~= "nt"')], [dist("PILLOW")]):
            try:
                dropped(dists + bad, [])
                raise AssertionError(f"removed with {bad}")
            except AssertionError:
                raise
            except Exception:
                pass
        assert not {p.replace("_", "-") for p in PACKAGES} & {n.lower() for n in DROPPED}, "never missing, so never back"
        import shutil
        data = tmp / "addon-data"
        for folder, about in (("addons/a", {"needs": ["x[y]==1"]}), ("addons/.b.new", {"needs": ["no"]}),
                              ("addons/pack", {"pack": True, "needs": ["no"]}), ("addons/fake", {"pack": 1, "needs": ["w"]}),
                              ("mine", {"needs": "z"})):
            (data / folder).mkdir(parents=True)
            (data / folder / "addon.json").write_text(json.dumps(about), encoding="utf-8")
        (data / "addons/stray").mkdir()  # no addon.json, and not in the list: not an add-on
        state = {"installed": {"a": {}, "pack": {}}, "off": ["a"], "local": [str(data / "mine")]}
        (data / "addons.json").write_text(json.dumps(state), encoding="utf-8")
        assert sorted(addon_needs(data)) == ["w", "x[y]==1", "z"], addon_needs(data)
        for broken in ({"installed": {"gone": {}}}, {"local": [str(tmp / "unplugged")]}, {"local": [1]}, "{"):
            (data / "addons.json").write_text(broken if isinstance(broken, str) else json.dumps(broken), encoding="utf-8")
            try:
                addon_needs(data)
                raise AssertionError(f"read as needing nothing: {broken}")
            except AssertionError:
                raise
            except Exception:
                pass
        (data / "addons.json").write_text(json.dumps(state), encoding="utf-8")
        for broken in (lambda: (data / "addons/a/addon.json").write_text("{", encoding="utf-8"),
                       lambda: [shutil.rmtree(data / "addons"), (data / "addons").write_text("")]):  # no listing
            broken()
            try:
                addon_needs(data)
                raise AssertionError("an unreadable add-on read as needing nothing")
            except AssertionError:
                raise
            except Exception:
                pass
        calls, lock, kept = [], tmp / "making.lock", (PRUNED, dict(os.environ))

        def pip(cmd, **how):
            calls.append((cmd, how))
            if len(calls) > 1:
                raise OSError("pip is gone")
            return subprocess.CompletedProcess(cmd, 1, "", "ERROR: in use\n")
        try:
            PRUNED = tmp / "old-packages-removed.txt"
            prune_packages([dist("pip"), dist("scikit-learn")], [], lock, pip)
            assert not calls and PRUNED.read_text(encoding="utf-8").startswith("Tried once"), "a new install: only marked"
            PRUNED.unlink()
            os.environ.update(PIP_PYTHON="other", pip_requirement="all.txt")
            prune_packages(dists, [], lock, pip)  # says it failed, doesn't raise
            (cmd, how), = calls
            assert cmd[1:8] == ["-I", "-m", "pip", "uninstall", "-y", "-q", "--disable-pip-version-check"] and cmd[8:] == everything
            assert [k for k in how["env"] if k.upper().startswith("PIP_")] == ["PIP_CONFIG_FILE"] and how["env"]["PIP_CONFIG_FILE"] == os.devnull
            assert how["timeout"] == 60 and PRUNED.exists()
            prune_packages(dists, [], lock, pip)
            assert len(calls) == 1, "once: the second start runs no pip"
            PRUNED.unlink()
            with making(lock=lock):
                prune_packages(dists, [], lock, pip)
            assert len(calls) == 1 and not PRUNED.exists(), "not during a song"
            prune_packages(dists + [dist(None)], [], lock, pip)
            assert len(calls) == 1 and PRUNED.exists(), "unclear: nothing removed, and not tried again"
            PRUNED.unlink()
            real_making = making

            def racing(**how):  # another setup marks it while this one waits for the lock
                PRUNED.write_text("the other one", encoding="utf-8")
                return real_making(**how)
            try:
                globals()["making"] = racing
                prune_packages(dists, [], lock, pip)
            finally:
                globals()["making"] = real_making
            assert len(calls) == 1 and PRUNED.read_text(encoding="utf-8") == "the other one", "only one goes on"
            PRUNED.unlink()
            PRUNED = tmp / "addon-data" / "addons" / "mark.txt"  # in a file: the mark can't be made
            prune_packages(dists, [], lock, pip)
            assert len(calls) == 1, "no mark, nothing removed"
            PRUNED = tmp / "old-packages-removed.txt"
            prune_packages(dists, [], lock, pip)  # pip itself fails: no crash
            assert len(calls) == 2 and PRUNED.exists()
        finally:
            PRUNED = kept[0]
            os.environ.clear()
            os.environ.update(kept[1])
        global MLX, NO_MLX  # a failed MLX install is tried again a day later, and only on a Mac that can have it
        kept = MLX, NO_MLX
        try:
            MLX, NO_MLX = True, tmp / "mlx-not-installed.txt"
            assert mlx_wanted("standard") and mlx_wanted("fast") == (MODELS / VOCALS).is_file(), "only for High quality"
            NO_MLX.write_text("failed")
            assert not mlx_wanted("standard") and mlx_wanted("standard", time.time() + RETRY + 1), "a day later"
            MLX = False
            assert not mlx_wanted("standard", time.time() + RETRY + 1), "not on Windows or an Intel Mac"
        finally:
            MLX, NO_MLX = kept
        print("All setup checks passed")
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--check" in sys.argv:
        check()
    elif "--status" in sys.argv:
        prune_torch()  # installs from before #134 lose the build-only files at the next start
        prune_packages()  # and from before 0.2.7, the packages it dropped (#194)
        shrink()  # and from before #137 and #133, the models at half size
        for model in (VOCALS, KARAOKE):  # and from 0.2.6 on a Mac, MLX's copies of two models (#136)
            try:
                (MODELS / model).with_suffix(".safetensors").unlink(missing_ok=True)
            except OSError:
                pass  # in use: next start
        packages = missing_packages()
        say(ready=not packages and not missing_files() and not old_files(), packages=packages,
            files=[f[0] for f in missing_files()], modes=modes_here(), base=not missing_base())
    elif "--base" in sys.argv:  # what the party needs, before it opens (#168); the rest comes after, in the background
        try:
            if missing_base():
                install_base()
            say(ready=True)
        except Exception as e:
            say(error=str(e))
            sys.exit(1)
    elif "--spare" in sys.argv[:-2] or "--free" in sys.argv[:-2]:  # OLD NEW: what switching from OLD to NEW leaves (#133)
        i = sys.argv.index("--spare" if "--spare" in sys.argv else "--free")
        old, new = sys.argv[i + 1:i + 3]
        try:
            if old not in MODES or new not in MODES:
                raise RuntimeError("There's no such way of making songs.")
            modes = losing(old, new)  # before they're gone
            say(bytes=free(old, new) if "--free" in sys.argv else sum(only_old(old, new).values()), modes=modes)
        except Exception as e:
            say(error=str(e))
            sys.exit(1)
    else:
        mode = sys.argv[sys.argv.index("--mode") + 1] if "--mode" in sys.argv[:-1] else None
        try:
            if mode not in (None, *MODES):
                raise RuntimeError(f"There's no way of making songs called {mode}.")
            if missing_packages(mode):
                say(stage="packages", text="Getting ready to install the packages")
                install_packages(mode)
                prune_torch()
                prune_packages()
            get_models(mode)
            STATE.unlink(missing_ok=True)
            say(ready=True)
        except Exception as e:  # shown on the setup screen, with Try again
            say(error=str(e))
            sys.exit(1)
