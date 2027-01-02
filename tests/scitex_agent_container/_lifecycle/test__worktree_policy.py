"""Contract tests for the external, harness-neutral worktree policy gate."""

from __future__ import annotations

import json
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest

from scitex_agent_container._lifecycle._worktree_policy import (
    WorktreePolicyError,
    enforce_task_worktree_policy,
    refresh_task_worktree_owner,
)
from scitex_agent_container.config import AgentConfig

FIXTURE = (
    Path(__file__).parent
    / "_fixtures"
    / "worktree-policy"
    / "src"
    / ".bin"
    / "scitex-worktree-policy"
)


@pytest.fixture
def real_policy_cli() -> Path:
    """A real executable subprocess fixture, never a mocked ``subprocess``."""
    FIXTURE.chmod(FIXTURE.stat().st_mode | 0o111)
    return FIXTURE


@pytest.fixture
def runtime_dir(tmp_path: Path) -> Iterator[Path]:
    """Use an isolated real runtime directory and restore the environment."""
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


@contextmanager
def _environment(key: str, value: str) -> Iterator[None]:
    previous = os.environ.get(key)
    os.environ[key] = value
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


@contextmanager
def _replace_attribute(target: object, name: str, value: object) -> Iterator[None]:
    original = getattr(target, name)
    setattr(target, name, value)
    try:
        yield
    finally:
        setattr(target, name, original)


def _captured_policy_error(call) -> str:
    try:
        call()
    except WorktreePolicyError as exc:
        return str(exc)
    return ""


def _config(workdir: Path, *, kind: str = "Agent") -> AgentConfig:
    return AgentConfig(name="policy-test", kind=kind, workdir=str(workdir))


def _authority(path: Path) -> Path:
    path.mkdir()
    subprocess.run(["git", "-C", str(path), "init", "-q", "-b", "develop"], check=True)
    (path / "tracked.txt").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "tracked.txt"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(path),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "base",
        ],
        check=True,
    )
    return path


@pytest.fixture
def explicit_linked_context(tmp_path, runtime_dir, real_policy_cli):
    repo = _authority(tmp_path / "explicit-repo")
    linked = repo / ".worktrees/spec-linked"
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "worktree",
            "add",
            "-q",
            "-b",
            "feature/spec-linked",
            str(linked),
        ],
        check=True,
    )
    config = _config(linked)
    enforce_task_worktree_policy(config, cli_path=real_policy_cli)
    return repo, linked, config


def test_explicit_linked_plan_records_the_verified_primary_root(
    explicit_linked_context,
):
    # Arrange
    repo, _, config = explicit_linked_context
    # Act
    root = config._worktree_plan.primary_repo_root
    # Assert
    assert root == str(repo)


def test_explicit_linked_plan_retains_its_existing_neutral_root(
    explicit_linked_context,
):
    # Arrange
    _, linked, config = explicit_linked_context
    # Act
    root = config._worktree_plan.repo_root
    # Assert
    assert root == str(linked)


def test_explicit_linked_owner_keeps_its_original_root_semantics(
    explicit_linked_context,
):
    # Arrange
    _, linked, config = explicit_linked_context
    # Act
    owner = json.loads(Path(config._worktree_plan.owner_file).read_text())
    # Assert
    assert owner["repo_root"] == str(linked)


def test_explicit_linked_reuse_keeps_retained_owner_bytes(
    explicit_linked_context, real_policy_cli
):
    # Arrange
    _, _, config = explicit_linked_context
    owner = Path(config._worktree_plan.owner_file)
    before = owner.read_bytes()
    # Act
    enforce_task_worktree_policy(config, cli_path=real_policy_cli)
    # Assert
    assert owner.read_bytes() == before


