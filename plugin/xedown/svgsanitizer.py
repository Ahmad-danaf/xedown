"""Structural allowlist sanitizer for rendered Mermaid SVGs.

Parses SVG strictly as XML (with DTDs, entities, and processing instructions
rejected outright) and rebuilds it from explicit element, attribute, and CSS
URL allowlists. Regular-expression or substring blacklists are not sound and
are forbidden here, matching `sanitizer.py`'s design for HTML.
"""

import re
from xml.parsers import expat
from xml.sax.saxutils import escape, quoteattr

SVG_NS = "http://www.w3.org/2000/svg"
XHTML_NS = "http://www.w3.org/1999/xhtml"
XML_NS = "http://www.w3.org/XML/1998/namespace"

# Conservative bounds so a pathological SVG cannot exhaust memory or stack.
MAX_SVG_BYTES = 2 * 1024 * 1024
MAX_DEPTH = 128
MAX_ELEMENTS = 20000

# Inert SVG elements that Mermaid uses (or standard drawing/filter primitives).
# Active/external elements (script, a, image, use, animate*, set, feImage,
# iframe, object, embed, audio, video, handler, listener, ...) are absent and
# cause the whole SVG to be rejected.
SVG_ALLOWED_ELEMENTS = frozenset(
    {
        "circle",
        "clipPath",
        "defs",
        "desc",
        "ellipse",
        "feColorMatrix",
        "feComponentTransfer",
        "feDropShadow",
        "feFlood",
        "feFuncA",
        "feFuncB",
        "feFuncG",
        "feFuncR",
        "feGaussianBlur",
        "feMerge",
        "feMergeNode",
        "feOffset",
        "filter",
        "foreignObject",
        "g",
        "line",
        "linearGradient",
        "marker",
        "mask",
        "path",
        "polygon",
        "polyline",
        "radialGradient",
        "rect",
        "stop",
        "style",
        "svg",
        "switch",
        "symbol",
        "text",
        "title",
        "tspan",
    }
)

# Inert XHTML formatting elements allowed inside <foreignObject>.
# Flowchart, state, class, and ER diagrams in Mermaid use these for labels.
# Active, embedded, style, link, form, and SVG elements are excluded.
FO_ALLOWED_ELEMENTS = frozenset(
    {
        "b",
        "blockquote",
        "br",
        "code",
        "del",
        "div",
        "em",
        "i",
        "ins",
        "kbd",
        "li",
        "ol",
        "p",
        "pre",
        "s",
        "small",
        "span",
        "strong",
        "sub",
        "sup",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "u",
        "ul",
    }
)

_SVG_ALLOWED_ATTRS = frozenset(
    {
        "alignment-baseline",
        "aria-hidden",
        "aria-label",
        "aria-roledescription",
        "baseline-shift",
        "class",
        "clip-path",
        "clipPathUnits",
        "clip-rule",
        "color",
        "cx",
        "cy",
        "d",
        "display",
        "dominant-baseline",
        "dx",
        "dy",
        "fill",
        "fill-opacity",
        "fill-rule",
        "filter",
        "filterUnits",
        "flood-color",
        "flood-opacity",
        "font-family",
        "font-size",
        "font-style",
        "font-weight",
        "fx",
        "fy",
        "gradientTransform",
        "gradientUnits",
        "height",
        "id",
        "in",
        "in2",
        "intercept",
        "letter-spacing",
        "marker-end",
        "markerHeight",
        "marker-mid",
        "marker-start",
        "markerUnits",
        "markerWidth",
        "mask",
        "maskContentUnits",
        "maskUnits",
        "name",
        "offset",
        "opacity",
        "orient",
        "overflow",
        "pointer-events",
        "points",
        "preserveAspectRatio",
        "primitiveUnits",
        "r",
        "refX",
        "refY",
        "result",
        "role",
        "rx",
        "ry",
        "shape-rendering",
        "slope",
        "spreadMethod",
        "stdDeviation",
        "stop-color",
        "stop-opacity",
        "stroke",
        "stroke-dasharray",
        "stroke-dashoffset",
        "stroke-linecap",
        "stroke-linejoin",
        "stroke-miterlimit",
        "stroke-opacity",
        "stroke-width",
        "style",
        "tableValues",
        "text-anchor",
        "text-decoration",
        "title",
        "transform",
        "transform-origin",
        "type",
        "values",
        "vector-effect",
        "version",
        "viewBox",
        "visibility",
        "white-space",
        "width",
        "word-spacing",
        "x",
        "x1",
        "x2",
        "y",
        "y1",
        "y2",
    }
)

