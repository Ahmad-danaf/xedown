"""Exporting the rendered document. Pure logic, no GTK.

An exported HTML file is something the reader sends to someone else, so it
has to stand on its own: one file, its local images carried inside it, its
syntax colours already applied, and no script at all -- the recipient's
browser runs nothing xedown wrote. It keeps the reader's theme, and it
follows the *recipient's* light or dark setting, with the theme's own dark
palette, from plain CSS.

The body arrives already sanitized and already highlighted (exporter.py
reads it back out of a page that ran highlight.js), and is sanitized once
more on the way in, so the file holds nothing the preview's own allowlist
would not.
"""

import base64
import html
import html.parser
import os
import re
import secrets

from . import direction, imagelimits, sanitizer, stylesheets, themes, vendoring

# A file whose scripts are all refused, read by whichever browser opens it.
# Images may be embedded (data:) or on the web (https:, which the document
# named itself); styles are the inline ones below.
EXPORT_CSP = "default-src 'none'; img-src data: https:; style-src 'unsafe-inline'"

# Larger than any photograph a README carries, small enough that a document
# pointing at a video by mistake does not become a 2 GB HTML file.
MAX_EMBEDDED_IMAGE_BYTES = 10 * 1024 * 1024

MARKDOWN_EXTENSIONS = (".md", ".markdown")

_UNTITLED = "Untitled"
_MAX_STEM = 80
# Characters no file manager wants in a name, and control characters.
_UNSAFE_IN_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')


def suggested_name(document_path, extension, title=None):
    """The file name a save dialog offers: the document's, or its title's."""
    stem = None
    if document_path:
        base = os.path.basename(document_path)
        root, ext = os.path.splitext(base)
        stem = root if ext.lower() in MARKDOWN_EXTENSIONS else base
    if not stem:
        stem = _UNSAFE_IN_NAME.sub("-", (title or "").strip())
        stem = re.sub(r"\s+", " ", stem)[:_MAX_STEM].strip()
        if not stem.strip("."):
            stem = _UNTITLED
    return f"{stem}.{extension}"


def with_extension(path, extension):
    """`path`, with `.extension` added unless it already has a fitting one."""
    accepted = {f".{extension}"}
    if extension == "html":
        accepted.add(".htm")
    if os.path.splitext(path)[1].lower() in accepted:
        return path
    return f"{path}.{extension}"


def temporary_sibling(path):
    """A hidden name beside `path` to write into before renaming over it."""
    directory, name = os.path.split(path)
    return os.path.join(directory, f".{name}.{secrets.token_hex(4)}.part")


def write_text_atomically(path, text):
    """Write `text` to `path` through a sibling, so `path` is never partial.

    Created with the ordinary file mode, which the umask then narrows --
    an exported page is a file the reader means to share.
    """
    temporary = temporary_sibling(path)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


class _FirstHeading(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._depth = 0
        self._parts = []
        self.text = None

    def handle_starttag(self, tag, attrs):
        if self.text is None and tag == "h1":
            self._depth += 1
        elif self._depth:
            self._depth += tag == "h1"

    def handle_endtag(self, tag):
        if self._depth and tag == "h1":
            self._depth -= 1
            if not self._depth and self.text is None:
                self.text = " ".join("".join(self._parts).split())

    def handle_data(self, data):
        if self._depth and self.text is None:
            self._parts.append(data)


def document_title(body_html, document_path):
    """The document's first `<h1>`, else its file name, else "Untitled"."""
    finder = _FirstHeading()
    finder.feed(body_html or "")
    finder.close()
    if finder.text:
        return finder.text
    if document_path:
        root, ext = os.path.splitext(os.path.basename(document_path))
        return root if ext.lower() in MARKDOWN_EXTENSIONS else root + ext
    return _UNTITLED


def image_subtype(data):
    """The raster type `data` really is, from its bytes, or None.

    Only types the sanitizer accepts as a `data:` image -- SVG is a
    scriptable document and is never one of them, whatever the file is
    called.
    """
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:2] == b"BM":
        return "bmp"
    return None


