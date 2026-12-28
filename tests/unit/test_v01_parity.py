"""The `repository` theme is the stylesheet xedown 0.1.0 shipped.

"Visually identical to v0.1" is otherwise a claim nobody can check. This
compares the base sheet plus `themes/repository.css`, merged, against a frozen
copy of v0.1's `preview.css`, and permits exactly the deviations in
SUBSTITUTIONS.
"""

import pathlib

from xedown import vendoring

from .cssparse import declarations

V01 = pathlib.Path(__file__).resolve().parent.parent / "fixtures" / "v0.1-preview.css"

# (v0.1 selector, property) -> ((v0.2 selector, property), value)
SUBSTITUTIONS = {
    # v0.1 sized text on `body` while sizing the measure in `rem`, which
    # resolves against the *root* element -- so text size and content width
    # could never scale together, which brief 1 recorded for brief 4.
    # Declaring it on :root fixes that in advance and is computed-identical
    # here: the root default is 16px and repository's text scale is 1.
    ("body", "font-size"): (
        (":root", "font-size"),
        "calc(var(--xedown-text-size) * var(--xedown-text-scale))",
    ),
    # 46rem times a measure scale of 1. The indirection is what lets brief 4
    # move the width while each theme keeps its own proportions.
    (".xedown-document", "max-width"): (
        (".xedown-document", "max-width"),
        "calc(var(--xedown-content-width) * var(--xedown-measure-scale))",
    ),
    # v0.1's stack ends in the bare `monospace` generic. On a machine whose
    # fontconfig resolves that generic to a CJK monospace (Noto Sans Mono
    # CJK SC on Mint with the CJK fonts installed), the theme's own faces
    # are all absent and every code block draws box-drawing characters at
    # that font's full-width advance -- a hand-drawn table's borders render
    # twice as wide as its columns. The composite family declared in
    # preview.css keeps Latin, box-drawing and arrows one cell wide and
    # pulls hanzi from the CJK face at exactly two cells; the generic still
    # ends the stack for machines without either font.
    ("code", "font-family"): (
        ("code", "font-family"),
        (
            '"xedown-code-mono", ui-monospace, SFMono-Regular, "SF Mono", '
            "Menlo, Consolas, monospace"
        ),
    ),
    ("pre", "font-family"): (
        ("pre", "font-family"),
        (
            '"xedown-code-mono", ui-monospace, SFMono-Regular, "SF Mono", '
            "Menlo, Consolas, monospace"
        ),
    ),
    ("kbd", "font-family"): (
        ("kbd", "font-family"),
        (
            '"xedown-code-mono", ui-monospace, SFMono-Regular, "SF Mono", '
            "Menlo, Consolas, monospace"
        ),
    ),
    # v0.1 asked the browser to tint a native checkbox. v0.2 draws the
    # control instead, so the same token now fills the box directly. Same
    # accent, same theme, applied by us.
    ('li.task-list-item > input[type="checkbox"]', "accent-color"): (
        ('li.task-list-item > input[type="checkbox"]:checked', "background"),
        "var(--xedown-link)",
    ),
    # Task text needs inline flow, with the checkbox in a start-side gutter.
    ("li.task-list-item", "display"): (("li.task-list-item", "display"), "block"),
    ("li.task-list-item", "gap"): (
        ("li.task-list-item", "padding-inline-start"),
        "1.3em",
    ),
    ('li.task-list-item > input[type="checkbox"]', "margin"): (
        ('li.task-list-item > input[type="checkbox"]', "margin"),
        "0",
    ),
    # v0.1's .95em was of the control's own fixed 13px font, so the box never
    # grew with the text. The box now takes the item's font (16px here), and
    # .77em of it is the same 12.3px at the default size.
    ('li.task-list-item > input[type="checkbox"]', "width"): (
        ('li.task-list-item > input[type="checkbox"]', "width"),
        ".77em",
    ),
    ('li.task-list-item > input[type="checkbox"]', "height"): (
        ('li.task-list-item > input[type="checkbox"]', "height"),
        ".77em",
    ),
    # v0.1 capped every table at the container width, which meant a wide
    # table was compressed instead of scrolling inside its own wrapper.
    ("table", "width"): (("table", "width"), "auto"),
    # Brief 7: the list indent is start-relative, so bullets and their
    # indentation move to the right side of a right-to-left document. Every
    # substitution below is computed-identical for a left-to-right one --
    # which is what keeps "repository renders identically to 0.1.0" true.
    ("ul", "padding-left"): (("ul", "padding-inline-start"), "1.7em"),
    ("ol", "padding-left"): (("ol", "padding-inline-start"), "1.7em"),
    ("ul.task-list", "padding-left"): (
        ("ul.task-list", "padding-inline-start"),
        "1.2em",
    ),
    # Brief 7: v0.1's four-value shorthand said left and right separately,
    # which is the one shorthand form that cannot mirror. Split into a
    # symmetric block-axis pair plus a logical inline start.
    ("blockquote", "padding"): (("blockquote", "padding"), ".1em 0"),
    # Brief 7: the quote bar moves to the right side of a right-to-left
    # document.
    ("blockquote", "border-left"): (
        ("blockquote", "border-inline-start"),
        ".25em solid var(--xedown-quote-border)",
    ),
}

