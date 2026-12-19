# xedown — Markdown preview for xed on Linux Mint

**xedown is a Markdown preview plugin for the xed text editor on Linux Mint.**

It keeps Preview and Markdown in the same tab, so you can read a polished
document, switch to its source, edit normally in xed, and return to the
rendered view without opening a browser or another application.

It also helps you write Markdown in xed. Press Enter on a list item and the
next bullet, number or task box is typed for you; press Tab to nest an item;
type `*` or `` ` `` over selected text to make it italic, bold or code. This
smart typing is on by default and one click on the mode bar turns it off.

The preview includes responsive themes, syntax highlighting, search, custom
CSS, right-to-left layout, external-change watching, and privacy controls for
remote images. Markdown is treated as untrusted content and rendered through
an HTML allowlist under a strict content security policy.

![xedown switching from Preview to Markdown, adding “Ready to publish”, and returning to the updated preview](docs/assets/xedown-demo.gif)

<p align="center"><sub>One tab, two modes. The demo was captured from the supported Linux Mint 22.3/X11 runtime.</sub></p>

## Why xedown?

- **Stay in xed.** Preview and source occupy the same tab, one at a time or
  side by side, scrolling together. Switching between them keeps your place:
  the other side opens at the same paragraph.
- **Read comfortably.** Four responsive themes follow the desktop's light or
  dark appearance, with adjustable width and text size, and browser-style
  zoom (`Ctrl`+scroll, `Ctrl+=`, `Ctrl+-`, `Ctrl+0`).
- **Write Markdown faster.** Lists continue when you press Enter (bullets,
  numbered lists, task lists and quotes), Tab and Shift+Tab nest and un-nest
  items, and `*`, `_`, `` ` `` or `~` wrap the selected text. Every edit is
  one Ctrl+Z away.
- **Treat Markdown as untrusted.** Content is rebuilt through an HTML
  allowlist and displayed under a strict content security policy.
- **Control remote-image privacy.** Web images are blocked by default and can
  be allowed for one tab or globally over HTTPS.
- **Use the workflow your way.** Preview search, keyboard shortcuts, custom
  CSS, right-to-left layout, remembered modes, and external-change watching
  are built in.

## Install

On Linux Mint, open a terminal and run:

```bash
curl -LO https://github.com/Ahmad-danaf/xedown/releases/download/v1.1.2/xedown-1.1.2.tar.gz
curl -LO https://github.com/Ahmad-danaf/xedown/releases/download/v1.1.2/install.sh
curl -LO https://github.com/Ahmad-danaf/xedown/releases/download/v1.1.2/uninstall.sh
chmod +x install.sh uninstall.sh
./install.sh --from xedown-1.1.2.tar.gz
```

