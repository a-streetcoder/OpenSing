"""An add-on's own libraries (#165): "libraries" in its addon.json, installed with uv into a folder of its own.

    python helper/libraries.py install <add-on folder>   install them for this computer (the app runs this)
    python helper/libraries.py bundle <add-on folder>    put wheels/ in the folder, so it installs with no internet
    python helper/libraries.py check <add-on folder>     whether they have ready-made builds on Windows and the Mac,
                                                         and the bytes the bigger of the two downloads
    python helper/libraries.py size <add-on folder>      the bytes installing them here downloads
    python helper/libraries.py --check                   test this file

Online, they are resolved against the libraries this OpenSing has installed, so its numpy (and the rest) is used when
the version fits, and only what it lacks goes in the add-on's folder. When one clashes, the add-on gets its own copy:
it runs in its own program (supervisor.py), which finds its folder first. Only ready-made builds (wheels), never
anything compiled here. Offline, from wheels/ beside addon.json: what bundle put there, for each platform, with
fingerprints (the bundle is made where the add-on is built, against OpenSing's own requirement files).
The folder: <data>/helper/addon-libs/<name>@<when> (folder()), each install a new one, as a running add-on's program
keeps its files in use on Windows; the newest is used, and older ones go when nothing uses them (tidy()).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXACT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}(\[[A-Za-z0-9,._-]{1,60}\])?==[A-Za-z0-9.+!_-]{1,30}$")
PLATFORMS = {  # bundle and check: OpenSing's two, with the requirement file each of its installs uses
    "windows": ("x86_64-pc-windows-msvc", "requirements-win.txt"),
    "mac": ("aarch64-apple-darwin", "requirements-mac.txt"),
}
PYTHON = "3.13"  # the helper's Python on both (runtime-paths.mjs)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Refused(Exception):
    """Why the libraries can't be installed, in words for the add-on's card."""


def data():
    return Path(os.environ["OPENSING_DATA"]) / "helper" if os.environ.get("OPENSING_DATA") else HERE


def folders(name):
    root = data() / "addon-libs"
    return sorted(root.glob(f"{name}@*"), key=lambda p: p.name) if root.is_dir() else []


def folder(name):
    """Where an add-on's libraries are: its newest install, or None."""
    done = [p for p in folders(name) if p.is_dir() and not p.name.endswith(".new")]
    return done[-1] if done else None


def tidy(keep=None):
    """Deletes what isn't used: an add-on's older installs, and, given the names of the add-ons there are (keep), the
    libraries of any other. One in use (Windows) stays, for next time."""
    root = data() / "addon-libs"
    for p in root.iterdir() if root.is_dir() else []:
        name = p.name.split("@")[0]
        if p != folder(name) or (keep is not None and name not in keep):
            shutil.rmtree(p, ignore_errors=True)


def here():
    return "mac" if sys.platform == "darwin" else "windows"


def wanted(about):
    """The libraries an addon.json asks for, checked: exact versions of plain names, nothing that could be an option."""
    libs = about.get("libraries", [])
    if about.get("pack") is True:
        return []  # a pack runs nothing
    if not isinstance(libs, list) or not all(isinstance(x, str) and EXACT.match(x) for x in libs) or len(libs) > 30:
        raise Refused('Its "libraries" must be a list of exact versions, such as "xxhash==3.6.0"')
    return libs


def key(line):
    """A requirement's package name, as pip compares them."""
    return re.sub(r"[-_.]+", "-", re.split(r"[\[=<>~!; ]", line.strip(), maxsplit=1)[0]).lower()


def uv(*args, stdin=None):
    try:
        import uv as _  # noqa: F401  installed with OpenSing's packages (firstrun.py)
    except ImportError:
        raise Refused("OpenSing is still getting ready. Try again in a few minutes.")
    r = subprocess.run([sys.executable, "-m", "uv", *map(str, args)], input=stdin, capture_output=True, text=True,
                       creationflags=NO_WINDOW, env={**os.environ, "UV_NO_CACHE": "1", "UV_PYTHON_DOWNLOADS": "never"})
    return r.returncode, r.stdout, r.stderr


