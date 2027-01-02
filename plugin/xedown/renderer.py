"""Markdown source to a sanitized, self-contained HTML document."""

import html
import json
import re
import secrets
import urllib.parse

from . import (
    direction,
    errors,
    export,
    images,
    linkcheck,
    links,
    readingstats,
    remoteimages,
    settings,
    stylesheets,
    themes,
    vendoring,
)
from .links import resolve_to_uri
from .mdext import FRONT_MATTER_FOLDED, github_slug, make_extensions
from .sanitizer import ImagePlaceholder, RemoteImage, sanitize

# What a page is for. A preview is interactive; a print page is the same
# document with no interface, for a print job; an export page is never
# shown, only read back for its highlighted code when an HTML file is built.
# preview.js reads this from the page config and decorates to suit.
PURPOSE_PREVIEW = "preview"
PURPOSE_PRINT = "print"
PURPOSE_EXPORT = "export"
PURPOSES = (PURPOSE_PREVIEW, PURPOSE_PRINT, PURPOSE_EXPORT)

CONTENT_ELEMENT_ID = "xedown-content"

# How the loaded extensions are configured, keyed by the same fully-qualified
# names as `vendoring.MARKDOWN_EXTENSIONS`, and here because it is a rendering
# decision rather than a vendoring one.
#
# `tables` emits `style="text-align: ..."` by default, which the sanitizer
# drops -- correctly, and that must not change. `use_align_attribute` makes it
# emit `align="..."` instead, which `ALLOWED_ATTRIBUTES` already permits on
# `td`/`th`: no sanitizer change and no vendored-code edit needed.
_EXTENSION_CONFIGS = {
    "markdown.extensions.tables": {"use_align_attribute": True},
    # GitHub's heading ids, so an in-page link written for GitHub lands.
    "markdown.extensions.toc": {"slugify": github_slug},
}

_MERMAID_BLOCK_RE = re.compile(
    r'<pre\b[^>]*>\s*<code\b[^>]*class="[^"]*\blanguage-mermaid\b[^"]*"'
)

_CSP_META_RE = re.compile(
    r'<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]*)"'
)
_MERMAID_CSP_MARKER = "style-src-attr 'unsafe-inline'"


def has_mermaid_block(body_html):
    """Whether sanitized body HTML contains a fenced Mermaid code block."""
    return bool(_MERMAID_BLOCK_RE.search(body_html or ""))


def page_has_mermaid(page_html):
    """Whether a full rendered page carries the Mermaid runtime and CSP.

    Reads the page's CSP `<meta>` header rather than scanning body text:
    `render_document` emits `style-src-attr 'unsafe-inline'` if and only if
    it also bundled `mermaid.min.js`.
    """
    match = _CSP_META_RE.search(page_html or "")
    return bool(match and _MERMAID_CSP_MARKER in match.group(1))


def needs_mermaid_reload(fragment_html, loaded_has_mermaid):
    """Whether swapping `fragment_html` into the current page needs a reload."""
    return bool(not loaded_has_mermaid and has_mermaid_block(fragment_html))


_CSP_TEMPLATE = (
    "default-src 'none'; "
    "img-src {img_sources}; "
    "{style_policy}; "
    "script-src 'nonce-{nonce}'; "
    "base-uri 'none'; "
    "form-action 'none'; "
    "frame-src 'none'; "
    "object-src 'none'"
)


def _csp(nonce, fetch_remote, has_mermaid=False):
    """The policy for one page.

    `img-src` never contains `http:` or `https:`, whatever the settings say:
    the page is not the thing that fetches. The private scheme is listed only
    for a permitted render, which puts a second, independent layer under the
    render-time gating -- a blocked document could not load such a URL even
    if one reached its DOM.

    `style-src` stays strictly nonce-only on pages without Mermaid. Pages
    that include a fenced Mermaid block also allow `style-src-attr
    'unsafe-inline'` for the inline `style` attributes Mermaid emits on SVG
    nodes, while keeping `<style>` elements restricted to the page nonce
    (preview.js attaches that nonce via `installMermaidNonce`).
    """
    sources = "file: data:"
    if fetch_remote:
        sources += f" {remoteimages.SCHEME}:"
    style_policy = f"style-src 'nonce-{nonce}'"
    if has_mermaid:
        style_policy += "; style-src-attr 'unsafe-inline'"
    return _CSP_TEMPLATE.format(
        img_sources=sources, style_policy=style_policy, nonce=nonce
    )


