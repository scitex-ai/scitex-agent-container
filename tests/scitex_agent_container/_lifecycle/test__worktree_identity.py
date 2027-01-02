"""Which worktree stands at the recorded path. Real repositories, real git."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Iterator, NamedTuple

import pytest

from scitex_agent_container._lifecycle._worktree_identity import (
    CHECKOUT_FILE,
    ID_FILE,
    UnsafeToken,
    bind,
    branch_at_creation,
    points_back,
    read_id,
    read_checkout_id,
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
    (made.linked / CHECKOUT_FILE).unlink(missing_ok=True)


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


def _move_and_plain_repair(made: Made, tmp_path: Path) -> None:
    """Git has two records for the path now and may repair either one."""
    _move_in_by_hand(made, tmp_path)
    (made.linked / "untracked.txt").write_text("foreign work\n", encoding="utf-8")
    _git(made.repo, "worktree", "repair", str(made.linked))


def _move_and_repair_into_the_agents_record(made: Made, tmp_path: Path) -> None:
    """The foreign folder ends up on the agent's own record in git."""
    _move_in_by_hand(made, tmp_path)
    (made.linked / "untracked.txt").write_text("foreign work\n", encoding="utf-8")
    _git(made.repo, "worktree", "prune")  # drops the record of the foreign one
    _git(made.repo, "worktree", "repair")
    if _admin(made.linked).name != made.linked.name:
        raise AssertionError("the fixture did not reach the state it is for")


REPLACE = [
    _move_in_and_repair,
    _move_in_with_git,
    _make_anew_under_the_same_name,
    _move_and_plain_repair,
    _move_and_repair_into_the_agents_record,
]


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