@pytest.fixture
def primary_owned_explicit_context(tmp_path, runtime_dir, real_policy_cli):
    repo = _authority(tmp_path / "primary-owned-repo")
    original = _config(repo)
    enforce_task_worktree_policy(original, cli_path=real_policy_cli)
    linked = Path(original._worktree_plan.resolved_workdir)
    owner = Path(original._worktree_plan.owner_file)
    (linked / "tracked.txt").write_text("retained dirty work\n", encoding="utf-8")
    (linked / "untracked.txt").write_text("retained new work\n", encoding="utf-8")
    return repo, linked, owner, owner.read_bytes()


def test_primary_owned_explicit_dirty_reuse_preserves_owner_bytes(
    primary_owned_explicit_context, real_policy_cli
):
    # Arrange
    _, linked, owner, before = primary_owned_explicit_context
    config = _config(linked)
    # Act
    enforce_task_worktree_policy(config, cli_path=real_policy_cli)
    # Assert
    assert owner.read_bytes() == before


def test_primary_owned_explicit_dirty_reuse_preserves_checkout_bytes(
    primary_owned_explicit_context, real_policy_cli
):
    # Arrange
    _, linked, _, _ = primary_owned_explicit_context
    paths = [linked / "tracked.txt", linked / "untracked.txt"]
    before = [path.read_bytes() for path in paths]
    # Act
    enforce_task_worktree_policy(_config(linked), cli_path=real_policy_cli)
    # Assert
    assert [path.read_bytes() for path in paths] == before


def test_primary_owned_explicit_reuse_keeps_neutral_checkout_root(
    primary_owned_explicit_context, real_policy_cli
):
    # Arrange
    _, linked, _, _ = primary_owned_explicit_context
    config = _config(linked)
    # Act
    enforce_task_worktree_policy(config, cli_path=real_policy_cli)
    # Assert
    assert config._worktree_plan.repo_root == str(linked)


def test_primary_owned_explicit_refresh_preserves_owner_root(
    primary_owned_explicit_context, real_policy_cli
):
    # Arrange
    repo, linked, owner, _ = primary_owned_explicit_context
    config = _config(linked)
    enforce_task_worktree_policy(config, cli_path=real_policy_cli)
    config.env["SAC_INSTANCE_UUID"] = "explicit-retained-owner-incarnation"
    # Act
    refresh_task_worktree_owner(config)
    # Assert
    assert json.loads(owner.read_text())["repo_root"] == str(repo)


def _switch(linked: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(linked), "switch", "-q", *args], check=True)


def test_explicit_worktree_starts_again_on_its_next_topic_branch(
    explicit_linked_context,
):
    # Arrange: the agent went on to another branch in its own worktree
    _, linked, config = explicit_linked_context
    _switch(linked, "-c", "feature/next-topic")
    # Act
    enforce_task_worktree_policy(_config(linked))
    # Assert
    owner = json.loads(Path(config._worktree_plan.owner_file).read_text())
    assert owner["branch"] == "feature/next-topic"


def test_explicit_worktree_still_refuses_a_protected_branch(explicit_linked_context):
    # Arrange: the primary checkout leaves develop free for the worktree
    repo, linked, _ = explicit_linked_context
    _switch(repo, "-c", "feature/elsewhere")
    _switch(linked, "develop")
    # Act
    error = _captured_policy_error(
        lambda: enforce_task_worktree_policy(_config(linked))
    )
    # Assert
    assert error


@pytest.mark.parametrize("key", ["agent", "repo_root", "worktree"])
def test_primary_owned_explicit_reuse_refuses_foreign_owner_fields(
    primary_owned_explicit_context, real_policy_cli, key
):
    # Arrange
    _, linked, owner, _ = primary_owned_explicit_context
    record = json.loads(owner.read_text())
    record[key] = "foreign-" + record[key]
    owner.write_text(json.dumps(record), encoding="utf-8")
    # Act
    error = _captured_policy_error(
        lambda: enforce_task_worktree_policy(_config(linked), cli_path=real_policy_cli)
    )
    # Assert
    assert "worktree ownership conflict" in error


