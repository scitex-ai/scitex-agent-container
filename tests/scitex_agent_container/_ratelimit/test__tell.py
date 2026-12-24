"""A person is told once about an agent that stands still at its limit."""

from __future__ import annotations

import json
import sys

import pytest

from scitex_agent_container._ratelimit._pass import AgentReport
from scitex_agent_container._ratelimit._rule import Verdict
from scitex_agent_container._ratelimit._tell import tell_once


@pytest.fixture
def tell(tmp_path):
    """One pass per call: ``tell(alpha=verdict)`` returns the names told about."""
    script = tmp_path / "alarm.py"
    script.write_text("import sys; open(sys.argv[1], 'a').write(sys.stdin.read())")
    heard = tmp_path / "heard.json"

    def _tell(command: str = "", **verdicts) -> list[str]:
        return tell_once(
            [AgentReport(name, v, "reason", "detail") for name, v in verdicts.items()],
            command or f"{sys.executable} {script} {heard}",
            state_file=tmp_path / "state" / "told.json",
        )

    _tell.heard = heard
    return _tell


def test_the_command_gets_the_agent_as_json(tell):
    # Arrange
    expected = [
        {
            "name": "alpha",
            "verdict": "NO-FREE-ACCOUNT",
            "reason": "reason",
            "detail": "detail",
        }
    ]
    # Act
    tell(alpha=Verdict.NO_FREE_ACCOUNT)
    # Assert
    assert json.loads(tell.heard.read_text()) == expected


@pytest.mark.parametrize(
    ("second", "expected"),
    [
        pytest.param({"alpha": Verdict.NO_FREE_ACCOUNT}, [], id="still stuck"),
        pytest.param(
            {"alpha": Verdict.NO_FREE_ACCOUNT, "beta": Verdict.ONE_ACCOUNT},
            ["beta"],
            id="another one",
        ),
        pytest.param({"alpha": Verdict.RESUMED}, [], id="works again"),
    ],
)
def test_the_second_pass_tells_only_what_is_new(tell, second, expected):
    # Arrange
    tell(alpha=Verdict.NO_FREE_ACCOUNT)
    # Act
    told = tell(**second)
    # Assert
    assert told == expected


@pytest.mark.parametrize(
    ("between", "expected"),
    [
        pytest.param({"alpha": Verdict.NOT_LIMITED}, ["alpha"], id="worked"),
        pytest.param({}, ["alpha"], id="not reported"),
        pytest.param({"alpha": Verdict.UNREADABLE}, [], id="not known"),
    ],
)
def test_an_agent_that_worked_in_between_is_told_about_again(tell, between, expected):
    # Arrange
    tell(alpha=Verdict.FAILED)
    tell(**between)
    # Act
    told = tell(alpha=Verdict.FAILED)
    # Assert
    assert told == expected


def test_a_failed_command_is_tried_again(tell):
    # Arrange
    tell("/nonexistent/command", alpha=Verdict.FAILED)
    # Act
    told = tell(alpha=Verdict.FAILED)
    # Assert
    assert told == ["alpha"]


def test_nothing_runs_when_no_agent_is_stuck(tell):
    # Arrange
    waiting = {"alpha": Verdict.WAITING}
    # Act
    tell(**waiting)
    # Assert
    assert not tell.heard.exists()