# Selectors v0.2 introduces that v0.1 never had.
#
# Admissible only when the selector cannot match anything a page v0.1 could
# have produced. That constraint is what keeps this from being a hole in the
# guard: a rule matching no element in an existing document cannot move an
# upgrading user's preview, which is the one thing this test exists to
# protect. Anything that could match existing markup is a change to v0.1's
# design and belongs in SUBSTITUTIONS, with its v0.1 counterpart named.
ADDITIONS = {
    # Emitted only when the user has set a custom stylesheet that could not
    # be used — and v0.1 had no such setting, so no v0.1 page contains one.
    ".xedown-notice",
    # v0.1 never set these classes on a table's wrapper, so a rule that only
    # matches their combination cannot match anything a v0.1 page produced.
    ".xedown-table-scroll.xedown-more-left",
    ".xedown-table-scroll.xedown-more-right",
    ".xedown-table-scroll.xedown-more-left.xedown-more-right",
    # Emitted only in alt-only mode, which v0.1 had no setting for.
    ".xedown-image-alt",
    ".xedown-code-block",
    ".xedown-copy",
    ".xedown-code-block:hover > .xedown-copy",
    ".xedown-copy:focus-visible",
    "@media (hover: none) .xedown-copy",
    # Long lines in code blocks. Every one of these matches only a class or
    # element preview.js adds once a block overflows or the reader wraps it;
    # v0.1 produced neither, and a block that fits still gets none of them.
    ".xedown-code-block::before",
    ".xedown-code-block::after",
    ".xedown-code-block.xedown-more-left::before",
    ".xedown-code-block.xedown-more-right::after",
    "@media (prefers-reduced-motion: reduce) .xedown-code-block::before",
    "@media (prefers-reduced-motion: reduce) .xedown-code-block::after",
    ".xedown-overflowing > pre",
    ".xedown-wrapped > pre",
    ".xedown-code-hint",
    ".xedown-code-hint[hidden]",
    ".xedown-code-hint-sep",
    ".xedown-code-wrap",
    ".xedown-code-wrap:hover",
    ".xedown-code-wrap:focus-visible",
    ".xedown-wrapped pre code",
    ".xedown-line",
    # v0.1 emitted no `dir` attribute anywhere, so a rule scoped to
    # .xedown-document[dir="rtl"] cannot match anything a v0.1 page produced.
    '.xedown-document[dir="rtl"] .footnote a[href^="#fnref"]',
    # `mark` is absent from sanitizer.ALLOWED_ELEMENTS, so no rendered page --
    # v0.1's or v0.2's -- has ever contained one that xedown did not insert
    # itself for a search. A rule that can only match xedown's own element
    # cannot move an upgrading user's preview. Pinned by
    # test_mark_is_not_an_allowed_element in tests/unit/test_sanitizer.py.
    "mark.xedown-match",
    "mark.xedown-match-current",
    # v0.1 fetched nothing remote at all, so no v0.1 page ever contained the
    # `xedown-remote` class this combined selector requires -- fetching a
    # `https://` image is new in v0.3. The keyframes and the reduced-motion
    # override belong to the same loading-skeleton feature.
    ".xedown-remote.xedown-loading",
    "@keyframes xedown-image-pulse 0%",
    "@keyframes xedown-image-pulse 50%",
    "@keyframes xedown-image-pulse 100%",
    "@media (prefers-reduced-motion: reduce) .xedown-remote.xedown-loading",
    # `align` is absent from sanitizer.ALLOWED_ATTRIBUTES until brief 8, so no
    # v0.1 page ever carried it -- these rules can only fire on a document
    # rendered by the version that started allowing it through.
    '[align="left"]',
    '[align="center"]',
    '[align="right"]',
    '[align="justify"]',
    "[align] :is(p, h1, h2, h3, h4, h5, h6, blockquote, td, th):not([align])",
    # `details`, `summary`, `dl`/`dt`/`dd`, `caption` and `abbr` are all
    # absent from sanitizer.ALLOWED_ELEMENTS until brief 7, so none of these
    # selectors can match anything a v0.1 page produced either.
    "details",
    "summary",
    "details[open] > summary",
    "details > :last-child",
    "dl",
    "dt",
    "dd",
    "caption",
    "abbr[title]",
    # Mermaid diagrams rendered from fenced ```mermaid blocks (offline).
    ".xedown-mermaid",
    ".xedown-mermaid-render",
    ".xedown-mermaid-render svg",
    ".xedown-mermaid-source",
    ".xedown-mermaid-source > summary",
    ".xedown-mermaid-message",
    ".xedown-mermaid-error .xedown-mermaid-render:empty",
}

