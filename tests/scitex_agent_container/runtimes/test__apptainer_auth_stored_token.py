"""``claude.account`` with a stored one-year token keeps the agent's own home."""

from __future__ import annotations

from pathlib import Path

import pytest

from scitex_agent_container._account.claude_tokens import (
    save_token,
    stored_token_file,
)
from scitex_agent_container.config import AgentConfig, ClaudeSpec
from scitex_agent_container.runtimes._apptainer_auth import (
    auth_argv,
    credentials_file_bind,
)

_TOKEN = "sk-ant-oat-example"  # pragma: allowlist secret


@pytest.fixture
def home(tmp_path: Path, env_save_restore) -> Path:
    env_save_restore.set("HOME", str(tmp_path))
    return tmp_path


def _agent() -> AgentConfig:
    return AgentConfig(name="a", claude=ClaudeSpec(account="work"))


def test_the_stored_token_is_the_only_login(home):
    # Arrange
    save_token("work", _TOKEN)
    # Act
    argv = auth_argv(_agent(), home / "state")
    # Assert
    assert argv == ["--env", f"CLAUDE_CODE_OAUTH_TOKEN={_TOKEN}"]


def test_no_login_file_is_bound_next_to_the_token(home):
    # Arrange
    save_token("work", _TOKEN)
    # Act
    binds = credentials_file_bind(_agent())
    # Assert
    assert binds == []


def test_the_token_of_another_account_is_not_used(home):
    # Arrange
    save_token("private", _TOKEN)
    # Act
    found = stored_token_file("work")
    # Assert
    assert found is None


@pytest.mark.parametrize("name", ["", "openai:work", "../work"])
def test_a_name_that_is_no_account_has_no_token(home, name):
    # Arrange
    save_token("work", _TOKEN)
    # Act
    found = stored_token_file(name)
    # Assert
    assert found is None


def test_says_so_when_claude_reads_the_hosts_definition(home, capfd):
    # Arrange
    host = home / ".claude"
    host.mkdir()
    (host / ".credentials.json").write_text("{}")
    # Act
    auth_argv(AgentConfig(name="a", claude=ClaudeSpec()), home / "state")
    # Assert
    assert f"from {host}, not from the" in " ".join(capfd.readouterr().err.split())
