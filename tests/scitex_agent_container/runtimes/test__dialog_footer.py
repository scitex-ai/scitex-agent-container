"""The footer of a dialog is found whatever its capitals."""

from __future__ import annotations

import pytest

from scitex_agent_container.runtimes._dialog_footer import (
    asks_to_confirm,
    asks_to_select,
)


@pytest.mark.parametrize("line", ["Enter to confirm · Esc", "enter to confirm · esc"])
def test_confirm_footer_is_found_in_both_spellings(line: str) -> None:
    # Arrange
    screen = f"  1. Yes\n  {line} to cancel"
    # Act
    found = asks_to_confirm(screen)
    # Assert
    assert found is True


@pytest.mark.parametrize("line", ["Enter to select", "enter to select"])
def test_select_footer_is_found_in_both_spellings(line: str) -> None:
    # Arrange
    screen = f"  1. Yes\n  {line} · n to add notes"
    # Act
    found = asks_to_select(screen)
    # Assert
    assert found is True


def test_a_plain_screen_has_no_confirm_footer() -> None:
    # Arrange
    screen = "press enter when you are ready to confirm it"
    # Act
    found = asks_to_confirm(screen)
    # Assert
    assert found is False
