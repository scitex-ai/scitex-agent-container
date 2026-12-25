"""``sac agents restart`` waits until the agent can take a message."""

from __future__ import annotations

import socket
from types import SimpleNamespace

import pytest

from scitex_agent_container.cli_pkg.lifecycle._restart_ready import messages_accepted


@pytest.fixture
def closed_port():
    """A bound socket that does not listen yet: connections are refused."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        yield sock


def _config(port):
    return SimpleNamespace(
        name="ready-test", a2a=SimpleNamespace(port=port, host="127.0.0.1")
    )


def test_waits_until_the_port_opens(closed_port):
    # Arrange
    waits = []

    def open_on_third_look(seconds):
        waits.append(seconds)
        if len(waits) == 3:
            closed_port.listen()

    # Act
    ready = messages_accepted(
        "ready-test",
        load_fn=lambda _name: _config(closed_port.getsockname()[1]),
        sleep_fn=open_on_third_look,
    )
    # Assert
    assert (ready, len(waits)) == (True, 3)


def test_says_so_when_the_port_stays_closed(closed_port):
    # Arrange
    config = _config(closed_port.getsockname()[1])
    # Act
    ready = messages_accepted("ready-test", wait_s=0.0, load_fn=lambda _name: config)
    # Assert
    assert ready is False


def test_does_not_wait_for_an_agent_without_a_port():
    # Arrange
    config = _config(None)
    # Act
    ready = messages_accepted("ready-test", load_fn=lambda _name: config)
    # Assert
    assert ready is None


def test_an_unreadable_definition_is_unknown_not_a_failure():
    # Arrange
    def unreadable(name):
        raise FileNotFoundError(name)

    # Act
    ready = messages_accepted("ready-test", load_fn=unreadable)
    # Assert
    assert ready is None
