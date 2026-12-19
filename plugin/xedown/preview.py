"""WebKit-backed preview surface. Owns the WebView and its handlers."""

import json
import urllib.parse

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")

from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2

from . import a11y, pageready, richcopy, sourcesync, zoom

_MESSAGE_HANDLER = "xedown"


# X11's number for the mouse's back (thumb) button.
_BACK_BUTTON = 8


class _FormattedClipboard:
    """Owns the clipboard while it holds a formatted copy.

    PyGObject cannot reach `gtk_clipboard_set_with_data`, which is what
    offering more than one format through `Gtk.Clipboard` takes; GTK's
    selection API on a widget of our own does the same job. The receiver
    asks for `text/html` or for plain text and gets the matching half.
    """

    _HTML = 1
    _TEXT = 2

    def __init__(self):
        self._widget = Gtk.Invisible()
        self._html = b""
        self._text = ""
        self._handler = self._widget.connect("selection-get", self._on_get)

    def offer(self, html, text):
        clipboard = Gdk.SELECTION_CLIPBOARD
        self._html = html.encode("utf-8")
        self._text = text
        if not Gtk.selection_owner_set(
            self._widget, clipboard, Gtk.get_current_event_time()
        ):
            return False
        Gtk.selection_clear_targets(self._widget, clipboard)
        Gtk.selection_add_target(
            self._widget, clipboard, Gdk.Atom.intern("text/html", False), self._HTML
        )
        for name in ("UTF8_STRING", "text/plain;charset=utf-8", "text/plain", "STRING"):
            Gtk.selection_add_target(
                self._widget, clipboard, Gdk.Atom.intern(name, False), self._TEXT
            )
        return True

    def _on_get(self, _widget, data, info, _time):
        if info == self._HTML:
            data.set(Gdk.Atom.intern("text/html", False), 8, self._html)
        else:
            data.set_text(self._text, -1)

    def destroy(self):
        if self._handler:
            self._widget.disconnect(self._handler)
            self._handler = None
        self._widget.destroy()