# Declarations v0.1 shipped that v0.2 deliberately DROPS, with no v0.2
# counterpart to put in SUBSTITUTIONS. Same doctrine as the two tables below:
# an entry here changes an upgrading user's preview, so it is a decision
# someone approved and the reason lives beside it.
#
# This table is the narrowest of the four, and should stay that way: a
# removal is the one kind of change that leaves nothing behind to compare, so
# nothing but the reason written here records that it was intended.
DELIBERATE_REMOVALS = {
    ("li.task-list-item", "align-items"): "task items no longer use flex layout",
    ('li.task-list-item > input[type="checkbox"]', "flex"): (
        "the checkbox is positioned in the gutter instead of being a flex child"
    ),
    ("li", "unicode-bidi"): (
        "brief 7: under `plaintext` WebKit positions a list marker from the "
        "item's own content-derived direction rather than the list's. In a "
        "right-to-left document an item beginning with a bidi isolate -- "
        "which `a { unicode-bidi: plaintext }` makes every link -- paints its "
        "bullet over the text or drops it, and an item resolving the other "
        "way puts its bullet on the far side from its siblings. A marker is "
        "layout, and layout follows the document. `li { text-align: start }` "
        "is kept and now follows `direction`."
    ),
}

# Selectors v0.2 introduces that CAN match markup a v0.1 page contained --
# so each one does change an upgrading user's preview, on purpose.
#
# This is the escape hatch ADDITIONS deliberately refuses to be, and it is
# narrow for the same reason: an entry here is a design decision that
# someone approved, and the reason has to be written down beside it. What
# this guard exists to prevent is a preview moving *silently*, not a preview
# moving at all.
DELIBERATE_SELECTORS = {
    "@keyframes xedown-viewer-in from": "an image the column has shrunk, opened full size over a dimmed page",
    "@keyframes xedown-viewer-in to": "an image the column has shrunk, opened full size over a dimmed page",
    "@media (prefers-reduced-motion: reduce) .xedown-image-viewer": "an image the column has shrunk, opened full size over a dimmed page",
    ".xedown-footnote-tip": "a footnote's text, previewed beside its reference",
    ".xedown-footnote-tip[hidden]": "a footnote's text, previewed beside its reference",
    ".xedown-footnote-tip > div > :first-child": "a footnote's text, previewed beside its reference",
    ".xedown-footnote-tip > div > :last-child": "a footnote's text, previewed beside its reference",
    "img.xedown-zoomable": "an image the column has shrunk, opened full size over a dimmed page",
    "img.xedown-zoomable:focus-visible": "an image the column has shrunk, opened full size over a dimmed page",
    ".xedown-image-viewer": "an image the column has shrunk, opened full size over a dimmed page",
    ".xedown-image-viewer:focus-visible": "an image the column has shrunk, opened full size over a dimmed page",
    ".xedown-image-viewer-image": "an image the column has shrunk, opened full size over a dimmed page",
    ".front-matter > details": "a document's front matter, shown as one quiet line that opens to its fields",
    ".front-matter summary": "a document's front matter, shown as one quiet line that opens to its fields",
    ".front-matter table": "a document's front matter, shown as one quiet line that opens to its fields",
    ".front-matter tr": "a document's front matter, shown as one quiet line that opens to its fields",
    ".front-matter :is(th, td)": "a document's front matter, shown as one quiet line that opens to its fields",
    ".front-matter th": "a document's front matter, shown as one quiet line that opens to its fields",
    ".front-matter td": "a document's front matter, shown as one quiet line that opens to its fields",
    ".markdown-alert": (
        "GitHub alerts (> [!NOTE] and its siblings) are a callout with a "
        "bar in the kind's colour; v0.1 showed the marker as quote text"
    ),
    ".markdown-alert > :last-child": "an alert's last block ends flush",
    ".markdown-alert-title": "an alert's title names its kind, in its colour",
    ".markdown-alert-title::before": "the icon before an alert's title",
    ".markdown-alert-note": "the note alert's colour and icon",
    ".markdown-alert-tip": "the tip alert's colour and icon",
    ".markdown-alert-important": "the important alert's colour and icon",
    ".markdown-alert-warning": "the warning alert's colour and icon",
    ".markdown-alert-caution": "the caution alert's colour and icon",
    ".xedown-copy-room > pre": (
        "the copy button covered the first line of a block whose code "
        "reached under it; such a block is given room above its code"
    ),
    ":is(td, th) :is(code, a)": (
        "a long unbroken token in a cell (a data: URI, a path) widened its "
        "column to the whole token, pushing the table past the edge and "
        "squeezing the other columns into tall thin rows"
    ),
    'li.task-list-item > input[type="checkbox"]:checked': (
        "brief 5: a drawn checkbox fills the box itself"
    ),
    'li.task-list-item > input[type="checkbox"]:checked::after': (
        "brief 5: the tick inside a drawn checkbox"
    ),
    "img:not([width]):not([height])": (
        "brief 5: very tall images are capped to the window"
    ),
    "::selection": (
        "brief 8: v0.1 left selected text to WebKit's default highlight, "
        "which is tuned for browser chrome rather than for a theme that may "
        "be sepia or dark. Copy in the preview only became reachable in "
        "v0.2, so this is the first release in which the selection is "
        "something a reader looks at rather than an accident"
    ),
}

