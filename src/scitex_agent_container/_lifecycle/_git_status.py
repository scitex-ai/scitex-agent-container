"""The open changes of a checkout, without running a filter it names.

``git status`` looks into a file when its times differ from the index. For a file
with a filter (``filter=NAME`` in ``.gitattributes``) it would run that program.
:mod:`._git_read` empties the filters, so git compares the file as it is on disk
with what it stored, and calls every such file modified. Here those are judged:

- LFS stores a small text with the SHA256 and the size of the file. Both are
  compared with the file itself.
- Any other filter cannot be judged without running it. Such a file is neither
  clean nor modified; it is returned apart, with the name of its filter.

What git converts by itself (line endings, ``ident``) needs no program and is left
to git.
"""

from __future__ import annotations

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


def _filter_of(top: Path, paths: list[bytes], timeout_s: float) -> dict[bytes, str]:
    active = _working_filters(top, timeout_s)
    if not active:
        return {}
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
    """Whether the file differs from what LFS stored; ``None``: cannot tell."""
    if stored is None or not stored.startswith(_LFS_START):
        # Stored without LFS, and git has found the bytes to be different.
        return True
    pointer = _POINTER.fullmatch(stored)
    if pointer is None:
        return None
    if os.lstat(path).st_size != int(pointer.group(2)):
        return True
    digest, _, _ = read_file(path)
    return digest.hex().encode() != pointer.group(1)


def open_changes(directory: Path | str, *args: str, timeout_s: float) -> OpenChanges:
    """``git status ARGS``, with the filtered files judged as described above.

    Raises ``OSError`` or ``subprocess.TimeoutExpired`` when it cannot look.
    """
    directory = Path(directory)
    ask = {"timeout_s": timeout_s}
    listed = _listed(_ask(directory, "status", "--porcelain=v1", "-z", *args, **ask))
    doubtful = [path for letters, path in listed if letters == " M"]
    unchanged: set[bytes] = set()
    unknown: dict[bytes, str] = {}
    if doubtful:
        # ``status -z`` names every path from the top of the checkout.
        found = _ask(directory, "rev-parse", "--show-toplevel", **ask)
        top = Path(os.fsdecode(found.removesuffix(b"\n")))
        filters = _filter_of(top, doubtful, timeout_s)
        index = {}
        if filters:
            for entry in _ask(top, "ls-files", "-z", "--stage", **ask).split(b"\0"):
                about, _, path = entry.partition(b"\t")
                if path in filters:
                    mode, blob, _stage = about.decode().split(" ")
                    index[path] = (mode, blob)
        keeps_mode = (
            read_git(top, "config", "--null", "--bool", "--get", "core.fileMode", **ask)
        ).stdout != b"false\0"
        lfs = {index[path][1] for path, name in filters.items() if name == "lfs"}
        stored = _small_blobs(top, lfs, timeout_s) if lfs else {}
        for path, name in filters.items():
            mode, blob = index[path]
            full = os.path.join(os.fsencode(top), path)
            status = os.lstat(full)
            executable = "100755" if status.st_mode & 0o100 else "100644"
            # No filter for links and submodules; a new mode is a change as it is.
            if mode not in _REGULAR or not stat.S_ISREG(status.st_mode):
                continue
            if keeps_mode and mode != executable:
                continue
            differs = _judge_lfs(full, stored.get(blob)) if name == "lfs" else None
            if differs is None:
                unknown[path] = name
            elif not differs:
                unchanged.add(path)
    return OpenChanges(
        directory=str(directory),
        changes=tuple(
            f"{letters} {os.fsdecode(path)}"
            for letters, path in listed
            if path not in unchanged and path not in unknown
        ),
        unknown=tuple((os.fsdecode(path), name) for path, name in unknown.items()),
    )
