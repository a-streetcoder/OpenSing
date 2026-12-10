"""An effect on the whole mix: a limiter for all the voices together, after each microphone's own effects.
See docs/addons.md, An effect on the whole mix.

    python helper/addons.py try addons/banana-limiter
    python helper/addons.py try addons/banana-limiter effect
"""


def setup(opensing):
    def create(rate):  # once, when the microphones are turned on
        import numpy as np
        gain = 1.0  # carried from block to block, so the voices don't jump in loudness

        def process(samples, amount):
            nonlocal gain
            # The slider sets the ceiling: at the top, the bunch is held under a tenth of full loudness.
            ceiling = 1 - 0.9 * amount
            peak = float(np.abs(samples).max())
            want = min(1.0, ceiling / peak) if peak else 1.0
            if want <= gain:  # a loud moment: the whole block turned down at once, so it keeps its shape
                gain = want
                return samples * np.float32(want)
            # Quieter again: back up over about a third of a second, never above what this block can take.
            new = gain + (want - gain) * (1 - np.exp(-len(samples) / (0.3 * rate)))
            out = samples * np.linspace(gain, new, len(samples), dtype=np.float32)
            gain = new
            return out

        return process

    opensing.mix_effect("banana-limiter", label="Banana limiter", create=create,
                        tip="Holds the whole bunch under a ceiling, so a loud chorus doesn't crackle. More sets the ceiling lower.")
