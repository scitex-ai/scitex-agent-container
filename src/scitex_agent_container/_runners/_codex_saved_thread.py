"""Which saved Codex conversation a starting agent continues.

The runner keeps the latest conversation id in ``<state_dir>/session_id``, the
marker every harness uses. That file may name a conversation Codex does not
have: an agent switched over from Claude still carries Claude's id. So the id
counts only when Codex has a saved conversation for it under ``$CODEX_HOME``.

A deliberate fresh start removes the marker, and then nothing is resumed.
"""

from __future__ import annotations

import os
from pathlib import Path

import scitex_logging as slogging

from ._session_state import read_session_id, write_session_id

logger = slogging.getLogger(__name__)

__all__ = ["remember_thread", "thread_to_resume"]


def thread_to_resume(state_dir: Path) -> str | None:
    """The id of the conversation to continue, or ``None`` to start one."""
    thread_id = read_session_id(state_dir)
    if not thread_id:
        return None
    if _codex_has(thread_id):
        return thread_id
    logger.warning(
        "session marker %s names no saved Codex conversation (written by another "
        "harness, or its file is gone); starting a new conversation",
        thread_id,
    )
    return None


def remember_thread(state_dir: Path, thread_id: str | None) -> None:
    """Record the conversation of a finished turn for the next start."""
    if thread_id and thread_id != read_session_id(state_dir):
        write_session_id(state_dir, thread_id)


def _codex_has(thread_id: str) -> bool:
    home = Path(os.environ.get("CODEX_HOME", "").strip() or Path.home() / ".codex")
    # Codex names the file rollout-<time>-<id>.jsonl, in folders by date.
    names = (path.name for path in (home / "sessions").rglob("rollout-*.jsonl"))
    return any(name.endswith(f"-{thread_id}.jsonl") for name in names)
