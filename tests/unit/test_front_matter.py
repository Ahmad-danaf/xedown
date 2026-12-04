"""YAML front matter (Jekyll, Hugo, Astro, Obsidian, MkDocs) on line 1.

Shown as a closed `<details>` -- one muted line, "Front matter", that opens
to the fields -- instead of being read as two rules and a paragraph of
`key: value` noise. No YAML library: a line is a field only in the plain
`key: value` shape, and a block with anything else in it is shown as it was
written, in a code block.
"""

import re

import pytest
from xedown import renderer, sanitizer, vendoring
from xedown.mdext import make_extensions, parse_front_matter


@pytest.fixture
def convert():
    markdown_module = vendoring.import_markdown()

    def _convert(text):
        md = markdown_module.Markdown(
            extensions=list(vendoring.MARKDOWN_EXTENSIONS)
            + make_extensions(markdown_module, source_lines=False)
        )
        # Whitespace between tags is the serializer's prettifying, not
        # structure.
        return re.sub(r">\n+<", "><", md.convert(text))

    return _convert


# -- the pure split ---------------------------------------------------------


def test_a_simple_block_splits_into_fields():
    lines = ["---", "title: Hi", "tags: [a, b]", "---", "", "Body."]
    found = parse_front_matter(lines)
    assert found.end == 4
    assert found.fields == [("title", "Hi"), ("tags", "[a, b]")]
    assert found.raw == "title: Hi\ntags: [a, b]"


def test_the_closing_line_may_be_three_dots():
    found = parse_front_matter(["---", "a: 1", "...", "x"])
    assert found.end == 3


def test_fence_lines_may_trail_spaces():
    found = parse_front_matter(["---  ", "a: 1", "--- ", "x"])
    assert found.end == 3


def test_one_matching_pair_of_quotes_is_taken_off_a_value():
    found = parse_front_matter(["---", 'a: "quoted"', "b: 'single'", 'c: "half', "---"])
    assert found.fields == [("a", "quoted"), ("b", "single"), ("c", '"half')]


def test_blank_lines_inside_are_skipped():
    found = parse_front_matter(["---", "a: 1", "", "b: 2", "---"])
    assert found.fields == [("a", "1"), ("b", "2")]


@pytest.mark.parametrize(
    "body",
    [
        ["tags:", "  - a", "  - b"],
        ["a: 1", "# a comment"],
        ["a: 1", "  continued"],
        ["nested:", "  key: value"],
    ],
    ids=["list", "comment", "continuation", "nested"],
)
def test_anything_but_flat_fields_keeps_the_raw_text_and_no_fields(body):
    found = parse_front_matter(["---", *body, "---", "x"])
    assert found is not None
    assert found.fields is None
    assert found.raw == "\n".join(body)


def test_a_key_with_spaces_is_still_yaml():
    found = parse_front_matter(["---", "Last updated: 2024", "tags:", "  - a", "---"])
    assert found is not None
    assert found.fields is None
    assert found.raw == "Last updated: 2024\ntags:\n  - a"


@pytest.mark.parametrize(
    "body",
    [
        ["", "# Intro", "", "Status: draft", "", "Some text here.", ""],
        ["Status: draft", "", "Some text here."],
        ["# Notes", "a: 1"],
    ],
    ids=["heading-first", "a-paragraph", "comment-first"],
)
def test_a_rule_above_prose_with_one_field_line_is_not_front_matter(body):
    # One `key: value` line is not enough when the rest is not YAML: the
    # heading and paragraph must render, not vanish into a folded block.
    assert parse_front_matter(["---", *body, "---", "", "More text"]) is None


