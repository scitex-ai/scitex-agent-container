"""Find the session a conversation went on in after its account changed.

"Copy to ... and continue" (:mod:`.._runners._tmux._account_prompt`) writes the
conversation to a new session with a new id; the old one stays as it was. A
spec that pins ``resume_id`` still names the old one. Resuming that would drop
everything said since the change, so a start follows the copies.

A copy names its source (``forkedFrom``) and has another owner. The second
condition matters: ``/branch`` also writes ``forkedFrom``, and a branch must not
replace the session the spec names.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Iterator

import scitex_logging as slogging

logger = slogging.getLogger(__name__)

__all__ = ["follow_carried_session"]

#: A copy names its source in its first message, right after a few settings.
_HEAD_LINES = 50


def _entries(transcript: Path, limit: int | None = None) -> Iterator[dict]:
    with transcript.open(encoding="utf-8", errors="replace") as lines:
        for number, line in enumerate(lines):
            if limit is not None and number >= limit:
                return
            if '"session-owner"' not in line and '"forkedFrom"' not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                yield entry


def _source_and_owner(transcript: Path) -> tuple[str, str]:
    """The session this one was copied from and its first owner, or ``""``."""
    source = owner = ""
    for entry in _entries(transcript, _HEAD_LINES):
        if entry.get("type") == "session-owner":
            owner = owner or str(entry.get("accountUuid") or "")
        forked = entry.get("forkedFrom")
        if isinstance(forked, dict):
            source = source or str(forked.get("sessionId") or "")
    return source, owner


def _owners(transcript: Path) -> set[str]:
    return {
        str(entry.get("accountUuid"))
        for entry in _entries(transcript)
        if entry.get("type") == "session-owner"
    }


def follow_carried_session(homes: Iterable[Path], session_id: str) -> str:
    """The id of the newest copy of ``session_id``, or ``session_id`` itself."""
    transcripts = [
        path
        for home in homes
        for path in (Path(home) / ".claude" / "projects").glob("*/*.jsonl")
    ]
    transcripts.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    origins = {path: _source_and_owner(path) for path in transcripts}
    current, seen = session_id, {session_id}
    while True:
        old_owners: set[str] = set()
        for path in transcripts:
            if path.stem == current:
                old_owners |= _owners(path)
        copy = next(
            (
                path.stem
                for path, (source, owner) in origins.items()
                if source == current
                and owner
                and old_owners
                and owner not in old_owners
                and path.stem not in seen
            ),
            None,
        )
        if copy is None:
            break
        seen.add(copy)
        current = copy
    if current != session_id:
        logger.info(
            "session %s went on as %s when its Claude account changed",
            session_id,
            current,
        )
    return current
