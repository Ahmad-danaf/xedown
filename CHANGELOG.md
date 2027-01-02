# Changelog

All notable user-facing changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.3.0] - 2027-01-02

### Added

- Mermaid diagrams: a fenced ```` ```mermaid ```` block is drawn as a diagram
  in Preview and Split, in print and PDF, and in an exported web page. The
  bundled Mermaid runtime works offline. The diagram's source stays available
  below it, and a diagram that cannot be drawn shows why. Links inside a
  diagram become plain text in an exported web page.

## [1.2.1] - 2026-12-26

### Fixed

- xed no longer crashes as it closes while a remote image is still loading.
  If a fetch was in the middle of its secure connection when xed exited,
  the whole process could segfault (more often on a busy machine). Closing
  xed, or the last Markdown tab, now cuts any running fetch and waits at
  most a second for it to stop, instead of leaving it running.

## [1.2.0] - 2026-12-19

### Added

- Smart typing in the Markdown source, on by default: Enter on a list item
  starts the next one (bullets repeat, numbers count up, task items start
  unchecked, quotes continue) and Enter on an empty item ends the list;
  Tab and Shift+Tab nest and un-nest a list item; typing `*`, `_`, `` ` ``
  or `~` over selected text wraps it. Each is one undo step, Shift+Enter
  always gives a plain new line, and nothing happens inside fenced code. A
  **Smart typing** button at the right end of the mode bar (Markdown and
  Split modes) and a Preferences switch turn it off. This is the first time
  xedown writes to a document, and it does so only as the direct result of
  a key you press.

### Changed

- Tabs in fenced code are drawn at xed's own tab width (*Preferences →
  Editor → Tab width*, or a modeline in the document) instead of always at
  4 columns, so code aligned with tabs in the editor stays aligned in the
  preview, on paper and in an exported HTML file. Changing the width updates
  an open preview in place. Tabs outside fenced code still expand to
  4-column stops, as before.

### Fixed

- On a cut-off code block indented with tabs, the count of hidden characters
  is now right, and the copy button no longer pushes the code down when it
  does not cover the first line. Both counted each tab as 8 columns while
  the block drew it at 4.
- xedown's View-menu items, and the shortcuts that go through them such as
  Ctrl+Shift+O, no longer stay greyed out on a Markdown tab that xed opened
  in the background, as happens when several files are opened at once.

## [1.1.2] - 2026-12-06

### Fixed

- Loose task lists, where blank lines separate the items, now render their
  `[ ]` and `[x]` markers as checkboxes instead of literal text.
- Task-list checkboxes grow with the text-size setting. They were sized from
  WebKit's fixed 13px control font, so above the default size the box stayed
  small, sat near the top of the line and drifted away from its text. The box
  is now sized in the item's own font and centred on the first line in every
  theme; at the default size it looks as before. Centring uses the `lh`
  unit, so a WebKitGTK older than 2.40 still scales the box but does not
  centre it.
- The *This file changed on disk* bar no longer appears while you type in a
  file xed is autosaving. If a keystroke landed in the moment between xed's
  own save and xedown checking the file, xedown mistook its own editor's
  save for another program's and kept the bar up until the next autosave.
  A `touch`, or a program rewriting the file with the same content, under
  unsaved edits no longer raises it either. A real change from another
  program still does.

## [1.1.1] - 2026-12-04

### Fixed

- Tabs inside fenced code blocks are preserved verbatim instead of being
  replaced by spaces, and drawn at xed's default width of four columns. The
  copy button copies the tabs the author wrote, not spaces the renderer
  substituted for them.
- Code blocks mixing CJK text with ASCII sit on one grid. The themes' code
  stacks now lead with a composed face (`xedown-code-mono`, declared in
  preview.css) that draws hanzi, kana, hangul, CJK punctuation and
  fullwidth forms at exactly two Latin cells and keeps box-drawing
  characters and arrows one cell wide. Previously the Latin face's fallback
  drew hanzi at 1.66 cells, and where a theme's stack resolved to the bare
  `monospace` generic on a machine whose fontconfig answers it with a CJK
  monospace, box-drawing characters rendered full-width and a hand-drawn
  table's borders came out twice as wide as its columns. Because the grid
  is measured in DejaVu Sans Mono's cells, all code is now drawn in DejaVu
  Sans Mono wherever it is installed, in every theme; the default theme no
  longer follows the system's monospace font. Machines without DejaVu Sans
  Mono or Noto Sans Mono CJK SC, or a WebKitGTK older than 2.40 (no
  `size-adjust`), keep the previous rendering.
