"""Structural HTML sanitizer.

Parses HTML and rebuilds it from an explicit allowlist. Sanitizing with regular
expressions or string replacement is not sound and is forbidden here.
"""

import html as html_module
import re
from html.parser import HTMLParser

from . import remoteimages

# Every element here is inert: none can execute, and none can reference
# anything off-document. That is the rule additions are measured against,
# not "GitHub allows it" -- the ten added for the compatibility pass
# (details, summary, kbd, dl/dt/dd, abbr, caption, colgroup/col) were
# chosen because they carry no URI and no scripting surface, which is why
# widening to them left ALLOWED_URI_SCHEMES untouched.
ALLOWED_ELEMENTS = frozenset(
    {
        "a",
        "abbr",
        "bdi",
        "blockquote",
        "br",
        "caption",
        "code",
        "col",
        "colgroup",
        "dd",
        "del",
        "details",
        "div",
        "dl",
        "dt",
        "em",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "hr",
        "img",
        "input",
        "kbd",
        "li",
        "ol",
        "p",
        "pre",
        "s",
        "span",
        "strong",
        "summary",
        "sup",
        "sub",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "ul",
    }
)

# Elements whose *content* must be discarded along with the tag.
_DROP_CONTENT_ELEMENTS = frozenset({"script", "style", "svg", "math", "template"})

_VOID_ELEMENTS = frozenset({"br", "col", "hr", "img", "input"})

# `dir` is here rather than per-element because it is meaningful on any of
# them: it is how a document says "this run reads the other way" for a case
# the renderer cannot infer, such as a bare path inside Arabic prose. It is
# inert presentational HTML — no scheme, no script surface — and its value is
# filtered to an allowlist below.
#
# `data-source-line` is the buffer line a block starts on, which the page
# reads to keep the reader's place across a mode switch (see
# `mdext.SOURCE_LINE_ATTRIBUTE`). It names a number and nothing else -- no
# URI, no scripting surface -- and is filtered to digits below. A document can
# write one itself in raw HTML; the worst that does is misplace its own
# reader, and the host clamps whatever line comes back to the buffer.
_GLOBAL_ATTRIBUTES = frozenset({"dir", "id", "title", "data-source-line"})

_ALLOWED_DIR_VALUES = frozenset({"ltr", "rtl", "auto"})

_ALLOWED_ALIGN_VALUES = frozenset({"left", "center", "right", "justify"})

# `start` is an unbounded integer, so it cannot be checked against a value
# allowlist the way `align` and `dir` are. Python-Markdown never parses it to
# `int`, so an arbitrarily long digit run lands here unexamined. The ten-digit
# cap is not a security boundary -- an oversized number can neither execute
# nor fetch -- it just keeps an absurd literal off the page.
#
# `[0-9]` rather than `\d`: Python's `\d` is Unicode-aware and matches
# Arabic-Indic (٧) and fullwidth (１) digits too, and this project's own
# corpus includes Arabic and Hebrew READMEs. An explicit range says so at the
# point of use, where a module-level `re.ASCII` flag could be lost by a later
# edit.
_START_RE = re.compile(r"-?[0-9]+")
_MAX_START_DIGITS = 10

# A line number: digits only, no sign and no surrounding space, since nothing
# but `mdext` should ever have produced one. Nine digits is far past any
# buffer xed can open; the cap only keeps an absurd literal off the page.
_SOURCE_LINE_RE = re.compile(r"[0-9]{1,9}")

ALLOWED_ATTRIBUTES = {
    "a": frozenset({"href", "name"}),
    "img": frozenset({"src", "alt", "width", "height", "align"}),
    "code": frozenset({"class"}),
    "span": frozenset({"class"}),
    "div": frozenset({"class", "align"}),
    "li": frozenset({"class"}),
    "ul": frozenset({"class"}),
    "ol": frozenset({"start"}),
    "input": frozenset({"type", "checked", "disabled"}),
    "td": frozenset({"align", "colspan", "rowspan"}),
    "th": frozenset({"align", "colspan", "rowspan"}),
    "sup": frozenset({"class"}),
    "details": frozenset({"open"}),
    "p": frozenset({"align", "class"}),
    "h1": frozenset({"align"}),
    "h2": frozenset({"align"}),
    "h3": frozenset({"align"}),
    "h4": frozenset({"align"}),
    "h5": frozenset({"align"}),
    "h6": frozenset({"align"}),
    "table": frozenset({"align"}),
}