# Properties v0.2 adds to a selector v0.1 already declared. Same doctrine as
# DELIBERATE_SELECTORS, at declaration rather than selector granularity.
DELIBERATE_DECLARATIONS = {
    ("li.task-list-item", "position"): "anchor the checkbox to the task item",
    ("h1", "scroll-margin-top"): (
        "outline: a heading jumped to lands a little below the top edge; "
        "it moves nothing until something scrolls to it"
    ),
    ("h2", "scroll-margin-top"): (
        "outline: a heading jumped to lands a little below the top edge; "
        "it moves nothing until something scrolls to it"
    ),
    ("h3", "scroll-margin-top"): (
        "outline: a heading jumped to lands a little below the top edge; "
        "it moves nothing until something scrolls to it"
    ),
    ("h4", "scroll-margin-top"): (
        "outline: a heading jumped to lands a little below the top edge; "
        "it moves nothing until something scrolls to it"
    ),
    ("h5", "scroll-margin-top"): (
        "outline: a heading jumped to lands a little below the top edge; "
        "it moves nothing until something scrolls to it"
    ),
    ("h6", "scroll-margin-top"): (
        "outline: a heading jumped to lands a little below the top edge; "
        "it moves nothing until something scrolls to it"
    ),
    ("pre code.hljs", "overflow-x"): (
        "the vendored highlight theme gave a highlighted <code> its own "
        "scrollbar, so highlighted and plain blocks scrolled on different "
        "elements; <pre> is now the one scroller, which the long-line cue reads"
    ),
    ('li.task-list-item > input[type="checkbox"]', "position"): (
        "keep the checkbox out of text flow and its tick anchored to the box"
    ),
    ('li.task-list-item > input[type="checkbox"]', "inset-inline-start"): (
        "put the checkbox on the leading edge in both text directions"
    ),
    ('li.task-list-item > input[type="checkbox"]', "inset-block-start"): (
        "centre the checkbox on the first line in every theme"
    ),
    ('li.task-list-item > input[type="checkbox"]', "font"): (
        "a form control does not inherit the page font; the box is sized in "
        "the item's, so it grows with the text-size setting"
    ),
    ('li.task-list-item > input[type="checkbox"]', "-webkit-appearance"): (
        "brief 5: drawn, not native"
    ),
    ('li.task-list-item > input[type="checkbox"]', "appearance"): (
        "brief 5: drawn, not native"
    ),
    ('li.task-list-item > input[type="checkbox"]', "background"): (
        "brief 5: the box's own surface"
    ),
    ('li.task-list-item > input[type="checkbox"]', "border"): (
        "brief 5: the box's own outline"
    ),
    ('li.task-list-item > input[type="checkbox"]', "border-radius"): (
        "brief 5: the box's own corners"
    ),
    ('li.task-list-item > input[type="checkbox"]', "opacity"): (
        "brief 5: a read-only control must not be dimmed like a disabled one"
    ),
    ('li.task-list-item > input[type="checkbox"]', "cursor"): (
        "brief 5: read-only, not unavailable"
    ),
    ("table", "min-width"): (
        "brief 5: a narrow table still fills the column while a wide one overflows"
    ),
    ("th", "min-width"): ("brief 5: a floor under column width"),
    ("td", "min-width"): ("brief 5: a floor under column width"),
    ("blockquote", "padding-inline-start"): (
        "brief 7: the quote's indent, split out of v0.1's four-value padding"
    ),
    ("a", "unicode-bidi"): (
        "brief 7: a link's text is its own bidi run, so a URL used as link "
        "text stops dragging the sentence's neutrals around"
    ),
    ("pre code", "tab-size"): (
        "tabs are now preserved in fenced code (the sentry preprocessor in "
        "mdext.py), and their stop width is stated rather than left to the "
        "browser default of 8. It follows the xed view's tab width through "
        "--xedown-tab-size; the fallback, 4, is xed's default tabs-size and "
        "the width the parser expands every other tab to"
    ),
    # v0.1's `code, pre, kbd { font-family }` group already declares `kbd`,
    # so it cannot go in ADDITIONS -- brief 9 styles the key cap itself
    # (border, background, padding) without touching that shared font.
    ("kbd", "font-size"): ("brief 9: sized in em so it tracks text size"),
    ("kbd", "padding"): ("brief 9: the cap's own inset"),
    ("kbd", "border"): ("brief 9: the cap's outline"),
    ("kbd", "border-bottom-width"): (
        "brief 9: a thicker bottom edge is the cap's pressed-key affordance"
    ),
    ("kbd", "border-radius"): ("brief 9: the cap's corners"),
    ("kbd", "background"): ("brief 9: the cap's own surface"),
    ("kbd", "white-space"): (
        "brief 9: a key combination like Ctrl+Shift+M must not wrap mid-cap"
    ),
}


