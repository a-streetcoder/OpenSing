"""Banana welcome: an example of an add-on that listens to who joins and to the queue.

When someone new joins the party (singer_joined), a banana floats up the TV with their name beside it: one each, so
a crowd arriving at once stays within the TV's dozen a second. And the TV keeps count of the songs waiting to be
sung (queue_changed): the bunch.

Try it:  python helper/addons.py try addons/banana-welcome event singer_joined singer=Ann
         python helper/addons.py try addons/banana-welcome event queue_changed songs=3
"""


def bunch(queue):
    """The TV's line for the songs waiting, or nothing when there are none."""
    n = len(queue)
    return f"🍌 {n} song{'' if n == 1 else 's'} in the bunch" if n else ""


def setup(opensing):
    opensing.on("singer_joined", lambda singer: opensing.burst("🍌", by=singer["singer"], where="across"))
    opensing.on("queue_changed", lambda queue: opensing.show("tv", bunch(queue)))
