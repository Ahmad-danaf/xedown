"""Keeping the reader's place across a mode switch: the pure half."""

import pytest
from xedown import sourcesync
from xedown.sourcesync import Anchor


def test_a_well_formed_anchor_parses():
    assert sourcesync.parse_anchor({"line": 12, "next": 20, "fraction": 0.5}) == (
        Anchor(12, 20, 0.5)
    )


def test_the_last_block_has_no_next_line():
    assert sourcesync.parse_anchor({"line": 3, "next": None, "fraction": 0.25}) == (
        Anchor(3, None, 0.25)
    )


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "12",
        [],
        {},
        {"line": "12", "fraction": 0},
        {"line": -1, "fraction": 0},
        {"line": 1.5, "fraction": 0},
        {"line": True, "fraction": 0},
        {"line": 5, "next": 4, "fraction": 0},
        {"line": 5, "next": "9", "fraction": 0},
        {"line": 5, "fraction": "half"},
        {"line": 5, "fraction": float("nan")},
    ],
)
def test_anything_else_is_no_anchor(raw):
    # The line comes from the page, which document HTML can influence: it is
    # untrusted input, not a value the host can assume is sane.
    assert sourcesync.parse_anchor(raw) is None


def test_fraction_is_clamped_into_the_block():
    assert sourcesync.parse_anchor({"line": 1, "fraction": 7}).fraction == 1.0
    assert sourcesync.parse_anchor({"line": 1, "fraction": -2}).fraction == 0.0


def test_a_missing_fraction_means_the_top_of_the_block():
    assert sourcesync.parse_anchor({"line": 4}) == Anchor(4, None, 0.0)


def test_anchor_at_the_top_of_a_block_is_its_line():
    assert sourcesync.anchor_to_place(Anchor(10, 30, 0.0), 100) == 10.0


def test_anchor_partway_through_a_block_interpolates_to_the_next():
    # A 20-line table scrolled halfway lands on its tenth row, not its header.
    assert sourcesync.anchor_to_place(Anchor(10, 30, 0.5), 100) == 20.0


def test_the_place_stays_fractional():
    # Rounding here is what made a peek drift: 74.98 must stay 74.98.
    assert sourcesync.anchor_to_place(Anchor(74, 76, 0.49), 149) == pytest.approx(74.98)


def test_the_last_block_interpolates_to_the_end_of_the_buffer():
    assert sourcesync.anchor_to_place(Anchor(80, None, 0.5), 100) == 90.0


def test_a_place_past_the_buffer_is_clamped():
    assert sourcesync.anchor_to_place(Anchor(500, None, 0.0), 100) == 99.0


def test_the_bottom_of_the_page_is_the_end_whatever_the_block():
    anchor = sourcesync.parse_anchor({"line": 3, "fraction": 0.2, "end": True})
    assert sourcesync.anchor_to_place(anchor, 100) is sourcesync.END


def test_only_a_literal_true_is_the_end():
    for raw in ("true", 1, None):
        anchor = sourcesync.parse_anchor({"line": 3, "end": raw})
        assert anchor.at_end is False


def test_no_anchor_or_no_buffer_gives_no_place():
    assert sourcesync.anchor_to_place(None, 100) is None
    assert sourcesync.anchor_to_place(Anchor(1, None, 0.0), 0) is None


def test_split_line_gives_the_line_and_how_far_into_it():
    assert sourcesync.split_line(7.25, 100) == (7, 0.25)
    assert sourcesync.split_line(7.0, 100) == (7, 0.0)


def test_split_line_clamps_to_the_buffer():
    assert sourcesync.split_line(500.5, 100) == (99, 0.0)
    assert sourcesync.split_line(-3.0, 100) == (0, 0.0)
    assert sourcesync.split_line(4.0, 0) == (0, 0.0)


def test_top_line_adds_how_far_into_the_line_the_view_starts():
    assert sourcesync.top_line(7, 10, 20) == pytest.approx(7.5)
    assert sourcesync.top_line(7, 30, 0) == 7.0


def test_top_line_never_reaches_the_next_line():
    assert sourcesync.top_line(7, 25, 20) < 8.0
    assert sourcesync.top_line(7, -5, 20) == 7.0


def test_at_end_only_for_something_that_scrolls():
    assert sourcesync.at_end(900, 1000, 100)
    assert sourcesync.at_end(899.5, 1000, 100)
    assert not sourcesync.at_end(850, 1000, 100)
    # Everything fits: the top is not "the end", or every short document
    # would be sent to the bottom.
    assert not sourcesync.at_end(0, 100, 100)


def test_cursor_on_screen_after_the_jump_stays_put():
    # The peek: toggle to Preview and back without scrolling. The cursor
    # was on screen, is on screen again, and must not move or lose a
    # selection.
    assert not sourcesync.cursor_should_move(120, 138, 100, 600)
    assert not sourcesync.cursor_should_move(100, 118, 100, 600)
    assert not sourcesync.cursor_should_move(582, 600, 100, 600)


def test_cursor_off_screen_or_cut_off_moves():
    # Otherwise the first keystroke would scroll back to wherever it was.
    assert sourcesync.cursor_should_move(0, 18, 100, 600)
    assert sourcesync.cursor_should_move(95, 113, 100, 600)
    assert sourcesync.cursor_should_move(590, 608, 100, 600)


def test_a_pixel_of_rounding_does_not_move_the_cursor():
    # Measured: the last line of a view scrolled to the very bottom ends at
    # 9392 when the visible area, in whole pixels, ends at 9391.
    assert not sourcesync.cursor_should_move(9376, 9392, 8741, 9391)
    assert sourcesync.cursor_should_move(9376, 9393, 8741, 9391)
    assert sourcesync.cursor_should_move(9000, 9018, 100, 600)