def test_primary_owned_explicit_refusal_preserves_foreign_owner_bytes(
    primary_owned_explicit_context, real_policy_cli
):
    # Arrange
    _, linked, owner, _ = primary_owned_explicit_context
    record = json.loads(owner.read_text())
    record["repo_root"] = str(linked.parent / "foreign-root")
    owner.write_text(json.dumps(record), encoding="utf-8")
    before = owner.read_bytes()
    # Act
    _captured_policy_error(
        lambda: enforce_task_worktree_policy(_config(linked), cli_path=real_policy_cli)
    )
    # Assert
    assert owner.read_bytes() == before


@pytest.fixture(params=["repo_root", "git_common_dir"])
def conflicting_linked_metadata(
    explicit_linked_context, tmp_path, real_policy_cli, request
):
    _, _, config = explicit_linked_context
    other = _authority(tmp_path / "different-real-repo")
    replacements = {"repo_root": str(other), "git_common_dir": str(other / ".git")}
    wrapper = tmp_path / "conflicting-neutral-metadata"
    wrapper.write_text(
        "#!/usr/bin/env python3\n"
        "import json, subprocess, sys\n"
        f"result = subprocess.run([{str(real_policy_cli)!r}, *sys.argv[1:]], capture_output=True, text=True)\n"
        "payload = json.loads(result.stdout)\n"
        "if sys.argv[1] == 'inspect' and payload.get('surface') == 'linked-worktree':\n"
        f"    payload[{request.param!r}] = {replacements[request.param]!r}\n"
        "print(json.dumps(payload))\n"
        "raise SystemExit(result.returncode)\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o700)
    owner = Path(config._worktree_plan.owner_file)
    before = owner.read_bytes()
    error = _captured_policy_error(
        lambda: enforce_task_worktree_policy(config, cli_path=wrapper)
    )
    return error, owner, before


def test_conflicting_neutral_git_metadata_refuses_adoption(conflicting_linked_metadata):
    # Arrange
    error, _, _ = conflicting_linked_metadata
    # Act
    refused = "does not match its Git checkout" in error
    # Assert
    assert refused is True


def test_conflicting_neutral_git_metadata_preserves_the_owner(
    conflicting_linked_metadata,
):
    # Arrange
    _, owner, before = conflicting_linked_metadata
    # Act
    after = owner.read_bytes()
    # Assert
    assert after == before


def test_nonstandard_git_common_directory_gains_no_primary_trust(
    tmp_path, runtime_dir, real_policy_cli
):
    # Arrange
    repo = _authority(tmp_path / "external-git-repo")
    common = tmp_path / "separate-git-metadata"
    subprocess.run(
        ["git", "-C", str(repo), "init", "-q", f"--separate-git-dir={common}"],
        check=True,
    )
    linked = repo / ".worktrees/separate-linked"
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "worktree",
            "add",
            "-q",
            "-b",
            "feature/separate-linked",
            str(linked),
        ],
        check=True,
    )
    config = _config(linked)
    # Act
    enforce_task_worktree_policy(config, cli_path=real_policy_cli)
    # Assert
    assert config._worktree_plan.primary_repo_root == ""


def test_real_cli_allow_attaches_the_resolved_proof(
    real_policy_cli: Path, tmp_path: Path, runtime_dir: Path
) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    cfg = _config(repo)

    # Act
    proof = enforce_task_worktree_policy(cfg, cli_path=real_policy_cli)

    # Assert
    assert proof is not None and (
        proof.policy_sha256,
        proof.projection_sha256,
        proof.surface,
        proof.authored_workdir,
        proof.resolved_workdir.startswith(str(repo / ".worktrees")),
        Path(proof.resolved_workdir).is_dir(),
        cfg.workdir,
        cfg._worktree_policy_proof,  # type: ignore[attr-defined]
    ) == (
        "1" * 64,
        "2" * 64,
        "linked-worktree",
        str(repo),
        True,
        True,
        proof.resolved_workdir,
        proof,
    )


