"""Filtered files are judged without running their filter. Real git, real filters.

The filter is a real program. It notes every run in a file, so a test can show that
only the preparation ran it. One of its two names is ``lfs``, which changes nothing.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path
from typing import Iterator, NamedTuple

import pytest

from scitex_agent_container._lifecycle._git_read import read_git
from scitex_agent_container._lifecycle._git_status import CannotTell, open_changes
from scitex_agent_container._lifecycle._worktree_policy import (
    WorktreePolicyError,
    enforce_task_worktree_policy,
)
from scitex_agent_container._lifecycle._worktree_restore import (
    restore_owned_task_worktree,
)
from scitex_agent_container.config import AgentConfig

#: Its own opposite, so it serves both ways.
PROGRAM = """#!{python}
import pathlib, sys
pathlib.Path({marker!r}).write_text("started")
sys.stdout.buffer.write(sys.stdin.buffer.read().swapcase())
"""


def _git(directory: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(directory), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


class Filtered(NamedTuple):
    repo: Path
    marker: Path

    def sac_ran_it(self) -> bool:
        return self.marker.exists()


@pytest.fixture
def filtered(tmp_path: Path) -> Iterator[Filtered]:
    """A repository with two filtered files and plain ones."""
    repo, marker = tmp_path / "repo", tmp_path / "RAN"
    repo.mkdir()
    program = tmp_path / "filter"
    program.write_text(
        PROGRAM.format(python=sys.executable, marker=str(marker)),
        encoding="utf-8",
    )
    program.chmod(0o755)
    wanted = {
        "SCITEX_AGENT_CONTAINER_RUNTIME_DIR": str(tmp_path / "runtime"),
        # A machine with git-lfs can name its program in git's system settings, as
        # the runners of GitHub do. It would run instead of the one from here.
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    previous = {key: os.environ.get(key) for key in wanted}
    os.environ.update(wanted)
    _git(repo, "init", "-q", "-b", "develop")
    for name, value in [
        ("user.name", "Test"),
        ("user.email", "test@example.com"),
        ("commit.gpgsign", "false"),
        ("filter.lfs.clean", str(program)),
        ("filter.lfs.smudge", str(program)),
        ("filter.lfs.required", "true"),
        ("filter.swap.clean", str(program)),
        ("filter.swap.smudge", str(program)),
    ]:
        _git(repo, "config", name, value)
    (repo / ".gitattributes").write_text(
        "*.big filter=lfs\n*.swap filter=swap\n"
        "*.crlf text eol=crlf\n*.id ident\n*.none filter=absent\n",
        encoding="utf-8",
    )
    (repo / "data.big").write_text("Large\n", encoding="utf-8")
    (repo / "word.swap").write_text("Hello\n", encoding="utf-8")
    (repo / "lines.crlf").write_bytes(b"one\r\ntwo\r\n")
    (repo / "stamp.id").write_text("$Id$\n", encoding="utf-8")
    (repo / "plain.none").write_text("plain\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    for name in ("stamp.id", "lines.crlf"):  # now in the form of the checkout
        (repo / name).unlink()
        _git(repo, "checkout", "-q", "--", name)
    _settle(repo)
    marker.unlink()
    try:
        yield Filtered(repo, marker)
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _settle(repo: Path) -> None:
    """Files older than the index, and an index that knows their times."""
    for path in repo.iterdir():
        if path.is_file():
            os.utime(path, (1_700_000_000, 1_700_000_000))
    _git(repo, "status")


def _touch(path: Path) -> None:
    os.utime(path, (1_600_000_000, 1_600_000_000))


def _look(filtered: Filtered):
    found = open_changes(filtered.repo, timeout_s=10)
    return found.seen, found.unknown, filtered.sac_ran_it()


def _start(filtered: Filtered) -> str:
    try:
        enforce_task_worktree_policy(
            AgentConfig(name="filter-test", workdir=str(filtered.repo)),
            provision=False,
        )
    except WorktreePolicyError as exc:
        return str(exc)
    return ""


def test_plain_git_calls_the_touched_file_clean_by_running_the_filter(filtered):
    # Arrange
    _touch(filtered.repo / "data.big")
    # Act
    status = _git(filtered.repo, "status", "--porcelain")
    # Assert
    assert (status, filtered.marker.exists()) == ("", True)


@pytest.mark.parametrize("name", ["lines.crlf", "stamp.id", "plain.none"])
def test_touched_file_is_clean(filtered, name):
    # Arrange
    _touch(filtered.repo / name)
    # Act
    found = _look(filtered)
    # Assert
    assert found == ((), (), False)


def _other_bytes_of_the_same_size(path: Path) -> None:
    path.write_bytes(path.read_bytes()[:-1] + b"x")


def _longer(path: Path) -> None:
    path.write_bytes(path.read_bytes() + b"x")


def _empty(path: Path) -> None:
    path.write_bytes(b"")


@pytest.mark.parametrize("change", [_other_bytes_of_the_same_size, _longer, _empty])
def test_changed_file_with_a_program_is_unknown(filtered, change):
    # Arrange
    change(filtered.repo / "data.big")
    # Act
    found = _look(filtered)
    # Assert
    assert found == ((), (("data.big", "lfs"),), False)


@pytest.mark.parametrize("name", ["lines.crlf", "stamp.id", "plain.none"])
def test_changed_file_without_a_program_is_modified(filtered, name):
    # Arrange
    _longer(filtered.repo / name)
    # Act
    found = _look(filtered)
    # Assert
    assert found == ((f" M {name}",), (), False)


@pytest.mark.parametrize("name", ["data.big", "word.swap"])
def test_new_mode_of_a_filtered_file_is_a_change(filtered, name):
    # Arrange
    (filtered.repo / name).chmod(0o755)
    # Act
    found = _look(filtered)
    # Assert
    assert found == ((f" M {name}",), (), False)


def test_deleted_filtered_file_is_a_change(filtered):
    # Arrange
    (filtered.repo / "data.big").unlink()
    # Act
    found = _look(filtered)
    # Assert
    assert found == ((" D data.big",), (), False)


def test_untouched_file_of_another_filter_is_clean(filtered):
    # Arrange
    # Act
    found = _look(filtered)
    # Assert
    assert found == ((), (), False)


def test_touched_file_of_another_filter_is_unknown(filtered):
    # Arrange
    _touch(filtered.repo / "word.swap")
    # Act
    found = _look(filtered)
    # Assert
    assert found == ((), (("word.swap", "swap"),), False)


def test_start_names_the_file_the_filter_and_the_way_out(filtered):
    # Arrange
    _touch(filtered.repo / "word.swap")
    # Act
    error = _start(filtered)
    # Assert
    wanted = [
        str(filtered.repo / "word.swap"),
        "cannot tell",
        "without running filter 'swap'",
        f"git -C {filtered.repo} status",
    ]
    assert [part in error for part in wanted] == [True] * 4


def test_refusal_over_another_filter_ran_no_program(filtered):
    # Arrange
    _touch(filtered.repo / "word.swap")
    # Act
    _start(filtered)
    # Assert
    assert filtered.sac_ran_it() is False


def test_way_out_works(filtered):
    # Arrange
    _touch(filtered.repo / "word.swap")
    _git(filtered.repo, "status")  # what the message tells the owner to do
    # Act
    error = _start(filtered)
    # Assert
    assert error == ""


def test_real_change_beside_an_unknown_one_is_named(filtered):
    # Arrange
    _touch(filtered.repo / "word.swap")
    (filtered.repo / "new.txt").write_text("x", encoding="utf-8")
    # Act
    error = _start(filtered)
    # Assert
    assert "is dirty" in error and "new.txt" in error


def test_line_endings_from_the_attributes_of_the_user_count(filtered, tmp_path):
    # Arrange: git's own conversion, set outside the repository
    repo = filtered.repo
    (tmp_path / "attributes").write_text("*.txt text eol=crlf\n", encoding="utf-8")
    _git(repo, "config", "core.attributesFile", str(tmp_path / "attributes"))
    (repo / "user.txt").write_bytes(b"one\r\n")
    _git(repo, "add", "user.txt")
    _git(repo, "commit", "-qm", "user")
    _settle(repo)
    filtered.marker.unlink(missing_ok=True)
    _touch(repo / "user.txt")
    # Act
    found = _look(filtered)
    # Assert
    assert found == ((), (), False)


def test_names_with_odd_characters_are_judged(filtered):
    # Arrange
    repo = filtered.repo
    name = ":(top) b\n\u00e9*.big"
    path = repo / name
    path.write_bytes(b"odd")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "odd")
    _settle(repo)
    filtered.marker.unlink(missing_ok=True)
    _touch(path)
    # Act
    found = _look(filtered)
    # Assert
    assert found == ((), ((name, "lfs"),), False)


# A restore makes a fresh checkout. Hooks run in it as in any checkout, so one sets
# here what otherwise depends on the clock: which is newer, the file or the index.
INDEX = '"$(git rev-parse --absolute-git-dir)/index"'
INDEX_IS_NEWER = f"sleep 0.05; touch {INDEX}"
FILE_IS_AS_NEW = f"touch -r word.swap {INDEX}"
FILE_IS_CHANGED = f"printf 'Jello\\n' > word.swap; {INDEX_IS_NEWER}"


class Lost(NamedTuple):
    config: AgentConfig
    worktree: Path
    tip: str

    def restore(self, **kwargs) -> dict:
        return restore_owned_task_worktree(self.config, expected_tip=self.tip, **kwargs)

    def error(self) -> str:
        """Both steps; what the second one says, or nothing when it is verified."""
        receipt = self.restore()["receipt_sha256"]
        try:
            done = self.restore(apply=True, receipt_sha256=receipt)
        except WorktreePolicyError as exc:
            return str(exc)
        return "" if done["verified"] is True else "not verified, and nobody said so"


@pytest.fixture
def lost(filtered, tmp_path) -> Lost:
    """The worktree of an agent that is gone."""
    config = AgentConfig(name="filter-test", workdir=str(filtered.repo))
    enforce_task_worktree_policy(config)
    plan = config._worktree_plan
    config.workdir = str(filtered.repo)
    _git(filtered.repo, "status")
    _git(filtered.repo, "worktree", "remove", "--force", plan.resolved_workdir)
    tip = _git(filtered.repo, "rev-parse", plan.branch)
    return Lost(config, Path(plan.resolved_workdir), tip)


def _after_checkout(repo: Path, line: str) -> None:
    hooks = repo.parent / "hooks"
    hooks.mkdir()
    (hooks / "post-checkout").write_text(f"#!/bin/sh\n{line}\n", encoding="utf-8")
    (hooks / "post-checkout").chmod(0o755)
    _git(repo, "config", "core.hooksPath", str(hooks))


def test_restore_is_verified_when_the_index_is_newer(filtered, lost):
    # Arrange
    _after_checkout(filtered.repo, INDEX_IS_NEWER)
    # Act
    error = lost.error()
    # Assert
    assert error == ""


@pytest.mark.parametrize("line", [FILE_IS_AS_NEW, FILE_IS_CHANGED])
def test_restore_with_an_unknown_file_is_not_verified(filtered, lost, line):
    # Arrange
    _after_checkout(filtered.repo, line)
    # Act
    error = lost.error()
    # Assert
    wanted = [
        "not verified",
        "nothing was deleted",
        str(lost.worktree / "word.swap"),
        "without running filter 'swap'",
        f"`git -C {lost.worktree} status`",
        f"`sac agents restore-worktree filter-test --expected-tip {lost.tip}`",
    ]
    assert [part for part in wanted if part not in error] == []


def test_restore_that_is_not_verified_keeps_the_folder(filtered, lost):
    # Arrange
    _after_checkout(filtered.repo, FILE_IS_CHANGED)
    # Act
    lost.error()
    # Assert
    assert (lost.worktree / "word.swap").read_text(encoding="utf-8") == "Jello\n"


def test_way_out_after_a_restore_ends_in_a_start(filtered, lost):
    # Arrange
    _after_checkout(filtered.repo, FILE_IS_AS_NEW)
    lost.error()
    # Act: what the message says
    _git(lost.worktree, "status")
    approved = lost.error()
    started = _start(filtered)
    # Assert
    assert (approved, started) == ("", "")


@pytest.mark.parametrize(
    "line, named", [(INDEX_IS_NEWER, False), (FILE_IS_AS_NEW, True)]
)
def test_receipt_of_a_present_folder_names_the_unknown_file(
    filtered, lost, line, named
):
    # Arrange
    _after_checkout(filtered.repo, line)
    lost.error()
    # Act
    said = lost.restore()["not_covered"]["cannot_tell"]
    # Assert
    assert ("word.swap" in (said or "")) is named


def test_unknown_file_is_never_read_as_clean(filtered):
    # Arrange: the one change that is seen does not count for this caller
    _touch(filtered.repo / "word.swap")
    (filtered.repo / "new.txt").write_text("x", encoding="utf-8")
    found = open_changes(filtered.repo, timeout_s=10)
    # Act
    # Assert
    with pytest.raises(CannotTell, match="word.swap"):
        found.changes(ignoring=("?? new.txt",))


def test_all_unknown_files_are_named(filtered):
    # Arrange
    _touch(filtered.repo / "word.swap")
    _touch(filtered.repo / "data.big")
    # Act
    error = _start(filtered)
    # Assert
    assert "word.swap" in error and "data.big" in error


# Every combination of driver and state, beside what git says with and without the
# filters. That way the table below is itself checked, not only our answer.


def _stay(repo: Path, name: str) -> None:
    pass


def _touch_it(repo: Path, name: str) -> None:
    _touch(repo / name)


def _put_the_stored_bytes(repo: Path, name: str) -> None:
    """What the index holds, as it is, without the way back through the filter."""
    stored = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "blob", f"HEAD:{name}"],
        check=True,
        capture_output=True,
    ).stdout
    (repo / name).write_bytes(stored)
    _touch(repo / name)


def _change_it(repo: Path, name: str) -> None:
    _other_bytes_of_the_same_size(repo / name)
    _touch(repo / name)


LATER = (1_700_000_100, 1_700_000_100)


def _newest_file(repo: Path, name: str) -> None:
    """Newer than the others, and known to the index with that time."""
    _git(repo, "config", "core.trustCtime", "false")
    os.utime(repo / name, LATER)
    _git(repo, "status")


def _same_marks_as_the_index(repo: Path, name: str) -> None:
    """Only the age of the index can tell that the file may have been written."""
    _newest_file(repo, name)
    os.utime(repo / ".git" / "index", LATER)


def _written_right_after_the_index(repo: Path, name: str) -> None:
    _newest_file(repo, name)
    _other_bytes_of_the_same_size(repo / name)
    os.utime(repo / name, LATER)
    os.utime(repo / ".git" / "index", LATER)


CLEAN, MODIFIED, UNKNOWN = "clean", "modified", "cannot tell"
WITHOUT_A_PROGRAM = [
    # file, state, git, git without filters, sac
    ("plain.none", _stay, CLEAN, CLEAN, CLEAN),
    ("plain.none", _touch_it, CLEAN, CLEAN, CLEAN),
    ("plain.none", _put_the_stored_bytes, CLEAN, CLEAN, CLEAN),
    ("plain.none", _change_it, MODIFIED, MODIFIED, MODIFIED),
    ("plain.none", _same_marks_as_the_index, CLEAN, CLEAN, CLEAN),
    ("plain.none", _written_right_after_the_index, MODIFIED, MODIFIED, MODIFIED),
    ("lines.crlf", _stay, CLEAN, CLEAN, CLEAN),
    ("lines.crlf", _touch_it, CLEAN, CLEAN, CLEAN),
    # Another size than the index knows: git says modified without looking inside.
    ("lines.crlf", _put_the_stored_bytes, MODIFIED, MODIFIED, MODIFIED),
    ("lines.crlf", _change_it, MODIFIED, MODIFIED, MODIFIED),
    ("lines.crlf", _same_marks_as_the_index, CLEAN, CLEAN, CLEAN),
    ("lines.crlf", _written_right_after_the_index, MODIFIED, MODIFIED, MODIFIED),
]
WITH_A_PROGRAM = [
    (name, *row)
    for name in ("word.swap", "data.big")  # the second filter is called lfs
    for row in [
        (_stay, CLEAN, CLEAN, CLEAN),
        (_touch_it, CLEAN, MODIFIED, UNKNOWN),
        (_put_the_stored_bytes, MODIFIED, CLEAN, UNKNOWN),
        (_change_it, MODIFIED, MODIFIED, UNKNOWN),
        (_same_marks_as_the_index, CLEAN, MODIFIED, UNKNOWN),
        (_written_right_after_the_index, MODIFIED, MODIFIED, UNKNOWN),
    ]
]
TABLE = WITHOUT_A_PROGRAM + WITH_A_PROGRAM


@pytest.mark.parametrize("name, state, git, without, sac", TABLE)
def test_answer_for_every_filter_and_file_state(
    filtered, name, state, git, without, sac
):
    # Arrange
    repo = filtered.repo
    state(repo, name)
    filtered.marker.unlink(missing_ok=True)
    # Act
    found = open_changes(repo, timeout_s=10)
    ran = filtered.sac_ran_it()
    # Assert: git itself comes last, because it renews the index
    emptied = read_git(repo, "status", "--porcelain=v1", timeout_s=10).stdout.decode()
    plain = _git(repo, "--no-optional-locks", "status", "--porcelain=v1")
    ours = UNKNOWN if found.unknown else MODIFIED if found.seen else CLEAN
    says = {True: MODIFIED, False: CLEAN}
    assert (says[bool(plain)], says[bool(emptied)], ours, ran) == (
        git,
        without,
        sac,
        False,
    )


@pytest.mark.parametrize(
    "state, expected",
    [(_stay, ("", CLEAN)), (_touch_it, ("M data.big", UNKNOWN))],
)
def test_filter_named_lfs_that_is_not_git_lfs(filtered, tmp_path, state, expected):
    # Arrange: stored is a true LFS pointer to the file, which this filter never makes
    repo = filtered.repo
    data = (repo / "data.big").read_bytes()
    pointer = tmp_path / "pointer"
    pointer.write_text(
        "version https://git-lfs.github.com/spec/v1\n"
        f"oid sha256:{hashlib.sha256(data).hexdigest()}\nsize {len(data)}\n",
        encoding="utf-8",
    )
    blob = _git(repo, "hash-object", "-w", "--no-filters", str(pointer))
    own = _git(repo, "config", "filter.lfs.clean")
    _git(repo, "config", "filter.lfs.clean", f"cat >/dev/null; cat '{pointer}'")
    _git(repo, "update-index", "--cacheinfo", f"100644,{blob},data.big")
    _git(repo, "commit", "-qm", "pointer")
    _git(repo, "status")  # the index learns the times of the file
    _git(repo, "config", "filter.lfs.clean", own)
    state(repo, "data.big")
    # Act
    found = open_changes(repo, timeout_s=10)
    # Assert
    ours = UNKNOWN if found.unknown else MODIFIED if found.seen else CLEAN
    plain = _git(repo, "--no-optional-locks", "status", "--porcelain=v1")
    assert (plain, ours) == expected


def test_start_refuses_stored_bytes_under_another_filter(filtered):
    # Arrange: git without the filter calls this clean, git with it modified
    _put_the_stored_bytes(filtered.repo, "word.swap")
    # Act
    error = _start(filtered)
    # Assert
    assert ("without running filter 'swap'" in error, filtered.sac_ran_it()) == (
        True,
        False,
    )


def test_staged_change_stays_beside_an_unknown_file(filtered):
    # Arrange
    (filtered.repo / "word.swap").write_text("Staged\n", encoding="utf-8")
    _git(filtered.repo, "add", "word.swap")
    filtered.marker.unlink(missing_ok=True)
    _touch(filtered.repo / "word.swap")
    # Act
    found = _look(filtered)
    # Assert
    assert found == (("M  word.swap",), (("word.swap", "swap"),), False)


def test_way_out_works_within_the_second_of_the_index(filtered):
    # Arrange: a fresh file and a fresh index, which git cannot tell apart
    repo = filtered.repo
    (repo / "fresh.swap").write_text("Fresh\n", encoding="utf-8")
    _git(repo, "add", "fresh.swap")
    _git(repo, "commit", "-qm", "fresh")
    os.utime(repo / "fresh.swap")
    now = (repo / "fresh.swap").stat().st_mtime_ns
    while os.stat(repo / ".git" / "index").st_mtime_ns // 10**9 <= now // 10**9:
        _git(repo, "status")  # what the message says, until the second is over
    # Act
    error = _start(filtered)
    # Assert
    assert error == ""


def test_file_outside_the_asked_paths_is_not_judged(filtered):
    # Arrange
    _touch(filtered.repo / "word.swap")
    # Act
    found = open_changes(filtered.repo, "--", ".", ":(exclude)word.swap", timeout_s=10)
    # Assert
    assert (found.seen, found.unknown) == ((), ())
