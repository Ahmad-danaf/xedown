import json
import pathlib

import pytest
from xedown import settings

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
PREVIEW_CSS = ROOT / "plugin" / "xedown" / "resources" / "preview.css"
CONTROLLER = ROOT / "plugin" / "xedown" / "controller.py"


def test_every_setting_has_the_documented_default():
    assert settings.defaults() == {
        "default_mode": "preview",
        "remember_mode_per_file": True,
        "preview_theme": "repository",
        "custom_stylesheet": None,
        "content_width_rem": 46.0,
        "text_size_px": 16.0,
        "preview_zoom": 100,
        "auto_refresh": True,
        "refresh_delay_ms": 250,
        "remote_images": "never",
        "image_fallback": "placeholder",
        "code_copy_buttons": True,
        "front_matter": "folded",
        "word_count": False,
        "text_direction": "auto",
        "watch_external_changes": True,
        "smart_typing": True,
    }


def test_defaults_are_a_fresh_copy_each_time():
    first = settings.defaults()
    first["preview_theme"] = "focused"
    assert settings.defaults()["preview_theme"] == "repository"


def test_an_unknown_setting_name_is_a_programming_error():
    with pytest.raises(KeyError):
        settings.by_name("prevew_theme")


def test_content_width_default_still_matches_the_live_stylesheet():
    # preview.css exposes this as the --xedown-content-width custom property
    # (consumed via calc() in .xedown-document's max-width) rather than as a
    # literal max-width, so that a theme's own measure-scale can multiply it.
    css = PREVIEW_CSS.read_text(encoding="utf-8")
    expected = settings.defaults()["content_width_rem"]
    assert f"--xedown-content-width: {expected:g}rem;" in css, (
        "the default must stay today's value; if preview.css changed "
        "deliberately, change the default with it"
    )


def test_text_size_default_still_matches_the_live_stylesheet():
    # Same indirection as above, via --xedown-text-size and a theme's
    # text-scale, and declared on :root rather than body -- see the comment
    # above :root in preview.css for why.
    css = PREVIEW_CSS.read_text(encoding="utf-8")
    expected = settings.defaults()["text_size_px"]
    assert f"--xedown-text-size: {expected:g}px;" in css


def test_the_controller_reads_the_refresh_delay_from_settings():
    # A module constant could not follow a settings change, and brief 8
    # requires a new delay to reach tabs that are already open.
    source = CONTROLLER.read_text(encoding="utf-8")
    assert "REFRESH_DELAY_MS = " not in source
    assert "store.get(settings.REFRESH_DELAY_MS)" in source


@pytest.mark.parametrize(
    "name,given,expected",
    [
        ("preview_theme", "Repository", "repository"),
        ("preview_theme", "  minimal  ", "minimal"),
        ("default_mode", "MARKDOWN", "markdown"),
        ("text_direction", "RTL", "rtl"),
        ("image_fallback", "Hidden", "hidden"),
    ],
)
def test_choices_are_matched_ignoring_case_and_space(name, given, expected):
    assert settings.by_name(name).coerce(given) == (expected, True)


@pytest.mark.parametrize(
    "given",
    ["focusedish", "", "   ", 3, None, True, ["repository"], {"t": "repository"}],
)
def test_an_unusable_choice_falls_back_to_the_default(given):
    assert settings.by_name("preview_theme").coerce(given) == ("repository", False)


@pytest.mark.parametrize("given", [True, False])
def test_real_booleans_are_accepted(given):
    assert settings.by_name("auto_refresh").coerce(given) == (given, True)


@pytest.mark.parametrize("given", ["off", "false", 0, None])
def test_smart_typing_rejects_non_bool(given):
    assert settings.by_name("smart_typing").coerce(given) == (True, False)


@pytest.mark.parametrize("given", ["true", "false", "on", "yes", 1, 0, None])
def test_boolean_lookalikes_are_refused(given):
    assert settings.by_name("auto_refresh").coerce(given) == (True, False)


@pytest.mark.parametrize(
    "given,expected",
    [
        (30, 30.0),
        (46, 46.0),
        (100, 100.0),
        (46.5, 46.5),
        (29.9, 30.0),
        (1, 30.0),
        (-500, 30.0),
        (100.1, 100.0),
        (10_000, 100.0),
    ],
)
def test_a_number_is_clamped_into_range_rather_than_rejected(given, expected):
    assert settings.by_name("content_width_rem").coerce(given) == (expected, True)


