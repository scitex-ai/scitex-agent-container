"""``sac agents start --dry-run`` of a sealed agent that runs in memory."""

from __future__ import annotations

from typing import Any


def show_start(
    config: Any,
    *,
    engine_override: str | None = None,
    session_override: str | None = None,
    resume_id_override: str | None = None,
    check_worktree: bool = True,
) -> bool:
    """Apply what the command line changes, print the command, write nothing."""
    from .._sandbox import admit_sealed_run, no_log_files, show_in_memory_run
    from ._engine_select import select_engine_at_start
    from ._worktree_policy import enforce_task_worktree_policy

    with no_log_files():
        select_engine_at_start(config, engine_override, probe=False, follow_stay=False)
    admit_sealed_run(config)  # again: the engine can bring a login of its own
    if check_worktree:
        enforce_task_worktree_policy(config, provision=False)
    if session_override:
        config.claude.session = session_override
    if resume_id_override is not None:
        config.claude.resume_id = resume_id_override
    return show_in_memory_run(config)
