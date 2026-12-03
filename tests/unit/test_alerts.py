"""GitHub alerts (`> [!NOTE]` and its four siblings) as callouts.

Measured at the three layers separately -- the parse, the parse plus the
allowlist, and the whole pipeline -- because a callout the parser emits and
the sanitizer strips would look, from `render_fragment` alone, exactly like a
parser that never recognised it.
"""

import pytest
from xedown import renderer, sanitizer, vendoring
from xedown.mdext import ALERT_KINDS, make_extensions


@pytest.fixture
def convert():
    markdown_module = vendoring.import_markdown()

    def _convert(text):
        md = markdown_module.Markdown(
            extensions=list(vendoring.MARKDOWN_EXTENSIONS)
            + make_extensions(markdown_module, source_lines=False)
        )
        return md.convert(text)

    return _convert


@pytest.mark.parametrize(
    "marker, kind, title",
    [
        ("NOTE", "note", "Note"),
        ("TIP", "tip", "Tip"),
        ("IMPORTANT", "important", "Important"),
        ("WARNING", "warning", "Warning"),
        ("CAUTION", "caution", "Caution"),
    ],
)
def test_each_kind_becomes_a_titled_callout(convert, marker, kind, title):
    html = convert(f"> [!{marker}]\n> Useful *info*.")
    assert html == (
        f'<div class="markdown-alert markdown-alert-{kind}">\n'
        f'<p class="markdown-alert-title">{title}</p>\n'
        "<p>Useful <em>info</em>.</p>\n"
        "</div>"
    )


def test_the_table_is_exactly_githubs_five():
    assert [kind for kind, _ in ALERT_KINDS] == [
        "note",
        "tip",
        "important",
        "warning",
        "caution",
    ]


def test_the_marker_is_case_insensitive_and_may_trail_spaces(convert):
    html = convert("> [!tip]   \n> Text.")
    assert 'class="markdown-alert markdown-alert-tip"' in html
    assert "[!tip]" not in html


def test_a_marker_alone_in_its_paragraph_leaves_no_empty_paragraph(convert):
    html = convert("> [!WARNING]\n>\n> First.\n>\n> - a list")
    assert html == (
        '<div class="markdown-alert markdown-alert-warning">\n'
        '<p class="markdown-alert-title">Warning</p>\n'
        "<p>First.</p>\n"
        "<ul>\n<li>a list</li>\n</ul>\n"
        "</div>"
    )


def test_an_unknown_kind_stays_a_quote(convert):
    html = convert("> [!FOO]\n> Text.")
    assert html.startswith("<blockquote>")
    assert "[!FOO]" in html


def test_a_marker_with_nothing_after_it_stays_a_quote(convert):
    # An empty callout would be a coloured title over nothing.
    assert convert("> [!NOTE]").startswith("<blockquote>")


def test_text_on_the_marker_line_makes_it_an_ordinary_quote(convert):
    html = convert("> [!NOTE] Not a title\n> Text.")
    assert html.startswith("<blockquote>")
    assert "[!NOTE] Not a title" in html


def test_an_escaped_marker_is_literal(convert):
    html = convert("> \\[!NOTE]\n> Text.")
    assert html.startswith("<blockquote>")
    assert "[!NOTE]" in html


@pytest.mark.parametrize(
    "text",
    [
        "- > [!NOTE]\n  > Text.",
        "> > [!NOTE]\n> > Text.",
    ],
    ids=["in-a-list", "in-a-quote"],
)
def test_an_alert_nested_in_another_element_stays_a_quote(convert, text):
    # GitHub: "Alerts cannot be nested within other elements."
    html = convert(text)
    assert "markdown-alert" not in html
    assert "[!NOTE]" in html


def test_a_raw_html_blockquote_is_never_converted(convert):
    html = convert("<blockquote>\n[!NOTE]\nText.\n</blockquote>")
    assert "markdown-alert" not in html


def test_the_sanitizer_keeps_the_alert_classes():
    html = (
        '<div class="markdown-alert markdown-alert-caution">'
        '<p class="markdown-alert-title">Caution</p><p>x</p></div>'
    )
    assert sanitizer.sanitize(html) == html


@pytest.mark.parametrize(
    "given",
    [
        "markdown-alert-danger",
        "markdown-alert-note-x",
        "markdown-alertx",
        "markdown-alert-",
        "xedown-markdown-alert",
    ],
)
def test_only_the_exact_alert_classes_survive(given):
    result = sanitizer.sanitize(f'<div class="{given}">x</div>')
    assert result == "<div>x</div>"


def test_the_pipeline_keeps_the_callout_and_its_source_line():
    html = renderer.render_fragment("Intro.\n\n> [!IMPORTANT]\n> Read this.")
    assert (
        '<div class="markdown-alert markdown-alert-important" '
        'data-source-line="2">' in html
    )
    assert '<p class="markdown-alert-title">Important</p>' in html


def test_the_sanitizer_admits_a_class_for_every_kind_and_no_other():
    alerts = {"markdown-alert", "markdown-alert-title"} | {
        f"markdown-alert-{kind}" for kind, _ in ALERT_KINDS
    }
    assert sanitizer._ALLOWED_CLASSES - {"front-matter"} == alerts


def test_consecutive_alerts_separated_by_blank_lines_each_convert(convert):
    # GitHub's own documentation writes them exactly this way.
    html = convert("> [!NOTE]\n> One.\n\n> [!TIP]\n> Two.\n\n> Plain.")
    assert html.count('class="markdown-alert ') == 2
    assert "markdown-alert-note" in html and "markdown-alert-tip" in html
    assert html.endswith("<blockquote>\n<p>Plain.</p>\n</blockquote>")