def embed_image(path):
    """`path` as a `data:` URI to carry inside the file, or None.

    None for anything that is not a raster image this module recognises,
    anything over `MAX_EMBEDDED_IMAGE_BYTES`, anything whose header claims
    more pixels than the preview itself will decode, and anything that cannot
    be read. Never raises.
    """
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_EMBEDDED_IMAGE_BYTES + 1)
    except (OSError, ValueError):
        return None
    if len(data) > MAX_EMBEDDED_IMAGE_BYTES:
        return None
    subtype = image_subtype(data)
    if subtype is None:
        return None
    verdict = imagelimits.pixel_verdict(data)
    if verdict.known and not verdict.ok:
        return None
    return f"data:image/{subtype};base64," + base64.b64encode(data).decode("ascii")


_DARK_BLOCK = re.compile(r"(?m)^body\.dark\s*\{(?P<body>[^{}]*)\}")


def dark_declarations(theme_css):
    """The declarations inside a theme's `body.dark { ... }` block.

    Every built-in theme keeps its whole dark palette there as custom
    properties (`test_export` checks each one), which is what lets an
    exported file switch palettes from a media query instead of a class.
    """
    match = _DARK_BLOCK.search(theme_css or "")
    return match.group("body").strip() if match else ""


# The opening of a code block exactly as `sanitizer` serializes one: it
# rebuilds every tag itself, so this matches its output, not arbitrary HTML,
# and the text inside a block is escaped, so `</code>` cannot occur in it.
_CODE_BLOCK = re.compile(
    r'(<pre(?: [^>]*)?><code)(?: class="(?P<cls>[^"]*)")?(>)(?P<inner>.*?)(</code></pre>)',
    re.DOTALL,
)


# What highlight.js produces, after the sanitizer: text and spans, nothing
# else. The allowlist would pass an <img> or a link through; highlighted code
# never contains one, so a fragment that does is not highlighting.
_HIGHLIGHT_SHAPE = re.compile(r'(?:[^<]|<span(?: class="[A-Za-z0-9_ -]*")?>|</span>)*')


_TAG = re.compile(r"<[^>]*>")


def _clean_fragment(fragment, original_inner):
    """`fragment`, sanitized, if it is the same code with colours, else None.

    Same code means the same text once the spans are taken away: what the
    page sends back may add colour and nothing else, which also catches a
    block spliced into the wrong place.
    """
    cleaned = sanitizer.sanitize(fragment)
    if not _HIGHLIGHT_SHAPE.fullmatch(cleaned):
        return None
    if html.unescape(_TAG.sub("", cleaned)) != html.unescape(original_inner):
        return None
    return cleaned


def splice_highlighted_code(body_html, fragments):
    """`body_html` with each code block's text replaced by its highlighting.

    `fragments` is what the page's `highlightedCode()` returned: one entry
    per block, in document order, a markup string or None for a block left
    plain. Each string is sanitized on its own, must then be nothing but
    text and spans, and must read as exactly the text it replaces, or that
    block stays plain -- so the page contributes nothing to the file but the
    colours of its code. Anything
    that does not line up -- a different count, an entry of the wrong type --
    returns `body_html` unchanged: an export without syntax colours is still
    a correct export.
    """
    if not isinstance(fragments, list):
        return body_html
    blocks = list(_CODE_BLOCK.finditer(body_html))
    if len(blocks) != len(fragments):
        return body_html
    if any(f is not None and not isinstance(f, str) for f in fragments):
        return body_html
    out = []
    position = 0
    for match, fragment in zip(blocks, fragments):
        cleaned = (
            None
            if fragment is None
            else _clean_fragment(fragment, match.group("inner"))
        )
        if cleaned is None:
            continue
        classes = (match.group("cls") or "").split()
        if "hljs" not in classes:
            classes.append("hljs")
        out.append(body_html[position : match.start()])
        out.append(match.group(1))
        out.append(f' class="{html.escape(" ".join(classes), quote=True)}"')
        out.append(">")
        out.append(cleaned)
        out.append("</code></pre>")
        position = match.end()
    out.append(body_html[position:])
    return "".join(out)


