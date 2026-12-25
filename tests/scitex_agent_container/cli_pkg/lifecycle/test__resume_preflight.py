"""Tests for the operator-facing ``--resume`` preflight (#192, Part B #3).

When the operator explicitly asks ``--resume <uuid>`` and the id is gone,
the preflight must FAIL LOUD + INFORMATIVE (list resumable conversations)
rather than silently fresh-start. These tests prove the raise + its
candidate-listing body, and that a valid id passes silently.

No-mocks: real on-disk projects store under a tmp runtime dir + a real
``AgentConfig``. Conforms to STX-TQ002 (AAA markers), STX-TQ003
(descriptive names), STX-TQ007 (one assertion per test).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scitex_agent_container._lifecycle._worktree_policy import (
    enforce_task_worktree_policy,
)

# Imported here so its state root is fixed before a test sets the runtime folder.
from scitex_agent_container._runners import _session_state  # noqa: F401
from scitex_agent_container._runners._session_candidates import (
    encode_claude_project,
)
from scitex_agent_container.cli_pkg.lifecycle._resume_preflight import (
    ResumePreflightError,
    preflight_resume_id,
)
from scitex_agent_container.config import AgentConfig


@pytest.fixture
def runtime_root(tmp_path: Path, env_save_restore):
    """Isolate the runtime root so the container-home lookup is tmp-scoped."""
    root = tmp_path / "runtime"
    root.mkdir()
    env_save_restore.set("SCITEX_AGENT_CONTAINER_RUNTIME_DIR", str(root))
    return root


class _FakeApptainer:
    def __init__(self, container_workdir: str) -> None:
        self.container_workdir = container_workdir


class _FakeHostsSpec:
    def __init__(self, host=None) -> None:
        self.host = host


class _FakeConfig:
    """Minimal AgentConfig stand-in carrying only what the preflight reads.

    Not a mock — a real production-shaped value object. Since the SSoT refactor
    (2026-06-23, `access` removed) the preflight keys the conversation store on
    ``spec.workdir`` alone — that IS the ``--pwd`` the inner ``claude`` runs at,
    with no posture/alias rewrite. ``container_workdir`` and ``access`` are kept
    as constructor params only so the existing call-sites read clearly; they no
    longer influence resolution.
    """

    def __init__(
        self,
        name: str,
        container_workdir: str,
        *,
        access: str | None = None,
        workdir: str | None = None,
    ) -> None:
        del access  # removed knob — accepted for call-site clarity, unused
        self.name = name
        self.apptainer = _FakeApptainer(container_workdir)
        self.hosts_spec = _FakeHostsSpec()
        # ``spec.workdir`` is the sole cwd the resume lookup keys on.
        self.workdir = workdir if workdir is not None else container_workdir
        self.expanded_workdir = self.workdir


def _seed_conversation(
    runtime_root: Path,
    name: str,
    container_workdir: str,
    session_id: str,
) -> Path:
    """Write a real transcript under runtime/<name>/home/.claude/projects/."""
    home = runtime_root / name / "home"
    proj = home / ".claude" / "projects" / encode_claude_project(container_workdir)
    proj.mkdir(parents=True, exist_ok=True)
    p = proj / f"{session_id}.jsonl"
    p.write_text(
        json.dumps({"type": "user", "message": {"content": "prior work"}}) + "\n",
        encoding="utf-8",
    )
    return p


class TestPreflightResumeId:
    def test_valid_resume_id_passes_silently(self, runtime_root: Path) -> None:
        # Arrange — a transcript whose id the operator asks to resume.
        cfg = _FakeConfig("clew", "/home/agent/work")
        _seed_conversation(runtime_root, "clew", "/home/agent/work", "uuid-live")
        # Act — returns None (no raise) for a valid id.
        result = preflight_resume_id(cfg, "uuid-live")
        # Assert
        assert result is None

    def test_unknown_resume_id_raises_preflight_error(self, runtime_root: Path) -> None:
        # Arrange — store holds a DIFFERENT id than requested.
        cfg = _FakeConfig("clew", "/home/agent/work")
        _seed_conversation(runtime_root, "clew", "/home/agent/work", "uuid-live")
        # Act
        ctx = pytest.raises(ResumePreflightError)
        # Assert
        with ctx:
            preflight_resume_id(cfg, "uuid-gone")

    def test_error_lists_the_resumable_candidate(self, runtime_root: Path) -> None:
        # Arrange
        cfg = _FakeConfig("clew", "/home/agent/work")
        _seed_conversation(runtime_root, "clew", "/home/agent/work", "uuid-live")
        # Act
        ctx = pytest.raises(ResumePreflightError, match="uuid-live")
        # Assert — the informative body names the resumable conversation.
        with ctx:
            preflight_resume_id(cfg, "uuid-gone")

    def test_error_names_explicit_fresh_start_next_step(
        self, runtime_root: Path
    ) -> None:
        # Arrange
        cfg = _FakeConfig("clew", "/home/agent/work")
        _seed_conversation(runtime_root, "clew", "/home/agent/work", "uuid-live")
        # Act
        ctx = pytest.raises(ResumePreflightError, match="new-session")
        # Assert — points at the EXPLICIT last-resort fresh start.
        with ctx:
            preflight_resume_id(cfg, "uuid-gone")

    def test_no_candidates_at_all_still_raises_loud(self, runtime_root: Path) -> None:
        # Arrange — container home exists but holds no transcripts.
        cfg = _FakeConfig("clew", "/home/agent/work")
        (runtime_root / "clew" / "home").mkdir(parents=True)
        # Act
        ctx = pytest.raises(ResumePreflightError, match="no resumable conversations")
        # Assert
        with ctx:
            preflight_resume_id(cfg, "uuid-gone")

    def test_remote_agent_warns_and_returns_without_raising(
        self, runtime_root: Path, capsys
    ) -> None:
        # Arrange — a remote agent's store is not on this host.
        cfg = _FakeConfig("clew", "/home/agent/work")
        # Act — is_remote short-circuits to a loud warning, no raise.
        result = preflight_resume_id(cfg, "uuid-gone", is_remote=True)
        # Assert
        assert result is None

    def test_unmaterialised_home_warns_and_returns_without_raising(
        self, runtime_root: Path
    ) -> None:
        # Arrange — no runtime/<name>/home dir yet (first-ever start).
        cfg = _FakeConfig("clew", "/home/agent/work")
        # Act — degrades to a loud warning rather than a hard block.
        result = preflight_resume_id(cfg, "uuid-gone")
        # Assert
        assert result is None

    def test_error_lists_trailing_message_not_opening_prompt(
        self, runtime_root: Path
    ) -> None:
        # Arrange — a transcript whose LAST message differs from the
        # opening one; the informative listing should show the tail
        # (sac-session-candidates-tail-preview), not "prior work".
        cfg = _FakeConfig("clew", "/home/agent/work")
        p = _seed_conversation(runtime_root, "clew", "/home/agent/work", "uuid-live")
        with p.open("a", encoding="utf-8") as fh:
            fh.write(
                json.dumps({"type": "assistant", "message": {"content": "final reply"}})
                + "\n"
            )
        # Act
        ctx = pytest.raises(ResumePreflightError, match="final reply")
        # Assert
        with ctx:
            preflight_resume_id(cfg, "uuid-gone")

    def test_tail_lines_zero_falls_back_to_first_message(
        self, runtime_root: Path
    ) -> None:
        # Arrange — with tail_lines=0 no trailing preview is captured, so
        # the listing falls back to the first-message snippet.
        cfg = _FakeConfig("clew", "/home/agent/work")
        _seed_conversation(runtime_root, "clew", "/home/agent/work", "uuid-live")
        # Act
        ctx = pytest.raises(ResumePreflightError, match="prior work")
        # Assert
        with ctx:
            preflight_resume_id(cfg, "uuid-gone", tail_lines=0)

    def test_full_access_keys_store_on_canonical_workdir_not_alias(
        self, runtime_root: Path, tmp_path: Path
    ) -> None:
        # Arrange — a full-access agent: the inner claude runs at the
        # CANONICAL workdir (--pwd), so its transcripts live under the
        # canonical-path encoding, NOT the /work alias. Seed there and prove
        # the preflight resolves the valid id (would falsely fail if it still
        # keyed on container_workdir == /work).
        # The folder is a temporary one: a real checkout would get a worktree.
        workdir = str(tmp_path / "figrecipe")
        cfg = _FakeConfig(
            "fa",
            "/work",
            access="full",
            workdir=workdir,
        )
        _seed_conversation(runtime_root, "fa", workdir, "uuid-canon")
        # Act
        result = preflight_resume_id(cfg, "uuid-canon")
        # Assert
        assert result is None

    def test_a_conversation_in_the_own_worktree_is_found(
        self, runtime_root: Path, tmp_path: Path
    ) -> None:
        # Arrange: a git checkout as workdir, so the agent runs in its worktree.
        repo = tmp_path / "repo"
        repo.mkdir()
        identity = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
        for args in (
            ["init", "-q", "-b", "develop"],
            [*identity, "-c", "commit.gpgsign=false", "commit", "-q"]
            + ["--allow-empty", "-m", "base"],
        ):
            subprocess.run(["git", "-C", str(repo), *args], check=True)
        started = AgentConfig(name="wt", workdir=str(repo))
        enforce_task_worktree_policy(started)
        _seed_conversation(runtime_root, "wt", started.workdir, "uuid-worktree")
        # Act
        result = preflight_resume_id(
            AgentConfig(name="wt", workdir=str(repo)), "uuid-worktree"
        )
        # Assert
        assert result is None

    def test_a_conversation_in_the_overlay_of_the_agent_is_found(
        self, runtime_root: Path, tmp_path: Path
    ) -> None:
        # Arrange: the overlay backs the container home; runtime/<name>/home
        # exists too and holds no conversation.
        config = AgentConfig(name="ov", workdir="/home/agent/work")
        config.apptainer.overlay = str(tmp_path / "overlay")
        (runtime_root / "ov" / "home").mkdir(parents=True)
        folder = (
            tmp_path
            / "overlay/upper/home/agent/.claude/projects"
            / encode_claude_project("/home/agent/work")
        )
        folder.mkdir(parents=True)
        (folder / "uuid-overlay.jsonl").write_text("{}\n", encoding="utf-8")
        # Act
        result = preflight_resume_id(config, "uuid-overlay")
        # Assert
        assert result is None
