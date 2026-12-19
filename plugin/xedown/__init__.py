"""xedown — Markdown preview for xed, rendered and source modes in one tab.

The peas loader imports this module by name, which forces GTK/Xed imports here.
Those types ship with xed itself and are unavailable in CI, so the import is
guarded and the activatable classes are defined only when the host is present.
"""

import sys

__version__ = "1.2.0"

try:
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    gi.require_version("PeasGtk", "1.0")
    gi.require_version("Xed", "1.0")
    _HOST_AVAILABLE = True
except (ImportError, ValueError) as exc:  # pragma: no cover - host-only path
    _HOST_AVAILABLE = False
    sys.stderr.write(
        f"xedown: xed/GTK typelibs unavailable ({exc}); plugin hooks not registered\n"
    )

if _HOST_AVAILABLE:
    from gi.repository import Gdk, GLib, GObject, Gtk, PeasGtk, Xed

    from . import exporter, shortcuts
    from .controller import TabController
    from .document_state import Mode
    from .prefswindow import SettingsPanel, SettingsWindow

    MENU_PATH = shortcuts.VIEW_MENU
    _CONTROLLER_ATTRIBUTE = "_xedown_controller"

    def _deactivate_view(view):
        """Tear down `view`'s controller, if it still has one.

        Shared by two paths that both need to end up in the same state:
        `XedownViewActivatable.do_deactivate()` (peas calling this when the
        whole plugin is disabled) and `XedownWindowActivatable`'s
        `tab-removed` handler below (a closed tab). xed does not deactivate
        a `ViewActivatable` when its tab is simply closed — only when the
        plugin itself is unloaded — so without the second path every closed
        Markdown tab would leak its `TabController`, WebView and signal
        handlers for the life of the window. Safe to call twice on the same
        view (double-close, or a tab-removed cleanup followed later by a
        plugin-disable sweep): the attribute is gone after the first call,
        so the second is a no-op.
        """
        controller = getattr(view, _CONTROLLER_ATTRIBUTE, None)
        if controller is not None:
            controller.deactivate()
        if hasattr(view, _CONTROLLER_ATTRIBUTE):
            delattr(view, _CONTROLLER_ATTRIBUTE)

    def _focus_is_editable(focus):
        """True when this keystroke belongs to something the user types into.

        xed's find bar, the file browser's rename entry and any dialog entry
        are `GtkEditable`s; the source view is a `GtkTextView`. Copy in any of
        them is theirs, not the preview's. Takes the focused widget rather
        than the window because the caller needs that widget anyway, to ask
        whether it is xedown's own search entry.
        """
        return isinstance(focus, (Gtk.Editable, Gtk.TextView))

    class XedownWindowActivatable(GObject.Object, Xed.WindowActivatable):
        """Owns the View-menu entry, the toggle accelerator, and the
        per-tab-close cleanup safety net (see `_deactivate_view`)."""

        __gtype_name__ = "XedownWindowActivatable"

        window = GObject.Property(type=Xed.Window)

        def __init__(self):
            GObject.Object.__init__(self)
            self._action_group = None
            self._ui_id = None
            self._tab_removed_handler_id = None
            self._key_press_handler_id = None
            self._accel_group = None
            self._alias_accels = []
            self._settings_window = None

        def do_activate(self):
            manager = self.window.get_ui_manager()
            self._action_group = Gtk.ActionGroup(name="XedownActions")
            handlers = {
                shortcuts.TOGGLE: self.toggle_preview,
                shortcuts.PREVIEW_MODE: self.show_preview,
                shortcuts.MARKDOWN_MODE: self.show_markdown,
                shortcuts.SPLIT_MODE: self.show_split,
                shortcuts.REFRESH: self.refresh_preview,
                shortcuts.SETTINGS: self.open_settings,
                shortcuts.OUTLINE: self.show_outline,
                shortcuts.PRINT: self.print_document,
                shortcuts.EXPORT_PDF: self.export_pdf,
                shortcuts.EXPORT_HTML: self.export_html,
            }
            self._action_group.add_actions(
                [
                    (
                        action.name,
                        None,
                        action.label,
                        action.accelerator,
                        action.tooltip,
                        handlers[action.name],
                    )
                    for action in shortcuts.ACTIONS
                ]
            )
            manager.insert_action_group(self._action_group)
            self._ui_id = manager.new_merge_id()
            # One merge id for every item, in both menus, so do_deactivate
            # takes them out the same way it always did -- together.
            for action in shortcuts.ACTIONS:
                manager.add_ui(
                    self._ui_id,
                    action.menu_path,
                    action.name,
                    action.name,
                    Gtk.UIManagerItemType.MENUITEM,
                    False,
                )
            # Aliases ride the menu's own accel group, so the same key-hash
            # lookup a physical press goes through finds them. Connected
            # against the action's handler rather than a menu item: an alias
            # is never displayed, so there is no proxy widget to activate.
            self._accel_group = manager.get_accel_group()
            for action in shortcuts.ACTIONS:
                for alias in action.aliases:
                    self._connect_alias(alias, handlers[action.name])
            self._tab_removed_handler_id = self.window.connect(
                "tab-removed", self._on_tab_removed
            )
            # Connected rather than connected-after on purpose: GtkWindow's
            # own class handler is what activates accelerators, and for a
            # RUN_LAST signal it runs after ordinary handlers. Returning True
            # from here is the only way to stop xed's Ctrl+C from reaching
            # the hidden source buffer while the preview is what the user is
            # looking at.
            self._key_press_handler_id = self.window.connect(
                "key-press-event", self._on_key_press
            )
            # So the integration probe can find the activatable driving this
            # window; xed exposes no accessor for its extension set. Removed
            # in do_deactivate, like everything else this method sets up.
            self.window._xedown_window_activatable = self

        def do_deactivate(self):
            if self._settings_window is not None:
                # Destroying it runs the panel's own destroy handler, which is
                # what releases the settings token and any armed timer.
                self._settings_window.destroy()
                self._settings_window = None
            if getattr(self.window, "_xedown_window_activatable", None) is self:
                del self.window._xedown_window_activatable
            if self._key_press_handler_id is not None:
                self.window.disconnect(self._key_press_handler_id)
                self._key_press_handler_id = None
            if self._tab_removed_handler_id is not None:
                self.window.disconnect(self._tab_removed_handler_id)
                self._tab_removed_handler_id = None
            # Aliases are connected directly on the accel group, not through
            # an action, so removing the action group below would not take
            # them with it -- a leaked accel closure per alias, for the life
            # of the window, is exactly what the shutdown harness exists to
            # catch. Done against the group reference taken in do_activate()
            # rather than a fresh manager.get_accel_group() call, so this
            # does not depend on the manager still being reachable.
            if self._accel_group is not None:
                for key, mods in self._alias_accels:
                    self._accel_group.disconnect_key(key, mods)
                self._alias_accels = []
                self._accel_group = None
            manager = self.window.get_ui_manager()
            # The manager can already be gone during window teardown.
            if manager is None or self._ui_id is None:
                return
            manager.remove_ui(self._ui_id)
            manager.remove_action_group(self._action_group)
            manager.ensure_update()
            self._ui_id = None
            self._action_group = None

        def _connect_alias(self, alias, handler):
            """Register `alias` on the window's own accel group.

            No menu item exists for an alias (nothing about it is ever
            shown), so there is no `Gtk.Action` to `activate()` the way the
            primary accelerator's own menu item does -- this calls `handler`
            directly instead, the same callable the action was built with.
            """
            key, mods = Gtk.accelerator_parse(alias)

            def callback(_accel_group, _acceleratable, _keyval, _modifier):
                handler()
                return True

            self._accel_group.connect(key, mods, Gtk.AccelFlags.VISIBLE, callback)
            self._alias_accels.append((key, mods))

        def _on_tab_removed(self, _window, tab):
            # "tab-removed" fires on the SOURCE window both for a real close
            # and for Documents -> Move to New Window / dragging a tab out
            # (xed_notebook_move_tab): in a move the same tab is re-added to
            # the destination window's notebook, synchronously, and its view
            # must keep its controller. Deciding "is this a close" one
            # main-loop turn later, once the move (if any) has already
            # completed, is reliable: a moved tab already has a new parent
            # by then, while a closed tab's widgets are being torn down and
            # it has none. Tearing down unconditionally here (the first cut
            # of this fix) silently destroyed the preview on every tab move,
            # trading the close-time leak for a worse, silent regression.
            GLib.idle_add(self._maybe_deactivate_tab, tab)

        def _maybe_deactivate_tab(self, tab):
            if tab.get_parent() is not None:
                return False  # moved to another notebook, not closed
            view = tab.get_view()
            if view is not None:
                _deactivate_view(view)
            return False

        def do_update_state(self):
            """No preview controls for non-Markdown files.

            Per action rather than over the whole group: the settings entry
            must stay reachable on a file xedown does not preview, which is
            precisely when someone goes looking for the setting that decides
            what it previews.
            """
            if self._action_group is None:
                return
            controller = self._active_controller()
            markdown = controller is not None and controller.is_markdown
            for action in shortcuts.ACTIONS:
                entry = self._action_group.get_action(action.name)
                if entry is not None:
                    entry.set_sensitive(markdown or not action.requires_markdown)

        def _active_controller(self):
            view = self.window.get_active_view()
            return getattr(view, _CONTROLLER_ATTRIBUTE, None) if view else None

        def _on_key_press(self, _window, event):
            """Give the visible surface the keys that belong to it.

            Two cheap tests before anything else is looked at, because this
            sees every key press in the window; `shortcuts.route_key` remains
            the authority on what the press means. Escape is the one key
            considered without a modifier, and only because the sets below
            keep that to a single name.
            """
            key_name = (
                Gdk.keyval_name(Gdk.keyval_to_lower(event.keyval)) or ""
            ).lower()
            modifiers = event.state & Gtk.accelerator_get_default_mod_mask()
            control_only = modifiers == Gdk.ModifierType.CONTROL_MASK
            control_shift = modifiers == (
                Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
            )
            no_modifier = modifiers == 0
            if control_only:
                if key_name not in shortcuts.HANDLED_KEYS:
                    return False
            elif control_shift:
                # Only "+", "=" and "0", on layouts that need Shift for them.
                if key_name not in shortcuts.SHIFTED_ZOOM_KEYS:
                    return False
            elif no_modifier:
                if key_name not in shortcuts.UNMODIFIED_KEYS:
                    return False
            else:
                return False

            controller = self._active_controller()
            focus = self.window.get_focus()
            action = shortcuts.route_key(
                key_name,
                control_only=control_only,
                control_shift=control_shift,
                no_modifier=no_modifier,
                focus_is_editable=_focus_is_editable(focus),
                previewing=controller is not None
                and controller.preview_has_keys(focus),
                focus_in_preview_search=(
                    controller is not None and controller.focus_is_search_entry(focus)
                ),
                search_open=controller is not None and controller.is_searching,
                overlay_open=controller is not None
                and controller.preview is not None
                and controller.preview.overlay_open,
            )
            if action is None:
                return False
            if action is shortcuts.KeyAction.COPY:
                controller.preview.copy_selection()
            elif action is shortcuts.KeyAction.SELECT_ALL:
                controller.preview.select_all()
            elif action is shortcuts.KeyAction.FIND:
                controller.open_search()
            elif action is shortcuts.KeyAction.ZOOM_IN:
                controller.zoom_by(1)
            elif action is shortcuts.KeyAction.ZOOM_OUT:
                controller.zoom_by(-1)
            elif action is shortcuts.KeyAction.ZOOM_RESET:
                controller.reset_zoom()
            elif action is shortcuts.KeyAction.PRINT:
                controller.export(exporter.PRINT)
            elif action is shortcuts.KeyAction.DISMISS:
                controller.preview.dismiss()
            else:
                controller.close_search()
            return True

        def _markdown_controller(self):
            controller = self._active_controller()
            return (
                controller
                if controller is not None and controller.is_markdown
                else None
            )

        def toggle_preview(self, *_args):
            controller = self._markdown_controller()
            if controller is not None:
                controller.toggle()

        def show_preview(self, *_args):
            controller = self._markdown_controller()
            if controller is not None:
                controller.set_mode(Mode.PREVIEW)

        def show_markdown(self, *_args):
            controller = self._markdown_controller()
            if controller is not None:
                controller.set_mode(Mode.SOURCE)

        def show_split(self, *_args):
            controller = self._markdown_controller()
            if controller is not None:
                controller.set_mode(Mode.SPLIT)

        def show_outline(self, *_args):
            controller = self._markdown_controller()
            if controller is not None:
                controller.show_outline()

        def print_document(self, *_args):
            controller = self._markdown_controller()
            if controller is not None:
                controller.export(exporter.PRINT)

        def export_pdf(self, *_args):
            controller = self._markdown_controller()
            if controller is not None:
                controller.export(exporter.PDF)

        def export_html(self, *_args):
            controller = self._markdown_controller()
            if controller is not None:
                controller.export(exporter.HTML)

        def refresh_preview(self, *_args):
            controller = self._markdown_controller()
            if controller is not None:
                controller.refresh_now()

        def open_settings(self, *_args):
            """Present this window's settings window, building one if needed.

            One per xed window, reused rather than stacked: a second window
            bound to the same store would work, but "closes cleanly every
            time" is far easier to hold true with one of them.
            """
            if self._settings_window is None:
                self._settings_window = SettingsWindow(self.window)
                self._settings_window.connect("destroy", self._on_settings_closed)
            self._settings_window.present()

        def _on_settings_closed(self, *_args):
            self._settings_window = None

    class XedownViewActivatable(GObject.Object, Xed.ViewActivatable):
        """One controller per view — this is the per-tab ownership boundary.

        Deliberately does not also cache the controller on `self`: the
        view's `_CONTROLLER_ATTRIBUTE` is the single source of truth (it is
        what `_deactivate_view` and the rest of the plugin read), and peas
        does not dispose this object when a tab is merely closed (only when
        the whole plugin is disabled -- see `_on_tab_removed` above), so a
        second, separately-tracked reference on `self` would go stale
        exactly then: cleared on the view's attribute but left dangling
        here, keeping the torn-down controller (and the view/document/tab/
        frame it references) alive for no reason for the life of the
        window.
        """

        __gtype_name__ = "XedownViewActivatable"

        view = GObject.Property(type=Xed.View)

        def do_activate(self):
            controller = TabController(self.view)
            setattr(self.view, _CONTROLLER_ATTRIBUTE, controller)
            controller.activate()
            # xed runs the window's update_state when the active tab changes,
            # which for a tab opened in the background (several files opened
            # at once) is before peas activates this view: the window saw no
            # controller and greyed xedown's menu out on a Markdown tab. Ask
            # again now that there is one, once the view is in its window.
            GLib.idle_add(controller.refresh_window_actions)

        def do_deactivate(self):
            _deactivate_view(self.view)

    class XedownConfigurable(GObject.Object, PeasGtk.Configurable):
        """The plugin manager's Preferences button.

        xed's Preferences → Plugins tab is libpeas-gtk's own plugin manager
        (`libxed.so` calls `peas_gtk_plugin_manager_new`), and its per-plugin
        Preferences button is sensitive exactly when the plugin provides this
        extension. Peas wraps whatever we return in a dialog of its own, with
        its own Close button — which is why everything the user needs to reach
        lives inside the panel rather than in an action area.
        """

        __gtype_name__ = "XedownConfigurable"

        def do_create_configure_widget(self):
            return SettingsPanel()