def _shipped():
    """The declarations a `repository` preview actually receives."""
    return declarations(
        vendoring.read_resource("preview.css")
        + "\n"
        + vendoring.read_resource("themes/repository.css")
    )


def test_base_and_repository_never_declare_the_same_property_twice():
    # Disjointness is what makes the comparison below an equality rather than
    # a cascade simulation: if both layers set `pre { padding }`, the merged
    # map silently keeps one and the test would prove nothing.
    _, duplicates = _shipped()
    assert duplicates == []


def test_repository_is_the_v01_stylesheet():
    v01, v01_duplicates = declarations(V01.read_text(encoding="utf-8"))
    assert v01_duplicates == []
    shipped, _ = _shipped()

    for selector, name in DELIBERATE_REMOVALS:
        # Dropped from v0.1's side before the comparison below, so the
        # removal is recorded rather than merely tolerated. Asserting it was
        # there in v0.1 is what keeps a stale entry from silently exempting
        # a property that no longer needs exempting.
        assert name in v01.get(selector, {}), (
            f"{selector} {{ {name} }} is in DELIBERATE_REMOVALS but v0.1 "
            "never declared it"
        )
        del v01[selector][name]
        assert name not in shipped.get(selector, {}), (
            f"{selector} {{ {name} }} is in DELIBERATE_REMOVALS but the "
            "shipped stylesheet still declares it"
        )

    for old, new in SUBSTITUTIONS.items():
        old_selector, old_property = old
        (new_selector, new_property), new_value = new
        assert old_property in v01.get(old_selector, {})
        del v01[old_selector][old_property]
        assert shipped.get(new_selector, {}).get(new_property) == new_value
        del shipped[new_selector][new_property]

    for selector, props in v01.items():
        for name, value in props.items():
            assert shipped.get(selector, {}).get(name) == value, (
                f"v0.1 declared {selector} {{ {name}: {value} }} and the "
                f"shipped stylesheet does not"
            )

    # A custom property nothing references changes nothing, and every
    # reference is itself a value compared above -- so v0.2's added tokens are
    # allowed while every real declaration must match.
    for selector, props in shipped.items():
        if selector in ADDITIONS or selector in DELIBERATE_SELECTORS:
            continue
        for name, value in props.items():
            if name.startswith("--"):
                continue
            if (selector, name) in DELIBERATE_DECLARATIONS:
                continue
            assert (
                v01.get(selector, {}).get(name) == value
            ), f"{selector} {{ {name}: {value} }} is not in v0.1"