class PreviewView:
    """Wraps a WebView. Not a widget subclass — `widget` is the thing to pack."""

    # A code block larger than this is a pathology, not a copy. Refused
    # rather than shipped through the message channel and into the
    # clipboard, and reported as a failure so the button says so.
    MAX_COPY_CHARS = 1024 * 1024
    # More code blocks than any document has; a longer list from the page is
    # nonsense, and is dropped rather than stored.
    MAX_WRAPPED_BLOCKS = 10000

    def __init__(
        self,
        on_link=None,
        on_image_error=None,
        on_search=None,
        on_zoom=None,
        on_scroll=None,
    ):
        self.on_link = on_link
        # Called with no arguments after every scroll report from the page,
        # once `last_scroll` and `last_anchor` hold it. Side by side reads
        # it to move the source pane.
        self.on_scroll = on_scroll
        # Whether the page reports scrolling every frame rather than every
        # 120ms. Kept here, like the search, because a reload starts a
        # fresh page that has to be told again.
        self._follow = False
        self.on_image_error = on_image_error
        self.on_search = on_search
        # Called with whole zoom steps (positive is in) for Ctrl+wheel. The
        # preview only reports the gesture; the controller owns the level,
        # because one level is shared by every open preview.
        self.on_zoom = on_zoom
        self._wheel = zoom.WheelAccumulator()
        self.last_scroll = 0.0
        # Where the reader is, as a `sourcesync.Anchor`, from the same
        # message as `last_scroll`; None when the page has no line tags (an
        # error page, a deferred large document) or has not reported yet.
        self.last_anchor = None
        # The page is showing a footnote's preview or an image full size,
        # which Escape closes; the page says so as each opens and closes.
        self.overlay_open = False
        self._loaded = False
        self._pending_scroll = 0.0
        # A buffer line and the buffer's line count to restore on the next
        # page ready, ahead of `_pending_scroll`; None to use the fraction.
        self._pending_line = None
        # Remembered so a full page load can re-issue it: a fresh page is a
        # fresh JS context. Body swaps need no help -- preview.js re-applies
        # the search itself.
        self._search_request = None
        # Which code blocks the reader wrapped, by position. Kept here rather
        # than in the page because a full load -- switching back to Preview
        # after editing in Markdown mode, a theme change -- starts a fresh
        # script that remembers nothing. Re-issued on every page ready.
        self._wrapped_blocks = []
        # xed's tab width, once the controller has said it. Re-issued on
        # every page ready: a modeline can move it while a reload is in
        # flight, and the call would land on the outgoing page.
        self._tab_size = None
        # Whichever of the page's "ready" message or LoadEvent.FINISHED
        # arrives first does the post-load work. Reset on every
        # `load_document`, not only here, or the second document loaded into
        # this view would never restore its scroll. The gating rules live in
        # `pageready.py`, where they can be unit tested.
        self._page_ready = pageready.PageReadyGate()

        self._content_manager = WebKit2.UserContentManager()
        self._content_manager.register_script_message_handler(_MESSAGE_HANDLER)
        self._message_handler_id = self._content_manager.connect(
            "script-message-received::" + _MESSAGE_HANDLER, self._on_script_message
        )

        self.widget = WebKit2.WebView.new_with_user_content_manager(
            self._content_manager
        )
        self.widget.set_hexpand(True)
        self.widget.set_vexpand(True)

        accessible = self.widget.get_accessible()
        if accessible is not None:
            # Focus lands here on every switch into Preview, so this name is
            # what a screen reader reads at the moment the mode changes.
            accessible.set_name(a11y.NAMES["preview"])

        settings = self.widget.get_settings()
        settings.set_property("enable-javascript", True)
        settings.set_property("enable-developer-extras", False)
        settings.set_property("enable-html5-database", False)
        settings.set_property("enable-html5-local-storage", False)
        settings.set_property("enable-page-cache", False)
        settings.set_property("enable-write-console-messages-to-stdout", False)
        settings.set_property("javascript-can-access-clipboard", False)

        self._policy_handler_id = self.widget.connect(
            "decide-policy", self._on_decide_policy
        )
        self._context_menu_handler_id = self.widget.connect(
            "context-menu", self._on_context_menu
        )
        self._load_changed_handler_id = self.widget.connect(
            "load-changed", self._on_load_changed
        )
        # Connected rather than connected-after: "scroll-event" is RUN_LAST,
        # so this runs ahead of WebKit's own handler, and returning True is
        # what keeps a Ctrl+wheel turn from also scrolling the page.
        self._scroll_handler_id = self.widget.connect(
            "scroll-event", self._on_scroll_event
        )
        # The mouse's back button never reaches the page: WebKit takes it as
        # history navigation, which a page loaded from a string has none
        # of. Caught here, ahead of WebKit for the same reason as above.
        self._button_handler_id = self.widget.connect(
            "button-press-event", self._on_button_press
        )
        # "Copy with Formatting" in the context menu. The clipboard owner is
        # made on first use: most previews never copy anything.
        self._formatted_clipboard = None
        self._copy_formatted_action = Gio.SimpleAction.new(
            "xedown-copy-formatted", None
        )
        self._copy_formatted_action.connect(
            "activate", lambda *_args: self.copy_formatted(self._copy_whole)
        )
        # What the menu item said: the selection, or the whole document.
        self._copy_whole = True

    def load_document(self, html, base_uri=None, restore_scroll=0.0, restore_line=None):
        """Load a complete page. Resets scroll reporting.

        `load_html` is asynchronous, so a scroll fraction to apply once the
        new page is actually in the DOM is remembered here rather than set
        immediately — setting it right after this call would run against
        the outgoing page, not the one being loaded.

        `restore_line` is `(line, line_count)` to put a buffer line at the
        top instead -- a switch from Markdown mode -- with `restore_scroll`
        still the fallback for a page that carries no line tags.
        """
        self.last_scroll = 0.0
        self.last_anchor = None
        self.overlay_open = False
        self._loaded = False
        self._pending_scroll = restore_scroll
        self._pending_line = restore_line
        self._page_ready.reset()
        self.widget.load_html(html, base_uri)

    def update_body(self, fragment_html, text_direction=None):
        """Swap the body in place, preserving scroll, without a reload.

        The direction travels with the fragment rather than through a setter
        of its own: under `auto` it is decided by the content, so a body that
        changes can change it, and the two must never be applied a frame
        apart. `None` leaves the loaded page's own direction alone.
        """
        script = (
            "if (window.xedown) { window.xedown.replaceBody("
            + json.dumps(fragment_html)
            + ", "
            + json.dumps(text_direction)
            + "); }"
        )
        self._run(script)

    def _loading(self):
        """A page is on its way and has not yet had its scroll restored."""
        return not self._page_ready.settled

    def set_scroll(self, fraction):
        if self._loading():
            # The page this would run in is about to be replaced; the one
            # replacing it takes the newest request instead.
            self._pending_scroll = fraction
            self._pending_line = None
            return
        self._run(
            f"if (window.xedown) {{ window.xedown.setScroll({json.dumps(fraction)}); }}"
        )

    def scroll_to_line(self, line, line_count, fallback):
        """Put buffer line `line` (fractional) at the top of the view.

        `fallback` is the scroll fraction the page uses when it has no line
        tags to place `line` by.

        While a page is loading this becomes the place it opens at: side by
        side, xed can move the source -- restoring a remembered position --
        before the preview's first page is ready, and that move must not be
        lost to a script run against a page on its way out.
        """
        if self._loading():
            self._pending_line = (line, line_count)
            self._pending_scroll = fallback
            return
        self._run(
            "if (window.xedown) { window.xedown.scrollToLine("
            + ", ".join(
                json.dumps(float(v)) for v in (line, max(0, line_count), fallback)
            )
            + "); }"
        )

    def set_follow(self, follow):
        """Report scrolling every frame (side by side) or every 120ms.

        Another pane follows this one's reports, and a pane that follows
        eight times a second visibly stutters behind the one being scrolled.
        """
        self._follow = bool(follow)
        self._run(
            "if (window.xedown && window.xedown.setFollow) { "
            f"window.xedown.setFollow({json.dumps(self._follow)}); }}"
        )

    def set_metrics(self, width_rem, size_px):
        """Apply a content width and text size to the loaded page, in place.

        No reload: these are two custom properties the stylesheet already
        reads. CSP's `style-src` governs inline styles the HTML parser
        encounters, not programmatic CSSOM writes, so the nonce-only policy
        permits this — the integration probe reads the computed value back
        out of the page to keep that an observation rather than a claim.
        """
        script = (
            "if (window.xedown) { window.xedown.setMetrics("
            + json.dumps(float(width_rem))
            + ", "
            + json.dumps(float(size_px))
            + "); }"
        )
        self._run(script)

    def set_zoom(self, percent):
        """Zoom the whole page to `percent`, the way a browser does.

        WebKit's own zoom level rather than anything in the page: it scales
        text, images and the content column together, needs no script or
        CSP change, and belongs to the WebView rather than the document, so
        a full reload or an error page keeps it without being told again.
        """
        level = zoom.factor(percent)
        if abs(self.widget.get_zoom_level() - level) > 1e-6:
            self.widget.set_zoom_level(level)

    def _on_button_press(self, _view, event):
        if event.button == _BACK_BUTTON:
            self.go_back()
            return True
        return False

    def _on_scroll_event(self, _view, event):
        """Ctrl+wheel zooms; every other scroll is WebKit's."""
        modifiers = event.state & Gtk.accelerator_get_default_mod_mask()
        if modifiers != Gdk.ModifierType.CONTROL_MASK or self.on_zoom is None:
            self._wheel.reset()
            return False
        direction = event.direction
        if direction == Gdk.ScrollDirection.SMOOTH:
            ok, _dx, dy = event.get_scroll_deltas()
            if not ok or dy == 0:
                return False  # sideways: leave Ctrl+horizontal scroll alone
            steps = self._wheel.feed(dy)
        elif event.get_pointer_emulated():
            # GDK's discrete twin of a smooth event already counted above;
            # acting on both would zoom two steps per notch.
            return True
        elif direction == Gdk.ScrollDirection.UP:
            steps = 1
        elif direction == Gdk.ScrollDirection.DOWN:
            steps = -1
        else:
            return False
        if steps:
            self.on_zoom(steps)
        return True

    def set_config(self, code_copy_buttons, image_display):
        """Tell an already-loaded page what the settings now say.

        The same two values a fresh page receives in its `window.xedownConfig`
        block, so the two routes cannot disagree. No reload: copy buttons are
        added or removed in place, and the image display mode only affects
        the client-side fallback, since the body itself is re-rendered by the
        controller.
        """
        payload = json.dumps(
            {"codeCopy": bool(code_copy_buttons), "imageFallback": str(image_display)}
        )
        self._run(f"if (window.xedown) {{ window.xedown.setConfig({payload}); }}")

    def set_image_message(self, src, text):
        """Tell the page why one image did not load."""
        self._run(
            "if (window.xedown) { window.xedown.setImageMessage("
            + json.dumps(src)
            + ", "
            + json.dumps(text)
            + "); }"
        )

    def remember_place(self):
        """Let Alt+Left come back here: called before a jump the page does
        not make itself (an anchor jump remembers on its own)."""
        self._run("if (window.xedown) { window.xedown.rememberPlace(); }")

    def dismiss(self):
        """Close what the page is showing over itself."""
        self.overlay_open = False
        self._run("if (window.xedown) { window.xedown.dismiss(); }")

    def go_back(self):
        """Return to where the reader was before their last jump."""
        self._run("if (window.xedown) { window.xedown.goBack(); }")

    def scroll_to_anchor(self, anchor):
        self._run(
            f"if (window.xedown) {{ window.xedown.scrollToAnchor({json.dumps(anchor)}); }}"
        )

    def search(self, query, case_sensitive, token):
        """Ask the page to mark `query`. The count comes back as a message.

        `run_javascript` cannot be awaited, which is why the token travels
        with the request and comes back with the answer: without it the count
        for `he` can arrive after the count for `hell` and overwrite it.
        """
        self._search_request = (query, bool(case_sensitive), int(token))
        self._run(
            "if (window.xedown) { window.xedown.search("
            + json.dumps(query)
            + ", "
            + json.dumps(bool(case_sensitive))
            + ", "
            + json.dumps(int(token))
            + "); }"
        )

    def rearm_search(self, query, case_sensitive, token):
        """Update the pending-request bookkeeping without touching the page.

        Used when the page a request would go to is already on its way out
        (an error page about to replace it): there is nothing to usefully
        ask right now, and `search()` would ask it anyway -- `load_html`'s
        navigation is asynchronous, so at the moment this is called the OLD
        page can still be the one actually loaded, and `search()`'s
        immediate `run_javascript` would land on it, not on nothing. That
        produces a real answer for a page that is already gone, tagged with
        the token this request is arming -- which is exactly the token the
        session will accept, so it would overwrite the "no matches" answer
        this call exists to protect. Setting `_search_request` directly,
        with no page interaction, is what makes the *next* page's own
        `LoadEvent.FINISHED` reissue this request with a current token
        (see `_on_load_changed` below), without asking the current page
        anything at all.
        """
        self._search_request = (query, bool(case_sensitive), int(token))

    def set_search_index(self, index):
        """Make match `index` the current one, and scroll it into view."""
        self._run(
            "if (window.xedown) { window.xedown.setSearchIndex("
            + json.dumps(int(index))
            + "); }"
        )

    def clear_search(self):
        """Take every mark back out of the page."""
        self._search_request = None
        self._run("if (window.xedown) { window.xedown.clearSearch(); }")

    def copy_selection(self):
        """Copy the page's selection, on xedown's behalf.

        Runs in the UI process, which is what keeps the existing restriction
        intact: `javascript-can-access-clipboard` stays off and nothing in
        the page gains clipboard access of its own. The code-block copy
        channel above exists precisely because the page has none, and is
        untouched by this.
        """
        self.widget.execute_editing_command(WebKit2.EDITING_COMMAND_COPY)

    def select_all(self):
        """Select the rendered document."""
        self.widget.execute_editing_command(WebKit2.EDITING_COMMAND_SELECT_ALL)

    def set_tab_size(self, columns):
        """Draw tabs in fenced code at `columns`, in place.

        The same route as `set_metrics`: a custom property the stylesheet
        already reads. `columns` is clamped by the caller and checked again
        by the page.
        """
        self._tab_size = int(columns)
        self._run(
            "if (window.xedown && window.xedown.setTabSize) { "
            f"window.xedown.setTabSize({json.dumps(self._tab_size)}); }}"
        )

    def _run(self, script):
        try:
            self.widget.run_javascript(script, None, None, None)
        except GLib.Error:
            pass  # the view is being torn down

    def _on_script_message(self, _manager, message):
        try:
            payload = json.loads(message.get_js_value().to_string())
        except (ValueError, AttributeError):
            return
        if not isinstance(payload, dict):
            return
        kind = payload.get("type")
        if kind == "scroll":
            try:
                self.last_scroll = float(payload.get("value") or 0.0)
            except (TypeError, ValueError):
                pass
            self.last_anchor = sourcesync.parse_anchor(payload.get("anchor"))
            if self.on_scroll is not None:
                self.on_scroll()
        elif kind == "imageError" and self.on_image_error is not None:
            self.on_image_error(payload.get("src") or "")
        elif kind == "search" and self.on_search is not None:
            try:
                count = int(payload.get("count") or 0)
                token = int(payload.get("token") or 0)
            except (TypeError, ValueError):
                return
            self.on_search(count, bool(payload.get("capped")), token)
        elif kind == "copy":
            self._copy_to_clipboard(payload.get("token"), payload.get("text"))
        elif kind == "wrap":
            self._note_wrapped(payload.get("blocks"))
        elif kind == "ready":
            self._on_page_ready()
        elif kind == "overlay":
            self.overlay_open = payload.get("open") is True

    def _note_wrapped(self, blocks):
        """Remember the page's list of wrapped code blocks, if it is one."""
        if not isinstance(blocks, list) or len(blocks) > self.MAX_WRAPPED_BLOCKS:
            return
        if not all(
            isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in blocks
        ):
            return
        self._wrapped_blocks = sorted(set(blocks))

    def _copy_to_clipboard(self, token, text):
        """Put a code block on the clipboard on the page's behalf.

        The page has no clipboard access of its own — `javascript-can-access-
        clipboard` stays off, so nothing running in the preview can read or
        write it — which makes this the only route, and it is one-way:
        xedown writes what the page asked to copy and never reads anything
        back out.

        Failure is answered, never raised: the button says "Copy failed"
        rather than sitting on "Copy" as though the click did nothing.
        """
        ok = False
        if isinstance(text, str) and len(text) <= self.MAX_COPY_CHARS:
            try:
                clipboard = Gtk.Clipboard.get_default(self.widget.get_display())
                clipboard.set_text(text, -1)
                ok = True
            except Exception:  # noqa: BLE001 - a failed copy is reported, not raised
                ok = False
        self.copy_result(token, ok)

    def copy_result(self, token, ok):
        """Tell the page how its copy went, so the button can confirm it."""
        self._run(
            "if (window.xedown) { window.xedown.copyResult("
            + json.dumps(token)
            + ", "
            + json.dumps(bool(ok))
            + "); }"
        )

    def _on_decide_policy(self, _view, decision, decision_type):
        if decision_type != WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            return False
        action = decision.get_navigation_action()
        uri = action.get_request().get_uri()

        # The initial load_html navigation must proceed.
        if not self._loaded:
            self._loaded = True
            decision.use()
            return True

        decision.ignore()
        if self.on_link is not None:
            self.on_link(self._as_link_target(uri))
        return True

    def _on_context_menu(self, _view, menu, _event, hit_test):
        """A reading menu, not a browser's.

        Rebuilt from empty rather than filtered: WebKit's default menu grows
        entries between versions, and a filter would quietly let a new one
        through. Copy only when there is something selected to copy; nothing
        for links, images, frames, navigation or developer tools.
        """
        menu.remove_all()
        if hit_test.context_is_selection():
            menu.append(
                WebKit2.ContextMenuItem.new_from_stock_action(
                    WebKit2.ContextMenuAction.COPY
                )
            )
        self._copy_whole = not hit_test.context_is_selection()
        menu.append(
            WebKit2.ContextMenuItem.new_from_gaction(
                self._copy_formatted_action,
                (
                    "Copy Document with Formatting"
                    if self._copy_whole
                    else "Copy with Formatting"
                ),
                None,
            )
        )
        menu.append(
            WebKit2.ContextMenuItem.new_from_stock_action(
                WebKit2.ContextMenuAction.SELECT_ALL
            )
        )
        return False

    def copy_formatted(self, whole=False):
        """Put the selection -- or the whole document, when `whole` or when
        nothing is selected -- on the clipboard as HTML and plain text, to
        paste with its formatting elsewhere.

        The page only gathers the fragment; cleaning it is `richcopy`'s, and
        the clipboard is written here, in the UI process -- the page still
        has no clipboard access of its own.
        """
        script = (
            "window.xedown ? window.xedown.copyFragment("
            + json.dumps(bool(whole))
            + ") : '\"\"'"
        )

        def finish(view, result):
            try:
                if hasattr(view, "evaluate_javascript_finish"):
                    value = view.evaluate_javascript_finish(result)
                else:
                    value = view.run_javascript_finish(result).get_js_value()
                fragment = json.loads(value.to_string())
            except (GLib.Error, ValueError, TypeError):
                return
            built = richcopy.build(fragment)
            if built is None:
                return
            if self._formatted_clipboard is None:
                self._formatted_clipboard = _FormattedClipboard()
            self._formatted_clipboard.offer(*built)

        if hasattr(self.widget, "evaluate_javascript"):
            self.widget.evaluate_javascript(script, -1, None, None, None, finish)
        else:
            self.widget.run_javascript(script, None, finish)

    def _as_link_target(self, uri):
        """Recover a bare `#fragment` for an in-page anchor click.

        WebKit never delivers `href="#section"` back verbatim: it resolves
        the link against the page's own URI first, so `on_link` would
        otherwise see something like `file:///…/docs/#section` (or, for an
        unsaved document, `about:blank#section`) — indistinguishable from a
        link to a different page at first glance, and in fact misclassified
        as one by `classify_link`, which only recognises a leading `#`.

        A same-document navigation is detected by comparing `uri` and the
        WebView's current URI with any fragment stripped; when they match,
        the bare fragment (possibly empty, for a link to the page itself or
        a lone `#`) is handed back so the existing anchor-scrolling path can
        take over instead.
        """
        base = self.widget.get_uri() or "about:blank"
        stripped_uri, fragment = urllib.parse.urldefrag(uri)
        stripped_base, _base_fragment = urllib.parse.urldefrag(base)
        if stripped_uri == stripped_base:
            return "#" + fragment
        return uri

    def _on_load_changed(self, _view, load_event):
        if load_event == WebKit2.LoadEvent.COMMITTED:
            self._page_ready.commit()
        elif load_event == WebKit2.LoadEvent.FINISHED:
            self._on_page_ready()

    def _on_page_ready(self):
        """Restore scroll and re-issue a search, once per load.

        Driven by whichever arrives first: the page's own DOMContentLoaded
        message, or `LoadEvent.FINISHED`. They are not interchangeable --
        FINISHED waits for every subresource, so a remote image still in
        flight would hold back the scroll restore for as long as the fetch
        takes. `self._page_ready.ready()` is what actually decides "first,
        and only once" -- including the narrowing against a stale signal from
        an outgoing page; see pageready.py for why that narrows the race
        rather than closing it.
        """
        if not self._page_ready.ready():
            return
        if self._follow:
            self.set_follow(True)
        # Before wrapping, which hangs each line by its tabbed indentation.
        if self._tab_size is not None:
            self.set_tab_size(self._tab_size)
        # Before the scroll restore and the search: wrapping changes the
        # page's height and its text nodes, and both of those read them.
        if self._wrapped_blocks:
            self._run(
                "if (window.xedown && window.xedown.setWrapped) { "
                "window.xedown.setWrapped(" + json.dumps(self._wrapped_blocks) + "); }"
            )
        if self._pending_line is not None:
            line, line_count = self._pending_line
            self.scroll_to_line(line, line_count, self._pending_scroll)
        else:
            self.set_scroll(self._pending_scroll)
        self._pending_scroll = 0.0
        self._pending_line = None
        # A reload (theme change, revert, external change) replaced the JS
        # context, so a search that is still live has to be asked for
        # again -- the page has no memory of it.
        if self._search_request is not None:
            self.search(*self._search_request)

    def destroy(self):
        for owner, handler_id in (
            (self.widget, self._policy_handler_id),
            (self.widget, self._context_menu_handler_id),
            (self.widget, self._load_changed_handler_id),
            (self.widget, self._scroll_handler_id),
            (self.widget, self._button_handler_id),
            (self._content_manager, self._message_handler_id),
        ):
            if handler_id:
                owner.disconnect(handler_id)
        self._policy_handler_id = None
        self._context_menu_handler_id = None
        self._load_changed_handler_id = None
        self._scroll_handler_id = None
        self._button_handler_id = None
        self._message_handler_id = None
        self._content_manager.unregister_script_message_handler(_MESSAGE_HANDLER)
        if self._formatted_clipboard is not None:
            self._formatted_clipboard.destroy()
            self._formatted_clipboard = None
        self.on_link = None
        self.on_image_error = None
        self.on_search = None
        self.on_zoom = None
        self.on_scroll = None
        self._search_request = None
        self._wrapped_blocks = []
        self.widget.destroy()
