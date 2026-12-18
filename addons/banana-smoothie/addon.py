"""Banana smoothie: an example of the step that works on a song's separated tracks before they are kept
(opensing.step("tracks", ...)).

Two touches, a switch each on its card, and a slider for how strong:
  - Quiet voices (on): where nobody sings, the lead and backing vocals still carry a little of the music the
    separation couldn't take out. There they are turned down (by 3 to 24 dB, as strong as the slider);
    soft singing and the start of each word are left as they are.
  - Fades (on): every track fades in and out over 30 ms, so none starts or stops with a click.
It changes the files where they are, at the same length, rate and channels, with numpy alone. If it ever fails,
OpenSing keeps its own tracks.

Try it:  python helper/addons.py try addons/banana-smoothie tracks
"""

VOICES = ("lead", "bvox", "lead1", "lead2")
RULES = {"gate": ("Turn the voices down where nobody sings", True), "fades": ("Fade every track in and out", True)}


def quieter(audio, rate, strength):
    """Turns a voice track down where only the bleed is left: 20 ms frames within a few dB of its quietest (its noise
    floor, the quietest tenth of it), and never one less than 35 dB under its loud parts, go down to a floor. The gate
    opens 60 ms early, so a word's start is kept, holds 200 ms after, and moves smoothly. strength 0..1: how far above
    the floor (4 to 12 dB) and how far down (3 to 24 dB). Soft singing is well above the bleed, so it stays."""
    import numpy as np
    from numpy.lib.stride_tricks import sliding_window_view
    hop = rate // 50
    n = len(audio) // hop
    if n < 20:
        return 0
    frames = audio[:n * hop].reshape(n, hop, -1)
    level = 10 * np.log10(np.einsum("ijk,ijk->i", frames, frames) / frames[0].size + 1e-12)
    noise, loud = np.percentile(level, [10, 95])
    floor = 10 ** (-(3 + 21 * strength) / 20)
    gain = np.where(level > min(noise + 4 + 8 * strength, loud - 35), 1.0, floor)
    gain = sliding_window_view(np.pad(gain, (10, 3), mode="edge"), 14).max(axis=1)       # open 60 ms early, hold 200 ms
    gain = np.convolve(np.pad(gain, 2, mode="edge"), np.ones(5) / 5, mode="valid")       # and no step is a click
    centres = (np.arange(n) + 0.5) * hop
    for start in range(0, len(audio), rate * 10):  # ten seconds at a time, to keep memory low
        end = min(len(audio), start + rate * 10)
        audio[start:end] *= np.interp(np.arange(start, end), centres, gain).astype("float32")[:, None]
    return float(np.mean(gain < 1))


def setup(opensing):
    on = lambda rule: bool(opensing.settings.get(rule, RULES[rule][1]))

    def smooth(tracks, song, progress):
        import numpy as np
        import soundfile as sf
        strength, said = max(0, min(100, float(opensing.settings.get("strength", 30)))) / 100, []
        for name, path in tracks.items():
            gate, fades = on("gate") and name in VOICES, on("fades")
            if not (gate or fades):
                continue
            kind = sf.info(str(path)).subtype
            audio, rate = sf.read(path, dtype="float32", always_2d=True)
            if gate:
                said.append(f"{name} quieter for {quieter(audio, rate, strength):.0%}")
            if fades:
                k = min(len(audio) // 2, int(rate * 0.03))
                ramp = np.linspace(0, 1, k, dtype="float32")[:, None]
                audio[:k] *= ramp
                audio[len(audio) - k:] *= ramp[::-1]
            sf.write(path, audio, rate, subtype=kind)
            del audio  # one track in memory at a time
        return ", ".join(said + (["every track faded"] if on("fades") else [])) or None

    def save(values):
        for rule in RULES:
            opensing.settings.set(rule, bool(values.get(rule)))
        opensing.settings.set("strength", max(0, min(100, float(values.get("strength", 30)))))
        return "Saved. The next song made gets the new blend."

    opensing.step("tracks", smooth)
    opensing.card(
        note="Blends a song's separated tracks a little smoother before they are kept: the voices quieter where "
             "nobody sings, and no click where a track starts or stops. Songs made before stay as they are.",
        fields=[{"name": rule, "label": label, "kind": "switch"} for rule, (label, _) in RULES.items()]
        + [{"name": "strength", "label": "How strong", "kind": "slider", "min": 0, "max": 100, "step": 10}],
        actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
        status=lambda: {"values": {**{rule: on(rule) for rule in RULES}, "strength": opensing.settings.get("strength", 30)}},
    )
