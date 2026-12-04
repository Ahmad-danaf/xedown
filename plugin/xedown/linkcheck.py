"""The broken-link report: what in a document points at nothing.

Pure logic, no GTK. Three kinds, all decided on this machine alone:

- a link to a local file or folder that does not exist;
- an image whose local file does not exist;
- an `#anchor` that matches no `id` or `name` in the document.

Nothing is fetched: a web address is never judged, because the only way to
know is to ask the network, and the preview does not reach it.

Read from the parser's output *before* it is sanitized, which is what lets
a report name each target exactly as the author wrote it (the sanitized
page only has the absolute `file://` URI it was resolved to), and see an
image the reader has chosen to hide rather than show as a placeholder. It is
read, never rendered: nothing here reaches the page. Each finding carries
the zero-based buffer line of the block it is in -- the `data-source-line`
mdext stamps on every top-level block -- or `sourcesync.END` for a footnote,
which the parser moves to the end of the document.
"""

import html.parser
import os
import re
import urllib.parse
from typing import NamedTuple

from . import links, sourcesync
from .mdext import SOURCE_LINE_ATTRIBUTE

LINK = "link"
IMAGE = "image"
ANCHOR = "anchor"

_LINE = re.compile(r"[0-9]{1,9}")


class BrokenLink(NamedTuple):
    kind: str
    target: str  # as written
    label: str  # the link's text or the image's alt text
    line: object  # an int, or sourcesync.END


def summary(count):
    """The mode bar's words for `count` findings; empty for none."""
    if not count:
        return ""
    return "1 broken link" if count == 1 else f"{count} broken links"


def describe(broken):
    """One line naming a finding: its text, then where it points."""
    if broken.label:
        return f"{broken.label} → {broken.target}"
    return broken.target


def _local_target(reference):
    """The path part of a local reference, or None for anything else.

    A web address, `mailto:`, `data:` and every other scheme are not local
    and are never judged.
    """
    try:
        scheme = urllib.parse.urlparse(reference).scheme.lower()
    except ValueError:
        return None
    if scheme not in ("", "file"):
        return None
    path = reference.partition("#")[0]
    return path or None


class _Reader(html.parser.HTMLParser):
    def __init__(self, base_dir, exists):
        super().__init__(convert_charrefs=True)
        self._base_dir = base_dir
        self._exists = exists
        self._known = {}
        self.line = 0
        self.ids = set()
        self.found = []  # (kind, target, label, line), anchors not yet judged
        self._link = None  # [href, parts, line] while inside an <a>

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        line = attributes.get(SOURCE_LINE_ATTRIBUTE)
        if line is not None and _LINE.fullmatch(line):
            self.line = int(line)
        if tag == "div" and "footnote" in (attributes.get("class") or "").split():
            self.line = sourcesync.END
        for name in ("id", "name") if tag == "a" else ("id",):
            value = attributes.get(name)
            if value:
                self.ids.add(value)
        if tag == "a" and self._link is None:
            href = attributes.get("href")
            if href is not None:
                self._link = [href.strip(), [], self.line]
        elif tag == "img":
            src = (attributes.get("src") or "").strip()
            if src and self._missing(src):
                self.found.append((IMAGE, src, attributes.get("alt") or "", self.line))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag != "a" or self._link is None:
            return
        href, parts, line = self._link
        self._link = None
        label = " ".join("".join(parts).split())
        if href.startswith("#"):
            self.found.append((ANCHOR, href, label, line))
        elif self._missing(href):
            self.found.append((LINK, href, label, line))

    def handle_data(self, data):
        if self._link is not None:
            self._link[1].append(data)

    def _missing(self, reference):
        path_reference = _local_target(reference)
        if path_reference is None:
            return False
        path = links.resolve_to_path(path_reference, self._base_dir)
        if path is None:
            # A relative target in an unsaved document: there is no folder
            # to look in, so it is not judged.
            return False
        if path not in self._known:
            self._known[path] = self._exists(path)
        return not self._known[path]


def _anchor_exists(target, ids):
    fragment = target[1:]
    if not fragment or fragment.lower() == "top":
        # `#` and `#top` are the top of the page by definition.
        return True
    return fragment in ids or urllib.parse.unquote(fragment) in ids


def find_broken(raw_html, base_dir):
    """Every broken link, image and anchor in `raw_html`, in document order.

    `raw_html` is the parser's output; `base_dir` is the document's folder,
    or None for an unsaved document, whose relative targets are not judged.
    """
    reader = _Reader(base_dir, lambda path: os.path.exists(path))
    reader.feed(raw_html or "")
    reader.close()
    return [
        BrokenLink(kind, target, label, line)
        for kind, target, label, line in reader.found
        if kind != ANCHOR or not _anchor_exists(target, reader.ids)
    ]
