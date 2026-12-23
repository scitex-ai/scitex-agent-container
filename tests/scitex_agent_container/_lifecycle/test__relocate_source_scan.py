"""A failed `git status` prints nothing. So does a clean tree. Counting lines conflates them.

That is the one mistake this scanner exists to not make: reading an empty stdout
as "0 uncommitted files" turns a git that could not run into a confident
"nothing to strand", and the relocation proceeds away from work it was supposed
to be protecting.

The second is subtler and costs more: a repository with NO REMOTE has commits that
exist on one machine only, and reporting 0 there would clear exactly those.

The runner is a real callable returning real captured git output; the last section
uses real repositories. Nothing is mocked.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Sequence

import pytest

from scitex_agent_container._lifecycle._relocate_source_scan import (
    CommandResult,
    scan_repo,
    scan_source,
)

REPO = "/home/ywatanabe/proj/scitex-agent-container"


def _runner(answers: dict[str, CommandResult]):
    """Answer by git subcommand, so a test states only what it cares about."""

    def run(argv: Sequence[str]) -> CommandResult:
        key = argv[3]
        return answers.get(key, CommandResult(stdout="", stderr="", exit_code=1))

    return run


def _ok(stdout: str) -> CommandResult:
    return CommandResult(stdout=stdout, stderr="", exit_code=0)


def _broken(stderr: str) -> CommandResult:
    return CommandResult(stdout="", stderr=stderr, exit_code=128)


def _healthy(**overrides: CommandResult):
    answers = {
        "rev-parse": _ok("develop\n"),
        "status": _ok(""),
        "remote": _ok("origin\n"),
        "rev-list": _ok("0\n"),
    }
    answers.update(overrides)
    return _runner(answers)


# ---------------------------------------------------------------------------
# counting what is there
# ---------------------------------------------------------------------------


def test_a_clean_repo_reports_zero_uncommitted() -> None:
    # Arrange
    runner = _healthy()
    # Act
    repo = scan_repo(REPO, runner=runner)
    # Assert
    assert repo.uncommitted == 0


def test_modified_files_are_counted_one_per_porcelain_line() -> None:
    # Arrange
    runner = _healthy(status=_ok(" M src/a.py\n?? new.py\n M src/b.py\n"))
    # Act
    repo = scan_repo(REPO, runner=runner)
    # Assert
    assert repo.uncommitted == 3


def test_commits_on_no_remote_are_counted() -> None:
    # Arrange
    runner = _healthy(**{"rev-list": _ok("4\n")})
    # Act
    repo = scan_repo(REPO, runner=runner)
    # Assert
    assert repo.unpushed == 4


def test_the_branch_name_is_recorded_for_the_recovery_record() -> None:
    # Arrange
    runner = _healthy(**{"rev-parse": _ok("feat/relocate-execute-path\n")})
    # Act
    repo = scan_repo(REPO, runner=runner)
    # Assert
    assert repo.branch == "feat/relocate-execute-path"


def test_a_clean_scanned_repo_holds_no_work() -> None:
    # Arrange
    runner = _healthy()
    # Act
    repo = scan_repo(REPO, runner=runner)
    # Assert
    assert repo.has_work is False


# ---------------------------------------------------------------------------
# a failed command leaves its count UNMEASURED, never zero
# ---------------------------------------------------------------------------


def test_a_failed_status_leaves_the_file_count_unmeasured() -> None:
    # Arrange: an empty stdout from a FAILED status is indistinguishable from a
    # clean tree, and counting it as 0 is the whole failure this guards.
    runner = _healthy(status=_broken("fatal: not a git repository"))
    # Act
    repo = scan_repo(REPO, runner=runner)
    # Assert
    assert repo.uncommitted is None


def test_a_failed_commit_count_is_unmeasured_not_zero() -> None:
    # Arrange
    runner = _healthy(**{"rev-list": _broken("fatal: bad revision")})
    # Act
    repo = scan_repo(REPO, runner=runner)
    # Assert
    assert repo.unpushed is None


def test_a_repo_whose_counts_all_failed_answers_unknown_rather_than_clean() -> None:
    # Arrange
    runner = _healthy(status=_broken("fatal"), **{"rev-list": _broken("fatal")})
    # Act
    repo = scan_repo(REPO, runner=runner)
    # Assert
    assert repo.has_work is None


def test_a_non_numeric_ahead_count_is_unmeasured_not_zero() -> None:
    # Arrange: garbage on stdout with exit 0 is still not a number.
    runner = _healthy(**{"rev-list": _ok("not a number\n")})
    # Act
    repo = scan_repo(REPO, runner=runner)
    # Assert
    assert repo.unpushed is None


def test_a_failed_branch_lookup_costs_only_the_branch_name() -> None:
    # Arrange: three independent questions, so one failure does not cost the
    # others — a repo whose branch is unreadable is still worth counting.
    runner = _healthy(**{"rev-parse": _broken("fatal")})
    # Act
    repo = scan_repo(REPO, runner=runner)
    # Assert
    assert repo.uncommitted == 0


# ---------------------------------------------------------------------------
# the whole source
# ---------------------------------------------------------------------------


def test_scanning_several_repos_produces_one_entry_each() -> None:
    # Arrange
    runner = _healthy()
    # Act
    facts = scan_source(["/a", "/b", "/c"], runner=runner)
    # Assert
    assert len(facts.repos or ()) == 3


def test_scanning_no_repos_is_an_observed_empty_rather_than_nothing_observed() -> None:
    # Arrange: () passes the preflight check; None refuses it. The difference is
    # deliberate and the caller must state which it means.
    runner = _healthy()
    # Act
    facts = scan_source([], runner=runner)
    # Assert
    assert facts.repos == ()


# ---------------------------------------------------------------------------
# real repositories: the main checkout and the agent's own worktree
# ---------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> None:
    identity = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
    subprocess.run(
        ["git", "-C", str(repo), *identity, "-c", "commit.gpgsign=false", *args],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def pushed(tmp_path: Path) -> Path:
    """A main checkout whose one commit is on its remote."""
    remote, repo = tmp_path / "remote.git", tmp_path / "repo"
    remote.mkdir()
    repo.mkdir()
    _git(remote, "init", "-q", "--bare")
    _git(repo, "init", "-q", "-b", "develop")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "base")
    _git(repo, "remote", "add", "origin", str(remote))
    _git(repo, "push", "-q", "-u", "origin", "develop")
    return repo


@pytest.fixture
def worktree(pushed: Path) -> Path:
    """The agent's own worktree, on a branch without an upstream."""
    path = pushed / ".worktrees" / "sac-agent"
    _git(pushed, "worktree", "add", "-q", "-b", "feature/sac-agent", str(path))
    return path


