# xedown — Markdown preview and smart typing for xed

**xedown is a Markdown preview plugin for xed, the Linux Mint text editor.
Read the rendered document, edit its source, or see both side by side, in the
same tab.**

![xedown side by side: typing a list in the Markdown source, the next item and a nested item appearing on Enter and Tab, and a word made bold, with the preview updating as each key is pressed](docs/assets/xedown-demo.gif)

<p align="center"><sub>Captured from xed 3.8.9 on Linux Mint 22.3 (X11). Everything happens in one xed tab.</sub></p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#keyboard-shortcuts">Shortcuts</a> ·
  <a href="#frequently-asked-questions">FAQ</a> ·
  <a href="docs/index.md">Documentation</a>
</p>

## Preview, source, or both

The **Preview | Markdown | Split** bar sits at the top of every Markdown tab.

- **Preview** shows the rendered document; **Markdown** is xed's own editor,
  with everything you already use in it.
- **Split** puts them side by side and keeps them in step: scroll either pane
  and the other follows.
- Switching modes keeps your place. The other side opens at the same
  paragraph.
- The preview updates as you type, and follows changes made outside xed by
  git, a terminal, another editor or a coding agent.

## Write Markdown faster

In the Markdown source, xedown types the boring parts for you:

- **Enter** on a list item starts the next one: `-`, `*` and `+` repeat,
  `1.` becomes `2.`, a task item starts again as `- [ ]`, and a `>` quote
  continues. Enter on an empty item ends the list.
- **Tab** and **Shift+Tab** nest and un-nest an item.
- Select text and type `*`, `_`, `` ` `` or `~` to wrap it: once for italic,
  twice for bold.

Each edit is one Ctrl+Z away, and Shift+Enter always gives a plain new line.
Nothing happens inside fenced code or outside Markdown files, and closing
brackets are left to xed's own Bracket Completion plugin. The **Smart typing**
button at the right end of the mode bar turns it all off.

## Find your way around long documents

<p align="center">
  <img src="docs/assets/outline.png" width="49%" alt="The Outline popover listing a document's headings, nested by level, with a filter box above them">
  <img src="docs/assets/broken-links.png" width="49%" alt="The broken-link report: a chip on the mode bar reads 1 broken link, and its list names the link text, the missing file and why">
</p>

- **Outline** (`Ctrl+Shift+O`) lists the headings, filters them as you type,
  and jumps to one in either mode.
- **Broken links**: a chip on the mode bar counts links, images and
  `#anchors` that point at nothing on this machine, and jumps to each one.
  Web addresses are never checked.
- **Search** the rendered text with `Ctrl+F`, with match counts and optional
  case sensitivity.
- `Alt+Left` takes you back after a jump. Point at a footnote to read it in
  place; click a shrunk image to see it full size.

## Comfortable to read, in light or dark

<p align="center">
  <img src="docs/assets/preview-light.png" width="49%" alt="xedown's Repository theme in the light desktop appearance">
  <img src="docs/assets/preview-dark.png" width="49%" alt="The same document in the dark desktop appearance">
</p>

- Four themes follow the desktop's light or dark appearance. Width, text size
  and zoom (`Ctrl`+scroll, `Ctrl+=`, `Ctrl+-`, `Ctrl+0`) are yours to set, and
  a custom stylesheet goes on top.
- Renders headings, lists, task lists, tables, blockquotes, GitHub alerts
  (`> [!NOTE]` and the rest), footnotes, local images, Mermaid diagrams and
  fenced code with syntax highlighting for 31 languages. YAML front matter
  folds into one line.
- Arabic, Hebrew and mixed-language documents get the right direction
  automatically, while code stays left-to-right.
- Tall images are scaled, wide tables scroll on their own, and code blocks get
  a copy button.
- An optional word count and reading time sits on the mode bar.

## Diagrams from Mermaid code

![xedown in Split mode: a fenced mermaid block in the Markdown source rendered as a diagram in the preview, with the Mermaid source still available beneath it](docs/assets/mermaid-demo.gif)

<p align="center"><sub>Mermaid diagrams render offline from the bundled runtime, with no CDN or network access.</sub></p>

