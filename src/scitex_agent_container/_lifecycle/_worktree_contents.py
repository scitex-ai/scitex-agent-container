"""One hash over what a checkout holds: HEAD, the index and every file by content.

A person approves a checkout after looking at it, so the approval has to fail when
anything in it changed since. Git's own comparison is not enough for that: it
trusts sizes and times, skips files marked ``assume-unchanged``, and names an
untracked repository without looking inside. So every file that git tracks or
would show as untracked is read here, at any size, in pieces. A link counts by
its target and is never followed.

Ignored files are counted, not read.
"""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

__all__ = ["CheckoutContents", "ContentsError", "read_contents"]

_PIECE = 1 << 20
_GIT_TIMEOUT_S = 600


class ContentsError(RuntimeError):
    """The checkout could not be read completely, so nothing can be said of it."""


@dataclass(frozen=True)
class CheckoutContents:
    sha256: str
    files: int
    size: int
    ignored: int


def _git(directory: Path, *args: str) -> bytes:
    # No fsmonitor: a nested repository must not choose a program to run here.
    command = ["git", "--no-optional-locks", "-C", str(directory)]
    try:
        result = subprocess.run(
            [*command, "-c", "core.fsmonitor=false", *args],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=_GIT_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ContentsError(f"git {args[0]} failed in {directory}: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.decode(errors="replace").strip()
        raise ContentsError(f"git {args[0]} failed in {directory}: {detail}")
    return result.stdout


def _names(directory: Path, *args: str) -> list[bytes]:
    found = _git(directory, "ls-files", "-z", *args).split(b"\0")
    return sorted({name for name in found if name})


class _Reader:
    def __init__(self) -> None:
        self.hash = hashlib.sha256()
        self.files = 0
        self.size = 0
        self.ignored = 0

    def add(self, *fields: bytes) -> None:
        """Each field with its length, so that no two lists read the same."""
        for field in fields:
            self.hash.update(b"%d:" % len(field))
            self.hash.update(field)

    def checkout(self, root: Path, skip: frozenset[bytes]) -> None:
        # "HEAD" comes back as it is from a repository without a commit.
        head = _git(root, "rev-parse", "--revs-only", "HEAD")
        self.add(b"head", head.strip(), b"index")
        # Mode, blob and stage of every entry, then the flags that hide changes.
        self.add(_git(root, "ls-files", "-z", "--stage"))
        self.add(_git(root, "ls-files", "-z", "-v"))
        real_folders: dict[bytes, bool] = {b"": True}
        for kind, names in (
            (b"tracked", _names(root, "--cached")),
            (b"untracked", _names(root, "--others", "--exclude-standard")),
        ):
            for name in names:
                if name not in skip:
                    self.add(kind, name)
                    self.entry(root, name, real_folders)
        ignored = _names(root, "--others", "--ignored", "--exclude-standard")
        self.ignored += sum(name not in skip for name in ignored)

    def entry(self, root: Path, name: bytes, real_folders: dict[bytes, bool]) -> None:
        name = name.rstrip(b"/")
        path = os.path.join(os.fsencode(root), name)
        if not _below_real_folders(os.fsencode(root), name, real_folders):
            self.add(b"missing")  # a link stands where a folder was
            return
        try:
            status = os.lstat(path)
        except (FileNotFoundError, NotADirectoryError):
            self.add(b"missing")
            return
        self.add(b"%o" % status.st_mode)
        if stat.S_ISLNK(status.st_mode):
            self.files += 1
            self.add(os.readlink(path))
        elif stat.S_ISREG(status.st_mode):
            self.file(path)
        elif stat.S_ISDIR(status.st_mode):
            # A submodule or an untracked repository. Without `.git` it is an
            # empty place for a submodule, or git lists the files in it itself.
            if os.path.lexists(os.path.join(path, b".git")):
                self.checkout(Path(os.fsdecode(path)), frozenset())
        # Anything else (a pipe, a socket) has no content; its mode names it.

    def file(self, path: bytes) -> None:
        content = hashlib.sha256()
        size = 0
        with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
            before = os.fstat(stream.fileno())
            while piece := stream.read(_PIECE):
                content.update(piece)
                size += len(piece)
            after = os.fstat(stream.fileno())
        if (before.st_ctime_ns, before.st_size) != (after.st_ctime_ns, size):
            raise ContentsError(
                f"{os.fsdecode(path)} was written while it was read; stop what "
                "writes there, then try again"
            )
        self.files += 1
        self.size += size
        self.add(b"%d" % size, content.digest())


def _below_real_folders(root: bytes, name: bytes, known: dict[bytes, bool]) -> bool:
    parent = os.path.dirname(name)
    if parent not in known:
        known[parent] = _below_real_folders(root, parent, known) and not os.path.islink(
            os.path.join(root, parent)
        )
    return known[parent]


def read_contents(worktree: Path, *, skip: tuple[str, ...] = ()) -> CheckoutContents:
    """Read the whole checkout. ``skip`` names files that the caller covers."""
    reader = _Reader()
    try:
        reader.checkout(worktree, frozenset(os.fsencode(name) for name in skip))
    except OSError as exc:
        raise ContentsError(f"cannot read {worktree} completely: {exc}") from exc
    return CheckoutContents(
        sha256=reader.hash.hexdigest(),
        files=reader.files,
        size=reader.size,
        ignored=reader.ignored,
    )