ALLOWED_URI_SCHEMES = frozenset({"http", "https", "mailto", "file"})

# Only these class values survive; anything else is dropped so content cannot
# reach into the plugin's own styling.
_ALLOWED_CLASS_PREFIXES = ("language-", "hljs", "task-list", "footnote", "headerlink")

# Whole class names admitted by exact match, never by prefix: GitHub's alert
# markup (see `mdext.ALERT_KINDS`), so `markdown-alert-anything` stays out,
# and the front-matter wrapper.
# Written out rather than built from mdext's table, so a new kind there is a
# deliberate change here too. Inert: each only selects one of the
# stylesheet's own colours.
_ALLOWED_CLASSES = frozenset(
    {
        "markdown-alert",
        "markdown-alert-title",
        "markdown-alert-note",
        "markdown-alert-tip",
        "markdown-alert-important",
        "markdown-alert-warning",
        "markdown-alert-caution",
        # The wrapper mdext puts around a document's front matter.
        "front-matter",
    }
)

# Raster types only. "svg+xml" is excluded because SVG is itself a
# scriptable document format, so allowing it here would undermine the
# <svg>-content-drop above through a `src="data:..."` side door. An explicit
# allowlist, not a denylist of "text/html" alone.
_SAFE_DATA_IMAGE_SUBTYPES = frozenset(
    {"png", "jpeg", "jpg", "gif", "webp", "avif", "bmp"}
)


def _strip_control_characters(value):
    # Control characters and whitespace are used to smuggle schemes such as
    # "java\tscript:". Removing them before scheme inspection is normalization,
    # not sanitization — the allowlist below is what actually decides.
    return "".join(ch for ch in value if ord(ch) > 0x20 and ord(ch) != 0x7F)


def _is_safe_uri(value, allow_data_image=False):
    unescaped = html_module.unescape(value or "")
    candidate = _strip_control_characters(unescaped)
    if not candidate:
        return False
    if candidate.startswith("#"):
        return True
    head, separator, _ = candidate.partition(":")
    if not separator:
        return True  # relative path
    scheme = head.lower()
    if scheme in ALLOWED_URI_SCHEMES:
        return True
    if allow_data_image and scheme == "data":
        return _is_safe_data_image_uri(candidate)
    return False


def _is_safe_data_image_uri(candidate):
    lowered = candidate.lower()
    prefix = "data:image/"
    if not lowered.startswith(prefix):
        return False
    media_subtype = lowered[len(prefix) :].split(";", 1)[0].split(",", 1)[0]
    return media_subtype in _SAFE_DATA_IMAGE_SUBTYPES


def _filter_class(value):
    kept = [
        cls
        for cls in (value or "").split()
        if cls in _ALLOWED_CLASSES
        or any(cls.startswith(prefix) for prefix in _ALLOWED_CLASS_PREFIXES)
    ]
    return " ".join(kept)


def _filter_dir(value):
    """`dir`, or the empty string when it is not one of the three real values.

    An allowlist of values, not a denylist, and the same shape as
    `_filter_class`: an unrecognised value produces no attribute at all
    rather than one the browser will quietly ignore. Forgiving about case and
    surrounding space, like `settings.ChoiceSetting` is, since both read
    something a person typed.
    """
    normalized = (value or "").strip().lower()
    return normalized if normalized in _ALLOWED_DIR_VALUES else ""


def _filter_align(value):
    """`align`, or the empty string when it is not one of the four values.

    An allowlist of values, the same shape as `_filter_dir`. `align`
    cannot execute or fetch anything, so this is not a scripting defence
    -- it is the same rule `class` and `dir` already follow: document
    content does not reach the page unexamined, even when it is inert.
    """
    normalised = (value or "").strip().lower()
    return normalised if normalised in _ALLOWED_ALIGN_VALUES else ""


