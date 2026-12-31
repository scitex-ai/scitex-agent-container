"""The self-test names the stage that is broken."""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

import pytest

import scitex_agent_container
from scitex_agent_container._wake import check_wake

SOURCE = Path(scitex_agent_container.__file__).parents[1]


def broken() -> tuple[str, str]:
    return next(((s.name, s.problem) for s in check_wake() if s.problem), ("", ""))


@pytest.fixture
def config(tmp_path, env_save_restore):
    """config.yaml with one good folder; the self-test runs this checkout."""
    if shutil.which("tmux") is None:
        pytest.skip("tmux is not installed on this host")
    (tmp_path / "wake").mkdir(mode=0o700)
    file = tmp_path / "config.yaml"
    file.write_text(f"wake: {{folders: [{tmp_path / 'wake'}]}}")
    env_save_restore.set("SCITEX_AGENT_CONTAINER_CONFIG", str(file))
    env_save_restore.set("PYTHONPATH", str(SOURCE))
    return file


def test_a_broken_config_is_the_stage_config(config):
    # Arrange
    config.write_text("wake: {tries: 0}")
    # Act
    stage, _ = broken()
    # Assert
    assert stage == "config"


def test_a_missing_folder_is_the_stage_folders(config, tmp_path):
    # Arrange
    (tmp_path / "wake").rmdir()
    # Act
    stage, _ = broken()
    # Assert
    assert stage == "folders"


def test_a_text_that_no_run_looks_at_is_the_stage_timer(config, tmp_path):
    # Arrange
    file = tmp_path / "wake" / "alpha--1.txt"
    file.write_text("words")
    os.utime(file, (time.time() - 660,) * 2)
    # Act
    found = broken()
    # Assert
    assert found == ("timer", "no run has looked at alpha--1.txt for 11 min")


def test_a_text_that_was_tried_just_now_is_no_problem_of_the_timer(config, tmp_path):
    # Arrange
    file = tmp_path / "wake" / "alpha--1.txt"
    file.write_text("words")
    os.utime(file, (time.time() - 660,) * 2)
    (tmp_path / "wake" / "alpha--1.txt.state").write_text("{}")
    # Act
    stages = {stage.name: stage.problem for stage in check_wake()}
    # Assert
    assert stages["timer"] == ""


def test_no_tmux_is_the_stage_tmux(config, tmp_path, env_save_restore):
    # Arrange
    (tmp_path / "bin").mkdir()
    env_save_restore.set("PATH", str(tmp_path / "bin"))
    # Act
    stage, _ = broken()
    # Assert
    assert stage == "claude: tmux"


def test_a_command_that_does_not_start_is_the_stage_command(
    config, tmp_path, env_save_restore
):
    # Arrange — the command finds another package under this name.
    package = tmp_path / "other" / "scitex_agent_container"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("raise SystemExit('broken installation')")
    env_save_restore.set("PYTHONPATH", str(tmp_path / "other"))
    # Act
    found = broken()
    # Assert
    assert found == ("claude: command", "exit status 1, it said: broken installation")
