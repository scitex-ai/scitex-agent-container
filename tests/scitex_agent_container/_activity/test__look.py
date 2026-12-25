"""The list of one host, with real sessions and given rows of sac."""

from __future__ import annotations

import pytest

from scitex_agent_container._activity import Quotas, look_here
from scitex_agent_container._activity._accounts import API_KEY, Usage
from scitex_agent_container._screens import Screens

from .._helpers.agent_session import MODEL, T0, answer
from .._helpers.drawn_sessions import IDLE, PERMISSION, WORKING


def row(name: str, status: str = "running", **more) -> dict:
    return {"name": name, "status": status, "host": "local", **more}


@pytest.fixture
def look(sessions):
    def run(*rows: dict, **options):
        screens = Screens(sessions.socket)
        options = {"now": T0 + 600, "screens": screens, **options}
        return look_here("host-a", rows=lambda: list(rows), **options)

    return run


def test_an_idle_session_outside_sac_is_listed_with_its_minutes(sessions, look):
    # Arrange
    pid = sessions.start("a", IDLE)
    sessions.converse("a", pid, answer(T0, effort="high"))
    # Act
    (agent,) = look().agents
    # Assert
    assert (agent.sac, agent.state, agent.idle_minutes, agent.model) == (
        *(False, "idle", 10),
        MODEL,
    )


def test_a_session_that_is_no_agent_is_not_listed(sessions, look):
    # Arrange
    sessions.start("claude", IDLE, program="editor")
    # Act
    seen = look()
    # Assert
    assert seen.agents == []


def test_an_idle_agent_without_a_transcript_has_no_minutes(sessions, look):
    # Arrange
    sessions.start("a", IDLE)
    # Act
    (agent,) = look().agents
    # Assert
    assert (agent.state, agent.idle_minutes) == ("idle", None)


def test_an_agent_of_sac_is_listed_once(sessions, look):
    # Arrange
    sessions.start("a", WORKING)
    # Act
    (agent,) = look(row("a")).agents
    # Assert
    assert (agent.name, agent.sac, agent.state) == ("a", True, "working")


def test_an_agent_in_a_window_behind_is_seen_too(sessions, look):
    # Arrange
    sessions.start("a", PERMISSION)
    sessions.tmux("new-window", "-t", "=a:", "sleep 600")
    # Act
    (agent,) = look().agents
    # Assert
    assert (agent.state, agent.note) == ("question", "permission")


@pytest.mark.parametrize(
    ("status", "listed"),
    [
        pytest.param("stopped", ["stopped"], id="stopped"),
        pytest.param("unknown", ["unknown"], id="not known"),
        pytest.param("running", ["unknown"], id="runs, but shows nothing"),
        pytest.param("defined", [], id="never started"),
    ],
)
def test_an_agent_of_sac_without_a_session(look, status, listed):
    # Arrange
    known = row("a", status)
    # Act
    seen = look(known)
    # Assert
    assert [agent.state for agent in seen.agents] == listed


def test_the_state_of_an_agent_on_another_host_is_not_known_here(look):
    # Arrange
    known = {**row("a", "stopped"), "host": "host-b"}
    # Act
    (agent,) = look(known).agents
    # Assert
    assert (agent.host, agent.state, agent.second_hand) == ("host-b", "unknown", True)


def test_a_model_that_only_the_spec_names_is_not_shown(look):
    # Arrange
    known = row("a", model=MODEL, runtime_identity_source="spec")
    # Act
    (agent,) = look(known).agents
    # Assert
    assert agent.model is None


def test_a_refused_login_is_said(sessions, look):
    # Arrange
    sessions.start("a", IDLE)
    # Act
    (agent,) = look(row("a", "auth-failed")).agents
    # Assert
    assert agent.note == "login refused"


def test_the_quota_of_the_account_stands_at_the_agent(sessions, look):
    # Arrange
    sessions.start("a", IDLE, ANTHROPIC_API_KEY="example")
    quotas = Quotas(lambda account: Usage(12.0, 34.0))
    # Act
    (agent,) = look(quotas=quotas).agents
    # Assert
    assert (agent.account, agent.used_5h, agent.used_7d) == (API_KEY, 12.0, 34.0)


def test_sessions_are_listed_when_the_registry_cannot_be_read(sessions):
    # Arrange
    sessions.start("a", IDLE)

    def broken():
        raise OSError("no database")

    # Act
    seen = look_here("host-a", rows=broken, screens=Screens(sessions.socket))
    # Assert
    assert (len(seen.agents), seen.problems) == (
        1,
        ["the agents of sac could not be read: no database"],
    )


def test_looking_sends_no_key(sessions, look):
    # Arrange
    sessions.add("shell", PERMISSION)
    # Act
    look(row("shell"))
    sessions.settle()
    # Assert
    assert sessions.keys("shell") == []
