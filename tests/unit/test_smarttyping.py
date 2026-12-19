"""Smart typing: what Enter, Tab and a wrap character do to one line.

`|` in a case marks the cursor. Each case is fed to the pure module and the
returned edit applied to the line, so the assertions read as the text a
person sees after the key.
"""

import time

import pytest
from xedown import smarttyping


def _split(marked):
    col = marked.index("|")
    return marked[:col] + marked[col + 1 :], col


def _apply(line, edit):
    text = line[: edit.start] + edit.text + line[edit.end :]
    return text[: edit.cursor] + "|" + text[edit.cursor :]


def _enter(marked, above=()):
    line, col = _split(marked)
    edit = smarttyping.enter(line, col, lambda: list(above))
    return None if edit is None else _apply(line, edit)


# --- Enter ------------------------------------------------------------------


@pytest.mark.parametrize(
    "before, after",
    [
        ("- foo|", "- foo\n- |"),
        ("* foo|", "* foo\n* |"),
        ("+ foo|", "+ foo\n+ |"),
        ("  - foo|", "  - foo\n  - |"),
        ("3. foo|", "3. foo\n4. |"),
        ("3) foo|", "3) foo\n4) |"),
        ("9. foo|", "9. foo\n10. |"),
        ("- [x] done|", "- [x] done\n- [ ] |"),
        ("- [X] done|", "- [X] done\n- [ ] |"),
        ("- [ ] todo|", "- [ ] todo\n- [ ] |"),
        ("- fo|o", "- fo\n- |o"),
        ("- |foo", "- \n- |foo"),
        ("> quote|", "> quote\n> |"),
        ("> > deep|", "> > deep\n> > |"),
        ("> - item|", "> - item\n> - |"),
    ],
)
def test_enter_continues(before, after):
    assert _enter(before) == after


@pytest.mark.parametrize(
    "before, after",
    [
        ("- |", "|"),
        ("  - [ ] |", "|"),
        ("1. |", "|"),
        ("> |", "|"),
        (">|", "|"),
        ("> - |", "> |"),
    ],
)
def test_enter_on_an_empty_item_ends_it_without_a_new_line(before, after):
    assert _enter(before) == after


@pytest.mark.parametrize(
    "before",
    [
        "999999999. foo|",
        "-|",
        "*|",
        "+|",
        "1.|",
        "2024.|",
        "-| foo",
        "|- foo",
        "- [|x] a",
        "plain text|",
        "|",
        "-foo|",
        "**bold**|",
        "- - -|",
        "* * *|",
        "***|",
        "---|",
        "  ___|",
        "- foo(|)",
        "- foo[|]",
        "- foo{|}",
        '- say "|"',
        "- it '|'",
    ],
)
def test_enter_falls_through(before):
    assert _enter(before) is None


@pytest.mark.parametrize(
    "above, inside",
    [
        (["```"], True),
        (["```", "x", "```"], False),
        (["~~~~", "```"], True),
        (["```", "````"], False),
        (["> ```"], True),
        (["   ```yaml"], True),
        (["```", "``` not a closer"], True),
        (["``"], False),
        (["- a", "  ```", "  b"], True),
    ],
)
def test_enter_stays_out_of_fences(above, inside):
    result = _enter("- a|", above)
    assert (result is None) is inside


def test_in_fence_scans_100k_lines_quickly():
    lines = ["plain words here" if i % 2 else "- an item" for i in range(100_000)]
    start = time.perf_counter()
    assert smarttyping.in_fence(lines) is False
    assert time.perf_counter() - start < 0.05


def test_parse_item_exposes_the_nesting_column():
    item = smarttyping.parse_item("  10. [ ] text")
    assert item.indent == "  "
    assert item.marker == "10."
    assert item.box == "[ ] "
    assert item.content_column == 6
    assert item.text_start == 10


def test_after_auto_pair():
    assert smarttyping.after_auto_pair("()", 1)
    assert not smarttyping.after_auto_pair("()", 0)
    assert not smarttyping.after_auto_pair("(x)", 1)


# --- Tab / Shift+Tab ----------------------------------------------------------


def _tab(above, marked, outdent=False):
    line, col = _split(marked)
    edit = smarttyping.tab(line, col, lambda: list(above), outdent)
    return None if edit is None else _apply(line, edit)


@pytest.mark.parametrize(
    "above, before, after",
    [
        (["- a"], "- b|", "  - b|"),
        (["1. a"], "2. b|", "   2. b|"),
        (["10. a"], "11. b|", "    11. b|"),
        (["\t- a"], "\t- b|", "\t  - b|"),
        (["- a", "  - b"], "  - c|", "    - c|"),
        (["- a", "  - b"], "- c|", "  - c|"),
        (["- a", "", "- b"], "- c|", "  - c|"),
        (["- a"], "|- b", "  |- b"),
        (["- a"], "- f|oo", "  - f|oo"),
        (["- [ ] a"], "- [ ] b|", "  - [ ] b|"),
    ],
)
def test_tab_nests_under_the_item_above(above, before, after):
    assert _tab(above, before) == after


