"""Word count and reading time, for the mode bar's optional label.

Pure logic, no GTK. Counted over what the document says, read from the
parser's output: code blocks, front matter and web addresses are not words
anyone reads through, so none of them count. A token is a word when it has
a letter or a digit in it, so a bullet, a dash or a footnote's ↩ is not.

Chinese and Japanese are written without spaces, which makes "words" the
wrong unit: each Han, Hiragana or Katakana character is counted on its own
and read at its own pace, and the label says "characters" when there are
more of those than words. Korean is spaced, so it counts as words.
"""

import html.parser
import math
import re
from typing import NamedTuple

# Typical adult silent-reading speeds: prose, and Chinese/Japanese text.
WORDS_PER_MINUTE = 230
CHARACTERS_PER_MINUTE = 500

# Han (with extension A and compatibility ideographs), Hiragana, Katakana.
_CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿]")
_URL = re.compile(r"^(?:[a-z][a-z0-9+.-]*://|www\.|mailto:)", re.IGNORECASE)
_HAS_WORD_CHARACTER = re.compile(r"[^\W_]")

# Never read, so never counted.
_SKIPPED = frozenset({"pre", "script", "style", "template"})
# A boundary between two of these is a boundary between words, even with no
# space in the markup: `<td>a</td><td>b</td>` is two words.
_BLOCKS = frozenset(
    {
        "address", "blockquote", "br", "caption", "dd", "details", "div",
        "dl", "dt", "figcaption", "figure", "h1", "h2", "h3", "h4", "h5",
        "h6", "hr", "li", "ol", "p", "summary", "table", "td", "th", "tr",
        "ul",
    }
)  # fmt: skip
_VOID = frozenset({"area", "br", "col", "hr", "img", "input", "wbr", "source"})


class Reading(NamedTuple):
    words: int
    characters: int  # Chinese and Japanese characters, counted one by one
    minutes: int


def _count(text):
    characters = len(_CJK.findall(text))
    words = 0
    for token in _CJK.sub(" ", text).split():
        if _HAS_WORD_CHARACTER.search(token) and not _URL.match(token):
            words += 1
    return words, characters


class _Reader(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._skip_tag = None
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if self._skip_tag is not None:
            if tag == self._skip_tag and tag not in _VOID:
                self._skip_depth += 1
            return
        classes = (dict(attrs).get("class") or "").split()
        if tag in _SKIPPED or (tag == "div" and "front-matter" in classes):
            self._skip_tag = tag
            self._skip_depth = 1
            return
        if tag in _BLOCKS:
            self.parts.append(" ")

    def handle_startendtag(self, tag, attrs):
        if self._skip_tag is None and tag in _BLOCKS:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if self._skip_tag is not None:
            if tag == self._skip_tag:
                self._skip_depth -= 1
                if self._skip_depth == 0:
                    self._skip_tag = None
            return
        if tag in _BLOCKS:
            self.parts.append(" ")

    def handle_data(self, data):
        if self._skip_tag is None:
            self.parts.append(data)


def measure(raw_html):
    """How long `raw_html`, the parser's output, takes to read."""
    reader = _Reader()
    reader.feed(raw_html or "")
    reader.close()
    words, characters = _count("".join(reader.parts))
    if not words and not characters:
        return Reading(0, 0, 0)
    minutes = words / WORDS_PER_MINUTE + characters / CHARACTERS_PER_MINUTE
    return Reading(words, characters, max(1, math.ceil(minutes)))


def summary(reading):
    """The mode bar's words, such as "1,240 words · 6 min read"; empty for
    an empty document or no measurement."""
    if reading is None or not (reading.words or reading.characters):
        return ""
    if reading.characters > reading.words:
        count, unit = reading.characters, "character"
    else:
        count, unit = reading.words, "word"
    noun = unit if count == 1 else unit + "s"
    return f"{count:,} {noun} · {reading.minutes} min read"
