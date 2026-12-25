"""Tests for ``spec.claude.token_file`` (a long-lived Claude login)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scitex_agent_container._lifecycle._restart_preflight import (
    resolve_successor_credential,
)
from scitex_agent_container._state._claude_token_file import (
    declared_token_file,
    read_token_file,
)
from scitex_agent_container._state._preflight_creds import (
    check_spec_oauth_credentials,
)
from scitex_agent_container.config import AgentConfig, ClaudeSpec
from scitex_agent_container.config._claude_validation import validate_claude
from scitex_agent_container.config._explicit_fields import required_fields_for_kind
from scitex_agent_container.runtimes._apptainer_auth import auth_argv
from scitex_agent_container.runtimes._apptainer_auth_bind import credentials_file_bind
from scitex_agent_container.runtimes._apptainer_secret_env import (
    redact_secret_env_to_file,
)
from scitex_agent_container.runtimes._sdk_common import provision_anthropic_auth

VALUE = "long-lived-value"


@pytest.fixture
def token_file(tmp_path: Path) -> Path:
    path = tmp_path / "token"
    path.write_text(VALUE + "\n")
    path.chmod(0o600)
    return path


def _config(token_file: Path, workdir: Path) -> AgentConfig:
    return AgentConfig(
        name="shared-login",
        runtime="apptainer",
        workdir=str(workdir),
        claude=ClaudeSpec(token_file=str(token_file)),
    )


def test_declared_token_file_is_none_without_the_field():
    # Arrange
    claude = ClaudeSpec()
    # Act
    path = declared_token_file(claude)
    # Assert
    assert path is None


def test_read_token_file_strips_the_newline(token_file: Path):
    # Arrange
    path = token_file
    # Act
    value = read_token_file(path)
    # Assert
    assert value == VALUE


def test_read_token_file_refuses_a_missing_file(tmp_path: Path):
    # Arrange
    path = tmp_path / "absent"
    # Act
    refusal = pytest.raises(FileNotFoundError, match="claude setup-token")
    # Assert
    with refusal:
        read_token_file(path)


def test_read_token_file_refuses_a_file_others_can_read(token_file: Path):
    # Arrange
    token_file.chmod(0o644)
    # Act
    refusal = pytest.raises(ValueError, match="chmod 600")
    # Assert
    with refusal:
        read_token_file(token_file)


@pytest.mark.parametrize("content", ["", "\n", "Your token: abc\n"])
def test_read_token_file_refuses_anything_but_one_token(
    token_file: Path, content: str
):
    # Arrange
    token_file.write_text(content)
    # Act
    refusal = pytest.raises(ValueError, match="exactly one token")
    # Assert
    with refusal:
        read_token_file(token_file)


def test_auth_argv_passes_only_the_token(
    token_file: Path, tmp_path: Path, env_save_restore
):
    # Arrange — Claude Code would prefer an API key to the token.
    env_save_restore.set("ANTHROPIC_API_KEY", "other")
    config = _config(token_file, tmp_path)
    # Act
    argv = auth_argv(config, state_dir=tmp_path / "state")
    # Assert
    assert argv == ["--env", f"CLAUDE_CODE_OAUTH_TOKEN={VALUE}"]


def test_token_does_not_stay_in_argv(token_file: Path, tmp_path: Path):
    # Arrange
    state = tmp_path / "state"
    argv = auth_argv(_config(token_file, tmp_path), state_dir=state)
    # Act
    swept = redact_secret_env_to_file(argv, state_dir=state)
    # Assert
    assert VALUE not in " ".join(swept)


def test_no_credentials_file_is_bound(token_file: Path, tmp_path: Path):
    # Arrange
    config = _config(token_file, tmp_path)
    # Act
    flags = credentials_file_bind(config)
    # Assert
    assert flags == []


def test_start_check_accepts_the_token_file(token_file: Path, tmp_path: Path):
    # Arrange — an empty home: the lead's own login must not be asked.
    config = _config(token_file, tmp_path)
    # Act
    checked = check_spec_oauth_credentials(config, home=tmp_path / "home")
    # Assert
    assert checked == token_file


def test_start_check_refuses_a_missing_token_despite_an_api_key(
    tmp_path: Path, env_save_restore
):
    # Arrange
    env_save_restore.set("ANTHROPIC_API_KEY", "other")
    config = _config(tmp_path / "absent", tmp_path)
    # Act
    refusal = pytest.raises(FileNotFoundError)
    # Assert
    with refusal:
        check_spec_oauth_credentials(config)


def test_restart_check_has_nothing_to_probe(token_file: Path, tmp_path: Path):
    # Arrange
    config = _config(token_file, tmp_path)
    # Act
    resolved = resolve_successor_credential(config)
    # Assert
    assert resolved == (None, "")


def test_restart_check_refuses_a_missing_token(tmp_path: Path):
    # Arrange
    config = _config(tmp_path / "absent", tmp_path)
    # Act
    refusal = pytest.raises(FileNotFoundError)
    # Assert
    with refusal:
        resolve_successor_credential(config)


@pytest.mark.parametrize(
    "other",
    [
        {"account": "a"},
        {"credentials_file": "/x/.credentials.json"},
        {"credentials_files": ["/x/.credentials.json"]},
    ],
)
def test_validation_refuses_two_logins(other: dict):
    # Arrange
    spec = {"claude": {"token_file": "/x/token", **other}}
    # Act
    errors = validate_claude(spec)
    # Assert
    assert any("token_file" in error for error in errors)


def test_validation_accepts_the_token_file_alone():
    # Arrange
    spec = {"claude": {"token_file": "/x/token"}}
    # Act
    errors = validate_claude(spec)
    # Assert
    assert errors == []


def test_headless_runner_uses_the_token(tmp_path: Path, env_save_restore):
    # Arrange — a login file that expired long ago lies in the same place.
    old = tmp_path / ".credentials.json"
    old.write_text(json.dumps({"claudeAiOauth": {"expiresAt": 1}}))
    env_save_restore.set("CLAUDE_CONFIG_DIR", str(tmp_path))
    env_save_restore.set("CLAUDE_CODE_OAUTH_TOKEN", VALUE)
    # Act
    path = provision_anthropic_auth()
    # Assert
    assert path == "oauth_token_env"


def test_existing_specs_need_not_name_the_field():
    # Arrange
    fields = required_fields_for_kind("Agent")
    # Act
    paths = {field.path for field in fields}
    # Assert
    assert "claude.token_file" not in paths