@pytest.mark.parametrize(
    "given,expected", [(11, 11.0), (2, 11.0), (28, 28.0), (48, 48.0), (99, 48.0)]
)
def test_text_size_is_clamped_into_range(given, expected):
    assert settings.by_name("text_size_px").coerce(given) == (expected, True)


@pytest.mark.parametrize(
    "given,expected", [(50, 50), (250, 250), (2000, 2000), (0, 50), (99999, 2000)]
)
def test_refresh_delay_is_clamped_into_range(given, expected):
    assert settings.by_name("refresh_delay_ms").coerce(given) == (expected, True)


def test_refresh_delay_is_rounded_to_a_whole_millisecond():
    value, ok = settings.by_name("refresh_delay_ms").coerce(300.6)
    assert (value, ok) == (301, True)
    assert isinstance(value, int)


@pytest.mark.parametrize("given", [True, False])
def test_a_boolean_is_not_a_number(given):
    # isinstance(True, int) is true in Python, so a stored `true` would
    # otherwise become 1 and clamp to the minimum width.
    assert settings.by_name("content_width_rem").coerce(given) == (46.0, False)


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_the_json_float_literals_are_refused(literal):
    # json.loads accepts all three by default; none of them can be clamped.
    setting = settings.by_name("content_width_rem")
    assert setting.coerce(json.loads(literal)) == (46.0, False)


@pytest.mark.parametrize("given", ["46", None, [46], {"rem": 46}])
def test_a_non_number_falls_back_to_the_default(given):
    assert settings.by_name("content_width_rem").coerce(given) == (46.0, False)


@pytest.mark.parametrize(
    "name,given,expected",
    [
        ("content_width_rem", 10**400, 100.0),
        ("content_width_rem", -(10**400), 30.0),
        ("refresh_delay_ms", 10**400, 2000),
        ("text_size_px", -(10**400), 11.0),
    ],
)
def test_an_enormous_integer_is_clamped_rather_than_crashing(name, given, expected):
    # JSON integers are unbounded, so a hand-edited file can hold one too
    # large to convert to a C double. `math.isnan`/`isinf` raise
    # OverflowError on those, which would turn a bad setting into a crash --
    # the one thing this module exists to prevent.
    assert settings.by_name(name).coerce(given) == (expected, True)


@pytest.mark.parametrize(
    "given,expected",
    [
        ("/home/me/style.css", "/home/me/style.css"),
        ("  /home/me/style.css  ", "/home/me/style.css"),
        ("~/style.css", "~/style.css"),
        ("", None),
        ("   ", None),
        (None, None),
    ],
)
def test_a_stylesheet_path_is_kept_exactly_as_written(given, expected):
    assert settings.by_name("custom_stylesheet").coerce(given) == (expected, True)


@pytest.mark.parametrize("given", [42, True, ["/a"], {"path": "/a"}])
def test_a_non_string_stylesheet_value_is_refused(given):
    assert settings.by_name("custom_stylesheet").coerce(given) == (None, False)


def _store(tmp_path, text=None):
    """A Settings over tmp_path/settings.json, optionally pre-seeded."""
    path = tmp_path / "settings.json"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    return settings.Settings(path)


def test_a_missing_file_gives_defaults_and_creates_nothing(tmp_path):
    store = _store(tmp_path)
    assert store.get("preview_theme") == "repository"
    assert not (tmp_path / "settings.json").exists()


def test_a_stored_value_is_used(tmp_path):
    store = _store(tmp_path, '{"preview_theme": "focused"}')
    assert store.get("preview_theme") == "focused"


def test_the_store_reads_the_file_only_once(tmp_path):
    store = _store(tmp_path, '{"preview_theme": "focused"}')
    (tmp_path / "settings.json").write_text(
        '{"preview_theme": "minimal"}', encoding="utf-8"
    )
    assert store.get("preview_theme") == "focused"


def test_getting_an_unknown_setting_raises(tmp_path):
    with pytest.raises(KeyError):
        _store(tmp_path).get("who_knows")


@pytest.mark.parametrize("text", ["", "\n", "   \n  \t\n"])
def test_a_blank_file_is_not_treated_as_corruption(tmp_path, text):
    # Nothing in it to preserve, and this is exactly what a truncated write
    # or a `: > settings.json` leaves behind.
    store = _store(tmp_path, text)
    assert store.get("preview_theme") == "repository"
    assert not (tmp_path / "settings.json.corrupt").exists()


