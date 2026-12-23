"""Tests for logging in to several accounts in a row."""

from __future__ import annotations

import contextlib
from pathlib import Path

import click
import pytest

from scitex_agent_container.cli_pkg._account_each import each_account


@pytest.fixture
def targets(tmp_path: Path) -> dict[str, Path]:
    (tmp_path / "old").write_text("x")
    return {name: tmp_path / name for name in ("bad", "old", "new")}


def _login(asked: list[str]):
    def login(name: str) -> str:
        asked.append(name)
        if name == "bad":
            raise click.ClickException("refused")
        return "stored"

    return login


def test_a_failure_does_not_stop_the_next_account(targets: dict[str, Path]):
    # Arrange
    asked: list[str] = []
    # Act
    with contextlib.suppress(click.ClickException):
        each_account(targets, _login(asked), dry_run=False, yes=False)
    # Assert
    assert asked == ["bad", "new"]


def test_the_failed_accounts_are_named_at_the_end(targets: dict[str, Path]):
    # Arrange
    login = _login([])
    # Act
    # Assert
    with pytest.raises(click.ClickException, match="no login for: bad"):
        each_account(targets, login, dry_run=False, yes=False)


def test_yes_renews_a_stored_login(targets: dict[str, Path]):
    # Arrange
    asked: list[str] = []
    # Act
    each_account({"old": targets["old"]}, _login(asked), dry_run=False, yes=True)
    # Assert
    assert asked == ["old"]


def test_dry_run_logs_in_to_nothing(targets: dict[str, Path]):
    # Arrange
    asked: list[str] = []
    # Act
    each_account(targets, _login(asked), dry_run=True, yes=False)
    # Assert
    assert asked == []
