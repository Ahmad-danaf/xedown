# Preferences

Open **Markdown Preview Settings** from either:

- *View → Markdown Preview Settings*; or
- *Preferences → Plugins → Xedown → Preferences*.

![Markdown Preview Settings showing every group: how files open, how the preview looks, how it refreshes, images and changes made outside xed, and typing in the Markdown source](assets/preferences.png)

Changes normally apply to every open xedown tab as you make them. **Default
mode** applies only when a new tab is built. **Restore defaults** asks before
returning every preference to its shipped value.

| Preference / JSON key | Choices or range | Default | What it changes |
| --- | --- | --- | --- |
| Default mode / `default_mode` | `preview`, `markdown`, `split` | `preview` | How a file not covered by remembered mode opens |
| Remember mode per file / `remember_mode_per_file` | Boolean | `true` | Reopens recent paths in the mode last used |
| Preview theme / `preview_theme` | `focused`, `repository`, `minimal`, `document` | `repository` | Complete light/dark preview design |
| Custom stylesheet / `custom_stylesheet` | File path or `null` | `null` | CSS layered over the selected theme |
| Content width / `content_width_rem` | 30–100 | `46` | Base reading-column width in rem |
| Text size / `text_size_px` | 11–48 | `16` | Base document text scale in px |
| Zoom / `preview_zoom` | 30–500 | `100` | Whole-preview zoom in percent, on top of text size |
| Text direction / `text_direction` | `auto`, `ltr`, `rtl` | `auto` | Document layout direction |
| Code-copy buttons / `code_copy_buttons` | Boolean | `true` | Copy control on fenced code blocks |
| Word count / `word_count` | Boolean | `false` | Word count and reading time on the mode bar while the preview is showing |
| Front matter / `front_matter` | `folded`, `shown`, `hidden` | `folded` | How a YAML block between `---` lines at the top of a file appears, in the preview, printing and export |
| Automatic refresh / `auto_refresh` | Boolean | `true` | Live renders while Preview is visible |
| Refresh delay / `refresh_delay_ms` | 50–2000 | `250` | Debounce in milliseconds before an automatic render |
| Remote images / `remote_images` | `never`, `https` | `never` | Whether xedown may fetch HTTPS images globally |
| Image fallback / `image_fallback` | `placeholder`, `alt`, `hidden` | `placeholder` | How any image that cannot be shown appears |
| Watch external changes / `watch_external_changes` | Boolean | `true` | Whether Preview follows writes made outside xed |
| Smart typing / `smart_typing` | Boolean | `true` | List continuation, Tab nesting and selection wrapping in the Markdown source |

Content width and text size are base values; each theme applies its own scale.
See [Preview appearance](themes.md) for theme details and custom CSS limits.

## Zoom

Zoom scales the whole preview the way a browser does: text, code, images and
the reading column together. It multiplies **Text size** rather than replacing
it. Use text size for the size you always want, and zoom for the moment you
need it bigger or smaller.

With the preview showing:

| Action | Keys or mouse |
| --- | --- |
| Zoom in | `Ctrl`+scroll up, `Ctrl+=`, `Ctrl++` or `Ctrl`+keypad `+` |
| Zoom out | `Ctrl`+scroll down, `Ctrl+-` or `Ctrl`+keypad `-` |
| Back to 100% | `Ctrl+0`, or click the percentage on the mode bar |

Each step follows Firefox's zoom ladder: 30, 50, 67, 80, 90,
100, 110, 120, 133, 150, 170, 200, 240, 300, 400 and 500%. A touchpad adds up
its small scroll movements into whole steps. One zoom level applies to every
open preview and is remembered between sessions. The mode bar shows it
whenever it is not 100%. xedown only takes the zoom keys while the preview
is showing. In Markdown mode they belong to xed: with xed's bundled **Text
Size** plugin enabled, the same keys enlarge the editor's text instead.

## Modes and refreshing

Remembered modes are keyed by file path and stored for the 200 most recently
used paths. Moving a file inside xed moves its entry; moving it elsewhere does
not. Disable **Remember mode per file** to stop reading and writing this
history without deleting it.

xedown never renders while Markdown source is the only visible surface.
Switching back to Preview, or to side by side, always renders, regardless of
**Automatic refresh**. Side by side, typing renders as it does for any change
while the preview is showing: after **Wait before updating**, when automatic
refresh is on. When it is off, the preview shows a **Refresh** button; the
same action is available with `Ctrl+Shift+R`.

Large documents can override automatic behavior for that tab. This is a
stability guard, not a preference; see [Performance](performance.md).

## Remote images and fallbacks

The global remote-image preference permits HTTPS images in every document. A
tab's **Load** button gives the same permission only to that tab until it
closes. Loading can disclose your IP address, approximate location, time, and
the requested URL to the image host. Read [Remote images and privacy](remote-images.md)
before enabling it globally.

Image fallback controls presentation only. It does not decide whether an image
is fetched. It applies equally to missing local files, unreadable images,
blocked remote images, and failed downloads.

## External changes

When the file changes on disk and the xed buffer has no unsaved edits, Preview
updates without replacing the source buffer. With unsaved edits, xedown keeps
your work and offers **Reload…**, which hands control to xed's own Revert and
confirmation flow. xedown never writes to your document on its own; the only
writes are the smart-typing edits below, made as you type.

Watching can be unsuitable on a network filesystem, and a document opened
through a symbolic link is not followed. See [Known issues](known-issues.md).

## Smart typing

On by default. Switch it from the **Smart typing** button at the right end of
the mode bar (shown in Markdown and Split modes) or in Preferences; the
setting is shared by every tab. It acts only in Markdown files.

- **Enter** on a list item starts the next one: `-`, `*` and `+` repeat,
  `1.` becomes `2.`, a task item continues as `[ ]`, and a `>` quote
  continues. Enter on an empty item ends the list. **Shift+Enter** always
  gives a plain new line.
- **Tab** on a list item nests it under the item above; **Shift+Tab** moves
  it back out.
- **Typing `*`, `_`, `` ` `` or `~` over selected text** wraps it and keeps
  it selected, so `*` twice makes it bold.

Each of these is one undo step: **Ctrl+Z** puts back exactly what was there
before the key. Nothing happens inside a fenced code block, while xed's word
completion popup is open, or right after xed's bracket completion closes a
bracket. xed already closes brackets and quotes itself, so xedown does not.

## Settings files

Preferences are stored in:

```text
~/.config/xedown/settings.json
```

or `$XDG_CONFIG_HOME/xedown/settings.json` when `XDG_CONFIG_HOME` is set. Mode
history is beside it in `modes.json`. A fresh install may have no settings file
because only changed values are written.

You may edit the JSON file by hand, but restart xed afterward. Choice values
ignore case and surrounding whitespace; numbers are clamped to their supported
range; wrong types use the default; unknown keys are preserved. `~` is not
expanded in a stylesheet path.

A corrupt or unreadable settings file is moved to `settings.json.corrupt` when
possible and defaults are used. A write failure leaves the new value active for
the current session but it will not survive restart.

Pre-1.0 files that used `remote_images` for the fallback display are migrated
in memory. An explicit `image_fallback` value wins.
