"""Modal: makes songs on Modal's graphics cards (modal.com) instead of this computer.

The host pastes a Modal token on this add-on's card. Saving it puts modal_make.py (next to this file) on their Modal
account, with progress. "Modal" is then a choice under Making songs, and each new song is sent there and its tracks
come back. modal_make.py runs OpenSing's own song making on Modal, from the files in opensing.helper.
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
TOKEN = ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET")
FILES = ("backing.m4a", "lead.m4a", "lyrics.json", "bvox.m4a")
SHIPPED = ("make.py", "firstrun.py", "requirements.txt")  # the helper's files that run on Modal
made = 0  # songs made on Modal since the helper started (make runs one song at a time)


def setup(opensing):
    def token():
        t = {name: opensing.secrets.get(name) for name in TOKEN}
        return t if all(t.values()) else None

    def version():
        """Changes whenever an update (of OpenSing or of this add-on) changes what runs on Modal."""
        h = hashlib.sha256((HERE / "modal_make.py").read_bytes() + (HERE / "requirements.txt").read_bytes())
        try:
            for name in SHIPPED:
                h.update((opensing.helper / name).read_bytes())
        except OSError:
            raise opensing.Problem("The Modal add-on can't find OpenSing's song-making files, so it can't put the song maker on Modal.")
        return h.hexdigest()[:16]

    def deploy(report):
        """Puts the song maker on the host's Modal account and gets its models ready there.
        report("a few words", done=None, total=None) is told each step."""
        keys = token()
        if not keys:
            raise opensing.Problem("Paste your Modal token on the Modal card in the Add-ons tab first.")
        new, helper, target = version(), str(opensing.helper), HERE / "modal_make.py"
        for args, text in ((["deploy", str(target)], "Putting the song maker on your Modal account. The first time takes a few minutes"),
                           (["run", f"{target}::prepare"], "Getting the models ready on Modal")):
            report(text)
            # UTF-8: on Windows, Modal's tool stops when it prints a tick into a pipe that isn't.
            # PYTHONPATH and OPENSING_HELPER: how modal_make.py finds the helper's files from this folder.
            env = {**os.environ, **keys, "PYTHONIOENCODING": "utf-8", "OPENSING_HELPER": helper,
                   "PYTHONPATH": os.pathsep.join(filter(None, [helper, os.environ.get("PYTHONPATH")]))}
            p = subprocess.Popen([sys.executable, "-m", "modal", *args], cwd=helper, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding="utf-8", errors="replace", env=env)
            tail = []
            for line in p.stdout:
                tail = (tail + [line.rstrip()])[-10:]
                if line.startswith('{"stage"'):  # the model downloads' progress, from Modal
                    u = json.loads(line)
                    report(u["text"].replace("Downloading", "Downloading on Modal:", 1), done=u.get("done"), total=u.get("total"))
            if p.wait():
                opensing.log(f"modal {args[0]} failed:\n" + "\n".join(tail))  # Modal's tool doesn't print the token
                raise opensing.Problem(f"Modal {args[0]} failed. Check the token and try again.")
        opensing.settings.set("deployed", new)

    # --- The maker: the choice under Making songs, and "Try again on Modal" on a failed song.
    def ready():
        if not token():
            return "Paste your Modal token on the Modal card in the Add-ons tab first."
        try:
            version()
        except opensing.Problem as e:
            return str(e)
        return True

    def make(folder, progress, original, info, title, artist):
        global made
        keys = token()
        if not keys:  # removed since the helper last asked ready()
            raise opensing.Problem("Modal has no token. Paste one on the Modal card in the Add-ons tab.")
        if opensing.settings.get("deployed") != version():  # first song after an update: put the new maker there

            def step(text, done=None, total=None):
                progress(f"{text} ({100 * done // total}%)" if total and done is not None else text)
            deploy(step)
        os.environ.update(keys)  # where Modal's library looks for the token; this process only
        import modal
        progress("Sending to Modal")
        make_song = modal.Function.from_name("opensing-make", "make_song")
        for m in make_song.remote_gen(original.read_bytes(), original.suffix, info, title, artist):
            if m[0] == "progress":
                progress(m[1])
            elif m[0] == "done":
                for name, data in m[2].items():
                    if name in FILES:
                        (folder / name).write_bytes(data)
                made += 1
                opensing.show("card", f"Songs made on Modal since OpenSing started: {made}")
                return m[1]
            elif m[0] == "failed":  # a reason in plain words, from OpenSing's own song maker
                raise opensing.Problem(m[1])
            else:
                opensing.log(f"On Modal: {m[1]}")
                raise opensing.Problem("Modal couldn't make this song. The reason is in OpenSing's log.")
        raise opensing.Problem("Modal stopped without an answer.")

    opensing.maker("modal-gpu", label="Modal", make=make, ready=ready)  # "modal" is still kept for the built-in one
    opensing.on("ready", lambda: opensing.show("card", ""))  # show() outlives a restart; the count doesn't

    # --- The card: the token, and putting the song maker on Modal.
    def save(values, progress):
        ids = [(values.get(field) or "").strip() for field in ("id", "secret")]
        if not all(ids):
            raise opensing.Problem("Paste both the token ID and the token secret.")
        for name, value in zip(TOKEN, ids):
            opensing.secrets.set(name, value)
        return put(values, progress)

    def put(values, progress):
        deploy(progress)
        return "Modal is ready. Choose Modal under Making songs, in Settings."

    def remove(values):
        for name in TOKEN:
            opensing.secrets.delete(name)
        opensing.settings.set("deployed", "")
        return "Removed the Modal token. Songs are made on this computer again."

    def status():
        if not token():
            return {"text": "No token yet.", "hide": ["put", "remove"]}
        s = {"labels": {"save": "Replace the token"}}
        try:
            now = version()
        except opensing.Problem as e:
            return {**s, "text": str(e)}
        if opensing.settings.get("deployed") == now:
            s["text"] = "Modal is ready."
            s["hide"] = ["put"]
        elif opensing.settings.get("deployed"):
            s["text"] = "OpenSing has changed since the song maker was put on Modal. The next song made there updates it first, which takes a few minutes."
        else:  # the token was saved but Modal refused it or the deploy failed
            s["text"] = "The token is saved, but the song maker is not on your Modal account yet."
            s["attention"] = {"text": "Modal isn't finished setting up: the song maker is not on your Modal account yet.", "action": "put"}
        return s

    opensing.card(
        note="Modal makes songs on its graphics cards, about 2.5 times faster than a home computer, for about 5 cents a song. "
             "Get a token at modal.com under Settings, API tokens. The token is kept in this computer's keychain and only OpenSing's helper uses it. "
             "Saving it puts the song maker on your Modal account, which takes a few minutes the first time. "
             "Then choose Modal under Making songs, in Settings. "
             "Set a monthly budget on modal.com (Settings, Usage & Billing) so nothing beyond it is charged.",
        fields=[{"name": "id", "label": "Token ID", "placeholder": "ak-…"},
                {"name": "secret", "label": "Token secret", "kind": "secret", "placeholder": "as-…"}],
        actions=[{"name": "save", "label": "Save the token", "run": save, "primary": True},
                 {"name": "put", "label": "Put the song maker on Modal", "run": put},
                 {"name": "remove", "label": "Remove the token", "run": remove}],
        status=status,
    )
