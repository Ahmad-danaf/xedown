"""The document's outline: its section headings and where each one starts.

Pure logic, no GTK. The headings are read from the rendered fragment rather
than from the Markdown, so their text is exactly what the preview shows and
their anchors are the ids the preview scrolls to. Only top-level headings
count -- the ones `mdext` stamps with `data-source-line` -- because a heading
inside a quotation or a list item is part of that block, not a section of
the document.
"""

import html.parser
import re
import unicodedata
from typing import NamedTuple

from . import sourcesync
from .mdext import SOURCE_LINE_ATTRIBUTE

_HEADING_TAGS = {f"h{n}": n for n in range(1, 7)}
_LINE = re.compile(r"[0-9]{1,9}")


class Heading(NamedTuple):
    level: int
    text: str
    line: int
    anchor: str


class _Collector(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.headings = []
        self._open = None  # (level, line, anchor, parts, tag)

    def handle_starttag(self, tag, attrs):
        if self._open is not None or tag not in _HEADING_TAGS:
            return
        attributes = dict(attrs)
        line = attributes.get(SOURCE_LINE_ATTRIBUTE)
        if line is None or not _LINE.fullmatch(line):
            return
        self._open = (
            _HEADING_TAGS[tag],
            int(line),
            attributes.get("id") or "",
            [],
            tag,
        )

    def handle_endtag(self, tag):
        if self._open is None or tag != self._open[4]:
            return
        level, line, anchor, parts, _ = self._open
        self._open = None
        text = " ".join("".join(parts).split())
        if text:
            self.headings.append(Heading(level, text, line, anchor))

    def handle_data(self, data):
        if self._open is not None:
            self._open[3].append(data)


def from_html(body_html):
    """Every section heading in a rendered fragment, in document order."""
    collector = _Collector()
    collector.feed(body_html or "")
    collector.close()
    return collector.headings


def depths(headings):
    """How far to indent each heading: its rank among the levels in use.

    A document that goes from `#` straight to `###` indents the `###` one
    step, not two -- the outline shows structure, not the author's choice
    of heading sizes.
    """
    ranks = {
        level: rank for rank, level in enumerate(sorted({h.level for h in headings}))
    }
    return [ranks[h.level] for h in headings]


def current_index(headings, place):
    """The heading whose section `place` is in, or None.

    `place` is a fractional buffer line or `sourcesync.END`, as the
    controller tracks the reader's position; before the first heading there
    is no current section.
    """
    if not headings or place is None:
        return None
    if place == sourcesync.END:
        return len(headings) - 1
    current = None
    for index, heading in enumerate(headings):
        if heading.line > place:
            break
        current = index
    return current


def _fold(text):
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(stripped.split())


def matches(heading, query):
    """Whether `heading` belongs in the list filtered by `query`.

    A substring match that ignores case, accents and runs of spaces: a
    reader typing "resume" is looking for "Résumé".
    """
    wanted = _fold(query or "")
    return not wanted or wanted in _fold(heading.text)
