"""Copy with formatting: the clipboard's HTML and plain text for a fragment.

Pure logic, no GTK. The page hands over the selection -- or, with nothing
selected, the whole document -- as HTML; it is untrusted on the way in, so
it goes through the sanitizer's allowlist first, exactly as a document
does. What comes out is meant for somewhere else: an email, Google Docs,
LibreOffice. So a second, narrower pass takes out everything that only means
something inside xedown:

- every class, id, name and line tag (the receiver has none of our styles);
- links that cannot work from there: in-page anchors and local files keep
  their text and lose the link, and a footnote's way back goes entirely;
- an image from this machine is carried inside as a `data:` URI, under the
  same caps as an exported page; any other image is replaced by its alt
  text, so nothing is fetched by whoever pastes it;
- a task-list checkbox becomes the character it shows.

The plain text, for receivers that take no HTML, is read from that result.
"""

import html
import html.parser
import re
import urllib.parse

from . import export, sanitizer

# What a receiver needs to read the bytes right; browsers on Linux put the
# same line in front of what they copy.
_PREFIX = '<meta charset="utf-8">'

# Plenty for any document xedown previews in full, and a ceiling on what
# embedded images can add.
MAX_CLIPBOARD_BYTES = 32 * 1024 * 1024

_KEPT_LINK_SCHEMES = frozenset({"http", "https", "mailto"})
_DROPPED_ATTRIBUTES = frozenset({"class", "id", "name"})
_VOID = frozenset({"br", "col", "hr", "img", "input", "wbr"})

_BLOCKS = frozenset(
    {
        "blockquote", "caption", "dd", "details", "div", "dl", "dt",
        "figcaption", "figure", "h1", "h2", "h3", "h4", "h5", "h6", "hr",
        "li", "ol", "p", "pre", "summary", "table", "tbody", "thead",
        "tfoot", "tr", "ul",
    }
)  # fmt: skip


def _image_source(reference, alt):
    """The sanitizer's `on_image`: embed a local file, keep an embedded
    image, put the alt text in place of anything else."""
    try:
        parsed = urllib.parse.urlparse(reference)
    except ValueError:
        parsed = None
    if parsed is not None and parsed.scheme == "file":
        embedded = export.embed_image(urllib.parse.unquote(parsed.path))
        if embedded is not None:
            return embedded
    elif reference.startswith("data:image/"):
        return reference
    return sanitizer.ImagePlaceholder("alt", alt) if alt else None


def _keeps_link(href):
    try:
        scheme = urllib.parse.urlparse(href).scheme.lower()
    except ValueError:
        return False
    return scheme in _KEPT_LINK_SCHEMES