@pytest.mark.parametrize(
    "text", ['{"preview_theme": "focused"', "not json at all", '{"a": }', "{"]
)
def test_unparseable_json_is_quarantined(tmp_path, text):
    store = _store(tmp_path, text)
    assert store.get("preview_theme") == "repository"
    assert (tmp_path / "settings.json.corrupt").read_text(encoding="utf-8") == text
    assert not (tmp_path / "settings.json").exists()


@pytest.mark.parametrize("text", ["[]", '"repository"', "42", "null", "true"])
def test_json_that_is_not_an_object_is_quarantined(tmp_path, text):
    store = _store(tmp_path, text)
    assert store.get("preview_theme") == "repository"
    assert (tmp_path / "settings.json.corrupt").read_text(encoding="utf-8") == text


def test_an_unreadable_store_falls_back_to_defaults(tmp_path):
    # A directory where the file belongs. Chosen over chmod because it fails
    # for root too, so the test cannot pass by accident on a runner that
    # happens to be root.
    path = tmp_path / "settings.json"
    path.mkdir()
    assert settings.Settings(path).get("preview_theme") == "repository"


def test_a_file_of_invalid_utf8_bytes_is_quarantined(tmp_path):
    # A write truncated mid-multibyte-character. `read_text` raises
    # UnicodeDecodeError -- a ValueError, not an OSError -- so a handler that
    # names only OSError lets it escape. Worse, the escape happens before the
    # quarantine, so the same file would break every later launch too.
    path = tmp_path / "settings.json"
    path.write_bytes(b'{"preview_theme": "focu\xff\xfe')
    store = settings.Settings(path)
    assert store.get("preview_theme") == "repository"
    assert (tmp_path / "settings.json.corrupt").exists()


def test_deeply_nested_json_is_quarantined(tmp_path):
    # json.loads raises RecursionError -- a RuntimeError, not a ValueError.
    path = tmp_path / "settings.json"
    path.write_text("[" * 20_000 + "]" * 20_000, encoding="utf-8")
    store = settings.Settings(path)
    assert store.get("preview_theme") == "repository"
    assert (tmp_path / "settings.json.corrupt").exists()


def test_the_quarantine_message_names_both_paths(tmp_path, capsys):
    path = tmp_path / "settings.json"
    path.write_text("{oops", encoding="utf-8")
    settings.Settings(path)
    message = capsys.readouterr().err
    assert str(path) in message
    assert str(path) + ".corrupt" in message


def test_a_second_corruption_replaces_the_first_preserved_copy(tmp_path):
    # A deliberate tradeoff, pinned here so changing it is a decision rather
    # than an accident: a fixed name keeps the config directory from growing
    # without bound and gives the preferences window a path it can always
    # quote.
    path = tmp_path / "settings.json"
    path.write_text("first broken copy", encoding="utf-8")
    settings.Settings(path)
    path.write_text("second broken copy", encoding="utf-8")
    settings.Settings(path)
    preserved = tmp_path / "settings.json.corrupt"
    assert preserved.read_text(encoding="utf-8") == "second broken copy"


def test_unknown_keys_are_ignored_without_quarantine(tmp_path):
    store = _store(tmp_path, '{"preview_theme": "focused", "who_knows": 1}')
    assert store.get("preview_theme") == "focused"
    assert not (tmp_path / "settings.json.corrupt").exists()


def test_a_wrong_typed_value_defaults_without_touching_its_neighbours(tmp_path):
    store = _store(tmp_path, '{"auto_refresh": "yes", "preview_theme": "minimal"}')
    assert store.get("auto_refresh") is True
    assert store.get("preview_theme") == "minimal"


def test_an_out_of_range_value_is_clamped_on_load(tmp_path):
    store = _store(tmp_path, '{"content_width_rem": 5000, "text_size_px": 2}')
    assert store.get("content_width_rem") == 100.0
    assert store.get("text_size_px") == 11.0


def test_a_mis_cased_choice_is_accepted_on_load(tmp_path):
    store = _store(tmp_path, '{"preview_theme": "Repository"}')
    assert store.get("preview_theme") == "repository"


def test_a_hand_edited_disaster_still_loads(tmp_path):
    # Every failure mode at once: wrong types, out of range, a misspelled
    # key, a mis-cased choice. None of it may stop the plugin loading.
    broken = {
        "default_mode": "Markdown",
        "auto_refresh": "no",
        "content_width_rem": "wide",
        "text_size_px": 9999,
        "refresh_dely_ms": 10,
        "custom_stylesheet": 42,
    }
    store = _store(tmp_path, json.dumps(broken))
    assert store.get("default_mode") == "markdown"
    assert store.get("auto_refresh") is True
    assert store.get("content_width_rem") == 46.0
    assert store.get("text_size_px") == 48.0
    assert store.get("refresh_delay_ms") == 250
    assert store.get("custom_stylesheet") is None


