"""Persisted-session-id reset helper for a fresh-session start.

Extracted from the former monolithic ``lifecycle.py`` (split for the
512-line module limit). ``lifecycle`` re-exports ``_clear_persisted_session_id``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def _runtime_state_dir(name: str) -> Path:
    """Resolve ``<runtime-root>/<name>`` from the env every call.

    Re-reads ``SCITEX_AGENT_CONTAINER_RUNTIME_DIR`` each invocation (via
    the shared ``runtime_base_dir`` resolver) rather than capturing a
    module-level constant at import time, so tests (and callers that flip
    the env var per-process) see the fresh value without monkeypatching.
    """
    from .._runtime_paths import runtime_base_dir

    return runtime_base_dir() / name


def _clear_persisted_session_id(config: Any) -> None:
    """Wipe both session artifacts on a fresh start.

    They are where the runtimes keep them: in the project of a spec that lies
    under ``<project>/.scitex/agent-container/``, else in the home of the user.
    An agent of the same name in the other place is another agent.

    Called from :func:`agent_start` when the session mode of the start is
    ``fresh``, so a stale resume marker can't ambush the next launch (see the
    explanation at the call site).

    Clearing only ``session_id`` was insufficient: the runner's resume
    fallback walks the append-only ``session_id_history`` (see
    ``_session_conversation._resume_candidate``), so a dead uuid left in
    the history was RE-RESUMED on the next start and RE-CRASHED — the
    crash-loop that made ``sac agents restart`` unable to recover a dead
    session (clew/neurovista, 2026-05-24). A fresh start means "clean
    slate", so the history is cleared too (backed up to
    ``session_id_history.dead-<ts>`` first by ``clear_session_history``).

    Loud-by-design: prints a ``[fresh]`` notice for each artifact actually
    removed. Missing files are a no-op (first-ever start). Any other OS
    error is allowed to propagate — the operator wants to know about a
    busted runtime dir, not have it silently swallowed.
    """
    from .._logging import get_logger
    from .._runners._session_state import clear_session_history, clear_session_id
    from ..runtimes._provider_common import project_runtime_root

    logger = get_logger(__name__)
    name = config.name
    root = project_runtime_root(config)
    state_dir = _runtime_state_dir(name) if root is None else root / name
    removed_marker = clear_session_id(state_dir)
    removed_history = clear_session_history(state_dir)
    if removed_marker:
        logger.warning(
            f"[fresh] cleared persisted session_id for {name!r} "
            f"({state_dir / 'session_id'})"
        )
    if removed_history:
        logger.warning(
            f"[fresh] cleared session_id_history for {name!r} "
            f"(backed up to {state_dir}/session_id_history.dead-*)"
        )
