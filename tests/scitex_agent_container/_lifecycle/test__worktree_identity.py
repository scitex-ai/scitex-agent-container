"""Which worktree stands at the recorded path. Real repositories, real git."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Iterator, NamedTuple

import pytest

from scitex_agent_container._lifecycle._worktree_identity import (
    ID_FILE,
    branch_at_creation,
    ensure_id,
    points_back,
    read_id,
)
from scitex_agent_container._lifecycle._worktree_policy import (
    WorktreePolicyError,
    _slug,
    enforce_task_worktree_policy,
    refresh_task_worktree_owner,
)
from scitex_agent_container._lifecycle._worktree_restore import (
    restore_owned_task_worktree,
)
from scitex_agent_container.config import AgentConfig

AGENT = "identity-test"


def _git(directory: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(directory), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


class Made(NamedTuple):
    repo: Path
    linked: Path
    owner: Path
    branch: str


def _start(workdir: Path, *, provision: bool = True) -> AgentConfig:
    config = AgentConfig(name=AGENT, workdir=str(workdir))
    enforce_task_worktree_policy(config, provision=provision)
    if provision:
        refresh_task_worktree_owner(config)
    return config


def _start_error(workdir: Path) -> str:
    try:
        _start(workdir)
    except WorktreePolicyError as exc:
        return str(exc)
    return ""


def _admin(linked: Path) -> Path:
    return Path(_git(linked, "rev-parse", "--absolute-git-dir"))


@pytest.fixture
def repo(tmp_path: Path) -> Iterator[Path]:
    key = "SCITEX_AGENT_CONTAINER_RUNTIME_DIR"
    previous = os.environ.get(key)
    os.environ[key] = str(tmp_path / "runtime")
    path = tmp_path / "repo"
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
    try:
        yield path
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


@pytest.fixture(params=["canonical", "legacy"])
def made(repo: Path, request) -> Made:
    """The agent's worktree after its first start, under either name."""
    name = f"sac-{_slug(AGENT)}"
    if request.param == "legacy":
        name += "-deadbeef"
        target = repo / ".worktrees" / name
        _git(repo, "worktree", "add", "-q", "-b", f"feature/{name}", str(target))
    config = _start(repo)
    plan = config._worktree_plan
    return Made(repo, Path(plan.resolved_workdir), Path(plan.owner_file), plan.branch)


def _make_old_record(made: Made) -> None:
    """What a version before the token left: no field, no file."""
    record = json.loads(made.owner.read_text())
    record.pop("worktree_id", None)
    record.pop("git_dir", None)
    made.owner.write_text(json.dumps(record), encoding="utf-8")
    (_admin(made.linked) / ID_FILE).unlink(missing_ok=True)


def _foreign(made: Made) -> Path:
    path = made.repo / ".worktrees" / "foreign"
    _git(made.repo, "worktree", "add", "-q", "-b", "fix/foreign", str(path))
    return path


def _move_in_by_hand(made: Made, tmp_path: Path) -> None:
    foreign = _foreign(made)
    made.linked.rename(tmp_path / "moved-away")
    foreign.rename(made.linked)


def _move_in_and_repair(made: Made, tmp_path: Path) -> None:
    foreign = _foreign(made)
    made.linked.rename(tmp_path / "moved-away")
    # Without this, git has two records for the path and repairs either one.
    _git(made.repo, "worktree", "prune")
    foreign.rename(made.linked)
    _git(made.repo, "worktree", "repair", str(made.linked))


def _move_in_with_git(made: Made, tmp_path: Path) -> None:
    foreign = _foreign(made)
    _git(made.repo, "worktree", "move", str(made.linked), str(tmp_path / "away"))
    _git(made.repo, "worktree", "move", str(foreign), str(made.linked))


def _make_anew_under_the_same_name(made: Made, tmp_path: Path) -> None:
    made.linked.rename(tmp_path / "moved-away")
    _git(made.repo, "worktree", "prune")
    _git(made.repo, "worktree", "add", "-q", "-b", "fix/new", str(made.linked))
    # It even visits the branch that sac made.
    _git(made.linked, "switch", "-q", made.branch)
    _git(made.linked, "switch", "-q", "fix/new")


REPLACE = [_move_in_and_repair, _move_in_with_git, _make_anew_under_the_same_name]


