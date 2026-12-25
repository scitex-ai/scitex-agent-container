"""sac carries a session over when its Claude account changed.

The screens were recorded 2026-12-23 with Claude Code 2.1.355 (addresses
replaced), the one with four rows by the operator with 2.1.354.
"""

from __future__ import annotations

import pytest

from scitex_agent_container._runners._tmux import prompts as runner_prompts
from scitex_agent_container._runners._tmux._account_prompt import OTHER_ACCOUNT
from scitex_agent_container.runtimes import prompts as runtime_prompts
from scitex_agent_container.runtimes._tui_drain import drain_modals_until_ready

_SIDES = "▔" * 60


def _owner_screen(selected: str, *more: str) -> str:
    rows = ["Exit Claude Code", "Change login", "Copy to b@example.com and continue"]
    return "\n".join(
        [
            "❯ Remember the word CEDAR and answer with it only.",
            "● CEDAR",
            _SIDES,
            "  This session belongs to another account",
            "",
            "  Started as    a@example.com",
            "  Logged in as  b@example.com",
            "",
            *(f"  {'❯' if r == selected else ' '} {r}" for r in [*rows, *more]),
            "",
            "  enter to confirm · esc to exit",
        ]
    )


def _copy_screen(selected: str) -> str:
    return "\n".join(
        [
            "● CEDAR",
            _SIDES,
            "  Copy this session to b@example.com?",
            "",
            "  Continuing this conversation in a new account shares its history, "
            "including the files that Claude read, with that account.",
            "",
            *(f"  {'❯' if r == selected else ' '} {r}" for r in ("Continue", "Go Back")),
            "",
            "  enter to confirm · esc to cancel",
        ]
    )


_AGAIN = "Continue, and don't ask again for a@example.com → b@example.com"
_READY = "❯ \n  ⏵⏵ bypass permissions on (shift+tab to cycle)"


class _Claude:
    """The two screens as Claude shows them, driven by the keys sac sends."""

    def __init__(self, *more: str, dropped: int = 0) -> None:
        self.more, self.dropped = more, dropped
        self.rows = [
            "Exit Claude Code",
            "Change login",
            "Copy to b@example.com and continue",
            *more,
        ]
        self.row, self.screen, self.result = 0, "owner", ""

    def show(self, name: str) -> str:
        if self.screen == "owner":
            return _owner_screen(self.rows[self.row], *self.more)
        if self.screen == "copy":
            return _copy_screen(("Continue", "Go Back")[self.row])
        return _READY

    def press(self, key: str) -> None:
        if self.dropped:
            self.dropped -= 1
        elif key in ("Up", "Down"):
            last = len(self.rows) - 1 if self.screen == "owner" else 1
            self.row = min(max(self.row + (1 if key == "Down" else -1), 0), last)
        elif self.screen == "owner" and self.rows[self.row].startswith("Copy to"):
            self.screen, self.row = "copy", 1
        elif self.screen == "copy" and self.row == 0:
            self.screen, self.result = "ready", "carried over"
        else:
            self.screen, self.result = "ready", "gave up"


def _drain(claude: _Claude) -> bool:
    return drain_modals_until_ready(
        "agent",
        capture_fn=claude.show,
        send_keys_fn=claude.press,
        exists_fn=lambda name: True,
        timeout_s=30,
        poll_s=0.01,
        settle_quiet_s=0,
        settle_max_s=0.02,
    )


@pytest.mark.parametrize(
    "claude",
    [
        pytest.param(_Claude(), id="three rows"),
        pytest.param(_Claude(_AGAIN), id="four rows"),
        pytest.param(_Claude(dropped=1), id="a key was lost"),
    ],
)
def test_a_start_carries_the_session_over(claude: _Claude) -> None:
    # Arrange
    expected = "carried over"
    # Act
    _drain(claude)
    # Assert
    assert claude.result == expected


@pytest.mark.parametrize(
    ("screen", "keys"),
    [
        pytest.param(_owner_screen("Exit Claude Code"), ["Down"], id="exit"),
        pytest.param(_owner_screen("Change login"), ["Down"], id="login"),
        pytest.param(
            _owner_screen("Copy to b@example.com and continue"), ["Enter"], id="copy"
        ),
        pytest.param(_owner_screen(_AGAIN, _AGAIN), ["Up"], id="one row too far"),
        pytest.param(_copy_screen("Go Back"), ["Up"], id="go back"),
        pytest.param(_copy_screen("Continue"), ["Enter"], id="continue"),
        pytest.param(_owner_screen("Quit", "Quit"), [], id="unknown row"),
    ],
)
def test_the_key_follows_from_the_selected_row(screen: str, keys: list[str]) -> None:
    # Arrange
    sent: list[str] = []
    # Act
    runtime_prompts.detect_and_respond(screen, set(), sent.append)
    # Assert
    assert sent == keys


def test_a_start_stops_at_a_row_it_does_not_know() -> None:
    # Arrange
    claude = _Claude()
    claude.rows = ["Quit"]
    claude.more = ("Quit",)
    # Act
    ready = _drain(claude)
    # Assert
    assert (ready, claude.result) == (False, "")


def test_the_old_runner_sends_no_key() -> None:
    # Arrange
    sent: list[str] = []
    # Act
    name = runner_prompts.detect_and_respond(
        _owner_screen("Exit Claude Code"), set(), sent.append
    )
    # Assert
    assert (name, sent) == (OTHER_ACCOUNT, [])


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
