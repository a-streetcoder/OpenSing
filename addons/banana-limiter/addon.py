"""An effect on the whole mix: a limiter for all the voices together, after each microphone's own effects.
See docs/addons.md, An effect on the whole mix.

    python helper/addons.py try addons/banana-limiter
    python helper/addons.py try addons/banana-limiter effect
"""


def setup(opensing):
    def create(rate):  # once, when the microphones are turned on
        import numpy as np
        # The gain slides from block to block, never jumps: a jump at a block's edge is a click, and many are a crackle.
        gain, quiet = 1.0, 0  # quiet: how many samples have needed less turning down than now
        hold, attack = int(0.1 * rate), max(1, int(0.002 * rate))

        def process(samples, amount):
            nonlocal gain, quiet
            # The slider sets the ceiling: at the top, the bunch is held under a tenth of full loudness.
            ceiling = 1 - 0.9 * amount
            peak = float(np.abs(samples).max())
            want = min(1.0, ceiling / peak) if peak else 1.0
            if want <= gain:  # as loud or louder: down to it across this block, and the hold starts again
                new, quiet = want, 0
            else:  # quieter: held for a tenth of a second (a block is shorter than a low note's wave, so its peak
                # wobbles), then back up over about a third of a second
                quiet += len(samples)
                new = gain if quiet < hold else gain + (want - gain) * (1 - np.exp(-len(samples) / (0.3 * rate)))
            ramp = np.linspace(gain, new, len(samples), dtype=np.float32)
            if new < gain:  # down within 2 ms, so a sudden loud start barely passes the ceiling, then held there
                fast = min(len(samples), attack)
                ramp[:fast], ramp[fast:] = np.linspace(gain, new, fast, dtype=np.float32), new
            out = samples * ramp
            gain = new
            return out

        return process

    opensing.mix_effect("banana-limiter", label="Banana limiter", create=create,
                        tip="Holds the whole bunch under a ceiling, so a loud chorus doesn't crackle. More sets the ceiling lower.")