# The stylesheet is assembled by `stylesheets.assemble_css`: the syntax sheet
# first, then preview.css, then the theme. preview.css carries an override
# of at least equal specificity to the highlight theme's — see the comment
# above `pre code.hljs` in preview.css for why that ordering, and not just
# the extra rule, is what makes the override actually win.
_DOCUMENT = """<!DOCTYPE html>
<html{lang} dir="{ui_direction}">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{csp}">
{title}<style nonce="{nonce}">
{stylesheet}
</style>
</head>
<body class="{appearance} xedown-theme-{theme}">
{notice}<article class="xedown-document" role="main" id="{content_id}" dir="{doc_direction}">
{body}
</article>
<script nonce="{nonce}">
window.xedownConfig = {config};
</script>
<script nonce="{nonce}">
{highlight_js}
</script>
<script nonce="{nonce}">
{mermaid_js}
</script>
<script nonce="{nonce}">
{preview_js}
</script>
</body>
</html>
"""


def _note_rendered(stats, rendered):
    """Say whether the HTML about to be returned is the document itself.

    A free function rather than a method on `RenderStats`, because `stats`
    is optional at every call site and this is the only place that knows it.
    """
    if stats is not None:
        stats.rendered = rendered


def _build_converter(front_matter=FRONT_MATTER_FOLDED):
    markdown_module = vendoring.import_markdown()
    return markdown_module.Markdown(
        extensions=list(vendoring.MARKDOWN_EXTENSIONS)
        + make_extensions(markdown_module, front_matter=front_matter),
        extension_configs=_EXTENSION_CONFIGS,
        output_format="html",
    )


def render_fragment(
    text,
    base_dir=None,
    image_display=images.DISPLAY_PLACEHOLDER,
    fetch_remote=False,
    stats=None,
    for_export=False,
    portable=False,
    front_matter=None,
    count_words=False,
):
    """Convert Markdown to sanitized body HTML with absolute URIs.

    `count_words` fills `stats.reading` for the mode bar's optional label;
    off unless that label is, since it is a second pass over the document.

    `front_matter` is the setting's value (folded, shown or hidden); None,
    or anything it does not recognise, is its default.

    `portable` is for a page that may be read somewhere else -- a printout,
    a PDF: an image that cannot be shown is named by the reference the
    author wrote, not by its full path on this machine. `for_export`
    implies it.

    `for_export` is for a file that leaves this machine, so nothing in it
    may name a path on this one. A local image is carried inside it as a
    `data:` URI, and one that cannot be carried says so in its alt text. A
    relative link stays exactly as the author wrote it -- beside the
    exported file it still points at the same neighbour -- while a link to
    an absolute local path loses its target and keeps its text. A web image
    keeps its own `https:` address only when `fetch_remote` says this tab
    may load remote images; otherwise it is the same "not loaded"
    placeholder the preview shows, because whoever opens the file would
    load it from its host. Nothing is fetched either way.

    URI resolution happens inside the sanitizer's single structural pass.
    `resolve_uri` makes a relative href absolute; images go through
    `on_image`, which classifies the reference once -- including a `stat`, so
    a missing file and an unreadable one are told apart.

    `stats` is an out-parameter, since the return value is HTML and this must
    never raise. Its `rendered` flag is set only on the way out, so a
    fragment that raised leaves no counts a caller could mistake for what is
    on screen -- and `render_document` puts it back to False if one of *its*
    later steps fails after this one succeeded.
    """
    shape, _ = settings.by_name(settings.FRONT_MATTER).coerce(front_matter)
    converter = _build_converter(shape)
    raw = converter.convert(text or "")
    display = images.coerce_display(image_display)
    if stats is not None and not (portable or for_export):
        # The preview's render only: a printout or an export has no mode
        # bar to report to.
        stats.broken_links = linkcheck.find_broken(raw, base_dir)
        if count_words:
            stats.reading = readingstats.measure(raw)

    def resolve(_attribute_name, value):
        if value.startswith("#"):
            return value
        if for_export:
            return _export_link(value)
        return resolve_to_uri(value, base_dir)

    def on_image(reference, alt):
        if for_export:
            return _export_image(reference, alt, base_dir, display, fetch_remote)
        decision = images.classify_image(reference, base_dir, fetch_remote=fetch_remote)
        if stats is not None:
            stats.record(decision)
        if decision.status == images.OK:
            return decision.uri
        if decision.status == images.FETCH:
            return RemoteImage(decision.uri)
        if portable:
            decision.path = None
        return images.placeholder_for(decision, alt, display)

    body = sanitize(raw, resolve_uri=resolve, on_image=on_image)
    _note_rendered(stats, True)
    return body


