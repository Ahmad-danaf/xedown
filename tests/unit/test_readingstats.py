"""Word count and reading time: what counts as a word, and what is read."""

from xedown import readingstats, renderer
from xedown.images import RenderStats
from xedown.readingstats import Reading


def measure(text):
    stats = RenderStats()
    renderer.render_fragment(text, stats=stats, count_words=True)
    return stats.reading


def test_words_in_prose_headings_lists_and_tables_count():
    text = (
        "# Two words\n\nThree more words.\n\n- one\n- two\n\n"
        "| a | b |\n|---|---|\n| c | d |"
    )
    assert measure(text).words == 2 + 3 + 2 + 4


def test_code_blocks_front_matter_and_urls_do_not():
    text = (
        "---\ntitle: Not counted at all\n---\n\n"
        "Read this https://example.com/x www.example.org now.\n\n"
        "```\nnot counted either\n```\n\n    nor this indented code\n\n"
        "Inline `code` counts."
    )
    assert measure(text).words == 3 + 3


def test_punctuation_alone_is_not_a_word():
    assert measure("A — b · c ↩ 1.").words == 4


def test_adjacent_cells_are_separate_words():
    reading = readingstats.measure("<table><tr><td>a</td><td>b</td></tr></table>")
    assert reading.words == 2


def test_chinese_and_japanese_are_counted_by_character():
    reading = measure("这是一个测试。ひらがなカタカナ")
    assert reading.characters == 6 + 8
    assert reading.words == 0
    assert readingstats.summary(reading) == "14 characters · 1 min read"


def test_reading_time_rounds_up_and_is_at_least_a_minute():
    assert measure("word " * 10).minutes == 1
    assert measure("word " * 231).minutes == 2


def test_summary():
    assert readingstats.summary(None) == ""
    assert readingstats.summary(Reading(0, 0, 0)) == ""
    assert readingstats.summary(Reading(1, 0, 1)) == "1 word · 1 min read"
    assert readingstats.summary(Reading(1240, 3, 6)) == "1,240 words · 6 min read"


def test_only_counted_when_asked():
    stats = RenderStats()
    renderer.render_fragment("Some words.", stats=stats)
    assert stats.reading is None