def _filter_start(value):
    """`start`, or the empty string when it is not a small integer.

    Unlike `align`, `start` has no enumerable set of good values -- it is
    a counting number, in principle unbounded. So this checks shape (an
    optional `-` then digits, nothing else -- no surrounding space, no
    leading `+`) and caps the digit run rather than matching against a
    fixed list. See `_MAX_START_DIGITS` for why the cap exists at all.
    """
    normalised = (value or "").strip()
    if _START_RE.fullmatch(normalised) is None:
        return ""
    digits = normalised.lstrip("-")
    return normalised if len(digits) <= _MAX_START_DIGITS else ""


def _filter_attribute_value(name, value):
    """The value to emit for `name`, or None to drop the attribute.

    One dispatch shared by `_render_attributes` and `_emit_img`, which
    previously each carried their own copy. Two copies of a security
    filter is one more than the number that can be reviewed at once, and
    the set of value-filtered attributes is still growing.

    URI attributes are NOT handled here: they need the resolver callback
    and the image pipeline, which are per-call-site concerns.
    """
    if name == "class":
        return _filter_class(value) or None
    if name == "dir":
        return _filter_dir(value) or None
    if name == "align":
        return _filter_align(value) or None
    if name == "start":
        return _filter_start(value) or None
    if name == "data-source-line":
        return value if _SOURCE_LINE_RE.fullmatch(value or "") else None
    return value


class ImagePlaceholder:
    """What to show in place of an image that cannot be displayed.

    `kind` selects one of this module's own class names; `text` is plain
    text and is escaped here. A callback supplies text, never markup, which
    is what keeps document content from ever producing an `xedown-` class —
    the same reason `_filter_class` refuses that prefix.
    """

    def __init__(self, kind, text):
        self.kind = kind
        self.text = text


_PLACEHOLDER_CLASSES = {"error": "xedown-image-error", "alt": "xedown-image-alt"}
_DEFAULT_PLACEHOLDER_CLASS = _PLACEHOLDER_CLASSES["error"]


class RemoteImage:
    """An image to be fetched through xedown's private scheme.

    Distinct from a plain `str` src so the sanitizer adds the marker class
    itself. That is what keeps "document content can never produce an
    `xedown-` class" true: `_filter_class` refuses the prefix from content,
    and only this module ever writes one.
    """

    def __init__(self, uri):
        self.uri = uri


REMOTE_IMAGE_CLASS = "xedown-remote"


