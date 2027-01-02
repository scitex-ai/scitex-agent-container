"""The options and answers of ``sac agents send-from-folder``."""

from __future__ import annotations

import json
import os
import shutil
import time

import pytest
from click.testing import CliRunner

from scitex_agent_container.cli import main

NO_SERVER = f"sac-no-server-{os.getpid()}"


@pytest.fixture
def folder(tmp_path, env_save_restore):
    if shutil.which("tmux") is None:
        pytest.skip("tmux is not installed on this host")
    env_save_restore.set("SCITEX_AGENT_CONTAINER_CONFIG", str(tmp_path / "config.yaml"))
    folder = tmp_path / "wake"
    folder.mkdir(mode=0o700)
    for name in ("alpha--1.txt", "nonsense.txt"):
        (folder / name).write_text("private words")
        os.utime(folder / name, (time.time() - 60,) * 2)
    return folder


def run(*args: str):
    command = ["agents", "send-from-folder", "--socket", NO_SERVER, *args]
    return CliRunner().invoke(main, command)


def test_it_only_looks_without_apply(folder):
    # Arrange
    # Act
    said = run(str(folder)).output
    names = sorted(file.name for file in folder.iterdir())
    # Assert
    assert (said.count("\n"), names) == (2, ["alpha--1.txt", "nonsense.txt"])


def test_a_failed_text_is_exit_status_one(folder):
    # Arrange
    # Act
    result = run(str(folder), "--apply")
    # Assert
    assert (result.exit_code, "private" in result.output) == (1, False)


def test_json_has_one_entry_per_text(folder):
    # Arrange
    # Act
    answer = json.loads(run(str(folder), "--json").stdout)
    # Assert
    assert (answer["mode"], [text["result"] for text in answer["texts"]]) == (
        "look",
        ["retry", "failed"],
    )


def test_a_broken_section_is_exit_status_two(folder, tmp_path):
    # Arrange
    (tmp_path / "config.yaml").write_text("wake: {tries: 0}")
    # Act
    result = run("--apply")
    # Assert
    assert (result.exit_code, "wake.tries" in result.output) == (2, True)


def test_a_missing_folder_is_exit_status_two(folder, tmp_path):
    # Arrange
    # Act
    result = run(str(tmp_path / "gone"), "--apply")
    # Assert
    assert (result.exit_code, "folder-problem" in result.output) == (2, True)


def test_apply_and_dry_run_contradict_each_other(folder):
    # Arrange
    # Act
    result = run(str(folder), "--apply", "--dry-run")
    # Assert
    assert (result.exit_code, "cannot be combined" in result.output) == (2, True)
