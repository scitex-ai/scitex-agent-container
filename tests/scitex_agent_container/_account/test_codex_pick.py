"""Tests for choosing among several Codex accounts."""

from __future__ import annotations

from pathlib import Path

import pytest

from scitex_agent_container._account.codex_pick import (
    Quota,
    pick_codex_account,
    read_quota,
)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    for name in ("full", "half", "idle"):
        folder = tmp_path / ".scitex/agent-container/accounts/openai" / name
        folder.mkdir(parents=True)
        (folder / "auth.json").write_text("{}")
    return tmp_path


def _answers(**used: float | None):
    return lambda path: Quota(used[path.parent.name], "expired")


def test_the_account_with_the_most_quota_left_is_taken(home: Path):
    # Arrange
    ask = _answers(full=100.0, half=50.0, idle=0.0)
    # Act
    picked, _ = pick_codex_account(home, ask=ask)
    # Assert
    assert picked == "openai:idle"


def test_an_account_without_an_answer_comes_after_a_known_one(home: Path):
    # Arrange
    ask = _answers(full=100.0, half=50.0, idle=None)
    # Act
    picked, _ = pick_codex_account(home, ask=ask)
    # Assert
    assert picked == "openai:half"


def test_an_account_without_an_answer_comes_before_a_used_up_one(home: Path):
    # Arrange
    ask = _answers(full=100.0, half=100.0, idle=None)
    # Act
    picked, _ = pick_codex_account(home, ask=ask)
    # Assert
    assert picked == "openai:idle"


def test_a_start_is_refused_when_every_account_is_used_up(home: Path):
    # Arrange
    ask = _answers(full=100.0, half=100.0, idle=100.0)
    # Act
    # Assert
    with pytest.raises(RuntimeError, match="no Codex account can run now"):
        pick_codex_account(home, ask=ask)


def test_an_empty_store_names_the_command(tmp_path: Path):
    # Arrange
    empty = tmp_path
    # Act
    # Assert
    with pytest.raises(RuntimeError, match="accounts add-codex"):
        pick_codex_account(empty)


def test_an_unusable_login_gives_a_reason_not_a_number(home: Path):
    # Arrange
    login = home / ".scitex/agent-container/accounts/openai/idle/auth.json"
    # Act
    quota = read_quota(login)
    # Assert
    assert quota == Quota(None, "subscription-auth-unavailable")


def test_a_spent_account_without_an_answer_is_not_taken_again(home: Path):
    # Arrange
    ask = _answers(full=100.0, half=100.0, idle=None)
    # Act
    # Assert
    with pytest.raises(RuntimeError, match="only openai:idle is left"):
        pick_codex_account(home, ask=ask, spent="openai:idle")


def test_a_spent_account_that_has_quota_again_is_taken(home: Path):
    # Arrange
    ask = _answers(full=100.0, half=100.0, idle=3.0)
    # Act
    picked, _ = pick_codex_account(home, ask=ask, spent="openai:idle")
    # Assert
    assert picked == "openai:idle"