- A fenced ```` ```mermaid ```` block becomes a diagram in Preview and Split as
  you type: flowcharts, sequence diagrams and other Mermaid diagram types.
- Mermaid is bundled with xedown, so rendering works offline and never loads
  external scripts or stylesheets. Diagrams follow the light or dark
  appearance, and wide ones scroll on their own.
- The original Mermaid source stays available under a **Mermaid source**
  disclosure below each diagram. If a diagram fails to draw, xedown shows an
  inline error and keeps the source visible.
- See [Mermaid diagrams](docs/markdown-compatibility.md#mermaid-diagrams) for
  details.

## Print, export and copy

- Print the rendered document, or save it as a PDF, with Mermaid diagrams
  included.
- Export a single, self-contained web page that keeps your theme and follows
  the reader's light or dark setting, with rendered Mermaid diagrams included.
- Copy the selection or the whole document with its formatting, to paste into
  an email, Google Docs or LibreOffice.

## Private by default

![A remote image blocked by default: the preview names its address, and the mode bar offers a Load button for this tab](docs/assets/remote-images-blocked.png)

A document can use even an invisible image to learn that it was opened:
loading one tells its host your IP address, roughly where you are, and when.
So images from the web are blocked until you allow them, for one tab or for
all.

When allowed, xedown fetches them itself, over HTTPS only, never with
credentials or from private addresses, with size limits. The preview page has
no network access of its own, and Markdown is rebuilt through an HTML
allowlist under a strict content security policy. Links to web pages open in
your browser, Markdown links open in xed, and xedown asks before handing a
possibly executable local file to the desktop. See
[Remote images and privacy](docs/remote-images.md) and
[SECURITY.md](SECURITY.md).

## Install

On Linux Mint, open a terminal and run:

```bash
curl -LO https://github.com/Ahmad-danaf/xedown/releases/download/v1.3.0/xedown-1.3.0.tar.gz
curl -LO https://github.com/Ahmad-danaf/xedown/releases/download/v1.3.0/install.sh
curl -LO https://github.com/Ahmad-danaf/xedown/releases/download/v1.3.0/uninstall.sh
chmod +x install.sh uninstall.sh
./install.sh --from xedown-1.3.0.tar.gz
```

This downloads the three files from the
[v1.3.0 release](https://github.com/Ahmad-danaf/xedown/releases/tag/v1.3.0)
and installs xedown. The installer checks your system before replacing an
existing installation and keeps your preferences during upgrades. Markdown and
syntax highlighting are bundled; there is no pip step.

Open *View → Markdown Preview Settings* for themes, refreshing, images,
direction and smart typing; every preference is described in
[Preferences](docs/preferences.md). See [Installation](docs/installation.md)
for required packages and manual installation, and
[Uninstalling](docs/uninstall.md) to remove it.

### Supported system

Tested live on Linux Mint 22.3 with xed 3.8.9, Python 3.12.3, GTK 3.24.41,
WebKitGTK 2.52.3 through the WebKit2 4.1 API, and X11. Nearby versions are
expected to work where the same APIs exist, but are unverified; the WebKit2 4.1
API is required. See [Compatibility](docs/compatibility.md).

## Keyboard shortcuts

| Action | Shortcut |
| --- | --- |
| Toggle Preview / Markdown | `Ctrl+Shift+M` |
| Go to Preview | `Ctrl+Shift+1` |
| Go to Markdown source | `Ctrl+Shift+2` |
| Source and preview side by side | `Ctrl+Shift+3` |
| Refresh Preview | `Ctrl+Shift+R` |
| Find in the visible surface | `Ctrl+F` |
| Jump to a heading | `Ctrl+Shift+O` |
| Back to where you were before a jump (in the preview) | `Alt+Left`, or the mouse's back button |
| Zoom the preview in / out | `Ctrl+=` (or `Ctrl++`) / `Ctrl+-`, or `Ctrl`+scroll |
| Reset the preview zoom to 100% | `Ctrl+0` |
| Print the rendered document (while the preview is showing) | `Ctrl+P` |
| Continue a list / end it on an empty item (Markdown source) | `Enter` |
| New line without continuing the list (Markdown source) | `Shift+Enter` |
| Nest / un-nest a list item (Markdown source) | `Tab` / `Shift+Tab` |
| Wrap the selection in italic, bold, code or strikethrough (Markdown source) | `*` or `_` (twice for bold), `` ` `` for code, `~` twice for strikethrough |

The last four are smart typing, on by default; the **Smart typing** button at
the right end of the mode bar turns them off.

The mode and refresh actions also appear in xed's *View* menu; printing and
exporting are in its *File* menu, above xed's own *Print*.

## Important limitations

- xedown supports selected GitHub-flavored Markdown behavior, not full GFM.
- Keeping your place across a switch, and keeping the split panes in step, is
  exact at block boundaries and estimated inside a long paragraph, list or
  table; a block of raw HTML is placed by the blocks around it.