_FO_ALLOWED_ATTRS = frozenset(
    {"align", "class", "colspan", "dir", "id", "rowspan", "style", "title"}
)

_URL_BEARING_ATTRS = frozenset(
    {
        "clip-path",
        "fill",
        "filter",
        "marker-end",
        "marker-mid",
        "marker-start",
        "mask",
        "stroke",
    }
)

_ALLOWED_XML_SPACE = frozenset({"default", "preserve"})
_ALLOWED_DIR_VALUES = frozenset({"ltr", "rtl", "auto"})
_ALLOWED_ALIGN_VALUES = frozenset({"left", "center", "right", "justify"})
_ALLOWED_AT_RULES = frozenset({"keyframes", "-webkit-keyframes", "media", "supports"})
_FORBIDDEN_CSS_FUNCTIONS = frozenset(
    {
        "-moz-binding",
        "-webkit-image-set",
        "cross-fade",
        "expression",
        "image-set",
        "src",
    }
)
_FORBIDDEN_CSS_PROPERTIES = frozenset({"-moz-binding", "behavior"})

_DATA_ATTR_RE = re.compile(r"^data-[a-z0-9-]+$")
_FRAGMENT_REF_RE = re.compile(r"^#[A-Za-z0-9_.:-]+$")
_HEX_CHARS = frozenset("0123456789abcdefABCDEF")

_VOID_SVG_ELEMENTS = frozenset(
    {
        "circle",
        "ellipse",
        "feColorMatrix",
        "feDropShadow",
        "feFlood",
        "feFuncA",
        "feFuncB",
        "feFuncG",
        "feFuncR",
        "feGaussianBlur",
        "feMergeNode",
        "feOffset",
        "line",
        "path",
        "polygon",
        "polyline",
        "rect",
        "stop",
    }
)
_VOID_FO_ELEMENTS = frozenset({"br"})


class _RejectError(Exception):
    """Internal signal to abort parsing and return None."""


def _is_ident_char(ch):
    return ch.isalnum() or ch in ("-", "_") or ord(ch) >= 0x80


def _decode_css_escape(css, index):
    """Decode one CSS backslash escape starting right after `\\`.

    Returns `(decoded_char_or_empty, next_index)` or raises `_RejectError`
    on trailing backslash or NUL codepoint.
    """
    n = len(css)
    if index >= n:
        raise _RejectError("trailing backslash in CSS")
    ch = css[index]
    if ch == "\n" or ch == "\f":
        return "", index + 1
    if ch == "\r":
        if index + 1 < n and css[index + 1] == "\n":
            return "", index + 2
        return "", index + 1
    if ch in _HEX_CHARS:
        end = index
        while end < n and end - index < 6 and css[end] in _HEX_CHARS:
            end += 1
        codepoint = int(css[index:end], 16)
        if codepoint == 0 or codepoint > 0x10FFFF:
            raise _RejectError("invalid CSS hex escape")
        if end < n:
            if css[end] in (" ", "\t", "\n", "\f"):
                end += 1
            elif css[end] == "\r":
                end += 2 if (end + 1 < n and css[end + 1] == "\n") else 1
        return chr(codepoint), end
    return ch, index + 1


