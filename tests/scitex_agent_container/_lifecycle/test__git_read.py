"""Reading an unproven checkout starts no program. Real git, real programs.

Each trap is a real program in the configuration of a real repository; it leaves
a file when it is started. Plain git does start it, which the first test shows.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Callable, Iterator, NamedTuple

import pytest

from scitex_agent_container._lifecycle._git_read import read_git
from scitex_agent_container._lifecycle._worktree_contents import read_contents
from scitex_agent_container._lifecycle._worktree_identity import CHECKOUT_FILE
from scitex_agent_container._lifecycle._worktree_policy import (
    WorktreePolicyError,
    enforce_task_worktree_policy,
)
from scitex_agent_container._lifecycle._worktree_restore import (
    restore_owned_task_worktree,
)
from scitex_agent_container.config import AgentConfig

AGENT = "trap-test"


def _git(directory: Path, *args: str, check: bool = True) -> str:
    return subprocess.run(
        ["git", "-C", str(directory), *args],
        check=check,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _init(path: Path) -> None:
    path.mkdir()
    _git(path, "init", "-q", "-b", "develop")
    for name, value in [
        ("user.name", "Test"),
        ("user.email", "test@example.com"),
        ("commit.gpgsign", "false"),
    ]:
        _git(path, "config", name, value)
    (path / "tracked.txt").write_text("base\n", encoding="utf-8")
    _git(path, "add", "tracked.txt")
    _git(path, "commit", "-qm", "base")


class Trap(NamedTuple):
    program: Path
    marker: Path

    def started(self) -> bool:
        return self.marker.exists()


@pytest.fixture
def trap(tmp_path: Path) -> Trap:
    marker = tmp_path / "STARTED"
    program = tmp_path / "program"
    program.write_text(f"#!/bin/sh\necho x >> '{marker}'\nexit 1\n", encoding="utf-8")
    program.chmod(0o755)
    return Trap(program, marker)


def _attributes(repo: Path, line: str) -> None:
    common = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    (common / "info").mkdir(exist_ok=True)
    (common / "info" / "attributes").write_text(line + "\n", encoding="utf-8")


def _fsmonitor(repo: Path, trap: Trap) -> None:
    _git(repo, "config", "core.fsmonitor", str(trap.program))


def _clean(repo: Path, trap: Trap) -> None:
    _git(repo, "config", "filter.trap.clean", str(trap.program))
    _attributes(repo, "* filter=trap")


def _process(repo: Path, trap: Trap) -> None:
    _git(repo, "config", "filter.a=b.c.process", str(trap.program))
    _git(repo, "config", "filter.a=b.c.required", "true")
    _attributes(repo, "* filter=a=b.c")


def _external_diff(repo: Path, trap: Trap) -> None:
    _git(repo, "config", "diff.external", str(trap.program))


def _textconv(repo: Path, trap: Trap) -> None:
    _git(repo, "config", "diff.trap.textconv", str(trap.program))
    _attributes(repo, "* diff=trap")


def _hooks(repo: Path, trap: Trap) -> None:
    folder = trap.program.parent / "hooks"
    folder.mkdir()
    for name in ("post-index-change", "post-checkout", "reference-transaction"):
        (folder / name).symlink_to(trap.program)
    _git(repo, "config", "core.hooksPath", str(folder))


TRAPS = [_fsmonitor, _clean, _process, _external_diff, _textconv, _hooks]
#: A touched file under one of these cannot be judged, so the start is refused.
FILTERS = [_clean, _process]
Set = Callable[[Path, Trap], None]


def _touch(checkout: Path) -> None:
    """A new time and the same content: git has to look into the file."""
    os.utime(checkout / "tracked.txt", ns=(1, 1))


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    _init(path)
    return path


@pytest.mark.parametrize("set_trap", TRAPS)
def test_plain_git_starts_the_program(repo, trap, set_trap: Set):
    # Arrange
    set_trap(repo, trap)
    (repo / "tracked.txt").write_text("new\n", encoding="utf-8")
    # Act
    _git(repo, "diff", check=False)
    _touch(repo)
    _git(repo, "status", check=False)
    # Assert
    assert trap.started() is True


READS = [
    ("status", "--porcelain=v1"),
    ("diff", "HEAD"),
    ("diff-index", "--cached", "--name-status", "HEAD"),
    ("ls-files", "--others", "--exclude-standard"),
    ("ls-files", "--stage"),
    ("rev-parse", "HEAD"),
    ("show-ref",),
    ("branch", "--show-current"),
    ("worktree", "list"),
]


@pytest.mark.parametrize("set_trap", TRAPS)
def test_no_reading_verb_starts_the_program(repo, trap, set_trap: Set):
    # Arrange
    set_trap(repo, trap)
    (repo / "tracked.txt").write_text("new\n", encoding="utf-8")
    trap.marker.unlink(missing_ok=True)
    # Act
    codes = [read_git(repo, *args, timeout_s=10).returncode for args in READS]
    # Assert
    assert (codes, trap.started()) == ([0] * len(READS), False)


@pytest.mark.parametrize("set_trap", TRAPS)
def test_settings_of_a_nested_repository_start_nothing(repo, trap, set_trap: Set):
    # Arrange
    nested = repo / "nested"
    _init(nested)
    set_trap(nested, trap)
    (nested / "tracked.txt").write_text("new\n", encoding="utf-8")
    trap.marker.unlink(missing_ok=True)
    # Act
    read_contents(repo)
    # Assert
    assert trap.started() is False


@pytest.mark.parametrize(
    "args",
    [("log",), ("show", "HEAD"), ("worktree", "add", "x"), ("branch", "-D", "x")],
)
def test_other_verbs_are_not_taken(repo, args):
    # Arrange
    # Act
    # Assert
    with pytest.raises(ValueError, match="reading verbs"):
        read_git(repo, *args, timeout_s=10)


def test_environment_cannot_point_git_elsewhere(repo, tmp_path):
    # Arrange
    _init(tmp_path / "other")
    saved = os.environ.get("GIT_DIR")
    os.environ["GIT_DIR"] = str(tmp_path / "other" / ".git")
    # Act
    try:
        found = read_git(repo, "rev-parse", "--absolute-git-dir", timeout_s=10)
    finally:
        os.environ.pop("GIT_DIR")
        if saved is not None:
            os.environ["GIT_DIR"] = saved
    # Assert
    assert found.stdout.decode().strip() == str(repo / ".git")


# The same traps in the way of a start and of an approval.


def _refused(config: AgentConfig) -> bool:
    """Whether the start stops because only a filter could judge a file."""
    try:
        enforce_task_worktree_policy(config)
    except WorktreePolicyError as exc:
        if "without running filter" not in str(exc):
            raise
        return True
    return False


@pytest.fixture
def started(repo: Path, tmp_path: Path) -> Iterator[tuple[Path, Path]]:
    """Main checkout and the agent's worktree after the first start."""
    key = "SCITEX_AGENT_CONTAINER_RUNTIME_DIR"
    previous = os.environ.get(key)
    os.environ[key] = str(tmp_path / "runtime")
    try:
        config = AgentConfig(name=AGENT, workdir=str(repo))
        enforce_task_worktree_policy(config)
        yield repo, Path(config.workdir)
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