class _Cleaner(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        # For each open <a>: whether its tags are written (a kept link) and
        # whether its whole content is dropped (a footnote's way back).
        self._links = []
        self._dropping = 0
        self._alert_title = 0
        # For each open <span>: whether its tags are written.
        self._spans = []

    def _attributes(self, tag, attrs):
        kept = []
        for name, value in attrs:
            if name in _DROPPED_ATTRIBUTES or name.startswith("data-"):
                continue
            if value is None:
                kept.append(name)
            else:
                kept.append(f'{name}="{html.escape(value, quote=True)}"')
        return (" " + " ".join(kept)) if kept else ""

    def handle_starttag(self, tag, attrs):
        if self._dropping:
            if tag == "a":
                self._dropping += 1
            return
        attributes = dict(attrs)
        if tag == "a":
            href = attributes.get("href") or ""
            if href.startswith("#fnref"):
                self._dropping = 1
                return
            keep = _keeps_link(href)
            self._links.append(keep)
            if keep:
                self.parts.append(f'<a href="{html.escape(href, quote=True)}">')
            return
        if tag == "input":
            if (attributes.get("type") or "").lower() == "checkbox":
                self.parts.append("☑\u00a0" if "checked" in attributes else "☐\u00a0")
            return
        if tag == "span":
            # A highlighter's or a placeholder's span says nothing once its
            # class is gone, so only one with something else on it is kept.
            attributes_left = self._attributes(tag, attrs)
            self._spans.append(bool(attributes_left))
            if attributes_left:
                self.parts.append(f"<span{attributes_left}>")
            return
        classes = (attributes.get("class") or "").split()
        self.parts.append(f"<{tag}{self._attributes(tag, attrs)}>")
        if tag == "p" and "markdown-alert-title" in classes:
            self.parts.append("<strong>")
            self._alert_title += 1

    def handle_startendtag(self, tag, attrs):
        if tag in _VOID:
            self.handle_starttag(tag, attrs)
            return
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self._dropping:
            if tag == "a":
                self._dropping -= 1
            return
        if tag == "a":
            if self._links and self._links.pop():
                self.parts.append("</a>")
            return
        if tag == "span":
            if self._spans and self._spans.pop():
                self.parts.append("</span>")
            return
        if tag in _VOID:
            return
        if tag == "p" and self._alert_title:
            self._alert_title -= 1
            self.parts.append("</strong>")
        self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        if not self._dropping:
            self.parts.append(html.escape(data, quote=False))


class _Texter(html.parser.HTMLParser):
    """Plain text from the cleaned HTML: blocks on their own lines, list
    items marked, table cells separated by tabs, code as written."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._lists = []
        self._pre = 0
        self._first_cell = True
        # Just wrote a list marker: the item's first block starts here.
        self._after_marker = False

    def _trailing_newlines(self):
        count = 0
        for part in reversed(self.parts):
            stripped = part.rstrip("\n")
            count += len(part) - len(stripped)
            if stripped:
                break
        return count

    def _newline(self, blank=False):
        if self._after_marker or not self.parts:
            return
        wanted = 2 if blank else 1
        have = self._trailing_newlines()
        if have < wanted:
            self.parts.append("\n" * (wanted - have))

    def _write(self, text):
        if text:
            self.parts.append(text)
            self._after_marker = False

    def handle_starttag(self, tag, attrs):
        if tag in ("ul", "ol"):
            self._newline(blank=not self._lists)
            self._lists.append([tag, 0])
        elif tag == "li":
            self._after_marker = False
            self._newline()
            indent = "  " * max(0, len(self._lists) - 1)
            if self._lists and self._lists[-1][0] == "ol":
                self._lists[-1][1] += 1
                self._write(f"{indent}{self._lists[-1][1]}. ")
            else:
                self._write(f"{indent}- ")
            self._after_marker = True
        elif tag == "br":
            self._write("\n")
        elif tag == "tr":
            self._newline()
            self._first_cell = True
        elif tag in ("td", "th"):
            if not self._first_cell:
                self._write("\t")
            self._first_cell = False
        elif tag == "pre":
            self._newline(blank=True)
            self._pre += 1
        elif tag == "img":
            self._write(dict(attrs).get("alt") or "")
        elif tag in _BLOCKS:
            self._newline(blank=tag not in ("div", "table", "tbody", "thead", "tfoot"))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in ("ul", "ol") and self._lists:
            self._lists.pop()
            self._newline(blank=not self._lists)
        elif tag == "pre":
            self._pre = max(0, self._pre - 1)
            self._newline(blank=True)
        elif tag in _BLOCKS and tag not in ("li", "tr", "tbody", "thead", "tfoot"):
            self._newline(blank=tag != "div")

    def handle_data(self, data):
        if self._pre:
            self._write(data)
            return
        text = re.sub(r"\s+", " ", data)
        if not self.parts or self.parts[-1].endswith(("\n", "\t", ". ", "- ")):
            text = text.lstrip()
        self._write(text)


def _plain_text(cleaned):
    texter = _Texter()
    texter.feed(cleaned)
    texter.close()
    text = re.sub(r" *\t *", "\t", "".join(texter.parts)).replace("\u00a0", " ")
    lines = [line.rstrip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n") + "\n"


def build(fragment):
    """`(html, text)` for the clipboard, or None when there is nothing in
    `fragment` worth copying or it is too large to."""
    if not isinstance(fragment, str) or not fragment.strip():
        return None
    if len(fragment.encode("utf-8", "replace")) > MAX_CLIPBOARD_BYTES:
        return None
    safe = sanitizer.sanitize(fragment, on_image=_image_source)
    cleaner = _Cleaner()
    cleaner.feed(safe)
    cleaner.close()
    cleaned = "".join(cleaner.parts).strip()
    text = _plain_text(cleaned)
    if not text.strip() and "<img" not in cleaned:
        return None
    body = _PREFIX + cleaned
    if len(body.encode("utf-8")) > MAX_CLIPBOARD_BYTES:
        return None
    return body, text
