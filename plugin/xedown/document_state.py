"""Per-tab view state. Pure logic — no GTK imports belong in this module."""

import enum
import os

MARKDOWN_SUFFIXES = (".md", ".markdown")


class Mode(enum.Enum):
    SOURCE = "source"
    PREVIEW = "preview"
    # Source and preview side by side, each its own scroller, kept in step.
    SPLIT = "split"


def shows_preview(mode):
    """The rendered preview is on screen in `mode`, alone or beside the source."""
    return mode is Mode.PREVIEW or mode is Mode.SPLIT


def shows_source(mode):
    """The Markdown source is on screen in `mode`, alone or beside the preview."""
    return mode is Mode.SOURCE or mode is Mode.SPLIT


# The spelling settings.json and modes.json use. `Mode.SOURCE.value` is
# "source", which is xedown's own word for the mode; "markdown" is the
# user's, and it is the one that reaches a file a user opens.
MODE_SETTING_NAMES = {
    "preview": Mode.PREVIEW,
    "markdown": Mode.SOURCE,
    "split": Mode.SPLIT,
}


def mode_from_setting(value):
    """The mode `value` names, or None when it names nothing.

    Never raises. Both files this reads for -- settings.json and modes.json --
    are hand-editable, and an unusable value has to fall back to a default
    rather than stop a tab from building.
    """
    if not isinstance(value, str):
        return None
    return MODE_SETTING_NAMES.get(value.strip().lower())


def setting_name(mode):
    """The name `mode` is stored under."""
    for name, candidate in MODE_SETTING_NAMES.items():
        if candidate is mode:
            return name
    return "preview"


def is_markdown_path(path):
    """True when a path should be handled by xedown, matched case-insensitively."""
    if not path:
        return False
    return os.path.splitext(path)[1].lower() in MARKDOWN_SUFFIXES


def toggled(mode):
    """The mode Toggle Markdown Preview switches `mode` to. See `toggle`."""
    return Mode.PREVIEW if mode is Mode.SOURCE else Mode.SOURCE


class DocumentState:
    """What one tab is showing, and where each mode was scrolled to."""

    def __init__(self, mode=Mode.PREVIEW):
        self.mode = mode
        self.preview_scroll = 0.0
        self.source_scroll = 0.0
        self.preview_stale = True

    def toggle(self):
        """Flip whether the preview is showing.

        From side by side, where it is, that means the source alone: the
        toggle hides the preview, it never adds one beside the source.
        """
        self.mode = toggled(self.mode)
        return self.mode

    def store_scroll(self, mode, value):
        """Remember one surface's scroll fraction. Side by side keeps both,
        so the caller stores each surface by its own mode."""
        if mode is Mode.PREVIEW:
            self.preview_scroll = value
        elif mode is Mode.SOURCE:
            self.source_scroll = value
        else:
            raise ValueError(f"{mode!r} is not a single surface")

    def scroll_for(self, mode):
        if mode is Mode.PREVIEW:
            return self.preview_scroll
        if mode is Mode.SOURCE:
            return self.source_scroll
        raise ValueError(f"{mode!r} is not a single surface")
