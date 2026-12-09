"""Banana welcome: an example of an add-on that listens to who joins and to the queue.

When someone new joins the party (singer_joined), bananas burst up the TV with a welcome beside their name. And the
TV keeps count of the songs waiting to be sung (queue_changed): the bunch.

Try it:  python helper/addons.py try addons/banana-welcome event singer_joined singer=Ann
         python helper/addons.py try addons/banana-welcome event queue_changed songs=3
"""


def bunch(queue):
    """The TV's line for the songs waiting, or nothing when there are none."""
    n = len(queue)
    return f"🍌 {n} song{'' if n == 1 else 's'} in the bunch" if n else ""


def setup(opensing):
    def joined(singer):
        opensing.burst("Welcome", by=singer["singer"])
        for _ in range(5):
            opensing.burst("🍌", where="across")

    opensing.on("singer_joined", joined)
    opensing.on("queue_changed", lambda queue: opensing.show("tv", bunch(queue)))
