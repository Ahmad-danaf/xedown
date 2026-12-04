"""Keeping the reader's place across a mode switch. Pure logic, no GTK.

The renderer stamps each top-level block with the buffer line it starts on
(`mdext.SOURCE_LINE_ATTRIBUTE`). The page reports where the reader is as an
`Anchor` -- the block at the top of the view, the line of the block after it,
and how far through the block the view starts -- and the host turns that
into a fractional buffer line. The other way, the host hands the page the
fractional line at the top of the source view and the page scrolls to the
same place.

The line stays fractional both ways, which is what makes a peek -- switch and
straight back without scrolling -- land where it started rather than on the
nearest line start: a soft-wrapped paragraph is one buffer line many rows
tall. The bottom of the document is its own case (`END`), since a view that
cannot scroll any further cannot put the last lines at its top either.

An anchor arrives from the page, and document HTML can write its own
`data-source-line`, so `parse_anchor` treats it as untrusted input: anything
malformed is no anchor at all, and the caller falls back to the plain scroll
fraction it used before this existed.
"""

import math
from typing import NamedTuple

# The reader is at the very bottom of the document. A place, like a line.
END = "end"


class Anchor(NamedTuple):
    line: int
    next_line: int | None
    fraction: float
    at_end: bool = False


def _is_line(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def parse_anchor(raw):
    """The `Anchor` a scroll message carries, or None if it carries none."""
    if not isinstance(raw, dict):
        return None
    line = raw.get("line")
    if not _is_line(line):
        return None
    next_line = raw.get("next")
    if next_line is not None and (not _is_line(next_line) or next_line < line):
        return None
    fraction = raw.get("fraction", 0.0)
    if isinstance(fraction, bool) or not isinstance(fraction, (int, float)):
        return None
    if not math.isfinite(fraction):
        return None
    return Anchor(
        line,
        next_line,
        min(max(float(fraction), 0.0), 1.0),
        raw.get("end") is True,
    )


def anchor_to_place(anchor, line_count):
    """Where `anchor` puts the reader: a fractional buffer line, or `END`.

    Partway through a block is partway through its lines: a table scrolled
    halfway lands halfway down its rows. The last block has no next line, so
    it runs to the end of the buffer. None when there is nothing to go on.
    """
    if anchor is None or line_count <= 0:
        return None
    if anchor.at_end:
        return END
    end = anchor.next_line if anchor.next_line is not None else line_count
    line = anchor.line + anchor.fraction * max(0, end - anchor.line)
    return min(max(line, 0.0), float(line_count - 1))


def split_line(place, line_count):
    """`place` as a whole buffer line and how far into it, clamped."""
    if line_count <= 0 or place < 0:
        return 0, 0.0
    whole = math.floor(place)
    if whole > line_count - 1:
        return line_count - 1, 0.0
    return whole, min(max(place - whole, 0.0), 0.999)


def top_line(line, offset_px, height_px):
    """The source view's top as a fractional line.

    `offset_px` is how far below the top of `line` the view starts, and
    `height_px` how tall that line is.
    """
    if height_px <= 0:
        return float(line)
    within = min(max(offset_px / height_px, 0.0), 0.999)
    return line + within


def at_end(value, upper, page_size):
    """Whether a scroll position is the bottom of something that scrolls."""
    limit = upper - page_size
    return limit > 0 and value >= limit - 1


def cursor_should_move(cursor_top, cursor_bottom, view_top, view_bottom):
    """Whether the cursor has to come into view for typing to land there.

    All four are pixels in the same coordinates, measured once the view has
    reached its new place. A cursor wholly on screen stays exactly where it
    is, selection and all: toggling to Preview and straight back is a peek,
    not a request to move. Anything else is moved, or the first keystroke
    would scroll the view back to wherever it was.

    A pixel of slack at each edge: GTK reports the visible area in whole
    pixels and the scroll position in fractional ones, so a cursor on the
    last line of a view scrolled to the very bottom measures one pixel out.
    """
    return not (
        view_top - _SLACK_PX <= cursor_top and cursor_bottom <= view_bottom + _SLACK_PX
    )


_SLACK_PX = 1
