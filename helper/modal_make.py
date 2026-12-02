"""Makes songs on Modal's graphics cards instead of this computer's (PLAN.md steps 6 and 7).

The models are downloaded once into a Modal volume. Each song is one private job: the audio and its details go up,
make.make runs there exactly as it does here, and the tracks and timing come back. The job's working folder is
deleted when it finishes, and the container's disk goes with the container.

Needs MODAL_TOKEN_ID and MODAL_TOKEN_SECRET in the environment (helper.py loads them from the OS's secure storage).
Put it on Modal:        python -m modal deploy helper/modal_make.py
Get the models ready:   python -m modal run helper/modal_make.py::prepare
"""
import modal

GPU = "L4"
app = modal.App("opensing-make")
models = modal.Volume.from_name("opensing-models", create_if_missing=True)
image = (
    modal.Image.debian_slim(python_version="3.13")
    .apt_install("ffmpeg")
    .pip_install_from_requirements("helper/requirements.txt")
    .add_local_python_source("make", "firstrun")  # the same code as this computer runs
)
PARTS = ("backing.m4a", "lead.m4a", "bvox.m4a", "lyrics.json")


@app.function(image=image, volumes={"/root/models": models}, timeout=1800)
def prepare():
    """Downloads the models into the volume, as the first run does on a computer, with the same progress lines.
    Only what's missing, so after an update it takes a moment."""
    import firstrun
    import make
    firstrun.download_models(make.MODELS)
    models.commit()


# A song takes about 2.5 minutes, so 15 minutes means something is stuck. An idle container is charged, so it stops
# 20 seconds after a song instead of Modal's usual 60: the next song in the queue starts within that time anyway.
@app.function(image=image, gpu=GPU, volumes={"/root/models": models}, timeout=900, scaledown_window=20, max_containers=1)
def make_song(audio: bytes, suffix: str, info: dict | None, title: str = "", artist: str = ""):
    """Yields ("progress", step) while it works, then ("done", details, {file name: bytes}) or ("failed", text)."""
    import queue
    import shutil
    import tempfile
    import threading
    from pathlib import Path
    import make

    folder = Path(tempfile.mkdtemp())
    out = queue.Queue()

    def work():  # in a thread, so each step is sent as it starts
        try:
            original = folder / f"original{suffix}"
            original.write_bytes(audio)
            done = make.make(folder, lambda s: out.put(("progress", s)), original, info, title=title, artist=artist)
            done.pop("original")
            out.put(("done", done, {p: (folder / p).read_bytes() for p in PARTS if (folder / p).exists()}))
        except make.SongError as e:
            out.put(("failed", str(e)))
        except Exception as e:  # sent on, so the helper can say what went wrong
            out.put(("error", f"{type(e).__name__}: {e}"))

    threading.Thread(target=work, daemon=True).start()
    try:
        while True:
            m = out.get()
            yield m
            if m[0] != "progress":
                return
    finally:
        shutil.rmtree(folder, ignore_errors=True)