def test_a_value_survives_a_restart(tmp_path):
    path = tmp_path / "settings.json"
    settings.Settings(path).set("preview_theme", "focused")
    assert settings.Settings(path).get("preview_theme") == "focused"


def test_set_reports_whether_anything_changed(tmp_path):
    store = _store(tmp_path)
    assert store.set("preview_theme", "focused") is True
    assert store.set("preview_theme", "focused") is False


def test_a_no_op_set_does_not_write(tmp_path):
    store = _store(tmp_path)
    path = tmp_path / "settings.json"
    path.write_text("SENTINEL: not valid JSON", encoding="utf-8")
    assert store.set("preview_theme", "repository") is False
    assert path.read_text(encoding="utf-8") == "SENTINEL: not valid JSON"


def test_an_out_of_range_value_is_clamped_on_the_way_in(tmp_path):
    store = _store(tmp_path)
    assert store.set("content_width_rem", 9999) is True
    assert store.get("content_width_rem") == 100.0


def test_an_unusable_value_from_our_own_code_raises(tmp_path):
    # Bad data from the user's file is forgiven; bad data from a caller is a
    # bug, and swallowing it would let a broken preferences window look like
    # a working save.
    with pytest.raises(ValueError):
        _store(tmp_path).set("auto_refresh", "yes")


def test_an_unknown_name_raises_on_write_too(tmp_path):
    with pytest.raises(KeyError):
        _store(tmp_path).set("prevew_theme", "focused")


def test_a_rejected_set_many_changes_nothing_at_all(tmp_path):
    # Everything is validated before anything is applied, so a bad value
    # late in the mapping cannot leave a half-applied change behind.
    store = _store(tmp_path)
    with pytest.raises(ValueError):
        store.set_many({"preview_theme": "focused", "auto_refresh": "yes"})
    assert store.get("preview_theme") == "repository"
    assert not (tmp_path / "settings.json").exists()


def test_set_many_reports_only_what_moved(tmp_path):
    store = _store(tmp_path)
    changed = store.set_many({"preview_theme": "focused", "auto_refresh": True})
    assert changed == frozenset({"preview_theme"})


def test_reset_restores_every_default(tmp_path):
    store = _store(tmp_path)
    store.set_many({"preview_theme": "focused", "text_size_px": 22})
    assert store.reset() == frozenset({"preview_theme", "text_size_px"})
    assert store.get("preview_theme") == "repository"
    assert store.get("text_size_px") == 16.0


def test_reset_survives_a_restart(tmp_path):
    path = tmp_path / "settings.json"
    store = settings.Settings(path)
    store.set("preview_theme", "focused")
    store.reset()
    assert settings.Settings(path).get("preview_theme") == "repository"


def test_the_file_is_readable_json(tmp_path):
    store = _store(tmp_path)
    store.set("preview_theme", "focused")
    text = (tmp_path / "settings.json").read_text(encoding="utf-8")
    assert json.loads(text)["preview_theme"] == "focused"
    assert text.endswith("\n")


def test_a_key_this_version_does_not_know_survives_a_write(tmp_path):
    # A newer xedown's setting after a downgrade, or a note the user added.
    path = tmp_path / "settings.json"
    path.write_text('{"who_knows": "keep me"}', encoding="utf-8")
    settings.Settings(path).set("preview_theme", "focused")
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["who_knows"] == "keep me"
    assert stored["preview_theme"] == "focused"


def test_a_second_process_does_not_clobber_the_first(tmp_path):
    # Two xed processes, which `xed --standalone` allows. Neither may undo
    # the other's saved settings.
    path = tmp_path / "settings.json"
    first = settings.Settings(path)
    second = settings.Settings(path)
    first.set("preview_theme", "focused")
    second.set("text_size_px", 22)
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["preview_theme"] == "focused"
    assert stored["text_size_px"] == 22


def test_a_write_survives_the_file_being_replaced_underneath(tmp_path):
    # Another process, or the user, replaced the store between load and save.
    # Re-reading it for the merge must not become the thing that fails --
    # the same untrusted-content problem `_load` has, in the write path.
    store = _store(tmp_path)
    path = tmp_path / "settings.json"
    path.write_text("[" * 20_000 + "]" * 20_000, encoding="utf-8")
    assert store.set("preview_theme", "focused") is True
    assert store.get("preview_theme") == "focused"
    assert json.loads(path.read_text(encoding="utf-8")) == {"preview_theme": "focused"}


