"""The tests have a tmux server of their own (``tests/conftest.py``).

Only asks the default server for its list; that starts nothing and changes
nothing there.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    shutil.which("tmux") is None, reason="tmux is not installed on this host"
)


def _names(*server: str) -> list[str]:
    asked = ["tmux", *server, "list-sessions", "-F", "#{session_name}"]
    result = subprocess.run(asked, capture_output=True, text=True, timeout=30)
    return result.stdout.split()


@pytest.fixture
def session():
    """A session started as the product starts one: no server is named."""
    name = f"sac-private-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        ["tmux", "new-session", "-d", "-s", name, "sleep", "60"],
        check=True,
        capture_output=True,
        timeout=30,
    )
    yield name
    subprocess.run(
        ["tmux", "kill-session", "-t", f"={name}:"],
        check=False,
        capture_output=True,
        timeout=30,
    )


def test_session_of_a_test_is_on_the_server_of_the_tests(
    session, tmux_server_of_the_tests
):
    # Arrange
    socket = tmux_server_of_the_tests / f"tmux-{os.getuid()}" / "default"
    # Act
    names = _names("-S", str(socket))
    # Assert
    assert session in names


def test_session_of_a_test_is_not_on_the_default_server(session):
    # Arrange
    default_socket = Path("/tmp") / f"tmux-{os.getuid()}" / "default"
    # Act
    names = _names("-S", str(default_socket))
    # Assert
    assert session not in names