@pytest.mark.parametrize("replace", [_move_in_by_hand, *REPLACE])
def test_another_worktree_at_the_recorded_path_is_refused(made, tmp_path, replace):
    # Arrange
    replace(made, tmp_path)
    # Act
    error = _start_error(made.repo)
    # Assert
    assert "another worktree stands at" in error and "start again" in error


@pytest.mark.parametrize("replace", REPLACE)
def test_old_record_refuses_another_worktree_too(made, tmp_path, replace):
    # Arrange
    _make_old_record(made)
    replace(made, tmp_path)
    # Act
    error = _start_error(made.repo)
    # Assert
    assert "nothing proves" in error and "start again" in error


def test_refusal_of_a_replacement_leaves_the_record(made, tmp_path):
    # Arrange
    before = made.owner.read_bytes()
    _move_in_with_git(made, tmp_path)
    # Act
    _start_error(made.repo)
    # Assert
    assert made.owner.read_bytes() == before


def test_replacement_on_the_branch_that_sac_made_is_refused(made):
    # Arrange: only the token can tell this one from the first worktree
    _git(made.repo, "worktree", "remove", str(made.linked))
    _git(made.repo, "worktree", "add", "-q", str(made.linked), made.branch)
    # Act
    error = _start_error(made.repo)
    # Assert
    assert "another worktree stands at" in error


def test_folder_that_git_knows_under_another_path_is_refused(made, tmp_path):
    # Arrange: moved by hand and not repaired
    _make_old_record(made)
    _move_in_by_hand(made, tmp_path)
    # Act
    error = _start_error(made.repo)
    # Assert
    assert "under another path" in error and "worktree repair" in error


def test_old_record_on_another_branch_starts_with_the_proof(made):
    # Arrange
    _make_old_record(made)
    _git(made.linked, "switch", "-q", "-c", "fix/next-topic")
    # Act
    config = _start(made.repo)
    # Assert
    assert config._worktree_plan.branch == "fix/next-topic"


def test_old_record_on_a_renamed_branch_starts_with_the_proof(made):
    # Arrange
    _make_old_record(made)
    _git(made.linked, "branch", "-m", "fix/better-name")
    # Act
    config = _start(made.repo)
    # Assert
    assert config._worktree_plan.branch == "fix/better-name"


def test_old_record_on_another_branch_is_refused_when_the_log_is_gone(made):
    # Arrange: git expired the entries that would prove the creation
    _make_old_record(made)
    _git(made.linked, "switch", "-q", "-c", "fix/next-topic")
    (_admin(made.linked) / "logs" / "HEAD").write_text("", encoding="utf-8")
    # Act
    error = _start_error(made.repo)
    # Assert
    assert "nothing proves" in error


def test_the_way_out_of_a_missing_proof_works(made):
    # Arrange: the message says to write the branch into the record
    _make_old_record(made)
    _git(made.linked, "switch", "-q", "-c", "fix/next-topic")
    (_admin(made.linked) / "logs" / "HEAD").write_text("", encoding="utf-8")
    record = {**json.loads(made.owner.read_text()), "branch": "fix/next-topic"}
    made.owner.write_text(json.dumps(record), encoding="utf-8")
    # Act
    error = _start_error(made.repo)
    # Assert
    assert error == ""


def test_old_record_on_the_recorded_branch_starts_without_a_log(made):
    # Arrange
    _make_old_record(made)
    (_admin(made.linked) / "logs" / "HEAD").unlink()
    # Act
    config = _start(made.repo)
    # Assert
    assert config.workdir == str(made.linked)


def test_old_record_gets_the_token_of_its_worktree(made):
    # Arrange
    _make_old_record(made)
    # Act
    _start(made.repo)
    # Assert
    record = json.loads(made.owner.read_text())
    assert (record["worktree_id"], record["git_dir"]) == (
        read_id(_admin(made.linked)),
        str(_admin(made.linked)),
    )


def test_second_start_keeps_the_record_and_the_token(made):
    # Arrange
    _make_old_record(made)
    _git(made.linked, "switch", "-q", "-c", "fix/next-topic")
    _start(made.repo)
    before = (made.owner.read_bytes(), read_id(_admin(made.linked)))
    # Act
    _start(made.repo)
    # Assert
    assert (made.owner.read_bytes(), read_id(_admin(made.linked))) == before