This downloads the three files from the
[v1.1.2 release](https://github.com/Ahmad-danaf/xedown/releases/tag/v1.1.2)
into the current directory and installs xedown.

The installer checks the runtime before replacing an existing installation
and keeps your preferences during upgrades. Markdown and syntax highlighting
are bundled; there is no pip step.

See [Installation](docs/installation.md) for required packages, upgrades,
manual installation, and installer options. See
[Uninstalling](docs/uninstall.md) to remove the plugin or purge its settings.

## Supported system

The officially supported v1.0 runtime is the stack tested live:

- Linux Mint 22.3
- xed 3.8.9
- Python 3.12.3
- GTK 3.24.41 through the GTK 3.0 API
- WebKitGTK 2.52.3 through the WebKit2 4.1 API
- X11

Python 3.10 and 3.11 run the unit suite in CI but have not been tested live
inside xed. Nearby Mint, xed, Python, WebKitGTK, and display-server versions
are expected to work where the required APIs exist, but remain unverified.
The WebKit2 4.1 API is mandatory; a WebKitGTK that provides only the 4.0 API
cannot load the plugin.

See [Compatibility](docs/compatibility.md) for the evidence and the difference
between supported, expected, and unverified configurations.

## Highlights

- Renders headings, emphasis, lists, task lists, tables, blockquotes,
  GitHub alerts (`> [!NOTE]` and the rest), footnotes, attribute lists, links,
  local images, inline code, and fenced code. YAML front matter folds into one
  line that opens to its fields (or, by preference, shows open or hides).
- Bundles syntax highlighting for 31 common languages; unknown fences remain
  readable as styled plain code.
- Helps while you type in the Markdown source: Enter continues a list,
  Tab nests an item, and typing `*`, `_`, `` ` `` or `~` over a selection
  wraps it. One button on the mode bar turns it off.
- Searches rendered text with `Ctrl+F`, match counts, wrapping navigation, and
  optional case sensitivity.
- Lists the document's headings in a filterable outline, and jumps to one in
  either mode.
- Reports links, images and `#anchors` that point at nothing on this machine,
  and jumps to each one. Web addresses are never checked.
- Takes you back after a jump with Alt+Left, previews a footnote when you
  point at it, and opens a shrunk image full size.
- Copies the selection or the whole document with its formatting, to paste
  into an email, Google Docs or LibreOffice.
- Optionally shows a word count and reading time.
- Opens web links in the default browser, Markdown links in xed, and asks
  before handing potentially executable local files to the desktop.
- Follows changes made by git, a terminal, another editor, or a coding agent
  without ever writing to the document buffer.
- Scales tall images and gives wide tables their own horizontal scrolling.
- Supports automatic document direction for Arabic, Hebrew, and mixed-language
  documents while keeping code left-to-right.
- Adds keyboard-accessible copy buttons to code blocks and shortcuts for mode
  switching and refresh.
- Prints the rendered document, or exports it as a PDF or a single
  self-contained web page that keeps your theme and follows the reader's
  light or dark setting.

<p align="center">
  <img src="docs/assets/preview-light.png" width="49%" alt="xedown Repository preview in the light desktop appearance">
  <img src="docs/assets/preview-dark.png" width="49%" alt="xedown Repository preview in the dark desktop appearance">
</p>

Open *View → Markdown Preview Settings* to configure themes, dimensions,
refreshing, file watching, remote images, fallback display, direction, and how
files open. Every preference is documented in
[Preferences](docs/preferences.md).

## Privacy and security

Remote images are blocked by default because a document can use even an
invisible image to disclose that it was opened. Loading one tells its host your
IP address, approximate location, time, and the requested URL.

xedown itself makes network requests only for permitted remote images. It
accepts HTTPS only, refuses credentials and non-public destinations, rechecks
redirects, applies download and decode limits, and does not give the preview
page general network access.

Read [Remote images and privacy](docs/remote-images.md) before enabling them
globally. The complete boundary, accepted residuals, and how to report a
vulnerability privately are in [SECURITY.md](SECURITY.md).

![A remote image blocked by default, with its address named and a per-tab Load button](docs/assets/remote-images-blocked.png)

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
- Keeping your place across a mode switch is matched block by block: inside
  a long paragraph, list or table the position is estimated, and a block of
  raw HTML is placed by the blocks around it. Side by side, the two panes
  are kept in step the same way, so they agree at block boundaries and are
  approximate within a block.
- Smart typing is the one way xedown writes to your document, and only as the
  direct result of a key you press. On keyboard layouts where `~` or `` ` ``
  is a dead key, typing it over a selection does not wrap the selection.
- Printouts and PDFs have no page numbers or running headers.
- A formatted copy is held by xed: once xed closes, it can be pasted only
  if a clipboard manager kept it.
- The broken-link report checks local files and in-page anchors only. A link
  to a web page, or to an anchor inside another file, is never checked.
- An exported web page carries local images inside it. An image from the web
  is kept as its address only when remote images are allowed for that
  document, and then whoever opens the file loads it from its host;
  otherwise the file shows the same "not loaded" placeholder as the preview.
  Links to other local files stay relative, as you wrote them.
- Rendering runs on xed's main thread. Large-document guards reduce automatic
  work, but a requested render can still pause the editor.
- Preview can follow a disk change while xed's source buffer waits for you to
  accept its Reload prompt.
- File watching does not follow a document opened through a symbolic link and
  may miss remote writes on NFS or SMB storage.
- xed 3.8.9 can intermittently crash after a tab is moved between windows,
  including when xedown is not installed.
- Screen-reader behavior has been measured narrowly with Orca 46.1 on one X11
  system. This is evidence for specific interactions, not a claim of general
  screen-reader support; keyboard scrolling of the preview is known to be
  silent. See [Accessibility](docs/accessibility.md).

See [Known issues](docs/known-issues.md),
[Markdown compatibility](docs/markdown-compatibility.md), and
[Troubleshooting](docs/troubleshooting.md) for details and workarounds.

## Frequently asked questions

### Is there a Markdown preview plugin for xed?

Yes. xedown adds an in-tab Markdown preview to xed, the default text editor in
Linux Mint. Use the **Preview | Markdown | Split** bar or keyboard shortcuts to move
between the rendered document and its editable Markdown source.

### Can I preview Markdown in xed without opening a browser?

Yes. xedown renders the preview inside the same xed tab. Web links still open
in your default browser when you choose them, while links to Markdown files can
open directly in xed.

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
  [Markdown compatibility](docs/markdown-compatibility.md)
- [Complete documentation index](docs/index.md)

## Contributing

Bug reports, compatibility results, documentation improvements, and code
contributions are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md). Report
security vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
