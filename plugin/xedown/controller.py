"""Orchestrates one tab: mode bar, preview, scroll memory, refresh, teardown."""

import functools
import os
import weakref

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("Xed", "1.0")

from gi.repository import Gdk, GLib, Gtk, Xed

from . import (
    a11y,
    direction,
    diskstate,
    errors,
    export,
    exporter,
    images,
    imagescheme,
    modestore,
    outline,
    perflimits,
    readingstats,
    remoteimages,
    renderer,
    settings,
    smarttyping,
    sourcesync,
    splitview,
    stylesheets,
    stylewatcher,
    zoom,
)
from .appearance import AppearanceWatcher
from .document_state import (
    DocumentState,
    Mode,
    is_markdown_path,
    mode_from_setting,
    shows_preview,
    toggled,
)
from .filewatch import FileWatch
from .linkpopover import BrokenLinksPopover
from .links import LinkAction, classify_link
from .modebar import ModeBar
from .outlinepopover import OutlinePopover
from .preview import PreviewView
from .search import SearchSession
from .searchbar import SearchBar

# xed's own Revert command, looked up by the name it is registered under
# rather than by its menu path: the path is UI XML a future xed is free to
# rearrange, while the name is what the command *is*.
REVERT_ACTION = "FileRevert"
EXTERNAL_CHANGE_MESSAGE = (
    "This file changed on disk. Your unsaved edits are still showing."
)
# The ellipsis is honest rather than decorative: xed's own confirmation
# dialog follows, and that dialog -- not xedown -- is what discards the
# user's work.
RELOAD_LABEL = "Reload…"

# So the last controller out can release the image-fetch thread pool
# `imagescheme` holds on everyone's behalf; nothing else in the plugin is
# positioned to stop workers still dialling hosts for tabs that are gone.
# Weak, so a controller that escapes teardown leaves the set anyway rather
# than leaking for the life of xed. A count, never a source of truth about
# which controller a view has.
# How long `_place_source_at_line` waits for the text view to finish a
# scroll before settling the rest of the place and the cursor anyway: twenty
# checks a frame apart, about a third of a second. A view that never reports
# arriving -- a buffer still being measured -- is settled where it stands.
_PLACE_SETTLE_TRIES = 20
_PLACE_SETTLE_INTERVAL_MS = 16

_live_controllers = weakref.WeakSet()

# The source pane's share of the width side by side. One value for the
# whole process, so every tab splits where the reader last dragged the
# divider; not a setting, so a fresh xed starts even.
_split_fraction = splitview.DEFAULT_FRACTION


def _is_escape(event):
    """Whether `event`, GTK's current event, is Escape being pressed."""
    if event is None or event.get_event_type() != Gdk.EventType.KEY_PRESS:
        return False
    ok, keyval = event.get_keyval()
    return bool(ok) and keyval == Gdk.KEY_Escape


