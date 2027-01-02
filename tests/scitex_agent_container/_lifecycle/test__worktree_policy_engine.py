"""Default-path tests for the in-process worktree policy engine.

No external policy executable is involved anywhere here: every test calls
the lifecycle with no ``cli_path`` (or the engine directly) against real
temporary Git repositories. A regression that reintroduces the
``~/.dotfiles`` CLI dependency fails these tests on any host without it.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Iterator

import pytest

from scitex_agent_container._lifecycle import _worktree_policy_engine as engine
from scitex_agent_container._lifecycle._worktree_policy import (
    WorktreePolicyError,
    check_task_worktree_policy,
    enforce_task_worktree_policy,
)
from scitex_agent_container._lifecycle._worktree_restore import (
    restore_owned_task_worktree,
)
from scitex_agent_container.config import AgentConfig


@pytest.fixture
def home_dir(tmp_path: Path) -> Iterator[Path]:
    """Redirect ``~`` so state-copy resolution stays hermetic."""
    key = "HOME"
    previous = os.environ.get(key)
    home = tmp_path / "home"
    home.mkdir()
    os.environ[key] = str(home)
    try:
        yield home
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


@pytest.fixture
def runtime_dir(tmp_path: Path) -> Iterator[Path]:
    """Isolated real runtime directory with environment restoration."""
    key = "SCITEX_AGENT_CONTAINER_RUNTIME_DIR"
    previous = os.environ.get(key)
    value = tmp_path / "runtime"
    os.environ[key] = str(value)
    try:
        yield value
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _authority_on(path: Path, branch: str) -> Path:
    path.mkdir()
    _git(path, "init", "-q", "-b", branch)
    (path / "tracked.txt").write_text("base\n", encoding="utf-8")
    _git(path, "add", "tracked.txt")
    _git(
        path,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "base",
    )
    return path


def _authority(path: Path) -> Path:
    return _authority_on(path, "develop")


def _config(workdir: Path, *, name: str = "engine-test") -> AgentConfig:
    return AgentConfig(name=name, kind="Agent", workdir=str(workdir))


def _captured_error(call) -> str:
    try:
        call()
    except WorktreePolicyError as exc:
        return str(exc)
    return ""


def _provisioned(config: AgentConfig):
    proof = enforce_task_worktree_policy(config)
    if proof is None:
        raise WorktreePolicyError("provisioning produced no proof")
    return proof


def test_bundled_projections_match_bundled_manifest() -> None:
    # Arrange
    manifest = engine.bundled_manifest_path()
    policy, sha = engine.load_policy(manifest)

    # Act
    record = engine.check_projections(
        output_dir=manifest.parent / "generated",
        policy=policy,
        source_hash=sha,
    )

    # Assert
    assert (record["decision"], record["policy_sha256"]) == ("current", sha)


def test_state_copy_preferred_when_present(home_dir: Path) -> None:
    # Arrange
    state = home_dir / ".scitex/agent-container/worktree-policy"
    state.mkdir(parents=True)
    manifest = engine.bundled_manifest_path()
    (state / "worktree-policy.json").write_bytes(manifest.read_bytes())

    # Act
    selected = engine.manifest_path()

    # Assert
    assert selected == state / "worktree-policy.json"


def test_bundled_fallback_without_state_copy(home_dir: Path) -> None:
    # Arrange
    expected = engine.bundled_manifest_path()

    # Act
    selected = engine.manifest_path()

    # Assert
    assert selected == expected


def test_projection_hash_covers_all_harness_files(home_dir: Path) -> None:
    # Arrange
    record = engine.check_projections()

    # Act
    digest = engine.projection_hash()

    # Assert
    assert digest == record["projection_sha256"]


def test_default_enforce_provisions_owned_worktree(tmp_path, runtime_dir) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")

    # Act
    proof = enforce_task_worktree_policy(_config(repo))

    # Assert
    assert proof is not None and proof.worktree_action == "create"


def test_default_enforce_resolves_deterministic_branch(tmp_path, runtime_dir) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")

    # Act
    proof = enforce_task_worktree_policy(_config(repo))

    # Assert
    assert proof is not None and proof.branch == "feature/sac-engine-test-bbf48bdd"


def test_default_enforce_points_workdir_into_worktrees(tmp_path, runtime_dir) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    config = _config(repo)

    # Act
    enforce_task_worktree_policy(config)

    # Assert
    assert Path(config.workdir).parent == repo / ".worktrees"


def test_default_enforce_proof_carries_manifest_identity(tmp_path, runtime_dir) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    record = engine.check_projections()

    # Act
    proof = enforce_task_worktree_policy(_config(repo))

    # Assert
    assert proof is not None and (
        proof.policy_sha256,
        proof.projection_sha256,
    ) == (
        record["policy_sha256"],
        record["projection_sha256"],
    )


def test_default_enforce_refuses_dirty_authority(tmp_path, runtime_dir) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    (repo / "tracked.txt").write_text("dirty\n", encoding="utf-8")

    # Act
    message = _captured_error(lambda: enforce_task_worktree_policy(_config(repo)))

    # Assert
    assert "dirty" in message


def test_engine_denies_edit_intent_on_authority(tmp_path: Path) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")

    # Act
    message = _captured_error(lambda: engine.assert_context(repo, "edit"))

    # Assert
    assert "read-only" in message


def test_engine_allows_read_intent_on_authority(tmp_path: Path) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")

    # Act
    record = engine.assert_context(repo, "read")

    # Assert
    assert record["decision"] == "allow"


def test_engine_authorizes_planned_worktree_add(tmp_path: Path) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    command = "git worktree add -b feature/thing .worktrees/sac-thing feature/thing"

    # Act
    record = engine.check_shell(command, repo)

    # Assert
    assert record["decision"] == "allow"


def test_engine_denies_commit_on_authority(tmp_path: Path) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")

    # Act
    message = _captured_error(lambda: engine.check_shell("git commit -m x", repo))

    # Assert
    assert "read-only" in message


def test_default_restore_dry_run_approves_exact_checkout(tmp_path, runtime_dir) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    config = _config(repo)
    proof = _provisioned(config)
    tip = _git(repo, "rev-parse", proof.branch)
    _git(repo, "worktree", "remove", "--force", proof.resolved_workdir)

    # Act
    receipt = restore_owned_task_worktree(config, expected_tip=tip)["receipt"]

    # Assert
    assert receipt["operation"] == "restore-owned-worktree"


def test_default_restore_apply_recreates_checkout(tmp_path, runtime_dir) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    config = _config(repo)
    proof = _provisioned(config)
    tip = _git(repo, "rev-parse", proof.branch)
    _git(repo, "worktree", "remove", "--force", proof.resolved_workdir)
    first = restore_owned_task_worktree(config, expected_tip=tip)

    # Act
    applied = restore_owned_task_worktree(
        config, expected_tip=tip, apply=True, receipt_sha256=first["receipt_sha256"]
    )

    # Assert
    assert applied["verified"] is True


def test_restore_approves_a_checkout_last_seen_on_another_branch(
    tmp_path, runtime_dir
) -> None:
    # Arrange: the last start recorded the agent's own topic branch
    repo = _authority(tmp_path / "repo")
    config = _config(repo)
    proof = _provisioned(config)
    _git(Path(proof.resolved_workdir), "switch", "-q", "-c", "fix/next-topic")
    _provisioned(_config(repo))
    tip = _git(repo, "rev-parse", proof.branch)
    _git(repo, "worktree", "remove", "--force", proof.resolved_workdir)

    # Act
    receipt = restore_owned_task_worktree(config, expected_tip=tip)["receipt"]

    # Assert
    assert (receipt["restore_branch"], "fix/next-topic" in receipt["reason"]) == (
        proof.branch,
        True,
    )


def test_default_enforce_resolves_policy_id(tmp_path, runtime_dir) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")

    # Act
    proof = enforce_task_worktree_policy(_config(repo))

    # Assert
    assert proof is not None and proof.policy_id == "scitex.worktree.v1"


def test_default_config_leaves_authority_branch_unset() -> None:
    # Arrange
    config = _config(Path("/tmp/does-not-matter"))

    # Act
    branch = config.worktree.authority_branch

    # Assert
    assert branch == ""


def test_main_checkout_refused_without_override(tmp_path, runtime_dir) -> None:
    # Arrange — a project whose main checkout sits on main, not develop
    repo = _authority_on(tmp_path / "repo", "main")

    # Act
    message = _captured_error(lambda: enforce_task_worktree_policy(_config(repo)))

    # Assert — the fleet default is unchanged: develop stays required
    assert "'develop'" in message


def test_override_authority_branch_honored_on_main_checkout(
    tmp_path, runtime_dir
) -> None:
    # Arrange
    from scitex_agent_container.config._worktree import WorktreeSpec

    repo = _authority_on(tmp_path / "repo", "main")
    config = _config(repo)
    config.worktree = WorktreeSpec(authority_branch="main")

    # Act
    proof = enforce_task_worktree_policy(config)

    # Assert
    assert proof is not None and proof.worktree_action == "create"


def test_unknown_override_branch_fails_loud(tmp_path, runtime_dir) -> None:
    # Arrange
    from scitex_agent_container.config._worktree import WorktreeSpec

    repo = _authority(tmp_path / "repo")
    config = _config(repo)
    config.worktree = WorktreeSpec(authority_branch="no-such-branch")

    # Act
    message = _captured_error(lambda: enforce_task_worktree_policy(config))

    # Assert — fail loud naming the branch, never silent adoption
    assert "no-such-branch" in message


def test_unknown_override_names_branch_before_existence(tmp_path, runtime_dir) -> None:
    # Arrange
    from scitex_agent_container.config._worktree import WorktreeSpec

    repo = _authority(tmp_path / "repo")
    config = _config(repo)
    config.worktree = WorktreeSpec(authority_branch="no-such-branch")

    # Act
    message = _captured_error(lambda: enforce_task_worktree_policy(config))

    # Assert
    assert "does not exist" in message


def test_parse_spec_worktree_reads_authority_branch() -> None:
    # Arrange
    from scitex_agent_container.config._worktree import parse_spec_worktree

    # Act
    empty = parse_spec_worktree({})
    main = parse_spec_worktree({"worktree": {"authority_branch": "main"}})
    # Assert
    assert (empty.authority_branch, main.authority_branch) == ("", "main")


def test_parse_spec_worktree_rejects_bad_shapes() -> None:
    # Arrange
    from scitex_agent_container.config._worktree import parse_spec_worktree

    # Act
    errors = []
    for bad in ({"authority_branch": 42}, {"bogus_field": "x"}):
        try:
            parse_spec_worktree({"worktree": bad})
        except ValueError:
            errors.append(True)
    try:
        parse_spec_worktree({"worktree": "main"})
    except ValueError:
        errors.append(True)
    # Assert
    assert errors == [True, True, True]


def test_early_check_leaves_the_authored_workdir(
    tmp_path: Path, home_dir: Path, runtime_dir: Path
) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    config = _config(repo)
    # Act
    check_task_worktree_policy(config)
    # Assert
    assert config.workdir == str(repo)


def test_first_start_provisions_after_the_early_check(
    tmp_path: Path, home_dir: Path, runtime_dir: Path
) -> None:
    # Arrange — same order as agent_start: check, then provision.
    config = _config(_authority(tmp_path / "repo"))
    check_task_worktree_policy(config)
    # Act
    proof = _provisioned(config)
    # Assert
    assert Path(proof.resolved_workdir).is_dir()


def test_early_check_still_refuses_a_dirty_checkout(
    tmp_path: Path, home_dir: Path, runtime_dir: Path
) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    (repo / "tracked.txt").write_text("changed\n", encoding="utf-8")
    # Act
    message = _captured_error(lambda: check_task_worktree_policy(_config(repo)))
    # Assert
    assert "is dirty" in message
