"""Source-line tags: each top-level block names the buffer line it starts on.

Measured at all three layers CLAUDE.md asks for -- the parser alone
(`md.convert`), the parser plus the allowlist (`sanitize(md.convert())`) and
the whole pipeline (`render_fragment`) -- because a tag can be produced
correctly and then dropped, or survive and break something downstream.
"""

import pathlib
import re

import pytest
from xedown import vendoring
from xedown.mdext import SOURCE_LINE_ATTRIBUTE, SourceLineIndex, make_extensions
from xedown.renderer import render_fragment
from xedown.sanitizer import sanitize

_TAG = re.compile(r'<(\w+)[^>]*\bdata-source-line="([0-9]+)"')


@pytest.fixture
def convert():
    markdown_module = vendoring.import_markdown()

    def _convert(text):
        md = markdown_module.Markdown(
            extensions=list(vendoring.MARKDOWN_EXTENSIONS)
            + make_extensions(markdown_module)
        )
        return md.convert(text)

    return _convert


def tags(html):
    return [(tag, int(line)) for tag, line in _TAG.findall(html)]


def test_attribute_name_is_the_one_the_page_reads():
    assert SOURCE_LINE_ATTRIBUTE == "data-source-line"


def test_each_top_level_block_carries_its_zero_based_start_line(convert):
    text = "# Title\n\nFirst paragraph\nstill first.\n\n- one\n- two\n\n> quoted\n"
    assert tags(convert(text)) == [("h1", 0), ("p", 2), ("ul", 5), ("blockquote", 8)]


def test_lines_after_extra_blank_lines_are_counted(convert):
    assert tags(convert("\n\n\nalpha\n\n\n\nbeta\n")) == [("p", 3), ("p", 7)]


def test_fenced_code_is_tagged_on_its_pre(convert):
    text = "intro\n\n```python\nx = 1\ny = 2\n```\n\nafter\n"
    assert tags(convert(text)) == [("p", 0), ("pre", 2), ("p", 7)]


def test_line_numbers_stay_right_after_several_fences(convert):
    text = "```\na\nb\nc\n```\n\nmid\n\n~~~\nd\n~~~\n\nend\n"
    assert tags(convert(text)) == [("pre", 0), ("p", 6), ("pre", 8), ("p", 12)]


def test_a_heading_inside_a_fence_never_claims_a_later_heading(convert):
    # The later "## Usage" must not match the identical line inside the code.
    text = "# Doc\n\n```md\n## Usage\n```\n\n## Usage\n\ntext\n"
    assert tags(convert(text)) == [("h1", 0), ("pre", 2), ("h2", 6), ("p", 8)]


def test_identical_paragraphs_get_their_own_lines(convert):
    assert tags(convert("same\n\nsame\n\nsame\n")) == [("p", 0), ("p", 2), ("p", 4)]


def test_a_list_interrupting_a_paragraph_starts_on_its_own_line(convert):
    text = "A paragraph\n- item one\n- item two\n"
    assert tags(convert(text)) == [("p", 0), ("ul", 1)]


def test_heading_followed_directly_by_text(convert):
    assert tags(convert("## Head\nbody text\n")) == [("h2", 0), ("p", 1)]


def test_setext_heading_and_rule(convert):
    assert tags(convert("Title\n=====\n\n---\n\nend\n")) == [
        ("h1", 0),
        ("hr", 3),
        ("p", 5),
    ]


def test_table_is_tagged(convert):
    text = "para\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    assert tags(convert(text)) == [("p", 0), ("table", 2)]


def test_tabs_inside_a_line_still_match(convert):
    # normalize_whitespace expands interior tabs; matching must see the same.
    assert tags(convert("x\n\na\tb\tc\n")) == [("p", 0), ("p", 2)]


def test_crlf_source_counts_lines_like_the_buffer(convert):
    assert tags(convert("one\r\n\r\ntwo\r\n")) == [("p", 0), ("p", 2)]


def test_raw_html_block_is_never_tagged_and_still_unwrapped(convert):
    html = convert("before\n\n<div>\nraw\n</div>\n\nafter\n")
    # The placeholder <p> must stay bare, or RawHtmlPostprocessor cannot
    # find it and the block ends up nested inside a <p>.
    assert "<div>\nraw\n</div>" in html
    assert not re.search(r"<p[^>]*>\s*<div>", html)
    assert '<p data-source-line="0">before</p>' in html
    assert tags(html)[-1] == ("p", 6)


