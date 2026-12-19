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
    edit = smarttyping.enter(line, col, list(above))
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
    edit = smarttyping.tab(line, col, list(above), outdent)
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
        edit = smarttyping.wrap(char, line, start, end)
        line = line[: edit.start] + edit.text + line[edit.end :]
        start, end = edit.selection
    return line, (start, end)


def test_wrap_keeps_the_selection_on_the_original_text():
    edit = smarttyping.wrap("*", "a word b", 2, 6)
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
    assert smarttyping.wrap(char, "a word b", start, end) is None


def test_wrap_chars():
    assert smarttyping.WRAP_CHARS == frozenset("*_`~")