def reason(err):
    """uv's error, in a line for the card."""
    lines = [x.strip() for x in err.splitlines() if x.strip() and not x.strip().startswith(("Using", "Resolved", "×"))]
    for x in lines:
        if "no wheels" in x or "only-binary" in x.replace(" ", "-") or "has no usable wheels" in x:
            return "A library it asks for has no ready-made build for this computer, and OpenSing compiles nothing"
    return (lines[0] if lines else "uv didn't say why")[:200]


def installed():
    """What this OpenSing has: {name: "name==version"}."""
    import importlib.metadata as md
    return {key(d.metadata["Name"]): f"{d.metadata['Name']}=={d.version}" for d in md.distributions() if d.metadata["Name"]}


def resolve(libs, constraints, *where):
    """The whole set libs need, pinned, one per line, with the constraints (lines) when they fit; else on their own.
    Returns (lines, own): own when OpenSing's versions didn't fit, so the add-on gets its own copies."""
    with tempfile.TemporaryDirectory() as tmp:
        cons = Path(tmp) / "constraints.txt"
        cons.write_text("\n".join(constraints) + "\n", encoding="utf-8")
        common = ["pip", "compile", "-", "--only-binary", ":all:", "--no-header", "--no-annotate", "--quiet", *where]
        code, out, err = uv(*common, "--constraint", cons, stdin="\n".join(libs) + "\n")
        own = False
        if code:
            code, out, err2 = uv(*common, stdin="\n".join(libs) + "\n")
            own = True
            if code:
                raise Refused(reason(err2 or err))
    out = re.sub(r"\s*\\\r?\n\s*", " ", out)  # a requirement and its fingerprints, on one line each
    return [x.strip() for x in out.splitlines() if x.strip() and not x.lstrip().startswith("#")], own


def weigh(pins, *where):
    """The bytes these pinned libraries are to download, from the sizes PyPI gives (uv's lock format has them)."""
    if not pins:
        return 0
    code, out, err = uv("pip", "compile", "-", "--no-deps", "--only-binary", ":all:", "--no-header", "--quiet",
                        "--format", "pylock.toml", *where, stdin="\n".join(pins) + "\n")
    if code:
        raise Refused(reason(err))
    import tomllib
    return sum(max((w.get("size", 0) for w in p.get("wheels", [])), default=0) for p in tomllib.loads(out).get("packages", []))


def lacks(libs):
    """What of the libraries (and theirs) this OpenSing doesn't have as it is, pinned, and whether some clash."""
    have = installed()
    pinned, own = resolve(libs, list(have.values()), "--python", sys.executable)
    return [x for x in pinned if have.get(key(x)) != x.split(" ")[0]], own


def size(addon):
    libs = wanted(json.loads((Path(addon) / "addon.json").read_text(encoding="utf-8")))
    return str(weigh(lacks(libs)[0], "--python", sys.executable) if libs else 0)


def install(addon):
    """Installs an add-on's libraries for this computer into folder(name), afresh. Returns a line for its card."""
    addon = Path(addon)
    about = json.loads((addon / "addon.json").read_text(encoding="utf-8"))
    libs, name = wanted(about), about["name"]
    dest = data() / "addon-libs" / f"{name}@{time.time_ns()}"
    fresh = dest.with_name(dest.name + ".new")
    if not libs:
        for p in folders(name):
            shutil.rmtree(p, ignore_errors=True)
        return "It needs no libraries."
    bundle = addon / "wheels" / f"{here()}.txt"
    try:
        if bundle.is_file():  # offline: exactly what bundle chose, by fingerprint, from the files beside it
            code, _, err = uv("pip", "install", "--target", fresh, "--no-deps", "--only-binary", ":all:", "--offline",
                              "--no-index", "--find-links", addon / "wheels", "--require-hashes", "-r", bundle,
                              "--python", sys.executable)
            if code:
                raise Refused(reason(err))
            own = None
        else:
            rest, own = lacks(libs)
            if rest:
                code, _, err = uv("pip", "install", "--target", fresh, "--no-deps", "--only-binary", ":all:",
                                  "--python", sys.executable, *rest)
                if code:
                    raise Refused(reason(err))
        fresh.mkdir(parents=True, exist_ok=True)
        fresh.replace(dest)
    finally:
        shutil.rmtree(fresh, ignore_errors=True)
    tidy()
    size = sum(p.stat().st_size for p in dest.rglob("*") if p.is_file()) / 1e6
    return f"Its libraries are installed ({f'{size:.0f} MB' if size >= 1 else 'under 1 MB'})" + (", with its own copy of some of OpenSing's" if own else "") + "."


