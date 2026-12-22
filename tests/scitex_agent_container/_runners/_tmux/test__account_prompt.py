"""sac must not answer the "belongs to another account" menu.

Recorded 2026-12-22 (Claude Code 2.1.355): a session taken over under a second
account. sac read the selected row as unsent text, pressed Enter, and Claude
quit without a reason in the log.
"""

from __future__ import annotations

import pytest

from scitex_agent_container._runners._tmux import prompts as runner_prompts
from scitex_agent_container._runners._tmux._account_prompt import OTHER_ACCOUNT
from scitex_agent_container.runtimes import prompts as runtime_prompts
from scitex_agent_container.runtimes._tui_drain import drain_modals_until_ready

_MENU = """
  This session belongs to another account

  Started as    another account
  Logged in as  someone@example.com

  ❯ Exit Claude Code
    Change login
    Copy to someone@example.com and continue

  enter to confirm · esc to exit
"""


@pytest.mark.parametrize("prompts", [runner_prompts, runtime_prompts])
def test_no_key_is_sent_to_the_menu(prompts) -> None:
    # Arrange
    sent: list[str] = []
    # Act
    name = prompts.detect_and_respond(_MENU, set(), sent.append)
    # Assert
    assert (name, sent) == (OTHER_ACCOUNT, [])


def test_the_start_fails_at_once_without_pressing_a_key() -> None:
    # Arrange
    sent: list[str] = []
    # Act
    ready = drain_modals_until_ready(
        "agent",
        capture_fn=lambda name: _MENU,
        send_keys_fn=sent.append,
        exists_fn=lambda name: True,
        timeout_s=5,
        sleep_fn=lambda seconds: None,
    )
    # Assert
    assert (ready, sent) == (False, [])


@pytest.mark.parametrize("prompts", [runner_prompts, runtime_prompts])
def test_the_selected_row_of_an_unknown_menu_is_not_unsent_text(prompts) -> None:
    # Arrange
    menu = "  Something new\n  ❯ Quit\n    Go on\n  Enter to confirm"
    sent: list[str] = []
    # Act
    prompts.detect_and_respond(menu, set(), sent.append)
    # Assert
    assert sent == []


@pytest.mark.parametrize("prompts", [runner_prompts, runtime_prompts])
def test_real_unsent_text_is_still_submitted(prompts) -> None:
    # Arrange
    sent: list[str] = []
    # Act
    prompts.detect_and_respond("❯ please go on", set(), sent.append)
    # Assert
    assert sent == ["Enter"]
