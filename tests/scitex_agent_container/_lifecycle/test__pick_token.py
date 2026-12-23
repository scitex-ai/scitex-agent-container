"""Tests for settling ``claude.token_file`` on one account at a start."""

from __future__ import annotations

from pathlib import Path

import pytest

from scitex_agent_container._lifecycle._pick_token import (
    use_free_codex_account,
    use_free_token_file,
)
from scitex_agent_container.config import AgentConfig, ClaudeSpec


def test_another_login_is_left_alone():
    # Arrange
    config = AgentConfig(name="a", claude=ClaudeSpec(account="work"))
    # Act
    handled = use_free_token_file(config)
    # Assert
    assert handled is False


def test_a_named_file_is_kept(tmp_path: Path):
    # Arrange
    named = str(tmp_path / "token")
    config = AgentConfig(name="a", claude=ClaudeSpec(token_file=named))
    # Act
    use_free_token_file(config)
    # Assert
    assert config.claude.token_file == named


def test_a_pattern_without_tokens_stops_the_start(tmp_path: Path):
    # Arrange
    pattern = str(tmp_path / "*" / "token")
    config = AgentConfig(name="a", claude=ClaudeSpec(token_file=pattern))
    # Act
    # Assert
    with pytest.raises(FileNotFoundError, match="add-token"):
        use_free_token_file(config)


def test_a_named_codex_account_is_kept():
    # Arrange
    config = AgentConfig(name="a", subscription_account="openai:work")
    # Act
    use_free_codex_account(config)
    # Assert
    assert config.subscription_account == "openai:work"
