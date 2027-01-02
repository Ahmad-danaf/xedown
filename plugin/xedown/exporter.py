"""Printing and exporting the rendered document. Host-bound: GTK and WebKit2.

Every job renders the document again into a page of its own, in an
offscreen WebView, rather than printing the preview the reader is looking
at: paper wants the theme's light variant whatever the desktop is doing, no
interface, and a title, and the live preview must not flicker or lose its
place to get them.

Three jobs share that page:

- Print runs WebKit's own print dialog.
- PDF prints straight to a file through GTK's "Print to File" printer, into
  a hidden temporary name beside the destination that is renamed into place
  only once the job has finished -- a failed export never leaves half a PDF
  where the reader asked for one.
- HTML reads the highlighted code back out of the page and hands it to the
  pure `export.build_html`, which renders the file's own body.

What a job decides is in `export.py`, where it can be tested; this module
only drives the widgets.
"""

import json
import os

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gio, GLib, Gtk, WebKit2

from . import export

PRINT = "print"
PDF = "pdf"
HTML = "html"

# Page margins, in millimetres: top, right, bottom, left. Generous enough to
# read as a document rather than a screenshot, and inside every printer's
# unprintable border.
MARGINS_MM = (18.0, 16.0, 18.0, 16.0)

# Long enough for a document with many local images; a page that has not
# finished loading by then is reported rather than waited on forever.
LOAD_TIMEOUT_S = 30

# The width the page is laid out at before printing scales it to the paper.
# Only the offscreen window sees it.
_LAYOUT_SIZE = (816, 1056)

# The settings the reader last chose in the print dialog, for the rest of
# this xed session -- the same thing every GTK application's dialog does.
_last_print_settings = None


def file_printer_name():
    """GTK's "Print to File" printer, by the name GTK itself gives it.

    The file backend names that printer through gettext in GTK's own
    domain, so under a translated desktop the name is translated. Looked up
    the same way here, in the same process and locale, it is the same
    string. A name that matches no printer fails the job with "Printer not
    found" -- it never falls back to a physical printer.
    """
    return GLib.dgettext("gtk30", "Print to File")


def page_setup():
    setup = Gtk.PageSetup()
    setup.set_paper_size(Gtk.PaperSize.new(Gtk.PaperSize.get_default()))
    top, right, bottom, left = MARGINS_MM
    setup.set_top_margin(top, Gtk.Unit.MM)
    setup.set_right_margin(right, Gtk.Unit.MM)
    setup.set_bottom_margin(bottom, Gtk.Unit.MM)
    setup.set_left_margin(left, Gtk.Unit.MM)
    return setup


