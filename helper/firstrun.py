"""First run: installs what makes songs on this computer (PyTorch, audio-separator) and downloads the models.

The app runs this before anything else and shows its progress, so OpenSing isn't used half set up. It carries on where
it stopped: a model that was half downloaded continues from there.

  python firstrun.py --status   says quickly whether anything is missing (one JSON line)
  python firstrun.py            installs and downloads what's missing, one JSON line per update
  python firstrun.py --check
"""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from make import HERE, KARAOKE, MODELS, UNMIXX, UNMIXX_FILES, VOCALS, VOICEPRINT

MIRROR = "https://github.com/nomadkaraoke/python-audio-separator/releases/download/model-configs/"
UVR = "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/"
KARAOKE_YAML = KARAOKE.replace(".ckpt", "_config.yaml")
VOCALS_YAML = VOCALS.replace(".ckpt", ".yaml")
# (where it goes in models, where it comes from, its size, SHA-256, what to call it on screen)
FILES = [
    (KARAOKE, [MIRROR + KARAOKE, UVR + KARAOKE], 913096801,
     "1de20d459332fe8869aeb01327a31df0032262706e1365114e852dc271779813", "the lead vocal model"),
    (VOCALS, [MIRROR + VOCALS, UVR + VOCALS], 639331213,
     "5b84f37e8d444c8cb30c79d77f613a41c05868ff9c9ac6c7049c00aefae115aa", "the vocals model"),
    ("checkpoints/model.pt", ["https://dl.fbaipublicfiles.com/mms/torchaudio/ctc_alignment_mling_uroman/model.pt"],
     1262047414, "20ef12963ab4924bef49ac4fc7f58ad5da2ee43b2c11bc8c853c9b90ecdbc680", "the word timing model"),
    ("voxceleb_resnet34_LM.onnx", [VOICEPRINT[0]], 26530309, VOICEPRINT[1], "the duet voice model"),
    (KARAOKE_YAML, [MIRROR + KARAOKE_YAML, UVR + "mdx_model_data/mdx_c_configs/" + KARAOKE_YAML], 1726,
     "b35077d94861f068097cce1a5e54633c055e7dcc2613eade4e4dc7c7c9c3f48b", "a model's settings"),
    (VOCALS_YAML, [MIRROR + VOCALS_YAML, UVR + "mdx_model_data/mdx_c_configs/" + VOCALS_YAML], 2273,
     "2bfdd16c656bd9519aba757cc4f8834b7ede675eb1e00ec4772d74ae1c41af7f", "a model's settings"),
    *[(f"unmixx/{Path(n).name}", [UNMIXX + n], None, h, "the duet model") for n, h in UNMIXX_FILES.items()],
    # audio-separator looks for this list before loading a model. It changes upstream, so it has no checksum.
    ("download_checks.json", ["https://raw.githubusercontent.com/TRvlvr/application_data/main/filelists/download_checks.json"],
     None, None, "the models list"),
]
PACKAGES = ["torch", "torchaudio", "audio_separator", "keyring", "sounddevice"]


def say(**update):
    print(json.dumps(update), flush=True)


RECORD = "downloaded.json"  # in the models folder: each model OpenSing downloaded, with its checksum


