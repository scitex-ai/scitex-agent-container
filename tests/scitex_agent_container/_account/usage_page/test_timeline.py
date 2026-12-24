"""Where the marks of an account stand for known times."""

import re
from datetime import datetime, timezone
from itertools import combinations

import pytest

from scitex_agent_container._account.usage_page.files import iso
from scitex_agent_container._account.usage_page.timeline import (
    DAY,
    Axis,
    Timeline,
    place,
    shapes,
)
from scitex_agent_container._account.usage_page.words import WORDS

from .conftest import NOW

#: 8 days back and 32 ahead: one day is 2.5 %, and now is at 20 %.
AXIS = Axis(NOW - 8 * DAY, NOW + 32 * DAY)


def _row(reset=None, state=None, ends=None, forecast=None):
    return {
        "resets_at": None if reset is None else iso(NOW + reset * DAY),
        "plan_state": state,
        "plan_ends_at": None if ends is None else iso(NOW + ends * DAY),
        "plan_renews_at": None,
        "plan_asked_at": iso(NOW),
        "forecast": forecast,
    }


def _runs_out(days):
    return {"state": "runs_out", "full_at": iso(NOW + days * DAY)}


def _timeline(rows, marks=(), lang="en"):
    marks = [{"at": iso(NOW + day * DAY), "text": text} for day, text in marks]
    return Timeline(
        rows, marks, NOW, WORDS[lang], lambda s: datetime.fromtimestamp(s, timezone.utc)
    )


def test_the_axis_starts_with_the_first_running_week():
    # Arrange
    rows = [_row(reset=5), _row(reset=2), _row(reset=-1), _row()]
    # Act
    axis = Axis.around(rows, NOW)
    # Assert
    assert axis == Axis(NOW - 5 * DAY, NOW + 32 * DAY)


def test_resets_repeat_every_week_and_later_ones_are_faint():
    # Arrange
    row = _row(reset=4)
    # Act
    drawn = shapes(row, AXIS, NOW)
    # Assert
    assert [(at, later) for at, _, later in drawn.resets] == [
        (30.0, False),
        (47.5, True),
        (65.0, True),
        (82.5, True),
        (100.0, True),
    ]


def test_a_cancelled_plan_stops_strip_and_resets_at_the_cross():
    # Arrange
    row = _row(reset=4, state="ends", ends=12)
    # Act
    drawn = shapes(row, AXIS, NOW)
    # Assert
    assert (drawn.plan_to, drawn.arrow, drawn.cross[0], len(drawn.resets)) == (
        50.0,
        False,
        50.0,
        2,
    )


def test_a_plan_that_ends_before_the_next_reset_has_no_reset():
    # Arrange
    row = _row(reset=4, state="ends", ends=2, forecast={"state": "reached"})
    # Act
    drawn = shapes(row, AXIS, NOW)
    # Assert
    assert (drawn.resets, drawn.out[:2]) == ([], (20.0, 5.0))


@pytest.mark.parametrize("state", ["renews", "active", None])
def test_a_plan_without_a_known_end_runs_on_as_an_arrow(state):
    # Arrange
    row = _row(state=state)
    # Act
    drawn = shapes(row, AXIS, NOW)
    # Assert
    assert (drawn.plan_to, drawn.arrow, drawn.cross) == (100.0, True, None)


def test_a_plan_that_ends_beyond_the_axis_has_neither_arrow_nor_cross():
    # Arrange
    row = _row(state="ends", ends=40)
    # Act
    drawn = shapes(row, AXIS, NOW)
    # Assert
    assert (drawn.plan_to, drawn.arrow, drawn.cross) == (100.0, False, None)


@pytest.mark.parametrize(
    ("reset", "forecast", "expected"),
    [
        pytest.param(4, {"state": "reached"}, (20.0, 10.0), id="reached"),
        pytest.param(4, _runs_out(2), (25.0, 5.0), id="runs out"),
        pytest.param(4, {"state": "spare"}, None, id="enough"),
        pytest.param(None, {"state": "reached"}, None, id="reset unknown"),
        pytest.param(4, None, None, id="no value"),
    ],
)
def test_the_red_piece_covers_the_time_without_quota(reset, forecast, expected):
    # Arrange
    row = _row(reset=reset, forecast=forecast)
    # Act
    drawn = shapes(row, AXIS, NOW)
    # Assert
    assert (drawn.out and drawn.out[:2]) == expected


def test_an_unknown_reset_draws_no_circle():
    # Arrange
    row = _row()
    # Act
    page = _timeline([row]).strip(row, "work")
    # Assert
    assert 'class="dot' not in page


@pytest.mark.parametrize("ends", [2, 12, 31.5])
def test_the_end_date_stays_on_the_axis(ends):
    # Arrange
    row = _row(reset=4, state="ends", ends=ends)
    # Act
    page = _timeline([row]).strip(row, "work")
    # Assert
    assert ("margin-right" in page) == (ends > 30)


@pytest.mark.parametrize(
    "days", [(1, 1.5, 2), (0.1, 31, 31.5), (15, 16, 30), (31.9, 31.95, 32)]
)
def test_texts_of_marks_never_touch(days):
    # Arrange
    labels = [("now", 20.0), *(("締め切りの日", AXIS.at(NOW + d * DAY)) for d in days)]
    # Act
    placed = place(labels)
    # Assert
    assert not [
        (a, b)
        for a, b in combinations(placed, 2)
        if a.line == b.line and a.left < b.right and b.left < a.right
    ]


def test_texts_of_marks_stay_inside_the_axis():
    # Arrange
    labels = [("a very long text " * 5, at) for at in (0.0, 40.0, 60.0, 100.0)]
    # Act
    placed = place(labels)
    # Assert
    assert all(0 <= label.left < label.right <= 100 for label in placed)


def test_a_mark_outside_the_range_is_left_out():
    # Arrange
    marks = [(1, "inside"), (33, "too late"), (-3, "too early")]
    # Act
    page = _timeline([_row()], marks).head()
    # Assert
    assert re.findall("inside<|too late<|too early<", page) == ["inside<"]


def test_every_day_has_a_tick_and_only_mondays_a_date():
    # Arrange
    timeline = _timeline([_row(reset=6)])
    # Act
    page = timeline.head().split('class="over"')[0]
    # Assert
    assert (page.count("<i"), re.findall(r">(\d+ \w+)</span>", page)) == (
        33,
        ["9 Mar", "16 Mar", "23 Mar", "30 Mar"],
    )


@pytest.mark.parametrize(
    ("row", "text"),
    [
        (_row(state="ends", ends=12), "Plan cancelled, ends Mon 16 Mar 12:00 UTC"),
        (_row(state="ends"), "Plan cancelled, end not known"),
        (_row(state="active"), "the vendor does not show whether it is cancelled"),
        (_row(state="renews"), "Plan renews"),
        (_row(), "Plan state unknown"),
        (_row(reset=4), "Reset Sun 8 Mar 12:00 UTC"),
        (
            _row(reset=4, forecast=_runs_out(2)),
            "No quota Fri 6 Mar 12:00 UTC to Sun 8 Mar 12:00 UTC",
        ),
    ],
)
def test_the_exact_times_are_in_the_label(row, text):
    # Arrange
    timeline = _timeline([row])
    # Act
    label = re.search('aria-label="([^"]*)"', timeline.strip(row, "work"))[1]
    # Assert
    assert text in label


def test_text_of_a_mark_cannot_add_markup():
    # Arrange
    marks = [(1, "<b>x</b>")]
    # Act
    page = _timeline([_row()], marks).head()
    # Assert
    assert "<b>" not in page
