"""The voice mix: this computer's microphones, mixed and played with the song with as little delay as it can.

A browser passes a voice through about 60 ms late (measured 2026-12-06), which sounds like an echo, so the helper
starts this as its own small program and it talks to the sound card directly:
- a sound card with an ASIO driver (most audio interfaces, on Windows): about 10 ms, set by the card's buffer size;
- a Mac with a USB sound card: Core Audio, under 10 ms. The built-in microphone alone takes about 50 ms;
- Windows without an ASIO driver: WASAPI, which is no quicker than the browser. A click through the speakers came
  back 71 ms later (a USB microphone and the motherboard's output, 2026-12-06; miniaudio's low-latency shared mode
  was no better). The tab says so.
Bluetooth is always too late to sing with.

Admin's Voice mix tab sends the settings to http://127.0.0.1:8791 and remembers them; this program keeps none.
The first four inputs of the card are one microphone each, with their own volume and their own amount of echo.
Each answer also carries how loud every input has been since the last one, so the tab can show which input a
microphone is on.

Check the echo:  python voice.py --check
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

PORT = int(os.environ.get("OPENSING_VOICE_PORT", 8791))  # another port is for tests

os.environ["SD_ENABLE_ASIO"] = "1"  # must be set before sounddevice loads
try:
    import numpy as np
    import sounddevice as sd
    missing = ""
except Exception as e:  # not installed: the tab says so
    np = sd = None
    missing = str(e)

MICS = 4
levels = {**{f"mic{k}": 0.8 for k in range(1, MICS + 1)}, **{f"echo{k}": 0.2 for k in range(1, MICS + 1)}}
stream = opened = None
count, peaks = 0, [0.0] * MICS


def cards():
    """The choices, as name: (input, output, the way to reach them). Sound cards with an ASIO driver come first: they are the
    quickest, and play through their own outputs. Every other microphone plays through the usual speakers."""
    apis, every, found = sd.query_hostapis(), sd.query_devices(), {}
    for i, d in enumerate(every):
        if apis[d["hostapi"]]["name"] == "ASIO" and d["max_input_channels"] and d["max_output_channels"] >= 2:
            found[d["name"]] = (i, i, "ASIO")
    usual = next((h for h in apis if h["name"] == "Windows WASAPI"), apis[sd.default.hostapi])  # not MME: far too slow
    if usual["default_output_device"] >= 0:
        for i in usual["devices"]:
            if every[i]["max_input_channels"]:
                found.setdefault(every[i]["name"], (i, usual["default_output_device"], usual["name"]))
    return found


class Echo:
    """A small hall (Schroeder's: four echoes side by side, then two that smear them). Every delay is longer than
    the piece it works on, so numpy does a whole piece at once."""

    def __init__(self, rate):
        size = lambda n: int(n * rate / 44100)
        self.combs = [[np.zeros(size(n), np.float32), 0] for n in (1116, 1188, 1277, 1356)]
        self.passes = [[np.zeros(size(n), np.float32), 0] for n in (556, 441)]
        self.piece = size(441)

    def __call__(self, x):
        out = np.empty_like(x)
        for a in range(0, len(x), self.piece):
            part = x[a:a + self.piece]
            y = np.zeros_like(part)
            for line in self.combs:
                at = (line[1] + np.arange(len(part))) % len(line[0])
                old = line[0][at]
                line[0][at] = part + old * 0.84
                line[1] = (line[1] + len(part)) % len(line[0])
                y += old
            y *= 0.25
            for line in self.passes:
                at = (line[1] + np.arange(len(part))) % len(line[0])
                old = line[0][at]
                line[0][at] = y + old * 0.5
                line[1] = (line[1] + len(part)) % len(line[0])
                y = old - y
            out[a:a + self.piece] = y
        return out


def close():
    global stream, opened, count
    if stream:
        stream.close()
    stream = opened = None
    count = 0


def open_card(name, card):
    global stream, opened
    close()
    mic, speakers, api = card
    global count
    count = min(MICS, sd.query_devices(mic)["max_input_channels"])
    mics, echo = count, None

    def play(heard, out, frames, time, status):
        vol = np.array([levels[f"mic{k + 1}"] for k in range(mics)], np.float32)
        send = vol * np.array([levels[f"echo{k + 1}"] for k in range(mics)], np.float32)
        for k in range(mics):
            peaks[k] = max(peaks[k], float(np.abs(heard[:, k]).max()))
        voice = heard[:, :mics] @ vol + echo(heard[:, :mics] @ send)  # one hall, and each microphone sends its share
        out[:] = np.clip(voice, -1, 1)[:, None]  # the same in both speakers

    # An ASIO card sets its own buffer. Elsewhere, ask for the smallest: left to itself PortAudio adds a fifth of a
    # second between a microphone and speakers that aren't one card (measured on a Mac, 2026-12-06). Some cards
    # refuse that at the first try (a Traktor did, on the Mac), so try twice, then take what they offer. A microphone and speakers may also run at different rates, which
    # Windows converts between.
    tries = [("low", 0)] if api == "ASIO" else [(0.0, 128), (0.0, 128), ("low", 0)]
    # The rate the card says it uses, then the two usual ones: a virtual card (Voicemeeter) named one it refused.
    rates = list(dict.fromkeys([sd.query_devices(speakers)["default_samplerate"], 48000.0, 44100.0]))
    problem = None
    for rate, (latency, pieces) in [(r, t) for r in rates for t in tries]:
        try:
            stream = sd.Stream(device=(mic, speakers), samplerate=rate, channels=(mics, 2), dtype="float32",
                               latency=latency, blocksize=pieces, callback=play,
                               extra_settings=sd.WasapiSettings(auto_convert=True) if api == "Windows WASAPI" else None)
            break
        except sd.PortAudioError as e:
            problem = problem or e
    else:
        raise problem
    echo = Echo(stream.samplerate)
    stream.start()
    opened = name


def apply(want):
    """Makes the sound match the settings that were sent, and says how things are. Without "on", nothing opens or
    closes: a page asks that way when it loads."""
    if sd is None:
        return {"error": f"The sound library is missing ({missing})."}
    for k in levels:
        if k in want:
            levels[k] = max(0.0, min(1.0, float(want[k]) / 100))
    error = None
    try:
        if not stream:  # see microphones plugged in since the last look; not possible while one is in use
            sd._terminate()
            sd._initialize()
        found = cards()
        if "on" in want:
            if not want["on"]:
                close()
            elif not found:
                raise RuntimeError("No microphone found.")
            else:
                name = want.get("device") if want.get("device") in found else next(iter(found))
                if name != opened:
                    open_card(name, found[name])
    except Exception as e:
        close()
        found, error = {}, str(e)
    heard = [round(p, 3) for p in peaks[:count]]
    peaks[:] = [0.0] * MICS
    return {"devices": list(found), "on": bool(stream), "device": opened, "error": error, "mics": count, "peaks": heard,
            "ms": round(sum(stream.latency) * 1000) if stream else None,
            **{k: round(v * 100) for k, v in levels.items()}}


class Page(BaseHTTPRequestHandler):
    timeout = 5  # requests are answered one at a time, so a browser's idle connection mustn't hold up the next

    # Only admin on this computer may ask: another website open in a browser here must not turn the microphones on.
    def local(self):
        return urlparse(self.headers.get("Origin", "")).hostname in ("localhost", "127.0.0.1")

    def answer(self, code, body=None):
        self.send_response(code)
        if self.local():
            self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        if body is not None:
            self.wfile.write(json.dumps(body).encode())

    def do_OPTIONS(self):
        self.answer(204)

    def do_POST(self):
        if not self.local():
            return self.answer(403)
        try:
            want = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            self.answer(200, apply(want if isinstance(want, dict) else {}))
        except ValueError:
            self.answer(400)

    def log_message(self, *a):
        pass


def demo():
    """The echo keeps its length, starts silent and rings on, fading, after the sound stops."""
    e = Echo(48000)
    x = np.zeros(4800, np.float32)
    x[0] = 1
    first, later = e(x), e(np.zeros(48000, np.float32))
    assert first.shape == x.shape and abs(first[:1000]).max() == 0 and abs(first).max() > 0
    assert 0 < abs(later[-4800:]).max() < abs(later[:4800]).max() < 1
    print("ok")


if __name__ == "__main__":
    if "--check" in sys.argv:
        demo()
    else:
        # The helper holds a pipe to this program. When the helper stops, the pipe closes and so does this.
        threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
        # One request at a time, on the main thread: an ASIO driver only loads on the thread that started first.
        HTTPServer(("127.0.0.1", PORT), Page).serve_forever()
