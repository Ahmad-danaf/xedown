"""Structural allowlist tests for `xedown.svgsanitizer`."""

import pytest
from xedown import svgsanitizer


def test_accepts_simple_svg_and_emits_canonical_xmlns():
    svg = '<svg viewBox="0 0 10 10"><rect width="10" height="10" fill="red"/></svg>'
    out = svgsanitizer.sanitize_svg(svg)
    assert out is not None
    assert out.startswith('<svg xmlns="http://www.w3.org/2000/svg"')
    assert '<rect width="10" height="10" fill="red"/>' in out


def test_strips_comments_and_style_nonce():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg">'
        "<!-- comment -->"
        '<style nonce="secret-123">.node rect { fill: #fff; }</style>'
        '<g><text xml:space="preserve">a b</text></g>'
        "</svg>"
    )
    out = svgsanitizer.sanitize_svg(svg)
    assert out is not None
    assert "comment" not in out
    assert "nonce" not in out
    assert "secret-123" not in out
    assert 'xml:space="preserve"' in out
    assert ".node rect { fill: #fff; }" in out


def test_accepts_internal_fragment_urls_and_keyframes():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg">'
        "<style>@keyframes dash { to { stroke-dashoffset: 0; } }</style>"
        '<defs><marker id="arrow-1"><path d="M0 0 L10 5 L0 10 z"/></marker></defs>'
        '<line x1="0" y1="0" x2="10" y2="10" marker-end="url(#arrow-1)" '
        'style="stroke: #333; filter: url(#shadow_1); font-family: &quot;trebuchet ms&quot;, sans-serif"/>'
        "</svg>"
    )
    out = svgsanitizer.sanitize_svg(svg)
    assert out is not None
    assert "url(#arrow-1)" in out
    assert "@keyframes dash" in out


def test_accepts_foreign_object_with_inert_html_labels():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40">'
        '<foreignObject x="0" y="0" width="100" height="40">'
        '<div xmlns="http://www.w3.org/1999/xhtml" class="nodeLabel" '
        'style="display: inline-block; text-align: center">'
        "<span><b>Start</b><br/><i>here</i></span>"
        "</div>"
        "</foreignObject>"
        "</svg>"
    )
    out = svgsanitizer.sanitize_svg(svg)
    assert out is not None
    assert "<foreignObject" in out
    assert 'xmlns="http://www.w3.org/1999/xhtml"' in out
    assert "<b>Start</b>" in out
    assert "<br />" in out
    assert "<i>here</i>" in out


@pytest.mark.parametrize(
    "bad_inner",
    [
        "<script>alert(1)</script>",
        '<iframe src="https://evil.example"></iframe>',
        '<img src="https://evil.example/x.png"/>',
        '<a href="https://evil.example">click</a>',
        "<style>body { display: none; }</style>",
        '<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>',
        "<form><input/></form>",
        '<div onclick="alert(1)">hi</div>',
        '<div style="background: url(https://evil.example/x)">hi</div>',
        '<div style="background: \\75rl(https://evil.example/x)">hi</div>',
        '<div dir="javascript">hi</div>',
    ],
)
def test_rejects_unsafe_foreign_object_content(bad_inner):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg">'
        f'<foreignObject width="10" height="10">{bad_inner}</foreignObject>'
        "</svg>"
    )
    assert svgsanitizer.sanitize_svg(svg) is None