def test_dry_plan_names_worktree_without_creating_it(
    real_policy_cli: Path, tmp_path: Path, runtime_dir: Path
) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    cfg = _config(repo)

    # Act
    proof = enforce_task_worktree_policy(cfg, provision=False, cli_path=real_policy_cli)

    # Assert
    assert proof is not None and (
        proof.surface,
        Path(proof.resolved_workdir).exists(),
        cfg.workdir,
    ) == ("planned-linked-worktree", False, proof.resolved_workdir)


def test_owned_dirty_worktree_is_reused_without_losing_agent_work(
    real_policy_cli: Path, tmp_path: Path, runtime_dir: Path
) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    first = enforce_task_worktree_policy(_config(repo), cli_path=real_policy_cli)
    if first is None:
        raise AssertionError("agent policy unexpectedly returned no proof")
    marker = Path(first.resolved_workdir) / "agent-work.txt"
    marker.write_text("unfinished\n", encoding="utf-8")

    # Act
    second = enforce_task_worktree_policy(_config(repo), cli_path=real_policy_cli)

    # Assert
    assert second is not None and (
        second.resolved_workdir,
        marker.read_text(encoding="utf-8"),
    ) == (first.resolved_workdir, "unfinished\n")


def test_reuse_refreshes_session_identity_in_owner_record(
    real_policy_cli: Path, tmp_path: Path, runtime_dir: Path
) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    first_config = _config(repo)
    first_config.claude.session = "fresh"
    enforce_task_worktree_policy(first_config, cli_path=real_policy_cli)

    resumed = _config(repo)
    resumed.claude.session = "resume"
    resumed.claude.resume_id = "session-123"

    # Act
    enforce_task_worktree_policy(resumed, cli_path=real_policy_cli)
    resumed.env["SAC_INSTANCE_UUID"] = "incarnation-456"
    refresh_task_worktree_owner(resumed)

    owner = json.loads(
        (runtime_dir / "policy-test" / "worktree-owner.json").read_text(
            encoding="utf-8"
        )
    )

    # Assert
    assert (owner["session"], owner["resume_id"], owner["incarnation"]) == (
        "resume",
        "session-123",
        "incarnation-456",
    )


def test_existing_unowned_branch_refuses_without_attaching_it(
    real_policy_cli: Path, tmp_path: Path, runtime_dir: Path
) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    cfg = _config(repo)
    name = "policy-test-bcf1ebd4"
    branch = f"feature/sac-{name}"
    subprocess.run(["git", "-C", str(repo), "branch", branch], check=True)

    # Act
    error = _captured_policy_error(
        lambda: enforce_task_worktree_policy(cfg, cli_path=real_policy_cli)
    )

    # Assert
    assert (
        "branch exists without ownership" in error,
        (repo / ".worktrees" / f"sac-{name}").exists(),
    ) == (True, False)


def test_dirty_authority_refuses_and_names_preserved_changes(
    real_policy_cli: Path, tmp_path: Path, runtime_dir: Path
) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")
    (repo / "tracked.txt").write_text("unfinished\n", encoding="utf-8")

    # Act
    error = _captured_policy_error(
        lambda: enforce_task_worktree_policy(_config(repo), cli_path=real_policy_cli)
    )

    # Assert
    assert (
        "tracked.txt" in error,
        (repo / "tracked.txt").read_text(encoding="utf-8"),
    ) == (True, "unfinished\n")


@pytest.mark.parametrize("mode", ["deny", "stale", "invalid-json", "hash-drift"])
def test_real_cli_non_approval_fails_closed(
    real_policy_cli: Path,
    tmp_path: Path,
    runtime_dir: Path,
    mode: str,
) -> None:
    # Arrange
    repo = _authority(tmp_path / "repo")

    # Act
    with _environment("SCITEX_POLICY_FIXTURE_MODE", mode):
        # Assert
        with pytest.raises(WorktreePolicyError):
            enforce_task_worktree_policy(_config(repo), cli_path=real_policy_cli)


