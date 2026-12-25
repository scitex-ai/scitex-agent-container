"""``claude.account`` with a stored one-year token keeps the agent's own home."""

from __future__ import annotations

import io
import json
import time
from pathlib import Path

import pytest

from scitex_agent_container._account.claude_tokens import (
    save_token,
    stored_token_file,
)
from scitex_agent_container._creds import NoHealthyAccountError
from scitex_agent_container._creds._pause import Pause, write_pause
from scitex_agent_container._lifecycle._restart_preflight import (
    resolve_successor_credential,
)
from scitex_agent_container._lifecycle._start_preflight import (
    _rotate_to_healthy_account,
)
from scitex_agent_container._state._preflight_creds import (
    check_spec_oauth_credentials,
)
from scitex_agent_container._state.account_store import _store_path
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


def _browser_login(account: str) -> None:
    folder = _store_path(None, Path.home()) / account
    folder.mkdir(parents=True)
    expires = int((time.time() + 6 * 3600) * 1000)
    (folder / ".credentials.json").write_text(
        json.dumps({"claudeAiOauth": {"accessToken": "x", "expiresAt": expires}})
    )


@pytest.fixture
def token_only(home, env_save_restore):
    """The store holds a one-year token for ``work`` and nothing else."""
    for name in ("ANTHROPIC_API_KEY", "SAC_ANTHROPIC_API_KEY"):
        env_save_restore.delete(name)
    env_save_restore.set("SCITEX_DIR", str(home / ".scitex"))
    return save_token("work", _TOKEN)


def test_the_check_before_a_start_accepts_the_stored_token(token_only):
    # Arrange
    config = _agent()
    # Act
    login = check_spec_oauth_credentials(config)
    # Assert
    assert login == token_only


@pytest.mark.parametrize("others", [(), ("private",)], ids=["alone", "another-login"])
def test_a_start_stays_on_the_account_with_the_token(token_only, others):
    # Arrange
    for account in others:
        _browser_login(account)
    config = _agent()
    # Act
    _rotate_to_healthy_account(config, log_stream=io.StringIO())
    # Assert
    assert config.claude.account == "work"


def test_a_restart_has_no_browser_login_to_probe(token_only):
    # Arrange
    config = _agent()
    # Act
    found = resolve_successor_credential(config)
    # Assert
    assert found == (None, "")


def test_a_paused_account_is_not_started_on_its_token(token_only):
    # Arrange
    folder = _store_path(None, Path.home()) / "work"
    write_pause(folder, Pause("work", active=True, reason="rest"))
    # Act
    refusal = pytest.raises(NoHealthyAccountError, match="PAUSED")
    # Assert
    with refusal:
        _rotate_to_healthy_account(_agent(), log_stream=io.StringIO())
