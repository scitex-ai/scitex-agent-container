"""The open changes of a checkout, without running a filter it names.

``git status`` looks into a file when size or times differ from the index. For a
file with a filter (``filter=NAME`` in ``.gitattributes``) it would run that
program. :mod:`._git_read` empties the filters, so git compares the file as it is on
disk with what it stored, and that answer is wrong in both directions: a file that
is the same is called modified, and one that holds exactly the stored bytes is
called clean although its filter would turn them into something else.

So git decides only about files without such a program. Every other tracked file
is compared with the index here, whatever git says about it:

- As the index knows it (size, times, inode): clean.
- LFS stores a small text with the SHA256 and the size of the file. Both are
  compared with the file itself.
- Any other filter cannot be judged without running it. Such a file is neither
  clean nor modified; it is returned apart, with the name of its filter.

What git converts by itself (line endings, ``ident``) needs no program and is left
to git. A file that somebody marked ``assume-unchanged`` or ``skip-worktree`` is
left to git as well, which takes it for clean.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ._git_read import read_git
from ._worktree_contents import read_file

__all__ = ["OpenChanges", "open_changes"]

#: Exactly what git-lfs writes. One with extensions holds the SHA256 of another
#: form of the file, so it is not taken here and the file counts as unknown.
_POINTER = re.compile(
    rb"version https://git-lfs\.github\.com/spec/v1\n"
    rb"oid sha256:([0-9a-f]{64})\nsize ([0-9]+)\n"
)
_POINTER_LIMIT = 1024
_LFS_START = b"version https://git-lfs"
_REGULAR = ("100644", "100755")
_ENTRY = re.compile(
    rb"(\d{6}) ([0-9a-f]+) (\d)\t([^\0]+)\0"
    rb"  ctime: (\d+):(\d+)\n  mtime: (\d+):(\d+)\n"
    rb"  dev: \d+\tino: (\d+)\n  uid: \d+\tgid: \d+\n"
    rb"  size: (\d+)\tflags: ([0-9a-f]+)\n"
)
#: assume-unchanged, intent-to-add, skip-worktree.
_LEFT_TO_GIT = 0x8000 | 1 << 29 | 1 << 30
_32_BIT = 0xFFFFFFFF
_SECOND = 1_000_000_000


@dataclass(frozen=True)
class OpenChanges:
    """``changes`` as ``git status`` lists them; ``unknown`` as (path, filter)."""

    directory: str
    changes: tuple[str, ...]
    unknown: tuple[tuple[str, str], ...]

    def way_out(self) -> str:
        """What to tell a person about the files that could not be judged."""
        path, name = self.unknown[0]
        more = len(self.unknown) - 1
        return (
            f"cannot tell whether {os.path.join(self.directory, path)} is changed "
            f"without running filter {name!r}"
            + (f" (and {more} more files)" if more else "")
            + ". sac starts no program that a repository names. Run `git -C "
            f"{self.directory} status` yourself: it runs the filter and, when the "
            "file is not changed, notes that in the index. If it still lists the "
            "file, commit it or put it away. Then start again"
        )


@dataclass(frozen=True)
class _Entry:
    """One tracked file as the index knows it. Times as (seconds, nanoseconds)."""

    mode: str
    blob: str
    ctime: tuple[int, int]
    mtime: tuple[int, int]
    inode: int
    size: int


@dataclass(frozen=True)
class _Index:
    """What is needed to see whether a file is as the index knows it."""

    entries: dict[bytes, _Entry]
    written_ns: int
    trust_ctime: bool
    only_minimal: bool
    keeps_mode: bool

    def knows(self, entry: _Entry, found: os.stat_result, *, strictly: bool) -> bool:
        """Whether nobody can have written the file since git last looked into it.

        A file that is not older than the index itself may have been written right
        after the index, within the same tick of the clock. That counts as touched.

        ``strictly``: every mark to the nanosecond. Otherwise git's own measure is
        enough too, which is whole seconds and the settings of the repository. It
        is needed because ``git status`` renews the index only by that measure, so
        a stricter answer could never be settled by its owner.
        """
        ctime = divmod(found.st_ctime_ns, _SECOND)
        mtime = divmod(found.st_mtime_ns, _SECOND)
        if found.st_size & _32_BIT != entry.size:
            return False
        exact = (
            (ctime[0] & _32_BIT, ctime[1]) == entry.ctime
            and (mtime[0] & _32_BIT, mtime[1]) == entry.mtime
            and found.st_ino & _32_BIT == entry.inode
            and found.st_mtime_ns < self.written_ns
        )
        if exact or strictly:
            return exact
        if mtime[0] >= self.written_ns // _SECOND:
            return False
        if mtime[0] & _32_BIT != entry.mtime[0]:
            return False
        if self.only_minimal:
            return True
        if self.trust_ctime and ctime[0] & _32_BIT != entry.ctime[0]:
            return False
        return found.st_ino & _32_BIT == entry.inode


def _setting(top: Path, name: str, timeout_s: float) -> str:
    asked = ("config", "--null", "--get", name)
    found = read_git(top, *asked, timeout_s=timeout_s).stdout
    return os.fsdecode(found.removesuffix(b"\0")).lower()


def _read_index(top: Path, pathspec: tuple[str, ...], timeout_s: float) -> _Index:
    folder = _ask(top, "rev-parse", "--absolute-git-dir", timeout_s=timeout_s)
    path = os.path.join(folder.removesuffix(b"\n"), b"index")
    # Before the list: an index written in between only makes more files touched.
    written = os.lstat(path).st_mtime_ns if os.path.lexists(path) else 0
    asked = ("ls-files", "-z", "--stage", "--debug", "--", *pathspec)
    output = _ask(top, *asked, timeout_s=timeout_s)
    entries, end = {}, 0
    for found in _ENTRY.finditer(output):
        if found.start() != end:
            break
        end = found.end()
        mode, blob, stage, name = found.groups()[:4]
        numbers = [int(number) for number in found.groups()[4:10]]
        if stage == b"0" and not int(found.group(11), 16) & _LEFT_TO_GIT:
            entries[name] = _Entry(
                mode=mode.decode(),
                blob=blob.decode(),
                ctime=(numbers[0], numbers[1]),
                mtime=(numbers[2], numbers[3]),
                inode=numbers[4],
                size=numbers[5],
            )
    if end != len(output):
        raise OSError(f"this version of git lists the index of {top} in another form")
    no = ("false", "no", "off", "0")
    return _Index(
        entries=entries,
        written_ns=written,
        trust_ctime=_setting(top, "core.trustCtime", timeout_s) not in no,
        only_minimal=_setting(top, "core.checkStat", timeout_s) == "minimal",
        keeps_mode=_setting(top, "core.fileMode", timeout_s) not in no,
    )


def _ask(directory: Path, *args: str, timeout_s: float, stdin: bytes = b"") -> bytes:
    result = read_git(directory, *args, timeout_s=timeout_s, stdin=stdin)
    if result.returncode != 0:
        detail = os.fsdecode(result.stderr).strip()
        raise OSError(f"git {args[0]} failed in {directory}: {detail}")
    return result.stdout


def _listed(output: bytes) -> list[tuple[str, bytes]]:
    """Two letters and the path of each entry of ``status -z``."""
    fields = iter(output.split(b"\0"))
    found = []
    for field in fields:
        if field:
            letters = field[:2].decode("ascii")
            found.append((letters, field[3:]))
            if "R" in letters or "C" in letters:
                next(fields)  # the old name
    return found


def _working_filters(top: Path, timeout_s: float) -> set[str]:
    """The filters that have a program for the way into the index."""
    asked = ("config", "--null", "--get-regexp", r"^filter\..*\.(clean|process)$")
    result = read_git(top, *asked, timeout_s=timeout_s)  # exits 1 for none
    last = {}
    for entry in result.stdout.split(b"\0"):
        key, _, value = entry.partition(b"\n")
        last[key] = value
    return {
        os.fsdecode(key).partition(".")[2].rpartition(".")[0]
        for key, value in last.items()
        if value
    }


def _filter_of(
    top: Path, paths: list[bytes], active: set[str], timeout_s: float
) -> dict[bytes, str]:
    asked = ("check-attr", "-z", "--stdin", "filter")
    fields = _ask(
        top, *asked, timeout_s=timeout_s, stdin=b"".join(p + b"\0" for p in paths)
    ).split(b"\0")
    named = {path: os.fsdecode(name) for path, name in zip(fields[::3], fields[2::3])}
    return {path: name for path, name in named.items() if name in active}


def _small_blobs(top: Path, blobs: set[str], timeout_s: float) -> dict[str, bytes]:
    """The content of those objects that are small enough for an LFS pointer."""
    asked = "".join(f"{blob}\n" for blob in sorted(blobs)).encode()
    sizes = _ask(top, "cat-file", "--batch-check", timeout_s=timeout_s, stdin=asked)
    small = [
        line.split()[0]
        for line in sizes.splitlines()
        if line.split()[1] == b"blob" and int(line.split()[2]) <= _POINTER_LIMIT
    ]
    asked = b"".join(blob + b"\n" for blob in small)
    rest = _ask(top, "cat-file", "--batch", timeout_s=timeout_s, stdin=asked)
    found = {}
    while rest:
        about, _, rest = rest.partition(b"\n")
        blob, _, size = about.split()
        found[blob.decode()] = rest[: int(size)]
        rest = rest[int(size) + 1 :]
    return found


def _judge_lfs(path: bytes, stored: bytes | None) -> bool | None:
    """Whether LFS would store something else now; ``None``: cannot tell."""
    size = os.lstat(path).st_size
    if stored is None:
        return True  # a large object, so not a pointer, and LFS only makes those
    if size == len(stored):
        digest, _, _ = read_file(path)
        if digest == hashlib.sha256(stored).digest():
            # LFS passes its own pointers and empty files through as they are.
            # Anything else was stored without it and would become a pointer.
            return bool(stored) and not stored.startswith(_LFS_START)
    if not stored.startswith(_LFS_START):
        return True
    pointer = _POINTER.fullmatch(stored)
    if pointer is None:
        return None
    if size != int(pointer.group(2)):
        return True
    digest, _, _ = read_file(path)
    return digest.hex().encode() != pointer.group(1)


def _judge_filtered(
    top: Path, pathspec: tuple[str, ...], timeout_s: float
) -> dict[bytes, bool | str]:
    """Path -> modified or not, or the name of the filter that would have to run.

    Only regular files that a program converts. One that is gone, is no regular
    file any more or has another mode is a change as git lists it.
    """
    active = _working_filters(top, timeout_s)
    if not active:
        return {}
    names = _ask(top, "ls-files", "-z", "--", *pathspec, timeout_s=timeout_s)
    paths = sorted({name for name in names.split(b"\0") if name})
    filters = _filter_of(top, paths, active, timeout_s)
    if not filters:
        return {}
    index = _read_index(top, pathspec, timeout_s)
    judged: dict[bytes, bool | str] = {}
    touched: dict[bytes, _Entry] = {}
    for path, name in filters.items():
        entry = index.entries.get(path)
        if entry is None or entry.mode not in _REGULAR:
            continue
        try:
            found = os.lstat(os.path.join(os.fsencode(top), path))
        except (FileNotFoundError, NotADirectoryError):
            continue
        executable = "100755" if found.st_mode & 0o100 else "100644"
        if not stat.S_ISREG(found.st_mode):
            continue
        if index.keeps_mode and entry.mode != executable:
            continue
        if index.knows(entry, found, strictly=name == "lfs"):
            judged[path] = False
        elif name != "lfs":
            judged[path] = name
        elif entry.size and found.st_size & _32_BIT != entry.size:
            judged[path] = True  # git says so too, without looking into it
        else:
            touched[path] = entry
    if touched:
        blobs = {entry.blob for entry in touched.values()}
        stored = _small_blobs(top, blobs, timeout_s)
        for path, entry in touched.items():
            full = os.path.join(os.fsencode(top), path)
            differs = _judge_lfs(full, stored.get(entry.blob))
            judged[path] = "lfs" if differs is None else differs
    return judged


def open_changes(directory: Path | str, *args: str, timeout_s: float) -> OpenChanges:
    """``git status ARGS``, with the filtered files judged as described above.

    Raises ``OSError`` or ``subprocess.TimeoutExpired`` when it cannot look.
    """
    directory = Path(directory)
    found = _ask(directory, "rev-parse", "--show-toplevel", timeout_s=timeout_s)
    top = Path(os.fsdecode(found.removesuffix(b"\n")))
    pathspec = args[args.index("--") + 1 :] if "--" in args else ()
    judged = _judge_filtered(top, pathspec, timeout_s)
    asked = ("status", "--porcelain=v1", "-z", *args)
    # ``status -z`` names every path from the top of the checkout.
    listed = _listed(_ask(directory, *asked, timeout_s=timeout_s))
    missed = sorted(judged.keys() - {path for _, path in listed})
    changes = []
    for letters, path in [*listed, *(("  ", path) for path in missed)]:
        # The second letter is about the file on disk; the first one, about what
        # is staged, needs no filter and stays.
        if path in judged and letters[1] in " M":
            letters = letters[0] + ("M" if judged[path] is True else " ")
        if letters != "  ":
            changes.append(f"{letters} {os.fsdecode(path)}")
    return OpenChanges(
        directory=str(directory),
        changes=tuple(changes),
        unknown=tuple(
            (os.fsdecode(path), name)
            for path, name in judged.items()
            if isinstance(name, str)
        ),
    )