def _strip_css_comments(css):
    """Replace CSS comments with single spaces; reject unclosed comments and NUL."""
    if "\x00" in css:
        raise _RejectError("NUL byte in CSS")
    out = []
    i = 0
    n = len(css)
    quote = None
    while i < n:
        ch = css[i]
        if quote is not None:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(css[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and css[i + 1] == "*":
            end = css.find("*/", i + 2)
            if end < 0:
                raise _RejectError("unclosed CSS comment")
            # Replace with space so `u/*x*/rl(` cannot recombine into `url(`.
            out.append(" ")
            i = end + 2
            continue
        out.append(ch)
        i += 1
    if quote is not None:
        raise _RejectError("unclosed CSS string")
    return "".join(out)


def _decode_css_string(css, start):
    """Read a quoted CSS string starting at `start` (the opening quote)."""
    quote = css[start]
    i = start + 1
    n = len(css)
    chars = []
    while i < n:
        ch = css[i]
        if ch == "\\":
            decoded, i = _decode_css_escape(css, i + 1)
            chars.append(decoded)
            continue
        if ch == quote:
            return "".join(chars), i + 1
        if ch in ("\n", "\r", "\f"):
            raise _RejectError("newline in CSS string")
        chars.append(ch)
        i += 1
    raise _RejectError("unclosed CSS string")


def _consume_css_url(css, start):
    """Consume the contents of `url(...)` starting right after `(`.

    Only strictly internal fragment references (`#id`) are accepted.
    """
    n = len(css)
    i = start
    while i < n and css[i] in " \t\r\n\f":
        i += 1
    if i >= n:
        raise _RejectError("unclosed url()")
    if css[i] in ('"', "'"):
        value, i = _decode_css_string(css, i)
        while i < n and css[i] in " \t\r\n\f":
            i += 1
        if i >= n or css[i] != ")":
            raise _RejectError("malformed quoted url()")
        end = i + 1
    else:
        chars = []
        while i < n and css[i] != ")":
            ch = css[i]
            if ch == "\\":
                decoded, i = _decode_css_escape(css, i + 1)
                chars.append(decoded)
                continue
            if ch in ('"', "'", "("):
                raise _RejectError("unexpected character in url()")
            chars.append(ch)
            i += 1
        if i >= n or css[i] != ")":
            raise _RejectError("unclosed url()")
        value = "".join(chars).strip(" \t\r\n\f")
        end = i + 1
    if not _FRAGMENT_REF_RE.fullmatch(value):
        raise _RejectError("disallowed CSS url()")
    return end


def _validate_css(css, *, inline):
    """Validate CSS text (inside `<style>` or `style="..."`) structurally.

    Raises `_RejectError` on any disallowed at-rule, property, function,
    escape trick, malformed token, or non-fragment `url(...)`.
    """
    if not css:
        return ""
    cleaned = _strip_css_comments(css)
    i = 0
    n = len(cleaned)
    while i < n:
        ch = cleaned[i]
        if ch in (" ", "\t", "\r", "\n", "\f"):
            i += 1
            continue
        if ch in ('"', "'"):
            _, i = _decode_css_string(cleaned, i)
            continue
        if ch in ("{", "}"):
            if inline:
                raise _RejectError("block delimiter in inline style")
            i += 1
            continue
        if ch == "@":
            if inline:
                raise _RejectError("at-rule in inline style")
            i += 1
            chars = []
            while i < n:
                c = cleaned[i]
                if c == "\\":
                    decoded, i = _decode_css_escape(cleaned, i + 1)
                    chars.append(decoded)
                elif _is_ident_char(c):
                    chars.append(c)
                    i += 1
                else:
                    break
            at_name = "".join(chars).lower()
            if at_name not in _ALLOWED_AT_RULES:
                raise _RejectError(f"disallowed at-rule: @{at_name}")
            continue
        if ch == "\\" or _is_ident_char(ch):
            chars = []
            had_escape = False
            while i < n:
                c = cleaned[i]
                if c == "\\":
                    had_escape = True
                    decoded, i = _decode_css_escape(cleaned, i + 1)
                    chars.append(decoded)
                elif _is_ident_char(c):
                    chars.append(c)
                    i += 1
                else:
                    break
            ident = "".join(chars).lower()
            # Peek past whitespace to see if this identifier starts a function
            # or property declaration.
            j = i
            while j < n and cleaned[j] in " \t\r\n\f":
                j += 1
            if i < n and cleaned[i] == "(":
                if ident == "url":
                    if had_escape:
                        raise _RejectError("escaped url() is not allowed")
                    i = _consume_css_url(cleaned, i + 1)
                    continue
                if ident in _FORBIDDEN_CSS_FUNCTIONS:
                    raise _RejectError(f"disallowed CSS function: {ident}()")
            elif ident == "url" and had_escape and j < n and cleaned[j] == "(":
                raise _RejectError("escaped url() is not allowed")
            elif ident in _FORBIDDEN_CSS_PROPERTIES and j < n and cleaned[j] == ":":
                raise _RejectError(f"disallowed CSS property: {ident}")
            elif ident == "url" and j < n and cleaned[j] == "(":
                i = _consume_css_url(cleaned, j + 1)
                continue
            continue
        if ch == "(":
            # Reject stray `(` right after an escaped sequence handled above;
            # normal CSS grouping (calc(), rgb(), media queries) is fine.
            i += 1
            continue
        i += 1
    return cleaned


class _Node:
    __slots__ = ("attrs", "children", "in_fo", "ns", "tag")

    def __init__(self, tag, ns, in_fo, attrs):
        self.tag = tag
        self.ns = ns
        self.in_fo = in_fo
        self.attrs = attrs
        self.children = []


def _split_ns(name):
    if " " in name:
        uri, local = name.split(" ", 1)
        return uri, local
    return "", name


def _validate_svg_attr(attr_name, value, tag):
    """Return `(output_name, value)` to keep, `None` to strip, or raise."""
    uri, local = _split_ns(attr_name)
    if uri == XML_NS:
        if local == "space" and value in _ALLOWED_XML_SPACE:
            return f"xml:{local}", value
        raise _RejectError(f"disallowed xml attribute: {local}")
    if uri:
        raise _RejectError(f"disallowed namespaced attribute: {uri} {local}")
    # Strip preview CSP nonces from exported <style> elements.
    if tag == "style" and local == "nonce":
        return None
    if local in _SVG_ALLOWED_ATTRS or _DATA_ATTR_RE.fullmatch(local):
        if local == "style" or local in _URL_BEARING_ATTRS:
            value = _validate_css(value, inline=True)
        return local, value
    raise _RejectError(f"disallowed SVG attribute: {local}")


def _validate_fo_attr(attr_name, value):
    uri, local = _split_ns(attr_name)
    if uri:
        raise _RejectError(f"disallowed foreignObject namespaced attribute: {uri}")
    if local not in _FO_ALLOWED_ATTRS:
        raise _RejectError(f"disallowed foreignObject attribute: {local}")
    if local == "style":
        value = _validate_css(value, inline=True)
    elif local == "dir" and value.lower() not in _ALLOWED_DIR_VALUES:
        raise _RejectError(f"disallowed dir value: {value}")
    elif local == "align" and value.lower() not in _ALLOWED_ALIGN_VALUES:
        raise _RejectError(f"disallowed align value: {value}")
    elif local in ("colspan", "rowspan") and not value.isdigit():
        raise _RejectError(f"disallowed span value: {value}")
    return local, value


def _serialize(node, *, fo_root=False):
    parts = ["<", node.tag]
    if node.tag == "svg" and not node.in_fo:
        parts.append(f' xmlns="{SVG_NS}"')
    elif fo_root:
        parts.append(f' xmlns="{XHTML_NS}"')
    for name, value in node.attrs:
        parts.append(" ")
        parts.append(name)
        parts.append("=")
        parts.append(quoteattr(value))
    if not node.children:
        if node.in_fo and node.tag in _VOID_FO_ELEMENTS:
            parts.append(" />")
            return "".join(parts)
        if not node.in_fo and node.tag in _VOID_SVG_ELEMENTS:
            parts.append("/>")
            return "".join(parts)
    parts.append(">")
    child_is_fo_root = node.tag == "foreignObject" and not node.in_fo
    for child in node.children:
        if isinstance(child, str):
            parts.append(escape(child))
        else:
            parts.append(_serialize(child, fo_root=child_is_fo_root))
    parts.append("</")
    parts.append(node.tag)
    parts.append(">")
    return "".join(parts)


def sanitize_svg(svg):
    """Parse, validate, and rebuild a Mermaid SVG string, or return None.

    Accepts inert SVG primitives plus inert XHTML label subtrees inside
    `<foreignObject>` (used by Mermaid's flowchart, state, class, and ER
    diagrams). Any disallowed element, attribute, XML directive, malformed
    markup, or unsafe CSS/URL causes the entire SVG to be rejected (`None`).
    """
    if not isinstance(svg, str):
        return None
    raw = svg.strip()
    if not raw:
        return None
    encoded = raw.encode("utf-8", errors="strict")
    if len(encoded) > MAX_SVG_BYTES:
        return None

    stack = []
    root = None
    element_count = 0

    def reject(*_args):
        raise _RejectError("forbidden XML construct")

    def on_start(name, attrs):
        nonlocal root, element_count
        element_count += 1
        if element_count > MAX_ELEMENTS:
            raise _RejectError("too many elements")
        if len(stack) >= MAX_DEPTH:
            raise _RejectError("SVG nested too deeply")

        uri, local = _split_ns(name)
        parent = stack[-1] if stack else None
        in_fo = parent is not None and (
            parent.in_fo or (not parent.in_fo and parent.tag == "foreignObject")
        )

        if parent is None:
            if local != "svg" or uri not in ("", SVG_NS):
                raise _RejectError("root element must be svg")
        elif in_fo:
            if uri not in ("", XHTML_NS, SVG_NS) or local not in FO_ALLOWED_ELEMENTS:
                raise _RejectError(f"disallowed foreignObject element: {local}")
        else:
            if uri not in ("", SVG_NS) or local not in SVG_ALLOWED_ELEMENTS:
                raise _RejectError(f"disallowed SVG element: {local}")

        clean_attrs = []
        for attr_name, value in attrs.items():
            kept = (
                _validate_fo_attr(attr_name, value)
                if in_fo
                else _validate_svg_attr(attr_name, value, local)
            )
            if kept is not None:
                clean_attrs.append(kept)

        node = _Node(local, uri, in_fo, clean_attrs)
        if parent is None:
            root = node
        else:
            parent.children.append(node)
        stack.append(node)

    def on_end(_name):
        if not stack:
            raise _RejectError("unbalanced closing tag")
        node = stack.pop()
        if not node.in_fo and node.tag == "style":
            css = "".join(c for c in node.children if isinstance(c, str))
            node.children = [_validate_css(css, inline=False)]

    def on_data(data):
        if not stack:
            if data.strip():
                raise _RejectError("unexpected text outside root svg")
            return
        stack[-1].children.append(data)

    parser = expat.ParserCreate("UTF-8", " ")
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.StartElementHandler = on_start
    parser.EndElementHandler = on_end
    parser.CharacterDataHandler = on_data
    parser.StartDoctypeDeclHandler = reject
    parser.EntityDeclHandler = reject
    parser.UnparsedEntityDeclHandler = reject
    parser.NotationDeclHandler = reject
    parser.ProcessingInstructionHandler = reject
    # Comments are silently dropped (never re-emitted).
    parser.CommentHandler = lambda _data: None

    try:
        parser.Parse(encoded, True)
    except (expat.ExpatError, _RejectError, UnicodeError):
        return None

    if root is None or stack:
        return None
    return _serialize(root)
