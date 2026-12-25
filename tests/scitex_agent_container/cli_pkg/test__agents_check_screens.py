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
    no_signs = {"last_sign_minutes": None}
    session = {"session": "cc-a", "state": "permission-question"}
    # Act
    result = run("cc-*", "--socket", drawn.socket, "--json")
    # Assert
    assert json.loads(result.stdout) == {
        "mode": "look",
        "exit_code": 0,
        "skipped": False,
        "sessions": [{**session, "minutes": 0, "detail": "", **no_signs}],
        "alarm": ["cc-a: asks for a permission, nothing was granted (0 min)"],
    }


def test_the_alarm_in_japanese(drawn):
    # Arrange
    drawn.add("cc-a", PERMISSION)
    args = ["cc-*", "--socket", drawn.socket, "--json", "--alarm-language", "ja"]
    # Act
    result = run(*args)
    # Assert
    assert json.loads(result.stdout)["alarm"] == [
        "cc-a: 許可を求めて止まっています。許可はしていません (0分)"
    ]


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


def test_ages_are_shown_when_silence_is_asked_for(drawn, tmp_path):
    # Arrange
    drawn.add("cc-a", IDLE)
    (tmp_path / "cc-a.md").write_text("fine")
    age = ["--silent-after", "90", "--report-age-file", str(tmp_path / "{name}.md")]
    # Act
    result = run("cc-*", "--socket", drawn.socket, *age)
    # Assert
    assert result.output == (
        "cc-a: no-question: transcript unknown, status file 0 min ago\n"
    )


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
        ["x", "--report-age-file", "/tmp/status.md", "--silent-after", "90"],
        ["x", "--idle-after", "10"],
        ["x", "--idle-rest", "10"],
        ["x", "--alarm-language", "de"],
        ["x", "--idle-after", "10", "--idle-message", "/dev/null/none"],
    ],
)
def test_half_an_instruction_is_refused(args):
    # Arrange
    arguments = args
    # Act
    result = run(*arguments)
    # Assert
    assert result.exit_code == 2