def record(models):
    try:
        return json.loads((models / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_record(models, done):
    (models / RECORD).write_text(json.dumps(done, indent=1), encoding="utf-8")


def missing_files(models=MODELS):
    """Models to download: not there, not at full size, or a different version from the one in FILES. Checksums are
    checked when a file is downloaded and recorded then, so this is quick."""
    done = record(models)
    return [f for f in FILES if not (p := models / f[0]).exists() or (f[2] and p.stat().st_size != f[2])
            or (f[3] and done.get(f[0]) != f[3])]


def old_files(models=MODELS):
    """Models OpenSing downloaded before that it no longer uses, after an update replaced them. Only ever these."""
    return [name for name in record(models) if name not in {f[0] for f in FILES}]


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 24):
            h.update(chunk)
    return h.hexdigest()


def missing_packages():
    importlib.invalidate_caches()
    missing = [p for p in PACKAGES if importlib.util.find_spec(p) is None]
    if "torch" not in missing and needs_cuda_upgrade():
        missing.append("torch")
    return missing


def _nvidia_smi():
    import shutil
    found = shutil.which("nvidia-smi")
    if found:
        return found
    if sys.platform == "win32":
        for p in (
            Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe",
        ):
            if p.is_file():
                return str(p)
    return None


def cuda_capabilities():
    """Returns NVIDIA compute capabilities on this machine as [(major, minor), ...], or [] if unavailable."""
    exe = _nvidia_smi()
    if not exe:
        return []
    try:
        r = subprocess.run(
            [exe, "--query-gpu=compute_cap", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if r.returncode != 0:
            print(f"nvidia-smi exited with {r.returncode}: {r.stderr.strip()}", file=sys.stderr)
            return []
    except (OSError, subprocess.SubprocessError) as e:
        print(f"nvidia-smi failed: {e}", file=sys.stderr)
        return []
    caps = []
    for line in r.stdout.splitlines():
        parts = line.strip().split(".")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            caps.append((int(parts[0]), int(parts[1])))
        elif line.strip():
            print(f"nvidia-smi unexpected compute_cap: {line.strip()!r}", file=sys.stderr)
    return caps


def needs_cuda_upgrade():
    """True when the machine has a Blackwell+ GPU (cu128) and the installed torch build lacks kernels for it."""
    if sys.platform == "darwin":
        return False
    caps = cuda_capabilities()
    if not caps or max(caps) < (10, 0):
        return False
    # Check in a short-lived subprocess so torch DLLs are never locked in this process before pip runs.
    try:
        r = subprocess.run(
            [sys.executable, "-c",
             "import torch, make; print('cu128' if '+cu128' in torch.__version__ "
             "else 'upgrade' if torch.cuda.is_available() and make.cuda_device() is None else 'ok')"],
            cwd=HERE, capture_output=True, text=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return r.returncode != 0 or r.stdout.strip() == "upgrade"
    except (OSError, subprocess.SubprocessError):
        return False


def requirements_file(platform=sys.platform, caps=None):
    """Picks the pip requirements file for this machine. Blackwell (sm_100+) needs cu128; Pascal–Hopper keep cu126."""
    if platform == "darwin":
        return HERE / "requirements-mac.txt"
    if caps is None:
        caps = cuda_capabilities()
    if caps and max(caps) >= (10, 0):
        return HERE / "requirements-cu128.txt"
    return HERE / "requirements.txt"


def install_packages(upgrading=False):
    """pip, with progress. Mac, Blackwell NVIDIA, and older cards need different PyTorch builds."""
    mac = sys.platform == "darwin"
    runs = [["-r", requirements_file()]]
    if mac:
        runs.append(["--no-deps", "audio-separator==0.49.0"])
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
                say(stage="packages", text="Updating PyTorch for your graphics card. This takes a few minutes" if upgrading
                    else "Installing the packages. This takes a few minutes")
        if p.wait():
            raise RuntimeError("Installing the packages failed:\n" + "\n".join(tail))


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
    part.replace(dest)


def download_models(models=MODELS):
    done = record(models)
    for name in old_files(models):
        say(stage="models", text="Removing a model OpenSing no longer uses")
        for p in (models / name, models / (name + ".part")):
            p.unlink(missing_ok=True)
        del done[name]
    models.mkdir(parents=True, exist_ok=True)
    save_record(models, done)
    # Models already here from before the record was kept: checked once, then recorded, instead of downloaded again.
    for name, _, size, sha, what in missing_files(models):
        p = models / name
        if p.exists() and (not size or p.stat().st_size == size) and name not in done:
            say(stage="models", text=f"Checking {what}")
            if not sha or sha256_of(p) == sha:
                done[name] = sha
                save_record(models, done)
    todo = missing_files(models)
    total = sum(f[2] or 0 for f in todo)
    before = 0
    for i, (name, urls, size, sha, what) in enumerate(todo, 1):
        def report(done, file_total, what=what, i=i):
            say(stage="models", text=f"Downloading {what}" + (f" ({i} of {len(todo)})" if len(todo) > 1 else ""),
                done=before + min(done, file_total) if total else done, total=total or file_total)
        download(urls, models / name, size, sha, report)
        done[name] = sha
        save_record(models, done)
        before += size or 0


def check():
    global FILES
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
            download_models(models)
            assert not missing_files(models) and (models / VOCALS_YAML).read_bytes() != full.read_bytes(), "checked, then replaced"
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
        assert not missing_packages(), "this computer has the packages"
        assert requirements_file("darwin", []).name == "requirements-mac.txt"
        assert requirements_file("win32", [(12, 0)]).name == "requirements-cu128.txt"
        assert requirements_file("win32", [(10, 0)]).name == "requirements-cu128.txt"
        assert requirements_file("win32", [(6, 1)]).name == "requirements.txt"
        assert requirements_file("win32", [(8, 9)]).name == "requirements.txt"
        assert requirements_file("win32", []).name == "requirements.txt"
        assert requirements_file("linux", [(12, 0)]).name == "requirements-cu128.txt"
        print("All setup checks passed")
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--check" in sys.argv:
        check()
    elif "--status" in sys.argv:
        missing = missing_packages()
        say(ready=not missing and not missing_files() and not old_files(), packages=missing,
            files=[f[0] for f in missing_files()])
    else:
        try:
            missing = missing_packages()
            if missing:
                upgrading = missing == ["torch"] and importlib.util.find_spec("torch") is not None
                say(stage="packages", text="Updating PyTorch for your graphics card. This takes a few minutes" if upgrading
                    else "Getting ready to install the packages")
                install_packages(upgrading=upgrading)
            download_models()
            say(ready=True)
        except Exception as e:  # shown on the setup screen, with Try again
            say(error=str(e))
            sys.exit(1)