def test_a_write_survives_json_too_deep_to_re_serialise(tmp_path):
    # Valid JSON, a valid object, correctly NOT quarantined -- and still
    # impossible to re-serialise. json.dumps(indent=...) uses the pure-Python
    # encoder, which recurses about ten times more per level than the C
    # scanner behind json.loads, so roughly 1,000-10,000 levels load fine and
    # then blow the stack on write. The sibling test above uses 20,000 levels,
    # which fails at *load* instead -- it never reaches the encoder at all.
    store = _store(tmp_path)
    path = tmp_path / "settings.json"
    path.write_text('{"note": ' + "[" * 1200 + "1" + "]" * 1200 + "}", encoding="utf-8")
    assert store.set("preview_theme", "focused") is True
    assert json.loads(path.read_text(encoding="utf-8")) == {"preview_theme": "focused"}


def test_a_key_returned_to_its_default_is_written_as_absent(tmp_path):
    # "Anything absent uses its default" is the documented contract, so a
    # value back at its default is stored as absence rather than as an
    # explicit default -- which is also what lets a later release change a
    # default for users who have reset.
    path = tmp_path / "settings.json"
    store = settings.Settings(path)
    store.set("preview_theme", "focused")
    store.set("preview_theme", "repository")
    assert json.loads(path.read_text(encoding="utf-8")) == {}


def test_reset_leaves_no_settings_behind_in_the_file(tmp_path):
    path = tmp_path / "settings.json"
    store = settings.Settings(path)
    store.set_many({"preview_theme": "focused", "text_size_px": 22})
    store.reset()
    assert json.loads(path.read_text(encoding="utf-8")) == {}


def test_reset_does_not_disturb_keys_this_version_does_not_know(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"who_knows": "keep me"}', encoding="utf-8")
    store = settings.Settings(path)
    store.set("preview_theme", "focused")
    store.reset()
    assert json.loads(path.read_text(encoding="utf-8")) == {"who_knows": "keep me"}


def test_a_failed_write_keeps_the_value_and_records_why(tmp_path):
    # A directory sitting exactly where the temp file must go. Chosen over
    # chmod because it fails for root too. This deliberately couples the
    # test to the temp file's name: that name is part of how the atomic
    # write works, and pinning it is cheaper than an unreliable test.
    (tmp_path / "settings.json.tmp").mkdir()
    store = _store(tmp_path)
    assert store.set("preview_theme", "focused") is True
    assert store.get("preview_theme") == "focused"
    assert store.write_error is not None


def test_a_later_successful_write_clears_the_error(tmp_path):
    blocker = tmp_path / "settings.json.tmp"
    blocker.mkdir()
    store = _store(tmp_path)
    store.set("preview_theme", "focused")
    assert store.write_error is not None
    blocker.rmdir()
    store.set("preview_theme", "minimal")
    assert store.write_error is None


def test_the_config_directory_is_created_on_first_write(tmp_path):
    path = tmp_path / "nested" / "deeper" / "settings.json"
    settings.Settings(path).set("preview_theme", "focused")
    assert path.exists()


