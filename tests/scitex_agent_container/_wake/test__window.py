"""Which window belongs to an agent, and a window that is gone."""

from __future__ import annotations

import shutil
import uuid

import pytest

from scitex_agent_container._screens import Screens
from scitex_agent_container._wake._window import type_part, window_of


@pytest.mark.parametrize(
    "sessions, expected",
    [
        (["tui-alpha", "alpha"], "alpha"),
        (["tui-alpha"], "tui-alpha"),
        (["alphabet"], None),
        ([], None),
    ],
)
def test_only_the_window_of_this_very_agent_counts(sessions, expected):
    # Arrange
    # Act
    found = window_of("alpha", sessions)
    # Assert
    assert found == expected


@pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux is not installed")
def test_a_window_that_closed_meanwhile_is_a_reason_and_no_crash():
    # Arrange
    screens = Screens(f"sac-no-server-{uuid.uuid4().hex[:8]}")
    # Act
    why = type_part(screens, "alpha", "words")
    # Assert
    assert why == "the window could not be read"
