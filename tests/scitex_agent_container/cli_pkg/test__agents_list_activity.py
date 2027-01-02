"""``sac agents list-activity`` against a tmux server of its own."""

from __future__ import annotations

import json
import shutil

import pytest
from click.testing import CliRunner

from scitex_agent_container.cli import main
from scitex_agent_container._activity import Activity, Agent
from scitex_agent_container.cli_pkg._agents_list_activity import _show_list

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


def test_a_page_takes_language_zone_label_and_limit(run, tmp_path):
    # Arrange
    file = tmp_path / "agents.html"
    options = ["--lang", "ja", "--timezone", "Asia/Tokyo", "--idle-after", "999999999"]
    # Act
    run("--html", str(file), *options)
    text = file.read_text(encoding="utf-8")
    # Assert
    assert [word for word in ("JST", "終わったところ") if word not in text] == []


def test_the_page_says_who_rests(run, tmp_path):
    # Arrange
    file = tmp_path / "agents.html"
    # Act
    run("--html", str(file), "--lang", "ja", "--resting", "example")
    # Assert
    assert "<b>1</b>休み" in file.read_text(encoding="utf-8")


def test_the_table_says_who_rests(run):
    # Arrange
    name = "example"
    # Act
    result = run("--resting", name)
    # Assert
    assert "resting" in result.output


def test_an_unknown_zone_is_refused(run):
    # Arrange
    zone = "Nowhere/Land"
    # Act
    result = run("--timezone", zone)
    # Assert
    assert result.exit_code == 2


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


@pytest.mark.parametrize(
    ("state", "said"),
    [
        ("unknown", "host-a: 1 not readable (a)\n"),
        ("stopped", "no agent runs\nhost-a: 1 stopped (a)\n"),
    ],
)
def test_nothing_is_said_to_run_only_when_that_is_known(capsys, state, said):
    # Arrange
    activity = Activity(T0, [Agent("a", "host-a", state=state)])
    # Act
    _show_list(activity, None, 10, {})
    # Assert
    assert capsys.readouterr().out == said
