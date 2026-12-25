"""An agent in a git repository runs in its own worktree, and its conversation is filed there.

Real git repositories and a real shell. The target is asked through a real
executable named ``sac``, whose first line names this interpreter: that line is
what the relocation reads to find the target's own sac.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from scitex_agent_container._lifecycle._relocate_agent_cwd import (
    plan_target_cwd,
    read_local_worktree,
    read_worktree,
)
from scitex_agent_container._lifecycle._relocate_shell import Shell, quote
from scitex_agent_container._lifecycle._worktree_policy import (
    enforce_task_worktree_policy,
)
from scitex_agent_container.config import AgentConfig

AGENT = "moving-agent"


def _real_exec(argv, timeout_s=None):
    done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout_s)
    return {
        "exit_code": done.returncode,
        "stdout": done.stdout,
        "stderr": done.stderr,
        "timed_out": False,
    }


def _git(repo: Path, *args: str) -> None:
    identity = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
    subprocess.run(
        ["git", "-C", str(repo), *identity, "-c", "commit.gpgsign=false", *args],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q", "-b", "develop")
    _git(path, "commit", "-q", "--allow-empty", "-m", "base")
    return path


@pytest.fixture
def runtime(tmp_path: Path, env_save_restore) -> Path:
    path = tmp_path / "runtime"
    env_save_restore.set("SCITEX_AGENT_CONTAINER_RUNTIME_DIR", str(path))
    return path


@pytest.fixture
def shell(tmp_path: Path) -> Shell:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    sac = bin_dir / "sac"
    sac.write_text(f"#!{sys.executable}\n", encoding="utf-8")
    sac.chmod(0o755)
    return Shell(
        host="here", is_local=True, preamble=f"PATH={quote(str(bin_dir))}:$PATH"
    )


def _started(repo: Path) -> Path:
    """What ``sac agents start`` does: make the worktree and record it."""
    config = AgentConfig(name=AGENT, workdir=str(repo))
    enforce_task_worktree_policy(config)
    return Path(config.workdir)


def _plan(shell: Shell, workdir: Path):
    spec = {"kind": "Agent", "spec": {"workdir": str(workdir)}}
    return plan_target_cwd(shell, AGENT, spec, exec_fn=_real_exec)


def test_an_agent_without_a_record_has_no_worktree_locally(runtime) -> None:
    # Arrange
    state_dir = runtime / AGENT
    # Act
    own = read_local_worktree(state_dir)
    # Assert
    assert own is None


def test_an_agent_without_a_record_has_no_worktree_over_the_shell(
    runtime, shell
) -> None:
    # Arrange
    # Act
    own = read_worktree(shell, AGENT, exec_fn=_real_exec)
    # Assert
    assert own is None


def test_the_recorded_worktree_is_read_locally(runtime, repo) -> None:
    # Arrange
    worktree = _started(repo)
    # Act
    own = read_local_worktree(runtime / AGENT)
    # Assert
    assert own.path == str(worktree)


def test_the_recorded_worktree_and_its_main_checkout_are_read_over_the_shell(
    runtime, repo, shell
) -> None:
    # Arrange
    worktree = _started(repo)
    # Act
    own = read_worktree(shell, AGENT, exec_fn=_real_exec)
    # Assert
    assert (own.path, own.repo_root) == (str(worktree), str(repo))


def test_a_deleted_worktree_is_named_locally(runtime, repo) -> None:
    # Arrange
    worktree = _started(repo)
    worktree.rename(worktree.parent / "elsewhere")
    # Act
    own = read_local_worktree(runtime / AGENT)
    # Assert
    assert str(worktree) in own.problem and "does not exist" in own.problem


def test_a_deleted_worktree_is_named_over_the_shell(runtime, repo, shell) -> None:
    # Arrange
    worktree = _started(repo)
    worktree.rename(worktree.parent / "elsewhere")
    # Act
    own = read_worktree(shell, AGENT, exec_fn=_real_exec)
    # Assert
    assert str(worktree) in own.problem and "does not exist" in own.problem


def test_a_broken_record_is_a_problem_and_not_an_absent_one(runtime, shell) -> None:
    # Arrange
    (runtime / AGENT).mkdir(parents=True)
    (runtime / AGENT / "worktree-owner.json").write_text("{", encoding="utf-8")
    # Act
    own = read_worktree(shell, AGENT, exec_fn=_real_exec)
    # Assert
    assert "was not read" in own.problem


def test_a_broken_record_is_a_problem_locally_too(runtime) -> None:
    # Arrange
    (runtime / AGENT).mkdir(parents=True)
    (runtime / AGENT / "worktree-owner.json").write_text(
        json.dumps({"agent": AGENT}), encoding="utf-8"
    )
    # Act
    own = read_local_worktree(runtime / AGENT)
    # Assert
    assert "names no worktree" in own.problem


def test_the_target_names_the_folder_its_start_really_uses(
    runtime, repo, shell
) -> None:
    # Arrange
    planned = _plan(shell, repo)
    # Act
    started = _started(repo)
    # Assert
    assert planned.path == str(started)


def test_asking_the_target_creates_nothing(runtime, repo, shell) -> None:
    # Arrange
    # Act
    _plan(shell, repo)
    # Assert
    assert not (repo / ".worktrees").exists() and not runtime.exists()


def test_the_target_names_its_main_checkout(runtime, repo, shell) -> None:
    # Arrange
    # Act
    planned = _plan(shell, repo)
    # Assert
    assert planned.repo_root == str(repo)


def test_a_target_folder_the_start_would_refuse_gives_the_reason(
    runtime, tmp_path, shell
) -> None:
    # Arrange
    plain = tmp_path / "plain"
    plain.mkdir()
    # Act
    planned = _plan(shell, plain)
    # Assert
    assert "not a git repository" in planned.problem


def test_a_target_worktree_on_a_protected_branch_gives_the_reason(
    runtime, repo, shell
) -> None:
    # Arrange -- the spec names the worktree, which left its topic branch.
    worktree = _started(repo)
    _git(worktree, "checkout", "-q", "-b", "release/1.0")
    # Act
    planned = _plan(shell, worktree)
    # Assert
    assert "not an allowed topic branch" in planned.problem


def test_a_target_worktree_on_its_next_topic_branch_is_accepted(
    runtime, repo, shell
) -> None:
    # Arrange
    worktree = _started(repo)
    _git(worktree, "checkout", "-q", "-b", "feature/next")
    # Act
    planned = _plan(shell, worktree)
    # Assert
    assert planned.path == str(worktree)


def test_a_target_whose_sac_does_not_answer_is_a_problem(tmp_path, repo) -> None:
    # Arrange
    sac = tmp_path / "sac"
    sac.write_text("#!/bin/false\n", encoding="utf-8")
    sac.chmod(0o755)
    shell = Shell(
        host="here", is_local=True, preamble=f"PATH={quote(str(tmp_path))}:$PATH"
    )
    # Act
    planned = _plan(shell, repo)
    # Assert
    assert "did not say" in planned.problem