def test_every_addition_is_absent_from_v01():
    # An entry here that v0.1 also declared would silently stop comparing a
    # selector that does need comparing.
    v01, _ = declarations(V01.read_text(encoding="utf-8"))
    for selector in ADDITIONS:
        assert selector not in v01, f"{selector} exists in v0.1; it is not an addition"


def test_every_addition_is_actually_shipped():
    # A stale entry would leave the guard permanently relaxed for a selector
    # nothing declares any more.
    shipped, _ = _shipped()
    for selector in ADDITIONS:
        assert (
            selector in shipped
        ), f"{selector} is in ADDITIONS but nothing declares it"


def test_every_deliberate_selector_is_actually_shipped():
    shipped, _ = _shipped()
    for selector in DELIBERATE_SELECTORS:
        assert (
            selector in shipped
        ), f"{selector} is in DELIBERATE_SELECTORS but nothing declares it"


def test_every_deliberate_selector_is_absent_from_v01():
    # Same reason as ADDITIONS: an entry v0.1 also declared would exempt a
    # whole existing selector, which is exactly what DELIBERATE_DECLARATIONS
    # exists to make impossible one property at a time.
    v01, _ = declarations(V01.read_text(encoding="utf-8"))
    for selector in DELIBERATE_SELECTORS:
        assert (
            selector not in v01
        ), f"{selector} exists in v0.1; use DELIBERATE_DECLARATIONS"


def test_every_deliberate_declaration_is_actually_shipped():
    shipped, _ = _shipped()
    for selector, name in DELIBERATE_DECLARATIONS:
        assert name in shipped.get(selector, {}), (
            f"{selector} {{ {name} }} is in DELIBERATE_DECLARATIONS "
            "but nothing declares it"
        )
