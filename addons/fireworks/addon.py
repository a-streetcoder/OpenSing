"""Fireworks: an example of an add-on that brings its own animation to the TV.

OpenSing tells it when a song starts and ends (events). It answers with bursts (hands that float up the screen, drawn
by OpenSing) and with a scene: an empty layer OpenSing puts over the TV for a few seconds, which this add-on's
styles (tv_css) turn into fireworks. No code of the add-on's runs on the TV: only its CSS.

Try it:  python helper/addons.py try addons/fireworks event song_ended singer=Ann
"""
import random

COLOURS = ["#ffd23f", "#ff4fa3", "#4fd1ff", "#7dff6b", "#ffffff"]


def css():
    """Forty sparks in five rockets of eight. Each rocket goes off somewhere else, a little later than the last;
    each spark flies its own way out from the middle of its rocket and fades."""
    random.seed(7)  # the same show every time, so the styles don't change between starts
    rules = ["""
.scene-fireworks b { color: #fff; text-shadow: 0 0 .3em #000, 0 0 1em #ffd23f; animation: fireworks-word 5s ease-out both; }
.scene-fireworks i { width: .9vw; height: .9vw; border-radius: 50%; opacity: 0; animation: fireworks-spark 1.6s ease-out both; }
@keyframes fireworks-spark { 0% { opacity: 1; transform: translate(0, 0) scale(1); } 100% { opacity: 0; transform: translate(var(--x), var(--y)) scale(.3); } }
@keyframes fireworks-word { 0% { opacity: 0; transform: scale(.6); } 15%, 80% { opacity: 1; transform: scale(1); } 100% { opacity: 0; } }
@media (prefers-reduced-motion: reduce) { .scene-fireworks i { animation: none; } }"""]
    for rocket in range(5):
        left, top, colour = random.randint(15, 75), random.randint(12, 45), COLOURS[rocket]
        for spark in range(8):
            x, y = random.randint(-16, 16), random.randint(-16, 16)
            rules.append(f".scene-fireworks i:nth-of-type({rocket * 8 + spark + 1}) {{ left: {left}vw; top: {top}vh; background: {colour}; "
                         f"box-shadow: 0 0 1vw {colour}; --x: {x}vw; --y: {y}vw; animation-delay: {rocket * 0.7:.1f}s; }}")
    return "\n".join(rules)


def setup(opensing):
    opensing.tv_css(css())

    def started(entry):
        for _ in range(6):  # a round of applause as the singer walks up
            opensing.burst("👏", where="across")

    def ended(entry):
        if entry["how"] == "sung":
            # solid: a screen of its own for five seconds, before the page says who is next
            opensing.scene("fireworks", seconds=5, text=f"Bravo, {entry['singer']}!" if entry["singer"] else "Bravo!", solid=True)

    opensing.on("song_started", started)
    opensing.on("song_ended", ended)
