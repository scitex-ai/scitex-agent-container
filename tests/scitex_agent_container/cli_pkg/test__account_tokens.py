"""Tests for ``sac accounts add-token`` and ``check-tokens``."""

from __future__ import annotations

from pathlib import Path

from click.testing import CliRunner

from scitex_agent_container._account.claude_tokens import save_token, store_root
from scitex_agent_container.cli_pkg._account_tokens import (
    WIPE_SCREEN,
    _ask_token,
    add_token_cmd,
    check_tokens_cmd,
)


def test_the_printed_token_is_wiped_from_the_screen():
    # Arrange
    runner = CliRunner()
    # Act
    with runner.isolation(input="secret\n") as streams:
        _ask_token()
        shown = streams[0].getvalue().decode()
    # Assert
    assert (shown.endswith(WIPE_SCREEN), "secret" in shown) == (True, False)


def test_a_bad_account_name_is_refused_before_any_login(tmp_path: Path):
    # Arrange
    runner = CliRunner(env={"HOME": str(tmp_path)})
    # Act
    result = runner.invoke(add_token_cmd, ["good", "../bad"])
    # Assert
    assert "account name '../bad'" in result.output


def test_a_login_that_cannot_start_stores_nothing(tmp_path: Path):
    # Arrange
    runner = CliRunner(env={"HOME": str(tmp_path)})
    missing = str(tmp_path / "no-claude")
    # Act
    result = runner.invoke(add_token_cmd, ["work", "--claude-bin", missing])
    # Assert
    assert (result.exit_code, list(tmp_path.iterdir())) == (1, [])


def test_a_stored_login_is_skipped_without_yes(tmp_path: Path):
    # Arrange
    save_token("work", "sk-ant-oat01-old", store_root(tmp_path))
    runner = CliRunner(env={"HOME": str(tmp_path)})
    # Act
    result = runner.invoke(add_token_cmd, ["work"])
    # Assert
    assert (result.exit_code, "already stored" in result.output) == (0, True)


def test_dry_run_names_the_file(tmp_path: Path):
    # Arrange
    runner = CliRunner(env={"HOME": str(tmp_path)})
    # Act
    result = runner.invoke(add_token_cmd, ["work", "--dry-run"])
    # Assert
    assert "claude-login/work/token" in result.output.replace("\n", "")


def test_checking_without_tokens_names_the_command(tmp_path: Path):
    # Arrange
    runner = CliRunner(env={"HOME": str(tmp_path)})
    # Act
    result = runner.invoke(check_tokens_cmd, [])
    # Assert
    assert "sac accounts add-token NAME" in result.output
