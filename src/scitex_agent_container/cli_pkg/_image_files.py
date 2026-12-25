"""Read every file of an image without running anything of it.

A ``.sif`` is read with ``unsquashfs`` as one stream: no root rights, nothing
unpacked on disk, and files that only root may read are read too (a user who
gets the image can do the same). A folder (sandbox) is read in place.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

CHUNK = 8 * 1024 * 1024
_DATA_FOLLOWS = b"# START OF DATA - DO NOT MODIFY\n"
_SQUASHFS_PART = re.compile(r"\|(\d+)-\d+\s*\|FS \(Squashfs/")


class ImageUnreadable(RuntimeError):
    """The image, or a part of it, could not be read; the text says why."""


@dataclass(frozen=True)
class Entry:
    """A folder (``chunks`` is None) or a regular file with its content."""

    path: str
    size: int = 0
    chunks: Iterator[bytes] | None = None


def read_image(image: Path) -> Iterator[Entry]:
    """Every folder and regular file of *image*, read to the end.

    Take the chunks of a file before asking for the next entry; what is left
    of them is skipped. Raises :class:`ImageUnreadable` rather than leaving
    something out.
    """
    if image.is_dir():
        return _read_folder(image)
    return _read_sif(image)


# ---------------------------------------------------------------------------
# .sif
# ---------------------------------------------------------------------------
def _squashfs_offset(image: Path) -> int:
    with image.open("rb") as handle:
        if handle.read(4) == b"hsqs":
            return 0
    try:
        done = subprocess.run(
            ["apptainer", "sif", "list", str(image)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ImageUnreadable(f"apptainer sif list: {exc}") from exc
    found = _SQUASHFS_PART.search(done.stdout)
    if done.returncode != 0 or not found:
        why = done.stderr.strip()[-300:] or "no squashfs partition"
        raise ImageUnreadable(f"{image} is not an image apptainer can list: {why}")
    return int(found.group(1))


def _read_sif(image: Path) -> Iterator[Entry]:
    offset = _squashfs_offset(image)
    with image.open("rb") as handle:  # the recipe and the labels
        yield Entry("(image header)", offset, _take(handle, offset, "the header"))
    yield from _read_squashfs(image, offset)


def _unescape(name: bytes) -> str:
    plain = re.sub(rb"\\(.)", rb"\1", name, flags=re.DOTALL)
    return "/" + os.fsdecode(plain).lstrip("/")


def _definitions(stream: BinaryIO) -> Iterator[tuple[str, bytes, list[bytes]]]:
    """``(path, type, fields)`` of the text part that comes before the data."""
    line = b""
    for part in stream:
        if not line and part == _DATA_FOLLOWS:
            stream.readline()  # one more line with only a #
            return
        line += part
        # A newline inside a file name is written as backslash + newline.
        if re.search(rb"(?<!\\)(\\\\)*\\\n$", line):
            continue
        if not line.startswith(b"#"):
            match = re.match(rb"((?:\\.|[^\\ ])+) (\w) (.*)\n", line, re.DOTALL)
            if not match:
                raise ImageUnreadable("unsquashfs wrote a line of unknown form")
            yield _unescape(match[1]), match[2], match[3].split(b" ")
        line = b""
    raise ImageUnreadable("unsquashfs stopped before the contents")


def _take(stream: BinaryIO, size: int, path: str) -> Iterator[bytes]:
    while size:
        chunk = stream.read(min(size, CHUNK))
        if not chunk:
            raise ImageUnreadable(f"the image ends inside {path}")
        size -= len(chunk)
        yield chunk


def _read_squashfs(image: Path, offset: int) -> Iterator[Entry]:
    with tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(
                # unsquashfs 4.6.1 crashes when it writes extended attributes.
                ["unsquashfs", "-no-xattrs", "-pf", "-", "-o", str(offset), str(image)],
                stdout=subprocess.PIPE,
                stderr=errors,
                bufsize=CHUNK,
            )
        except OSError as exc:
            raise ImageUnreadable(f"unsquashfs: {exc}") from exc
        with process:
            try:
                yield from _entries(process.stdout)
                rest = process.stdout.read(1)
            except BaseException:
                process.kill()
                raise
        if process.returncode != 0 or rest:
            errors.seek(0)
            why = errors.read().decode(errors="replace").strip()[-300:]
            raise ImageUnreadable(
                f"unsquashfs exit status {process.returncode}: {why or 'extra data'}"
            )


def _entries(stream: BinaryIO) -> Iterator[Entry]:
    files = []
    for path, kind, fields in _definitions(stream):
        if kind == b"D":
            yield Entry(path)
        elif kind == b"R":  # time mode uid gid size offset sparse
            files.append((path, int(fields[4]), int(fields[5])))
    position = 0
    for path, size, start in files:
        if start != position:
            raise ImageUnreadable(f"the contents of {path} are not where expected")
        chunks = _take(stream, size, path)
        yield Entry(path, size, chunks)
        for _ in chunks:
            pass
        position += size


# ---------------------------------------------------------------------------
# sandbox
# ---------------------------------------------------------------------------
def _read_folder(root: Path) -> Iterator[Entry]:
    def refuse(error: OSError) -> None:
        raise ImageUnreadable(str(error)) from error

    for top, folders, names in os.walk(root, onerror=refuse):
        inside = os.path.normpath(os.path.join("/", os.path.relpath(top, root)))
        for name in folders:
            if not os.path.islink(os.path.join(top, name)):
                yield Entry(os.path.join(inside, name))
        for name in names:
            path = os.path.join(inside, name)
            try:
                info = os.lstat(os.path.join(top, name))
                if not stat.S_ISREG(info.st_mode):
                    continue
                with open(os.path.join(top, name), "rb") as handle:
                    yield Entry(
                        path, info.st_size, iter(lambda: handle.read(CHUNK), b"")
                    )
            except OSError as exc:
                raise ImageUnreadable(f"{path}: {exc.strerror}") from exc


__all__ = ["CHUNK", "Entry", "ImageUnreadable", "read_image"]
