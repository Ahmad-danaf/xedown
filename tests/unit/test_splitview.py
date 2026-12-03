import math

import pytest
from xedown import splitview
from xedown.splitview import ScrollLink


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.5, 0.5),
        (0.35, 0.35),
        (0.0, splitview.MIN_FRACTION),
        (1.0, splitview.MAX_FRACTION),
        (-3, splitview.MIN_FRACTION),
        (7, splitview.MAX_FRACTION),
    ],
)
def test_a_fraction_is_clamped_to_a_readable_share(value, expected):
    assert splitview.clamp_fraction(value) == expected


@pytest.mark.parametrize("value", [None, "0.4", math.nan, math.inf, True, [0.4]])
def test_an_unusable_fraction_is_the_default(value):
    assert splitview.clamp_fraction(value) == splitview.DEFAULT_FRACTION


def test_position_and_fraction_round_trip():
    position = splitview.position_for(1000, 0.4)
    assert position == 400
    assert splitview.fraction_for(position, 1000) == pytest.approx(0.4)


def test_a_divider_dragged_to_the_edge_reads_back_clamped():
    assert splitview.fraction_for(5, 1000) == splitview.MIN_FRACTION
    assert splitview.fraction_for(995, 1000) == splitview.MAX_FRACTION


def test_no_width_has_no_fraction():
    # Before the paned is allocated a position means nothing, and must not
    # overwrite the share the reader chose.
    assert splitview.fraction_for(0, 0) is None
    assert splitview.position_for(0, 0.5) == 0


def test_the_source_leads_until_the_preview_is_touched():
    link = ScrollLink()
    assert link.leads(splitview.SOURCE)
    assert not link.leads(splitview.PREVIEW)
    assert link.touched(splitview.PREVIEW) is True
    assert link.leads(splitview.PREVIEW)
    assert not link.leads(splitview.SOURCE)


def test_touching_the_leader_again_changes_nothing():
    link = ScrollLink(splitview.PREVIEW)
    assert link.touched(splitview.PREVIEW) is False
    assert link.leader == splitview.PREVIEW


def test_a_follower_moved_by_code_never_becomes_the_leader():
    # The rule that keeps the panes from chasing each other: only `touched`
    # moves the lead, and the controller calls it only for real input.
    link = ScrollLink()
    for _ in range(3):
        assert not link.leads(splitview.PREVIEW)
    assert link.leader == splitview.SOURCE


@pytest.mark.parametrize("pane", ["left", "", None])
def test_an_unknown_pane_is_refused(pane):
    with pytest.raises(ValueError):
        ScrollLink().touched(pane)
    with pytest.raises(ValueError):
        ScrollLink(pane)
