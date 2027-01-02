"""What a person sees first, and what is folded away."""

from __future__ import annotations

import pytest

from scitex_agent_container._activity import Activity, Agent
from scitex_agent_container._activity._view import arrange

NOW = 1_700_000_000.0


def view(*agents: Agent, idle_after: float = 10, resting=(), **more):
    activity = Activity(NOW, list(agents), **more)
    return arrange(activity, idle_after=idle_after, resting=resting)


@pytest.mark.parametrize(
    ("minutes", "note", "state"),
    [
        pytest.param(0, "", "done", id="between two turns"),
        pytest.param(9, "", "done", id="just below"),
        pytest.param(10, "", "idle", id="stands still"),
        pytest.param(None, "", "idle", id="nobody knows how long"),
        pytest.param(0, "usage limit", "idle", id="it cannot go on"),
    ],
)
def test_a_pause_is_not_standing_still(minutes, note, state):
    # Arrange
    agent = Agent("a", "host-a", state="idle", note=note, idle_minutes=minutes)
    # Act
    seen = view(agent)
    # Assert
    assert [row.state for row in seen.rows] == [state]


def test_questions_first_then_who_stands_still_then_the_rest_by_name():
    # Arrange
    agents = [
        Agent("d", "host-a", state="working"),
        Agent("c", "host-a", state="idle", idle_minutes=1),
        Agent("b", "host-a", state="idle", idle_minutes=20),
        Agent("a", "host-a", state="idle", idle_minutes=90),
        Agent("z", "host-a", state="question"),
    ]
    # Act
    seen = view(*agents)
    # Assert
    assert [row.agent.name for row in seen.rows] == ["z", "a", "b", "c", "d"]


@pytest.mark.parametrize(
    ("state", "shown"),
    [("idle", "resting"), ("question", "question"), ("working", "working")],
)
def test_only_an_idle_agent_rests(state, shown):
    # Arrange
    agent = Agent("a", "host-a", state=state, note="usage limit", idle_minutes=90)
    # Act
    seen = view(agent, resting=["a"])
    # Assert
    assert [row.state for row in seen.rows] == [shown]


def test_who_rests_comes_last():
    # Arrange
    agents = [
        Agent("a", "host-a", state="idle", idle_minutes=90),
        Agent("b", "host-a", state="working"),
        Agent("c", "host-a", state="idle", idle_minutes=20),
    ]
    # Act
    seen = view(*agents, resting=["a"])
    # Assert
    assert [row.agent.name for row in seen.rows] == ["c", "b", "a"]


def test_old_agents_fold_into_one_line_per_host():
    # Arrange
    agents = [
        Agent("a", "host-b"),
        Agent("b", "host-b", state="stopped"),
        Agent("c", "host-b", state="stopped"),
    ]
    # Act
    seen = view(*agents)
    # Assert
    assert [(h.name, h.unread, h.stopped) for h in seen.hosts] == [
        ("host-b", ["a"], ["b", "c"])
    ]


def test_an_unreadable_agent_that_did_something_keeps_its_row():
    # Arrange
    agent = Agent("a", "host-a", last_activity=NOW - 60)
    # Act
    seen = view(agent)
    # Assert
    assert ([row.agent.name for row in seen.rows], seen.hosts) == (["a"], [])


def test_a_silent_host_has_a_line_with_what_is_on_record():
    # Arrange
    record = Agent("a", "host-c", note="no answer")
    # Act
    seen = view(elsewhere=[record], silent={"host-c": "ssh exit 255"})
    # Assert
    assert [(h.name, h.silent, h.recorded) for h in seen.hosts] == [
        ("host-c", True, ["a"])
    ]


def test_an_account_is_there_once_with_the_value_that_is_known():
    # Arrange
    first = Agent("a", "host-a", vendor="Claude", account="work")
    second = Agent("b", "host-b", vendor="Claude", account="work", used_7d=40.0)
    # Act
    seen = view(first, second)
    # Assert
    assert [(a.name, a.used_7d) for a in seen.accounts] == [("work", 40.0)]


def test_two_logins_without_a_name_stay_two():
    # Arrange
    agents = [
        Agent(host, host, vendor="Claude", account="own login", used_7d=10.0)
        for host in ("host-a", "host-b")
    ]
    # Act
    seen = view(*agents)
    # Assert
    assert [a.host for a in seen.accounts] == ["host-a", "host-b"]


def test_a_paid_key_has_no_quota_to_show():
    # Arrange
    agent = Agent("a", "host-a", vendor="Claude", account="API key")
    # Act
    seen = view(agent)
    # Assert
    assert seen.accounts == []
