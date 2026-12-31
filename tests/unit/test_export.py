"""Exporting the rendered document: the pure half."""

import base64
import html.parser
import pathlib
import struct
import zlib

import pytest
from xedown import export, sanitizer
from xedown.export import _sanitize_mermaid_svg, splice_rendered_mermaid


def _png(width=2, height=1):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x00\x00\x00" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


# --- file names -------------------------------------------------------------


def test_suggested_name_swaps_the_markdown_extension():
    assert export.suggested_name("/docs/notes.md", "pdf") == "notes.pdf"
    assert export.suggested_name("/docs/notes.markdown", "html") == "notes.html"


def test_suggested_name_keeps_a_dotted_stem():
    assert export.suggested_name("/docs/v1.2-plan.md", "pdf") == "v1.2-plan.pdf"


def test_an_unsaved_document_is_named_from_its_title():
    assert export.suggested_name(None, "pdf", title="Quarterly Plan") == (
        "Quarterly Plan.pdf"
    )


def test_a_title_that_cannot_be_a_file_name_is_cleaned():
    assert export.suggested_name(None, "html", title="a/b: c?") == "a-b- c-.html"
    assert export.suggested_name(None, "html", title="   ") == "Untitled.html"
    assert export.suggested_name(None, "pdf", title="." * 3) == "Untitled.pdf"


def test_a_very_long_title_is_shortened():
    name = export.suggested_name(None, "pdf", title="word " * 100)
    assert name.endswith(".pdf") and len(name) <= 84


def test_with_extension_adds_one_only_when_missing():
    assert export.with_extension("/tmp/out", "pdf") == "/tmp/out.pdf"
    assert export.with_extension("/tmp/out.PDF", "pdf") == "/tmp/out.PDF"
    assert export.with_extension("/tmp/out.html", "html") == "/tmp/out.html"
    assert export.with_extension("/tmp/out.htm", "html") == "/tmp/out.htm"


# --- the title ----------------------------------------------------------------


def test_title_is_the_first_top_level_heading():
    body = (
        '<p>x</p><h2>Not this</h2><h1 id="a">The <em>real</em> one</h1><h1>Later</h1>'
    )
    assert export.document_title(body, "/x/notes.md") == "The real one"


def test_title_falls_back_to_the_file_then_to_untitled():
    assert export.document_title("<p>no heading</p>", "/x/my-notes.md") == "my-notes"
    assert export.document_title("<p>no heading</p>", None) == "Untitled"


def test_title_collapses_whitespace():
    assert export.document_title("<h1>\n  Two\n  lines </h1>", None) == "Two lines"


# --- embedded images ------------------------------------------------------------


def test_a_local_png_is_embedded_as_a_data_uri(tmp_path):
    data = _png()
    path = tmp_path / "a.png"
    path.write_bytes(data)
    uri = export.embed_image(str(path))
    assert uri == "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def test_the_embedded_uri_passes_the_sanitizer(tmp_path):
    path = tmp_path / "a.png"
    path.write_bytes(_png())
    uri = export.embed_image(str(path))
    assert uri in sanitizer.sanitize(f'<img src="{uri}" alt="x">')


@pytest.mark.parametrize(
    "data, subtype",
    [
        (b"GIF89a" + b"\x01\x00\x01\x00" + b"\x00" * 20, "gif"),
        (b"\xff\xd8\xff\xe0" + b"\x00" * 20, "jpeg"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 20, "webp"),
    ],
)
def test_the_type_comes_from_the_bytes(tmp_path, data, subtype):
    path = tmp_path / "picture.png"  # the extension is not believed
    path.write_bytes(data)
    assert export.image_subtype(data) == subtype


def test_svg_is_never_embedded(tmp_path):
    # SVG is a scriptable document; the sanitizer refuses it as a data URI
    # and this must not mint one.
    path = tmp_path / "a.svg"
    path.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"></svg>')
    assert export.embed_image(str(path)) is None


def test_an_image_over_the_byte_cap_is_not_embedded(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "MAX_EMBEDDED_IMAGE_BYTES", 10)
    path = tmp_path / "a.png"
    path.write_bytes(_png())
    assert export.embed_image(str(path)) is None


