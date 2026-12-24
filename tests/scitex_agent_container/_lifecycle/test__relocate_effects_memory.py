"""The whole transport, between two folder trees that play two hosts.

``ssh`` is a real executable that runs the script it is given, after replacing the
root of the source tree with the root of the target tree. So one spec resolves to
different paths on the two sides, as it can on two real hosts, and nothing is
mocked: the copies, the listings and the target's own sac all really run.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from scitex_agent_container._lifecycle._relocate_effects import RelocateAdapters
from scitex_agent_container._lifecycle._relocate_shell import Shell, quote
from scitex_agent_container._lifecycle._worktree_policy import (
    enforce_task_worktree_policy,
)
from scitex_agent_container._runners._session_candidates import encode_claude_project
from scitex_agent_container.config import AgentConfig

AGENT = "relocate-worktree-agent-no-such-session"
SESSION = "11111111-2222-4333-8444-555555555555"


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    identity = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
    for args in (
        ["init", "-q", "-b", "develop"],
        [*identity, "-c", "commit.gpgsign=false", "commit", "-q"]
        + ["--allow-empty", "-m", "base"],
    ):
        subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)
    return path


class _TwoHosts:
    def __init__(self, tmp_path: Path) -> None:
        self.src, self.tgt = tmp_path / "src", tmp_path / "tgt"
        self.src_repo = _repo(self.src / "repo")
        self.tgt_repo = _repo(self.tgt / "repo")
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        self._tool(bin_dir / "sac", f"#!{sys.executable}\n")
        # The last argument is the remote script, exactly as ssh gets it.
        self._tool(
            bin_dir / "ssh",
            '#!/bin/bash\nscript="${@: -1}"\n'
            f"export SCITEX_AGENT_CONTAINER_RUNTIME_DIR={quote(str(self.tgt / 'rt'))}\n"
            f"src={quote(str(self.src))} tgt={quote(str(self.tgt))}\n"
            'exec sh -c "${script//$src/$tgt}"\n',
        )
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "SCITEX_AGENT_CONTAINER_RUNTIME_DIR": str(self.src / "rt"),
        }
        self.adapters = RelocateAdapters(
            agent=AGENT,
            spec={
                "kind": "Agent",
                "spec": {
                    "workdir": str(self.src_repo),
                    "apptainer": {"binds": [f"{self.src}/home:/home/agent"]},
                },
            },
            from_host="here",
            to_host="there",
            source=Shell(host="here", is_local=True),
            target=Shell(host="there"),
            stamp="20261223T000000Z",
            exec_fn=self._exec,
        )

    @staticmethod
    def _tool(path: Path, text: str) -> None:
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def _exec(self, argv, timeout_s=None):
        done = subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout_s, env=self.env
        )
        return {
            "exit_code": done.returncode,
            "stdout": done.stdout,
            "stderr": done.stderr,
            "timed_out": False,
        }

    def store(self, root: Path, cwd: Path | str) -> Path:
        projects = root / "home" / ".claude" / "projects"
        return projects / encode_claude_project(str(cwd))

    def seed(self, cwd: Path) -> None:
        folder = self.store(self.src, cwd)
        folder.mkdir(parents=True)
        (folder / f"{SESSION}.jsonl").write_text('{"i":1}\n', encoding="utf-8")


def _start(repo: Path, runtime: Path, env) -> Path:
    env.set("SCITEX_AGENT_CONTAINER_RUNTIME_DIR", str(runtime))
    config = AgentConfig(name=AGENT, workdir=str(repo))
    enforce_task_worktree_policy(config)
    return Path(config.workdir)


@pytest.fixture
def hosts(tmp_path: Path, env_save_restore) -> _TwoHosts:
    """An agent that ran in its worktree and has a memory at the main checkout."""
    both = _TwoHosts(tmp_path)
    both.seed(_start(both.src_repo, both.src / "rt", env_save_restore))
    memory = both.store(both.src, both.src_repo) / "memory"
    memory.mkdir(parents=True)
    (memory / "MEMORY.md").write_text("a rule\n", encoding="utf-8")
    return both


def test_the_conversation_lands_where_the_target_start_opens(
    hosts, env_save_restore
) -> None:
    # Arrange
    hosts.adapters.transport()
    # Act
    cwd = _start(hosts.tgt_repo, hosts.tgt / "rt", env_save_restore)
    # Assert
    assert (hosts.store(hosts.tgt, cwd) / f"{SESSION}.jsonl").is_file()


def test_the_transport_of_a_worktree_agent_succeeds(hosts) -> None:
    # Arrange
    # Act
    result = hosts.adapters.transport()
    # Assert
    assert result.ok is True, result.detail


def test_the_memory_lands_beside_the_main_checkout_of_the_target(hosts) -> None:
    # Arrange
    # Act
    hosts.adapters.transport()
    # Assert
    memory = hosts.store(hosts.tgt, hosts.tgt_repo) / "memory" / "MEMORY.md"
    assert memory.read_text(encoding="utf-8") == "a rule\n"


def test_the_subagents_of_the_conversation_arrive(hosts, env_save_restore) -> None:
    # Arrange
    transcript = next((hosts.src / "home/.claude/projects").glob(f"*/{SESSION}.jsonl"))
    folder = transcript.with_suffix("") / "subagents"
    folder.mkdir(parents=True)
    (folder / "agent-a1.jsonl").write_text('{"i":2}\n', encoding="utf-8")
    hosts.adapters.transport()
    # Act
    cwd = _start(hosts.tgt_repo, hosts.tgt / "rt", env_save_restore)
    # Assert
    arrived = hosts.store(hosts.tgt, cwd) / SESSION / "subagents/agent-a1.jsonl"
    assert arrived.read_text(encoding="utf-8") == '{"i":2}\n'


def test_an_older_memory_on_the_target_is_moved_aside(hosts) -> None:
    # Arrange
    folder = hosts.store(hosts.tgt, hosts.tgt_repo)
    (folder / "memory").mkdir(parents=True)
    (folder / "memory" / "OLD.md").write_text("old\n", encoding="utf-8")
    # Act
    hosts.adapters.transport()
    # Assert
    assert (folder / ".old/20261223T000000Z/memory/OLD.md").is_file()


def test_a_second_transport_run_succeeds_as_well(hosts) -> None:
    # Arrange
    hosts.adapters.transport()
    hosts.adapters.stamp = "20261223T000001Z"
    # Act
    result = hosts.adapters.transport()
    # Assert
    assert result.ok is True, result.detail


def test_a_target_that_would_refuse_the_folder_receives_nothing(hosts) -> None:
    # Arrange
    (hosts.tgt_repo / "unsaved.txt").write_text("x", encoding="utf-8")
    # Act
    result = hosts.adapters.transport()
    # Assert
    assert "is dirty" in result.detail and not (hosts.tgt / "home").exists()


def test_an_agent_without_a_record_still_travels_by_its_workdir(tmp_path) -> None:
    # Arrange
    both = _TwoHosts(tmp_path)
    both.seed(both.src_repo)
    # Act
    both.adapters.transport()
    # Assert
    landed = both.store(both.tgt, both.tgt_repo) / f"{SESSION}.jsonl"
    assert landed.is_file()
