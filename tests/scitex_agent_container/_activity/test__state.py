"""The state of an agent, from what its pane shows."""

from __future__ import annotations

import pytest

from scitex_agent_container._activity._state import read_state

from .._helpers.drawn_sessions import (
    IDLE,
    INPUT_BOX,
    LIMIT_MENU,
    PERMISSION,
    RESUME,
    WORKING,
)

LIMIT = "● You've hit your weekly limit · resets Dec 29, 8am\n"
CODEX_WORKS = "• Working (12s • esc to interrupt)\n› Ask Codex to do anything\n"


@pytest.mark.parametrize(
    ("screen", "program", "state"),
    [
        pytest.param(WORKING, "claude", ("working", ""), id="works"),
        pytest.param(IDLE, "claude", ("idle", ""), id="idle"),
        pytest.param(PERMISSION, "claude", ("question", "permission"), id="asks"),
        pytest.param(LIMIT_MENU, "claude", ("question", "usage limit"), id="limit menu"),
        pytest.param(RESUME, "claude", ("question", "how to resume"), id="resume"),
        pytest.param(LIMIT + INPUT_BOX, "claude", ("idle", "usage limit"), id="limit"),
        pytest.param(CODEX_WORKS, "codex", ("working", ""), id="codex works"),
        pytest.param("", "claude", ("unknown", ""), id="an empty screen"),
        pytest.param("$ \n", "codex", ("unknown", ""), id="no known screen"),
    ],
)
def test_a_screen_has_one_state(screen, program, state):
    # Arrange
    text = screen
    # Act
    found = read_state(text, program)
    # Assert
    assert found == state
