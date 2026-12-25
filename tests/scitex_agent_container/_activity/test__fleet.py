"""Several hosts: each answers for itself, and one that does not is named."""

from __future__ import annotations

import json
import os
import subprocess

import pytest

from scitex_agent_container._activity import Agent, look_everywhere
from scitex_agent_container._activity._look import Look
from scitex_agent_container._state.host_config import PeerSpec
from scitex_agent_container.cli_pkg._helpers._agent_list_fleet_model import (
    HostTarget,
    UnknownHostFilter,
)

HERE = HostTarget("host-a", "", local=True)
THERE = HostTarget("host-b", "host-b")
PEERS = {"host-b": PeerSpec(name="host-b", ssh="host-b")}


@pytest.fixture
def fanout():
    """The suite keeps every listing on this host; these tests give their own ssh."""
    before = os.environ.pop("SAC_AGENTS_LIST_NO_FANOUT", None)
    yield
    if before is not None:
        os.environ["SAC_AGENTS_LIST_NO_FANOUT"] = before


def everywhere(local: list[Agent], *answers: tuple[int, str, str]):
    """``answers`` are what ssh to host-b returns, one after the other."""
    left = list(answers)

    def ssh(argv, **options):
        return subprocess.CompletedProcess(argv, *left.pop(0))

    return look_everywhere(
        lambda host: Look(local),
        targets=[HERE, THERE],
        peers=PEERS,
        runner=ssh,
        now=0.0,
    )


def names(activity) -> list[tuple[str, str, str]]:
    return [(agent.name, agent.host, agent.state) for agent in activity.agents]


def test_the_agents_of_another_host_keep_what_it_said(fanout):
    # Arrange
    agent = Agent("b", "host-b", state="working", model="claude-example-5")
    answer = json.dumps({"agents": [agent.to_dict()], "problems": []})
    # Act
    activity = everywhere([], (0, answer, ""))
    # Assert
    assert activity.agents == [agent]


def test_a_problem_of_another_host_is_passed_on(fanout):
    # Arrange
    answer = json.dumps({"agents": [], "problems": ["tmux could not be read"]})
    # Act
    activity = everywhere([], (0, answer, ""))
    # Assert
    assert activity.said() == ["host-b: tmux could not be read"]


def test_a_host_that_does_not_answer_is_named(fanout):
    # Arrange
    refused = (255, "", "connection refused")
    # Act
    activity = everywhere([], refused)
    # Assert
    assert activity.said() == ["host-b: no answer, ssh exit 255: connection refused"]


def test_an_older_sac_still_names_its_own_agents(fanout):
    # Arrange
    unknown = (2, "", "Usage: sac\n\nError: No such command 'list-activity'.")
    rows = [{"name": "b", "status": "running"}, {"name": "c", "status": "defined"}]
    # Act
    activity = everywhere([], unknown, (0, json.dumps({"agents": rows}), ""))
    # Assert
    assert (names(activity), activity.said()) == (
        [("b", "host-b", "unknown")],
        ["host-b: older sac, it lists only its own agents"],
    )


@pytest.mark.parametrize(
    ("answer", "elsewhere"),
    [
        pytest.param((0, '{"agents": [], "problems": []}', ""), [], id="it answered"),
        pytest.param((255, "", ""), [("b", "no answer")], id="it did not answer"),
    ],
)
def test_what_this_host_remembers_of_another_stands_beside_the_list(
    fanout, answer, elsewhere
):
    # Arrange
    heard = Agent("b", "host-b", sac=True, second_hand=True)
    # Act
    activity = everywhere([heard], answer)
    # Assert
    assert ([(a.name, a.note) for a in activity.elsewhere], names(activity)) == (
        elsewhere,
        [],
    )


def test_a_record_of_a_host_that_was_not_asked_says_so():
    # Arrange
    heard = Agent("c", "host-c", sac=True, second_hand=True)
    # Act
    activity = look_everywhere(lambda host: Look([heard]), targets=[HERE])
    # Assert
    assert [(a.name, a.note) for a in activity.elsewhere] == [("c", "not asked")]


def test_records_of_an_asked_host_about_others_stand_beside_the_list_too(fanout):
    # Arrange
    heard = Agent("c", "host-c", sac=True, second_hand=True)
    answer = {"agents": [], "elsewhere": [heard.to_dict()], "problems": []}
    # Act
    activity = everywhere([], (0, json.dumps(answer), ""))
    # Assert
    assert ([a.name for a in activity.elsewhere], names(activity)) == (["c"], [])


def test_an_agent_of_an_asked_host_that_cannot_be_read_stays_in_the_list():
    # Arrange
    agent = Agent("a", "host-a", sac=True)
    # Act
    activity = look_everywhere(lambda host: Look([agent]), targets=[HERE])
    # Assert
    assert (names(activity), activity.elsewhere) == ([("a", "host-a", "unknown")], [])


def test_a_host_that_is_left_out_is_not_asked_and_not_named(fanout):
    # Arrange
    heard = Agent("b", "host-b", sac=True, second_hand=True)
    mine = Agent("a", "host-a")
    # Act
    activity = look_everywhere(
        lambda host: Look([mine, heard]),
        targets=[HERE, THERE],
        except_hosts=["host-b"],
    )
    # Assert
    assert (names(activity), activity.elsewhere, activity.said()) == (
        [("a", "host-a", "unknown")],
        [],
        [],
    )


def test_an_unknown_host_to_leave_out_is_refused(fanout):
    # Arrange
    wrong = ["host-x"]
    # Act
    refused = pytest.raises(UnknownHostFilter, match="host-x")
    # Assert
    with refused:
        look_everywhere(lambda host: Look(), targets=[HERE], except_hosts=wrong)


def test_who_needs_a_person_comes_first_and_the_longest_idle_next():
    # Arrange
    states = [("working", None), ("idle", 3), ("stopped", None), ("idle", 40)]
    agents = [
        Agent(f"a{n}", "host-a", state=state, idle_minutes=minutes)
        for n, (state, minutes) in enumerate([*states, ("question", None)])
    ]
    # Act
    activity = look_everywhere(lambda host: Look(agents), targets=[HERE])
    # Assert
    assert [agent.name for agent in activity.agents] == ["a4", "a3", "a1", "a0", "a2"]
