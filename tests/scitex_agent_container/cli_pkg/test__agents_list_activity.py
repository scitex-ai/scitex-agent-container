"""``sac agents list-activity`` against a tmux server of its own."""

from __future__ import annotations

import json
import shutil

import pytest
from click.testing import CliRunner

from scitex_agent_container.cli import main

from .._helpers.agent_session import MODEL, T0, AgentSessions, answer
from .._helpers.drawn_sessions import IDLE


@pytest.fixture
def run(tmp_path):
    if shutil.which("tmux") is None:
        pytest.skip("tmux is not installed on this host")
    sessions = AgentSessions(tmp_path)
    pid = sessions.start("example", IDLE)
    sessions.converse("example", pid, answer(T0, effort="high"))
    fixed = ["agents", "list-activity", "--socket", sessions.socket, "--no-quota"]
    yield lambda *args: CliRunner().invoke(main, [*fixed, *args])
    sessions.close()


def test_json_has_the_session(run):
    # Arrange
    wanted = {"sac": False, "state": "idle", "model": MODEL, "effort": "high"}
    # Act
    result = run("--json")
    (agent,) = [a for a in json.loads(result.stdout)["agents"] if a["name"] == "example"]
    # Assert
    assert {key: agent[key] for key in wanted} == wanted


def test_the_table_has_the_session(run):
    # Arrange
    words = ["example", "idle", "example-5 high", "tmux"]
    # Act
    result = run()
    # Assert
    assert [word for word in words if word not in result.output] == []


def test_the_page_is_written(run, tmp_path):
    # Arrange
    file = tmp_path / "agents.html"
    # Act
    result = run("--html", str(file))
    # Assert
    assert (result.exit_code, "<b>example</b>" in file.read_text()) == (0, True)


def test_a_missing_folder_is_refused_before_the_look(run, tmp_path):
    # Arrange
    file = tmp_path / "missing" / "agents.html"
    # Act
    result = run("--html", str(file))
    # Assert
    assert result.exit_code == 2


def test_without_a_quota_the_table_has_no_column_for_it(run):
    # Arrange
    words = ["Account", "Left"]
    # Act
    result = run()
    # Assert
    assert [word for word in words if word in result.output] == ["Account"]