def test_a_write_after_a_quarantine_starts_clean(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{broken", encoding="utf-8")
    store = settings.Settings(path)
    store.set("preview_theme", "focused")
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored == {"preview_theme": "focused"}


def test_a_listener_is_told_what_changed(tmp_path):
    store = _store(tmp_path)
    seen = []
    store.connect(seen.append)
    store.set("preview_theme", "focused")
    assert seen == [frozenset({"preview_theme"})]


def test_set_many_notifies_once(tmp_path):
    store = _store(tmp_path)
    seen = []
    store.connect(seen.append)
    store.set_many({"preview_theme": "focused", "text_size_px": 22})
    assert seen == [frozenset({"preview_theme", "text_size_px"})]


def test_a_no_op_set_notifies_nobody(tmp_path):
    store = _store(tmp_path)
    seen = []
    store.connect(seen.append)
    store.set("preview_theme", "repository")
    assert seen == []


def test_every_listener_hears_about_a_change(tmp_path):
    store = _store(tmp_path)
    first, second = [], []
    store.connect(first.append)
    store.connect(second.append)
    store.set("preview_theme", "focused")
    assert first == second == [frozenset({"preview_theme"})]


def test_disconnect_stops_delivery(tmp_path):
    store = _store(tmp_path)
    seen = []
    token = store.connect(seen.append)
    store.disconnect(token)
    store.set("preview_theme", "focused")
    assert seen == []


def test_disconnecting_twice_is_harmless(tmp_path):
    store = _store(tmp_path)
    seen = []
    token = store.connect(seen.append)
    store.disconnect(token)
    store.disconnect(token)
    store.set("preview_theme", "focused")
    assert seen == []


def test_a_listener_sees_the_new_value(tmp_path):
    store = _store(tmp_path)
    seen = []
    store.connect(lambda changed: seen.append(store.get("preview_theme")))
    store.set("preview_theme", "focused")
    assert seen == ["focused"]


def test_a_listener_that_raises_does_not_stop_the_others(tmp_path):
    store = _store(tmp_path)
    seen = []

    def explode(changed):
        raise RuntimeError("this listener is broken")

    store.connect(explode)
    store.connect(seen.append)
    store.set("preview_theme", "focused")
    assert seen == [frozenset({"preview_theme"})]


def test_a_listener_that_raises_does_not_fail_the_write(tmp_path):
    path = tmp_path / "settings.json"
    store = settings.Settings(path)

    def explode(changed):
        raise RuntimeError("this listener is broken")

    store.connect(explode)
    store.set("preview_theme", "focused")
    assert settings.Settings(path).get("preview_theme") == "focused"


def test_a_listener_may_disconnect_another_mid_broadcast(tmp_path):
    # A controller torn down in response to something must not then be
    # called by the broadcast it was already part of.
    store = _store(tmp_path)
    calls = []
    tokens = {}

    def first(changed):
        calls.append("first")
        store.disconnect(tokens["second"])

    tokens["first"] = store.connect(first)
    tokens["second"] = store.connect(lambda changed: calls.append("second"))
    store.set("preview_theme", "focused")
    assert calls == ["first"]


def test_a_listener_still_runs_when_the_write_failed(tmp_path):
    # The change is live for the session either way; a listener that skipped
    # its work here would leave the preview disagreeing with the setting the
    # user just chose.
    (tmp_path / "settings.json.tmp").mkdir()
    store = _store(tmp_path)
    seen = []
    store.connect(seen.append)
    store.set("preview_theme", "focused")
    assert seen == [frozenset({"preview_theme"})]


def test_the_environment_override_wins(monkeypatch, tmp_path):
    # The live harnesses set this so a test run cannot rewrite -- or
    # quarantine -- the developer's own settings file.
    monkeypatch.setenv("XEDOWN_CONFIG_DIR", str(tmp_path / "scratch"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert settings.default_config_dir() == tmp_path / "scratch"


def test_xdg_config_home_is_honoured(monkeypatch, tmp_path):
    monkeypatch.delenv("XEDOWN_CONFIG_DIR", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert settings.default_config_dir() == tmp_path / "xdg" / "xedown"


def test_the_fallback_is_dot_config(monkeypatch):
    monkeypatch.delenv("XEDOWN_CONFIG_DIR", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", "/home/somebody")
    expected = pathlib.Path("/home/somebody/.config/xedown")
    assert settings.default_config_dir() == expected


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_override_is_ignored(monkeypatch, blank):
    # The XDG spec says an unset *or empty* value falls back to $HOME/.config.
    monkeypatch.setenv("XEDOWN_CONFIG_DIR", blank)
    monkeypatch.setenv("XDG_CONFIG_HOME", blank)
    monkeypatch.setenv("HOME", "/home/somebody")
    expected = pathlib.Path("/home/somebody/.config/xedown")
    assert settings.default_config_dir() == expected


def test_the_store_file_is_named_settings_json(monkeypatch, tmp_path):
    monkeypatch.setenv("XEDOWN_CONFIG_DIR", str(tmp_path))
    assert settings.default_path() == tmp_path / "settings.json"


def test_every_caller_shares_one_store(monkeypatch, tmp_path):
    # monkeypatch.setattr restores the singleton afterwards, so this test
    # cannot leak a store built against tmp_path into another test.
    monkeypatch.setenv("XEDOWN_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "_INSTANCE", None)
    store = settings.get_settings()
    assert settings.get_settings() is store
    assert store.path == tmp_path / "settings.json"


def test_a_healthy_store_records_no_quarantine(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"preview_theme": "focused"}', encoding="utf-8")
    assert settings.Settings(path).quarantine is None


def test_a_missing_store_records_no_quarantine(tmp_path):
    assert settings.Settings(tmp_path / "settings.json").quarantine is None


def test_an_empty_store_records_no_quarantine(tmp_path):
    # A blank file is what a truncated write leaves behind, not damage.
    path = tmp_path / "settings.json"
    path.write_text("   \n", encoding="utf-8")
    assert settings.Settings(path).quarantine is None


def test_an_unparseable_store_records_the_reason_and_the_preserved_path(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    store = settings.Settings(path)
    reason, preserved = store.quarantine
    assert "could not be parsed" in reason
    assert preserved == str(path) + ".corrupt"


def test_a_store_that_is_not_an_object_records_a_quarantine(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")
    store = settings.Settings(path)
    reason, preserved = store.quarantine
    assert reason == "does not contain a JSON object"
    assert preserved == str(path) + ".corrupt"


def test_a_store_that_could_not_be_moved_aside_records_no_preserved_path(
    tmp_path, monkeypatch
):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")

    def refuse(*_args):
        raise OSError("read-only file system")

    monkeypatch.setattr(settings.os, "replace", refuse)
    reason, preserved = settings.Settings(path).quarantine
    assert "could not be parsed" in reason
    assert preserved is None


def test_reset_returns_every_setting_to_its_default(tmp_path):
    path = tmp_path / "settings.json"
    store = settings.Settings(path)
    store.set_many(
        {
            settings.PREVIEW_THEME: "document",
            settings.TEXT_SIZE_PX: 24.0,
            settings.CUSTOM_STYLESHEET: "~/mine.css",
            settings.AUTO_REFRESH: False,
        }
    )
    store.reset()
    assert {
        name: store.get(name) for name in settings.defaults()
    } == settings.defaults()


def test_reset_leaves_no_explicit_defaults_in_the_file(tmp_path):
    # A key at its default is written as absent, which is what keeps
    # "anything absent uses its default" true after a reset -- and what lets
    # a user who resets receive a changed default in a later release.
    path = tmp_path / "settings.json"
    store = settings.Settings(path)
    store.set(settings.PREVIEW_THEME, "document")
    store.reset()
    assert json.loads(path.read_text(encoding="utf-8")) == {}


from xedown import settings as settings_module


def store(tmp_path, payload):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return settings_module.Settings(path)


def test_the_fetch_policy_defaults_to_never(tmp_path):
    loaded = store(tmp_path, {})
    assert loaded.get(settings_module.REMOTE_IMAGES) == "never"


def test_the_fallback_setting_keeps_the_old_three_values(tmp_path):
    loaded = store(tmp_path, {"image_fallback": "hidden"})
    assert loaded.get(settings_module.IMAGE_FALLBACK) == "hidden"


def test_an_old_remote_images_value_migrates_to_image_fallback(tmp_path):
    loaded = store(tmp_path, {"remote_images": "alt"})
    assert loaded.get(settings_module.IMAGE_FALLBACK) == "alt"
    assert loaded.get(settings_module.REMOTE_IMAGES) == "never"


def test_a_new_remote_images_value_is_not_treated_as_a_migration(tmp_path):
    loaded = store(tmp_path, {"remote_images": "https"})
    assert loaded.get(settings_module.REMOTE_IMAGES) == "https"
    assert loaded.get(settings_module.IMAGE_FALLBACK) == "placeholder"


def test_an_explicit_image_fallback_wins_over_a_legacy_value(tmp_path):
    loaded = store(tmp_path, {"remote_images": "alt", "image_fallback": "hidden"})
    assert loaded.get(settings_module.IMAGE_FALLBACK) == "hidden"


def test_a_nonsense_remote_images_value_falls_back_to_the_default(tmp_path):
    loaded = store(tmp_path, {"remote_images": "yes please"})
    assert loaded.get(settings_module.REMOTE_IMAGES) == "never"
    assert loaded.get(settings_module.IMAGE_FALLBACK) == "placeholder"


def test_migration_does_not_rewrite_the_users_file(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"remote_images": "alt"}), encoding="utf-8")
    before = path.read_text(encoding="utf-8")
    settings_module.Settings(path)
    assert path.read_text(encoding="utf-8") == before


def test_migration_is_idempotent_across_loads(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"remote_images": "alt"}), encoding="utf-8")
    for _ in range(3):
        assert (
            settings_module.Settings(path).get(settings_module.IMAGE_FALLBACK) == "alt"
        )


def test_a_migrated_fallback_survives_turning_the_fetch_policy_on(tmp_path):
    # Every other migration test exercises a *load* only, which is how this
    # got through: the migration is in memory, and `_write` merges only the
    # keys the instance has set. So the first thing an upgrading reader does
    # -- turn fetching on -- wrote `remote_images: "https"` over the legacy
    # value the migration was reading, without ever writing the
    # `image_fallback` it had been read as. The next session then loaded a
    # file with no display setting in it at all and silently used the default.
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"remote_images": "alt"}), encoding="utf-8")

    first = settings_module.Settings(path)
    first.set(settings_module.REMOTE_IMAGES, "https")

    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["remote_images"] == "https"
    assert on_disk["image_fallback"] == "alt"

    second = settings_module.Settings(path)
    assert second.get(settings_module.IMAGE_FALLBACK) == "alt"
    assert second.get(settings_module.REMOTE_IMAGES) == "https"


def test_a_migrated_fallback_survives_a_write_of_some_unrelated_setting(tmp_path):
    # The same loss, reached by any other save: the legacy key survives here,
    # so the value is not lost yet -- but it must be written all the same, or
    # it depends on a key this version no longer means to read.
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"remote_images": "hidden"}), encoding="utf-8")

    loaded = settings_module.Settings(path)
    loaded.set(settings_module.TEXT_SIZE_PX, 20.0)

    assert json.loads(path.read_text(encoding="utf-8"))["image_fallback"] == "hidden"