@pytest.mark.parametrize(
    "lines",
    [
        ["", "---", "a: 1", "---"],
        ["--- ", "a: 1"],
        ["----", "a: 1", "----"],
        ["Title", "---", "a: 1", "---"],
        ["---", "Some text", "---"],
        ["---", "---"],
    ],
    ids=[
        "not-on-line-1",
        "never-closed",
        "four-dashes",
        "setext",
        "no-field-at-all",
        "empty",
    ],
)
def test_what_is_not_front_matter(lines):
    # A rule followed by a setext heading must stay what it is, so a block
    # with no `key:` line at all is not taken. An empty block is not shown.
    found = parse_front_matter(lines)
    if lines == ["---", "---"]:
        assert found is not None and found.fields == [] and found.end == 2
    else:
        assert found is None


# -- the parse ---------------------------------------------------------------


def test_fields_become_a_closed_details_with_a_table(convert):
    html = convert("---\ntitle: Hi *there*\ntags: [a]\n---\n\nBody.")
    assert html == (
        '<div class="front-matter">'
        "<details><summary>Front matter</summary>"
        "<table><tbody>"
        "<tr><th>title</th><td>Hi *there*</td></tr>"
        "<tr><th>tags</th><td>[a]</td></tr>"
        "</tbody></table></details></div>"
        "<p>Body.</p>"
    )


def test_nested_yaml_is_shown_as_written_in_a_code_block(convert):
    html = convert("---\ntags:\n  - a <b>\n---\nBody.")
    assert html == (
        '<div class="front-matter">'
        "<details><summary>Front matter</summary>"
        '<pre><code class="language-yaml">tags:\n  - a &lt;b&gt;\n</code></pre>'
        "</details></div>"
        "<p>Body.</p>"
    )


def test_empty_front_matter_shows_nothing(convert):
    assert convert("---\n---\nBody.") == "<p>Body.</p>"


def test_without_front_matter_the_rules_are_rules(convert):
    html = convert("Intro\n\n---\n\na: 1\n\n---")
    assert "front-matter" not in html
    assert html.count("<hr />") == 2


# -- the pipeline ------------------------------------------------------------


def test_the_sanitizer_keeps_the_front_matter_class():
    html = '<div class="front-matter"><details><summary>Front matter</summary></details></div>'
    assert sanitizer.sanitize(html) == html


def test_the_pipeline_keeps_it_and_every_line_number_after_it():
    text = "---\ntitle: Hi\n---\n\n# Heading\n\nPara."
    html = renderer.render_fragment(text)
    assert '<div class="front-matter" data-source-line="0">' in html
    assert '<h1 data-source-line="4"' in html or (
        'data-source-line="4"' in html and "<h1" in html
    )
    assert 'data-source-line="6"' in html


# -- the setting ---------------------------------------------------------------


def _fragment(front_matter):
    return renderer.render_fragment(
        "---\ntitle: Hi\n---\n\nBody.", front_matter=front_matter
    )


def test_folded_is_the_default_and_closed():
    for value in (None, "folded", "nonsense"):
        html = _fragment(value)
        assert "<details>" in html and "open" not in html


def test_shown_opens_it():
    assert "<details open" in _fragment("shown")


def test_hidden_shows_nothing_and_still_takes_the_block_off():
    html = _fragment("hidden")
    assert "front-matter" not in html
    assert "title" not in html
    assert "<hr" not in html
    assert '<p data-source-line="4">Body.</p>' in html


def test_export_follows_the_setting(tmp_path):
    from xedown import export

    page = export.build_html(
        "---\ntitle: Hi\n---\n\nBody.",
        base_dir=str(tmp_path),
        document_path=str(tmp_path / "x.md"),
        highlighted=[],
        front_matter="hidden",
    )
    assert "front-matter" not in page.split("<body", 1)[1]


def test_the_setting_has_three_values_and_a_row():
    from xedown import a11y, prefs, settings

    setting = settings.by_name(settings.FRONT_MATTER)
    assert setting.choices == ("folded", "shown", "hidden")
    assert setting.default == "folded"
    rows = {row.setting: row for row in prefs.rows()}
    assert [value for value, _ in rows[settings.FRONT_MATTER].choices] == list(
        setting.choices
    )
    assert a11y.NAMES["prefs_front_matter"]