def test_dry_run_on_an_old_record_writes_nothing(made):
    # Arrange
    _make_old_record(made)
    _git(made.linked, "switch", "-q", "-c", "fix/next-topic")
    before = made.owner.read_bytes()
    # Act
    _start(made.repo, provision=False)
    # Assert
    assert (made.owner.read_bytes(), (_admin(made.linked) / ID_FILE).exists()) == (
        before,
        False,
    )


def test_token_does_not_appear_in_the_checkout(made):
    # Arrange
    linked = made.linked
    # Act
    status = _git(linked, "status", "--porcelain", "--ignored")
    # Assert
    assert status == ""


def test_start_works_after_git_cleaned_up(made):
    # Arrange
    _git(made.linked, "switch", "-q", "-c", "fix/next-topic")
    _git(made.repo, "gc", "-q", "--prune=now")
    _git(made.repo, "worktree", "prune")
    _git(made.repo, "worktree", "repair")
    # Act
    error = _start_error(made.repo)
    # Assert
    assert error == ""


def test_lost_folder_that_sac_makes_anew_gets_its_own_token(repo):
    # Arrange
    plan = _start(repo)._worktree_plan
    _git(repo, "worktree", "remove", plan.resolved_workdir)
    # Act
    again = _start(repo)._worktree_plan
    # Assert
    assert again.worktree_id not in ("", plan.worktree_id)


def test_start_works_after_an_approved_restore(repo):
    # Arrange
    config = _start(repo)
    plan = config._worktree_plan
    tip = _git(repo, "rev-parse", plan.branch)
    _git(repo, "worktree", "remove", plan.resolved_workdir)
    receipt = restore_owned_task_worktree(config, expected_tip=tip)
    restore_owned_task_worktree(
        config, expected_tip=tip, apply=True, receipt_sha256=receipt["receipt_sha256"]
    )
    # Act
    error = _start_error(repo)
    # Assert
    assert error == ""


@pytest.fixture
def replaced_explicit(repo: Path) -> Path:
    """The spec names the worktree; someone made it anew on another branch."""
    linked = repo / ".worktrees" / "named"
    _git(repo, "worktree", "add", "-q", "-b", "fix/one", str(linked))
    _start(linked)
    _git(repo, "worktree", "remove", str(linked))
    _git(repo, "worktree", "add", "-q", "-b", "fix/two", str(linked))
    return linked


def test_clean_replacement_of_a_named_worktree_is_adopted(replaced_explicit):
    # Arrange
    linked = replaced_explicit
    # Act
    config = _start(linked)
    # Assert
    assert config._worktree_plan.worktree_id == read_id(_admin(linked))


def test_dirty_replacement_of_a_named_worktree_is_refused(replaced_explicit):
    # Arrange
    (replaced_explicit / "new.txt").write_text("not ours\n", encoding="utf-8")
    # Act
    error = _start_error(replaced_explicit)
    # Assert
    assert "is dirty; refusing adoption" in error


def test_ensure_id_keeps_the_first_token(tmp_path):
    # Arrange
    first = ensure_id(tmp_path)
    # Act
    second = ensure_id(tmp_path)
    # Assert
    assert second == first


def test_damaged_token_is_no_token(tmp_path):
    # Arrange
    (tmp_path / ID_FILE).write_text("cut off", encoding="utf-8")
    # Act
    value = read_id(tmp_path)
    # Assert
    assert value == ""


def test_relative_record_of_git_points_back(tmp_path):
    # Arrange: the form that `worktree.useRelativePaths` writes
    admin = tmp_path / "repo/.git/worktrees/x"
    linked = tmp_path / "repo/.worktrees/x"
    admin.mkdir(parents=True)
    linked.mkdir(parents=True)
    (admin / "gitdir").write_text("../../../.worktrees/x/.git\n", encoding="utf-8")
    # Act
    found = points_back(admin, linked)
    # Assert
    assert found is True


def test_branch_at_creation_is_unknown_when_the_beginning_expired(tmp_path):
    # Arrange: the oldest line that is left is not the creation
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "HEAD").write_text(
        f"{'1' * 40} {'1' * 40} T <t@e> 1 +0000\tcheckout: moving from a to b\n",
        encoding="utf-8",
    )
    # Act
    branch = branch_at_creation(tmp_path)
    # Assert
    assert branch == ""