def test_missing_cli_fails_closed(tmp_path: Path) -> None:
    # Arrange
    missing = tmp_path / "does-not-exist"

    # Act
    # Assert
    with pytest.raises(WorktreePolicyError, match="unavailable"):
        enforce_task_worktree_policy(_config(tmp_path), cli_path=missing)


def test_proxy_does_not_require_a_write_capable_task_gate(tmp_path: Path) -> None:
    # Arrange
    config = _config(tmp_path, kind="AgentProxy")

    # Act
    proof = enforce_task_worktree_policy(
        config,
        cli_path=tmp_path / "does-not-exist",
    )

    # Assert
    assert proof is None


def test_fixture_is_an_executable_process_not_a_subprocess_mock(
    real_policy_cli: Path,
) -> None:
    # Arrange
    executable_bit = os.X_OK

    # Act
    executable = os.access(real_policy_cli, executable_bit)

    # Assert
    assert executable


def test_health_restart_rechecks_policy_before_constructing_runtime(
    tmp_path: Path,
) -> None:
    from scitex_agent_container._lifecycle import _runtime_select, _worktree_policy
    from scitex_agent_container._lifecycle._instances import restart_and_record

    # Arrange
    def refuse(_config, **_kwargs) -> None:
        raise WorktreePolicyError("restart refusal")

    # Act
    # Assert
    with _replace_attribute(_worktree_policy, "enforce_task_worktree_policy", refuse):
        with pytest.raises(WorktreePolicyError, match="restart refusal"):
            restart_and_record(_config(tmp_path), _runtime_select._get_runtime)


def test_stale_suffix_worktree_adopts_instead_of_refusing(
    real_policy_cli: Path, tmp_path: Path, runtime_dir: Path
) -> None:
    # RED: an agent whose earlier launch created sac-<slug>-<suffix> (older
    # naming) fails every later start with "owned worktree ... no longer
    # matches its repository/branch", because the plan recomputes the
    # canonical sac-<slug> name + feature/sac-<slug> branch and refuses the
    # existing checkout. The live directory must be adopted, not refused.
    # Arrange
    import subprocess

    from scitex_agent_container._lifecycle._worktree_policy import _slug

    repo = _authority(tmp_path / "repo")
    slug = _slug("policy-test")
    stale = repo / ".worktrees" / f"sac-{slug}-deadbeef"
    subprocess.run(
        [
            "git", "-C", str(repo), "worktree", "add", "-q",
            "-b", f"feature/sac-{slug}-deadbeef", str(stale),
        ],
        check=True,
    )
    cfg = _config(repo)

    # Act
    proof = enforce_task_worktree_policy(cfg, provision=False, cli_path=real_policy_cli)

    # Assert
    assert proof is not None and proof.resolved_workdir == str(stale)


# The agent went on to another branch inside the worktree that sac made for it.


@pytest.fixture
def sac_made(tmp_path: Path, runtime_dir: Path) -> tuple[Path, Path, Path]:
    """Authority checkout, the worktree of the first start, its owner record."""
    repo = _authority(tmp_path / "sac-made-repo")
    plan = _start(repo)._worktree_plan
    return repo, Path(plan.resolved_workdir), Path(plan.owner_file)


def _start(repo: Path, *, provision: bool = True) -> AgentConfig:
    config = _config(repo)
    enforce_task_worktree_policy(config, provision=provision)
    return config


def _start_error(repo: Path) -> str:
    return _captured_policy_error(lambda: _start(repo))