def test_an_image_over_the_pixel_cap_is_not_embedded(tmp_path):
    path = tmp_path / "a.png"
    # Only the header: the size is what is claimed, not what is there.
    header = struct.pack(">IIBBBBB", 100_000, 100_000, 8, 2, 0, 0, 0)
    ihdr = b"IHDR" + header
    data = (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", len(header))
        + ihdr
        + struct.pack(">I", zlib.crc32(ihdr))
    )
    path.write_bytes(data)
    assert export.embed_image(str(path)) is None


def test_an_unreadable_image_is_not_embedded(tmp_path):
    assert export.embed_image(str(tmp_path / "missing.png")) is None
    assert export.embed_image(str(tmp_path)) is None


# --- dark appearance -------------------------------------------------------------


def test_dark_variables_are_lifted_out_of_the_theme():
    css = "body { color: red; }\nbody.dark {\n  --a: #000;\n  --b: #111;\n}\np {}"
    assert export.dark_declarations(css) == "--a: #000;\n  --b: #111;"


def test_no_dark_block_gives_nothing():
    assert export.dark_declarations("body { color: red; }") == ""


def test_every_built_in_theme_has_a_dark_block():
    from xedown import themes, vendoring

    for theme in themes.THEMES:
        css = vendoring.read_resource(theme.stylesheet)
        assert "--xedown-bg" in export.dark_declarations(css), theme.identifier


# --- the composed file -------------------------------------------------------------