def plan(about, platform):
    """For bundle and check: what the add-on needs on a platform beyond what OpenSing installs there, pinned, with
    fingerprints. Resolved against OpenSing's requirement file for that platform."""
    target, reqs = PLATFORMS[platform]
    own = [x.split("#")[0].strip() for x in (HERE / reqs).read_text(encoding="utf-8").splitlines()]
    own = [x for x in own if x and not x.startswith("-")]
    pinned, mine = resolve(wanted(about), own, "--python-platform", target, "--python-version", PYTHON, "--generate-hashes")
    theirs = {key(x) for x in own}
    return pinned if mine else [x for x in pinned if key(x) not in theirs], mine


def check(addon):
    about = json.loads((Path(addon) / "addon.json").read_text(encoding="utf-8"))
    out, most = [], 0
    for platform, (target, _) in PLATFORMS.items():
        lines, mine = plan(about, platform)
        names = [x.split(" ")[0] for x in lines if "==" in x]
        out.append(f"{platform}: {', '.join(names) or 'nothing beyond OpenSing'}" + (" (its own copies: a clash)" if mine else ""))
        most = max(most, weigh(names, "--python-platform", target, "--python-version", PYTHON))
    return [*out, f"download: {most} bytes"]


def bundle(addon):
    """wheels/ in the add-on's folder: for each platform a list (<platform>.txt) and the wheels it names."""
    addon = Path(addon)
    about = json.loads((addon / "addon.json").read_text(encoding="utf-8"))
    wheels = addon / "wheels"
    shutil.rmtree(wheels, ignore_errors=True)
    wheels.mkdir()
    for platform, (target, _) in PLATFORMS.items():
        lines, _ = plan(about, platform)
        text = "\n".join(lines) + "\n"
        (wheels / f"{platform}.txt").write_text(text, encoding="utf-8")
        tag = {"windows": "win_amd64", "mac": "macosx_11_0_arm64"}[platform]
        names = [x.split(" ")[0] for x in lines if "==" in x]
        if names:
            r = subprocess.run([sys.executable, "-m", "pip", "download", "--quiet", "--no-deps", "--only-binary", ":all:",
                                "--platform", tag, "--platform", "any", "--python-version", PYTHON, "-d", wheels, *names],
                               capture_output=True, text=True, creationflags=NO_WINDOW)
            if r.returncode:
                raise Refused(f"{platform}: {reason(r.stderr)}")
    return [f"{p.name}" for p in sorted(wheels.iterdir())]


def self_check():
    assert wanted({"libraries": ["xxhash==3.6.0", "a.b-c[x,y]==1.0rc1"]}) and wanted({"pack": True, "libraries": 1}) == []
    for bad in (["xxhash"], ["xxhash>=3"], ["--index-url=x==1"], ["x==1; os_name=='nt'"], "xxhash==3.6.0"):
        try:
            wanted({"libraries": bad})
            raise AssertionError(bad)
        except Refused:
            pass
    assert key("Foo_Bar.baz==1.0 \\") == "foo-bar-baz" and key("numpy[x]==2") == "numpy"
    assert reason("  × No solution found\n  ╰─▶ Because xxhash==9 has no usable wheels and you require xxhash==9") \
        .startswith("A library it asks for has no ready-made build")
    print("libraries.py: ok")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--check" in sys.argv:
        raise SystemExit(self_check())
    if len(sys.argv) != 3 or sys.argv[1] not in ("install", "bundle", "check", "size"):
        raise SystemExit(__doc__)
    try:
        said = {"install": install, "bundle": bundle, "check": check, "size": size}[sys.argv[1]](sys.argv[2])
        print("\n".join(said) if isinstance(said, list) else said)
    except Refused as e:
        raise SystemExit(str(e))
