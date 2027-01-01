"""Every change in a checkout changes its hash. Real repositories, real git."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from scitex_agent_container._lifecycle._worktree_contents import (
    ContentsError,
    read_contents,
)

BIG = 5 * (1 << 20) + 17


def _git(directory: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(directory), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _init(path: Path) -> None:
    path.mkdir()
    _git(path, "init", "-q", "-b", "develop")
    _git(path, "config", "user.name", "Test")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "commit.gpgsign", "false")


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    root = tmp_path / "checkout"
    _init(root)
    (root / ".gitignore").write_text("*.log\n", encoding="utf-8")
    (root / "tracked.txt").write_text("base\n", encoding="utf-8")
    (root / "picture.bin").write_bytes(b"\x00\x01\x02")
    (root / "folder").mkdir()
    (root / "folder" / "inside.txt").write_text("base\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "base")
    (root / "new.txt").write_text("aaaa\n", encoding="utf-8")
    (root / "link").symlink_to("new.txt")
    (root / "big.bin").write_bytes(b"\x00" * BIG)
    (root / "noise.log").write_text("one\n", encoding="utf-8")
    nested = root / "nested"
    _init(nested)
    (nested / "deep.txt").write_text("aaaa\n", encoding="utf-8")
    return root


def _rewrite_in_silence(path: Path, content: bytes) -> None:
    """Same size, same times: what a comparison by size and time misses."""
    before = path.stat()
    if len(content) != before.st_size:
        raise AssertionError("the fixture must keep the size")
    path.write_bytes(content)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def _untracked_same_size_and_time(root: Path) -> None:
    _rewrite_in_silence(root / "new.txt", b"bbbb\n")


def _tracked_same_size_and_time(root: Path) -> None:
    _rewrite_in_silence(root / "tracked.txt", b"BASE\n")


def _tracked_marked_as_unchanged(root: Path) -> None:
    (root / "tracked.txt").write_text("hidden from git status\n", encoding="utf-8")


def _binary(root: Path) -> None:
    (root / "picture.bin").write_bytes(b"\x00\x01\x03")


def _last_byte_of_a_big_file(root: Path) -> None:
    _rewrite_in_silence(root / "big.bin", b"\x00" * (BIG - 1) + b"\x01")


def _only_the_index(root: Path) -> None:
    (root / "tracked.txt").write_text("staged\n", encoding="utf-8")
    _git(root, "add", "tracked.txt")
    (root / "tracked.txt").write_text("base\n", encoding="utf-8")


def _only_a_flag_in_the_index(root: Path) -> None:
    _git(root, "update-index", "--skip-worktree", "picture.bin")


def _link_target(root: Path) -> None:
    (root / "link").unlink()
    (root / "link").symlink_to("tracked.txt")


def _link_becomes_the_file(root: Path) -> None:
    (root / "link").unlink()
    (root / "link").write_bytes((root / "new.txt").read_bytes())


def _mode(root: Path) -> None:
    (root / "new.txt").chmod(0o755)


def _name(root: Path) -> None:
    (root / "new.txt").rename(root / "renamed.txt")


def _deleted(root: Path) -> None:
    (root / "tracked.txt").unlink()


def _folder_becomes_a_link(root: Path) -> None:
    (root / "folder").rename(root.parent / "outside")
    (root / "folder").symlink_to(root.parent / "outside")


def _file_in_a_nested_repository(root: Path) -> None:
    _rewrite_in_silence(root / "nested" / "deep.txt", b"bbbb\n")


def _commit_of_the_same_files(root: Path) -> None:
    _git(root, "commit", "-q", "--allow-empty", "-m", "another")


@pytest.mark.parametrize(
    "change",
    [
        _untracked_same_size_and_time,
        _tracked_same_size_and_time,
        _tracked_marked_as_unchanged,
        _binary,
        _last_byte_of_a_big_file,
        _only_the_index,
        _only_a_flag_in_the_index,
        _link_target,
        _link_becomes_the_file,
        _mode,
        _name,
        _deleted,
        _folder_becomes_a_link,
        _file_in_a_nested_repository,
        _commit_of_the_same_files,
    ],
)
def test_change_gives_another_hash(checkout, change):
    # Arrange
    if change is _tracked_marked_as_unchanged:
        _git(checkout, "update-index", "--assume-unchanged", "tracked.txt")
    before = read_contents(checkout).sha256
    # Act
    change(checkout)
    # Assert
    assert read_contents(checkout).sha256 != before


def test_unchanged_checkout_gives_the_same_result(checkout):
    # Arrange
    before = read_contents(checkout)
    _git(checkout, "status")  # refreshes the times in the index
    # Act
    after = read_contents(checkout)
    # Assert
    assert after == before


def test_target_of_a_link_outside_is_not_read(checkout, tmp_path):
    # Arrange
    outside = tmp_path / "outside.txt"
    outside.write_text("one", encoding="utf-8")
    (checkout / "out").symlink_to(outside)
    before = read_contents(checkout).sha256
    # Act
    outside.write_text("two", encoding="utf-8")
    # Assert
    assert read_contents(checkout).sha256 == before


def test_ignored_files_are_counted_and_not_covered(checkout):
    # Arrange
    before = read_contents(checkout)
    # Act
    (checkout / "noise.log").write_text("two\n", encoding="utf-8")
    (checkout / "more.log").write_text("x\n", encoding="utf-8")
    after = read_contents(checkout)
    # Assert
    assert (before.ignored, after.ignored, after.sha256) == (1, 2, before.sha256)


def test_big_file_is_read_to_the_end(checkout):
    # Arrange
    small = [".gitignore", "tracked.txt", "picture.bin", "new.txt"]
    small += ["folder/inside.txt", "nested/deep.txt"]
    expected = BIG + sum((checkout / name).stat().st_size for name in small)
    # Act
    size = read_contents(checkout).size
    # Assert
    assert size == expected


def test_name_that_is_no_text_is_read(checkout):
    # Arrange
    path = os.fsencode(checkout) + b"/caf\xe9\n.txt"
    with open(path, "wb") as stream:
        stream.write(b"one")
    before = read_contents(checkout).sha256
    # Act
    with open(path, "wb") as stream:
        stream.write(b"two")
    # Assert
    assert read_contents(checkout).sha256 != before


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
def test_unreadable_file_is_an_error_and_not_skipped(checkout):
    # Arrange
    (checkout / "new.txt").chmod(0)
    # Act
    # Assert
    with pytest.raises(ContentsError, match="completely"):
        read_contents(checkout)
