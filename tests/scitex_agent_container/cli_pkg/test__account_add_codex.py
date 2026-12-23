"""Tests for ``sac accounts add-codex`` with a stand-in login program."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from scitex_agent_container._account.codex_account import CodexAccountSyncError
from scitex_agent_container._account.codex_pick import Quota
from scitex_agent_container.cli_pkg._account_add_codex import (
    _refuse_known_account,
    add_codex_cmd,
)

STORE = ".scitex/agent-container/accounts/openai"


def _jwt(claims: dict) -> str:
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"x.{body}.x"


@pytest.fixture
def codex(tmp_path: Path) -> str:
    """A program that writes the login of account ``acc-1``, like codex does."""
    claims = {"https://api.openai.com/auth": {"chatgpt_account_id": "acc-1"}}
    login = json.dumps(
        {
            "auth_mode": "chatgpt",
            "last_refresh": "2026-12-23T00:00:00Z",
            "tokens": {"id_token": _jwt(claims), "account_id": "acc-1"},
        }
    )
    program = tmp_path / "codex"
    program.write_text(
        f"#!/bin/sh\ncat > \"$CODEX_HOME/auth.json\" <<'X'\n{login}\nX\n"
    )
    program.chmod(0o700)
    return str(program)


def _run(home: Path, *arguments: str):
    return CliRunner(env={"HOME": str(home)}).invoke(add_codex_cmd, [*arguments])


def test_the_login_is_stored_under_the_name(tmp_path: Path, codex: str):
    # Arrange
    # Act
    _run(tmp_path, "work", "--codex-bin", codex)
    # Assert
    assert (tmp_path / STORE / "work" / "auth.json").is_file()


def test_no_login_folder_is_left_behind(tmp_path: Path, codex: str):
    # Arrange
    # Act
    _run(tmp_path, "work", "--codex-bin", codex)
    # Assert
    assert [p.name for p in (tmp_path / STORE).iterdir()] == ["work"]


def test_the_same_working_account_under_a_second_name_is_refused(
    tmp_path: Path, codex: str
):
    # Arrange
    _run(tmp_path, "work", "--codex-bin", codex)
    root = tmp_path / STORE
    login = root / "work" / "auth.json"
    # Act
    # Assert
    with pytest.raises(CodexAccountSyncError, match="same account as work"):
        _refuse_known_account(login, "private", root, lambda _: Quota(12.0))


def test_an_expired_login_of_the_same_account_is_no_obstacle(
    tmp_path: Path, codex: str
):
    # Arrange
    _run(tmp_path, "old", "--codex-bin", codex)
    root = tmp_path / STORE
    login = root / "old" / "auth.json"
    # Act
    refused = _refuse_known_account(
        login, "new", root, lambda _: Quota(None, "expired")
    )
    # Assert
    assert refused is None


def test_a_stored_login_is_skipped_without_yes(tmp_path: Path, codex: str):
    # Arrange
    _run(tmp_path, "work", "--codex-bin", codex)
    # Act
    result = _run(tmp_path, "work", "--codex-bin", codex)
    # Assert
    assert (result.exit_code, "already stored" in result.output) == (0, True)


def test_a_bad_name_is_refused(tmp_path: Path, codex: str):
    # Arrange
    # Act
    result = _run(tmp_path, "../bad", "--codex-bin", codex)
    # Assert
    assert result.exit_code == 1