class _Sanitizer(HTMLParser):
    def __init__(self, resolve_uri=None, on_image=None):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._suppress_depth = 0
        self._resolve_uri = resolve_uri
        self._on_image = on_image

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in _DROP_CONTENT_ELEMENTS:
            self._suppress_depth += 1
            return
        if self._suppress_depth or tag not in ALLOWED_ELEMENTS:
            return
        if tag == "img" and self._on_image is not None:
            self._emit_img(attrs)
            return
        rendered = self._render_attributes(tag, attrs)
        if tag in _VOID_ELEMENTS:
            self.parts.append(f"<{tag}{rendered} />")
        else:
            self.parts.append(f"<{tag}{rendered}>")

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if tag in _DROP_CONTENT_ELEMENTS or self._suppress_depth:
            return
        if tag not in ALLOWED_ELEMENTS:
            return
        if tag == "img" and self._on_image is not None:
            self._emit_img(attrs)
            return
        self.parts.append(f"<{tag}{self._render_attributes(tag, attrs)} />")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in _DROP_CONTENT_ELEMENTS:
            if self._suppress_depth:
                self._suppress_depth -= 1
            return
        if self._suppress_depth or tag not in ALLOWED_ELEMENTS:
            return
        if tag in _VOID_ELEMENTS:
            return
        self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        if self._suppress_depth:
            return
        self.parts.append(html_module.escape(data, quote=False))

    def handle_comment(self, data):
        return  # comments are never emitted

    def _render_attributes(self, tag, attrs):
        allowed = ALLOWED_ATTRIBUTES.get(tag, frozenset()) | _GLOBAL_ATTRIBUTES
        rendered = []
        seen = set()
        for raw_name, raw_value in attrs:
            name = (raw_name or "").lower()
            if name in seen or name not in allowed:
                continue
            seen.add(name)
            value = raw_value if raw_value is not None else ""
            if name in ("href", "src"):
                if not _is_safe_uri(value, allow_data_image=(name == "src")):
                    continue
                value = _strip_control_characters(html_module.unescape(value))
                if self._resolve_uri is not None:
                    resolved = self._resolve_uri(name, value)
                    if resolved is None:
                        continue
                    value = resolved
            else:
                filtered = _filter_attribute_value(name, value)
                if filtered is None:
                    continue
                value = filtered
            rendered.append(f'{name}="{html_module.escape(value, quote=True)}"')
        if tag == "input":
            # Task-list checkboxes are display only; never interactive.
            rendered = [a for a in rendered if not a.startswith("disabled")]
            rendered.append("disabled")
        return (" " + " ".join(rendered)) if rendered else ""

    def _emit_img(self, attrs):
        """Render `<img>` through the `on_image` callback.

        Only called when `on_image` is set. The callback is handed the
        already-scheme-checked reference exactly once and decides
        everything: a usable src, a placeholder, or nothing at all. Deciding
        once is the point — the caller stats the file to tell a missing one
        from an unreadable one, and doing that twice per image would double
        the cost of every render.
        """
        allowed = ALLOWED_ATTRIBUTES.get("img", frozenset()) | _GLOBAL_ATTRIBUTES
        rendered = []
        seen = set()
        reference = None
        alt = ""
        for raw_name, raw_value in attrs:
            name = (raw_name or "").lower()
            if name in seen or name not in allowed:
                continue
            seen.add(name)
            value = raw_value if raw_value is not None else ""
            if name == "src":
                if not _is_safe_uri(value, allow_data_image=True):
                    continue
                reference = _strip_control_characters(html_module.unescape(value))
                continue
            filtered = _filter_attribute_value(name, value)
            if filtered is None:
                continue
            value = filtered
            if name == "alt":
                alt = value
            rendered.append(f'{name}="{html_module.escape(value, quote=True)}"')

        if reference is None:
            # No src survived the scheme allowlist, so there is nothing to
            # show and nothing useful to say about it.
            return

        outcome = self._on_image(reference, alt)
        if outcome is None:
            return
        if isinstance(outcome, ImagePlaceholder):
            css_class = _PLACEHOLDER_CLASSES.get(
                outcome.kind, _DEFAULT_PLACEHOLDER_CLASS
            )
            escaped = html_module.escape(outcome.text or "", quote=False)
            self.parts.append(f'<span class="{css_class}">{escaped}</span>')
            return
        if isinstance(outcome, RemoteImage):
            candidate = str(outcome.uri)
            # Allowed here and only here -- never through
            # ALLOWED_URI_SCHEMES, which is what document content is
            # measured against.
            if not candidate.startswith(remoteimages.SCHEME + ":"):
                return
            rendered.insert(0, f'class="{REMOTE_IMAGE_CLASS}"')
            rendered.insert(0, f'src="{html_module.escape(candidate, quote=True)}"')
            self.parts.append(f"<img {' '.join(rendered)} />")
            return
        # The callback is trusted code, but re-checking its output costs
        # nothing and this module's whole job is an explicit scheme
        # allowlist. Fail closed: an unsafe value emits nothing rather than
        # a broken-but-safe img.
        candidate = str(outcome)
        if not _is_safe_uri(candidate, allow_data_image=True):
            return
        rendered.insert(0, f'src="{html_module.escape(candidate, quote=True)}"')
        self.parts.append(f"<img {' '.join(rendered)} />")


def sanitize(html, resolve_uri=None, on_image=None):
    """Return `html` reduced to the allowlist.

    `resolve_uri` is an optional callable taking (attribute_name, value) and
    returning a replacement value, or None to drop the attribute. It runs
    only after a value has already passed the scheme allowlist, and it is
    not consulted for `<img>` when `on_image` is set.

    `on_image` is an optional callable taking (reference, alt) and returning
    one of four things: a string, used as the `src`; a `RemoteImage`, emitted
    as an `<img>` carrying xedown's own `xedown-remote` class; an
    `ImagePlaceholder`, emitted as `<span class="…">TEXT</span>`; or None,
    which emits nothing. When it is not set, `<img>` is emitted through
    `resolve_uri` exactly as before.
    """
    parser = _Sanitizer(resolve_uri=resolve_uri, on_image=on_image)
    parser.feed(html or "")
    parser.close()
    return "".join(parser.parts)