# preview.css's own `pre code.hljs` reset, repeated after a dark highlight
# sheet for the same reason preview.css places it after the light one: the
# two rules tie on specificity and the later one wins.
_HLJS_RESET = "pre code.hljs { padding: 0; background: none; overflow-x: visible; }"

# A file has no preview.js to give a wide table its own scroller, so on a
# narrow screen the article scrolls sideways instead of the page.
_SCREEN_CSS = "@media screen { .xedown-export .xedown-document { overflow-x: auto; } }"


def export_stylesheets(style=None):
    """`(light_css, dark_css, theme_identifier)` for an exported file.

    The light sheet is everything the preview uses -- syntax, base, theme,
    metrics, print, and the user's own stylesheet. The dark sheet is only
    what changes: the theme's dark palette, applied to `body`, and, for a
    theme whose syntax colours come from a separate dark highlight sheet,
    that sheet followed by the reset it must not override.
    """
    style = style if style is not None else stylesheets.PreviewStyle()
    light, identifier = stylesheets.assemble(style, dark=False)
    theme = themes.resolve(identifier)
    palette = dark_declarations(vendoring.read_resource(theme.stylesheet))
    dark = [f"body {{\n  {palette}\n}}"] if palette else []
    if theme.syntax_dark != theme.syntax_light:
        dark += [vendoring.read_resource(theme.syntax_dark), _HLJS_RESET]
    return light + "\n" + _SCREEN_CSS, "\n".join(dark), identifier


def _mermaid_source_from_inner(inner):
    text = _TAG.sub("", inner)
    text = html.unescape(text)
    text = text.removesuffix("\n")
    return text


_MERMAID_BLOCK = re.compile(
    r'(<pre[^>]*>\s*<code(?P<attrs>[^>]*)class="(?P<class>[^"]*\blanguage-mermaid\b[^"]*)"[^>]*>)'
    r"(?P<inner>.*?)"
    r"(</code>\s*</pre>)",
    re.DOTALL,
)


def _sanitize_mermaid_svg(svg):
    """Accept a rendered Mermaid SVG for static export, or None.

    This is a trusted-capture path (SVG produced by our bundled Mermaid in our
    offscreen WebView), not arbitrary user-supplied SVG from Markdown. We still
    reject obvious active/external content so the exported file stays no-script
    and self-contained.
    """
    if not isinstance(svg, str) or not svg.strip():
        return None
    s = svg.strip()
    lower = s.lower()
    if not lower.startswith("<svg") or not lower.endswith("</svg>"):
        return None
    # No active content / external refs.
    forbidden = (
        "<script",
        "javascript:",
        "<foreignobject",
        "<iframe",
        "<object",
        "<embed",
        " onload=",
        " onerror=",
        " onclick=",
        " onmouseover=",
        " onfocus=",
    )
    for needle in forbidden:
        if needle in lower:
            return None
    # Disallow external hrefs/srcs; allow internal refs (#...).
    # (Simple string checks; Mermaid output is generated, not adversarial user markup.)
    for attr in ("href=", "xlink:href=", "src="):
        idx = 0
        while True:
            i = lower.find(attr, idx)
            if i < 0:
                break
            j = i + len(attr)
            while j < len(lower) and lower[j] in " \t\r\n":
                j += 1
            if j < len(lower) and lower[j] in ('"', "'"):
                q = lower[j]
                j += 1
                val = lower[j : lower.find(q, j)]
                if val and not val.startswith("#"):
                    return None
            idx = i + len(attr)
    return s


