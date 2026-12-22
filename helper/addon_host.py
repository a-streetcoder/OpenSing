"""One add-on's own program (#164, supervisor.py). The helper starts it, asks it to run the add-on's setup, and from
then on calls the functions the add-on handed over. Its opensing object passes every call to the helper, where the
add-on's real Addon object is: the API is the same as running inside the helper.

stdout is the conversation with the helper, so what the add-on prints goes to stderr, into the helper's log.
"""
import importlib.util
import os
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# The conversation keeps the real stdin and stdout, on copies; stdin itself becomes NUL. On Windows, while a thread
# waits reading the standard input, a compiled module loading in another thread (numpy, by an add-on's import)
# waits too: its C runtime asks Windows about the standard handles, and that waits behind the read.
talk_in = os.fdopen(os.dup(0), "rb", buffering=0)
os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
sys.stdin = open(os.devnull)
# print() and anything else writing to stdout go to stderr instead.
talk_out = os.fdopen(os.dup(sys.stdout.fileno()), "wb", buffering=0)
os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
sys.stdout = sys.stderr

import supervisor  # noqa: E402  (not addons: it loads numpy and more, which an add-on may not need)


class Settings:
    """opensing.settings, opensing.party or opensing.secrets: each call made in the helper."""

    def __init__(self, link, which, **values):
        self._link, self._which = link, which
        self.__dict__.update(values)  # what isn't a call: settings.file, secrets.service

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *args, **kw: call(self._link, f"{self._which}.{name}", args, kw)


class Opensing:
    """What setup(opensing) is given here: the same names as addons.Addon, each call made in the helper."""
    Problem = supervisor.Problem

    def __init__(self, link, attrs):
        self.__dict__.update({k: v for k, v in attrs.items() if k not in ("settings_file", "party_file", "secrets_service", "methods", "internet")})
        self._methods = set(attrs["methods"])  # so hasattr(opensing, "newer_part") is False, as in the helper
        self.folder = Path(attrs["folder"])
        self._link = link
        self.settings = Settings(link, "settings", file=attrs["settings_file"])
        self.party = Settings(link, "party", file=attrs["party_file"])
        self.secrets = Settings(link, "secrets", service=attrs["secrets_service"])

    helper = property(lambda self: HERE)  # as Addon.helper and Addon.door, which need nothing from the helper
    door = property(lambda self: os.environ.get("OPENSING_DOOR") or None)

    @property
    def server(self):
        return self._link.ask("attr", "server")

    @property
    def auth(self):
        return self._link.ask("attr", "auth")

    @property
    def error(self):
        return self._link.ask("attr", "error")

    @property
    def closed(self):
        try:  # a thread asking as its program is stopped is told True, so it stops quietly
            return self._link.closed or self._link.ask("attr", "closed")
        except supervisor.Gone:
            return True

    def __getattr__(self, name):
        if name.startswith("_") or name not in self._methods:
            raise AttributeError(name)
        return lambda *args, **kw: call(self._link, name, args, kw)


def call(link, path, args, kw):
    return link.ask("call", {"path": path, "args": args, "kw": kw}, keep=True)  # a Problem raised there is one here


def memory_mb():
    """This program's memory in use, in MB (the helper measures each add-on's, #164)."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                    (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                                   "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                                   "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
            c = Counters()
            c.cb = ctypes.sizeof(c)
            psapi = ctypes.WinDLL("psapi")
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            ok = psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb)
            return round(c.WorkingSetSize / 1e6, 1) if ok else None
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 1)  # bytes on a Mac: its peak
    except Exception:
        return None


def serve(do, data):
    if do == "setup":
        folder, module_name = Path(data["folder"]), data["module"]
        if not data["attrs"]["internet"]:  # before any of its code runs
            supervisor.no_internet(lambda: link.ask("internet", None))
        spec = importlib.util.spec_from_file_location(module_name, folder / "addon.py")
        module = importlib.util.module_from_spec(spec)
        sys.path.append(str(folder))  # so the add-on can keep code in files of its own next to addon.py
        if data.get("libraries"):  # its own libraries (#165) first: a copy of its own, on a clash, is the one it gets
            sys.path.insert(0, str(data["libraries"]))
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        global opensing
        opensing = Opensing(link, data["attrs"])
        module.setup(opensing)
        return {"memory_mb": memory_mb()}
    raise ValueError(f"Unknown request {do}")


opensing = None
link = supervisor.Link(talk_in, talk_out, serve, "host")

if __name__ == "__main__":
    # The reader thread does the work; this one waits for the helper to go (its end of the pipe closes).
    done = threading.Event()
    while not link.closed:
        done.wait(1)
    os._exit(0)  # threads an add-on started don't keep its program alive
