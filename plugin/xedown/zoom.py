"""Preview zoom: the levels it steps through, and what a wheel turn means.

Pure logic — no GTK imports belong in this module. `preview.py` turns a
`GdkEventScroll` into the plain delta `WheelAccumulator.feed` takes, and the
controller stores the result as the `preview_zoom` setting, which is what
makes one zoom level apply to every open preview and survive a restart.

Zoom is the whole page, the way a browser does it -- text, images, code and
the content column together -- and it multiplies the *Text size* preference
rather than replacing it. It is applied with WebKit's own zoom level on the
host side, so it needs no stylesheet, script or CSP change in the page.
"""

import bisect
import math

# Firefox's ladder, so Ctrl+= lands on numbers a reader may already know from
# their browser. A fixed ladder rather than "multiply by 1.1" is deliberate: a
# multiplied zoom drifts, and in-then-out would leave 99.99% stored as a
# non-default value.
LEVELS = (30, 50, 67, 80, 90, 100, 110, 120, 133, 150, 170, 200, 240, 300, 400, 500)
DEFAULT = 100
MINIMUM = LEVELS[0]
MAXIMUM = LEVELS[-1]


def step(current, steps):
    """`current` moved `steps` rungs up the ladder (down when negative).

    A value that is not on the ladder -- typed into Preferences, or written
    into the settings file by hand -- moves to its neighbouring rung in the
    direction asked, never past it. Either end of the ladder is a stop.
    """
    level = current
    if steps > 0:
        for _ in range(steps):
            index = bisect.bisect_right(LEVELS, level)
            if index >= len(LEVELS):
                return MAXIMUM
            level = LEVELS[index]
    elif steps < 0:
        for _ in range(-steps):
            index = bisect.bisect_left(LEVELS, level)
            if index == 0:
                return MINIMUM
            level = LEVELS[index - 1]
    return level


def factor(percent):
    """`percent` as the multiplier WebKit's zoom level takes."""
    return percent / 100.0


def describe(percent):
    """What the mode bar and a screen reader say: `"133%"`."""
    return f"{round(percent)}%"


class WheelAccumulator:
    """Turns scroll deltas into whole zoom steps.

    A mouse wheel notch arrives as a delta of 1.0; a touchpad sends a stream
    of small fractions. Adding them up and spending whole steps is what keeps
    a two-finger swipe from jumping ten levels -- and from writing the
    settings file ten times -- while still letting a fast flick of a free-
    spinning wheel move more than one rung.

    Deltas follow GDK's sign: negative is scrolling up, which zooms in, so
    `feed` returns positive steps for zoom in.
    """

    def __init__(self):
        self._total = 0.0

    def feed(self, delta_y):
        """Add one event's delta. Returns the whole steps it completed."""
        if not math.isfinite(delta_y) or delta_y == 0:
            return 0
        if self._total and (delta_y > 0) != (self._total > 0):
            # A reversal starts fresh: half a step left over from the other
            # direction would otherwise swallow the first notch this way.
            self._total = 0.0
        self._total += delta_y
        whole = math.trunc(self._total)
        self._total -= whole
        return -whole

    def reset(self):
        """Forget any partial step, e.g. once Ctrl is let go."""
        self._total = 0.0
