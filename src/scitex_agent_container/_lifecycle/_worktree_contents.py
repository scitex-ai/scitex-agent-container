"""One hash over what a checkout holds: HEAD, the index and every file by content.

A person approves a checkout after looking at it, so the approval has to fail when
anything in it changed since. Git's own comparison is not enough for that: it
trusts sizes and times, skips files marked ``assume-unchanged``, and names an
untracked repository without looking inside. So every file that git tracks or
would show as untracked is read here, at any size, in pieces. A link counts by
its target and is never followed.

The index counts as the bytes of its file, and of the shared file behind a split
index, so that nothing git keeps there is left out (how a conflict was resolved,
flags, times). A ``git status`` that writes the index anew therefore gives another
hash for the same files. That is the safe side: one more look.

The open changes are listed from the same reading, by object name. ``git status``
would send changed files through filters, which are programs the repository names.
A file that is stored in another form than it has on disk (LFS, line endings) is
listed as changed for that reason.

Ignored files are counted, not read.
"""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ._git_read import read_git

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
    changes: tuple[str, ...]


def _git(directory: Path, *args: str) -> bytes:
    try:
        result = read_git(directory, *args, timeout_s=_GIT_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ContentsError(f"git {args[0]} failed in {directory}: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.decode(errors="replace").strip()
        raise ContentsError(f"git {args[0]} failed in {directory}: {detail}")
    return result.stdout


def _names(directory: Path, *args: str) -> list[bytes]:
    found = _git(directory, "ls-files", "-z", *args).split(b"\0")
    return sorted({name for name in found if name})


def _staged(directory: Path, head: bytes) -> dict[bytes, str]:
    """Path -> letter for what the index holds differently from HEAD."""
    if not head:
        return {}
    found = _git(
        directory, "diff-index", "--cached", "--name-status", "--no-renames", "-z", "HEAD"
    ).split(b"\0")
    return {path: os.fsdecode(how) for how, path in zip(found[::2], found[1::2])}


class _Reader:
    def __init__(self) -> None:
        self.hash = hashlib.sha256()
        self.files = 0
        self.size = 0
        self.ignored = 0
        self.changes: list[str] = []

    def add(self, *fields: bytes) -> None:
        """Each field with its length, so that no two lists read the same."""
        for field in fields:
            self.hash.update(b"%d:" % len(field))
            self.hash.update(field)

    def checkout(self, root: Path, skip: frozenset[bytes], below: str = "") -> bytes:
        """Read one repository; returns its HEAD commit, empty without one."""
        head = _git(root, "rev-parse", "--revs-only", "HEAD").strip()
        self.add(b"head", head)
        self.index(root)
        staged = _staged(root, head)
        listed: dict[bytes, tuple[bytes, bytes]] = {}
        for entry in _git(root, "ls-files", "-z", "--stage").split(b"\0"):
            if entry:
                about, _, name = entry.partition(b"\t")
                mode, blob, _stage = about.split(b" ")
                listed[name] = (mode, blob)
        real_folders: dict[bytes, bool] = {b"": True}
        for name in sorted({*listed, *staged} - skip):
            shown = below + os.fsdecode(name)
            letter = " "
            if name in listed:
                self.add(b"tracked", name)
                length = len(listed[name][1])
                found = self.entry(root, name, real_folders, shown, length)
                if found != listed[name]:
                    letter = "D" if found is None else "M"
            how = staged.get(name, "A" if not head else " ") + letter
            if how.strip():
                self.changes.append(f"{how} {shown}")
        for name in _names(root, "--others", "--exclude-standard"):
            if name not in skip:
                shown = below + os.fsdecode(name)
                self.changes.append(f"?? {shown}")
                self.add(b"untracked", name)
                self.entry(root, name, real_folders, shown.rstrip("/"), 0)
        ignored = _names(root, "--others", "--ignored", "--exclude-standard")
        self.ignored += sum(name not in skip for name in ignored)
        return head

    def index(self, root: Path) -> None:
        folder = _git(root, "rev-parse", "--absolute-git-dir").removesuffix(b"\n")
        path = os.path.join(folder, b"index")
        if not os.path.lexists(path):
            self.add(b"no index")
            return
        self.add(b"index", self.read(path)[0])
        shared = _git(root, "rev-parse", "--shared-index-path").removesuffix(b"\n")
        if shared:
            path = os.path.join(os.fsencode(root), shared)
            self.add(b"shared index", os.path.basename(path), self.read(path)[0])

    def entry(
        self,
        root: Path,
        name: bytes,
        real_folders: dict[bytes, bool],
        shown: str,
        id_length: int,
    ) -> tuple[bytes, bytes] | None:
        """Add one path. Returns git's mode and name for it, ``None`` if missing."""
        name = name.rstrip(b"/")
        path = os.path.join(os.fsencode(root), name)
        if not _below_real_folders(os.fsencode(root), name, real_folders):
            self.add(b"missing")  # a link stands where a folder was
            return None
        try:
            status = os.lstat(path)
        except (FileNotFoundError, NotADirectoryError):
            self.add(b"missing")
            return None
        self.add(b"%o" % status.st_mode)
        kind = "sha256" if id_length == 64 else "sha1"
        if stat.S_ISLNK(status.st_mode):
            target = os.readlink(path)
            self.files += 1
            self.add(target)
            content = b"blob %d\0%b" % (len(target), target)
            return b"120000", hashlib.new(kind, content).hexdigest().encode()
        if stat.S_ISREG(status.st_mode):
            digest, size, blob = self.read(path, kind)
            self.files += 1
            self.size += size
            self.add(b"%d" % size, digest)
            return b"100755" if status.st_mode & 0o100 else b"100644", blob
        # A submodule or an untracked repository. Without `.git` it is an empty
        # place for a submodule, which is no change.
        if stat.S_ISDIR(status.st_mode):
            if os.path.lexists(os.path.join(path, b".git")):
                inside = Path(os.fsdecode(path))
                return b"160000", self.checkout(inside, frozenset(), shown + "/")
            return None
        return b"", b""  # a pipe or a socket has no content; its mode names it

    def read(self, path: bytes, kind: str = "sha1") -> tuple[bytes, int, bytes]:
        """SHA256 of the file, its size, and the name git gives its content."""
        content = hashlib.sha256()
        size = 0
        with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
            before = os.fstat(stream.fileno())
            blob = hashlib.new(kind, b"blob %d\0" % before.st_size)
            while piece := stream.read(_PIECE):
                content.update(piece)
                blob.update(piece)
                size += len(piece)
            after = os.fstat(stream.fileno())
        if (before.st_ctime_ns, before.st_size) != (after.st_ctime_ns, size):
            raise ContentsError(
                f"{os.fsdecode(path)} was written while it was read; stop what "
                "writes there, then try again"
            )
        return content.digest(), size, blob.hexdigest().encode()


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
        changes=tuple(reader.changes),
    )
