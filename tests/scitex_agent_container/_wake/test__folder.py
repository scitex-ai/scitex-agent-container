"""What a run makes of the files; the tmux server has no window at all."""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import uuid
from pathlib import Path

import pytest

from scitex_agent_container._screens import Screens
from scitex_agent_container._wake import Settings, wake_from_folders

WORDS = "please look at the new numbers"
NO_WINDOW = "the agent has no window on this tmux server"


class Folder:
    def __init__(self, path: Path):
        self.path = path
        self.path.mkdir(mode=0o700)

    def drop(self, name: str, text: str = WORDS, age: float = 60) -> Path:
        file = self.path / name
        file.write_text(text)
        then = file.stat().st_mtime - age
        os.utime(file, (then, then))
        return file

    def run(self, *more: Path, apply: bool = True, **limits):
        """(file name, result, reason) of every text."""
        settings = Settings((self.path, *more), **limits)
        screens = Screens(f"sac-no-server-{uuid.uuid4().hex[:8]}")
        outcomes = wake_from_folders(settings, screens, apply=apply)
        return [(Path(one.file).name, one.result, one.reason) for one in outcomes]

    @property
    def names(self) -> list[str]:
        return sorted(file.name for file in self.path.iterdir())

    def state(self, name: str) -> dict:
        return json.loads((self.path / f"{name}.state").read_text())


@pytest.fixture
def folder(tmp_path):
    if shutil.which("tmux") is None:
        pytest.skip("tmux is not installed on this host")
    return Folder(tmp_path / "wake")


def test_a_missing_window_is_tried_again(folder):
    # Arrange
    folder.drop("alpha--1.txt")
    # Act
    outcome = folder.run()
    # Assert
    assert outcome == [("alpha--1.txt", "retry", NO_WINDOW)]


def test_every_run_counts_one_try(folder):
    # Arrange
    folder.drop("alpha--1.txt")
    # Act
    folder.run()
    folder.run()
    # Assert
    assert folder.state("alpha--1.txt")["tries"] == 2


def test_the_last_try_is_the_failure(folder):
    # Arrange
    folder.drop("alpha--1.txt")
    folder.run(tries=2)
    # Act
    outcome = folder.run(tries=2)
    # Assert
    assert outcome == [("alpha--1.txt", "failed", f"{NO_WINDOW}; tried 2 times")]


def test_a_failed_text_keeps_its_reason_beside_it(folder):
    # Arrange
    folder.drop("alpha--1.txt")
    # Act
    folder.run(tries=1)
    # Assert
    assert (folder.names, folder.state("alpha--1.txt")["reason"]) == (
        ["alpha--1.txt.failed", "alpha--1.txt.state"],
        f"{NO_WINDOW}; tried 1 times",
    )


def test_another_text_under_the_same_name_begins_anew(folder):
    # Arrange
    folder.drop("alpha--1.txt")
    folder.run()
    folder.drop("alpha--1.txt", "other words")
    # Act
    folder.run()
    # Assert
    assert folder.state("alpha--1.txt")["tries"] == 1


def test_a_dry_run_changes_nothing(folder):
    # Arrange
    folder.drop("alpha--1.txt")
    folder.drop("nonsense.txt")
    # Act
    folder.run(apply=False)
    # Assert
    assert folder.names == ["alpha--1.txt", "nonsense.txt"]


@pytest.mark.parametrize(
    "name, text, reason",
    [
        ("nonsense.txt", WORDS, "the name is not NAME--ID.txt"),
        ("alpha--1.txt", WORDS * 100, "it is longer than 100 bytes"),
        ("alpha--1.txt", "", "it is empty"),
    ],
)
def test_a_text_that_can_never_go_fails_at_once(folder, name, text, reason):
    # Arrange
    folder.drop(name, text)
    # Act
    outcome = folder.run(text_bytes=100)
    # Assert
    assert outcome == [(name, "failed", reason)]


def test_a_link_is_refused(folder, tmp_path):
    # Arrange
    (tmp_path / "private").write_text("secret words")
    (folder.path / "alpha--1.txt").symlink_to(tmp_path / "private")
    # Act
    outcome = folder.run()
    # Assert
    assert outcome == [("alpha--1.txt", "failed", "it is a link")]


def test_a_file_that_may_still_be_written_waits(folder):
    # Arrange
    folder.drop("alpha--1.txt", age=0)
    # Act
    outcome = folder.run()
    # Assert
    assert outcome == [("alpha--1.txt", "waiting", "it may still be written")]


def test_a_time_in_the_future_does_not_wait_for_ever(folder):
    # Arrange
    folder.drop("alpha--1.txt", age=-9000)
    # Act
    outcome = folder.run()
    # Assert
    assert outcome[0][1] == "retry"


def test_only_the_oldest_text_of_an_agent_is_tried(folder):
    # Arrange
    folder.drop("alpha--a.txt", age=60)
    folder.drop("alpha--b.txt", age=90)
    folder.drop("beta--1.txt", age=30)
    # Act
    outcome = [(name, result) for name, result, _ in folder.run()]
    # Assert
    assert outcome == [
        ("alpha--b.txt", "retry"),
        ("alpha--a.txt", "waiting"),
        ("beta--1.txt", "retry"),
    ]


def test_a_failure_is_laid_down_for_the_agent_that_hears_of_them(folder):
    # Arrange
    folder.drop("nonsense.txt")
    # Act
    folder.run(report_to="beta")
    report = next(folder.path.glob("beta--failed-*.txt")).read_text()
    # Assert
    assert report == (
        f"The text nonsense.txt in {folder.path} was not delivered: "
        "the name is not NAME--ID.txt."
    )


def test_a_failed_report_makes_no_second_report(folder):
    # Arrange
    folder.drop("beta--failed-1.txt")
    # Act
    folder.run(report_to="beta", tries=1)
    # Assert
    assert list(folder.path.glob("beta--failed-*.txt")) == []


def test_the_text_is_in_no_answer_and_no_state(folder):
    # Arrange
    folder.drop("alpha--1.txt")
    # Act
    said = str(folder.run()) + (folder.path / "alpha--1.txt.state").read_text()
    # Assert
    assert "numbers" not in said


def test_two_runs_do_not_work_in_one_folder(folder):
    # Arrange
    folder.drop("alpha--1.txt")
    handle = os.open(folder.path, os.O_RDONLY)
    fcntl.flock(handle, fcntl.LOCK_EX)
    # Act
    outcome = folder.run()
    os.close(handle)
    # Assert
    assert outcome == [("wake", "waiting", "another run works here")]


def test_a_folder_that_everybody_may_write_to_is_refused(folder):
    # Arrange
    folder.path.chmod(0o777)
    # Act
    outcome = folder.run()
    # Assert
    assert outcome == [
        ("wake", "folder-problem", "every user of this computer may write there")
    ]


def test_a_missing_folder_does_not_stop_the_others(folder, tmp_path):
    # Arrange
    other = Folder(tmp_path / "other")
    other.drop("beta--1.txt")
    shutil.rmtree(folder.path)
    # Act
    outcome = [result for _, result, _ in folder.run(other.path)]
    # Assert
    assert outcome == ["folder-problem", "retry"]
