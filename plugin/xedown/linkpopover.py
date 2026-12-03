"""The broken-link report's list, under the mode bar's chip.

Host-bound. What is broken, and how each finding is described, is
`linkcheck.py`'s; this module only shows the findings and says which one was
chosen.
"""

from typing import ClassVar

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")

from gi.repository import Gdk, GObject, Gtk, Pango

from . import a11y, linkcheck

_STYLE = b"""
.xedown-broken-links {
  padding: 0;
}
.xedown-broken-links list {
  background: transparent;
}
.xedown-broken-links row {
  padding: 6px 14px;
  border-radius: 6px;
  margin: 0 6px;
}
.xedown-broken-links row:first-child {
  margin-top: 6px;
}
.xedown-broken-links row:last-child {
  margin-bottom: 6px;
}
.xedown-broken-links .xedown-broken-kind {
  font-size: smaller;
  color: alpha(currentColor, 0.65);
}
"""

# What each kind of finding is, in the reader's words.
KIND_WORDS = {
    linkcheck.LINK: "Missing file",
    linkcheck.IMAGE: "Missing image",
    linkcheck.ANCHOR: "No such heading or anchor",
}

_WIDTH_PX = 380
_MAX_HEIGHT_PX = 420

_provider_installed = False


def _ensure_provider():
    global _provider_installed
    if _provider_installed:
        return
    _provider_installed = True
    screen = Gdk.Screen.get_default()
    if screen is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_data(_STYLE)
    Gtk.StyleContext.add_provider_for_screen(
        screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )


class BrokenLinksPopover(Gtk.Popover):
    """Emits `link-activated(index)` with the chosen finding's position."""

    __gtype_name__ = "XedownBrokenLinksPopover"

    __gsignals__: ClassVar = {
        "link-activated": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }

    def __init__(self, relative_to):
        super().__init__()
        _ensure_provider()
        self.set_relative_to(relative_to)
        self.set_position(Gtk.PositionType.BOTTOM)
        self.get_style_context().add_class("xedown-broken-links")
        self._count = 0

        self._list = Gtk.ListBox()
        self._list.set_selection_mode(Gtk.SelectionMode.BROWSE)
        self._list.set_activate_on_single_click(True)
        self._list.connect("row-activated", self._on_row_activated)
        self._name(self._list, a11y.NAMES["broken_links_list"])

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_max_content_height(_MAX_HEIGHT_PX)
        scroller.set_size_request(_WIDTH_PX, -1)
        scroller.add(self._list)
        scroller.show_all()
        self.add(scroller)

    @staticmethod
    def _name(widget, name):
        accessible = widget.get_accessible()
        if accessible is not None:
            accessible.set_name(name)

    def show_findings(self, findings):
        """Fill the list with `findings` and pop up, the first one chosen."""
        for row in self._list.get_children():
            self._list.remove(row)
        self._count = len(findings)
        for broken in findings:
            self._list.add(self._make_row(broken))
        self._list.show_all()
        self.popup()
        first = self._list.get_row_at_index(0)
        if first is not None:
            self._list.select_row(first)
            first.grab_focus()

    @staticmethod
    def _make_row(broken):
        text = linkcheck.describe(broken)
        main = Gtk.Label(label=text, xalign=0)
        main.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        main.set_max_width_chars(52)
        kind = Gtk.Label(label=KIND_WORDS.get(broken.kind, ""), xalign=0)
        kind.get_style_context().add_class("xedown-broken-kind")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.pack_start(main, False, False, 0)
        box.pack_start(kind, False, False, 0)
        row = Gtk.ListBoxRow()
        row.add(box)
        # No name of its own: a row is read out from its two labels.
        row.set_tooltip_text(text)
        return row

    def _on_row_activated(self, _list, row):
        index = row.get_index()
        self.popdown()
        if 0 <= index < self._count:
            self.emit("link-activated", index)