def _export_link(value):
    """A link's target in an exported file, or None to keep only its text."""
    try:
        scheme = urllib.parse.urlparse(value).scheme.lower()
    except ValueError:
        return None
    if scheme in links.REMOTE_SCHEMES:
        return value
    if not scheme and not value.startswith(("/", "\\", "~")):
        return value
    return None


def _export_image(reference, alt, base_dir, display, remote_allowed):
    decision = images.classify_image(reference, base_dir, fetch_remote=False)
    if decision.status == images.OK:
        if decision.path is None:
            return decision.uri  # already a data: URI in the document
        embedded = export.embed_image(decision.path)
        if embedded is not None:
            return embedded
        name = alt or decision.path.rsplit("/", 1)[-1]
        return ImagePlaceholder("alt", f"{name} (image not included)")
    if decision.status == images.REMOTE_BLOCKED and remote_allowed:
        return reference
    # See `portable`: the preview names a missing file by its full path,
    # which helps the reader at this desk and tells a recipient where this
    # one keeps it.
    decision.path = None
    return images.placeholder_for(decision, alt, display)


def render_document(
    text,
    base_dir=None,
    dark=False,
    nonce=None,
    style=None,
    image_display=images.DISPLAY_PLACEHOLDER,
    code_copy_buttons=True,
    text_direction=direction.AUTO,
    ui_direction=direction.LTR,
    lang=None,
    fetch_remote=False,
    stats=None,
    purpose=PURPOSE_PREVIEW,
    document_path=None,
    front_matter=None,
    count_words=False,
):
    """Build the complete preview page. Never raises — failures become a page.

    `purpose` is one of `PURPOSES`. Print and export pages carry no copy
    buttons. An export page is only read back for its highlighting, so its
    images stay ordinary references; `export.build_html` renders the file's
    own body, with its images carried inside it. A print page carries a
    `<title>` -- the first heading, else the name of `document_path` -- which
    is what a PDF records as its title and a print queue shows as the job.

    `style` is a `stylesheets.PreviewStyle`; `None` means every default. An
    unknown theme identifier, or a theme whose stylesheet cannot be read,
    falls back to the default -- only a broken *default* reaches the
    "Installation incomplete" page below. A user stylesheet that failed to
    load produces a notice bar instead of an unstyled preview, and error
    pages get neither that CSS nor the notice: a stylesheet that failed is
    the last thing that should style the message saying so.

    `image_display` and `code_copy_buttons` describe the *content* rather
    than the appearance, which is why they are not fields of `PreviewStyle`.
    Both are also emitted as `window.xedownConfig`, so a loaded page can be
    told about a change without a reload.

    `text_direction` is the *document's* and lands on the article; `auto`
    detects it from the text. `ui_direction` is the *desktop's* and lands on
    `<html>`, so xedown's own chrome follows GTK rather than the document's
    language.

    `lang` is the *reader's* language, since xedown cannot detect a
    document's and a wrong guess would make a screen reader mispronounce the
    whole page. Anything but a non-empty string produces no attribute at all,
    rather than an empty one a screen reader treats as unrecognised.

    `fetch_remote` decides both what `render_fragment` does with a remote
    reference and whether the CSP names the private scheme, so a blocked
    document cannot load one even if a stray URL reached its DOM. `stats` is
    an out-parameter: this returns a page and never raises, so it is the only
    way a caller learns how many images were blocked.
    """
    token = nonce or secrets.token_urlsafe(16)
    style = style if style is not None else stylesheets.PreviewStyle()
    display = images.coerce_display(image_display)
    # Coerced like `display`: this is called directly by the render script
    # and the tests, not only through the settings store, so a bad argument
    # must still produce a page rather than raise past the try below.
    copy_buttons, _ = settings.by_name(settings.CODE_COPY_BUTTONS).coerce(
        code_copy_buttons
    )
    if purpose not in PURPOSES:
        purpose = PURPOSE_PREVIEW
    if purpose != PURPOSE_PREVIEW:
        copy_buttons = False
    # Before the try, because both except branches need it. The document's
    # own direction is resolved inside, since it reads the text.
    ui = direction.coerce_ui(ui_direction)
    try:
        doc_direction = direction.resolve(text_direction, text)
        body = render_fragment(
            text,
            base_dir=base_dir,
            image_display=display,
            fetch_remote=fetch_remote,
            stats=stats,
            portable=purpose != PURPOSE_PREVIEW,
            front_matter=front_matter,
            count_words=count_words,
        )
        stylesheet, theme_identifier = stylesheets.assemble(style, dark=dark)
        preview_js = vendoring.read_resource("preview.js")
        highlight_js = vendoring.read_vendor_file("highlight.min.js")
        has_mermaid = has_mermaid_block(body)
        mermaid_js = vendoring.read_vendor_file("mermaid.min.js") if has_mermaid else ""
    except vendoring.VendorError as exc:
        # `render_fragment` may already have marked the stats rendered
        # before this failed, and the caller is getting an error page with no
        # images in it. Same in the branch below.
        _note_rendered(stats, False)
        return errors.error_page(
            "Installation incomplete",
            errors.missing_vendor_detail(exc),
            dark=dark,
            nonce=token,
            ui_direction=ui,
        )
    except Exception as exc:  # noqa: BLE001 - a blank pane is never acceptable
        _note_rendered(stats, False)
        return errors.error_page(
            "Cannot render this document",
            errors.render_failure_detail(exc),
            dark=dark,
            nonce=token,
            ui_direction=ui,
        )

    # Past both error-page routes: the body, the stylesheet and the vendored
    # resources are all in hand, so what this render did about the document's
    # images describes the page the caller is about to be given. Stated here
    # as well as in `render_fragment`, so this function's own promise does
    # not rest on a flag set inside a call it makes.
    _note_rendered(stats, True)

    notice = ""
    if style.user.problem is not None:
        notice = (
            errors.user_stylesheet_notice(
                style.user.problem,
                style.user.path,
                detail=style.user.detail,
                theme_label=themes.resolve(theme_identifier).label,
            )
            + "\n"
        )

    lang_attribute = ""
    # `isinstance` rather than a truth test: this runs outside the guarded
    # render above, and `render_document` promises never to raise. A bare
    # `if lang:` calls `__bool__` and `str(lang)` calls `__str__`, either of
    # which is arbitrary code on an object this function did not create.
    # Same reasoning as `settings.BoolSetting.coerce` and
    # `direction.coerce_ui`, which guard their template-bound values the
    # same way and for the same reason.
    if isinstance(lang, str) and lang.strip():
        lang_attribute = f' lang="{html.escape(lang.strip(), quote=True)}"'

    title = ""
    if purpose != PURPOSE_PREVIEW:
        name = export.document_title(body, document_path)
        title = f"<title>{html.escape(name, quote=False)}</title>\n"

    return _DOCUMENT.format(
        csp=_csp(token, fetch_remote, has_mermaid=has_mermaid),
        title=title,
        nonce=token,
        appearance="dark" if dark else "light",
        theme=theme_identifier,
        content_id=CONTENT_ELEMENT_ID,
        notice=notice,
        body=body,
        stylesheet=stylesheet,
        config=json.dumps(
            {
                "codeCopy": copy_buttons,
                "imageFallback": display,
                "purpose": purpose,
                "dark": bool(dark),
            }
        ),
        preview_js=preview_js,
        highlight_js=highlight_js,
        mermaid_js=mermaid_js,
        ui_direction=ui,
        doc_direction=doc_direction,
        lang=lang_attribute,
    )