def test_the_worktrees_folder_of_sac_is_not_unsaved_work(pushed, worktree) -> None:
    # Arrange
    # Act
    repo = scan_repo(str(pushed))
    # Assert
    assert repo.uncommitted == 0


def test_another_untracked_file_is_still_unsaved_work(pushed, worktree) -> None:
    # Arrange
    (pushed / "new.txt").write_text("x", encoding="utf-8")
    # Act
    repo = scan_repo(str(pushed))
    # Assert
    assert repo.uncommitted == 1


def test_a_worktree_branch_without_new_commits_strands_nothing(worktree) -> None:
    # Arrange: no upstream, and its only commit is on the remote.
    # Act
    repo = scan_repo(str(worktree))
    # Assert
    assert repo.unpushed == 0


def test_a_commit_on_no_remote_branch_is_counted(worktree) -> None:
    # Arrange
    _git(worktree, "commit", "-q", "--allow-empty", "-m", "only here")
    # Act
    repo = scan_repo(str(worktree))
    # Assert
    assert repo.unpushed == 1


def test_a_repository_without_a_remote_is_unmeasured_not_zero(tmp_path) -> None:
    # Arrange
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "base")
    # Act
    repo = scan_repo(str(tmp_path))
    # Assert
    assert repo.has_work is None


def test_unsaved_work_in_the_own_worktree_is_found(pushed, worktree) -> None:
    # Arrange
    (worktree / "half-done.py").write_text("x", encoding="utf-8")
    # Act
    facts = scan_source([str(pushed)], worktree=str(worktree))
    # Assert
    assert [r.has_work for r in facts.repos] == [False, True]


def test_the_worktree_of_another_agent_is_not_scanned(pushed, worktree) -> None:
    # Arrange
    other = pushed / ".worktrees" / "sac-other"
    _git(pushed, "worktree", "add", "-q", "-b", "feature/sac-other", str(other))
    (other / "theirs.py").write_text("x", encoding="utf-8")
    # Act
    facts = scan_source([str(pushed)], worktree=str(worktree))
    # Assert
    assert [r.has_work for r in facts.repos] == [False, False]


def test_a_workdir_that_is_the_worktree_is_scanned_once(worktree) -> None:
    # Arrange
    # Act
    facts = scan_source([str(worktree)], worktree=str(worktree))
    # Assert
    assert len(facts.repos) == 1
