"""Who sends a request: an agent's own token decides, a ``caller`` field does not.

The HTTP tests drive the real app (``listener_env``). Where the answer needs the
rights of an agent, the handler gets the rights check as an argument.
"""

from __future__ import annotations

import asyncio
import types

import pytest

from scitex_agent_container._listen._agent_exec import agents_start
from scitex_agent_container._listen._agent_restart import agent_restart
from scitex_agent_container._listen._request_caller import resolve_request_caller


def _state(agent=None, presented=False):
    return types.SimpleNamespace(
        authenticated_agent=agent, agent_token_presented=presented
    )


def test_token_names_the_caller_when_the_field_is_missing():
    # Arrange
    state = _state("limited", True)
    # Act
    got = resolve_request_caller(state, None)
    # Assert
    assert (got.caller, got.refusal) == ("limited", None)


@pytest.mark.parametrize("claimed", ["lead", ""])
def test_field_that_differs_from_the_token_is_refused(claimed):
    # Arrange
    state = _state("limited", True)
    # Act
    got = resolve_request_caller(state, claimed)
    # Assert
    assert "does not match" in got.refusal


def test_unrecognised_token_is_refused_without_a_field():
    # Arrange
    state = _state(None, True)
    # Act
    got = resolve_request_caller(state, None)
    # Assert
    assert "not recognised" in got.refusal


def test_host_key_alone_stays_the_operator():
    # Arrange
    state = _state()
    # Act
    got = resolve_request_caller(state, None)
    # Assert
    assert (got.caller, got.refusal) == (None, None)


def test_host_key_with_a_field_keeps_the_named_caller():
    # Arrange
    state = _state()
    # Act
    got = resolve_request_caller(state, "older-agent")
    # Assert
    assert (got.caller, got.refusal) == ("older-agent", None)


class _Request:
    """What the handlers read of a request, with the state the middleware sets."""

    def __init__(self, body, state, name="lead"):
        self._body = body
        self.state = state
        self.path_params = {"name": name}

    async def json(self):
        return self._body


@pytest.mark.parametrize("extra", [{}, {"caller": "limited"}])
def test_start_asks_for_the_rights_of_the_token_owner(extra):
    # Arrange
    asked = []

    def gate(*, caller):
        asked.append(caller)
        return ("deny", "no")

    request = _Request({"name": "new", **extra}, _state("limited", True))
    # Act
    asyncio.run(agents_start(request, spawn_gate=gate))
    # Assert
    assert asked == ["limited"]


def test_restart_asks_for_the_rights_of_the_token_owner():
    # Arrange
    asked = []

    def gate(*, caller, target):
        asked.append((caller, target))
        return ("deny", "no")

    request = _Request({}, _state("limited", True))
    # Act
    asyncio.run(agent_restart(request, manage_gate=gate))
    # Assert
    assert asked == [("limited", "lead")]


@pytest.mark.parametrize("path", ["/agents", "/agents/lead/restart"])
def test_route_refuses_a_field_that_names_another_agent(listener_env, path):
    # Arrange
    headers = listener_env.agent_headers("limited")
    # Act
    with listener_env.client() as client:
        got = client.post(path, headers=headers, json={"name": "n", "caller": "boss"})
    # Assert
    assert "does not match" in got.json()["reason"]


@pytest.mark.parametrize("path", ["/agents", "/agents/lead/restart"])
def test_route_refuses_an_unrecognised_token(listener_env, path):
    # Arrange
    headers = listener_env.unknown_agent_headers()
    # Act
    with listener_env.client() as client:
        got = client.post(path, headers=headers, json={"name": "n"})
    # Assert
    assert got.status_code == 403


def test_refused_start_runs_no_program(listener_env):
    # Arrange
    headers = listener_env.agent_headers("limited")
    # Act
    with listener_env.client() as client:
        client.post("/agents", headers=headers, json={"name": "n", "caller": ""})
    # Assert
    assert listener_env.sac_calls.read_text() == ""


def test_operator_without_a_field_still_starts_agents(listener_env):
    # Arrange
    headers = listener_env.host_headers()
    # Act
    with listener_env.client() as client:
        client.post("/agents", headers=headers, json={"name": "new"})
    # Assert
    assert listener_env.sac_calls.read_text() == "agents start new\n"
