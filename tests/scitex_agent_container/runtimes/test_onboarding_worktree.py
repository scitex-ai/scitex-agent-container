"""First-start answers for an agent that works in a linked git worktree."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scitex_agent_container.runtimes.onboarding import ensure_project_onboarding

APPROVED = "hasClaudeMdExternalIncludesApproved"
SHOWN = "hasClaudeMdExternalIncludesWarningShown"


def _git(folder: Path, *arguments: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "-C", str(folder), *identity, *arguments], check=True)


@pytest.fixture
def main_checkout(tmp_path: Path) -> Path:
    main = (tmp_path / "repo").resolve()
    main.mkdir()
    _git(main, "init", "-q")
    _git(main, "commit", "-q", "--allow-empty", "-m", "first")
    _git(main, "worktree", "add", "-q", "-b", "topic", str(main / ".worktrees" / "a"))
    return main


def _projects(home: Path) -> dict:
    return json.loads((home / ".claude.json").read_text())["projects"]


def test_imports_are_allowed_under_the_main_checkout(
    tmp_path: Path, main_checkout: Path
):
    # Arrange
    worktree = main_checkout / ".worktrees" / "a"
    # Act
    ensure_project_onboarding(str(worktree), home=tmp_path)
    # Assert
    assert _projects(tmp_path)[str(main_checkout)] == {APPROVED: True, SHOWN: True}


def test_an_earlier_no_is_kept(tmp_path: Path, main_checkout: Path):
    # Arrange
    answer = {APPROVED: False, SHOWN: True}
    config = {"projects": {str(main_checkout): answer}}
    (tmp_path / ".claude.json").write_text(json.dumps(config))
    # Act
    ensure_project_onboarding(str(main_checkout / ".worktrees" / "a"), home=tmp_path)
    # Assert
    assert _projects(tmp_path)[str(main_checkout)] == answer


def test_the_main_checkout_itself_gets_one_entry(tmp_path: Path, main_checkout: Path):
    # Arrange
    # Act
    ensure_project_onboarding(str(main_checkout), home=tmp_path)
    # Assert
    assert list(_projects(tmp_path)) == [str(main_checkout)]
