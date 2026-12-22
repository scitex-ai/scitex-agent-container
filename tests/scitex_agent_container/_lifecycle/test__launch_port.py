"""``_lifecycle._launch_port`` — "ready" means the agent can take a message.

NO MOCKS: real sockets, the real heartbeat writer, real state dirs.
"""

from __future__ import annotations

import socket
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Iterator

import pytest

from scitex_agent_container._lifecycle._launch_port import message_address
from scitex_agent_container._lifecycle._launch_verify import (
    UNVERIFIED,
    VERIFIED_FAILED,
    VERIFIED_UP,
    LaunchVerdict,
    verify_launch,
)
from scitex_agent_container._runners._session_state import write_heartbeat


class _Runtime:
    def __init__(self, alive: bool = True) -> None:
        self.alive = alive

    def is_running(self, config) -> bool:  # noqa: ARG002 - runtime seam shape
        return self.alive


@pytest.fixture
def bound() -> Iterator[socket.socket]:
    """A bound socket that refuses connections until ``listen()``."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        yield sock


def _config(port: object, host: str = "127.0.0.1") -> SimpleNamespace:
    return SimpleNamespace(name="ready-x", a2a=SimpleNamespace(port=port, host=host))


def _verify(state_dir: Path, sock: socket.socket, **kwargs) -> LaunchVerdict:
    launched_at = time.time()
    write_heartbeat(state_dir, pid=4242, state="starting")
    return verify_launch(
        _config(sock.getsockname()[1]),
        kwargs.pop("runtime", _Runtime()),
        launched_at=launched_at,
        window_s=kwargs.pop("window_s", 0.3),
        poll_interval_s=0.05,
        state_dir=state_dir,
        **kwargs,
    )


def test_open_port_and_heartbeat_verify_up(tmp_path: Path, bound) -> None:
    # Arrange
    bound.listen()
    # Act
    verdict = _verify(tmp_path, bound)
    # Assert
    assert verdict.status == VERIFIED_UP


def test_heartbeat_with_closed_port_is_unverified(tmp_path: Path, bound) -> None:
    # Arrange
    port = bound.getsockname()[1]
    # Act
    verdict = _verify(tmp_path, bound)
    # Assert
    assert (verdict.status, f"127.0.0.1:{port}" in verdict.evidence) == (
        UNVERIFIED,
        True,
    )


def test_start_waits_until_the_port_opens(tmp_path: Path, bound) -> None:
    # Arrange
    waits: list[float] = []

    def open_on_second_wait(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 2:
            bound.listen()

    # Act
    verdict = _verify(tmp_path, bound, window_s=30.0, sleep_fn=open_on_second_wait)
    # Assert
    assert (verdict.status, len(waits)) == (VERIFIED_UP, 2)


def test_death_before_the_port_opens_is_a_failure(tmp_path: Path, bound) -> None:
    # Arrange
    runtime = _Runtime(alive=False)
    # Act
    verdict = _verify(tmp_path, bound, runtime=runtime)
    # Assert
    assert verdict.status == VERIFIED_FAILED


def test_agent_without_a_port_has_no_address() -> None:
    # Arrange
    config = _config(None)
    # Act
    address = message_address(config)
    # Assert
    assert address is None


def test_wildcard_bind_is_checked_on_loopback() -> None:
    # Arrange
    config = _config(19000, host="0.0.0.0")
    # Act
    address = message_address(config)
    # Assert
    assert address == ("127.0.0.1", 19000)
