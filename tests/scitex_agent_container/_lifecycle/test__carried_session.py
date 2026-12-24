"""A start follows a session that was copied to another Claude account."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from scitex_agent_container._lifecycle._carried_session import follow_carried_session


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / ".claude/projects/-work").mkdir(parents=True)
    return tmp_path


def _write(home: Path, name: str, owner: str, source: str = "", age: int = 0) -> None:
    """A transcript as Claude Code 2.1.355 starts it, ``age`` seconds old."""
    message: dict = {"type": "user", "sessionId": name}
    if source:
        message["forkedFrom"] = {"sessionId": source, "messageUuid": "m"}
    lines = [
        {"type": "session-owner", "accountUuid": owner, "sessionId": name},
        {"type": "api-request-route", "sessionId": name},
        message,
    ]
    path = home / f".claude/projects/-work/{name}.jsonl"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    then = path.stat().st_mtime - age
    os.utime(path, (then, then))


def test_the_copy_is_continued(home: Path) -> None:
    # Arrange
    _write(home, "first", "a")
    _write(home, "copy", "b", source="first")
    # Act
    found = follow_carried_session([home], "first")
    # Assert
    assert found == "copy"


def test_a_copy_of_the_copy_is_continued(home: Path) -> None:
    # Arrange
    _write(home, "first", "a")
    _write(home, "second", "b", source="first")
    _write(home, "third", "a", source="second")
    # Act
    found = follow_carried_session([home], "first")
    # Assert
    assert found == "third"


def test_the_newest_of_two_copies_is_continued(home: Path) -> None:
    # Arrange
    _write(home, "first", "a")
    _write(home, "older", "b", source="first", age=100)
    _write(home, "newer", "c", source="first")
    # Act
    found = follow_carried_session([home], "first")
    # Assert
    assert found == "newer"


def test_a_branch_of_the_same_account_is_not_followed(home: Path) -> None:
    # Arrange
    _write(home, "first", "a")
    _write(home, "branch", "a", source="first")
    # Act
    found = follow_carried_session([home], "first")
    # Assert
    assert found == "first"


def test_a_session_without_a_transcript_stays(home: Path) -> None:
    # Arrange
    _write(home, "other", "a")
    # Act
    found = follow_carried_session([home], "first")
    # Assert
    assert found == "first"