def test_old_record_gets_the_token_of_its_worktree(made):
    # Arrange
    _make_old_record(made)
    # Act
    _start(made.repo)
    # Assert
    record = json.loads(made.owner.read_text())
    assert (record["worktree_id"], record["worktree_id"], record["git_dir"]) == (
        read_id(_admin(made.linked)),
        read_checkout_id(made.linked),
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
    exclude = made.repo / ".git" / "info" / "exclude"
    exclude.write_text("# mine\n", encoding="utf-8")
    before = (made.owner.read_bytes(), exclude.read_bytes(), False, False)
    # Act
    _start(made.repo, provision=False)
    # Assert
    assert (
        made.owner.read_bytes(),
        exclude.read_bytes(),
        (_admin(made.linked) / ID_FILE).exists(),
        (made.linked / CHECKOUT_FILE).exists(),
    ) == before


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


def test_old_record_on_the_branch_of_sac_refuses_a_repaired_folder(made, tmp_path):
    # Arrange: git itself says "branch of sac, worktree of sac" for the foreign one
    _make_old_record(made)
    _move_and_repair_into_the_agents_record(made, tmp_path)
    # Act
    error = _start_error(made.repo)
    # Assert
    assert "was written again after the creation" in error


def test_old_record_on_another_branch_refuses_a_repaired_folder(made, tmp_path):
    # Arrange
    _make_old_record(made)
    _git(made.linked, "switch", "-q", "-c", "fix/next-topic")
    _move_and_repair_into_the_agents_record(made, tmp_path)
    # Act
    error = _start_error(made.repo)
    # Assert
    assert "was written again after the creation" in error


def test_foreign_untracked_file_survives_the_refusal(made, tmp_path):
    # Arrange
    _move_and_repair_into_the_agents_record(made, tmp_path)
    # Act
    _start_error(made.repo)
    # Assert
    assert (made.linked / "untracked.txt").read_text() == "foreign work\n"


@pytest.fixture(params=[True, False], ids=["start", "dry-run"])
def start_without_token(made, request) -> WorktreePolicyError | None:
    """What a start says when the checkout lost its token, as by `git clean -fdx`."""
    (made.linked / CHECKOUT_FILE).unlink()
    try:
        _start(made.repo, provision=request.param)
    except WorktreePolicyError as exc:
        return exc
    return None


def test_missing_token_in_the_checkout_is_refused(start_without_token):
    # Arrange
    # Act
    error = start_without_token
    # Assert
    assert error is not None


def test_refusal_over_a_missing_token_names_the_approval(start_without_token):
    # Arrange
    # Act
    message = str(start_without_token)
    # Assert
    assert f"sac agents restore-worktree {AGENT}" in message


def test_different_token_in_the_checkout_is_refused(made):
    # Arrange
    (made.linked / CHECKOUT_FILE).write_text("0" * 32 + "\n", encoding="utf-8")
    # Act
    error = _start_error(made.repo)
    # Assert
    assert "another worktree stands at" in error


def _as_link(path: Path) -> None:
    path.rename(path.with_name("kept"))
    path.symlink_to("kept")


def _as_hard_link(path: Path) -> None:
    os.link(path, path.parent.parent / "second-name")


def _as_folder(path: Path) -> None:
    path.unlink()
    path.mkdir()


def _as_pipe(path: Path) -> None:
    path.unlink()
    os.mkfifo(path)


def _as_other_text(path: Path) -> None:
    path.write_text("notes of the agent\n", encoding="utf-8")


SPOIL = [_as_link, _as_hard_link, _as_folder, _as_pipe, _as_other_text]


@pytest.mark.parametrize("spoil", SPOIL)
def test_token_file_that_is_not_a_plain_token_is_refused(made, spoil):
    # Arrange
    spoil(made.linked / CHECKOUT_FILE)
    # Act
    error = _start_error(made.repo)
    # Assert
    assert CHECKOUT_FILE in error and "move it away" in error


def test_token_file_tracked_by_git_is_refused(made):
    # Arrange
    _git(made.linked, "add", "-f", CHECKOUT_FILE)
    # Act
    error = _start_error(made.repo)
    # Assert
    assert "tracked by git" in error and "rm --cached" in error


def test_status_of_the_agent_stays_clean(made):
    # Arrange
    linked = made.linked
    # Act
    status = _git(linked, "status", "--porcelain", "--untracked-files=all")
    # Assert
    assert (status, (linked / CHECKOUT_FILE).is_file()) == ("", True)


def test_exclude_keeps_its_lines_and_gets_one_more(made):
    # Arrange: a last line without a line break, as an editor can leave it
    _make_old_record(made)
    exclude = made.repo / ".git" / "info" / "exclude"
    exclude.write_text("mine", encoding="utf-8")
    # Act
    _start(made.repo)
    _start(made.repo)
    # Assert
    assert exclude.read_text().splitlines() == ["mine", f"/{CHECKOUT_FILE}"]


def test_marking_leaves_unfinished_work_as_it_is(made):
    # Arrange
    _make_old_record(made)
    _git(made.linked, "switch", "-q", "-c", "fix/next-topic")
    (made.linked / "tracked.txt").write_text("staged\n", encoding="utf-8")
    _git(made.linked, "add", "tracked.txt")
    (made.linked / "tracked.txt").write_text("unstaged\n", encoding="utf-8")
    (made.linked / "new.txt").write_text("new\n", encoding="utf-8")
    paths = [
        made.linked / "tracked.txt",
        made.linked / "new.txt",
        _admin(made.linked) / "index",
    ]
    before = [path.read_bytes() for path in paths]
    # Act
    _start(made.repo)
    # Assert
    assert [path.read_bytes() for path in paths] == before


# The explicit approval: `sac agents restore-worktree` on a folder that is there.


def _approve(made: Made, **changes) -> dict:
    """Look at the receipt, then apply exactly that one."""
    config = AgentConfig(name=AGENT, workdir=str(made.repo))
    tip = changes.get("tip") or _git(made.linked, "rev-parse", "HEAD")
    seen = restore_owned_task_worktree(config, expected_tip=tip)
    if changes.get("between"):
        changes["between"]()
    return restore_owned_task_worktree(
        config, expected_tip=tip, apply=True, receipt_sha256=seen["receipt_sha256"]
    )


def test_start_works_after_the_approval(made, tmp_path):
    # Arrange
    _move_and_repair_into_the_agents_record(made, tmp_path)
    _approve(made)
    # Act
    error = _start_error(made.repo)
    # Assert
    assert error == ""


def test_old_record_without_a_log_starts_after_the_approval(made):
    # Arrange
    _make_old_record(made)
    _git(made.linked, "switch", "-q", "-c", "fix/next-topic")
    (_admin(made.linked) / "logs" / "HEAD").write_text("", encoding="utf-8")
    _approve(made)
    # Act
    config = _start(made.repo)
    # Assert
    assert config._worktree_plan.branch == "fix/next-topic"


def test_receipt_shows_what_lies_in_the_folder(made, tmp_path):
    # Arrange
    _move_and_repair_into_the_agents_record(made, tmp_path)
    config = AgentConfig(name=AGENT, workdir=str(made.repo))
    tip = _git(made.linked, "rev-parse", "HEAD")
    # Act
    receipt = restore_owned_task_worktree(config, expected_tip=tip)["receipt"]
    # Assert
    assert (receipt["operation"], receipt["changes"]) == (
        "approve-present-worktree",
        ["?? untracked.txt"],
    )


def test_looking_at_the_receipt_approves_nothing(made, tmp_path):
    # Arrange
    _move_and_repair_into_the_agents_record(made, tmp_path)
    config = AgentConfig(name=AGENT, workdir=str(made.repo))
    tip = _git(made.linked, "rev-parse", "HEAD")
    restore_owned_task_worktree(config, expected_tip=tip)
    # Act
    error = _start_error(made.repo)
    # Assert
    assert "another worktree stands at" in error


def _approval_error(made: Made, **changes) -> str:
    try:
        _approve(made, **changes)
    except WorktreePolicyError as exc:
        return str(exc)
    return ""


def test_approval_refuses_a_folder_that_changed_since_the_look(made):
    # Arrange
    (made.linked / CHECKOUT_FILE).unlink()
    late = made.linked / "late.txt"
    # Act
    error = _approval_error(made, between=lambda: late.write_text("x"))
    # Assert
    assert "changed since review" in error


def _same_size_and_time(path: Path, text: str) -> None:
    before = path.stat()
    path.write_text(text, encoding="utf-8")
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def _edit_untracked(made: Made) -> None:
    _same_size_and_time(made.linked / "new.txt", "bbbb\n")


def _edit_again(made: Made) -> None:
    _same_size_and_time(made.linked / "tracked.txt", "two2\n")


def _stage(made: Made) -> None:
    _git(made.linked, "add", "tracked.txt")


def _edit_binary(made: Made) -> None:
    (made.linked / "data.bin").write_bytes(b"\x00\x02")


def _turn_link(made: Made) -> None:
    (made.linked / "link").unlink()
    (made.linked / "link").symlink_to("tracked.txt")


def _equal_copy_in_its_place(made: Made) -> None:
    """Same files, same `.git`, same token; only the folder is another one."""
    shutil.copytree(made.linked, made.repo.parent / "copy", symlinks=True)
    made.linked.rename(made.repo.parent / "reviewed")
    (made.repo.parent / "copy").rename(made.linked)


def _other_branch_at_the_same_commit(made: Made) -> None:
    _git(made.linked, "switch", "-q", "-c", "fix/same-commit")


def _token_appears(made: Made) -> None:
    (made.linked / CHECKOUT_FILE).write_text("a" * 32 + "\n", encoding="utf-8")


@pytest.fixture
def to_review(made: Made) -> Made:
    """A folder that needs approval, with every kind of open change in it."""
    (made.linked / CHECKOUT_FILE).unlink()
    (made.linked / "tracked.txt").write_text("one1\n", encoding="utf-8")
    (made.linked / "new.txt").write_text("aaaa\n", encoding="utf-8")
    (made.linked / "data.bin").write_bytes(b"\x00\x01")
    (made.linked / "link").symlink_to("new.txt")
    return made


@pytest.mark.parametrize(
    "change",
    [
        _edit_untracked,
        _edit_again,
        _stage,
        _edit_binary,
        _turn_link,
        _equal_copy_in_its_place,
        _other_branch_at_the_same_commit,
        _token_appears,
    ],
)
def test_approval_refuses_what_was_not_reviewed(to_review, change):
    # Arrange
    made = to_review
    # Act
    error = _approval_error(made, between=lambda: change(made))
    # Assert
    assert "changed since review; nothing was approved" in error


def test_refused_approval_shows_the_receipt_of_now(to_review):
    # Arrange
    made = to_review
    config = AgentConfig(name=AGENT, workdir=str(made.repo))
    tip = _git(made.linked, "rev-parse", "HEAD")
    # Act
    error = _approval_error(made, between=lambda: _edit_untracked(made))
    # Assert
    now = restore_owned_task_worktree(config, expected_tip=tip)
    assert now["receipt_sha256"] in error


def test_refused_approval_writes_no_token_and_no_record(to_review):
    # Arrange
    made = to_review
    before = (made.owner.read_bytes(), False)
    # Act
    _approval_error(made, between=lambda: _edit_untracked(made))
    # Assert
    assert (made.owner.read_bytes(), (made.linked / CHECKOUT_FILE).exists()) == before


def test_unchanged_folder_with_open_changes_is_approved(to_review):
    # Arrange
    made = to_review
    # Act
    _approve(made)
    # Assert
    assert _start_error(made.repo) == ""


def test_ignored_files_are_counted_and_do_not_stop_the_approval(to_review):
    # Arrange
    made = to_review
    exclude = made.repo / ".git" / "info" / "exclude"
    exclude.write_text(exclude.read_text() + "*.log\n", encoding="utf-8")
    (made.linked / "one.log").write_text("x", encoding="utf-8")
    # Act
    result = _approve(
        made, between=lambda: (made.linked / "one.log").write_text("changed")
    )
    # Assert
    assert (result["verified"], result["not_covered"]["ignored_files"]) == (True, 1)


def test_approval_waits_for_no_other_one(to_review):
    # Arrange: a second approval of the same agent holds the lock
    import fcntl

    made = to_review
    with open(made.owner.with_name("worktree-restore.lock"), "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        # Act
        error = _approval_error(made)
    # Assert
    assert "another official owned restore is in progress" in error


def test_approval_refuses_another_commit(made):
    # Arrange
    (made.linked / CHECKOUT_FILE).unlink()
    # Act
    error = _approval_error(made, tip="1" * 40)
    # Assert
    assert "expected commit" in error


def test_approval_refuses_the_record_of_another_agent(made):
    # Arrange
    record = {**json.loads(made.owner.read_text()), "agent": "somebody-else"}
    made.owner.write_text(json.dumps(record), encoding="utf-8")
    # Act
    error = _approval_error(made)
    # Assert
    assert "somebody-else" in error


@pytest.mark.parametrize("spoil", SPOIL)
def test_approval_does_not_replace_a_file_that_is_no_token(made, spoil):
    # Arrange
    spoil(made.linked / CHECKOUT_FILE)
    # Act
    error = _approval_error(made)
    # Assert
    assert "move it away" in error


def test_replacement_of_a_worktree_named_by_the_spec_is_refused(replaced_explicit):
    # Arrange
    linked = replaced_explicit
    # Act
    error = _start_error(linked)
    # Assert
    assert f"sac agents restore-worktree {AGENT}" in error


@pytest.fixture
def moved(repo) -> Path:
    """A worktree with an old record, whose name in git differs from its folder.

    Moved by hand in the way of git 2.43, which writes its own record only. Git
    2.56 writes the ``.git`` file of the checkout anew as well.
    """
    first, linked = repo / ".worktrees" / "old", repo / ".worktrees" / "named"
    _git(repo, "worktree", "add", "-q", "-b", "fix/one", str(first))
    record = _admin(first) / "gitdir"
    first.rename(linked)
    record.write_text(f"{linked}/.git\n", encoding="utf-8")
    plan = _start(linked)._worktree_plan
    _make_old_record(Made(repo, linked, Path(plan.owner_file), plan.branch))
    (linked / "work.txt").write_text("unfinished\n", encoding="utf-8")
    return linked


def test_old_record_of_a_worktree_moved_by_older_git_starts(moved):
    # Arrange
    # Act
    error = _start_error(moved)
    # Assert
    assert error == ""


def test_old_record_of_a_worktree_moved_by_newer_git_needs_the_approval(moved):
    # Arrange: the same words again; nobody can tell that from a repair
    (moved / ".git").write_bytes((moved / ".git").read_bytes())
    # Act
    error = _start_error(moved)
    # Assert
    assert f"sac agents restore-worktree {AGENT}" in error


def test_old_record_of_a_named_worktree_refuses_a_repaired_folder(repo, tmp_path):
    # Arrange
    linked = repo / ".worktrees" / "named"
    _git(repo, "worktree", "add", "-q", "-b", "fix/one", str(linked))
    plan = _start(linked)._worktree_plan
    made = Made(repo, linked, Path(plan.owner_file), plan.branch)
    _make_old_record(made)
    _move_and_repair_into_the_agents_record(made, tmp_path)
    # Act
    error = _start_error(linked)
    # Assert
    assert "was written again after the creation" in error


def test_damaged_token_is_not_read_as_missing(tmp_path):
    # Arrange
    (tmp_path / ID_FILE).write_text("cut off", encoding="utf-8")
    # Act
    # Assert
    with pytest.raises(UnsafeToken):
        read_id(tmp_path)


def test_bind_writes_the_same_token_in_both_places(made):
    # Arrange
    token = "a" * 32
    # Act
    bind(_admin(made.linked), made.linked, token)
    # Assert
    assert (read_id(_admin(made.linked)), read_checkout_id(made.linked)) == (
        token,
        token,
    )