@pytest.mark.parametrize(
    "bad_svg",
    [
        None,
        "",
        "   ",
        "not svg at all",
        '<div xmlns="http://www.w3.org/1999/xhtml">hi</div>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>trailing',
        '<svg xmlns="http://www.w3.org/2000/svg"><unclosed></svg>',
        '<!DOCTYPE svg [<!ENTITY x "boom">]><svg xmlns="http://www.w3.org/2000/svg">&x;</svg>',
        '<?xml-stylesheet type="text/xsl" href="evil.xsl"?><svg xmlns="http://www.w3.org/2000/svg"/>',
        '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><ScRiPt>alert(1)</ScRiPt></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><a href="#ok">x</a></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><image href="https://evil.example/a.png"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><use href="https://evil.example/a.svg#x"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><animate attributeName="x" values="0;1"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect\n  onanimationstart="alert(1)"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect onfocusin="alert(1)"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect href="https://evil.example"/></svg>',
        (
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
            '<rect xlink:href="https://evil.example"/></svg>'
        ),
        '<svg xmlns="http://www.w3.org/2000/svg"><rect fill="url(https://evil.example/x)"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect marker-end="url(javascript:alert(1))"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect style="background: &#x75;rl(https://evil.example/x)"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect style="background: url(data:image/svg+xml,<svg/>)"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect style="background: \\75 rl(https://evil.example/x)"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect style="background: u\\0072l(https://evil.example/x)"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect style="width: expression(alert(1))"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect style="behavior: url(#x)"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect style="background: image-set(#x 1x)"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect style="a: b } body { color: red"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect style="@import url(#x)"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><style>@import "https://evil.example/a.css";</style></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><style>@\\69 mport "https://evil.example/a.css";</style></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><style>@font-face { src: url(#x); }</style></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><style>.a { background: url(https://evil.example/x); }</style></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><style>.a { background: url(/*x*/https://evil.example/x); }</style></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><style>.a { background: &#x75;rl(https://evil.example/x); }</style></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><style>.a { color: red; /* unclosed</style></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><style>.a { content: "unclosed; }</style></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect xml:base="https://evil.example/"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><rect data-bad_name="1"/></svg>',
        '<svg xmlns="http://evil.example/ns"><rect/></svg>',
    ],
)
def test_rejects_disallowed_or_bypass_svgs(bad_svg):
    assert svgsanitizer.sanitize_svg(bad_svg) is None


def test_css_comment_splitting_is_neutralized():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg">'
        '<rect style="background: u/*x*/rl(https://evil.example/x)"/>'
        "</svg>"
    )
    out = svgsanitizer.sanitize_svg(svg)
    assert out is not None
    assert "/*" not in out
    assert "url(" not in out.lower()
    assert "u rl(" in out


def test_accepts_journey_style_foreign_object_inheriting_svg_ns():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg">'
        '<foreignObject width="50" height="20">'
        '<div class="label">Open</div>'
        "</foreignObject></svg>"
    )
    out = svgsanitizer.sanitize_svg(svg)
    assert out is not None
    assert '<div xmlns="http://www.w3.org/1999/xhtml" class="label">Open</div>' in out


def test_dos_guards_reject_oversized_deep_and_huge_svgs(monkeypatch):
    monkeypatch.setattr(svgsanitizer, "MAX_SVG_BYTES", 64)
    big = '<svg xmlns="http://www.w3.org/2000/svg">' + "a" * 100 + "</svg>"
    assert svgsanitizer.sanitize_svg(big) is None

    monkeypatch.setattr(svgsanitizer, "MAX_SVG_BYTES", 1024 * 1024)
    monkeypatch.setattr(svgsanitizer, "MAX_DEPTH", 5)
    deep = (
        '<svg xmlns="http://www.w3.org/2000/svg">' + "<g>" * 6 + "</g>" * 6 + "</svg>"
    )
    assert svgsanitizer.sanitize_svg(deep) is None

    monkeypatch.setattr(svgsanitizer, "MAX_DEPTH", 128)
    monkeypatch.setattr(svgsanitizer, "MAX_ELEMENTS", 4)
    many = '<svg xmlns="http://www.w3.org/2000/svg">' + "<rect/>" * 5 + "</svg>"
    assert svgsanitizer.sanitize_svg(many) is None


def test_accepts_a_label_the_way_xmlserializer_writes_it():
    # What preview.js's exportableSvg() hands over for `A[one<br/>two]`.
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg"><foreignObject width="9" height="9">'
        '<div xmlns="http://www.w3.org/1999/xhtml"><p>one<br />two\u00a0x</p></div>'
        "</foreignObject></svg>"
    )
    out = svgsanitizer.sanitize_svg(svg)
    assert out is not None
    assert "one<br />two\u00a0x" in out


def test_accepts_the_tooltip_mermaid_puts_on_a_clickable_node():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg"><g title="a &lt; b"><rect/></g></svg>'
    )
    out = svgsanitizer.sanitize_svg(svg)
    assert out is not None
    assert 'title="a &lt; b"' in out
