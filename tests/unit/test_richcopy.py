"""Copy with formatting: what reaches another program's paste."""

import base64

from xedown import renderer, richcopy

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def copy(markdown, base_dir=None):
    return richcopy.build(renderer.render_fragment(markdown, base_dir=base_dir))


def test_formatting_survives_and_our_markup_does_not():
    html, _ = copy("# Title\n\nSome **bold** and `code`.\n\n```py\ndef f(): pass\n```")
    assert html.startswith('<meta charset="utf-8">')
    assert "<h1>Title</h1>" in html
    assert "<strong>bold</strong>" in html
    assert "<pre><code>def f(): pass" in html
    for ours in ("class=", "id=", "data-source-line", "<span"):
        assert ours not in html


def test_links_that_only_work_here_lose_their_link_not_their_text():
    html, text = copy(
        "[web](https://example.com) [mail](mailto:a@b.c) [here](#x) "
        "[file](other.md)[^1]\n\n[^1]: The note."
    )
    assert '<a href="https://example.com">web</a>' in html
    assert '<a href="mailto:a@b.c">mail</a>' in html
    assert "#x" not in html and "other.md" not in html
    assert "here" in text and "file" in text
    assert "<sup>1</sup>" in html
    assert "fnref" not in html and "↩" not in html


def test_a_local_image_is_carried_inside(tmp_path):
    (tmp_path / "dot.png").write_bytes(PNG)
    html, _ = copy("![a dot](dot.png)", base_dir=str(tmp_path))
    assert 'src="data:image/png;base64,' in html
    assert "file:" not in html


def test_an_image_from_anywhere_else_leaves_its_alt_text():
    fragment = '<p><img src="xedown-image:https://x/y.png" alt="remote"></p>'
    # The page swaps such an image for its alt before handing it over;
    # anything that still gets here is dropped, never fetched.
    assert richcopy.build(fragment) is None
    html, _ = richcopy.build('<p><img src="https://x/y.png" alt="remote">x</p>')
    assert "https://x/y.png" not in html and "remote" in html


def test_scripts_and_styles_never_reach_the_clipboard():
    html, _ = richcopy.build(
        '<p onclick="x()">a</p><script>alert(1)</script>' '<p style="color:red">b</p>'
    )
    for bad in ("script", "onclick", "style", "alert"):
        assert bad not in html


def test_alert_titles_stay_visible_without_their_styling():
    html, text = copy("> [!WARNING]\n> Careful.")
    assert "<p><strong>Warning</strong></p>" in html
    assert text == "Warning\n\nCareful.\n"


def test_plain_text_reads_like_the_document():
    _, text = copy(
        "# Title\n\nA paragraph.\n\n- [x] done\n- [ ] todo\n  1. one\n  2. two\n\n"
        "| a | b |\n|---|---|\n| 1 | 2 |\n\n```\nkeep   spacing\n```"
    )
    assert text == (
        "Title\n\nA paragraph.\n\n- ☑ done\n- ☐ todo\n  1. one\n  2. two\n\n"
        "a\tb\n1\t2\n\nkeep   spacing\n"
    )


def test_nothing_to_copy_is_none():
    assert richcopy.build("") is None
    assert richcopy.build("   ") is None
    assert richcopy.build("<script>x</script>") is None
    assert richcopy.build(None) is None


def test_too_large_is_refused():
    assert richcopy.build("<p>" + "x" * (richcopy.MAX_CLIPBOARD_BYTES + 1)) is None
