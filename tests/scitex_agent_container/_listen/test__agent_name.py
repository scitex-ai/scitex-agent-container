"""An agent name in a request is a plain folder name, or the request is refused."""

from __future__ import annotations

import asyncio
import types

import pytest

from scitex_agent_container._listen._agent_delete import agent_delete
from scitex_agent_container._listen._agent_exec_send import agent_exchange, agent_send
from scitex_agent_container._listen._agent_handshake import (
    agent_handshake_ack,
    agent_handshake_start,
    agent_handshake_status,
)
from scitex_agent_container._listen._agent_name import is_agent_name
from scitex_agent_container._listen._agent_restart import agent_restart
from scitex_agent_container._listen._tail import agent_tail
from scitex_agent_container._listen.server import agent_status


def _spec():
    return {
        "apiVersion": "scitex-agent-container/v3",
        "kind": "Agent",
        "spec": {"role": "head"},
    }


@pytest.mark.parametrize("name", ["a", "scitex-dev", "pr1502_implementer", "v0.48", "9"])
def test_plain_name_is_accepted(name):
    # Arrange
    given = name
    # Act
    got = is_agent_name(given)
    # Assert
    assert got is True


@pytest.mark.parametrize(
    "name",
    ["", ".", "..", "a..b", "../x", "/x", "a/b", "-x", "--yes", "a b", "a\n", "é", None, 3],
)
def test_other_name_is_not_accepted(name):
    # Arrange
    given = name
    # Act
    got = is_agent_name(given)
    # Assert
    assert got is False


@pytest.mark.parametrize("name", ["../../../elsewhere", "--force", "a..b"])
def test_start_refuses_a_name_that_is_not_plain(listener_env, name):
    # Arrange
    headers = listener_env.host_headers()
    # Act
    with listener_env.client() as client:
        got = client.post(
            "/agents", headers=headers, json={"name": name, "spec": _spec()}
        )
    # Assert
    assert (got.status_code, got.json().get("kind")) == (400, "spec_invalid")


def test_refused_name_writes_no_definition(listener_env):
    # Arrange
    headers = listener_env.host_headers()
    target = listener_env.root / "abs"
    # Act
    with listener_env.client() as client:
        client.post(
            "/agents", headers=headers, json={"name": str(target), "spec": _spec()}
        )
    # Assert
    assert not target.exists()


@pytest.mark.parametrize(
    "handler",
    [
        agent_delete,
        agent_exchange,
        agent_handshake_ack,
        agent_handshake_start,
        agent_handshake_status,
        agent_restart,
        agent_send,
        agent_status,
        agent_tail,
    ],
)
def test_every_route_on_an_agent_folder_refuses_dots(handler):
    # Arrange
    request = types.SimpleNamespace(path_params={"name": ".."})
    # Act
    got = asyncio.run(handler(request))
    # Assert
    assert got.status_code == 400
