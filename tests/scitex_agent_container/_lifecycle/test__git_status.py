"""Filtered files are judged without running their filter. Real git, real filters.

git-lfs is not needed: the stand-in below is a real filter program that writes
the same pointers. It notes every run in a file, so a test can show that only the
preparation ran it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterator, NamedTuple

import pytest

from scitex_agent_container._lifecycle._git_status import open_changes
from scitex_agent_container._lifecycle._worktree_policy import (
    WorktreePolicyError,
    enforce_task_worktree_policy,
)
from scitex_agent_container._lifecycle._worktree_restore import (
    restore_owned_task_worktree,
)
from scitex_agent_container.config import AgentConfig

PROGRAM = """#!{python}
import hashlib, pathlib, sys
store, marker = pathlib.Path({store!r}), pathlib.Path({marker!r})
marker.write_text("started")
data = sys.stdin.buffer.read()
how = sys.argv[1]
if how == "lfs-clean":
    name = hashlib.sha256(data).hexdigest()
    (store / name).write_bytes(data)
    text = "version https://git-lfs.github.com/spec/v1\\n"
    data = (text + f"oid sha256:{{name}}\\nsize {{len(data)}}\\n").encode()
elif how == "lfs-smudge":
    data = (store / data.split(b"sha256:")[1][:64].decode()).read_bytes()
else:  # its own opposite
    data = data.swapcase()
sys.stdout.buffer.write(data)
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
    """A repository with an LFS file, one of another filter and plain ones."""
    repo, store, marker = tmp_path / "repo", tmp_path / "store", tmp_path / "RAN"
    store.mkdir()
    repo.mkdir()
    program = tmp_path / "filter"
    program.write_text(
        PROGRAM.format(python=sys.executable, store=str(store), marker=str(marker)),
        encoding="utf-8",
    )
    program.chmod(0o755)
    _git(repo, "init", "-q", "-b", "develop")
    for name, value in [
        ("user.name", "Test"),
        ("user.email", "test@example.com"),
        ("commit.gpgsign", "false"),
        ("filter.lfs.clean", f"{program} lfs-clean"),
        ("filter.lfs.smudge", f"{program} lfs-smudge"),
        ("filter.lfs.required", "true"),
        ("filter.swap.clean", f"{program} swap"),
        ("filter.swap.smudge", f"{program} swap"),
    ]:
        _git(repo, "config", name, value)
    (repo / ".gitattributes").write_text(
        "*.big filter=lfs diff=lfs merge=lfs -text\n*.swap filter=swap\n"
        "*.crlf text eol=crlf\n*.id ident\n*.none filter=absent\n",
        encoding="utf-8",
    )
    (repo / "data.big").write_bytes(b"\x00large\r\n" * 1000)
    (repo / "word.swap").write_text("Hello\n", encoding="utf-8")
    (repo / "lines.crlf").write_bytes(b"one\r\ntwo\r\n")
    (repo / "stamp.id").write_text("$Id$\n", encoding="utf-8")
    (repo / "plain.none").write_text("plain\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    for name in ("stamp.id", "lines.crlf"):  # now in the form of the checkout
        (repo / name).unlink()
        _git(repo, "checkout", "-q", "--", name)
    key = "SCITEX_AGENT_CONTAINER_RUNTIME_DIR"
    previous = os.environ.get(key)
    os.environ[key] = str(tmp_path / "runtime")
    _settle(repo)
    marker.unlink()
    try:
        yield Filtered(repo, marker)
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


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
    return found.changes, found.unknown, filtered.sac_ran_it()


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


@pytest.mark.parametrize("name", ["data.big", "lines.crlf", "stamp.id", "plain.none"])
def test_touched_file_is_clean(filtered, name):
    # Arrange
    _touch(filtered.repo / name)
    # Act
    found = _look(filtered)
    # Assert
    assert found == ((), (), False)


def test_start_goes_on_with_a_touched_lfs_file(filtered):
    # Arrange
    _touch(filtered.repo / "data.big")
    # Act
    error = _start(filtered)
    # Assert
    assert (error, filtered.sac_ran_it()) == ("", False)


def _other_bytes_of_the_same_size(path: Path) -> None:
    path.write_bytes(path.read_bytes()[:-1] + b"x")


def _longer(path: Path) -> None:
    path.write_bytes(path.read_bytes() + b"x")


def _empty(path: Path) -> None:
    path.write_bytes(b"")


@pytest.mark.parametrize("change", [_other_bytes_of_the_same_size, _longer, _empty])
def test_changed_lfs_file_is_modified(filtered, change):
    # Arrange
    change(filtered.repo / "data.big")
    # Act
    found = _look(filtered)
    # Assert
    assert found == ((" M data.big",), (), False)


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


def test_deleted_lfs_file_is_a_change(filtered):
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


def test_pointer_with_an_extension_is_unknown(filtered):
    # Arrange: its SHA256 is that of another form of the file
    repo = filtered.repo
    text = _git(repo, "cat-file", "blob", "HEAD:data.big").splitlines()
    text.insert(1, f"ext-0-other sha256:{'a' * 64}")
    made = subprocess.run(
        ["git", "-C", str(repo), "hash-object", "-w", "--stdin"],
        input="\n".join(text) + "\n",
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    _git(repo, "update-index", "--cacheinfo", f"100644,{made},data.big")
    _git(repo, "commit", "-qm", "extension")
    filtered.marker.unlink(missing_ok=True)
    # Act
    found = _look(filtered)
    # Assert
    assert found == ((), (("data.big", "lfs"),), False)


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
    path = repo / ":(top) b\n\u00e9*.big"
    path.write_bytes(b"odd")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "odd")
    _settle(repo)
    filtered.marker.unlink(missing_ok=True)
    _touch(path)
    # Act
    found = _look(filtered)
    # Assert
    assert found == ((), (), False)


def test_restore_of_a_lost_worktree_accepts_its_fresh_filtered_files(filtered):
    # Arrange: git has just written them, so their times prove nothing yet
    config = AgentConfig(name="filter-test", workdir=str(filtered.repo))
    enforce_task_worktree_policy(config)
    plan = config._worktree_plan
    config.workdir = str(filtered.repo)
    _git(filtered.repo, "worktree", "remove", plan.resolved_workdir)
    tip = _git(filtered.repo, "rev-parse", plan.branch)
    seen = restore_owned_task_worktree(config, expected_tip=tip)
    # Act
    done = restore_owned_task_worktree(
        config, expected_tip=tip, apply=True, receipt_sha256=seen["receipt_sha256"]
    )
    # Assert
    assert done["verified"] is True


@pytest.mark.skipif(shutil.which("git-lfs") is None, reason="git-lfs not installed")
@pytest.mark.parametrize("change, expected", [(_touch, ()), (_longer, (" M a.bin",))])
def test_file_of_the_real_git_lfs(tmp_path, change, expected):
    # Arrange
    repo = tmp_path / "real"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "develop")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "lfs", "install", "--local")
    _git(repo, "lfs", "track", "*.bin")
    (repo / "a.bin").write_bytes(b"\x00" * 5000)
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    _settle(repo)
    # Act
    change(repo / "a.bin")
    # Assert
    assert open_changes(repo, timeout_s=10).changes == expected
