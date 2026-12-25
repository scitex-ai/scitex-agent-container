"""Weekly quota that would be lost at its reset is found and told about once."""

from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path

import pytest

from scitex_agent_container._account.claude_tokens import TokenState
from scitex_agent_container._account.quota_left_over import (
    Weekly,
    judge,
    tell_left_over,
)

NOW = 1_800_000_000.0
HOUR = 3600.0
RULE = {"above": 30.0, "within": timedelta(hours=24), "now": NOW}


def _state(used: float | None, hours: float | None) -> TokenState:
    resets = None if hours is None else NOW + hours * HOUR
    return TokenState(True, used_7d=used, resets_7d_at=resets)


@pytest.mark.parametrize(
    ("used", "hours", "expected"),
    [
        pytest.param(0.4, 10, "left-over", id="much left, soon"),
        pytest.param(0.4, 24, "left-over", id="exactly the duration away"),
        pytest.param(0.4, 25, "fine", id="much left, later"),
        pytest.param(0.7, 10, "fine", id="exactly the percentage"),
        pytest.param(0.9, 10, "fine", id="little left, soon"),
        pytest.param(None, 10, "unknown", id="no quota"),
        pytest.param(0.4, None, "unknown", id="no reset time"),
        pytest.param(0.9, None, "unknown", id="little left, no reset time"),
        pytest.param(0.4, -1, "unknown", id="reset has passed"),
    ],
)
def test_the_weekly_quota_is_judged(used, hours, expected):
    # Arrange
    state = _state(used, hours)
    # Act
    weekly = judge(state, **RULE)
    # Assert
    assert weekly.state == expected


def test_no_answer_is_unknown():
    # Arrange
    state = None
    # Act
    weekly = judge(state, **RULE)
    # Assert
    assert weekly.state == "unknown"


def test_the_five_hour_window_does_not_count():
    # Arrange
    state = TokenState(
        False, used_5h=1.0, used_7d=0.2, resets_at=NOW + 60, resets_7d_at=NOW + HOUR
    )
    # Act
    weekly = judge(state, **RULE)
    # Assert
    assert weekly == Weekly("left-over", 80.0, NOW + HOUR, 1.0)


def test_the_reset_of_an_unnamed_window_is_not_taken_for_the_weekly_one():
    # Arrange
    state = TokenState(True, used_7d=0.2, resets_at=NOW + HOUR)
    # Act
    weekly = judge(state, **RULE)
    # Assert
    assert weekly.state == "unknown"


def test_the_line_names_percent_time_and_hours():
    # Arrange
    weekly = judge(_state(0.36, 10), **RULE)
    # Act
    line = weekly.describe()
    # Assert
    assert line == (
        "left-over: 64 % of the weekly quota left, "
        "resets 2027-01-15 18:00 UTC, in 10.0 h"
    )


@pytest.fixture
def tell(tmp_path: Path):
    """``tell(alpha=10)``: alpha has quota left over and resets in 10 hours."""
    script = tmp_path / "alarm.py"
    script.write_text("import sys; open(sys.argv[1], 'a').write(sys.stdin.read())")
    heard = tmp_path / "heard.txt"

    def _tell(command: str = "", used: float = 0.4, **hours) -> bool:
        return tell_left_over(
            {name: judge(_state(used, h), **RULE) for name, h in hours.items()},
            command or f"{sys.executable} {script} {heard}",
            state_file=tmp_path / "state" / "told.json",
        )

    _tell.accounts = lambda: [
        line.split(":")[0] for line in heard.read_text().splitlines()
    ]
    _tell.heard = heard
    _tell.state_file = tmp_path / "state" / "told.json"
    return _tell


def test_the_alarm_gets_one_line_per_account(tell):
    # Arrange
    expected = ["alpha", "beta"]
    # Act
    tell(alpha=10, beta=20)
    # Assert
    assert tell.accounts() == expected


@pytest.mark.parametrize(
    ("second", "expected"),
    [
        pytest.param({"alpha": 10}, ["alpha"], id="same reset"),
        pytest.param({"alpha": 10.01}, ["alpha"], id="same reset, some seconds off"),
        pytest.param({"alpha": 10, "beta": 5}, ["alpha", "beta"], id="another one"),
        pytest.param({"alpha": 23}, ["alpha", "alpha"], id="another reset"),
    ],
)
def test_the_second_run_tells_only_what_is_new(tell, second, expected):
    # Arrange
    tell(alpha=10)
    # Act
    tell(**second)
    # Assert
    assert tell.accounts() == expected


@pytest.mark.parametrize(
    "between",
    [
        pytest.param({"alpha": None}, id="unknown"),
        pytest.param({"alpha": 10, "used": 0.9}, id="fine"),
        pytest.param({"beta": 5}, id="absent while another is told"),
    ],
)
def test_the_same_reset_stays_told_whatever_comes_between(tell, between):
    # Arrange
    tell(alpha=10)
    tell(**between)
    # Act
    tell(alpha=10)
    # Assert
    assert tell.accounts().count("alpha") == 1


@pytest.mark.parametrize("command", ["false", "/nonexistent/command", "'"])
def test_a_failing_command_is_reported(tell, command):
    # Arrange
    hours = 10
    # Act
    worked = tell(command, alpha=hours)
    # Assert
    assert worked is False


def test_a_failed_alarm_is_tried_again(tell):
    # Arrange
    tell("false", alpha=10)
    # Act
    tell(alpha=10)
    # Assert
    assert tell.accounts() == ["alpha"]


@pytest.mark.parametrize("text", ["not json", "[1]", '{"alpha": "x"}'])
def test_a_damaged_memory_repeats_the_alarm(tell, text):
    # Arrange
    tell.state_file.parent.mkdir()
    tell.state_file.write_text(text)
    # Act
    tell(alpha=10)
    # Assert
    assert tell.accounts() == ["alpha"]


@pytest.mark.parametrize("quiet", [{"alpha": 100}, {"alpha": None}])
def test_nothing_runs_when_nothing_is_left_over(tell, quiet):
    # Arrange
    heard = tell.heard
    # Act
    tell(**quiet)
    # Assert
    assert not heard.exists()
