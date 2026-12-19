"""Screen helpers for capture.sh. Run with the system python3 (needs gi and PIL)."""

import sys

import gi

gi.require_version("Gdk", "3.0")
from gi.repository import Gdk
from PIL import Image


def grab(out, box=None):
    root = Gdk.get_default_root_window()
    x, y, w, h = box or (0, 0, root.get_width(), root.get_height())
    Gdk.pixbuf_get_from_window(root, x, y, w, h).savev(out, "png", [], [])


def window_box(path):
    """The bounding box of everything that is not the black root window."""
    im = Image.open(path).convert("RGB")
    w, h = im.size
    ys = [y for y in range(h) if im.getpixel((w // 2, y)) != (0, 0, 0)]
    xs = [x for x in range(w) if im.getpixel((x, h // 2)) != (0, 0, 0)]
    return xs[0], ys[0], xs[-1] + 1 - xs[0], ys[-1] + 1 - ys[0]


def finish(path, height=None):
    """Make the frame's rounded top corners transparent; optionally crop."""
    im = Image.open(path).convert("RGBA")
    if height:
        im = im.crop((0, 0, im.width, height))
    px = im.load()
    for y in range(14):
        for x in [*range(14), *range(im.width - 14, im.width)]:
            if sum(px[x, y][:3]) < 30:
                px[x, y] = (0, 0, 0, 0)
    im.save(path, optimize=True)


if __name__ == "__main__":
    command, out, *rest = sys.argv[1:]
    if command == "window":  # the framed window alone, cropped to `rest[0]` px
        grab(out)
        grab(out, window_box(out))
        finish(out, int(rest[0]) if rest else None)
    elif command == "box":  # print x y w h of the window
        grab(out)
        print(*window_box(out))
    elif command == "region":  # x y w h
        grab(out, tuple(map(int, rest)))
        finish(out)