def test_a_migrated_default_fallback_is_not_written_as_an_explicit_key(tmp_path):
    # "placeholder" is the default, and a key sitting at its default is
    # written as absent -- the rule that keeps a later release free to change
    # a default. Marking the migration dirty must not quietly break it.
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"remote_images": "placeholder"}), encoding="utf-8")

    loaded = settings_module.Settings(path)
    loaded.set(settings_module.REMOTE_IMAGES, "https")

    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert "image_fallback" not in on_disk
    assert settings_module.Settings(path).get(settings_module.IMAGE_FALLBACK) == (
        "placeholder"
    )


# The complete v0.2 settings file: all twelve keys v0.2 could write, each at
# a non-default value so that a value silently reverting to its default is
# visible rather than indistinguishable from success.
V02_SETTINGS = {
    "default_mode": "markdown",
    "remember_mode_per_file": False,
    "preview_theme": "focused",
    "custom_stylesheet": "/home/reader/style.css",
    "content_width_rem": 72,
    "text_size_px": 20,
    "auto_refresh": False,
    "refresh_delay_ms": 500,
    "remote_images": "alt",  # v0.2 meaning: how a blocked image displays
    "code_copy_buttons": False,
    "text_direction": "rtl",
    "watch_external_changes": False,
}


def test_a_complete_v02_settings_file_survives_the_upgrade(tmp_path):
    """Every choice a v0.2 reader made is still in force after upgrading.

    The upgrade promise stated once, in one place. `remote_images` is the
    only key whose meaning changed between v0.2 and v0.3, and it is checked
    here as `image_fallback` -- its new name -- rather than being skipped.
    """
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(V02_SETTINGS), encoding="utf-8")

    loaded = settings.Settings(path)

    assert loaded.quarantine is None
    assert loaded.get(settings.DEFAULT_MODE) == "markdown"
    assert loaded.get(settings.REMEMBER_MODE_PER_FILE) is False
    assert loaded.get(settings.PREVIEW_THEME) == "focused"
    assert loaded.get(settings.CUSTOM_STYLESHEET) == "/home/reader/style.css"
    assert loaded.get(settings.CONTENT_WIDTH_REM) == 72
    assert loaded.get(settings.TEXT_SIZE_PX) == 20
    assert loaded.get(settings.AUTO_REFRESH) is False
    assert loaded.get(settings.REFRESH_DELAY_MS) == 500
    assert loaded.get(settings.CODE_COPY_BUTTONS) is False
    assert loaded.get(settings.TEXT_DIRECTION) == "rtl"
    assert loaded.get(settings.WATCH_EXTERNAL_CHANGES) is False

    # The one renamed key: the v0.2 display choice arrives under its v0.3
    # name, and the v0.3 fetch policy stays at its safe default because a
    # v0.2 file cannot have expressed an opinion about it.
    assert loaded.get(settings.IMAGE_FALLBACK) == "alt"
    assert loaded.get(settings.REMOTE_IMAGES) == "never"


def test_upgrading_does_not_rewrite_the_users_file(tmp_path):
    # The file belongs to the user, a second xed process may be reading it,
    # and nothing about loading is worth a write nobody asked for.
    path = tmp_path / "settings.json"
    original = json.dumps(V02_SETTINGS)
    path.write_text(original, encoding="utf-8")

    settings.Settings(path)

    assert path.read_text(encoding="utf-8") == original
