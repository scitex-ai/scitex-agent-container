"""``sac agents check-screens`` against a tmux server of its own."""

from __future__ import annotations

import json
import shutil

import pytest
from click.testing import CliRunner

from scitex_agent_container.cli import main

from .._helpers.drawn_sessions import IDLE, PERMISSION, DrawnSessions


@pytest.fixture
def drawn(tmp_path):
    if shutil.which("tmux") is None:
        pytest.skip("tmux is not installed on this host")
    sessions = DrawnSessions(tmp_path)
    yield sessions
    sessions.close()


def run(*args: str):
    return CliRunner().invoke(main, ["agents", "check-screens", *args])


def test_json_names_the_question(drawn):
    # Arrange
    drawn.add("cc-a", PERMISSION)
    session = {"session": "cc-a", "state": "permission-question"}
    # Act
    result = run("cc-*", "--socket", drawn.socket, "--json")
    # Assert
    assert json.loads(result.stdout) == {
        "mode": "look",
        "exit_code": 0,
        "skipped": False,
        "sessions": [{**session, "minutes": 0, "detail": ""}],
        "alarm": ["cc-a: asks for a permission, nothing was granted (0 min)"],
    }


def test_a_failing_alarm_command_is_exit_status_one(drawn):
    # Arrange
    drawn.add("cc-a", PERMISSION)
    args = ["cc-*", "--socket", drawn.socket, "--apply", "--alarm-command", "false"]
    # Act
    result = run(*args)
    # Assert
    assert (result.exit_code, "alarm, not sent:" in result.output) == (1, True)


def test_a_session_without_a_question_is_named(drawn):
    # Arrange
    drawn.add("cc-a", IDLE)
    # Act
    result = run("cc-*", "--socket", drawn.socket)
    # Assert
    assert result.output == "cc-a: no-question\n"


def test_a_pattern_without_a_session_is_said(drawn):
    # Arrange
    socket = drawn.socket
    # Act
    result = run("cc-*", "--socket", socket)
    # Assert
    assert result.output == "no session matches cc-*\n"


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["x", "--report-age-file", "/tmp/{name}.md"],
        ["x", "--report-age-max", "90"],
        ["x", "--report-age-file", "/tmp/status.md", "--report-age-max", "90"],
    ],
)
def test_half_an_instruction_is_refused(args):
    # Arrange
    arguments = args
    # Act
    result = run(*arguments)
    # Assert
    assert result.exit_code == 2