class TabController:
    """One per view. Owns and disconnects everything it creates."""

    def __init__(self, view):
        self.view = view
        self.document = view.get_buffer()
        self.tab = Xed.Tab.get_from_document(self.document)
        self.frame = self.tab.get_children()[0] if self.tab is not None else None

        self.state = DocumentState()
        self.modebar = None
        self.searchbar = None
        self.search = SearchSession()
        self.preview = None
        self.appearance_watcher = None
        self._settings_token = None

        self._handlers = []  # (gobject, handler_id)
        self._refresh_source_id = 0
        self._built = False
        # False while an error page is loaded. `update_body` cannot reach one:
        # errors.error_page carries no preview.js, so `window.xedown` does not
        # exist in it and the script silently does nothing.
        self._page_is_document = False
        # True only when the loaded page includes mermaid.min.js and the
        # Mermaid CSP (`style-src-attr`). A body swap cannot add either.
        self._page_has_mermaid = False
        self._active = False
        self._dark = False
        self._style = None
        self._image_display = images.DISPLAY_PLACEHOLDER
        self._front_matter = None
        self._word_count = False
        self._copy_buttons = True
        self._auto_refresh = True
        self._zoom = zoom.DEFAULT
        # Set by `_apply_size_guard`. `True` until a document has been
        # measured, so nothing is withheld from a tab that has not loaded.
        self._size_allows_live_refresh = True
        self._preview_deferred = False
        # The mode the deferral stood in for -- Preview or side by side --
        # which is what "Build preview" then opens.
        self._deferred_mode = Mode.PREVIEW
        # Computed once when `_preview_deferred` is set, never re-measured:
        # `_apply_size_guard` runs on every keystroke. A label that goes stale
        # after a huge paste is accepted -- it is a hint offered once, not a
        # live readout.
        self._deferred_size_label = None
        # Whether Preview has ever shown this reader real content, which
        # `_on_document_loaded` must know before switching anyone out of
        # Preview. Set once by `_note_preview_shown` from the text actually
        # rendered. Three earlier attempts inferred it instead -- from event
        # order, from the buffer's state at one instant, from the buffer's
        # length -- and each missed a lifecycle the others caught. Ask
        # directly; do not infer.
        self._preview_has_shown_content = False
        self._refresh_delay_ms = 250
        self._text_direction = direction.AUTO
        self._ui_direction = direction.LTR
        self._stylesheet_token = None
        self._info_bar = None
        self._info_bar_action = None
        # Printing and exporting: the page and print job in flight, at most
        # one of each per tab, and the bar under the mode bar that reports
        # them. The bar is this controller's own rather than xed's tab slot,
        # so it can never replace a "changed on disk" warning.
        # The outline popover, built on first use, and the headings it is
        # showing -- with the text they were read from, so reopening it over
        # an unchanged document does not render the document again.
        self._outline_popover = None
        self._outline_headings = []
        self._outline_text = None
        # The broken-link report: what the last look found, the text it
        # looked at, and its list, built on first use.
        self._broken_links = []
        self._broken_links_shown = []
        self._broken_links_text = None
        self._broken_links_popover = None
        self._paper_page = None
        self._print_job = None
        self._export_notice = None
        self._export_working_id = None
        # The external-change bar specifically, when it is the one in the
        # tab's single slot. Tracked apart from `_info_bar` so that retiring
        # it can never destroy a link-error bar showing in its place.
        self._external_bar = None
        # The text of the file on disk, as of the last settled external
        # change that differed from the buffer -- and None at every other
        # time. `_render_text` is the only reader; see its docstring for what
        # it means, and `_on_document_saved`/`_on_document_loaded` for the two
        # events that clear it.
        self._disk_text = None
        # The buffer's text at the last save or load: the last moment xed and
        # the disk are known to have agreed. Handed to `diskstate.evaluate`
        # so xed's own write, settling after the user has typed again, is not
        # mistaken for somebody else's. Kept only while a watch runs; see
        # `_remember_synced_text`.
        self._synced_text = None
        self._watch = None
        self._watch_external = True
        # Work that arrived while xed was mid-load or mid-save, waiting for
        # the tab to go quiet again. Two flags, not one: see
        # `_run_deferred_work`. See `_tab_is_quiet` for why either defers.
        self._settle_deferred = False
        self._modified_deferred = False
        # The path this tab's remembered mode is filed under. Compared on
        # save, so a Save As moves the entry instead of stranding it.
        self._remembered_path = None
        # The last non-None widget this window's "set-focus" reported, for
        # this tab. See _on_window_set_focus: GTK commonly emits
        # "set-focus(None)" between two widgets, so only a non-None value is
        # ever remembered here -- otherwise "previous" would read None at
        # exactly the moment it matters.
        self._last_focus = None
        # The window whose "set-focus" is currently being watched, and the
        # id of that one connection. Deliberately not in `self._handlers`:
        # this connection has to MOVE with the tab, not only be torn down
        # with it. See _attach_focus_watch.
        self._focus_window = None
        self._focus_handler_id = None
        # This tab's own permission to fetch the remote images its document
        # names, granted by the reader pressing Load. Per tab and per
        # session: it survives mode switches, reloads and reverts, a tab
        # close is what ends it, and it never extends to the same file open
        # in another tab -- which is the point, since the grant is about the
        # document the reader looked at and decided to trust.
        self._remote_unblocked = False
        # An invisible buffer mark `_place_source_at_line` scrolls to. A mark
        # rather than an iter because `scroll_to_mark` waits for line heights
        # to be computed, where `scroll_to_iter` uses whatever estimate is
        # current. Created on first use, deleted in `deactivate`.
        self._place_mark = None
        # Bumped by every placement and every mode switch, so a placement
        # still settling from an earlier switch stops instead of scrolling a
        # hidden view or moving the cursor after the reader has moved on.
        self._place_generation = 0
        # Side by side: the paned holding the source frame and the preview,
        # where each came from in the tab, and which pane leads the scroll.
        self._paned = None
        self._paned_handlers = []
        self._paned_width = 0
        self._paned_applying = False
        self._split_packing = None
        self._link = splitview.ScrollLink()
        self._link_handlers = []
        self._follow_source_id = 0

    def activate(self):
        self._active = True
        _live_controllers.add(self)
        self._connect(self.document, "saved", self._on_document_saved)
        self._connect(self.document, "loaded", self._on_document_loaded)
        if self.tab is not None:
            self._connect(self.tab, "notify::state", self._on_tab_state_changed)
        GLib.idle_add(self._build_if_markdown)

    def deactivate(self):
        # Flip this first: a `_build_if_markdown` already queued via
        # GLib.idle_add (from activate(), or re-entrantly from a reload
        # handler) must see this and refuse to build after teardown.
        self._active = False
        self._cancel_refresh()
        self._stop_watch()
        self._disk_text = None
        self._settle_deferred = False
        self._modified_deferred = False
        for owner, handler_id in self._handlers:
            try:
                owner.disconnect(handler_id)
            except (TypeError, RuntimeError):
                pass
        self._handlers = []
        self._detach_focus_watch()
        self._delete_place_mark()
        # Also cleared by the line above; stated here so the guarantee that a
        # torn-down controller holds no other tab's view (and so no other
        # tab's buffer) does not depend on that call staying where it is.
        self._last_focus = None

        if self._settings_token is not None:
            settings.get_settings().disconnect(self._settings_token)
            self._settings_token = None

        if self._stylesheet_token is not None:
            stylewatcher.get_watcher().disconnect(self._stylesheet_token)
            self._stylesheet_token = None

        # The third process-wide registration this controller makes, and the
        # third that has to be given back here. Unconditional: the list
        # tolerates a callback that never listened, which is every tab that
        # was never built (`_build_if_markdown` is where it is added).
        imagescheme.forget_failure_listener(self._on_remote_image_failed)

        if self.appearance_watcher is not None:
            self.appearance_watcher.disconnect()
            self.appearance_watcher = None

        self._dismiss_info_bar()
        self._end_export()
        if self._outline_popover is not None:
            self._outline_popover.destroy()
            self._outline_popover = None
        self._outline_headings = []
        self._outline_text = None
        if self._broken_links_popover is not None:
            self._broken_links_popover.destroy()
            self._broken_links_popover = None
        self._broken_links = []
        self._broken_links_shown = []
        self._broken_links_text = None
        if self._export_notice is not None:
            self._export_notice.destroy_notice()
            self._export_notice = None

        self._cancel_follow()
        self._unlink_panes()
        self._leave_split_layout()

        if self.frame is not None:
            self.frame.set_no_show_all(False)
            self.frame.show()

        if self.preview is not None:
            self.preview.widget.set_no_show_all(False)
            self.preview.destroy()
            self.preview = None
        if self.modebar is not None:
            self.modebar.destroy()
            self.modebar = None
        if self.searchbar is not None:
            self.searchbar.destroy()
            self.searchbar = None
        self._built = False

        # Last one out, and only after the WebView above is destroyed:
        # `imagescheme.shutdown()` cancels queued fetches without answering
        # their callbacks, which is harmless only once their page is gone.
        # The emptiness test keeps a closing tab from tearing the pool out
        # from under a tab in another window.
        _live_controllers.discard(self)
        if not _live_controllers:
            imagescheme.shutdown()

    def _connect(self, owner, signal, callback):
        self._handlers.append((owner, owner.connect(signal, callback)))

    def _untrack(self, owner):
        """Drop `owner`'s entries from `self._handlers`.

        Used when something this controller connected to is destroyed
        outside of `deactivate()` (the info bar, dismissed by its own Close
        button): `destroy()` already invalidates the widget's signal
        connections, so leaving the bookkeeping entry behind would make
        `deactivate()`'s bulk disconnect try to disconnect an id that no
        longer exists.
        """
        self._handlers = [(o, h) for o, h in self._handlers if o is not owner]

    def _attach_focus_watch(self, *_args):
        """Watch the "set-focus" of the window this tab is in *right now*.

        Tracked here rather than through `_connect` because the connection
        has to MOVE with the tab: a tab dragged into another window keeps
        this controller, and a connection left on the window it came from
        would silently stop Escape closing that tab's search bar. Called
        again from `hierarchy-changed`, it is idempotent, and `_toplevel()`
        answers None mid-move, which detaches until the re-parent arrives.
        """
        window = self._toplevel()
        if window is self._focus_window:
            return
        self._detach_focus_watch()
        if window is None:
            return
        self._focus_window = window
        self._focus_handler_id = window.connect("set-focus", self._on_window_set_focus)

    def _detach_focus_watch(self):
        """Drop the "set-focus" connection, if one is live.

        Defensive about a disposed window, because this also runs during
        teardown, where disconnecting raises rather than returning quietly.
        `_last_focus` goes with it: the watch is per-tab on a window-wide
        signal, so what it holds is routinely another tab's view -- and that
        is that tab's buffer held too.
        """
        if self._focus_window is not None and self._focus_handler_id is not None:
            try:
                self._focus_window.disconnect(self._focus_handler_id)
            except (TypeError, RuntimeError):
                pass
        self._focus_window = None
        self._focus_handler_id = None
        self._last_focus = None

    @property
    def is_markdown(self):
        return is_markdown_path(self._document_path())

    @property
    def is_previewing(self):
        """The preview is on screen in this tab, alone or beside the source."""
        return (
            self._built
            and self.preview is not None
            and shows_preview(self.state.mode)
            and self.is_markdown
        )

    @property
    def _showing_preview(self):
        """The preview is on screen: Preview, or side by side."""
        return shows_preview(self.state.mode)

    def preview_has_keys(self, focus):
        """The preview is where Ctrl+C, Ctrl+F, zoom and Ctrl+P should go.

        In Preview it always is. Side by side, only while focus is in the
        preview pane or its search bar: from the source pane every key is
        xed's, exactly as in Markdown mode.
        """
        if not self.is_previewing:
            return False
        if self.state.mode is Mode.PREVIEW:
            return True
        if focus is None:
            return False
        if focus is self.preview.widget or focus.is_ancestor(self.preview.widget):
            return True
        return self.searchbar is not None and self.searchbar.contains_focus(focus)

    def _document_path(self):
        location = self.document.get_location()
        return location.get_path() if location is not None else None

    def _base_dir(self):
        path = self._document_path()
        return os.path.dirname(path) if path else None

    def _build_if_markdown(self):
        """Non-Markdown documents get no mode bar constructed at all."""
        if not self._active or self._built or not self.is_markdown or self.tab is None:
            return False

        self.appearance_watcher = AppearanceWatcher()
        self._dark = self.appearance_watcher.current_dark()
        self.appearance_watcher.connect(self._on_appearance_changed)

        store = settings.get_settings()
        # Connected before the style is built, so `current()` is the value
        # this tab renders with and the value the watcher will report from.
        self._stylesheet_token = stylewatcher.get_watcher().connect(
            self._on_user_stylesheet_changed
        )
        self._style = self._rebuilt_style(stylewatcher.get_watcher().current())
        # xed's tab width, which fenced code in the preview is drawn at. The
        # property covers both the Preferences value and a modeline.
        self._connect(self.view, "notify::tab-width", self._on_tab_width_changed)
        self._settings_token = store.connect(self._on_settings_changed)
        # `image_fallback`, not `remote_images`: the first is what to show in
        # place of an image that is not being displayed, the second is the
        # fetch policy and is read per render by `_fetch_remote`.
        self._image_display = images.coerce_display(store.get(settings.IMAGE_FALLBACK))
        self._front_matter = store.get(settings.FRONT_MATTER)
        self._word_count = bool(store.get(settings.WORD_COUNT))
        self._copy_buttons = bool(store.get(settings.CODE_COPY_BUTTONS))
        self._auto_refresh = bool(store.get(settings.AUTO_REFRESH))
        self._refresh_delay_ms = int(store.get(settings.REFRESH_DELAY_MS))
        self._text_direction = store.get(settings.TEXT_DIRECTION)
        self._watch_external = bool(store.get(settings.WATCH_EXTERNAL_CHANGES))
        self._smart_typing = bool(store.get(settings.SMART_TYPING))
        self._zoom = store.get(settings.PREVIEW_ZOOM)
        # Read once: a desktop's text direction is fixed at login, and
        # nothing in xed signals a change to it.
        self._ui_direction = (
            direction.RTL
            if Gtk.Widget.get_default_direction() == Gtk.TextDirection.RTL
            else direction.LTR
        )

        self.modebar = ModeBar()
        self.tab.pack_start(self.modebar, False, False, 0)
        self.tab.reorder_child(self.modebar, 0)
        self.modebar.show_all()
        self._connect(self.modebar, "mode-selected", self._on_mode_selected)
        self._connect(self.modebar, "refresh-requested", self._on_refresh_requested)
        self._connect(
            self.modebar, "load-images-requested", self._on_load_images_requested
        )
        self._connect(
            self.modebar, "build-preview-requested", self._on_build_preview_requested
        )
        self._connect(self.modebar, "zoom-reset-requested", self._on_zoom_reset)
        self._connect(self.modebar, "outline-requested", self._on_outline_requested)
        self._connect(
            self.modebar, "broken-links-requested", self._on_broken_links_requested
        )
        self.modebar.set_smart_typing(self._smart_typing)
        self._connect(
            self.modebar, "smart-typing-toggled", self._on_smart_typing_toggled
        )
        self._connect_smart_typing()

        # Before the WebView exists: the handler lives on the default web
        # context, and a page can ask for a `xedown-image:` URL the moment it
        # loads. `register_once` is idempotent for the life of the process.
        imagescheme.register_once()
        imagescheme.note_failure_listener(self._on_remote_image_failed)

        self.preview = PreviewView(
            on_link=self._on_link_activated,
            on_image_error=self._on_image_error,
            on_search=self._on_search_count,
            on_zoom=self.zoom_by,
            on_scroll=self._on_preview_scrolled,
        )
        self.preview.set_zoom(self._zoom)
        self.tab.pack_start(self.preview.widget, True, True, 0)

        # Packed from the trailing edge, so it sits under the preview where
        # xed's own find bar sits. The mode bar keeps the top; nothing in
        # _enforce_visibility touches the end of the box.
        self.searchbar = SearchBar()
        self.tab.pack_end(self.searchbar, False, False, 0)
        self._connect(self.searchbar, "query-changed", self._on_search_query_changed)
        self._connect(self.searchbar, "step-requested", self._on_search_step)
        self._connect(self.searchbar, "close-requested", self._on_search_close)

        self._connect(self.document, "changed", self._on_buffer_changed)
        self._connect(self.document, "modified-changed", self._on_modified_changed)

        # "hierarchy-changed" is what re-points the focus watch after a tab
        # is moved between windows; see `_attach_focus_watch`.
        self._connect(self.tab, "hierarchy-changed", self._attach_focus_watch)
        self._attach_focus_watch()

        self._built = True
        self._remembered_path = self._document_path()
        # After `_built`, because `_on_file_settled` refuses to act before it.
        if self._watch_external:
            self._start_watch()
        initial = self._initial_mode()
        char_count = self._document_char_count()
        # A document large enough that building its preview costs about a
        # second opens in Markdown mode instead, with the chip offering the
        # preview. The reader then pays that second knowingly. Only the
        # *initial* build is deferred: choosing Preview from the mode bar
        # afterwards is a request, and requests are honoured at any size.
        if shows_preview(initial) and perflimits.classify(char_count).defer_initial:
            self._preview_deferred = True
            self._deferred_mode = initial
            self._deferred_size_label = perflimits.describe_bytes(
                len(self._render_text().encode("utf-8"))
            )
            initial = Mode.SOURCE
        self._apply_size_guard()
        self.set_mode(initial, initial=True)
        return False

    def toggle(self):
        self.set_mode(toggled(self.state.mode))

    def _initial_mode(self):
        """The mode this file opens in.

        A remembered mode wins when remembering is on; otherwise the default.
        Anything unusable falls back silently: which mode a file opens in is
        not worth a dialog or a warning, so a value that cannot be determined
        is treated the same as one that was never set, rather than stopping
        the file from opening cleanly.
        """
        store = settings.get_settings()
        if store.get(settings.REMEMBER_MODE_PER_FILE):
            remembered = modestore.get_store().get(self._document_path())
            if remembered is not None:
                return remembered
        return mode_from_setting(store.get(settings.DEFAULT_MODE)) or Mode.PREVIEW

    def _remember_mode(self, mode):
        """File this tab's mode under its path, when remembering is on."""
        if not settings.get_settings().get(settings.REMEMBER_MODE_PER_FILE):
            return
        modestore.get_store().remember(self._document_path(), mode)

    def set_mode(self, mode, initial=False):
        """Show `mode`. `initial` is the build-time call, which is different.

        `initial` suppresses three things that would each be a regression on
        a file opening in Markdown mode: restoring the source scroll (which
        would apply fraction 0.0 over the position xed just restored),
        grabbing focus (xed opens several tabs at once, and grabbing focus in
        a non-current notebook page moves the window's focus off the tab the
        user is looking at), and writing to the mode store (opening a file
        must not rewrite the memory it was just read from).

        `has_focus_inside()` is read ahead of every state change that could
        move focus, because it is only meaningful *before* the switch: focus
        on a mode button is what makes Orca announce the toggle's own state
        change, and this must not speak a second time on top of it.

        The one place `_preview_deferred` is cleared, because every route
        into Preview converges here.
        """
        if not self._built:
            return
        if mode is self.state.mode and not initial:
            return
        if shows_preview(mode) and self._preview_deferred:
            self._preview_deferred = False
            # Cleared with the flag it belongs to rather than relying on
            # deferral being once-only per tab, which is an invariant two
            # files away from here.
            self._deferred_size_label = None
            self._apply_size_guard()
        announce = not initial and not self.modebar.has_focus_inside()
        # Read before anything moves: the line the reader is at in the mode
        # being left. Never on the build-time call, which has no "before".
        place = None if initial else self._current_place()
        self._remember_scroll(self.state.mode)
        leaving = self.state.mode
        self.state.mode = mode
        self._place_generation += 1
        self.modebar.set_mode(mode)
        if not initial:
            self._remember_mode(mode)

        if mode is Mode.SPLIT:
            self._show_split(place, leaving, initial)
        else:
            self._end_split()
        if mode is Mode.PREVIEW:
            self._show_preview_at(place)
            self.frame.set_no_show_all(True)
            self.frame.hide()
            # Mirror the frame: clear no-show-all before show_all(), since
            # show_all() is itself blocked by the flag while it is set.
            self.preview.widget.set_no_show_all(False)
            self.preview.widget.show_all()
            if not initial:
                # So the selection the user makes is the one copy acts on;
                # also stops Page_Down scrolling the hidden text view.
                self.preview.widget.grab_focus()
        elif mode is Mode.SOURCE:
            # Before the widgets swap, not after: the marks come out of a page
            # that is still the visible one, and a bar left open would hang
            # over an editor it does not control.
            self.close_search(focus_preview=False)
            # Without this, a bare show_all() in source mode would re-reveal
            # the WebView (packed expand=True) beside the source editor.
            self.preview.widget.set_no_show_all(True)
            self.preview.widget.hide()
            self.frame.set_no_show_all(False)
            self.frame.show()
            if not initial:
                # From side by side the source was on screen already, and
                # stays where the reader had it, cursor and all.
                if leaving is not Mode.SPLIT:
                    if place is not None:
                        self._place_source_at_line(place)
                    else:
                        self._restore_source_scroll()
                self.view.grab_focus()
        self._update_refresh_cue()
        self._update_zoom_cue()
        if announce:
            self._announce_mode(mode)

    # --- side by side ---------------------------------------------------------

    def _show_preview_at(self, place):
        """Bring the preview to `place`, rendering it first if it is stale.

        `place` is a fractional buffer line, `sourcesync.END` or None; with
        None the preview's own remembered fraction is used.
        """
        line_count = self.document.get_line_count()
        fraction = self.state.preview_scroll
        line = None
        if place is sourcesync.END:
            fraction = 1.0
        elif place is not None:
            line = (place, line_count)
        if self.state.preview_stale:
            # A full reload is async; the scroll fraction is applied by
            # PreviewView once the new page actually finishes loading.
            self._reload_preview(restore_scroll=fraction, restore_line=line)
        elif line is not None:
            self.preview.scroll_to_line(place, line_count, fraction)
        else:
            self.preview.set_scroll(fraction)

    def _show_split(self, place, leaving, initial):
        """Source and preview side by side, the preview at the source's place.

        The source leads to begin with: side by side is for writing, and
        focus goes to the source. From Preview, the source is first brought
        to the place the reader was reading, by the same route as a switch
        to Markdown mode -- which may move the cursor, and only if it would
        otherwise be off screen.
        """
        self._enter_split_layout()
        self.frame.set_no_show_all(False)
        self.frame.show()
        self.preview.widget.set_no_show_all(False)
        self.preview.widget.show_all()
        self._link.touched(splitview.SOURCE)
        self._link_panes()
        self.preview.set_follow(True)
        if place is None and leaving is Mode.SOURCE:
            place = self._source_place()
        self._show_preview_at(place)
        if not initial:
            if leaving is Mode.PREVIEW and place is not None:
                self._place_source_at_line(place)
            self.view.grab_focus()

    def _end_split(self):
        """Put the tab back as Preview and Markdown mode expect to find it."""
        self._cancel_follow()
        self._unlink_panes()
        if self.preview is not None:
            self.preview.set_follow(False)
        self._leave_split_layout()

    @staticmethod
    def _packing(box, child):
        return {
            name: box.child_get_property(child, name)
            for name in ("expand", "fill", "padding", "pack-type")
        }

    def _enter_split_layout(self):
        """Move the source frame and the preview into one `Gtk.Paned`.

        Built on the first switch into side by side, not at build time, so a
        tab that never splits keeps exactly the widget tree xed gave it. The
        paned takes the preview's slot in the tab; each child's packing is
        recorded so `_leave_split_layout` can put it back as it was.
        """
        if self._paned is not None or self.tab is None:
            return
        tab, frame, web = self.tab, self.frame, self.preview.widget
        # The box's own `position`, not an index into `get_children()`: that
        # list gives end-packed children in reverse, and `reorder_child`
        # counts the other way -- restoring by it put the frame back on the
        # wrong side of the search bar.
        self._split_packing = [
            (
                child,
                tab.child_get_property(child, "position"),
                self._packing(tab, child),
            )
            for child in (frame, web)
        ]
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_wide_handle(True)
        tab.remove(frame)
        tab.remove(web)
        # Resizable, never shrunk below what each pane asks for.
        paned.pack1(frame, True, False)
        paned.pack2(web, True, False)
        tab.pack_start(paned, True, True, 0)
        tab.reorder_child(paned, min(index for _c, index, _p in self._split_packing))
        self._paned = paned
        self._paned_width = 0
        self._paned_handlers = [
            paned.connect("size-allocate", self._on_paned_allocated),
            paned.connect("notify::position", self._on_paned_moved),
        ]
        paned.show()
        if self.modebar is not None:
            tab.reorder_child(self.modebar, 0)

    def _leave_split_layout(self):
        """Take the paned apart and put each child back where it was."""
        paned, self._paned = self._paned, None
        if paned is None:
            return
        for handler_id in self._paned_handlers:
            try:
                paned.disconnect(handler_id)
            except (TypeError, RuntimeError):
                pass
        self._paned_handlers = []
        packing, self._split_packing = self._split_packing or [], None
        for child, _index, _props in packing:
            if child.get_parent() is paned:
                paned.remove(child)
        tab = self.tab
        if tab is not None and paned.get_parent() is tab:
            tab.remove(paned)
        paned.destroy()
        if tab is None:
            return
        for child, index, props in sorted(packing, key=lambda item: item[1]):
            if child.get_parent() is not None:
                continue
            if props["pack-type"] == Gtk.PackType.END:
                tab.pack_end(child, props["expand"], props["fill"], props["padding"])
            else:
                tab.pack_start(child, props["expand"], props["fill"], props["padding"])
            tab.reorder_child(child, index)
        if self.modebar is not None:
            tab.reorder_child(self.modebar, 0)

    def _on_paned_allocated(self, paned, allocation):
        """Hold the reader's share of the width as the tab is resized."""
        width = allocation.width
        if width <= 0 or width == self._paned_width:
            return
        self._paned_width = width

        def apply():
            if self._paned is not paned:
                return False
            self._paned_applying = True
            paned.set_position(splitview.position_for(width, _split_fraction))
            self._paned_applying = False
            return False

        # Not from inside the allocation itself: moving the divider queues
        # another one.
        GLib.idle_add(apply)

    def _on_paned_moved(self, paned, _pspec):
        """The reader dragged the divider: remember the share for every tab."""
        global _split_fraction
        if self._paned_applying or self._paned is not paned:
            return
        # A resize moves the divider too, from inside the allocation and
        # before `_on_paned_allocated` has seen the new width: that is GTK
        # keeping pixels, not the reader choosing a share.
        if paned.get_allocated_width() != self._paned_width:
            return
        fraction = splitview.fraction_for(paned.get_position(), self._paned_width)
        if fraction is not None:
            _split_fraction = fraction

    def _link_panes(self):
        """Watch both panes for the reader's input and the source for scrolling.

        Input decides which pane leads; only the leader's scrolling moves
        the other. The preview's scrolling arrives as page messages, through
        `PreviewView.on_scroll`, which is set for the life of the preview.
        """
        if self._link_handlers:
            return
        touched_source = self._touched(splitview.SOURCE)
        touched_preview = self._touched(splitview.PREVIEW)
        targets = [
            (
                self.view,
                ("scroll-event", "button-press-event", "key-press-event"),
                touched_source,
            ),
            (
                self.preview.widget,
                ("scroll-event", "button-press-event", "key-press-event"),
                touched_preview,
            ),
        ]
        scroller = self.view.get_parent()
        if isinstance(scroller, Gtk.ScrolledWindow):
            targets.append((scroller, ("scroll-event",), touched_source))
            bar = scroller.get_vscrollbar()
            if bar is not None:
                targets.append((bar, ("button-press-event",), touched_source))
        for widget, signals, handler in targets:
            for signal in signals:
                self._link_handlers.append((widget, widget.connect(signal, handler)))
        adjustment = self._source_adjustment()
        if adjustment is not None:
            self._link_handlers.append(
                (
                    adjustment,
                    adjustment.connect("value-changed", self._on_source_scrolled),
                )
            )

    def _unlink_panes(self):
        for owner, handler_id in self._link_handlers:
            try:
                owner.disconnect(handler_id)
            except (TypeError, RuntimeError):
                pass
        self._link_handlers = []

    # --- smart typing ----------------------------------------------------------
    #
    # The only writes xedown makes to the buffer, and only as the direct
    # answer to a key just pressed in the source view. `smarttyping` decides;
    # this applies the edit as one user action, so one Ctrl+Z undoes the
    # whole keypress. Every guard below falls through to xed's own handling.

    _SMART_BLOCKING_MODIFIERS = (
        Gdk.ModifierType.CONTROL_MASK
        | Gdk.ModifierType.MOD1_MASK
        | Gdk.ModifierType.SUPER_MASK
        | Gdk.ModifierType.META_MASK
    )

    # What bracketcompletion counts as a key that leaves its state alone.
    _BRACKET_IGNORED_MODIFIERS = (
        Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK
    )

    def _connect_smart_typing(self):
        self._completion_showing = False
        self._preedit = False
        self._auto_pair = smarttyping.AutoPairWatch()
        self._connect(self.view, "key-press-event", self._on_source_key_press)
        self._connect(self.view, "preedit-changed", self._on_source_preedit)
        completion = self.view.get_completion()
        if completion is not None:
            # xed's word completion accepts with Enter and Tab; a list must
            # not continue underneath its popup.
            self._connect(completion, "show", self._on_completion_shown)
            self._connect(completion, "hide", self._on_completion_hidden)

    def _on_smart_typing_toggled(self, _modebar, active):
        settings.get_settings().set(settings.SMART_TYPING, bool(active))

    def _on_source_preedit(self, _view, text):
        self._preedit = bool(text)

    def _on_completion_shown(self, *_args):
        self._completion_showing = True

    def _on_completion_hidden(self, *_args):
        self._completion_showing = False

    def _on_source_key_press(self, view, event):
        # Fed every key before any guard, so the mirror of bracketcompletion's
        # state stays current even while smart typing is off.
        bracket_pending = self._auto_pair_closed()
        codepoint = Gdk.keyval_to_unicode(event.keyval)
        buffer = self.document
        self._auto_pair.key(
            chr(codepoint) if codepoint else None,
            bool(event.state & self._BRACKET_IGNORED_MODIFIERS),
            buffer.get_iter_at_mark(buffer.get_insert()).get_offset(),
        )
        if (
            bracket_pending
            or not self._smart_typing
            or self._completion_showing
            or self._preedit
            or not self.is_markdown
            or not view.get_editable()
            or not view.has_focus()
            or event.state & self._SMART_BLOCKING_MODIFIERS
        ):
            return False
        decided = self._smart_edit(event)
        if decided is None or decided[1] is None:
            return False
        line, edit = decided
        self._apply_smart_edit(line, edit)
        # A consumed key never reaches the split view's own key watch, and
        # typing in the source is what makes the source lead.
        if self._link_handlers:
            self._link.touched(splitview.SOURCE)
        return True

    def _auto_pair_closed(self):
        offset = self._auto_pair.offset
        if offset is None:
            return False
        buffer = self.document
        start = buffer.get_iter_at_offset(offset)
        end = buffer.get_iter_at_offset(offset + 2)
        return self._auto_pair.closed_at(buffer.get_text(start, end, True))

    def _smart_edit(self, event):
        """`(line number, Edit or None)` for this key, or None if it is not ours."""
        buffer = self.document
        keyval = event.keyval
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        has_selection = buffer.get_has_selection()
        insert = buffer.get_iter_at_mark(buffer.get_insert())
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if shift or has_selection:
                return None
            line, col = self._smart_line_text(insert), insert.get_line_offset()
            above = functools.partial(self._smart_lines_above, insert)
            return insert.get_line(), smarttyping.enter(line, col, above)
        if keyval in (Gdk.KEY_Tab, Gdk.KEY_KP_Tab, Gdk.KEY_ISO_Left_Tab):
            if has_selection:
                return None
            outdent = shift or keyval == Gdk.KEY_ISO_Left_Tab
            line, col = self._smart_line_text(insert), insert.get_line_offset()
            above = functools.partial(self._smart_lines_above, insert)
            return insert.get_line(), smarttyping.tab(line, col, above, outdent)
        codepoint = Gdk.keyval_to_unicode(keyval)
        if has_selection and codepoint and chr(codepoint) in smarttyping.WRAP_CHARS:
            start, end = buffer.get_selection_bounds()
            if start.get_line() != end.get_line():
                return None
            return start.get_line(), smarttyping.wrap(
                chr(codepoint),
                self._smart_line_text(start),
                start.get_line_offset(),
                end.get_line_offset(),
                functools.partial(self._smart_lines_above, start),
            )
        return None

    def _smart_line_text(self, where):
        start = where.copy()
        start.set_line_offset(0)
        end = where.copy()
        if not end.ends_line():
            end.forward_to_line_end()
        return self.document.get_text(start, end, True)

    def _smart_lines_above(self, where):
        """Every line above `where`'s line; nothing below it is copied."""
        start = where.copy()
        start.set_line_offset(0)
        text = self.document.get_text(self.document.get_start_iter(), start, True)
        return text.split("\n")[:-1]

    def _apply_smart_edit(self, line, edit):
        buffer = self.document
        buffer.begin_user_action()
        try:
            if edit.end > edit.start:
                buffer.delete(
                    buffer.get_iter_at_line_offset(line, edit.start),
                    buffer.get_iter_at_line_offset(line, edit.end),
                )
            if edit.text:
                buffer.insert(
                    buffer.get_iter_at_line_offset(line, edit.start), edit.text
                )
        finally:
            buffer.end_user_action()

        def at(offset):
            where = buffer.get_iter_at_line(line)
            where.forward_chars(offset)
            return where

        if edit.selection is not None:
            buffer.select_range(at(edit.selection[1]), at(edit.selection[0]))
        else:
            buffer.place_cursor(at(edit.cursor))
        self.view.scroll_mark_onscreen(buffer.get_insert())

    def _touched(self, pane):
        def handler(*_args):
            self._link.touched(pane)
            return False

        return handler

    def _source_place(self):
        """The source view's place: its top line, or END at the bottom."""
        adjustment = self._source_adjustment()
        if adjustment is not None and sourcesync.at_end(
            adjustment.get_value(), adjustment.get_upper(), adjustment.get_page_size()
        ):
            return sourcesync.END
        return self._source_top_line()

    def _on_source_scrolled(self, _adjustment):
        if self.state.mode is not Mode.SPLIT or not self._link.leads(splitview.SOURCE):
            return
        # At most once a frame: a scrollbar drag moves the adjustment far
        # more often than the preview can be repainted.
        if not self._follow_source_id:
            self._follow_source_id = GLib.timeout_add(16, self._follow_source)

    def _follow_source(self):
        """Move the preview to the source pane's place."""
        self._follow_source_id = 0
        if not self._built or self.state.mode is not Mode.SPLIT or self.preview is None:
            return False
        place = self._source_place()
        if place is sourcesync.END:
            self.preview.set_scroll(1.0)
        elif place is not None:
            self.preview.scroll_to_line(
                place, self.document.get_line_count(), self.preview.last_scroll
            )
        return False

    def _cancel_follow(self):
        if self._follow_source_id:
            GLib.source_remove(self._follow_source_id)
            self._follow_source_id = 0

    def _on_preview_scrolled(self):
        """The page reported a scroll: move the source, if the preview leads.

        The source is scrolled and nothing else -- the cursor stays where the
        reader left it, as it does when they scroll the source themselves.
        """
        if (
            not self._built
            or self.state.mode is not Mode.SPLIT
            or not self._link.leads(splitview.PREVIEW)
        ):
            return
        adjustment = self._source_adjustment()
        if adjustment is None:
            return
        upper, page = adjustment.get_upper(), adjustment.get_page_size()
        limit = max(0.0, upper - page)
        place = sourcesync.anchor_to_place(
            self.preview.last_anchor, self.document.get_line_count()
        )
        if place is sourcesync.END:
            target = limit
        elif place is not None:
            line, within = sourcesync.split_line(place, self.document.get_line_count())
            line_y, height = self.view.get_line_yrange(
                self.document.get_iter_at_line(line)
            )
            target = line_y + within * height
        else:
            # No line tags to go by: keep the two at the same fraction.
            target = limit * self.preview.last_scroll
        adjustment.set_value(min(max(target, 0.0), limit))

    def _announce_mode(self, mode):
        """Tell a screen reader which mode is now showing.

        The text comes from `a11y.NAMES`, never a literal: `test_a11y.py`'s
        `test_every_accessible_name_in_the_host_modules_comes_from_names`
        exists specifically to catch an inlined string here.
        """
        key = a11y.mode_announcement_name(mode)
        if key is not None and self.modebar is not None:
            self.modebar.announce(a11y.NAMES[key])

    def zoom_by(self, steps):
        """Zoom every preview `steps` rungs in (out when negative).

        Acts only while this tab's preview is the surface being looked at,
        which is the only time Ctrl+wheel or Ctrl+= reach it anyway. The
        level is a setting, not a property of this tab: storing it is what
        broadcasts it to every open preview, and `_on_settings_changed`
        applies it here like anywhere else.
        """
        if not self.is_previewing:
            return
        self._set_zoom(zoom.step(self._zoom, steps))

    def reset_zoom(self):
        """Put every preview back to 100%."""
        if not self.is_previewing:
            return
        self._set_zoom(zoom.DEFAULT)

    def _set_zoom(self, level):
        if settings.get_settings().set(settings.PREVIEW_ZOOM, level):
            # Only from the tab the reader is zooming in: every other tab
            # changes silently, as it does for any other setting. Nothing is
            # said at either end of the ladder, where nothing changed.
            self.modebar.announce(f"{a11y.NAMES['prefs_zoom']} {zoom.describe(level)}")

    def _on_zoom_reset(self, _bar):
        self.reset_zoom()

    def _apply_zoom(self, keep_place=True):
        """Give the WebView the stored zoom, keeping the reader's place.

        WebKit rescales the scroll offset itself, but not exactly: measured
        on showcase.md, a page scrolled halfway sat at 44% after zooming to
        200%. Putting the fraction back holds it at 50%.
        """
        if self.preview is None:
            return
        if keep_place and self.is_previewing:
            fraction = self.preview.last_scroll
            self.preview.set_zoom(self._zoom)
            self.preview.set_scroll(fraction)
        else:
            self.preview.set_zoom(self._zoom)
        self._update_zoom_cue()

    def _update_zoom_cue(self):
        """The mode bar's zoom chip, which only means anything in Preview."""
        if self.modebar is not None:
            self.modebar.set_zoom(self._zoom if self.is_previewing else None)

    def refresh_now(self):
        """Re-render the preview from the document as it is now.

        Nothing to do in Markdown mode: the preview is already stale and
        switching to it renders. Rendering into a hidden WebView would be
        exactly the eager, unseen work turning `auto_refresh` off avoids.
        """
        if not self._built or not self._showing_preview:
            return
        # Refresh means "try again", including images that did not arrive:
        # the fetcher caches failures so a 250ms re-render does not re-dial a
        # dead host, and this is one of the moments a reader says to forget
        # them. Asked only of a fetching tab, so a blocked one does not build
        # a thread pool just to be told nothing can change.
        if self._fetch_remote():
            imagescheme.get_fetcher().invalidate_failures()
        self._cancel_refresh()
        self._refresh_body_now()

    def _update_refresh_cue(self):
        """Keep the bar's refresh control telling the truth.

        Visible only where clicking it would do something: `refresh_now`
        is a no-op outside Preview mode (typing in Markdown mode already
        leaves the preview stale, and switching back is what renders it),
        so a control that appeared there anyway would sit stale-marked and
        unresponsive for as long as the user kept editing.
        """
        if self.modebar is None:
            return
        self.modebar.set_refresh_visible(
            not self._live_refresh_allowed() and self._showing_preview
        )
        self.modebar.set_stale(self.state.preview_stale)

    def _document_char_count(self):
        """How long the document is, without copying it.

        `get_char_count` is O(1) where `_render_text()` copies the whole
        buffer, and this runs on every keystroke: fetching a megabyte per
        keypress to decide whether a megabyte is too big would be its own
        performance bug, inside the guard meant to prevent one. Answers 0
        during teardown, which `perflimits.classify` treats as unconstrained.
        """
        try:
            return int(self.document.get_char_count())
        except Exception:  # noqa: BLE001 - a guard must not raise into a render
            return 0

    def _apply_size_guard(self):
        """Ask `perflimits` about the document as it stands, and show the chip.

        Runs on every buffer change too, because a document can cross the
        live-refresh threshold by being typed into: the guard is about the
        text right now, not the file that was opened. Only
        `decision.live_refresh` is acted on here; `defer_initial` matters
        only where a mode is still being chosen.

        This is the per-keystroke path, so it must never touch the buffer:
        the chip's label is read from `_deferred_size_label`, never
        recomputed.
        """
        decision = perflimits.classify(self._document_char_count())
        self._size_allows_live_refresh = decision.live_refresh
        if self.modebar is not None:
            self.modebar.set_large_document(
                self._deferred_size_label if self._preview_deferred else None
            )
        return decision

    def _live_refresh_allowed(self):
        """Both the reader's preference and the size guard must agree.

        The guard overrides `AUTO_REFRESH` rather than consulting it: a
        reader who turned live refresh on expressed a preference about
        ordinary documents, not a request to freeze the editor on a large
        one. Derived and per-tab, so nothing is written to the settings
        store and the next small document refreshes as configured.
        """
        return self._auto_refresh and self._size_allows_live_refresh

    def _note_preview_shown(self, text):
        """Record that Preview has now shown the reader real content.

        `text` is the text the caller just rendered, handed in rather than
        re-derived, and that is the whole point of the argument: the buffer
        is not that text. `_render_text` returns `_disk_text` whenever the
        buffer is clean and the file has moved on, so a reader can be looking
        at 300k characters that `get_char_count` truthfully reports as zero.
        Asking the buffer here left the flag False over exactly that preview,
        and the reader's next Reload then read as "never showed anything" and
        switched them out of Preview.

        An empty string sets nothing: a blank page is not a preview.
        """
        if text and self._showing_preview:
            self._preview_has_shown_content = True

    def _on_refresh_requested(self, _bar):
        self.refresh_now()

    def _current_preview_scroll(self):
        """The scroll fraction to preserve across a reload while previewing.

        Distinct from `self.state.preview_scroll`, which is only updated on
        a mode switch away from preview — a reload triggered *while already
        in preview mode* (external reload, theme change, a render retry)
        needs the live position instead.
        """
        return (
            self.preview.last_scroll
            if self.preview is not None
            else self.state.preview_scroll
        )

    def _remember_scroll(self, mode):
        if mode is Mode.SPLIT:
            self._remember_scroll(Mode.PREVIEW)
            self._remember_scroll(Mode.SOURCE)
        elif mode is Mode.PREVIEW and self.preview is not None:
            self.state.store_scroll(Mode.PREVIEW, self.preview.last_scroll)
        elif mode is Mode.SOURCE:
            adjustment = self._source_adjustment()
            if adjustment is not None:
                span = adjustment.get_upper() - adjustment.get_page_size()
                self.state.store_scroll(
                    Mode.SOURCE, (adjustment.get_value() / span) if span > 0 else 0.0
                )

    def _source_adjustment(self):
        scroller = self.view.get_parent()
        return (
            scroller.get_vadjustment()
            if isinstance(scroller, Gtk.ScrolledWindow)
            else None
        )

    def _current_place(self):
        """Where the reader is, in the mode about to be left.

        A fractional buffer line, `sourcesync.END` for the bottom of the
        document, or None. From Markdown mode, the top of the source view.
        From Preview, the place the page last reported, which is None for a
        page with no line tags -- an error page, a deferred large document --
        and the caller then falls back to the plain scroll fraction each mode
        kept before this existed.
        """
        if self.state.mode is Mode.SOURCE or (
            self.state.mode is Mode.SPLIT and self._link.leads(splitview.SOURCE)
        ):
            # Side by side, the pane the reader was moving is the place.
            return self._source_place()
        if self.preview is None:
            return None
        return sourcesync.anchor_to_place(
            self.preview.last_anchor, self.document.get_line_count()
        )

    def _source_top_line(self):
        rect = self.view.get_visible_rect()
        if rect.height <= 0:
            return None
        line_iter, line_top = self.view.get_line_at_y(rect.y)
        _y, height = self.view.get_line_yrange(line_iter)
        return sourcesync.top_line(line_iter.get_line(), rect.y - line_top, height)

    def _place_source_at_line(self, place):
        """Show the source at `place`: a fractional line at the top, or END.

        Two steps, each a main-loop turn apart. `scroll_to_mark` brings the
        line's start to the top, and only it can be trusted to: it waits for
        line heights to be computed, where any arithmetic on a line that has
        not been laid out yet uses an estimate. Then, with that line laid
        out, the view moves the rest of the way into it -- a soft-wrapped
        paragraph is one buffer line many rows tall -- and the cursor is
        looked at where it really is on screen. Content is never touched.

        The first step is deferred like `_restore_source_scroll`: the frame
        has only just been shown. Each step first checks it is still the
        latest placement and that no mode switch has come since: a stale one
        must not scroll, and above all must not move the cursor.
        """
        self._place_generation += 1
        generation = self._place_generation

        def current():
            return self._built and generation == self._place_generation

        def start():
            if not current():
                return False
            buffer = self.document
            count = buffer.get_line_count()
            if place is sourcesync.END:
                line, within = count - 1, 0.0
                mark_iter, align = buffer.get_end_iter(), 1.0
            else:
                line, within = sourcesync.split_line(place, count)
                mark_iter, align = buffer.get_iter_at_line(line), 0.0
            if self._place_mark is None:
                self._place_mark = buffer.create_mark(None, mark_iter, True)
            else:
                buffer.move_mark(self._place_mark, mark_iter)
            self.view.scroll_to_mark(self._place_mark, 0.0, True, 0.0, align)
            GLib.idle_add(finish, line, within, 0)
            return False

        def landed():
            # Has `scroll_to_mark` actually got there? It does its work over
            # the text view's own validation passes, and how many that takes
            # depends on how much of the buffer is still unmeasured -- the
            # bottom of a long document takes more than one main-loop turn.
            adjustment = self._source_adjustment()
            if adjustment is None:
                return True
            value = adjustment.get_value()
            upper, page = adjustment.get_upper(), adjustment.get_page_size()
            if upper <= page or sourcesync.at_end(value, upper, page):
                return True
            if place is sourcesync.END:
                return False
            mark_y = self.view.get_iter_location(
                self.document.get_iter_at_mark(self._place_mark)
            ).y
            return abs(mark_y - value) <= 1

        def finish(line, within, tries):
            if not current():
                return False
            if not landed() and tries < _PLACE_SETTLE_TRIES:
                GLib.timeout_add(
                    _PLACE_SETTLE_INTERVAL_MS, finish, line, within, tries + 1
                )
                return False
            adjustment = self._source_adjustment()
            if adjustment is not None and place is not sourcesync.END and within:
                line_y, height = self.view.get_line_yrange(
                    self.document.get_iter_at_line(line)
                )
                limit = adjustment.get_upper() - adjustment.get_page_size()
                adjustment.set_value(min(max(line_y + within * height, 0), limit))
            self._bring_cursor_into_view()
            return False

        GLib.idle_add(start)

    def _bring_cursor_into_view(self):
        """Move the cursor to the top row of the view, if it is not in view.

        See `sourcesync.cursor_should_move`. The top row is the first one
        wholly on screen, so the cursor never lands on a row the view would
        then have to scroll to show.
        """
        buffer = self.document
        rect = self.view.get_visible_rect()
        cursor = self.view.get_iter_location(
            buffer.get_iter_at_mark(buffer.get_insert())
        )
        if not sourcesync.cursor_should_move(
            cursor.y, cursor.y + cursor.height, rect.y, rect.y + rect.height
        ):
            return
        found, row = self.view.get_iter_at_location(rect.x, rect.y)
        if not found:
            row = self.view.get_line_at_y(rect.y)[0]
        if self.view.get_iter_location(row).y < rect.y:
            if not self.view.forward_display_line(row):
                return
            self.view.backward_display_line_start(row)
        buffer.place_cursor(row)

    def _delete_place_mark(self):
        mark, self._place_mark = self._place_mark, None
        if mark is None:
            return
        try:
            if not mark.get_deleted():
                self.document.delete_mark(mark)
        except (TypeError, RuntimeError):
            pass  # the buffer is already being finalized

    def _restore_source_scroll(self):
        def apply_scroll():
            if not self._built:
                return False
            adjustment = self._source_adjustment()
            if adjustment is not None:
                span = adjustment.get_upper() - adjustment.get_page_size()
                adjustment.set_value(max(0.0, span * self.state.source_scroll))
            return False

        GLib.idle_add(apply_scroll)

    @property
    def is_searching(self):
        """The search bar is open in this tab."""
        return self.searchbar is not None and self.searchbar.get_visible()

    def focus_is_search_entry(self, widget):
        """`widget` is this tab's own search entry, not somebody else's."""
        return self.searchbar is not None and self.searchbar.owns_focus(widget)

    def open_search(self):
        """Show the bar and put the cursor in it.

        Re-runs whatever query the entry still holds: the bar keeps its text
        for the life of the tab, and reopening it over a query with no
        highlighting would look broken.
        """
        if not self._built or not self._showing_preview:
            return
        self.searchbar.show()
        self.searchbar.focus_entry()
        self._request_search(
            self.searchbar.get_query(), self.searchbar.get_case_sensitive()
        )

    def close_search(self, focus_preview=True):
        """Hide the bar, take the marks out, and hand focus back.

        `focus_preview` is False for the one caller that is on its way
        somewhere else: a mode switch to Markdown, which grabs focus for the
        source view a moment later and must not have it taken back.
        """
        if self.searchbar is None or not self.searchbar.get_visible():
            return
        self.searchbar.hide()
        self.searchbar.set_status("")
        self.search.clear()
        if self.preview is not None:
            self.preview.clear_search()
            if focus_preview:
                self.preview.widget.grab_focus()

    def _request_search(self, query, case_sensitive):
        """Take a query from the bar and ask whoever can answer it."""
        if not self.search.set_query(query, case_sensitive):
            return
        if not self.search.active:
            if self.preview is not None:
                self.preview.clear_search()
            self.searchbar.set_status(self.search.status())
            return
        if not self._page_is_document:
            # An error page carries no preview.js, so there is nobody to ask
            # and the honest answer is none. Answering here rather than
            # refusing to open the bar is what keeps Ctrl+F behaving the same
            # way everywhere.
            self._report_search(0, False, self.search.token)
            return
        self.preview.search(
            self.search.query, self.search.case_sensitive, self.search.token
        )

    def _report_search(self, count, capped, token):
        if not self.search.report(count, capped, token):
            return  # an answer for a query the user has already replaced
        if self.search.index >= 0 and self.preview is not None:
            self.preview.set_search_index(self.search.index)
        if self.searchbar is not None:
            self.searchbar.set_status(self.search.status())

    def _on_search_count(self, count, capped, token):
        self._report_search(count, capped, token)

    def _on_search_query_changed(self, _bar, query, case_sensitive):
        # GtkSearchEntry debounces `search-changed` by ~150ms and does not
        # cancel a pending emission when the bar closes, so a keystroke can
        # land here after close_search() has already cleared the session and
        # the marks. Acting on it would re-mark a page the user has dismissed.
        if not self.is_searching:
            return
        self._request_search(query, case_sensitive)

    def _on_search_step(self, _bar, forward):
        index = self.search.step(forward)
        if index is None:
            return
        if self.preview is not None:
            self.preview.set_search_index(index)
        self.searchbar.set_status(self.search.status())

    def _on_search_close(self, _bar):
        self.close_search()

    def _on_tab_state_changed(self, *_args):
        """xed forces the frame visible on save and revert. Undo that.

        Also the moment work deferred by `_tab_is_quiet` gets its turn: the
        tab has just finished whatever it was doing, so a question that could
        not be answered honestly during a load or a save can be asked again
        now.
        """
        GLib.idle_add(self._enforce_visibility)
        if (self._settle_deferred or self._modified_deferred) and self._tab_is_quiet():
            GLib.idle_add(self._run_deferred_work)

    def _run_deferred_work(self):
        """Re-run what was skipped, each cause through its own handler.

        Two flags rather than one, because the two are not
        interchangeable: `_on_modified_changed`'s modified branch forces a
        body render so the bar's "your unsaved edits are still showing" is
        true when it appears, and `_on_file_settled` alone would raise the
        bar without it -- leaving that sentence over a preview still showing
        the file. Cleared before the call, so a tab that goes busy again
        mid-flight re-defers rather than losing the event: both handlers
        re-check `_tab_is_quiet` for themselves.

        With both flags set and the buffer clean, one call covers both:
        `_on_modified_changed`'s clean branch ends by asking
        `_on_file_settled` itself, and running it again in the same turn
        would re-read the file and re-render the body for an answer that
        cannot have changed. Harmless but not free -- a body render is a full
        Markdown conversion.
        """
        modified_deferred = self._modified_deferred
        settle_deferred = self._settle_deferred
        self._modified_deferred = False
        self._settle_deferred = False
        if modified_deferred:
            # Read before the call: the clean branch is the one that chains
            # into `_on_file_settled`, and the call itself can change what
            # `get_modified()` answers.
            chains_into_settle = not self.document.get_modified()
            self._on_modified_changed()
            if chains_into_settle:
                return False
        if settle_deferred:
            self._on_file_settled()
        return False

    def _tab_is_quiet(self):
        """True when the tab is not in the middle of one of xed's own jobs.

        While xed is loading, saving, reverting or printing, neither the
        buffer's text nor the file's bytes are settled, and conclusions drawn
        from that half-state are wrong. One was destructive: a bar raised
        mid-revert replaced the `XedProgressInfoBar` in the tab's single
        info-bar slot, breaking xed's save/load state machine and wedging the
        tab in `SAVING_ERROR`, where every later save was refused.

        The two states allowed are exactly the two in which the bar's own
        Reload… can work -- `FileRevert`'s sensitivity in xed is
        `(NORMAL || EXTERNALLY_MODIFIED_NOTIFICATION) && !untitled`.

        Allowing `EXTERNALLY_MODIFIED_NOTIFICATION` replaces xed's own bar,
        which is safe (no progress bar lives there) but can park the tab in
        that state, where `_xed_tab_save_async` ignores the modification time
        and a later save skips xed's "save anyway?" confirmation.
        Pre-existing, and documented for the user either way.
        """
        if self.tab is None:
            return False
        state = self.tab.get_state()
        return state in (
            Xed.TabState.STATE_NORMAL,
            Xed.TabState.STATE_EXTERNALLY_MODIFIED_NOTIFICATION,
        )

    def _enforce_visibility(self):
        if not self._built or not self._showing_preview:
            return False
        # Side by side the frame belongs on screen, so xed showing it on a
        # save or revert is nothing to undo.
        if (
            self.state.mode is Mode.PREVIEW
            and self.frame is not None
            and self.frame.get_visible()
        ):
            self.frame.set_no_show_all(True)
            self.frame.hide()
        if self.preview is not None:
            self.preview.widget.show_all()
        if self.modebar is not None and self.tab is not None:
            self.tab.reorder_child(self.modebar, 0)
        return False

    def _on_window_set_focus(self, _window, widget):
        """Catch xed handing focus to the hidden source view.

        On xed 3.8.9, Escape in a find bar never reaches ordinary
        "key-press-event" dispatch and hands focus straight to `self.view`
        without running its "focus-in-event" either -- both confirmed live.
        `Gtk.Window.set_focus()` is the one choke point every route to
        changing `window.get_focus()` must pass through, so it is the only
        reliable place to catch this whatever path xed took.

        Focus is always reclaimed for the preview. Closing the search bar is
        narrower and happens only when what xed stole focus from was one of
        xedown's own widgets: focus arriving from xed's own find bar or a
        dialog is not this tab's Escape to react to.
        """
        previous = self._last_focus
        if widget is not None:
            self._last_focus = widget
        if widget is not self.view:
            return
        if (
            previous is not None
            and self.preview is not None
            and previous is self.preview.widget
            and self.preview.overlay_open
            and _is_escape(Gtk.get_current_event())
        ):
            # Escape over a footnote's preview or an image full size: xed
            # took the key before the page could, so close what it was
            # meant for and give the preview its focus back, in either mode.
            GLib.idle_add(self._dismiss_overlay)
            return
        GLib.idle_add(self._reclaim_focus_from_hidden_view, previous)

    def _dismiss_overlay(self):
        if self._built and self.preview is not None:
            self.preview.dismiss()
            self.preview.widget.grab_focus()
        return False

    def _reclaim_focus_from_hidden_view(self, previous_focus):
        """Take the focus back, and close the search if it was ours to close.

        "xedown's own" is the whole search bar, not only its entry: every
        control in it is somewhere a user can press Escape from. This rule
        must agree with `shortcuts.route_key`'s CLOSE_SEARCH branch, because
        which of the two runs is not this plugin's choice -- and on xed
        3.8.9 it is this focus path that runs.
        """
        if not self._built or not self._showing_preview:
            return False
        stolen_from_ours = previous_focus is not None and (
            (
                self.searchbar is not None
                and self.searchbar.contains_focus(previous_focus)
            )
            or (self.preview is not None and previous_focus is self.preview.widget)
        )
        if self.state.mode is Mode.SPLIT:
            # The source is on screen, so focus landing there is no theft,
            # and arriving from the preview is the reader clicking across.
            # Only leaving the search bar itself -- its Escape -- closes it.
            if (
                self.is_searching
                and previous_focus is not None
                and self.searchbar.contains_focus(previous_focus)
            ):
                self.close_search(focus_preview=False)
            return False
        if self.is_searching and stolen_from_ours:
            self.close_search()
        elif self.preview is not None:
            self.preview.widget.grab_focus()
        return False

    def _start_watch(self):
        """Watch this document's file, if there is one and none is watched.

        Declines for a document that has never been saved, which has nothing
        on disk to watch.
        """
        if self._watch is not None:
            return
        path = self._document_path()
        if not path:
            return
        self._watch = FileWatch(path, self._on_file_settled)
        self._watch.start()
        # A clean buffer is what was last loaded or saved, so it is the synced
        # text. One with edits is not, and nothing better is known.
        self._synced_text = None
        if not self.document.get_modified():
            self._synced_text = self._buffer_text()

    def _stop_watch(self):
        """Drop the watch, its pending timer and the synced text. Idempotent.

        The synced text goes with the watch: nothing reads it without one,
        and kept across a gap it could be stale when watching resumes.
        """
        if self._watch is not None:
            self._watch.stop()
            self._watch = None
        self._synced_text = None

    def _remember_synced_text(self):
        """Note the buffer as the text now on disk, after a save or load.

        Only while watching: a tab xedown does not watch -- not Markdown,
        never saved, or `watch_external_changes` off -- keeps no copy of its
        buffer.
        """
        if self._watch is not None:
            self._synced_text = self._buffer_text()

    def _document_charset(self):
        """The document's own encoding name, or None if xed has not set one."""
        encoding = self.document.get_encoding()
        return encoding.get_charset() if encoding is not None else None

    # --- the outline -----------------------------------------------------------

    def _on_outline_requested(self, _modebar):
        self.show_outline()

    def show_outline(self):
        """Pop up the document's headings under the mode bar.

        Works in either mode. The headings come from a render of the text
        the reader is working on -- without a base directory, since only
        the headings are wanted and images need not be looked at -- and are
        kept until that text changes.
        """
        if not self._built or not self.is_markdown or self.modebar is None:
            return
        text = self._render_text()
        if text != self._outline_text:
            self._outline_headings = outline.from_html(renderer.render_fragment(text))
            self._outline_text = text
        if self._outline_popover is None:
            self._outline_popover = OutlinePopover(self.modebar.outline_button)
            self._connect(
                self._outline_popover, "heading-activated", self._on_heading_activated
            )
        current = outline.current_index(self._outline_headings, self._current_place())
        self._outline_popover.show_headings(self._outline_headings, current)

    def _on_heading_activated(self, _popover, index):
        if not 0 <= index < len(self._outline_headings):
            return
        heading = self._outline_headings[index]
        self._jump_to(heading.line, heading.anchor)

    def _jump_to(self, line, anchor=None):
        """Take the reader to buffer `line` (or `sourcesync.END`), in either
        mode: the outline's and the broken-link report's shared move.
        """
        count = self.document.get_line_count()
        if self.state.mode is Mode.PREVIEW and self.preview is not None:
            if anchor:
                self.preview.scroll_to_anchor(anchor)
            else:
                self.preview.remember_place()
                if line == sourcesync.END:
                    self.preview.set_scroll(1.0)
                else:
                    self.preview.scroll_to_line(line, count, 0.0)
            self.preview.widget.grab_focus()
            return
        # Navigation, as Go to Line is: the cursor moves to the line and the
        # view brings it near the top. Nothing is written. Side by side the
        # source leads, and the preview follows it there.
        self._link.touched(splitview.SOURCE)
        last = max(0, count - 1)
        line = last if line == sourcesync.END else min(line, last)
        self.document.place_cursor(self.document.get_iter_at_line(line))
        self.view.scroll_to_mark(self.document.get_insert(), 0.0, True, 0.0, 0.1)
        self.view.grab_focus()

    # --- the broken-link report ----------------------------------------------

    def _on_broken_links_requested(self, _modebar):
        self.show_broken_links()

    def show_broken_links(self):
        """List what in the document points at nothing, under the chip.

        The chip's count is from the last preview render. Edited since --
        in Markdown mode no render happens -- the text is looked at again
        here, so the list is always the document as it is now.
        """
        if not self._built or not self.is_markdown or self.modebar is None:
            return
        text = self._render_text()
        if text != self._broken_links_text:
            stats = images.RenderStats()
            renderer.render_fragment(text, base_dir=self._base_dir(), stats=stats)
            self._broken_links = list(stats.broken_links)
            self._broken_links_text = text
            self.modebar.set_broken_links(len(self._broken_links))
        if not self._broken_links:
            return
        if self._broken_links_popover is None:
            self._broken_links_popover = BrokenLinksPopover(
                self.modebar.broken_links_button
            )
            self._connect(
                self._broken_links_popover,
                "link-activated",
                self._on_broken_link_activated,
            )
        # The rows stand for this list, so a row's index is read against it
        # even after a later render has replaced `_broken_links`.
        self._broken_links_shown = self._broken_links
        self._broken_links_popover.show_findings(self._broken_links_shown)

    def _on_broken_link_activated(self, _popover, index):
        if 0 <= index < len(self._broken_links_shown):
            self._jump_to(self._broken_links_shown[index].line)

    # --- printing and exporting ----------------------------------------------

    @property
    def is_exporting(self):
        return self._paper_page is not None or self._print_job is not None

    def export(self, kind):
        """Print the rendered document, or save it as a PDF or a web page.

        `kind` is `exporter.PRINT`, `exporter.PDF` or `exporter.HTML`. Works
        from either mode: what is printed is the document, not the pane.
        """
        if not self._built or not self.is_markdown:
            return
        notice = self._ensure_export_notice()
        if self.is_exporting:
            notice.failed(
                "Already printing or exporting this document. Try again when it finishes."
            )
            return
        text = self._render_text()
        document_path = self._document_path()
        base_dir = self._base_dir()
        parent = self.view.get_toplevel()
        parent = parent if isinstance(parent, Gtk.Window) else None

        destination = None
        if kind in (exporter.PDF, exporter.HTML):
            title = None
            if document_path is None:
                title = export.document_title(renderer.render_fragment(text), None)
            destination = exporter.choose_destination(
                parent, kind, document_path, title
            )
            if destination is None:
                return

        stats = images.RenderStats()
        purpose = (
            renderer.PURPOSE_EXPORT if kind == exporter.HTML else renderer.PURPOSE_PRINT
        )
        html = renderer.render_document(
            text,
            base_dir=base_dir,
            dark=False,
            style=self._style,
            image_display=self._image_display,
            text_direction=self._text_direction,
            ui_direction=self._ui_direction,
            lang=self._page_language(),
            # Paper shows what the preview is allowed to show. An exported
            # file never fetches: its web images keep their own addresses.
            fetch_remote=self._fetch_remote() if kind != exporter.HTML else False,
            stats=stats,
            purpose=purpose,
            document_path=document_path,
            front_matter=self._front_matter,
        )
        if not stats.rendered:
            # `render_document` never raises: it returned an error page,
            # which must not become the reader's printout or PDF.
            notice.failed(
                "This document could not be rendered, so nothing was "
                + ("printed." if kind == exporter.PRINT else "exported.")
            )
            return

        self._export_working_id = GLib.timeout_add(300, self._show_export_working, kind)
        self._paper_page = exporter.PaperPage(
            html,
            ("file://" + base_dir + "/") if base_dir else None,
            lambda page: self._on_paper_ready(page, kind, text, destination, parent),
            lambda message: self._finish_export(kind, destination, message),
        )

    def _ensure_export_notice(self):
        if self._export_notice is None:
            self._export_notice = exporter.ExportNotice()
            self.tab.pack_start(self._export_notice, False, False, 0)
        # Directly under the mode bar, wherever xed has put its own bars.
        children = self.tab.get_children()
        if self.modebar in children:
            self.tab.reorder_child(
                self._export_notice, children.index(self.modebar) + 1
            )
        return self._export_notice

    def _show_export_working(self, kind):
        self._export_working_id = None
        if self._export_notice is not None and self.is_exporting:
            self._export_notice.working(
                {
                    exporter.PRINT: "Preparing the document for printing…",
                    exporter.PDF: "Saving as PDF…",
                    exporter.HTML: "Saving as a web page…",
                }[kind]
            )
        return False

    def _on_paper_ready(self, page, kind, text, destination, parent):
        if page is not self._paper_page:
            return
        if kind == exporter.HTML:

            def after_highlight(highlighted):
                if page is not self._paper_page:
                    return
                page.read_rendered_mermaid(
                    lambda mermaid: self._write_html(
                        text, destination, highlighted, mermaid
                    )
                )

            page.read_highlighted_code(after_highlight)
            return
        temporary = (
            export.temporary_sibling(destination) if kind == exporter.PDF else None
        )
        job = exporter.PrintJob(
            page,
            lambda error: self._on_print_done(job, kind, destination, temporary, error),
        )
        # Kept on the job, so a tab closed mid-export still removes it.
        job.temporary = temporary
        self._print_job = job
        if kind == exporter.PDF:
            job.print_to_pdf(temporary)
        else:
            # Modal: the dialog runs its own loop and returns once the reader
            # has chosen; the printing itself carries on asynchronously.
            self._cancel_export_working()
            if self._export_notice is not None:
                self._export_notice.dismiss()
            job.run_dialog(parent)

    def _on_print_done(self, job, kind, destination, temporary, error):
        if job is not self._print_job:
            return
        if kind == exporter.PDF and error is None:
            try:
                os.replace(temporary, destination)
                job.temporary = None
            except OSError as exc:
                error = exc.strerror or str(exc)
        if kind == exporter.PRINT and job.cancelled:
            self._end_export()
            return
        self._finish_export(kind, destination, error)

    def _write_html(self, text, destination, highlighted, mermaid_blocks=None):
        if self._paper_page is None:
            return
        error = None
        try:
            page = export.build_html(
                text,
                base_dir=self._base_dir(),
                document_path=self._document_path(),
                highlighted=highlighted,
                mermaid_blocks=mermaid_blocks,
                style=self._style,
                text_direction=self._text_direction,
                ui_direction=self._ui_direction,
                lang=self._page_language(),
                remote_images=self._fetch_remote(),
                front_matter=self._front_matter,
                image_display=self._image_display,
            )
            export.write_text_atomically(destination, page)
        except OSError as exc:
            error = exc.strerror or str(exc)
        except Exception as exc:  # noqa: BLE001 - reported, never swallowed
            error = str(exc) or type(exc).__name__
        self._finish_export(exporter.HTML, destination, error)

    def _finish_export(self, kind, destination, error):
        self._end_export()
        notice = self._export_notice
        if notice is None:
            return
        if error is not None:
            if kind == exporter.PRINT:
                notice.failed(f"Could not print this document: {error}")
            else:
                name = os.path.basename(destination)
                notice.failed(f"Could not save “{name}”: {error}")
        elif kind == exporter.PRINT:
            notice.printed("Sent to the printer.")
        else:
            notice.succeeded(destination)

    def _cancel_export_working(self):
        if self._export_working_id is not None:
            GLib.source_remove(self._export_working_id)
            self._export_working_id = None

    def _end_export(self):
        """Let go of the page and job in flight, if any. Safe to repeat."""
        self._cancel_export_working()
        job, self._print_job = self._print_job, None
        if job is not None:
            job.dispose()
            if job.temporary is not None:
                try:
                    os.unlink(job.temporary)
                except OSError:
                    pass
        page, self._paper_page = self._paper_page, None
        if page is not None:
            page.destroy()

    def _page_language(self):
        """The desktop's language as a BCP-47 tag, or None.

        `GLib.get_language_names()` is most-specific first, so the first tag
        that parses is the best answer. This is the *reader's* language, not
        the document's: xedown does not detect what a document is written in,
        and guessing would be worse than the default voice.
        """
        for name in GLib.get_language_names():
            tag = a11y.lang_tag(name)
            if tag is not None:
                return tag
        return None

    def _on_file_settled(self):
        """The file stopped changing. Decide what that means, once.

        All the deciding is in `diskstate`; this method compares nothing.

        `UNCHANGED` clears any cached `_disk_text`, because the file has come
        back into agreement with the buffer on its own (`git checkout --`, an
        agent undoing its edit). Left in place the cache would keep rendering
        an intermediate version now on neither disk nor buffer. It also always
        dismisses the external-change bar, cache or not: `WARN` raises that
        bar without touching `_disk_text`, so a reconciling write can arrive
        with the cache None and the bar still standing.

        `UNREADABLE` does nothing at all -- a file mid-write, deleted or moved
        has agreed with nothing, so the last good render stays and the next
        settle asks again.

        Guarded on `_watch_external` here so the one guard covers both
        callers: `_on_modified_changed` calls in on every transition to
        unmodified regardless of the setting, so without this, typing a
        character and undoing it would arm a bar with watching switched off.
        """
        if not self._built or not self._watch_external:
            return
        if not self._tab_is_quiet():
            # Mid-load or mid-save: the buffer and the file are both in
            # flight, so there is no honest answer to be had. Remembered
            # rather than dropped -- `_on_tab_state_changed` asks again the
            # moment the tab settles.
            self._settle_deferred = True
            return
        outcome, text = diskstate.evaluate(
            diskstate.read(self._document_path()),
            self._buffer_text(),
            self.document.get_modified(),
            self._document_charset(),
            self.document.get_implicit_trailing_newline(),
            synced_text=self._synced_text,
        )
        if outcome == diskstate.WARN:
            self._show_external_change_bar()
            return
        if outcome == diskstate.UNCHANGED:
            self._dismiss_external_bar()
            if self._disk_text is not None:
                self._disk_text = None
                self.state.preview_stale = True
                if self._showing_preview:
                    self._refresh_body_now()
                else:
                    self._update_refresh_cue()
            return
        if outcome != diskstate.UPDATE:
            return
        self._disk_text = text
        self._dismiss_external_bar()
        self.state.preview_stale = True
        if self._showing_preview:
            # In place, not a reload, so the scroll position survives -- the
            # whole value of watching a file being rewritten. Deliberately not
            # gated on `_auto_refresh`: that setting governs re-rendering
            # after a *buffer* change, and `watch_external_changes` is this
            # feature's own control.
            self._refresh_body_now()
        else:
            # Nothing is rendered while the source is showing. The staleness
            # set above is what makes the switch back render the new content.
            self._update_refresh_cue()

    def _show_external_change_bar(self):
        """Say the file changed, and offer xed's Revert.

        Re-entrant by design: a burst of writes reaches `WARN` repeatedly,
        and rebuilding an identical bar would take focus out of whatever the
        user had it in. The guard is only trustworthy because
        `_on_info_bar_destroyed` keeps these pointing at a live widget or
        None, never at a destroyed one.
        """
        if self._external_bar is not None and self._external_bar is self._info_bar:
            return
        has_revert = self._find_revert_action() is not None
        self._external_bar = self._set_info_bar(
            EXTERNAL_CHANGE_MESSAGE,
            button=RELOAD_LABEL if has_revert else None,
            on_activate=self._reload_from_disk if has_revert else None,
        )

    def _dismiss_external_bar(self):
        """Retire the external-change bar, and only that bar."""
        if self._external_bar is not None and self._external_bar is self._info_bar:
            self._dismiss_info_bar()
        self._external_bar = None

    def _find_revert_action(self):
        """xed's own Revert command, or None on a build without it.

        Walks the window's action groups by name, the same route
        `XedownWindowActivatable` reaches its own actions by. A build where
        this is not found gets the bar without its button, rather than a
        button that does nothing.
        """
        window = self._toplevel()
        if window is None:
            return None
        manager = window.get_ui_manager()
        if manager is None:
            return None
        for group in manager.get_action_groups():
            action = group.get_action(REVERT_ACTION)
            if action is not None:
                return action
        return None

    def _reload_from_disk(self):
        """Hand off to xed's own Revert. xedown never discards the user's text.

        Guarded on this tab being the window's active one: xed's revert acts
        on `xed_window_get_active_tab`, not on any tab handed to it, so
        activating it from a background tab would revert somebody else's
        document.
        """
        window = self._toplevel()
        action = self._find_revert_action()
        if window is None or action is None:
            return
        if window.get_active_tab() is not self.tab:
            return
        action.activate()

    def _on_modified_changed(self, *_args):
        """The buffer gained or lost unsaved edits.

        **Gaining** edits turns an `UPDATE` the user has overtaken into a
        `WARN`, so the preview does not change under them unexplained.

        **Losing** them re-reads the file rather than trusting `_disk_text`,
        which may have moved on; otherwise undoing back to a clean buffer
        leaves a preview of text that is no longer anywhere.

        Neither means anything mid-load or mid-save: the loader toggles the
        modified flag as it replaces the buffer, so this fires several times
        during one revert with no user near it. Acting on those transient
        toggles is what wedged xed's state machine -- see `_tab_is_quiet`.
        """
        if not self._built:
            return
        if not self._tab_is_quiet():
            self._modified_deferred = True
            return
        if self.document.get_modified():
            if self._disk_text is not None:
                if self._showing_preview:
                    # The bar claims the user's edits are showing while the
                    # preview is still on `_disk_text`, and with
                    # `auto_refresh: false` nothing would ever fix that. This
                    # corrects a display already known wrong, so it skips the
                    # `_auto_refresh` gate.
                    self._refresh_body_now()
                self._show_external_change_bar()
            return
        self._dismiss_external_bar()
        self._on_file_settled()

    def _on_buffer_changed(self, *_args):
        self._apply_size_guard()
        self.state.preview_stale = True
        self._update_refresh_cue()
        if not self._showing_preview or not self._live_refresh_allowed():
            # No hidden rendering while the user types in source mode, and
            # nothing at all when the user has asked for manual refresh.
            return
        self._cancel_refresh()
        self._refresh_source_id = GLib.timeout_add(
            self._refresh_delay_ms, self._do_refresh
        )

    def _cancel_refresh(self):
        if self._refresh_source_id:
            GLib.source_remove(self._refresh_source_id)
            self._refresh_source_id = 0

    def _do_refresh(self):
        self._refresh_source_id = 0
        if not self._built or not self._showing_preview:
            return False
        self._refresh_body_now()
        return False

    def _refresh_body_now(self):
        """Re-render the body in place. Shared by the debounce timer and an
        immediate save-time refresh (see `_on_document_saved`) — neither
        case wants a full page reload."""
        if not self._page_is_document:
            # An error page has no `window.xedown`, so a body swap would do
            # nothing while still marking the preview fresh -- stranding the
            # error page for good. A reload is the only route back.
            self._reload_preview(restore_scroll=self._current_preview_scroll())
            return
        text = self._render_text()
        stats = images.RenderStats()
        try:
            fragment = renderer.render_fragment(
                text,
                base_dir=self._base_dir(),
                image_display=self._image_display,
                fetch_remote=self._fetch_remote(),
                stats=stats,
                front_matter=self._front_matter,
                count_words=self._word_count,
            )
            # Inside the try with the render: under `auto` this reads the
            # same text, and a failure here must land on the same error page
            # rather than escape as an exception.
            resolved = direction.resolve(self._text_direction, text)
        except Exception as exc:  # noqa: BLE001 - never leave a blank pane
            self._reload_preview(
                error=exc, restore_scroll=self._current_preview_scroll()
            )
            return
        if renderer.needs_mermaid_reload(fragment, self._page_has_mermaid):
            self._reload_preview(restore_scroll=self._current_preview_scroll())
            return
        self.preview.update_body(fragment, resolved)
        if self.state.mode is Mode.SPLIT and self._link.leads(splitview.SOURCE):
            # The body swap keeps the page's pixel offset, which drifts from
            # the source as blocks above it grow or shrink; queued after the
            # swap, so it places against the new body.
            self._follow_source()
        # `text`, not the buffer: under an external change they are two
        # different strings. See `_note_preview_shown`.
        self._note_preview_shown(text)
        # After the swap: a render that raised part-way would otherwise leave
        # a partial count describing a page nobody will see.
        self._note_render(stats)
        self.state.preview_stale = False
        self._update_refresh_cue()

    def _reload_preview(self, error=None, restore_scroll=0.0, restore_line=None):
        if self.preview is None:
            return
        # Built even for the error branch: an unrendered stats object is
        # exactly the "no document, no offer" answer the chip needs.
        stats = images.RenderStats()
        if error is not None:
            # The empty string tells `_note_preview_shown` that an error page
            # showed the reader nothing of their document.
            text = ""
            html = errors.error_page(
                "Cannot render this document",
                errors.render_failure_detail(error),
                dark=self._dark,
                ui_direction=self._ui_direction,
            )
        else:
            text = self._render_text()
            html = renderer.render_document(
                text,
                base_dir=self._base_dir(),
                dark=self._dark,
                style=self._style,
                image_display=self._image_display,
                code_copy_buttons=self._copy_buttons,
                text_direction=self._text_direction,
                ui_direction=self._ui_direction,
                lang=self._page_language(),
                fetch_remote=self._fetch_remote(),
                stats=stats,
                front_matter=self._front_matter,
                count_words=self._word_count,
            )
        base_dir = self._base_dir()
        self.preview.load_document(
            html,
            ("file://" + base_dir + "/") if base_dir else None,
            restore_scroll=restore_scroll,
            restore_line=restore_line,
        )
        # Asks the page, not the caller's belief about which branch made it:
        # `render_document` never raises, so `error is None` stays true even
        # when it caught something and returned an error page itself.
        self._page_is_document = not errors.is_error_page(html)
        self._page_has_mermaid = self._page_is_document and renderer.page_has_mermaid(
            html
        )
        if self._page_is_document:
            # Both guards earn their place: `text` is empty on the error
            # branch, and this also catches the page `render_document` turned
            # into an error internally, where `text` was real but nothing of
            # it reached the reader.
            self._note_preview_shown(text)
        # Unconditional: `stats.rendered` is False for both error-page routes,
        # so this withdraws the offer rather than leaving it standing.
        self._note_render(stats)
        self.state.preview_stale = False
        self._update_refresh_cue()
        if not self._page_is_document and self.search.active:
            # The page that could have answered is gone. Bump the token first,
            # so a reply already in flight from that page cannot land after
            # this one and put a count back on a document nobody can see.
            token = self.search.invalidate()
            # Re-arm rather than `preview.search()`, which would ask *now*:
            # navigation to the error page is async, so the old page can still
            # be loaded and would answer with this new token, overwriting the
            # "no matches" below. This only updates bookkeeping, so the next
            # page's own load reissues it.
            self.preview.rearm_search(
                self.search.query, self.search.case_sensitive, token
            )
            self._report_search(0, False, token)

    def _buffer_text(self):
        start, end = self.document.get_bounds()
        return self.document.get_text(start, end, False)

    def _render_text(self):
        """The user's version of this document.

        Their edits if they have any, the file on disk if they do not, which
        only diverges after an external change.

        `_disk_text` is deliberately *not* cleared by the first keystroke: the
        `get_modified()` test already stops it being rendered, and keeping it
        is what lets `_on_modified_changed` turn an `UPDATE` into a `WARN`.
        """
        if self._disk_text is not None and not self.document.get_modified():
            return self._disk_text
        return self._buffer_text()

    def refresh_window_actions(self):
        """Have the window re-decide which xedown menu items are usable.

        xed runs `do_update_state` when the active tab changes, which for a
        tab opened in the background happens before this controller exists
        (see `XedownViewActivatable.do_activate`). A load or a Save As can
        also change whether the tab is Markdown. Without this the menu kept a
        stale answer: greyed out on a Markdown tab.
        """
        if not self._active:
            # Scheduled from do_activate as an idle callback: the tab can be
            # closed before it runs, and then there is nothing to refresh.
            return False
        window = self.view.get_toplevel()
        activatable = getattr(window, "_xedown_window_activatable", None)
        if activatable is not None:
            activatable.do_update_state()
        return False  # also used as a one-shot idle callback

    def _on_document_saved(self, *_args):
        """Handle a save without reloading the page.

        A save does not change the buffer, so a full reload would only jump
        the preview back to the top. It can still be when a never-built tab
        becomes eligible (Save As to a .md name), or leave a debounced change
        unrendered.

        The buffer is remembered as the synced text: xed emits `saved` in the
        same callback that ends the save, and the view is not editable while
        saving, so it is exactly the text that was written.
        """
        self.refresh_window_actions()
        if not self._built:
            GLib.idle_add(self._build_if_markdown)
            return
        self._remember_synced_text()
        # A save reconciles buffer and disk. The monitor still fires for
        # xed's own write and `diskstate` answers UNCHANGED -- against the
        # buffer, or against `_synced_text` when the user has typed again
        # before the watcher settled -- which is why this feature needs no
        # ignore-flag anywhere.
        self._disk_text = None
        self._dismiss_external_bar()
        path = self._document_path()
        if path != self._remembered_path:
            # A Save As. Follow the file rather than leaving an entry keyed
            # to a path it no longer has.
            if self._remembered_path and settings.get_settings().get(
                settings.REMEMBER_MODE_PER_FILE
            ):
                modestore.get_store().rename(self._remembered_path, path)
            self._remembered_path = path
            if self._watch is not None:
                self._watch.repoint(path)
        if self.state.preview_stale and self._showing_preview:
            self._refresh_body_now()

    def _on_document_loaded(self, *_args):
        """Fires after xed reverts or reloads — including after an external
        change — all of which genuinely replace the buffer contents, so
        (unlike a save) this always warrants a full reload when visible.

        Also fires for the tab's *initial* load, which is unordered against
        `activate()`'s queued build. If the build wins that race it measures
        an empty buffer, so a document large enough to defer opens straight
        into an unrequested Preview render of nothing -- and this is that
        load arriving afterwards with the content the decision needed.

        `_preview_has_shown_content` is what separates that race from an
        ordinary revert of a tab the reader has been looking at.
        """
        self.refresh_window_actions()
        if not self._built:
            GLib.idle_add(self._build_if_markdown)
            return
        self._remember_synced_text()
        self._disk_text = None
        self._dismiss_external_bar()
        # No watch repoint: `loaded` fires for a revert or reload, which
        # reuse the tab's existing path.
        self.state.preview_stale = True
        if (
            not self._preview_has_shown_content
            and self._showing_preview
            and perflimits.classify(self._document_char_count()).defer_initial
        ):
            # The race above, resolved as `_build_if_markdown` would have:
            # nothing real has been shown, so there is no preview to pull the
            # reader out of. `initial=True` for the same reasons the build
            # call uses it -- no stolen focus, no scroll restore, and no
            # remembered mode written for a choice nobody made.
            self._preview_deferred = True
            self._deferred_mode = self.state.mode
            self._deferred_size_label = perflimits.describe_bytes(
                len(self._render_text().encode("utf-8"))
            )
            self._apply_size_guard()
            self.set_mode(Mode.SOURCE, initial=True)
            return
        self._apply_size_guard()
        if self._showing_preview:
            self._reload_preview(restore_scroll=self._current_preview_scroll())

    def _on_appearance_changed(self, dark):
        self._dark = dark
        self.state.preview_stale = True
        if self._built and self._showing_preview:
            self._reload_preview(restore_scroll=self._current_preview_scroll())

    def _on_settings_changed(self, changed):
        """Apply a settings change to this tab, immediately.

        The store is a long-lived global holding a strong reference to every
        listener, so a missed disconnect keeps this controller -- and the
        WebView, document and tab it references -- alive for the life of the
        process. `deactivate()` owns that.

        What needs a whole new page: the theme (its stylesheet is inlined in
        <head>) and `REMOTE_IMAGES` (a permitted page names the private image
        scheme in its CSP <meta>). What does not: width and text size are
        custom properties the page already reads, and `IMAGE_FALLBACK`,
        `CODE_COPY_BUTTONS`, `TEXT_DIRECTION` and `FRONT_MATTER` touch only
        the body.

        Every key is re-read before the reload branch, so one broadcast
        moving several keys cannot leave a reload carrying outgoing values,
        or render the body twice for values the first render already had.

        `CUSTOM_STYLESHEET` is deliberately absent: both routes to it arrive
        through `stylewatcher`. Both handlers rebuild `self._style` from the
        store rather than patching a field, so neither depends on arriving
        first.
        """
        if self._style is None:
            return
        store = settings.get_settings()
        # Rebuilt rather than mutated, so the numbers are re-coerced through
        # the same path a fresh tab uses.
        self._style = self._rebuilt_style(self._style.user)
        previous_display = self._image_display
        previous_direction = self._text_direction
        previous_front_matter = self._front_matter
        previous_word_count = self._word_count
        self._image_display = images.coerce_display(store.get(settings.IMAGE_FALLBACK))
        self._front_matter = store.get(settings.FRONT_MATTER)
        self._word_count = bool(store.get(settings.WORD_COUNT))
        self._copy_buttons = bool(store.get(settings.CODE_COPY_BUTTONS))
        was_auto = self._auto_refresh
        self._auto_refresh = bool(store.get(settings.AUTO_REFRESH))
        self._refresh_delay_ms = int(store.get(settings.REFRESH_DELAY_MS))
        self._text_direction = store.get(settings.TEXT_DIRECTION)
        was_watching = self._watch_external
        self._watch_external = bool(store.get(settings.WATCH_EXTERNAL_CHANGES))
        self._smart_typing = bool(store.get(settings.SMART_TYPING))
        if self.modebar is not None:
            self.modebar.set_smart_typing(self._smart_typing)
        if self._watch_external and not was_watching:
            self._start_watch()
        elif was_watching and not self._watch_external:
            # Off means off: no monitor, no timer, no bar, no cached text.
            # What is already rendered stays rendered -- walking the preview
            # back to older buffer text, as the visible effect of turning a
            # watch *off*, would be the opposite of what was asked for.
            self._stop_watch()
            self._dismiss_external_bar()
            self._disk_text = None

        reloaded = False
        # Two branches below can each want a body render out of one
        # broadcast; this is how the second knows the first already ran.
        refreshed = False
        # `REMOTE_IMAGES` rides with the theme: both live in <head>, so both
        # are a whole page or nothing, and one branch reloads exactly once.
        if settings.PREVIEW_THEME in changed or settings.REMOTE_IMAGES in changed:
            self.state.preview_stale = True
            if self._built and self._showing_preview:
                self._reload_preview(restore_scroll=self._current_preview_scroll())
                reloaded = True

        metrics_moved = (
            settings.CONTENT_WIDTH_REM in changed or settings.TEXT_SIZE_PX in changed
        )
        # Skipped after a reload, which already carries the new values in its
        # own stylesheet -- and would otherwise run against the outgoing page,
        # since load_html is asynchronous.
        if metrics_moved and not reloaded and self.preview is not None:
            self.preview.set_metrics(
                self._style.content_width_rem, self._style.text_size_px
            )

        # Whether or not the page reloaded: the zoom belongs to the WebView,
        # not to the page, so a reload neither carries nor loses it.
        if settings.PREVIEW_ZOOM in changed:
            self._zoom = store.get(settings.PREVIEW_ZOOM)
            # After a reload the incoming page restores its own scroll; a
            # set_scroll now would land on the outgoing one.
            self._apply_zoom(keep_place=not reloaded)

        if not self._live_refresh_allowed():
            # A timer already in flight would render after the user asked for
            # manual refresh only.
            self._cancel_refresh()
        elif (
            not was_auto
            and not reloaded
            and self.state.preview_stale
            and self._built
            and self._showing_preview
        ):
            # Switched back on over a stale preview: catch up now rather than
            # wait for a change that may never come.
            self._refresh_body_now()
            refreshed = True

        if (
            settings.REMEMBER_MODE_PER_FILE in changed
            and store.get(settings.REMEMBER_MODE_PER_FILE)
            and not self._preview_deferred
        ):
            # Switched on: make it true of tabs already open. Except a
            # deferred one, whose SOURCE mode the size guard chose, not the
            # reader: filing that would make `_initial_mode` return SOURCE
            # next time, so the deferral never fires and the chip offering
            # the preview never appears for that file again.
            self._remember_mode(self.state.mode)
        self._update_refresh_cue()

        if reloaded:
            # The reload already carried these values; poking the outgoing
            # page would land on nothing, since load_html is asynchronous.
            return

        if (
            settings.CODE_COPY_BUTTONS in changed or settings.IMAGE_FALLBACK in changed
        ) and self.preview is not None:
            self.preview.set_config(self._copy_buttons, self._image_display)

        # Body-only: the CSS for every image mode is already in the page and
        # direction is one attribute. Skipped when the catch-up branch above
        # rendered, which already carried both values.
        if (
            self._image_display != previous_display
            or self._text_direction != previous_direction
            or self._front_matter != previous_front_matter
            or self._word_count != previous_word_count
        ) and not refreshed:
            if self._built and self._showing_preview:
                self._refresh_body_now()
            else:
                self.state.preview_stale = True

    def _rebuilt_style(self, user):
        """The style from the store, plus what the store does not hold.

        The one route every rebuild takes: `user` comes from the stylesheet
        watcher and the tab width from the view, and a rebuild that dropped
        either would silently put the page back to its defaults.
        """
        return stylesheets.PreviewStyle.from_settings(
            settings.get_settings(), user=user, tab_width=self._view_tab_width()
        )

    def _view_tab_width(self):
        """The view's `tab-width`, or None to draw at the default."""
        try:
            return self.view.get_tab_width()
        except (AttributeError, TypeError):
            return None

    def _on_tab_width_changed(self, _view, _pspec):
        """xed's tab width moved: Preferences, or a modeline on load.

        In place, like width and text size -- a custom property the page
        already reads. The preview keeps the value and re-issues it on its
        next page ready, so a change that lands while a reload is in flight
        is not lost to the outgoing page.
        """
        if self._style is None:
            return
        tab_width = stylesheets.coerce_tab_width(self._view_tab_width())
        if tab_width == self._style.tab_width:
            return
        self._style.tab_width = tab_width
        if self.preview is not None:
            self.preview.set_tab_size(tab_width)

    def _on_user_stylesheet_changed(self, user):
        """The user's stylesheet moved, or its file changed.

        A full reload, for the same reason a theme change is one: the
        stylesheet is inlined in <head>, and `update_body` only swaps the
        article.
        """
        if self._style is None:
            return
        # Rebuilt rather than patched, so a reload carries current metrics
        # even when this races a broadcast that also moved them.
        self._style = self._rebuilt_style(user)
        self.state.preview_stale = True
        if self._built and self._showing_preview:
            self._reload_preview(restore_scroll=self._current_preview_scroll())

    def _on_mode_selected(self, _bar, mode_value):
        self.set_mode(Mode(mode_value))

    def _fetch_remote(self):
        """Whether this tab may fetch remote images right now.

        Read from the store at render time rather than cached: it is asked
        once per render, not per image, and a value that cannot go stale is
        one less thing for `_on_settings_changed` to keep in step.
        """
        return (
            settings.get_settings().get(settings.REMOTE_IMAGES) == "https"
            or self._remote_unblocked
        )

    def _note_render(self, stats):
        """Offer to load what this render refused to fetch, or withdraw the
        offer; and say how many links in it point at nothing.

        `stats.rendered` is the renderer's witness that the HTML on screen is
        the document: counts alone are not enough, because a full-page render
        builds the body first and can still fail after, leaving an error page
        carrying a real count. A "3 remote images [Load]" chip over a page
        with no images in it offers something that is not there.
        """
        if self.modebar is not None:
            self.modebar.set_remote_images(
                stats.blocked_remote if stats.rendered else 0
            )
        self._broken_links = list(stats.broken_links) if stats.rendered else []
        self._broken_links_text = None
        if self.modebar is not None:
            self.modebar.set_broken_links(len(self._broken_links))
            self.modebar.set_reading(
                readingstats.summary(stats.reading)
                if stats.rendered and self._word_count
                else ""
            )

    def _on_load_images_requested(self, _bar):
        """The reader has chosen to load this document's remote images.

        A full reload, not a body swap: the permission is carried by the
        page's own CSP <meta>, so `xedown-image:` sources swapped into a page
        loaded while blocked would be refused image by image.
        """
        # A debounce timer armed just before the click would swap that body
        # into the *old* page, whose CSP refuses it -- flashing a raw
        # private-scheme URL in a placeholder. The reload renders the same
        # text anyway.
        self._cancel_refresh()
        self._remote_unblocked = True
        # Withdrawn now rather than at the next render: in Markdown mode no
        # render is coming until the reader switches back.
        if self.modebar is not None:
            self.modebar.set_remote_images(0)
        # A URL here may already be marked failed, from another tab or from
        # this one while offline. Load is exactly the "try again" the
        # failure half of the cache is dropped for.
        imagescheme.get_fetcher().invalidate_failures()
        self.state.preview_stale = True
        if self._built and self._showing_preview:
            self._reload_preview(restore_scroll=self._current_preview_scroll())
        else:
            self._update_refresh_cue()

    def _on_build_preview_requested(self, _bar):
        """The reader asked for the deferred preview. Give it to them.

        No special-casing of the flag: clearing `_preview_deferred` is
        `set_mode`'s job, as the funnel every route into Preview goes
        through. The *live refresh* guard stays on -- a document big enough
        to defer is big enough to keep off the keystroke path.

        It opens the mode that was deferred: a document set to open side by
        side gets side by side, and that is what is remembered for it.
        """
        self.set_mode(self._deferred_mode)

    def _on_image_error(self, source):
        """The page says an image did not load. Say why, when xedown knows.

        A local image needs nothing added: its reason was decided at render
        time and the placeholder already carries it. This exists for a
        `xedown-image:` source, where the page cannot know why a fetch failed.

        This is the route that usually lands: `_on_remote_image_failed` hears
        the same failure earlier, before the page has built the placeholder
        to write into. Here the placeholder certainly exists, because the
        page posted this while creating it.
        """
        if self.preview is None:
            return
        url = remoteimages.parse_scheme_uri(source)
        if url is None:
            return
        result = imagescheme.get_fetcher().cached(url)
        if result is None or result.ok:
            # Still in flight, evicted, or a fetch that succeeded and then
            # would not decode. Nothing honest to say beyond what the page
            # already says for itself.
            return
        self.preview.set_image_message(
            source,
            errors.remote_image_failure_text(result.error, result.detail),
        )

    def _on_remote_image_failed(self, view, url, result):
        """Tell this tab's page why one of its images did not arrive.

        Routed by the WebView the request came from, so a failure lands only
        in the tab that asked for it. Writes the same sentence
        `_on_image_error` does, and the two are idempotent in either order.
        """
        if view is None or self.preview is None or view is not self.preview.widget:
            return
        self.preview.set_image_message(
            remoteimages.scheme_uri(url),
            errors.remote_image_failure_text(result.error, result.detail),
        )

    def _on_link_activated(self, uri):
        decision = classify_link(uri, self._base_dir())
        if decision.action is LinkAction.IN_PAGE_ANCHOR:
            self.preview.scroll_to_anchor(decision.target)
        elif decision.action is LinkAction.EXTERNAL_BROWSER:
            self._open_with_desktop(decision.target)
        elif decision.action is LinkAction.OPEN_IN_XED:
            self._open_in_xed(decision.target)
        elif decision.action is LinkAction.DESKTOP_HANDLER:
            self._open_with_desktop(decision.target)
        elif decision.action is LinkAction.CONFIRM_THEN_DESKTOP:
            if self._confirm(decision.reason):
                self._open_with_desktop(decision.target)
        else:
            self._show_error(decision.reason)

    def _open_with_desktop(self, uri):
        try:
            Gtk.show_uri_on_window(self._toplevel(), uri, Gtk.get_current_event_time())
        except GLib.Error as exc:
            self._show_error(f"Cannot open {uri}: {exc.message}")

    def _open_in_xed(self, uri):
        from gi.repository import Gio

        window = self._toplevel()
        if window is None:
            return
        try:
            window.create_tab_from_location(
                Gio.File.new_for_uri(uri), None, 0, False, True
            )
        except Exception as exc:  # noqa: BLE001 - never leave a click unanswered
            self._show_error(f"Cannot open {uri}: {exc}")

    def _toplevel(self):
        window = self.view.get_toplevel()
        return window if isinstance(window, Xed.Window) else None

    def _confirm(self, reason):
        dialog = Gtk.MessageDialog(
            transient_for=self._toplevel(),
            modal=True,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text="Open this file?",
        )
        dialog.format_secondary_text(reason)
        response = dialog.run()
        dialog.destroy()
        return response == Gtk.ResponseType.OK

    def _set_info_bar(self, message, button=None, on_activate=None):
        """Put one of xedown's own info bars in the tab's single slot.

        There is one slot, so the newer bar replaces the older -- xed's own
        included, and in the one case where both can appear they offer the
        same thing by the same route. Returns the bar so a caller can
        recognise its own later, or None when there is no tab.
        """
        if self.tab is None:
            return None
        if not self._tab_is_quiet():
            # The slot is xed's while it works: it holds a
            # `XedProgressInfoBar` it keeps calling into, and `set_info_bar`
            # destroys whatever is there. Taking it mid-job broke xed's state
            # machine outright -- see `_tab_is_quiet`. This is the choke point
            # that makes that true of every caller.
            return None
        self._dismiss_info_bar()
        bar = Gtk.InfoBar()
        bar.set_message_type(Gtk.MessageType.WARNING)
        bar.get_content_area().add(Gtk.Label(label=message))
        if button is not None:
            bar.add_button(button, Gtk.ResponseType.APPLY)
        # `Gtk.InfoBar` has no `get_widget_for_response` -- that is a
        # `Gtk.Dialog` method, and calling it raised `AttributeError` on every
        # info bar the plugin showed. `add_button` hands the button back.
        close_button = bar.add_button("Close", Gtk.ResponseType.CLOSE)
        close_accessible = close_button.get_accessible()
        if close_accessible is not None:
            close_accessible.set_name(a11y.NAMES["info_bar_close"])
        self._connect(bar, "response", self._on_info_bar_response)
        # See `_on_info_bar_destroyed`: `Xed.Tab.set_info_bar` destroys
        # whatever bar already occupies the slot, including from xed's own
        # code, and that destroy emits no "response" signal.
        self._connect(bar, "destroy", self._on_info_bar_destroyed)
        self._info_bar = bar
        self._info_bar_action = on_activate
        self.tab.set_info_bar(bar)
        bar.show_all()
        if self.modebar is not None:
            self.tab.reorder_child(self.modebar, 0)
        return bar

    def _show_error(self, message):
        self._set_info_bar(message)

    def _on_info_bar_response(self, bar, response):
        # `Xed.Tab.set_info_bar` marshals its argument as non-nullable, so a
        # bar is retired by destroying it, not by clearing the slot.
        action = self._info_bar_action if self._info_bar is bar else None
        if self._info_bar is bar:
            self._info_bar = None
            self._info_bar_action = None
        if self._external_bar is bar:
            self._external_bar = None
        self._untrack(bar)
        bar.destroy()
        # After the bar is gone, not before: an action can open a modal
        # dialog, and it can reload the document out from under this
        # controller. Neither should find a half-retired bar behind it.
        if action is not None and response == Gtk.ResponseType.APPLY:
            action()

    def _dismiss_info_bar(self):
        """Remove the info bar this controller created, if any is showing.

        Never touches an info bar this controller did not create.
        """
        if self._info_bar is not None:
            bar, self._info_bar = self._info_bar, None
            self._info_bar_action = None
            if self._external_bar is bar:
                self._external_bar = None
            self._untrack(bar)
            bar.destroy()

    def _on_info_bar_destroyed(self, bar):
        """Drop every field naming `bar`, however it came to be destroyed.

        `xed_tab_set_info_bar` plain `gtk_widget_destroy`s the bar already in
        the slot, with no "response" signal -- and xed takes that route for
        bars of its own, destroying xedown's out from under it. Left
        unhandled, these fields would point at a destroyed widget forever and
        `_show_external_change_bar`'s idempotence guard would compare two
        dangling pointers, reading "already showing" and wedging every later
        warning off for the life of the tab.

        Harmlessly re-entrant: the two callers null these fields *before*
        calling `bar.destroy()`, so this finds nothing left to clear. It only
        clears fields already naming `bar`, never assigns, so it cannot
        resurrect a bar a newer one replaced.
        """
        if self._info_bar is bar:
            self._info_bar = None
            self._info_bar_action = None
        if self._external_bar is bar:
            self._external_bar = None
        self._untrack(bar)
