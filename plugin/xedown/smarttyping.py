"""Smart typing in the Markdown source. Pure logic — no GTK imports belong in
this module.

Each decision takes the text of the cursor's line (without its newline), a
cursor column or a selection, and for Enter and Tab the lines above, and
returns an `Edit` or `None`. `None` means the key is not smart typing's to
handle and xed does what it always does. The controller applies an `Edit` as
one undo step, so one Ctrl+Z undoes the whole keypress.

An edit only ever touches the cursor's line or the selection. Offsets are
`str` indices, which count code points exactly as `Gtk.TextIter`'s line
offsets do.
"""

import dataclasses
import re

WRAP_CHARS = frozenset("*_`~")

# A marker that would be longer than this is not a list marker at all
# (CommonMark caps ordered markers at nine digits), so continuing past
# 999999999 would turn a list item into a paragraph.
_MAX_ORDINAL_DIGITS = 9

_ITEM_RE = re.compile(
    r"(?P<indent>[ \t]*)"
    r"(?P<quote>(?:>[ ]?)*)"
    # The marker needs whitespace after it. "-foo" is a paragraph, and a bare
    # "-" may be a setext heading's underline, so neither is a list item.
    r"(?:(?P<marker>[-*+]|[0-9]{1,9}[.)])(?P<spacing>[ \t]+)"
    r"(?P<box>\[[ xX]\] )?)?"
)
_THEMATIC_RE = re.compile(r"[ \t]*(?:>[ ]?)*(?:([-*_])[ \t]*)(?:\1[ \t]*){2,}$")
# Each `>` group starts with `>`, so the whitespace runs cannot trade
# characters with one another: a failed match is linear, not quadratic, on a
# long run of spaces (the document is untrusted input).
_FENCE_RE = re.compile(r"[ \t]*(?:>[ ]?[ \t]*)*(?P<run>`{3,}|~{3,})(?P<rest>.*)$")

# What bracketcompletion leaves the cursor between right after it
# auto-closes. Consuming a key there would leave its state stale (see the
# design's *Coexisting with bracketcompletion*).
_AUTO_PAIRS = frozenset({"()", "[]", "{}", '""', "''"})
_CLOSER = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
_AUTO_OPENERS = frozenset(_CLOSER)


@dataclasses.dataclass(frozen=True)
class Edit:
    """Replace `line[start:end]` with `text`; then place the cursor.

    `cursor` and `selection` are offsets from the start of the line in the
    resulting text, so a cursor past a `\\n` in `text` is on the new line.
    """

    start: int
    end: int
    text: str
    cursor: int
    selection: tuple | None = None


@dataclasses.dataclass(frozen=True)
class Item:
    """One list or quote line, split into its literal parts."""

    indent: str
    quote: str
    marker: str
    spacing: str
    box: str
    text_start: int
    content_column: int

    @property
    def prefix(self):
        return self.indent + self.quote + self.marker + self.spacing + self.box


def parse_item(line):
    """Return the `Item` for a list or quote line, or None for anything else."""
    match = _ITEM_RE.match(line)
    marker = match.group("marker") or ""
    quote = match.group("quote")
    if not marker and not quote:
        return None
    indent = match.group("indent")
    spacing = match.group("spacing") or ""
    box = match.group("box") or ""
    content_column = len(indent) + len(quote) + len(marker) + len(spacing)
    return Item(
        indent=indent,
        quote=quote,
        marker=marker,
        spacing=spacing,
        box=box,
        text_start=content_column + len(box),
        content_column=content_column,
    )


def is_thematic_break(line):
    """True for `---`, `* * *`, `___` and the like, which are not list items."""
    return _THEMATIC_RE.match(line) is not None


def in_fence(lines_above):
    """True when the lines above leave a fenced code block open.

    Deliberately conservative: a fence is recognised at any indentation and
    inside quotes, and an unclosed fence counts as open (as CommonMark runs it
    to the end of the document). A wrong "inside" only means smart typing
    stays out of the way. This is not used for rendering.
    """
    open_char = None
    open_len = 0
    for line in lines_above:
        # A fence needs a run of three, so inline code is skipped unmatched.
        if "```" not in line and "~~~" not in line:
            continue
        match = _FENCE_RE.match(line)
        if match is None:
            continue
        run = match.group("run")
        if open_char is None:
            if run[0] == "`" and "`" in match.group("rest"):
                continue  # an inline code span, not a fence
            open_char, open_len = run[0], len(run)
        elif (
            run[0] == open_char
            and len(run) >= open_len
            and not match.group("rest").strip()
        ):
            open_char = None
    return open_char is not None


