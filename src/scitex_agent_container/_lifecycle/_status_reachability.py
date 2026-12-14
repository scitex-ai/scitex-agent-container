"""``model_reachability`` for ``sac agents status``: where the harness log lives.

The verdict itself is :func:`scitex_agent_container._model_reachability.model_reachability`;
this module only names the host-side ``$HOME`` candidates of one agent: the
state-dir home (a sealed run's ``<state_dir>/home`` links to the live run's
home) and, for a directory-overlay spec, the overlay's upper home. Status
must never fail on this read, so any error is an ``unknown`` verdict.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .._model_reachability import (
    DEFAULT_GRACE_SECONDS,
    model_reachability,
    unknown,
)

__all__ = ["reachability_block"]


def _homes(config: Any, state_dir: Path | None) -> list[Path]:
    homes: list[Path] = []
    if state_dir is None:
        from ..runtimes._tui_session_support import state_dir_for_config

        state_dir = state_dir_for_config(config)
    homes.append(Path(state_dir) / "home")
    try:
        from ..runtimes._to_home_overlay import resolve_overlay_upper_home

        upper = resolve_overlay_upper_home(config)
    except (
        Exception
    ):  # stx-allow: fallback (an unresolvable overlay only removes one candidate home)
        upper = None
    if upper is not None:
        homes.append(Path(upper))
    return homes


def reachability_block(
    config: Any,
    state_dir: Path | None,
    *,
    grace_seconds: float | None = None,
) -> dict[str, Any]:
    """The ``model_reachability`` status block for ``config`` (never raises)."""
    if config is None:
        return unknown("agent spec could not be loaded")
    grace = DEFAULT_GRACE_SECONDS if grace_seconds is None else float(grace_seconds)
    try:
        return model_reachability(
            getattr(config, "harness", None),
            _homes(config, state_dir),
            grace_seconds=grace,
        )
    except Exception as exc:  # stx-allow: fallback (a status read reports UNKNOWN with the reason, never crashes)
        return unknown(f"reachability read failed ({type(exc).__name__})")
