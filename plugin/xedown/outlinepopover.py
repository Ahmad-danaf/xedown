"""The outline: a filterable list of the document's headings, under the mode bar.

Host-bound. What counts as a heading, how deep each one sits, which one the
reader is in and what a filter matches are all `outline.py`'s; this module
only shows them and says which one was chosen.
"""

from typing import ClassVar

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")

from gi.repository import Gdk, GLib, GObject, Gtk, Pango

from . import a11y, outline

_STYLE = b"""
.xedown-outline {
  padding: 0;
}
.xedown-outline entry {
  margin: 8px 8px 6px;
}
.xedown-outline list {
  background: transparent;
}
.xedown-outline row {
  padding: 5px 14px 5px 0;
  border-radius: 6px;
  margin: 0 6px;
}
.xedown-outline row:last-child {
  margin-bottom: 6px;
}
.xedown-outline .xedown-outline-top {
  font-weight: 600;
}
.xedown-outline .xedown-outline-deep {
  color: alpha(currentColor, 0.72);
}
.xedown-outline .xedown-outline-empty {
  color: alpha(currentColor, 0.6);
  padding: 4px 16px 14px;
}
"""

# Indent per level of depth, and the most the list will indent: past four
# steps the structure is still visible and the text keeps its room.
_INDENT_PX = 16
_MAX_DEPTH = 4
_LEAD_PX = 12
_WIDTH_PX = 340
_MAX_HEIGHT_PX = 460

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


class OutlinePopover(Gtk.Popover):
    """Emits `heading-activated(index)` with the chosen heading's position."""

    __gtype_name__ = "XedownOutlinePopover"

    __gsignals__: ClassVar = {
        "heading-activated": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }

    def __init__(self, relative_to):
        super().__init__()
        _ensure_provider()
        self.set_relative_to(relative_to)
        self.set_position(Gtk.PositionType.BOTTOM)
        self.get_style_context().add_class("xedown-outline")
        self._headings = []

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.set_size_request(_WIDTH_PX, -1)

        self._entry = Gtk.SearchEntry()
        self._entry.set_placeholder_text("Filter headings")
        self._name(self._entry, a11y.NAMES["outline_filter"])
        self._entry.connect("search-changed", self._on_filter_changed)
        self._entry.connect("activate", self._on_entry_activate)
        self._entry.connect("stop-search", lambda _entry: self.popdown())
        self._entry.connect("key-press-event", self._on_entry_key)
        box.pack_start(self._entry, False, False, 0)

        self._list = Gtk.ListBox()
        self._list.set_selection_mode(Gtk.SelectionMode.BROWSE)
        self._list.set_activate_on_single_click(True)
        self._list.set_filter_func(self._filter)
        self._list.connect("row-activated", self._on_row_activated)
        self._name(self._list, a11y.NAMES["outline"])

        self._scroller = Gtk.ScrolledWindow()
        self._scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._scroller.set_propagate_natural_height(True)
        self._scroller.set_max_content_height(_MAX_HEIGHT_PX)
        self._scroller.add(self._list)
        box.pack_start(self._scroller, True, True, 0)

        self._empty = Gtk.Label(xalign=0)
        self._empty.get_style_context().add_class("xedown-outline-empty")
        self._empty.set_no_show_all(True)
        box.pack_start(self._empty, False, False, 0)

        box.show_all()
        self.add(box)

    @staticmethod
    def _name(widget, name):
        accessible = widget.get_accessible()
        if accessible is not None:
            accessible.set_name(name)

    def show_headings(self, headings, current):
        """Fill the list, select the reader's section and pop up."""
        for row in self._list.get_children():
            self._list.remove(row)
        self._headings = list(headings)
        for heading, depth in zip(self._headings, outline.depths(self._headings)):
            self._list.add(self._make_row(heading, depth))
        self._list.show_all()
        self._entry.set_text("")
        self._update_empty()
        self.popup()
        self._entry.grab_focus()
        if current is not None:
            row = self._list.get_row_at_index(current)
            if row is not None:
                self._list.select_row(row)
                # After the popover has its size, or there is nothing yet to
                # scroll within.
                GLib.idle_add(self._scroll_to_row, row)

    def _make_row(self, heading, depth):
        label = Gtk.Label(label=heading.text, xalign=0)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_max_width_chars(48)
        label.set_margin_start(_LEAD_PX + _INDENT_PX * min(depth, _MAX_DEPTH))
        style = label.get_style_context()
        if depth == 0:
            style.add_class("xedown-outline-top")
        elif depth >= 2:
            style.add_class("xedown-outline-deep")
        row = Gtk.ListBoxRow()
        row.add(label)
        row.set_tooltip_text(heading.text)
        return row

    def _scroll_to_row(self, row):
        allocation = row.get_allocation()
        adjustment = self._scroller.get_vadjustment()
        if adjustment is not None and allocation.height > 0:
            target = allocation.y - (adjustment.get_page_size() - allocation.height) / 2
            adjustment.set_value(
                max(0, min(target, adjustment.get_upper() - adjustment.get_page_size()))
            )
        return False

    def _filter(self, row):
        index = row.get_index()
        if not 0 <= index < len(self._headings):
            return False
        return outline.matches(self._headings[index], self._entry.get_text())

    def _on_filter_changed(self, _entry):
        self._list.invalidate_filter()
        visible = [row for row in self._list.get_children() if self._filter(row)]
        selected = self._list.get_selected_row()
        if visible and (selected is None or selected not in visible):
            self._list.select_row(visible[0])
        self._update_empty(any_visible=bool(visible))

    def _update_empty(self, any_visible=None):
        if not self._headings:
            self._empty.set_text("This document has no headings.")
            self._empty.show()
            self._scroller.hide()
            return
        if any_visible is None:
            any_visible = True
        self._scroller.show()
        if any_visible:
            self._empty.hide()
        else:
            self._empty.set_text("No heading matches.")
            self._empty.show()

    def _on_entry_activate(self, _entry):
        row = self._list.get_selected_row()
        if row is not None and self._filter(row):
            self._choose(row)

    def _on_entry_key(self, _entry, event):
        """Up and Down move through the list without leaving the filter."""
        if event.keyval not in (Gdk.KEY_Down, Gdk.KEY_Up):
            return False
        visible = [row for row in self._list.get_children() if self._filter(row)]
        if not visible:
            return True
        selected = self._list.get_selected_row()
        index = visible.index(selected) if selected in visible else -1
        step = 1 if event.keyval == Gdk.KEY_Down else -1
        index = max(0, min(len(visible) - 1, index + step))
        self._list.select_row(visible[index])
        self._scroll_to_row(visible[index])
        return True

    def _on_row_activated(self, _list, row):
        self._choose(row)

    def _choose(self, row):
        index = row.get_index()
        self.popdown()
        if 0 <= index < len(self._headings):
            self.emit("heading-activated", index)