- Smart typing is the one way xedown writes to your document, and only as the
  direct result of a key you press. Where `~` or `` ` `` is a dead key,
  typing it over a selection does not wrap it.
- Printouts and PDFs have no page numbers or running headers.
- A formatted copy can be pasted only while xed is open, unless a clipboard
  manager keeps it.
- The broken-link report checks local files and in-page anchors only: a link
  to a web page, or to an anchor inside another file, is never checked.
- An exported web page embeds local images; a web image keeps its address only
  when remote images are allowed for that document, and links to other local
  files stay relative, as you wrote them.
- Rendering runs on xed's main thread; a requested render of a very large
  document can pause the editor.
- The preview can follow a disk change while xed's source waits for you to
  accept its Reload prompt.
- File watching does not follow a symbolic link and may miss writes on NFS or
  SMB storage.
- xed 3.8.9 can crash after a tab is moved between windows, with or without
  xedown.
- Screen-reader behavior has been measured narrowly with Orca 46.1; keyboard
  scrolling of the preview is silent. See
  [Accessibility](docs/accessibility.md).

Details and workarounds are in [Known issues](docs/known-issues.md),
[Markdown compatibility](docs/markdown-compatibility.md) and
[Troubleshooting](docs/troubleshooting.md).

## Frequently asked questions

### Is there a Markdown preview plugin for xed?

Yes. xedown adds an in-tab Markdown preview to xed, the default text editor in
Linux Mint. Use the **Preview | Markdown | Split** bar or keyboard shortcuts to move
between the rendered document and its editable Markdown source.

### Can I preview Markdown in xed without opening a browser?

Yes. xedown renders the preview inside the same xed tab. Web links still open
in your default browser when you choose them, while links to Markdown files can
open directly in xed.

### Can xedown render Mermaid diagrams offline?

Yes. Fenced `mermaid` blocks are drawn by a bundled Mermaid runtime, with no
CDN or network access, in the preview, printouts, PDFs and exported HTML. The
Mermaid source stays available below each diagram, and a diagram that fails to
render shows an inline error rather than disappearing. See
[Mermaid diagrams](docs/markdown-compatibility.md#mermaid-diagrams).

### How do I make xed continue a Markdown list when I press Enter?

Install xedown. In a Markdown file's source view, Enter on a list item starts
the next one: `-`, `*` and `+` repeat, `1.` becomes `2.`, a task item starts
again as `- [ ]`, and a `>` quote continues. Enter on an empty item ends the
list, and Shift+Enter gives a plain new line. Tab and Shift+Tab nest and
un-nest an item. xed's own auto-indent copies only spaces, so it does not do
this by itself.

### Can I turn off automatic list continuation and wrapping?

Yes. Click **Smart typing** at the right end of xedown's mode bar (shown in
Markdown and Split modes), or switch it off in xedown's Preferences. The
setting applies to every tab. It never acts outside Markdown files or inside
fenced code blocks, and it leaves closing brackets and quotes to xed's own
Bracket Completion plugin. See [Preferences](docs/preferences.md#smart-typing).

### Does xedown work on every Linux distribution?

The officially tested platform is Linux Mint 22.3 with xed 3.8.9, GTK 3.24,
Python 3.12, WebKitGTK 2.52 through the WebKit2 4.1 API, and X11. Nearby Linux
systems may work when they provide the required APIs, but they are not claimed
as supported without live test evidence. See [Compatibility](docs/compatibility.md).

### Is it safe to preview an untrusted Markdown file?

xedown sanitizes rendered HTML with an allowlist and applies a strict content
security policy. Remote images are blocked by default, and enabled downloads
are restricted to HTTPS public destinations with redirect, size, and decode
limits. The complete security boundary and residual risks are documented in
[Security](SECURITY.md) and [Remote images and privacy](docs/remote-images.md).

### How is xedown different from a separate Markdown preview application?

xedown keeps reading and editing in one xed tab, remembers separate scroll
positions for both modes, and follows changes made by other tools. It is aimed
at people who already use xed and want a focused preview without moving their
document into a browser or a second editor.

## Documentation

- [Installation](docs/installation.md) and [uninstalling](docs/uninstall.md)
- [Preferences](docs/preferences.md), including
  [smart typing](docs/preferences.md#smart-typing), and
  [preview appearance](docs/themes.md)
- [Remote images and privacy](docs/remote-images.md) and
  [security policy](SECURITY.md)
- [Accessibility](docs/accessibility.md) — keyboard, contrast, and measured
  screen-reader behavior
- [Compatibility](docs/compatibility.md), [known issues](docs/known-issues.md),
  and [troubleshooting](docs/troubleshooting.md)
- [Performance](docs/performance.md) and
  [Markdown compatibility](docs/markdown-compatibility.md), including
  [Mermaid diagrams](docs/markdown-compatibility.md#mermaid-diagrams)
- [Complete documentation index](docs/index.md)

## Contributing

Bug reports, compatibility results, documentation improvements, and code
contributions are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md). Report
security vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
