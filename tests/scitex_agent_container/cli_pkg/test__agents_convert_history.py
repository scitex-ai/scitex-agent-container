"""Tests for ``sac agents convert-history``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from scitex_agent_container.cli_pkg._agents_convert_history import (
    convert_history_cmd,
)


@pytest.fixture
def arguments(tmp_path: Path) -> list[str]:
    session = tmp_path / "s-1.jsonl"
    session.write_text(json.dumps({"type": "user"}) + "\n")
    return [str(session), "--to", "codex", "--out", str(tmp_path / "out")]


def test_dry_run_names_the_session(arguments: list[str]):
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(convert_history_cmd, [*arguments, "--dry-run"])
    # Assert
    assert "session id: s-1" in result.output


def test_dry_run_writes_nothing(arguments: list[str], tmp_path: Path):
    # Arrange
    runner = CliRunner()
    # Act
    runner.invoke(convert_history_cmd, [*arguments, "--dry-run"])
    # Assert
    assert not (tmp_path / "out").exists()


def test_without_yes_it_refuses(arguments: list[str]):
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(convert_history_cmd, arguments)
    # Assert
    assert "without --yes/-y" in " ".join(result.output.split())


def test_a_failure_is_one_clear_line(arguments: list[str], tmp_path: Path):
    # Arrange
    converter = ["--converter", str(tmp_path / "absent")]
    # Act
    result = CliRunner().invoke(convert_history_cmd, [*arguments, "-y", *converter])
    # Assert
    assert result.output.startswith("Error: no converter at")
