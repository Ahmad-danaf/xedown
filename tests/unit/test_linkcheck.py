"""The broken-link report: local targets that do not exist, anchors that
match nothing. Only the local filesystem is looked at; nothing is fetched.
"""

import pytest
from xedown import linkcheck, renderer, sourcesync
from xedown.images import RenderStats
from xedown.linkcheck import ANCHOR, IMAGE, LINK, BrokenLink


@pytest.fixture
def docdir(tmp_path):
    (tmp_path / "here.md").write_text("x")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("x")
    (tmp_path / "pic.png").write_bytes(b"\x89PNG")
    (tmp_path / "with space.md").write_text("x")
    return tmp_path


def check(text, base_dir):
    stats = RenderStats()
    renderer.render_fragment(text, base_dir=str(base_dir), stats=stats)
    return stats.broken_links


def test_existing_targets_are_not_reported(docdir):
    text = (
        "[a](here.md) [b](docs/guide.md) [c](docs/) [d](docs/guide.md#part)\n\n"
        "[e](with%20space.md) [f](<with space.md>) ![p](pic.png)\n\n"
        "[g](https://example.com/missing) [h](mailto:a@b.c) "
        "![r](https://example.com/x.png) ![d](data:image/png;base64,iVBO)"
    )
    assert check(text, docdir) == []


def test_a_missing_file_link_is_reported_as_written(docdir):
    assert check("Intro.\n\nSee [the guide](docs/gide.md#part).", docdir) == [
        BrokenLink(LINK, "docs/gide.md#part", "the guide", 2)
    ]


def test_a_missing_image_is_reported(docdir):
    assert check("![logo](img/logo.png)", docdir) == [
        BrokenLink(IMAGE, "img/logo.png", "logo", 0)
    ]


def test_a_missing_image_is_reported_even_when_hidden(docdir):
    stats = RenderStats()
    renderer.render_fragment(
        "![](gone.png)", base_dir=str(docdir), stats=stats, image_display="hidden"
    )
    assert [b.target for b in stats.broken_links] == ["gone.png"]


def test_an_anchor_must_match_an_id_or_a_name(docdir):
    text = (
        "# Real heading\n\n"
        '<a name="named"></a>\n\n'
        "[ok](#real-heading) [ok2](#named) [bad](#no-such-part) [top](#)\n\n"
        "Footnote[^1].\n\n[^1]: The note."
    )
    assert check(text, docdir) == [BrokenLink(ANCHOR, "#no-such-part", "bad", 4)]


def test_an_anchor_may_be_percent_encoded(docdir):
    assert check('<a id="été"></a>\n\n[x](#%C3%A9t%C3%A9)', docdir) == []


def test_an_accented_anchor_finds_its_heading(docdir):
    # Heading ids are GitHub's, which keep the accent.
    assert check("# Café\n\n[x](#caf%C3%A9) [y](#café)", docdir) == []


def test_a_table_of_contents_written_for_github_resolves(docdir):
    text = (
        "- [a](#calendar--contacts)\n- [b](#data-ingestion--etl)\n\n"
        "## Calendar & Contacts\n\n## Data Ingestion / ETL"
    )
    assert check(text, docdir) == []


def test_a_link_in_a_footnote_is_placed_at_the_end(docdir):
    found = check("Text[^1].\n\n[^1]: See [gone](gone.md).", docdir)
    assert found == [BrokenLink(LINK, "gone.md", "gone", sourcesync.END)]


def test_without_a_folder_relative_targets_are_not_judged():
    stats = RenderStats()
    renderer.render_fragment("[a](nowhere.md) [b](#nowhere)", stats=stats)
    # An unsaved document has no folder to look in; its anchors still count.
    assert stats.broken_links == [BrokenLink(ANCHOR, "#nowhere", "b", 0)]


def test_an_absolute_local_path_is_checked(docdir):
    missing = docdir / "absent.md"
    found = check(f"[a](file://{missing}) [b]({docdir / 'here.md'})", docdir)
    assert [b.target for b in found] == [f"file://{missing}"]


def test_code_is_not_a_link(docdir):
    assert check("`[a](gone.md)`\n\n    [b](gone.md)", docdir) == []


def test_each_target_is_looked_up_once(docdir, monkeypatch):
    calls = []
    real = linkcheck.os.path.exists

    def counting(path):
        calls.append(path)
        return real(path)

    monkeypatch.setattr(linkcheck.os.path, "exists", counting)
    check("[a](gone.md) [b](gone.md) [c](gone.md)", docdir)
    assert len(calls) == 1


def test_the_label_falls_back_to_the_target(docdir):
    found = check("[](gone.md) ![](gone.png)", docdir)
    assert [b.label for b in found] == ["", ""]
    assert [linkcheck.describe(b) for b in found] == [
        "gone.md",
        "gone.png",
    ]


def test_describe_names_the_kind_and_the_text(docdir):
    link, image, anchor = (
        BrokenLink(LINK, "a.md", "the guide", 0),
        BrokenLink(IMAGE, "b.png", "logo", 0),
        BrokenLink(ANCHOR, "#x", "jump", 0),
    )
    assert linkcheck.describe(link) == "the guide → a.md"
    assert linkcheck.describe(image) == "logo → b.png"
    assert linkcheck.describe(anchor) == "jump → #x"


def test_a_render_for_another_purpose_does_not_look(docdir):
    stats = RenderStats()
    renderer.render_fragment(
        "[a](gone.md)", base_dir=str(docdir), stats=stats, portable=True
    )
    assert stats.broken_links == []


def test_the_summary_counts_them():
    assert linkcheck.summary(0) == ""
    assert linkcheck.summary(1) == "1 broken link"
    assert linkcheck.summary(3) == "3 broken links"


def test_a_query_on_a_local_target_is_not_part_of_its_name(docdir):
    text = "![p](pic.png?raw=true) [h](./here.md?x=1) [g](docs/guide.md?v=2#part)"
    assert check(text, docdir) == []
    assert check("![q](gone.png?raw=true)", docdir) == [
        BrokenLink(IMAGE, "gone.png?raw=true", "q", 0)
    ]
