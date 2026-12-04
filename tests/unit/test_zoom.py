import pytest
from xedown import settings, zoom


def test_the_ladder_is_the_browser_ladder_and_strictly_increasing():
    assert zoom.LEVELS == (
        30,
        50,
        67,
        80,
        90,
        100,
        110,
        120,
        133,
        150,
        170,
        200,
        240,
        300,
        400,
        500,
    )
    assert list(zoom.LEVELS) == sorted(set(zoom.LEVELS))


def test_the_setting_spans_exactly_the_ladder():
    setting = settings.by_name(settings.PREVIEW_ZOOM)
    assert setting.default == zoom.DEFAULT == 100
    assert setting.minimum == zoom.LEVELS[0]
    assert setting.maximum == zoom.LEVELS[-1]
    assert setting.integer


@pytest.mark.parametrize(
    "current,steps,expected",
    [
        (100, 1, 110),
        (100, -1, 90),
        (100, 3, 133),
        (100, -3, 67),
        (100, 0, 100),
        (500, 1, 500),
        (30, -1, 30),
        (100, 99, 500),
        (100, -99, 30),
    ],
)
def test_stepping_walks_the_ladder_and_stops_at_either_end(current, steps, expected):
    assert zoom.step(current, steps) == expected


@pytest.mark.parametrize(
    "current,steps,expected",
    [
        # A value typed into Preferences that is not on the ladder steps to
        # the neighbouring rung in the direction asked, never past it.
        (115, 1, 120),
        (115, -1, 110),
        (101, -1, 100),
        (499, 1, 500),
    ],
)
def test_an_off_ladder_value_steps_to_its_neighbour(current, steps, expected):
    assert zoom.step(current, steps) == expected


def test_in_then_out_returns_exactly_to_the_default():
    # A multiplied zoom drifts (1.1 ** 3 / 1.1 ** 3 != 1 in floats), and a
    # drifted 100 would be written to the user's settings as non-default.
    level = zoom.DEFAULT
    for _ in range(7):
        level = zoom.step(level, 1)
    for _ in range(7):
        level = zoom.step(level, -1)
    assert level == zoom.DEFAULT


def test_factor_is_the_percentage_as_a_multiplier():
    assert zoom.factor(100) == 1.0
    assert zoom.factor(150) == 1.5


def test_describe_is_a_plain_percentage():
    assert zoom.describe(133) == "133%"
    assert zoom.describe(100.0) == "100%"


class TestWheel:
    def test_one_mouse_notch_is_one_step(self):
        wheel = zoom.WheelAccumulator()
        assert wheel.feed(-1.0) == 1
        assert wheel.feed(1.0) == -1

    def test_small_touchpad_deltas_add_up_to_one_step(self):
        wheel = zoom.WheelAccumulator()
        assert [wheel.feed(-0.3) for _ in range(4)] == [0, 0, 0, 1]

    def test_a_fast_flick_is_several_steps_not_one(self):
        wheel = zoom.WheelAccumulator()
        assert wheel.feed(-2.5) == 2
        # The half step left over is kept for the next event.
        assert wheel.feed(-0.5) == 1

    def test_reversing_direction_drops_the_partial_step(self):
        # Otherwise a reader who scrolls up a little, then down, finds the
        # first downward notch spent cancelling a step they never saw.
        wheel = zoom.WheelAccumulator()
        assert wheel.feed(-0.8) == 0
        assert wheel.feed(1.0) == -1

    def test_a_flat_delta_does_nothing(self):
        wheel = zoom.WheelAccumulator()
        assert wheel.feed(0.0) == 0
        assert wheel.feed(-1.0) == 1

    def test_reset_forgets_a_partial_step(self):
        wheel = zoom.WheelAccumulator()
        wheel.feed(-0.9)
        wheel.reset()
        assert wheel.feed(-0.2) == 0

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_a_nonsense_delta_is_ignored(self, bad):
        wheel = zoom.WheelAccumulator()
        assert wheel.feed(bad) == 0
        assert wheel.feed(-1.0) == 1