class PaperPage:
    """A rendered page nobody sees, for one print or export job.

    `on_ready(page)` runs once, on the main loop, after the page has
    finished loading -- images included, which is why it waits for WebKit's
    FINISHED rather than the page's own early "ready" message. `on_failed`
    gets a message instead if the page cannot load. `destroy()` is safe at
    any point and more than once.
    """

    def __init__(self, html, base_uri, on_ready, on_failed):
        self._on_ready = on_ready
        self._on_failed = on_failed
        self._settled = False
        self._window = Gtk.OffscreenWindow()
        self._window.set_default_size(*_LAYOUT_SIZE)
        self.view = WebKit2.WebView()
        settings = self.view.get_settings()
        settings.set_property("enable-javascript", True)
        settings.set_property("enable-developer-extras", False)
        settings.set_property("enable-html5-database", False)
        settings.set_property("enable-html5-local-storage", False)
        settings.set_property("enable-page-cache", False)
        settings.set_property("enable-write-console-messages-to-stdout", False)
        settings.set_property("javascript-can-access-clipboard", False)
        self._window.add(self.view)
        self._handlers = [
            self.view.connect("load-changed", self._on_load_changed),
            self.view.connect("load-failed", self._on_load_failed),
            self.view.connect("decide-policy", self._on_decide_policy),
        ]
        self._timeout_id = GLib.timeout_add_seconds(LOAD_TIMEOUT_S, self._on_timeout)
        self._idle_id = None
        self._window.show_all()
        self.view.load_html(html, base_uri)

    def _on_decide_policy(self, _view, decision, decision_type):
        # Nothing on this page is ever followed: the one navigation it makes
        # is the load_html above, which does not come through here.
        if decision_type == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            action = decision.get_navigation_action()
            if action.get_navigation_type() != WebKit2.NavigationType.OTHER:
                decision.ignore()
                return True
        if decision_type == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
            decision.ignore()
            return True
        return False

    def _on_load_changed(self, _view, event):
        if event == WebKit2.LoadEvent.FINISHED and not self._settled:
            self._settled = True
            self._cancel_timeout()
            # One more turn, so layout has run against the finished page.
            self._idle_id = GLib.idle_add(self._deliver_ready)

    def _deliver_ready(self):
        self._idle_id = None
        if not self._window:
            return False
        deadline = getattr(self, "_mermaid_deadline", None)
        if deadline is None:
            deadline = GLib.get_monotonic_time() + 8 * 1000 * 1000
            self._mermaid_deadline = deadline

        def after_pending(pending):
            if not self._window:
                return
            try:
                count = int(pending) if pending is not None else 0
            except (TypeError, ValueError):
                count = 0
            if count <= 0 or GLib.get_monotonic_time() >= deadline:
                self._on_ready(self)
            else:
                self._idle_id = GLib.timeout_add(50, self._deliver_ready)

        self._run_js_json(
            "(function(){return (window.xedown&&window.xedown.mermaidPendingCount)?window.xedown.mermaidPendingCount():0;})()",
            after_pending,
        )
        return False

    def _on_load_failed(self, _view, _event, _uri, error):
        self._fail(error.message if error is not None else "the page did not load")
        return True

    def _on_timeout(self):
        self._timeout_id = None
        self._fail("the page took too long to load")
        return False

    def _fail(self, message):
        if self._settled:
            return
        self._settled = True
        self._cancel_timeout()
        self._on_failed(message)

    def _cancel_timeout(self):
        if self._timeout_id is not None:
            GLib.source_remove(self._timeout_id)
            self._timeout_id = None

    def _run_js_json(self, script, callback):
        def finish(view, result):
            try:
                if hasattr(view, "evaluate_javascript_finish"):
                    value = view.evaluate_javascript_finish(result)
                else:
                    value = view.run_javascript_finish(result).get_js_value()
                data = json.loads(value.to_string())
            except (GLib.Error, ValueError, TypeError, AttributeError):
                data = None
            callback(data)

        if hasattr(self.view, "evaluate_javascript"):
            self.view.evaluate_javascript(script, -1, None, None, None, finish)
        else:
            self.view.run_javascript(script, None, finish)

    def read_highlighted_code(self, callback):
        """`callback(list_or_None)` with the page's highlighted code blocks."""
        script = (
            "window.xedown && window.xedown.highlightedCode"
            " ? window.xedown.highlightedCode() : 'null'"
        )
        self._run_js_json(script, callback)

    def read_rendered_mermaid(self, callback):
        """`callback(list_or_None)` with rendered Mermaid blocks, in order."""
        script = (
            "(function(){"
            " if(!window.xedown||!window.xedown.renderedMermaidBlocks) return 'null';"
            " var out=window.xedown.renderedMermaidBlocks();"
            " if(typeof out==='string') return out;"
            " return JSON.stringify(out);"
            "})()"
        )

        deadline = GLib.get_monotonic_time() + 5 * 1000 * 1000

        def poll():
            if self._settled and self._window is None:
                callback(None)
                return False

            def after_pending(pending):
                if self._window is None:
                    callback(None)
                    return
                try:
                    count = int(pending) if pending is not None else 0
                except (TypeError, ValueError):
                    count = 0
                if count <= 0 or GLib.get_monotonic_time() >= deadline:
                    self._run_js_json(script, callback)
                else:
                    GLib.timeout_add(50, poll)

            self._run_js_json(
                "(function(){return (window.xedown&&window.xedown.mermaidPendingCount)?window.xedown.mermaidPendingCount():0;})()",
                after_pending,
            )
            return False

        GLib.timeout_add(0, poll)

    def destroy(self):
        self._settled = True
        self._cancel_timeout()
        if self._idle_id is not None:
            GLib.source_remove(self._idle_id)
            self._idle_id = None
        for handler_id in self._handlers:
            self.view.disconnect(handler_id)
        self._handlers = []
        if self._window is not None:
            self._window.destroy()
            self._window = None