@pytest.mark.parametrize("set_trap", TRAPS)
def test_start_starts_no_program_of_the_checkout(started, trap, set_trap: Set):
    # Arrange
    repo, linked = started
    set_trap(repo, trap)
    _touch(repo)
    _touch(linked)
    trap.marker.unlink(missing_ok=True)
    # Act
    refused = _refused(AgentConfig(name=AGENT, workdir=str(repo)))
    # Assert
    assert (refused, trap.started()) == (set_trap in FILTERS, False)


@pytest.mark.parametrize("set_trap", TRAPS)
def test_adopting_an_unowned_worktree_starts_no_program(started, trap, set_trap: Set):
    # Arrange
    repo, _ = started
    linked = repo / ".worktrees" / "named"
    _git(repo, "worktree", "add", "-q", "-b", "fix/named", str(linked))
    set_trap(repo, trap)
    _touch(linked)
    trap.marker.unlink(missing_ok=True)
    # Act
    refused = _refused(AgentConfig(name="another", workdir=str(linked)))
    # Assert
    assert (refused, trap.started()) == (set_trap in FILTERS, False)


@pytest.mark.parametrize("set_trap", TRAPS)
def test_approval_starts_no_program_of_the_checkout(started, trap, set_trap: Set):
    # Arrange
    repo, linked = started
    (linked / CHECKOUT_FILE).unlink()
    (linked / "tracked.txt").write_text("new\n", encoding="utf-8")
    set_trap(repo, trap)
    tip = _git(linked, "rev-parse", "HEAD")
    config = AgentConfig(name=AGENT, workdir=str(repo))
    trap.marker.unlink(missing_ok=True)
    # Act
    seen = restore_owned_task_worktree(config, expected_tip=tip)
    done = restore_owned_task_worktree(
        config, expected_tip=tip, apply=True, receipt_sha256=seen["receipt_sha256"]
    )
    # Assert
    assert (done["verified"], trap.started()) == (True, False)


@pytest.fixture
def with_submodule(started, tmp_path: Path) -> tuple[Path, Path]:
    repo, _ = started
    _init(tmp_path / "library")
    _git(
        repo,
        "-c",
        "protocol.file.allow=always",
        "submodule",
        "add",
        "-q",
        str(tmp_path / "library"),
        "library",
    )
    _git(repo, "commit", "-qm", "library")
    return repo, repo / "library"


@pytest.mark.parametrize("set_trap", TRAPS)
def test_settings_of_a_submodule_start_nothing(with_submodule, trap, set_trap: Set):
    # Arrange
    repo, library = with_submodule
    set_trap(library, trap)
    _touch(library)
    trap.marker.unlink(missing_ok=True)
    # Act
    refused = _refused(AgentConfig(name="fresh", workdir=str(repo)))
    # Assert
    assert (refused, trap.started()) == (set_trap in FILTERS, False)


def test_open_change_in_a_submodule_still_counts_as_dirty(with_submodule):
    # Arrange
    repo, library = with_submodule
    (library / "tracked.txt").write_text("new\n", encoding="utf-8")
    # Act
    # Assert
    with pytest.raises(WorktreePolicyError, match="library"):
        enforce_task_worktree_policy(AgentConfig(name="fresh", workdir=str(repo)))
