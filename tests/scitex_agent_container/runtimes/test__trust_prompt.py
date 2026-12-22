"""The unnumbered folder-trust picker (Claude Code, seen 2026-12-22)."""

from __future__ import annotations

import pytest

from scitex_agent_container._runners._tmux import prompts as tmux_prompts
from scitex_agent_container.runtimes import prompts as runtime_prompts
from scitex_agent_container.runtimes._trust_prompt import (
    trust_cursor_on_no,
    trust_cursor_on_yes,
)

ON_NO = (
    " Claude Code will be able to read, edit, and execute files here.\n\n"
    " Security guide\n\n"
    " ❯ No, exit\n"
    "   Yes, I trust this folder\n\n"
    " Enter to confirm · Esc to cancel\n"
)
ON_YES = ON_NO.replace(" ❯ No, exit", "   No, exit").replace(
    "   Yes, I trust", " ❯ Yes, I trust"
)
MODULES = pytest.mark.parametrize(
    "module", [runtime_prompts, tmux_prompts], ids=["runtimes", "tmux"]
)


def _keys_sent(module, pane: str) -> list[str]:
    sent: list[str] = []
    module.detect_and_respond(pane, set(), sent.append)
    return sent


@MODULES
def test_cursor_on_no_moves_down_without_confirming(module) -> None:
    # Arrange
    pane = ON_NO
    # Act
    sent = _keys_sent(module, pane)
    # Assert
    assert sent == ["Down"]


@MODULES
def test_cursor_on_yes_confirms(module) -> None:
    # Arrange
    pane = ON_YES
    # Act
    sent = _keys_sent(module, pane)
    # Assert
    assert sent == ["Enter"]


@MODULES
def test_open_picker_is_not_ready(module) -> None:
    # Arrange
    pane = ON_NO
    # Act
    ready = module.is_ready(pane)
    # Assert
    assert ready is False


def test_prose_quoting_the_options_is_not_the_picker() -> None:
    # Arrange
    pane = (
        "It offers No, exit and Yes, I trust this folder.\n"
        "Enter to confirm is the footer.\n❯ \n"
    )
    # Act
    seen = (trust_cursor_on_no(pane), trust_cursor_on_yes(pane))
    # Assert
    assert seen == (False, False)