class _Collector(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.attrs = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attrs.append((tag, dict(attrs)))


def _compose(**overrides):
    values = {
        "body": "<h1>Hello</h1><p>World</p>",
        "title": "Hello <World> & co",
        "light_css": "body { color: black; }",
        "dark_css": "body { color: white; }",
        "theme": "document",
        "lang": "en",
        "ui_direction": "ltr",
        "doc_direction": "rtl",
    }
    values.update(overrides)
    return export.compose_html(**values)


def test_the_file_has_no_script_at_all():
    page = _compose()
    collector = _Collector()
    collector.feed(page)
    assert "script" not in collector.tags


def test_the_file_forbids_scripts_itself():
    collector = _Collector()
    collector.feed(_compose())
    policies = [
        a["content"]
        for tag, a in collector.attrs
        if tag == "meta" and a.get("http-equiv") == "Content-Security-Policy"
    ]
    assert policies == [export.EXPORT_CSP]
    assert "default-src 'none'" in export.EXPORT_CSP
    assert "script-src" not in export.EXPORT_CSP


def test_the_title_is_escaped():
    page = _compose()
    assert "<title>Hello &lt;World&gt; &amp; co</title>" in page


def test_dark_styles_apply_only_on_a_dark_screen():
    collector = _Collector()
    collector.feed(_compose())
    media = [a.get("media") for tag, a in collector.attrs if tag == "style"]
    assert media == [None, "screen and (prefers-color-scheme: dark)"]


def test_directions_and_language_are_carried():
    page = _compose()
    assert '<html lang="en" dir="ltr">' in page
    assert 'dir="rtl"' in page


def test_a_missing_language_writes_no_attribute():
    assert "<html dir=" in _compose(lang=None)


def test_style_text_cannot_close_its_own_element():
    page = _compose(light_css="body{} </style><script>x()</script>")
    collector = _Collector()
    collector.feed(page)
    assert "script" not in collector.tags


def test_the_body_is_wrapped_like_the_preview():
    page = _compose()
    assert 'class="xedown-document"' in page
    assert 'class="light xedown-theme-document xedown-export"' in page


# --- the renderer's print and export pages ------------------------------------------


def _config(page):
    import json
    import re

    return json.loads(re.search(r"window\.xedownConfig = (\{.*?\});", page).group(1))


def test_print_and_export_pages_say_what_they_are_for_and_carry_no_copy_buttons():
    from xedown import renderer

    for purpose in (renderer.PURPOSE_PRINT, renderer.PURPOSE_EXPORT):
        config = _config(
            renderer.render_document("# x", code_copy_buttons=True, purpose=purpose)
        )
        assert config == {
            "codeCopy": False,
            "imageFallback": "placeholder",
            "purpose": purpose,
            "dark": False,
        }


def test_an_unknown_purpose_is_a_preview():
    from xedown import renderer

    assert _config(renderer.render_document("x", purpose="bogus"))["purpose"] == (
        "preview"
    )


def test_the_read_back_page_does_not_embed_images(tmp_path):
    from xedown import renderer

    (tmp_path / "a.png").write_bytes(_png())
    page = renderer.render_document(
        "![pic](a.png)", str(tmp_path), purpose=renderer.PURPOSE_EXPORT
    )
    assert "data:image/png" not in page


def test_an_export_page_carries_its_local_images_inside_it(tmp_path):
    from xedown import renderer

    (tmp_path / "a.png").write_bytes(_png())
    body = renderer.render_fragment("![pic](a.png)", str(tmp_path), for_export=True)
    assert 'src="data:image/png;base64,' in body
    assert "file:" not in body


def test_a_web_image_keeps_its_address_only_where_remote_images_are_allowed(tmp_path):
    from xedown import renderer

    allowed = renderer.render_fragment(
        "![pic](https://example.com/a.png)",
        str(tmp_path),
        fetch_remote=True,
        for_export=True,
    )
    assert 'src="https://example.com/a.png"' in allowed
    assert "xedown-image:" not in allowed

    blocked = renderer.render_fragment(
        "![pic](https://example.com/a.png)", str(tmp_path), for_export=True
    )
    assert "<img" not in blocked
    assert "Remote image, not loaded: https://example.com/a.png" in blocked


@pytest.mark.parametrize(
    "target, expected",
    [
        ("other.md", 'href="other.md"'),
        ("sub/page.md#part", 'href="sub/page.md#part"'),
        ("../up.md", 'href="../up.md"'),
        ("#here", 'href="#here"'),
        ("https://example.com/x", 'href="https://example.com/x"'),
        ("mailto:a@example.com", 'href="mailto:a@example.com"'),
    ],
)
def test_an_exported_link_keeps_the_target_the_author_wrote(tmp_path, target, expected):
    from xedown import renderer

    body = renderer.render_fragment(f"[x]({target})", str(tmp_path), for_export=True)
    assert expected in body


@pytest.mark.parametrize(
    "target", ["/home/someone/notes.md", "file:///home/someone/notes.md", "~/notes.md"]
)
def test_an_exported_link_never_names_a_path_on_this_machine(tmp_path, target):
    from xedown import renderer

    body = renderer.render_fragment(
        f"see [the notes]({target})", str(tmp_path), for_export=True
    )
    assert "the notes" in body
    assert "href" not in body and "someone" not in body


def test_a_real_document_exports_without_a_local_path():
    import pathlib

    fixtures = pathlib.Path(__file__).resolve().parents[1] / "fixtures"
    for name in ("showcase.md", "edge-cases.md", "linked.md"):
        text = (fixtures / name).read_text(encoding="utf-8")
        page = export.build_html(
            text,
            base_dir=str(fixtures),
            document_path=str(fixtures / name),
            highlighted=None,
        )
        assert "file://" not in page, name
        assert str(fixtures) not in page, name


def test_an_image_that_cannot_be_carried_says_so(tmp_path):
    from xedown import renderer

    (tmp_path / "a.svg").write_bytes(b"<svg/>")
    body = renderer.render_fragment("![logo](a.svg)", str(tmp_path), for_export=True)
    assert "logo (image not included)" in body
    assert "<img" not in body


def test_a_missing_image_in_an_export_is_a_placeholder(tmp_path):
    from xedown import renderer

    body = renderer.render_fragment("![gone](nope.png)", str(tmp_path), for_export=True)
    assert "<img" not in body
    assert "xedown-image-" in body


# --- highlighted code, read back from the page ---------------------------------------


def test_highlighted_code_is_spliced_into_its_own_block():
    body = (
        '<pre data-source-line="0"><code class="language-python">x = 1\n</code></pre>'
        "<p>between</p>"
        "<pre><code>plain\n</code></pre>"
    )
    fragments = [
        '<span class="hljs-variable">x</span> = <span class="hljs-number">1</span>\n',
        None,
    ]
    out = export.splice_highlighted_code(body, fragments)
    assert (
        '<code class="language-python hljs"><span class="hljs-variable">x</span> = '
        '<span class="hljs-number">1</span>\n</code>'
    ) in out
    assert "<pre><code>plain\n</code></pre>" in out
    assert "<p>between</p>" in out


def test_a_fragment_is_sanitized_before_it_is_spliced():
    body = '<pre><code class="language-js">x</code></pre>'
    out = export.splice_highlighted_code(
        body,
        [
            '<img src=x onerror="alert(1)"><script>bad()</script><span class="hljs-x">x</span>'
        ],
    )
    # Not highlighting at all, so the block stays exactly as rendered.
    assert out == body


def test_a_fragment_that_is_only_spans_survives_sanitizing():
    body = '<pre><code class="language-js">x</code></pre>'
    out = export.splice_highlighted_code(
        body, ['<span class="hljs-title function_" onclick="x()">x</span>']
    )
    assert '<span class="hljs-title">x</span>' in out


def test_a_fragment_whose_text_differs_leaves_its_block_plain():
    body = '<pre><code class="language-js">a &lt; b</code></pre>'
    assert export.splice_highlighted_code(body, ["<span>a &gt; b</span>"]) == body
    out = export.splice_highlighted_code(
        body, ['a <span class="hljs-op">&lt;</span> b']
    )
    assert '<span class="hljs-op">&lt;</span>' in out


def test_a_count_that_does_not_match_leaves_the_body_alone():
    body = '<pre><code class="language-js">x</code></pre>'
    assert export.splice_highlighted_code(body, ["<span>a</span>", None]) == body
    assert export.splice_highlighted_code(body, "not a list") == body
    assert export.splice_highlighted_code(body, [42]) == body


def test_a_real_render_splices_cleanly():
    from xedown import renderer

    body = renderer.render_fragment(
        "```python\ndef f():\n    pass\n```\n\n    indented\n"
    )
    out = export.splice_highlighted_code(
        body, ['<span class="hljs-keyword">def</span> f():\n    pass\n', None]
    )
    assert '<span class="hljs-keyword">def</span>' in out
    assert "indented" in out


# --- the whole file ---------------------------------------------------------------------


def test_the_dark_sheet_is_the_palette_on_body():
    _light, dark, identifier = export.export_stylesheets()
    assert identifier
    assert dark.startswith("body {")
    assert "--xedown-bg" in dark
    assert "body.dark" not in dark


def test_a_theme_with_its_own_dark_highlight_sheet_ends_on_the_reset():
    from xedown import stylesheets

    _, dark, _ = export.export_stylesheets(stylesheets.PreviewStyle(theme="repository"))
    assert "#0d1117" in dark  # GitHub Dark is in
    assert dark.rstrip().endswith(export._HLJS_RESET)


def test_a_theme_on_shared_syntax_tokens_needs_only_the_palette():
    from xedown import stylesheets

    _, dark, _ = export.export_stylesheets(stylesheets.PreviewStyle(theme="document"))
    assert ".hljs" not in dark


def test_an_exported_file_draws_tabs_at_the_views_width(tmp_path):
    from xedown import stylesheets

    page = export.build_html(
        "```\n\tx = 1\n```\n",
        base_dir=str(tmp_path),
        document_path=str(tmp_path / "notes.md"),
        highlighted=["\tx = 1\n"],
        style=stylesheets.PreviewStyle(tab_width=8),
    )
    assert "--xedown-tab-size: 8;" in page
    assert "tab-size: var(--xedown-tab-size, 4)" in page


def test_build_html_end_to_end(tmp_path):
    (tmp_path / "a.png").write_bytes(_png())
    text = "# Field Notes\n\n![map](a.png)\n\n```python\nx = 1\n```\n"
    page = export.build_html(
        text,
        base_dir=str(tmp_path),
        document_path=str(tmp_path / "notes.md"),
        highlighted=['<span class="hljs-variable">x</span> = 1\n'],
        lang="en",
    )
    assert "<title>Field Notes</title>" in page
    assert "data:image/png;base64," in page
    assert '<span class="hljs-variable">x</span>' in page
    assert "file:" not in page
    collector = _Collector()
    collector.feed(page)
    assert "script" not in collector.tags


def test_a_print_page_is_titled_and_a_preview_is_not():
    from xedown import renderer

    page = renderer.render_document(
        "# Plan & co\n\nx", purpose=renderer.PURPOSE_PRINT, document_path="/d/p.md"
    )
    assert "<title>Plan &amp; co</title>" in page
    assert "<title>p</title>" in renderer.render_document(
        "no heading", purpose=renderer.PURPOSE_PRINT, document_path="/d/p.md"
    )
    assert "<title>" not in renderer.render_document("# Plan")


# --- writing the file ---------------------------------------------------------------


def test_the_temporary_name_is_a_hidden_sibling(tmp_path):
    target = tmp_path / "notes.pdf"
    temporary = export.temporary_sibling(str(target))
    assert pathlib.Path(temporary).parent == tmp_path
    assert pathlib.Path(temporary).name.startswith(".notes.pdf.")
    assert temporary.endswith(".part")
    assert temporary != export.temporary_sibling(str(target))


def test_a_written_file_replaces_the_old_one_and_leaves_nothing_behind(tmp_path):
    target = tmp_path / "page.html"
    target.write_text("old")
    export.write_text_atomically(str(target), "new ✓")
    assert target.read_text(encoding="utf-8") == "new ✓"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["page.html"]


def test_a_failed_write_keeps_the_old_file_and_removes_its_temporary(tmp_path):
    target = tmp_path / "page.html"
    target.write_text("old")

    class Unwritable:
        def __str__(self):
            raise RuntimeError("cannot")

    with pytest.raises(TypeError):
        export.write_text_atomically(str(target), Unwritable())
    assert target.read_text() == "old"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["page.html"]


def test_a_printed_page_names_a_missing_image_as_written(tmp_path):
    from xedown import renderer

    text = "![gone](pics/nope.png)"
    printed = renderer.render_document(
        text, str(tmp_path), purpose=renderer.PURPOSE_PRINT
    )
    assert "pics/nope.png" in printed
    assert str(tmp_path) not in printed
    # The preview, read at this desk, still gives the full path.
    assert str(tmp_path) in renderer.render_document(text, str(tmp_path))


@pytest.mark.parametrize(
    "display, shown, absent",
    [
        ("placeholder", "xedown-image-error", None),
        ("alt", "the map", "xedown-image-error"),
        ("hidden", None, "the map"),
    ],
)
def test_build_html_follows_the_image_fallback_setting(
    tmp_path, display, shown, absent
):
    page = export.build_html(
        "![the map](missing.png)\n",
        base_dir=str(tmp_path),
        document_path=str(tmp_path / "notes.md"),
        highlighted=[],
        image_display=display,
    )
    body = page.split("<body", 1)[1]
    if shown:
        assert shown in body
    if absent:
        assert absent not in body


def test_mermaid_svg_sanitizer_accepts_simple_svg_and_rejects_scripts():
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10" fill="red"/></svg>'
    assert _sanitize_mermaid_svg(svg).startswith("<svg")
    bad = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    assert _sanitize_mermaid_svg(bad) is None


def test_splice_rendered_mermaid_replaces_mermaid_code_block():
    body = '<pre><code class="language-mermaid">graph TD\nA--&gt;B\n</code></pre>'
    mermaid = [
        {
            "source": "graph TD\nA-->B",
            "svg": '<svg xmlns="http://www.w3.org/2000/svg"><text>A</text></svg>',
            "error": False,
        }
    ]
    out = splice_rendered_mermaid(body, mermaid)
    assert '<figure class="xedown-mermaid' in out
    assert "<svg" in out
    assert "Mermaid source" in out
    assert "graph TD" in out


def test_splice_rendered_mermaid_leaves_block_on_mismatch_or_bad_svg():
    body = '<pre><code class="language-mermaid">graph TD\nA--&gt;B\n</code></pre>'
    out = splice_rendered_mermaid(
        body,
        [
            {
                "source": "different",
                "svg": '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
                "error": False,
            }
        ],
    )
    assert out == body
    out2 = splice_rendered_mermaid(
        body,
        [
            {
                "source": "graph TD\nA-->B",
                "svg": '<svg onload="x()"></svg>',
                "error": True,
            }
        ],
    )
    assert out2 == body


def test_splice_rendered_mermaid_accepts_foreign_object_and_skips_errors():
    body = '<pre><code class="language-mermaid">graph TD\nA--&gt;B\n</code></pre>'
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 30">'
        '<foreignObject x="0" y="0" width="80" height="30">'
        '<div xmlns="http://www.w3.org/1999/xhtml"><span>A</span></div>'
        "</foreignObject></svg>"
    )
    out = splice_rendered_mermaid(
        body, [{"source": "graph TD\nA-->B\n", "svg": svg, "error": False}]
    )
    assert "<foreignObject" in out
    assert "<span>A</span>" in out

    errored = splice_rendered_mermaid(
        body, [{"source": "graph TD\nA-->B", "svg": svg, "error": True}]
    )
    assert errored == body