class AutoPairWatch:
    """Whether xed's bracketcompletion may still hold state from an auto-close.

    It saves a position after auto-closing one of `( [ { " '` and clears it
    on the next key it handles. A Ctrl or Alt key returns early without
    clearing, and a mouse click never reaches it, so a cursor moved that way
    leaves the position live. Consuming a key while it is live would leave it
    stale for the next Backspace.

    Fed every key the source view gets, this remembers the last unmodified
    key if it was an opener, and where it was typed. It counts as pending
    only if the matching closer now follows that opener, which is what an
    auto-close leaves behind; a closing quote typed over an inserted one, or
    an opener bracketcompletion declined to close, does not.
    """

    def __init__(self):
        self.opener = None
        self.offset = None

    def key(self, char, modified, offset):
        """Record one key press: its character (or None), Ctrl/Alt, and where."""
        if modified:
            return
        if char in _AUTO_OPENERS:
            self.opener, self.offset = char, offset
        else:
            self.opener = self.offset = None

    def closed_at(self, chars):
        """True if `chars`, the two characters now at `offset`, are a closed pair."""
        return self.opener is not None and chars == self.opener + _CLOSER[self.opener]


def after_auto_pair(line, col):
    """True when the cursor sits between a pair bracketcompletion may have closed."""
    return 0 < col < len(line) and line[col - 1 : col + 1] in _AUTO_PAIRS


def _next_marker(marker):
    if not marker[0].isdigit():
        return marker
    digits = str(int(marker[:-1]) + 1)
    if len(digits) > _MAX_ORDINAL_DIGITS:
        return None
    return digits + marker[-1]


def enter(line, col, lines_above):
    """What Enter does at `col`: continue the item, end it, or None.

    `lines_above` is called, at most once, only when the line is one Enter
    would change: copying a large document's text is not paid on prose.
    """
    if after_auto_pair(line, col) or is_thematic_break(line):
        return None
    item = parse_item(line)
    if item is None or col < item.text_start:
        return None
    if in_fence(lines_above()):
        return None
    if not line[item.text_start :].strip():
        # An empty item ends the list. Inside a quote the quote carries on;
        # an empty quote line ends the quote.
        keep = item.quote if item.marker else ""
        return Edit(0, len(line), keep, len(keep))
    marker = item.marker
    if marker:
        marker = _next_marker(marker)
        if marker is None:
            return None
    spacing = item.spacing if marker else ""
    box = "[ ] " if item.box else ""
    head = item.indent + item.quote + marker + spacing + box
    new = "\n" + head
    return Edit(col, col, new, col + len(new))


def _width(indent):
    """Columns `indent` spans, a tab advancing to the next multiple of 4."""
    column = 0
    for char in indent:
        column = column + 4 - column % 4 if char == "\t" else column + 1
    return column


def _list_lines_upward(lines_above):
    """Yield the list items above, nearest first, until the list plainly ends.

    Blank lines are skipped (a loose list has them between items); a line
    that is neither a list item nor indented ends the search.
    """
    for line in reversed(lines_above):
        if not line.strip():
            continue
        item = parse_item(line)
        if item is not None and item.marker and not item.quote:
            yield item
        elif line[:1] not in (" ", "\t"):
            return


def tab(line, col, lines_above, outdent):
    """What Tab (or Shift+Tab, with `outdent`) does to a list line, or None.

    Tab makes the item a child of the item above at its own level, indented
    to that item's content column, as GitHub and CommonMark require. Shift+Tab
    moves it out to its parent's indentation. Quoted lists are left to xed.
    """
    item = parse_item(line)
    if item is None or not item.marker or item.quote:
        return None
    if after_auto_pair(line, col):
        return None
    lines_above = lines_above()
    if in_fence(lines_above):
        return None
    width = _width(item.indent)
    new_indent = None
    for above in _list_lines_upward(lines_above):
        above_width = _width(above.indent)
        if outdent and above_width < width:
            new_indent = above.indent
            break
        if not outdent and above_width <= width:
            if above_width == width:
                new_indent = above.indent + " " * (
                    len(above.marker) + len(above.spacing)
                )
            break
    if new_indent is None:
        return None
    old = len(item.indent)
    if col >= old:
        cursor = col + len(new_indent) - old
    else:
        cursor = len(new_indent)
    return Edit(0, old, new_indent, cursor)


def wrap(char, line, sel_start, sel_end, lines_above):
    """Put `char` on both sides of a selection inside `line`, or None.

    The selection stays on the original text, so pressing the key again
    doubles the mark: `*word*` then `**word**`.
    """
    if char not in WRAP_CHARS or sel_start >= sel_end:
        return None
    if in_fence(lines_above()):
        return None
    text = char + line[sel_start:sel_end] + char
    return Edit(
        sel_start,
        sel_end,
        text,
        sel_end + 2,
        selection=(sel_start + 1, sel_end + 1),
    )
