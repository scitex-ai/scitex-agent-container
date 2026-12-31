"""Native activity of many growing rollouts, reading only what is new.

``read_codex_activity`` replays a whole file. Asked again every 30 seconds for
every agent that is most of the work of ``sac listen``, for an answer that a few
new lines decide. :class:`CodexActivityFollower` keeps the reduction of each file
and the place it has reached, and gives the answer the full replay would give.

What is behind that place is read again from the start when the file is another
one, is shorter, has changed without growing, or does not end there as it did.
A change in the middle of a file that has also grown is not noticed; Codex only
appends.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import BinaryIO

from ._codex_activity import (
    MAX_ROLLOUT_BYTES,
    CodexActivityEarly,
    CodexActivityError,
    CodexActivityObservation,
    _checked_observation_time,
    _Reduction,
)

__all__ = ["BYTES_PER_ROUND", "CodexActivityFollower"]

#: For all files together: after a start every history is new. About 3 s of work.
BYTES_PER_ROUND = 256 * 1024 * 1024
_TAIL = 4096
_BUFFER = 256 * 1024
_IDLE_ROUNDS = 10


class _Followed:
    def __init__(self, thread_id: str) -> None:
        self.reduction = _Reduction(thread_id)
        self.offset = 0  # after the last complete record that was taken in
        self.tail = b""  # what stands before ``offset``
        self.size = self.mtime_ns = 0  # of the file at the last look
        self.refused = ""  # why no later record can make this history good
        self.idle = 0

    def is_continued_by(self, stream: BinaryIO, now: os.stat_result) -> bool:
        if now.st_size < self.size:
            return False
        if now.st_size == self.size and now.st_mtime_ns != self.mtime_ns:
            return False
        start = self.offset - len(self.tail)
        return os.pread(stream.fileno(), len(self.tail), start) == self.tail

    def take(self, line: bytes, observed_at: float) -> None:
        try:
            for record in line.decode("utf-8").splitlines(keepends=True):
                self.reduction.add(record, observed_at)
        except CodexActivityEarly:
            raise
        except (CodexActivityError, UnicodeError) as exc:
            self.refused = (
                str(exc)
                if isinstance(exc, CodexActivityError)
                else "native activity source is unavailable"
            )
            raise CodexActivityError(self.refused) from exc
        self.offset += len(line)
        self.tail = (self.tail + line[-_TAIL:])[-_TAIL:]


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
                if before.st_size > MAX_ROLLOUT_BYTES:
                    self._files.pop(key, None)
                    raise CodexActivityError(
                        "native activity source exceeds bounded replay"
                    )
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
        stream.seek(followed.offset)
        while followed.offset < followed.size:
            rest = followed.size - followed.offset
            line = stream.readline(min(rest, max(self._left, 0)))
            self._left -= len(line)
            if line.endswith(b"\n"):
                followed.take(line, observed_at)
            elif len(line) == rest:
                raise CodexActivityError(
                    "native activity source has an incomplete record"
                )
            elif self._left <= 0:
                raise CodexActivityError(
                    "native activity source is still being read; the next round goes on"
                )
            else:
                raise CodexActivityError("native activity source changed during read")