- Task-list text wraps normally when it includes inline code, emphasis, or
  links. The read-only checkbox stays on the leading side of the task.

## [1.1.0] - 2026-12-04

### Added

- Copy with formatting. Right-click the preview for **Copy with
  Formatting** (the selection) or **Copy Document with Formatting**
  (everything), and paste into an email, Google Docs or LibreOffice with
  headings, emphasis, lists, tables, links and code intact. Images from your
  own disk travel inside the copy; an image from the web is left as its
  description, so nothing is fetched by whoever pastes it. Links to other
  files on your machine and to places inside the document keep their text
  but stop being links, because they would lead nowhere from there.
  Programs that take only plain text get a tidy plain-text version.
  Paste before closing the tab you copied from: the copy goes with it (see
  *Known issues*).
- Word count and reading time. Turn on *Preferences → Show word count and
  reading time* for a quiet "1,240 words · 6 min read" on the mode bar while
  the preview is showing. Code blocks, web addresses and front matter are
  not counted; Chinese and Japanese text is counted by character.

- Back after a jump. After following a link inside the document — a table
  of contents entry, a footnote, a heading anchor — or jumping from the
  outline or the broken-link list, Alt+Left or the mouse's back button in
  the preview returns you to where you were, as many times as you jumped.
- Footnote preview. Point at a footnote's number, or move to it with Tab,
  and its text appears beside it; no need to jump down and back. Escape
  closes it.
- Images full size. An image the column has shrunk shows a zoom pointer;
  click it (or Tab to it and press Enter) to see it as large as the pane
  allows, over a dimmed page. Escape, Enter or a click closes it. An image
  that is a link still follows its link, and nothing is downloaded again.

- Broken-link report. When a document has links that point at nothing, the
  mode bar says so ("3 broken links"); click it for the list, and choose one
  to jump to it, in the preview or in the source. It covers links to local
  files and folders that do not exist, local images that do not exist, and
  `#anchors` that match no heading or anchor in the document. Only this
  machine is looked at: a web address is never checked, and nothing is
  fetched. Edited since the preview last rendered, the list is the document
  as it is now.

- Front matter. A YAML block between `---` lines at the very top of a file
  (Jekyll, Hugo, Astro, Obsidian, MkDocs) is shown as one muted
  *Front matter* line that opens to its fields, instead of two rules and a
  paragraph of `key: value` text. Flat `key: value` fields are listed as a
  table; anything else (lists, nesting, comments) is shown exactly as
  written, in a code block. Nothing parses the YAML. A rule above ordinary
  text is left alone, even when a line of that text looks like
  `key: value`. *Preferences → Front matter* can show it open instead, or
  hide it altogether; the choice holds for the preview, printing and
  export.

- GitHub alerts. A quote that starts with `[!NOTE]`, `[!TIP]`,
  `[!IMPORTANT]`, `[!WARNING]` or `[!CAUTION]` on its own line is drawn as a
  callout, the way GitHub draws it: a bar in the kind's colour, an icon and a
  title naming the kind, in every theme, light and dark, and in print and
  HTML export. Until now the marker was printed as text at the top of a
  plain quote.

- Side by side. **Split** on the mode bar, *View → Side by Side* or
  <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>3</kbd> shows the Markdown source and
  the preview next to each other. The preview updates as you type, and the
  two panes scroll together: whichever one you last scrolled, clicked or
  typed in leads, and the other follows it block by block. Following never
  moves the cursor. Drag the divider to change the split; every tab uses
  that share until xed is closed. Keys go to the pane that has focus: from
  the source, <kbd>Ctrl</kbd>+<kbd>F</kbd>, copying, zoom and
  <kbd>Ctrl</kbd>+<kbd>P</kbd> are xed's own, as in Markdown mode.
  *Toggle Markdown Preview* from side by side shows the source alone.
  **Open Markdown files in** gains a *Side by side* choice, and remembered
  modes remember it too. Live updating keeps the existing large-document
  limit: past it, side by side shows a **Refresh** button instead.
- An outline. **Outline** on the mode bar, *View → Outline…* or
  <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>O</kbd> lists the document's
  headings, indented by structure, with the section you are reading already
  selected. Type to filter (case and accents are ignored), use the arrow
  keys, and press <kbd>Enter</kbd> or click to jump: in Preview the page
  scrolls to the heading; in Markdown mode the cursor moves to the heading's
  line. Headings inside quotations and list items are part of those blocks
  and are not listed.
