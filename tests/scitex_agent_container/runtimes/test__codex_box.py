"""The input box of Codex. The rows are those of Codex 0.180.0, without grey text."""

from __future__ import annotations

import pytest

from scitex_agent_container.runtimes._codex_box import (
    codex_holds_only,
    codex_input_box,
)

RULE = "─" * 40
FOOTER = "  GPT-6.2 Sol medium · /work"
MESSAGE = "(wake a1) The deadline moved.\n\nPlease answer."
BOX = "› (wake a1) The deadline moved.\n\n  Please answer."


@pytest.mark.parametrize(
    "pane, expected",
    [
        (f"› old words\n\n• Done.\n\n› \n\n{FOOTER}", ""),
        (f"• Done.\n{RULE}\n› \n{RULE}\n{FOOTER}", ""),
        ("• Done.\n\n› \n\n", ""),
        (f"› half a\n  thought\n\n{FOOTER}", "half a thought"),
        ("• Done.\n$ ", None),
    ],
)
def test_the_text_in_the_box(pane, expected):
    # Arrange
    # Act
    box = codex_input_box(pane)
    # Assert
    assert box == expected


@pytest.mark.parametrize(
    "pane",
    [
        f"{BOX}\n\n{FOOTER}",
        f"{RULE}\n{BOX}\n{RULE}\n{FOOTER}",
        # The footer was grey.
        f"{BOX}\n\n",
        # Taller than the box.
        f"› Please answer.\n\n{FOOTER}",
        f"› [Pasted Content 1200 chars]\n\n{FOOTER}",
    ],
)
def test_our_own_message_is_recognized(pane):
    # Arrange
    # Act
    ours = codex_holds_only(pane, MESSAGE)
    # Assert
    assert ours is True


@pytest.mark.parametrize(
    "pane",
    [
        f"› \n\n{FOOTER}",
        f"› wait {BOX[2:]}\n\n{FOOTER}",
        f"{BOX} and more\n\n{FOOTER}",
        f"› [Pasted Content 1200 chars][Pasted Content 9 chars]\n\n{FOOTER}",
        "  Allow this command?\n› 1. Yes, proceed\n  2. No\n",
    ],
)
def test_nothing_else_is_taken_for_our_message(pane):
    # Arrange
    # Act
    ours = codex_holds_only(pane, MESSAGE)
    # Assert
    assert ours is False