def _checkout_state(linked: Path) -> dict[str, bytes]:
    """Every file, the index and HEAD: what a switch, reset or stash changes."""
    found = subprocess.run(
        ["git", "-C", str(linked), "rev-parse", "--absolute-git-dir"],
        check=True,
        capture_output=True,
        text=True,
    )
    git_dir = Path(found.stdout.strip())
    files = [path for path in linked.rglob("*") if path.is_file()]
    return {
        str(path): path.read_bytes()
        for path in [*files, git_dir / "index", git_dir / "HEAD"]
    }


def _leave_unfinished_work(linked: Path) -> None:
    """A staged change, an unstaged one on top of it, and a new file."""
    (linked / "tracked.txt").write_text("staged\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(linked), "add", "tracked.txt"], check=True)
    (linked / "tracked.txt").write_text("staged\nunstaged\n", encoding="utf-8")
    (linked / "new.bin").write_bytes(b"\x00new\xff")


def test_sac_made_worktree_starts_on_another_clean_topic_branch(sac_made):
    # Arrange
    repo, linked, _ = sac_made
    _switch(linked, "-c", "fix/next-topic")
    # Act
    config = _start(repo)
    # Assert
    assert (
        config.workdir,
        config._worktree_plan.branch,
        config._worktree_policy_proof.branch,
    ) == (str(linked), "fix/next-topic", "fix/next-topic")


def test_sac_made_worktree_keeps_uncommitted_work_on_another_branch(sac_made):
    # Arrange
    repo, linked, _ = sac_made
    _switch(linked, "-c", "fix/next-topic")
    _leave_unfinished_work(linked)
    before = _checkout_state(linked)
    # Act
    _start(repo)
    # Assert
    assert _checkout_state(linked) == before


def test_owner_record_names_the_branch_that_is_checked_out(sac_made):
    # Arrange
    repo, linked, owner = sac_made
    _switch(linked, "-c", "fix/next-topic")
    # Act
    _start(repo)
    # Assert
    assert json.loads(owner.read_text())["branch"] == "fix/next-topic"


def test_second_start_on_another_branch_gives_the_same_result(sac_made):
    # Arrange
    repo, linked, owner = sac_made
    _switch(linked, "-c", "fix/next-topic")
    first = _start(repo)
    refresh_task_worktree_owner(first)
    record = owner.read_bytes()
    # Act
    second = _start(repo)
    refresh_task_worktree_owner(second)
    # Assert
    assert (
        second._worktree_plan,
        second._worktree_policy_proof,
        owner.read_bytes(),
    ) == (first._worktree_plan, first._worktree_policy_proof, record)


def test_start_works_again_after_the_agent_returns_to_the_first_branch(sac_made):
    # Arrange
    repo, linked, owner = sac_made
    original = json.loads(owner.read_text())["branch"]
    _switch(linked, "-c", "fix/next-topic")
    _start(repo)
    _switch(linked, original)
    # Act
    config = _start(repo)
    # Assert
    assert config._worktree_plan.branch == original


def test_dry_run_names_the_branch_and_leaves_the_owner_record(sac_made):
    # Arrange
    repo, linked, owner = sac_made
    _switch(linked, "-c", "fix/next-topic")
    before = owner.read_bytes()
    # Act
    config = _start(repo, provision=False)
    # Assert
    assert (config._worktree_plan.branch, owner.read_bytes()) == (
        "fix/next-topic",
        before,
    )


def test_start_logs_one_info_line_with_both_branches(sac_made, caplog):
    # Arrange
    repo, linked, owner = sac_made
    original = json.loads(owner.read_text())["branch"]
    _switch(linked, "-c", "fix/next-topic")
    # Act
    with caplog.at_level("INFO"):
        _start(repo, provision=False)
        _start(repo)
    # Assert
    assert [
        record.levelname
        for record in caplog.records
        if original in record.getMessage() and "fix/next-topic" in record.getMessage()
    ] == ["INFO"]


def test_foreign_owner_on_another_branch_is_refused(sac_made):
    # Arrange
    repo, linked, owner = sac_made
    _switch(linked, "-c", "fix/next-topic")
    record = {**json.loads(owner.read_text()), "agent": "somebody-else"}
    owner.write_text(json.dumps(record), encoding="utf-8")
    # Act
    error = _start_error(repo)
    # Assert
    assert "somebody-else" in error and "start again" in error


def test_missing_owner_record_on_another_branch_is_refused(sac_made):
    # Arrange
    repo, linked, owner = sac_made
    _switch(linked, "-c", "fix/next-topic")
    owner.unlink()
    # Act
    error = _start_error(repo)
    # Assert
    assert "without SAC ownership" in error and "start again" in error


def test_linked_worktree_of_another_repository_is_refused(sac_made, tmp_path):
    # Arrange: the same path holds a checkout of a different repository
    repo, linked, _ = sac_made
    linked.rename(tmp_path / "moved-away")
    other = _authority(tmp_path / "other-repo")
    subprocess.run(
        ["git", "-C", str(other), "worktree", "add", "-q", "-b", "fix/x", str(linked)],
        check=True,
    )
    # Act
    error = _start_error(repo)
    # Assert
    assert "another repository" in error and "start again" in error


def test_plain_folder_in_place_of_the_worktree_is_refused(sac_made, tmp_path):
    # Arrange
    repo, linked, _ = sac_made
    linked.rename(tmp_path / "moved-away")
    linked.mkdir()
    # Act
    error = _start_error(repo)
    # Assert
    assert "not a linked worktree" in error and "start again" in error


@pytest.mark.parametrize("branch", ["develop", "main", "master", "release/1.0"])
def test_protected_branch_in_a_sac_made_worktree_is_refused(sac_made, branch):
    # Arrange: develop is checked out in the authority checkout as well
    repo, linked, _ = sac_made
    how = "--ignore-other-worktrees" if branch == "develop" else "-c"
    _switch(linked, how, branch)
    # Act
    error = _start_error(repo)
    # Assert
    assert repr(branch) in error and "git -C" in error and "start again" in error


def test_protected_branch_refusal_leaves_the_owner_record(sac_made):
    # Arrange
    repo, linked, owner = sac_made
    _switch(linked, "-c", "main")
    before = owner.read_bytes()
    # Act
    _start_error(repo)
    # Assert
    assert owner.read_bytes() == before


def test_detached_head_is_refused_with_the_way_out(sac_made):
    # Arrange
    repo, linked, _ = sac_made
    _switch(linked, "--detach")
    # Act
    error = _start_error(repo)
    # Assert
    assert "no branch checked out" in error and "switch -c" in error


def test_worktree_of_the_older_naming_starts_on_another_branch(tmp_path, runtime_dir):
    # Arrange
    from scitex_agent_container._lifecycle._worktree_policy import _slug

    repo = _authority(tmp_path / "repo")
    name = f"sac-{_slug('policy-test')}-deadbeef"
    linked = repo / ".worktrees" / name
    add = ["worktree", "add", "-q", "-b", f"feature/{name}", str(linked)]
    subprocess.run(["git", "-C", str(repo), *add], check=True)
    _start(repo)
    _switch(linked, "-c", "fix/next-topic")
    # Act
    config = _start(repo)
    # Assert
    assert (config.workdir, config._worktree_plan.branch) == (
        str(linked),
        "fix/next-topic",
    )


def test_lost_worktree_comes_back_on_the_branch_that_sac_made(sac_made):
    # Arrange: the record names the agent's own branch and the folder is gone
    repo, linked, owner = sac_made
    original = json.loads(owner.read_text())["branch"]
    _switch(linked, "-c", "fix/next-topic")
    _start(repo)
    remove = ["worktree", "remove", str(linked)]
    subprocess.run(["git", "-C", str(repo), *remove], check=True)
    # Act
    config = _start(repo)
    # Assert
    assert (config.workdir, config._worktree_plan.branch) == (str(linked), original)
