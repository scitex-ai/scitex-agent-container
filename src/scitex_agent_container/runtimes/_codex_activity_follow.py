"""Native activity of many growing rollouts, reading only what is new.

``read_codex_activity`` replays a whole file. Asked again every 30 seconds for
every agent that is most of the work of ``sac listen``, for an answer that a few
new lines decide. :class:`CodexActivityFollower` keeps the reduction of each file
and the place it has reached, and gives the answer the full replay would give.

The full replay refuses a file of more than 64 MiB, because it would read all of
it each time. This reader does not: such a file costs that once. Only a single
record may not be longer.

A file is read again from its start when it is another one, is shorter, has changed
without growing, or when what was read of it is no longer what it was. For the last
a sum of each block is kept. Every look compares two of them: the unfinished last
one, and one of the others in turn. So

- a change that moves what follows it is noticed at the next look;
- a change of the same length is noticed at the next look in the last block, and in
  a file of up to two blocks (512 KiB); elsewhere after at most as many looks as the
  file has blocks (100 MB: 400 looks, 3.3 hours). Until then the old totals stay;
- only a change that keeps the CRC-32 of its block is never noticed.

A record that made the history unusable is part of these sums too, and the block
where it begins is compared at every look: a mended history is read anew.

Codex only appends, so none of this happens in its ordinary work.
"""

from __future__ import annotations

import os
import zlib
from pathlib import Path
from typing import BinaryIO

from ._codex_activity import (
    CodexActivityEarly,
    CodexActivityError,
    CodexActivityObservation,
    _checked_observation_time,
    _Reduction,
)

__all__ = ["BYTES_PER_ROUND", "CodexActivityFollower", "CodexActivityUnfinished"]

#: For all files together: after a start every history is new. About 3 s of work.
#: The comparison of what was read before comes on top, up to 512 KiB for a file
#: (768 KiB for a refused one).
BYTES_PER_ROUND = 256 * 1024 * 1024
MAX_RECORD_BYTES = 64 * 1024 * 1024
_BLOCK = 256 * 1024
_BUFFER = 256 * 1024
_IDLE_ROUNDS = 10


class CodexActivityUnfinished(CodexActivityError):
    """The bound of this round was reached. ``alone``: by this file alone."""

    def __init__(self, alone: bool) -> None:
        super().__init__(
            "native activity source is still being read; the next round goes on"
        )
        self.alone = alone


class _Followed:
    def __init__(self, thread_id: str) -> None:
        self.reduction = _Reduction(thread_id)
        self.offset = 0  # after the last complete record that was taken in
        self.sums: list[int] = []  # of the full blocks before ``offset``
        self.last_sum = self.last_size = 0  # of the unfinished block after them
        self.turn = 0  # which full block is compared next
        self.size = self.mtime_ns = 0  # of the file at the last look
        self.refused = ""  # why no later record can make this history good
        self.refused_block = 0  # where the record begins that says so
        self.idle = 0

    def is_continued_by(self, stream: BinaryIO, now: os.stat_result) -> bool:
        if now.st_size < self.size:
            return False
        if now.st_size == self.size and now.st_mtime_ns != self.mtime_ns:
            return False
        fd = stream.fileno()
        last = os.pread(fd, self.last_size, len(self.sums) * _BLOCK)
        if len(last) != self.last_size or zlib.crc32(last) != self.last_sum:
            return False
        if not self.sums:
            return True
        self.turn = (self.turn + 1) % len(self.sums)
        looked_at = {self.turn}
        if self.refused and self.refused_block < len(self.sums):
            looked_at.add(self.refused_block)
        return all(
            zlib.crc32(os.pread(fd, _BLOCK, block * _BLOCK)) == self.sums[block]
            for block in looked_at
        )

    def refuse(self, line: bytes, reason: str) -> None:
        self.refused = reason
        self.refused_block = len(self.sums)
        self._add_to_sums(line)

    def take(self, line: bytes, observed_at: float) -> None:
        try:
            self.reduction.add(line.decode("utf-8"), observed_at)
        except CodexActivityEarly:
            raise
        except (CodexActivityError, UnicodeError) as exc:
            self.refuse(
                line,
                str(exc)
                if isinstance(exc, CodexActivityError)
                else "native activity source is unavailable",
            )
            raise CodexActivityError(self.refused) from exc
        self.offset += len(line)
        self._add_to_sums(line)

    def _add_to_sums(self, line: bytes) -> None:
        rest = memoryview(line)
        while rest:
            part = rest[: _BLOCK - self.last_size]
            rest = rest[len(part) :]
            self.last_sum = zlib.crc32(part, self.last_sum)
            self.last_size += len(part)
            if self.last_size == _BLOCK:
                self.sums.append(self.last_sum)
                self.last_sum = self.last_size = 0


