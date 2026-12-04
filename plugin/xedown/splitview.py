"""Side by side: how the two panes share the width, and which one leads.

Pure. The controller owns the `Gtk.Paned` and the scroll signals; this
module only decides the numbers and the rule that keeps the panes in step.
"""

import math

SOURCE = "source"
PREVIEW = "preview"
PANES = (SOURCE, PREVIEW)

DEFAULT_FRACTION = 0.5
# Neither pane may be dragged narrower than a fifth of the tab: past that a
# pane is a sliver nobody reads, and the divider is hard to find again.
MIN_FRACTION = 0.2
MAX_FRACTION = 0.8


def clamp_fraction(value):
    """`value` as a usable share of the width for the source pane.

    Never raises: anything that is not a finite number is the default.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return DEFAULT_FRACTION
    if not math.isfinite(value):
        return DEFAULT_FRACTION
    return min(MAX_FRACTION, max(MIN_FRACTION, float(value)))


def position_for(width, fraction):
    """The divider position, in pixels from the leading edge."""
    return round(max(0, width) * clamp_fraction(fraction))


def fraction_for(position, width):
    """The source pane's share of `width`, or None while there is no width."""
    if width <= 0:
        return None
    return clamp_fraction(position / width)


class ScrollLink:
    """Which pane leads; the other follows its scrolling.

    The leader is the pane the reader last touched -- scrolled, clicked or
    typed in. A follower moved by code receives no input, so following never
    changes the leader, and that is what stops the two panes chasing each
    other's scroll events back and forth.
    """

    def __init__(self, leader=SOURCE):
        if leader not in PANES:
            raise ValueError(f"unknown pane {leader!r}")
        self.leader = leader

    def touched(self, pane):
        """The reader acted in `pane`. Returns True when the leader changed."""
        if pane not in PANES:
            raise ValueError(f"unknown pane {pane!r}")
        changed = pane != self.leader
        self.leader = pane
        return changed

    def leads(self, pane):
        """`pane` scrolling should move the other one."""
        return pane == self.leader
