"""Is the limit message on the screen older than the running session?

A restarted agent shows its old conversation again, with the limit message of
its last account at the end. On 2026-12-23 an agent that had just been
restarted on a free account was therefore restarted once more. The transcript
has the time of the message; tmux has the time the session began.
"""

from __future__ import annotations

import json
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Iterable

__all__ = ["LimitAge", "limit_age", "real_limit_age"]


class LimitAge(str, Enum):
    CURRENT = "current"  # hit by the running session, or not known
    ANSWERED = "answered"  # older, and the agent has gone on since
    UNANSWERED = "unanswered"  # older, and nothing was said to the agent since


def _is_limit(entry: dict) -> bool:
    return bool(entry.get("isApiErrorMessage")) and entry.get("error") == "rate_limit"


def limit_age(lines: Iterable[str], session_began: float) -> LimitAge:
    """Judge the newest limit message among the ``lines`` of a transcript."""
    hit_at: float | None = None
    answered = False
    for line in lines:
        if '"user"' not in line and '"rate_limit"' not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        if _is_limit(entry):
            stamp = str(entry.get("timestamp") or "").replace("Z", "+00:00")
            try:
                hit_at, answered = datetime.fromisoformat(stamp).timestamp(), False
            except ValueError:
                continue
        elif entry.get("type") == "user" and not entry.get("isMeta"):
            answered = True
    if hit_at is None or hit_at >= session_began:
        return LimitAge.CURRENT
    return LimitAge.ANSWERED if answered else LimitAge.UNANSWERED


def _newest_transcript(config: Any) -> Path | None:
    from ..runtimes._apptainer_inner_argv_tui import _candidate_transcript_homes

    found = [
        path
        for home in _candidate_transcript_homes(config)
        for path in (home / ".claude" / "projects").glob("*/*.jsonl")
    ]
    return max(found, key=lambda path: path.stat().st_mtime, default=None)


def real_limit_age(config: Any) -> LimitAge:
    """:func:`limit_age` of a live agent; ``CURRENT`` when it cannot be told.

    Codex does not show an old limit message again and has no such transcript.
    """
    from .._runners._tmux._tmux_probe import list_sessions_created
    from ..runtimes._tui_session_names import agent_of_session

    began = {
        agent_of_session(session): created
        for session, created in (list_sessions_created() or {}).items()
    }.get(config.name)
    transcript = _newest_transcript(config)
    if began is None or transcript is None:
        return LimitAge.CURRENT
    with transcript.open(encoding="utf-8", errors="replace") as lines:
        return limit_age(lines, began)