def test_reference_definitions_produce_no_tag_and_do_not_shift_lines(convert):
    text = "[x]: http://example.com\n\nsee [x]\n"
    assert tags(convert(text)) == [("p", 2)]


def test_nested_blocks_are_not_tagged(convert):
    text = "- one\n\n    nested para\n\n- two\n"
    assert [t for t, _ in tags(convert(text))] == ["ul"]


def test_tagging_does_not_change_the_rendered_structure(convert):
    text = "# T\n\npara *em*\n\n```\ncode\n```\n\n- a\n- b\n"
    stripped = re.sub(r' data-source-line="[0-9]+"', "", convert(text))
    markdown_module = vendoring.import_markdown()
    plain = markdown_module.Markdown(
        extensions=list(vendoring.MARKDOWN_EXTENSIONS)
        + make_extensions(markdown_module, source_lines=False)
    ).convert(text)
    assert stripped == plain


def test_the_tag_survives_the_sanitizer(convert):
    html = sanitize(convert("# T\n\nbody\n"))
    assert tags(html) == [("h1", 0), ("p", 2)]


def test_the_tag_survives_the_whole_pipeline():
    html = render_fragment("# T\n\n```\nx\n```\n\nbody\n")
    assert tags(html) == [("h1", 0), ("pre", 2), ("p", 6)]


@pytest.mark.parametrize(
    "value",
    ["-1", "1e3", "٧", "１", "12345678901", "", " 3", "3 ", "0x10", "javascript:"],
)
def test_sanitizer_drops_a_malformed_line_value(value):
    html = sanitize(f'<p data-source-line="{value}">x</p>')
    assert "data-source-line" not in html


def test_sanitizer_keeps_a_well_formed_line_value():
    assert sanitize('<p data-source-line="42">x</p>') == (
        '<p data-source-line="42">x</p>'
    )


def test_sanitizer_still_refuses_other_data_attributes():
    assert "data-" not in sanitize('<p data-x="1" data-source-lines="2">x</p>')


def test_index_finds_the_next_occurrence_at_or_after_the_cursor():
    index = SourceLineIndex(["a", "b", "a", "c"], fence_spans=[])
    assert index.find("a", 0) == 0
    assert index.find("a", 1) == 2
    assert index.find("a", 3) is None
    assert index.find("missing", 0) is None


def test_index_compares_stripped_lines():
    index = SourceLineIndex(["  - item  "], fence_spans=[])
    assert index.find("- item", 0) == 0


def test_index_skips_lines_inside_fences():
    index = SourceLineIndex(["```", "x", "```", "x"], fence_spans=[(0, 2)])
    assert index.find("x", 0) == 3


def test_index_ignores_blank_lines():
    index = SourceLineIndex(["", "a"], fence_spans=[])
    assert index.find("", 0) is None


_REPO = pathlib.Path(__file__).resolve().parents[2]
_DOCUMENTS = sorted(
    [*(_REPO / "tests" / "fixtures").glob("*.md"), *(_REPO / "docs").glob("*.md")]
    + [_REPO / "README.md", _REPO / "CHANGELOG.md"]
)


@pytest.mark.parametrize("path", _DOCUMENTS, ids=lambda p: p.name)
def test_every_real_document_renders_identically_without_its_tags(path, convert):
    """The ten-line case above, over every Markdown file in the repo.

    Stripping the attribute must give back exactly what the parse produces
    with tagging switched off -- the tags are additive or they are a bug.
    """
    text = path.read_text(encoding="utf-8")
    tagged = convert(text)
    markdown_module = vendoring.import_markdown()
    plain = markdown_module.Markdown(
        extensions=list(vendoring.MARKDOWN_EXTENSIONS)
        + make_extensions(markdown_module, source_lines=False)
    ).convert(text)
    assert re.sub(r' data-source-line="[0-9]+"', "", tagged) == plain
    assert SOURCE_LINE_ATTRIBUTE in tagged


def test_a_tab_the_fence_pass_did_not_claim_keeps_its_block_tagged():
    # Front matter is blanked between the tab sentry pass (31) and the fence
    # pass (25), so a fence line inside it pairs only in the first. The
    # tabbed block after it is then not code to the fence pass: it must be
    # tagged with its line exactly as if the sentry pass had never run.
    html = render_fragment("---\nx: |\n  ```\n---\n\n\tindented\tcode\n\n```\nopen\n")
    assert "\x1f" not in html
    assert '<pre data-source-line="5"><code>indented    code\n</code></pre>' in html