class PrintJob:
    """One WebKit print operation, kept alive until it finishes or fails.

    `on_done(error)` runs exactly once: None on success or a cancelled
    dialog (`cancelled` tells the two apart), else a message.
    """

    def __init__(self, page, on_done):
        self._page = page
        self._on_done = on_done
        self._operation = None
        self._handlers = []
        self._error = None
        self._finished = False
        self.cancelled = False
        # A file the job writes into before it is renamed into place; the
        # owner removes whatever is still named here when it lets go.
        self.temporary = None

    def _start(self):
        operation = WebKit2.PrintOperation.new(self._page.view)
        operation.set_page_setup(page_setup())
        self._handlers = [
            operation.connect("failed", self._on_failed),
            operation.connect("finished", self._on_finished),
        ]
        self._operation = operation
        return operation

    def run_dialog(self, parent):
        global _last_print_settings
        operation = self._start()
        if _last_print_settings is not None:
            operation.set_print_settings(_last_print_settings)
        response = operation.run_dialog(parent)
        if response == WebKit2.PrintOperationResponse.CANCEL:
            self.cancelled = True
            self._complete()
            return
        _last_print_settings = operation.get_print_settings()

    def print_to_pdf(self, path):
        operation = self._start()
        settings = Gtk.PrintSettings()
        settings.set_printer(file_printer_name())
        settings.set(Gtk.PRINT_SETTINGS_OUTPUT_FILE_FORMAT, "pdf")
        settings.set(
            Gtk.PRINT_SETTINGS_OUTPUT_URI, Gio.File.new_for_path(path).get_uri()
        )
        operation.set_print_settings(settings)
        operation.print_()

    def _on_failed(self, _operation, error):
        self._error = error.message if error is not None else "printing failed"

    def _on_finished(self, _operation):
        # "failed" is always followed by "finished"; report once, here.
        GLib.idle_add(self._complete)

    def _complete(self):
        if self._finished:
            return False
        self._finished = True
        self.dispose()
        self._on_done(self._error)
        return False

    def dispose(self):
        if self._operation is not None:
            for handler_id in self._handlers:
                self._operation.disconnect(handler_id)
            self._handlers = []
            self._operation = None


def choose_destination(parent, kind, document_path, title):
    """The path the reader chose for a `kind` export, or None.

    Offers the document's own folder and name. The chooser's own overwrite
    confirmation covers what was typed; an extension added afterwards gets
    its own, so typing "notes" never silently replaces an existing
    "notes.pdf".
    """
    labels = {
        PDF: ("Export as PDF", "PDF documents", "*.pdf"),
        HTML: ("Export as HTML", "Web pages", "*.html"),
    }
    heading, filter_name, pattern = labels[kind]
    chooser = Gtk.FileChooserNative.new(
        heading, parent, Gtk.FileChooserAction.SAVE, "_Export", "_Cancel"
    )
    chooser.set_do_overwrite_confirmation(True)
    chooser.set_current_name(export.suggested_name(document_path, kind, title=title))
    folder = os.path.dirname(document_path) if document_path else None
    chooser.set_current_folder(folder or GLib.get_home_dir())
    only = Gtk.FileFilter()
    only.set_name(filter_name)
    only.add_pattern(pattern)
    if kind == HTML:
        only.add_pattern("*.htm")
    chooser.add_filter(only)
    everything = Gtk.FileFilter()
    everything.set_name("All files")
    everything.add_pattern("*")
    chooser.add_filter(everything)
    try:
        if chooser.run() != Gtk.ResponseType.ACCEPT:
            return None
        chosen = chooser.get_filename()
    finally:
        chooser.destroy()
    if not chosen:
        return None
    path = export.with_extension(chosen, kind)
    if path != chosen and os.path.exists(path) and not _confirm_replace(parent, path):
        return None
    return path


def _confirm_replace(parent, path):
    dialog = Gtk.MessageDialog(
        transient_for=parent,
        modal=True,
        message_type=Gtk.MessageType.QUESTION,
        buttons=Gtk.ButtonsType.NONE,
        text=f"“{os.path.basename(path)}” already exists. Replace it?",
    )
    dialog.format_secondary_text(
        "A file with this name already exists in "
        f"“{os.path.basename(os.path.dirname(path)) or path}”. "
        "Replacing it overwrites its contents."
    )
    dialog.add_button("_Cancel", Gtk.ResponseType.CANCEL)
    replace = dialog.add_button("_Replace", Gtk.ResponseType.ACCEPT)
    replace.get_style_context().add_class("destructive-action")
    dialog.set_default_response(Gtk.ResponseType.CANCEL)
    try:
        return dialog.run() == Gtk.ResponseType.ACCEPT
    finally:
        dialog.destroy()


