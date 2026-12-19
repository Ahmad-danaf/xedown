# README and docs media

Real captures of xed 3.8.9 running this repository's xedown on Linux Mint
22.3 (X11), in the Mint-Y and Mint-Y-Dark themes. Do not replace them with
mockups or generated UI.

## Files

| File | Shows | Used in |
| --- | --- | --- |
| `xedown-demo.gif` | Split view: Enter continues a task list, Tab nests an item, `**` bolds a selected word, and the preview follows each key | README (top) |
| `outline.png` | The Outline popover on a document with nested headings, and the broken-link chip | README |
| `broken-links.png` | The broken-link list opened from the chip | README |
| `preview-light.png`, `preview-dark.png` | The same document in the light and dark desktop appearance | README |
| `remote-images-blocked.png` | A blocked remote image's placeholder and the mode bar's Load button | README |
| `preferences.png` | The whole Markdown Preview Settings window | `docs/preferences.md` |

## Recapturing

```bash
scripts/capture-media/capture.sh            # writes into docs/assets/
scripts/capture-media/capture.sh /tmp/out   # or anywhere else, to compare first
```

The script runs real xed with the working tree's xedown on a nested X display
(Xephyr and metacity), with a throwaway home folder, dconf database, GTK
settings and xedown settings, so it never touches your desktop, your xed
settings or your installed plugin. The demo documents are in
`scripts/capture-media/doc/`. It needs Xephyr, metacity, xdotool,
dbus-run-session, ffmpeg with x11grab, and the system `python3` with `gi` and
PIL. A run takes about three minutes.

Clicks are aimed at fixed positions in a 1200×720 window. After a change to
the mode bar, the tab strip or the demo documents, check every image before
committing it.

## Rules

- No usernames, real home paths, notifications or personal documents. The
  script uses a fake home, so window titles read `~/Projects/garden-monitor`.
- Keep the **Preview | Markdown | Split** bar visible in workflow images.
- Native scale, no upscaling; PNGs are saved optimized.
- Give every image meaningful alt text where it is used.
