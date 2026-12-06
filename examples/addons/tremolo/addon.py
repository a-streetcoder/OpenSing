"""An example add-on with three parts that work together: a voice effect, a preset that uses it, and a card in
Settings with the effect's own setting. See docs/addons.md.

    python helper/addons.py try examples/addons/tremolo
    python helper/addons.py try examples/addons/tremolo effect tremolo
    python helper/addons.py try examples/addons/tremolo save speed=8
"""


def setup(opensing):
    # --- The effect. create(rate) is called once for each microphone, when the microphones are turned on, and
    # returns the function that changes that microphone's sound, one small block at a time.
    def create(rate):
        import numpy as np  # the voice mix has numpy; imported here so the rest of the add-on loads without it
        # Read here, not for every block: this must be quick. create is called again when the setting is saved.
        speed = float(opensing.settings.get("speed", 6))
        at = 0  # how many samples this microphone has had, so the wobble carries on from block to block

        def process(samples, amount):
            nonlocal at
            t = (at + np.arange(len(samples))) / rate
            at += len(samples)
            # The slider, amount, is how deep the wobble goes: at 1 the voice dips to silence.
            return samples * (1 - amount * 0.5 * (1 + np.sin(2 * np.pi * speed * t))).astype(np.float32)

        return process

    opensing.effect("tremolo", label="Tremolo", create=create,
                    tip="The voice wobbles louder and quieter, like an old guitar amp. More makes it deeper.")

    # --- A preset for the Sound tab's list. An effect it doesn't name is left flat.
    opensing.preset("Wobbly", {"rev": 20, "tremolo": 60})

    # --- The card, with a slider of its own.
    def save(values):
        opensing.settings.set("speed", max(3, min(12, float(values.get("speed", 6)))))
        return "Saved. The effect is made again with the new speed, with the microphones still on."

    opensing.card(
        note="An example effect. Find its slider under Effects on each microphone, in the Sound tab.",
        fields=[{"name": "speed", "label": "Wobbles a second", "kind": "slider", "min": 3, "max": 12, "step": 1}],
        actions=[{"name": "save", "label": "Save", "run": save, "primary": True}],
        status=lambda: {"text": f"{opensing.settings.get('speed', 6):g} wobbles a second.", "values": {"speed": opensing.settings.get("speed", 6)}},
    )