class CodexActivityFollower:
    """:meth:`read` in the place of ``read_codex_activity``. For one thread."""

    def __init__(self, bytes_per_round: int = BYTES_PER_ROUND) -> None:
        self._bytes_per_round = self._left = bytes_per_round
        self._files: dict[tuple, _Followed] = {}

    def start_round(self) -> None:
        """Everything may be asked for once more; forget what nobody asks for."""
        self._left = self._bytes_per_round
        for key, followed in list(self._files.items()):
            followed.idle += 1
            if followed.idle > _IDLE_ROUNDS:
                del self._files[key]

    def read(
        self,
        path: Path,
        *,
        expected_thread_id: str,
        observed_at: float,
        expected_file_identity: tuple[int, int],
    ) -> CodexActivityObservation:
        observed_at = _checked_observation_time(observed_at)
        key = (expected_file_identity, expected_thread_id)
        try:
            with Path(path).open("rb", buffering=_BUFFER) as stream:
                before = os.fstat(stream.fileno())
                if (before.st_dev, before.st_ino) != expected_file_identity:
                    raise CodexActivityError("native activity source identity changed")
                followed = self._files.get(key)
                if followed is None or not followed.is_continued_by(stream, before):
                    followed = self._files[key] = _Followed(expected_thread_id)
                followed.idle = 0
                followed.size, followed.mtime_ns = before.st_size, before.st_mtime_ns
                self._catch_up(followed, stream, observed_at)
                result = followed.reduction.observation(observed_at)
                after = os.fstat(stream.fileno())
            current = Path(path).stat()
        except OSError as exc:
            raise CodexActivityError("native activity source is unavailable") from exc
        snapshot = (before.st_size, before.st_mtime_ns)
        if (
            snapshot != (after.st_size, after.st_mtime_ns)
            or snapshot != (current.st_size, current.st_mtime_ns)
            or (current.st_dev, current.st_ino) != expected_file_identity
        ):
            raise CodexActivityError(
                "native activity source changed during observation"
            )
        return result

    def _catch_up(
        self, followed: _Followed, stream: BinaryIO, observed_at: float
    ) -> None:
        """Take in the new records, up to the size of the last look."""
        if followed.refused:
            raise CodexActivityError(followed.refused)
        alone = self._left == self._bytes_per_round
        stream.seek(followed.offset)
        while followed.offset < followed.size:
            rest = followed.size - followed.offset
            line = stream.readline(min(rest, max(self._left, 0), MAX_RECORD_BYTES))
            self._left -= len(line)
            if line.endswith(b"\n"):
                followed.take(line, observed_at)
            elif len(line) == rest:
                raise CodexActivityError(
                    "native activity source has an incomplete record"
                )
            elif len(line) == MAX_RECORD_BYTES:
                followed.refuse(line, "native activity source has an endless record")
                raise CodexActivityError(followed.refused)
            elif self._left <= 0:
                raise CodexActivityUnfinished(alone)
            else:
                raise CodexActivityError("native activity source changed during read")