def splice_rendered_mermaid(body_html, mermaid_blocks):
    """Replace mermaid code blocks with rendered SVG when available.

    `mermaid_blocks` is a list of dicts from preview.js: {source, svg, error}.
    On mismatch or invalid capture, leaves the original mermaid code block.
    """
    if not isinstance(mermaid_blocks, list):
        return body_html
    matches = list(_MERMAID_BLOCK.finditer(body_html))
    if len(matches) != len(mermaid_blocks):
        return body_html
    out = []
    pos = 0
    for match, item in zip(matches, mermaid_blocks):
        if not isinstance(item, dict):
            continue
        source = item.get("source")
        if not isinstance(source, str):
            continue
        original_source = _mermaid_source_from_inner(match.group("inner"))
        if source != original_source:
            continue
        svg = _sanitize_mermaid_svg(item.get("svg"))
        if not svg:
            continue
        out.append(body_html[pos : match.start()])
        out.append('<figure class="xedown-mermaid xedown-mermaid-export">')
        out.append('<div class="xedown-mermaid-render">')
        out.append(svg)
        out.append("</div>")
        out.append(
            '<details class="xedown-mermaid-source"><summary>Mermaid source</summary>'
        )
        out.append('<pre><code class="language-mermaid">')
        out.append(html.escape(source))
        out.append("</code></pre></details>")
        out.append("</figure>")
        pos = match.end()
    out.append(body_html[pos:])
    return "".join(out)


def build_html(
    text,
    *,
    base_dir,
    document_path,
    highlighted,
    mermaid_blocks=None,
    style=None,
    text_direction=direction.AUTO,
    ui_direction=direction.LTR,
    lang=None,
    remote_images=False,
    front_matter=None,
    image_display=None,
):
    """The complete exported file for `text`.

    `remote_images` is whether the reader allows this document's remote
    images in xedown; only then does a web image keep its address in the
    file (see `renderer.render_fragment`). `image_display` is the reader's
    Image fallback setting, as for the preview and print.

    `highlighted` is what the export page's `highlightedCode()` returned.
    `mermaid_blocks` is what the export page's `renderedMermaidBlocks()` returned.
    Raises on a failure the caller must report -- unlike the preview, an
    export that cannot be built must not quietly write an error page to the
    reader's disk.
    """
    # Here rather than at the top: renderer imports this module for
    # `embed_image`.
    from . import renderer

    body = renderer.render_fragment(
        text,
        base_dir=base_dir,
        image_display=image_display,
        fetch_remote=remote_images,
        for_export=True,
        front_matter=front_matter,
    )
    body = splice_highlighted_code(body, highlighted)
    body = splice_rendered_mermaid(body, mermaid_blocks)
    light, dark, identifier = export_stylesheets(style)
    return compose_html(
        body,
        title=document_title(body, document_path),
        light_css=light,
        dark_css=dark,
        theme=identifier,
        lang=lang,
        ui_direction=direction.coerce_ui(ui_direction),
        doc_direction=direction.resolve(text_direction, text),
    )


def _style_text(css):
    # Nothing inside a <style> element may end it early.
    return (css or "").replace("</", "<\\/")


_PAGE = """<!DOCTYPE html>
<html{lang} dir="{ui_direction}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<meta name="generator" content="xedown">
<title>{title}</title>
<style>
{light_css}
</style>
<style media="screen and (prefers-color-scheme: dark)">
{dark_css}
</style>
</head>
<body class="light xedown-theme-{theme} xedown-export">
<article class="xedown-document" id="xedown-content" dir="{doc_direction}">
{body}
</article>
</body>
</html>
"""


def compose_html(
    body, *, title, light_css, dark_css, theme, lang, ui_direction, doc_direction
):
    """The complete exported file around an already-sanitized `body`."""
    lang_attribute = ""
    if isinstance(lang, str) and lang.strip():
        lang_attribute = f' lang="{html.escape(lang.strip(), quote=True)}"'
    return _PAGE.format(
        lang=lang_attribute,
        ui_direction=html.escape(ui_direction, quote=True),
        csp=html.escape(EXPORT_CSP, quote=True),
        title=html.escape(title or _UNTITLED, quote=False),
        light_css=_style_text(light_css),
        dark_css=_style_text(dark_css),
        theme=html.escape(theme, quote=True),
        doc_direction=html.escape(doc_direction, quote=True),
        body=body,
    )