- Print and export. *File → Print Rendered Markdown…* prints the document as
  the preview renders it (<kbd>Ctrl</kbd>+<kbd>P</kbd> does the same while the
  preview is showing; in Markdown mode it stays xed's own source printout).
  *File → Export as PDF…* and *Export as HTML…* save it beside the document
  under its own name. Paper keeps your theme's type, accent and code colours
  on white, in its light variant whatever the desktop appearance, with no
  copy buttons or other interface; long code lines and wide tables wrap
  instead of being cut off, headings stay with the text they introduce, and
  a link that leaves the document prints its address after its text. A PDF
  gets the document's first heading as its title. An exported web page is a
  single file with no script in it: local images are carried inside it,
  syntax colours are already applied, links to neighbouring files stay
  relative, nothing names a path on your machine, and it follows the
  reader's light or dark setting with the theme's own dark palette. A web
  image is kept only if remote images are allowed for the document. A bar under the mode bar
  says when the file is saved, with **Open** and **Show in Folder**.
- Switching modes keeps your place. Reading the preview, spotting a typo and
  pressing <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>M</kbd> opens the source at
  the same paragraph, and switching back opens the preview where you were in
  the source. If the cursor would be off screen there, it moves to the top of
  the view so typing lands where you are looking; a cursor already in view,
  and any selection, stay put. Documents whose preview shows an error, or is
  held back for size, keep each mode's own scroll position as before.
- Preview zoom, the way a browser does it: <kbd>Ctrl</kbd>+scroll,
  <kbd>Ctrl</kbd>+<kbd>=</kbd> / <kbd>Ctrl</kbd>+<kbd>+</kbd> to zoom in,
  <kbd>Ctrl</kbd>+<kbd>-</kbd> to zoom out and <kbd>Ctrl</kbd>+<kbd>0</kbd> to
  reset, from 30% to 500%. The whole page scales (text, code, images and the
  reading column), and one level applies to every preview and is remembered
  between sessions. The mode bar shows the level whenever it is not 100%, and
  clicking it resets the zoom. It is also a **Zoom** preference
  (`preview_zoom`).
- Code blocks with long lines are readable. A block whose line runs past the
  edge now fades out at the cut and says how much is hidden
  (`↔ 141 more characters`), instead of clipping it behind a scrollbar that
  only appears on hover. **Wrap lines** wraps that block, with each
  continuation indented under its own line, and **Unwrap** puts it back. A
  wrapped block stays wrapped while you edit, when you switch back from
  Markdown mode and when you change theme, and Copy and Find are unaffected.
  Blocks that fit look exactly as before.

### Fixed

- A local image or link with a query on the end, like `img.png?raw=true`
  (a common way GitHub READMEs point at their own images), now shows the
  image and opens the file. The query was being read as part of the file's
  name, so the preview said "Image not found" and the broken-link report
  agreed. An encoded `%3F` is still a literal `?` in the name.
- Heading ids are now GitHub's, so a table of contents written for GitHub
  works in the preview. A heading with punctuation in it, such as
  *Calendar & Contacts* (`#calendar--contacts`), or with accented letters,
  such as *Café* (`#café`), used to get a different id, and clicking a link
  to it did nothing.
- Two quotes separated by a blank line were drawn as one quotation. A blank
  line now ends a quote, as on GitHub; an empty `>` line still keeps one
  quotation together.
- A syntax-highlighted code block scrolled on its inner element while a plain
  one scrolled on the block itself. Both now scroll the same way.
- A table cell holding a long unbroken token (a `data:` URI, a path, a URL)
  widened its whole column to fit it, pushing the table past the edge of the
  page and squeezing the other columns into tall, thin rows. Code and links
  in a cell now break where they have to, and the table fits the page.
- The **Copy** button covered the first line of a code block whose first
  line ran under it. That block now gets room above its code; other blocks
  keep their spacing.
- With an always-visible scrollbar, a cut-off code block's *more characters*
  footer and edge fades sat on top of the scrollbar. They now sit above it.

### Changed

- The mode switch (*Preview | Markdown | Split*) is centred on the mode bar,
  with **Outline** at its leading edge.
- **Text size** now goes up to 48 px (was 28 px).

## [1.0.0] - 2026-08-17

The first stable public release, and the first public release since 0.2.0.
v1.0 hardens the existing same-tab Markdown preview rather than trying to
implement every Markdown feature.

0.3.0 below was a development milestone that was never tagged or published, so
everything it introduced reaches readers for the first time here. This section
therefore describes the upgrade from 0.2.0, the newest version anyone can
already be running.

### Added

- Remote HTTPS images, blocked by default, with per-tab and global permission.
- Privacy-preserving fetch controls: public destinations only, redirect checks,
  no credentials or ambient browser headers, bounded downloads, bounded decode
  dimensions, and an in-memory cache.
- Safe install, upgrade, and uninstall scripts with compatibility preflight.
- Large-document guards that stop live rendering past 131,072 characters and
  defer an initial preview past 262,144 characters.
- Rendering for collapsible sections, keyboard text, definition lists,
  abbreviations, captions, aligned blocks, and opted-in Markdown inside HTML.
- Public installation, uninstall, preferences, privacy, compatibility,
  troubleshooting, contribution, conduct, and security documentation.

### Changed

- Compatibility claims now name the exact live-tested runtime. Nearby versions
  are expected to work but explicitly unverified; Python 3.10 and 3.11 are
  described as CI unit-tested only.
- Markdown rendering is closer to GitHub for list nesting, fenced blocks,
  heading syntax, hard line breaks, ordered-list starts, table alignment, and
  relative links containing fragments.
- Repeated headings no longer trigger disproportionate render time.
- Release hardening: plugin activation, deactivation, and editor shutdown are
  now verified by twelve automated lifecycle scenarios, and the installer
  flows by a sandboxed install/upgrade/uninstall harness.

### Security

- The preview remains isolated by an allowlist sanitizer and strict CSP.
- xedown itself makes network requests only for permitted remote images; the
  page never receives general `http:` or `https:` access.
- Inline and remote measurable images are refused above 25 megapixels or
  32,768 pixels on either side.

### Known limitations

- Markdown inside block HTML requires `markdown="1"`; several smaller
  differences from GitHub remain documented in
  [docs/markdown-compatibility.md](docs/markdown-compatibility.md).
- Rendering still occurs on xed's main thread, so a requested large render can
  pause the editor.
- xed 3.8.9 has an intermittent tab-move shutdown crash that also reproduces
  without xedown installed.
- Remote AVIF is unsupported, a running image fetch can delay shutdown by up to
  15 seconds, and a blind DNS-rebinding race remains accepted.

Detailed compatibility, performance, security, accessibility, and lifecycle
evidence remains in the focused documents under `docs/`.

## [0.3.0] - 2026-08-13 — never released

Kept as a development record. 0.3.0 was never tagged or published; the only
public releases before 1.0.0 are 0.2.0 and 0.1.0. Everything below shipped to
readers in 1.0.0.

### Added

- Remote HTTPS images, blocked by default and permitted per tab or globally.
- Fetch isolation, destination checks, redirect policy, byte/decode limits,
  concurrency bounds, and memory-only caching.
- Distinct blocked, loading, offline, failed, and oversized image states.

### Changed

- The old image-display `remote_images` setting became `image_fallback`; legacy
  values migrate automatically. `remote_images` now controls network policy.

### Known limitations

- Remote AVIF is unsupported.
- A running image fetch can delay shutdown by up to 15 seconds.
- A blind DNS-rebinding race remains accepted.

## [0.2.0] - 2026-08-12

### Added

- A complete preferences window and JSON settings store.
- Focused, Repository, Minimal, and Document themes with live light/dark
  appearance, adjustable width and size, and custom CSS.
- Preview search, keyboard mode/refresh shortcuts, code-copy buttons, table and
  image layout improvements, right-to-left layout, remembered file modes, and
  configurable refreshing.
- Preview updates for changes made outside xed without writing to the source
  buffer.
- Accessibility naming, focus, contrast, and narrow Orca verification.

### Fixed

- Lists can interrupt paragraphs in the common GitHub-compatible cases.
- Error pages can refresh back into rendered documents.

## [0.1.0] - 2026-08-05

### Added

- Same-tab **Preview | Markdown** workflow for `.md` and `.markdown` files.
- Bundled Markdown rendering and syntax highlighting.
- Tables, task lists, strikethrough, footnotes, attribute lists, local images,
  safe links, sanitization, CSP isolation, scroll memory, and live preview
  refresh.
