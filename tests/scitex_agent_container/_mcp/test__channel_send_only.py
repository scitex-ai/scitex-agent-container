"""``sac mcp channel --send-only`` idles without the ``mcp`` library.

Every test talks to a real process over its real stdin and stdout.
"""

from __future__ import annotations

import time

import pytest

pytest.importorskip("fastmcp")

from tests.scitex_agent_container._mcp.test__stdio_front import (  # noqa: E402
    _GREETING,
    _keep_greeting,
    _server,
    _talk,
)

_IDLE = (
    "from scitex_agent_container._mcp.channel import main\n"
    "main(name='probe', listen_url='http://127.0.0.1:9', send_only=True)"
)
_FULL = (
    "import asyncio\n"
    "from scitex_agent_container._mcp.channel import _run\n"
    "asyncio.run(_run('probe', 'http://127.0.0.1:9', None, subscribe=False))"
)
_CALLS = [
    {"id": 10, "method": "tools/call", "params": {"name": name, "arguments": given}}
    for name, given in (
        ("a2a_inbox", {}),
        ("a2a_ack", {"msg_id": "never-received"}),
        ("a2a_send", {"target": "nobody"}),  # an argument is missing
        ("a2a_peers", {}),  # nothing listens there
    )
]


@pytest.fixture(scope="module")
def full(tmp_path_factory):
    """What the real server answers."""
    return _talk(_FULL, [*_GREETING, *_CALLS], tmp_path_factory.mktemp("full"))[0]


@pytest.fixture(scope="module")
def idle(tmp_path_factory):
    """A folder with the kept greeting, and what a start that finds it gives."""
    root = tmp_path_factory.mktemp("idle")
    _keep_greeting(root, code=_IDLE)
    return root, _talk(_IDLE, _GREETING, root)


def test_an_idle_channel_loads_no_heavy_library(idle):
    # Arrange
    _root, (_replies, heavy) = idle
    # Act
    loaded = heavy
    # Assert
    assert loaded == []


def test_the_greeting_is_the_real_channel_servers_own(idle, full):
    # Arrange
    _root, (replies, _heavy) = idle
    # Act
    expected = full[: len(replies)]
    # Assert
    assert replies == expected


def test_every_tool_call_answers_like_the_real_channel_server(idle, full):
    # Arrange
    root, _first = idle
    # Act
    replies, _heavy = _talk(_IDLE, [*_GREETING, *_CALLS], root)
    # Assert
    assert replies == full


def test_another_agent_uses_the_same_kept_greeting(idle):
    # Arrange
    root, _first = idle
    # Act
    _replies, heavy = _talk(_IDLE.replace("probe", "other"), _GREETING, root)
    # Assert
    assert heavy == []


def test_another_agent_is_greeted_under_its_own_name(idle):
    # Arrange
    root, _first = idle
    # Act
    replies, _heavy = _talk(_IDLE.replace("probe", "other"), _GREETING, root)
    # Assert
    assert replies[1]["result"]["serverInfo"]["name"] == "sac-channel-other"


def test_an_idle_channel_registers_its_node(pg_schema: str, tmp_path):
    # Arrange
    from scitex_agent_container._state.state_store_nodes import lookup_comms_node

    # Act
    with _server(_IDLE, tmp_path) as (_process, say, _said):
        say(*_GREETING)
        until = time.monotonic() + 20
        while not lookup_comms_node(name="probe") and time.monotonic() < until:
            time.sleep(0.05)
    # Assert
    assert lookup_comms_node(name="probe")["a2a_port"] == 9


def test_the_registration_goes_on_after_the_first_call(pg_schema: str, tmp_path):
    # Arrange
    from scitex_agent_container._state.state_store_nodes import lookup_comms_node

    def written() -> float:
        return (lookup_comms_node(name="probe") or {"updated_at": 0.0})["updated_at"]

    with _server(_IDLE, tmp_path) as (_process, say, _said):
        say(*_GREETING, _CALLS[0])
        first, until = written(), time.monotonic() + 40
        # Act: it is written again every ten seconds.
        while written() <= first and time.monotonic() < until:
            time.sleep(0.2)
        last = written()
    # Assert
    assert last > first > 0.0