@pytest.mark.parametrize(
    "above, before",
    [
        ([], "- a|"),
        (["- a"], "  - b|"),
        (["- a"], "plain|"),
        (["> - a"], "> - b|"),
        (["```"], "- b|"),
        (["- a"], "- b(|)"),
        (["- a", "paragraph"], "- b|"),
    ],
)
def test_tab_falls_through(above, before):
    assert _tab(above, before) is None


@pytest.mark.parametrize(
    "above, before, after",
    [
        (["- a"], "  - b|", "- b|"),
        (["- a", "  - b"], "    - c|", "  - c|"),
        (["- a"], "  - f|oo", "- f|oo"),
        (["- a"], " | - b", "|- b"),
    ],
)
def test_shift_tab_moves_out_to_the_parent(above, before, after):
    assert _tab(above, before, outdent=True) == after


@pytest.mark.parametrize(
    "above, before",
    [([], "- a|"), (["- a"], "- b|"), (["- a"], "  plain|")],
)
def test_shift_tab_falls_through(above, before):
    assert _tab(above, before, outdent=True) is None


# --- Wrapping a selection -----------------------------------------------------


def _wrap_times(char, line, start, end, times):
    for _ in range(times):
        edit = smarttyping.wrap(char, line, start, end, list)
        line = line[: edit.start] + edit.text + line[edit.end :]
        start, end = edit.selection
    return line, (start, end)


def test_wrap_keeps_the_selection_on_the_original_text():
    edit = smarttyping.wrap("*", "a word b", 2, 6, list)
    assert _apply("a word b", edit) == "a *word*| b"
    assert edit.selection == (3, 7)


@pytest.mark.parametrize(
    "char, times, expected, selection",
    [
        ("*", 2, "a **word** b", (4, 8)),
        ("*", 3, "a ***word*** b", (5, 9)),
        ("_", 1, "a _word_ b", (3, 7)),
        ("`", 1, "a `word` b", (3, 7)),
        ("~", 2, "a ~~word~~ b", (4, 8)),
    ],
)
def test_wrap_repeats(char, times, expected, selection):
    assert _wrap_times(char, "a word b", 2, 6, times) == (expected, selection)


@pytest.mark.parametrize("char, start, end", [("x", 2, 6), ("*", 3, 3), ("**", 2, 6)])
def test_wrap_falls_through(char, start, end):
    assert smarttyping.wrap(char, "a word b", start, end, list) is None


def test_wrap_chars():
    assert smarttyping.WRAP_CHARS == frozenset("*_`~")


def test_wrap_falls_through_inside_a_fence():
    assert smarttyping.wrap("*", "a word b", 2, 6, lambda: ["```"]) is None


# --- cost -----------------------------------------------------------------------


def _quick(fn):
    start = time.perf_counter()
    fn()
    return time.perf_counter() - start < 0.05


@pytest.mark.parametrize("tail", ["`x", "~x"])
def test_a_long_run_of_spaces_does_not_backtrack(tail):
    line = " " * 20_000 + tail
    assert _quick(lambda: smarttyping.in_fence([line]))
    assert _quick(lambda: smarttyping.parse_item(line))
    assert _quick(lambda: smarttyping.is_thematic_break(line))


def test_in_fence_scans_100k_lines_of_inline_code_quickly():
    lines = ["use `code` and ~tilde~ here"] * 100_000
    assert _quick(lambda: smarttyping.in_fence(lines))


def _never():
    raise AssertionError("the lines above were read for a line that needs none")


@pytest.mark.parametrize("line", ["plain prose", "- - -", "#  heading"])
def test_enter_reads_nothing_above_a_line_it_will_not_touch(line):
    assert smarttyping.enter(line, len(line), _never) is None


def test_tab_reads_nothing_above_a_line_it_will_not_touch():
    assert smarttyping.tab("plain prose", 3, _never, False) is None


# --- bracketcompletion's pending state -------------------------------------------
#
# `key` takes the character, whether Ctrl/Alt was held, and the cursor offset
# before the key; `closed_at` is given the two characters now at that offset.


def test_an_auto_closed_opener_is_pending():
    for opener, pair in (
        ("(", "()"),
        ("[", "[]"),
        ("{", "{}"),
        ('"', '""'),
        ("'", "''"),
    ):
        watch = smarttyping.AutoPairWatch()
        watch.key(opener, False, 7)
        assert watch.offset == 7
        assert watch.closed_at(pair), opener


def test_an_opener_that_was_not_auto_closed_is_not_pending():
    # A closing quote typed over the one bracketcompletion inserted leaves
    # no state behind; neither does an opener it did not close.
    watch = smarttyping.AutoPairWatch()
    watch.key('"', False, 7)
    assert not watch.closed_at('"\n')
    assert not watch.closed_at('"x')


def test_an_unmodified_key_clears_it():
    watch = smarttyping.AutoPairWatch()
    watch.key("(", False, 3)
    watch.key(None, False, 4)  # an arrow, Home, End...
    assert watch.offset is None
    assert not watch.closed_at("()")


def test_a_ctrl_or_alt_key_leaves_it_pending():
    # bracketcompletion returns early on Ctrl/Alt without clearing, so
    # Ctrl+End after an auto-close still leaves its saved position live.
    watch = smarttyping.AutoPairWatch()
    watch.key("(", False, 3)
    watch.key(None, True, 4)
    assert watch.offset == 3
    assert watch.closed_at("()")
