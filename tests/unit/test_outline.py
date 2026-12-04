"""The document outline: which headings, where, and which one you are in."""

import pytest
from xedown import outline, sourcesync
from xedown.renderer import render_fragment


def _outline(text):
    return outline.from_html(render_fragment(text))


def test_each_top_level_heading_with_its_level_text_line_and_anchor():
    headings = _outline("# Title\n\nintro\n\n## Install\n\n### From source\n")
    assert headings == [
        outline.Heading(1, "Title", 0, "title"),
        outline.Heading(2, "Install", 4, "install"),
        outline.Heading(3, "From source", 6, "from-source"),
    ]


def test_text_is_what_the_preview_shows():
    (heading,) = _outline("# A *very* `important` [link](x.md) &amp; more\n")
    assert heading.text == "A very important link & more"


def test_setext_headings_count():
    assert [h.line for h in _outline("Title\n=====\n\nSub\n---\n")] == [0, 3]


def test_duplicate_headings_keep_their_own_anchors():
    anchors = [h.anchor for h in _outline("## Usage\n\n## Usage\n")]
    assert anchors == ["usage", "usage_1"]


def test_headings_inside_quotes_lists_and_code_are_not_sections():
    text = "# Real\n\n> ## quoted\n\n- ## in a list\n\n```\n# comment\n```\n"
    assert [h.text for h in _outline(text)] == ["Real"]


def test_a_document_without_headings_has_an_empty_outline():
    assert _outline("just text\n\nmore\n") == []


def test_an_empty_heading_is_skipped():
    assert [h.text for h in _outline("#\n\n## Kept\n")] == ["Kept"]


def test_a_heading_with_a_malformed_line_is_skipped():
    html = (
        '<h2 data-source-line="x" id="a">A</h2><h2 data-source-line="3" id="b">B</h2>'
    )
    assert [h.text for h in outline.from_html(html)] == ["B"]


# --- indentation ---------------------------------------------------------------


def test_depth_counts_the_levels_actually_used():
    # A document that jumps from h1 straight to h3 indents h3 one step, not two.
    headings = _outline("# A\n\n### B\n\n#### C\n\n### D\n")
    assert outline.depths(headings) == [0, 1, 2, 1]


def test_a_document_that_starts_at_h2_is_not_indented():
    assert outline.depths(_outline("## A\n\n### B\n")) == [0, 1]


# --- where you are ----------------------------------------------------------------


@pytest.fixture
def headings():
    return _outline("intro\n\n# A\n\ntext\n\n## B\n\ntext\n\n## C\n")


def test_the_current_heading_is_the_last_one_at_or_above_the_place(headings):
    assert [h.line for h in headings] == [2, 6, 10]
    assert outline.current_index(headings, 7.5) == 1
    assert outline.current_index(headings, 6.0) == 1
    assert outline.current_index(headings, 5.99) == 0


def test_before_the_first_heading_there_is_no_current_one(headings):
    assert outline.current_index(headings, 0.0) is None


def test_the_bottom_of_the_document_is_in_the_last_section(headings):
    assert outline.current_index(headings, sourcesync.END) == 2


def test_no_place_or_no_headings_means_no_current_heading(headings):
    assert outline.current_index(headings, None) is None
    assert outline.current_index([], 3.0) is None


# --- filtering ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "query, expected",
    [
        ("", True),
        ("  ", True),
        ("install", True),
        ("INSTALL", True),
        ("from  source", True),
        ("stall fro", True),
        ("uninstall", False),
    ],
)
def test_filter_is_a_case_blind_substring(query, expected):
    heading = outline.Heading(2, "Install from source", 0, "x")
    assert outline.matches(heading, query) is expected


def test_filter_ignores_accents():
    heading = outline.Heading(2, "Résumé", 0, "x")
    assert outline.matches(heading, "resume")
    assert outline.matches(outline.Heading(2, "Resume", 0, "x"), "résumé")
