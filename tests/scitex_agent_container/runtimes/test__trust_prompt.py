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
#: In a git repository (seen 2026-12-23).
REPOSITORY_ON_NO = (
    " Trust this repository?\n\n /work\n\n"
    " Files here can run code without asking.\n\n"
    " ❯ No, exit\n"
    "   Yes, I trust this repository\n\n"
    " enter to confirm · esc to cancel\n"
)


def _on_yes(pane: str) -> str:
    return pane.replace(" ❯ No, exit", "   No, exit").replace(
        "   Yes, I trust", " ❯ Yes, I trust"
    )


PANES = pytest.mark.parametrize(
    "on_no", [ON_NO, REPOSITORY_ON_NO], ids=["folder", "repository"]
)
MODULES = pytest.mark.parametrize(
    "module", [runtime_prompts, tmux_prompts], ids=["runtimes", "tmux"]
)


def _keys_sent(module, pane: str) -> list[str]:
    sent: list[str] = []
    module.detect_and_respond(pane, set(), sent.append)
    return sent


@MODULES
@PANES
def test_cursor_on_no_moves_down_without_confirming(module, on_no: str) -> None:
    # Arrange
    pane = on_no
    # Act
    sent = _keys_sent(module, pane)
    # Assert
    assert sent == ["Down"]


@MODULES
@PANES
def test_cursor_on_yes_confirms(module, on_no: str) -> None:
    # Arrange
    pane = _on_yes(on_no)
    # Act
    sent = _keys_sent(module, pane)
    # Assert
    assert sent == ["Enter"]


@MODULES
@PANES
def test_open_picker_is_not_ready(module, on_no: str) -> None:
    # Arrange
    pane = on_no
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