def open_file(path, parent=None):
    """Open `path` in the reader's default application for it."""
    uri = Gio.File.new_for_path(path).get_uri()
    try:
        Gtk.show_uri_on_window(parent, uri, Gtk.get_current_event_time())
    except GLib.Error:
        pass


def show_in_folder(path, parent=None):
    """Reveal `path` in the file manager, selected; else open its folder."""
    uri = Gio.File.new_for_path(path).get_uri()
    try:
        Gio.DBusProxy.new_for_bus_sync(
            Gio.BusType.SESSION,
            Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES
            | Gio.DBusProxyFlags.DO_NOT_CONNECT_SIGNALS,
            None,
            "org.freedesktop.FileManager1",
            "/org/freedesktop/FileManager1",
            "org.freedesktop.FileManager1",
            None,
        ).call_sync(
            "ShowItems",
            GLib.Variant("(ass)", ([uri], "")),
            Gio.DBusCallFlags.NONE,
            2000,
            None,
        )
        return
    except GLib.Error:
        pass
    open_file(os.path.dirname(path), parent)


class ExportNotice(Gtk.InfoBar):
    """The line under the mode bar that says how a job went.

    Progress shows a spinner; success names the file and offers Open and
    Show in Folder; failure says why in the reader's terms. A success
    notice dismisses itself after a while; a failure waits to be read.
    """

    _OPEN = 1
    _SHOW = 2
    _AUTO_HIDE_S = 12

    def __init__(self):
        super().__init__()
        self.set_no_show_all(True)
        self.set_show_close_button(True)
        self._spinner = Gtk.Spinner()
        self._label = Gtk.Label(xalign=0)
        self._label.set_line_wrap(True)
        self._label.set_selectable(False)
        box = self.get_content_area()
        box.set_spacing(10)
        box.pack_start(self._spinner, False, False, 0)
        box.pack_start(self._label, True, True, 0)
        self._open = self.add_button("_Open", self._OPEN)
        self._show = self.add_button("Show in _Folder", self._SHOW)
        self._path = None
        self._hide_id = None
        self._response_id = self.connect("response", self._on_response)

    def _reset(self):
        if self._hide_id is not None:
            GLib.source_remove(self._hide_id)
            self._hide_id = None
        self._spinner.stop()
        self._spinner.hide()
        self._open.hide()
        self._show.hide()
        self._path = None

    def _present(self):
        self._label.show()
        self.show()

    def working(self, text):
        self._reset()
        self.set_message_type(Gtk.MessageType.OTHER)
        self._label.set_text(text)
        self._spinner.show()
        self._spinner.start()
        self._present()

    def succeeded(self, path):
        self._reset()
        self.set_message_type(Gtk.MessageType.INFO)
        folder = os.path.basename(os.path.dirname(path)) or os.path.dirname(path)
        self._label.set_markup(
            f"Saved <b>{GLib.markup_escape_text(os.path.basename(path))}</b>"
            f" in {GLib.markup_escape_text(folder)}"
        )
        self._path = path
        self._open.show()
        self._show.show()
        self._present()
        self._hide_id = GLib.timeout_add_seconds(self._AUTO_HIDE_S, self._auto_hide)

    def printed(self, text):
        self._reset()
        self.set_message_type(Gtk.MessageType.INFO)
        self._label.set_text(text)
        self._present()
        self._hide_id = GLib.timeout_add_seconds(
            self._AUTO_HIDE_S // 2, self._auto_hide
        )

    def failed(self, text):
        self._reset()
        self.set_message_type(Gtk.MessageType.ERROR)
        self._label.set_text(text)
        self._present()

    def dismiss(self):
        self._reset()
        self.hide()

    def _auto_hide(self):
        self._hide_id = None
        self.dismiss()
        return False

    def _on_response(self, _bar, response):
        path = self._path
        parent = self.get_toplevel()
        parent = parent if isinstance(parent, Gtk.Window) else None
        if response == self._OPEN and path:
            open_file(path, parent)
        elif response == self._SHOW and path:
            show_in_folder(path, parent)
        self.dismiss()

    def destroy_notice(self):
        self._reset()
        self.disconnect(self._response_id)
        self.destroy()
