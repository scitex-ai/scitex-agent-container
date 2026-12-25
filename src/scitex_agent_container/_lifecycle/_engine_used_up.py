"""The engine an agent stays on while its own accounts are used up.

``spec.engine_when_used_up: KEY`` allows sac to continue an agent on another
engine when no account of its own engine can run. That must outlive the one
start that made the change: every later start and restart, whoever asks for it,
has to take the same engine. So sac keeps one small file per agent.

:func:`._engine_select.select_engine_at_start` is the only reader for a start.
An engine that a person names with ``--engine`` ends the stay.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import scitex_logging as slogging

logger = slogging.getLogger(__name__)


@dataclass(frozen=True)
class Stay:
    """``engine`` has been in use for an agent since ``since`` (Unix time)."""

    engine: str
    since: float


def stay_path(name: str) -> Path:
    from .._state.state_paths import runtime_root

    return runtime_root() / "engine-when-used-up" / f"{name}.json"


def begin_stay(name: str, engine: str, *, now: float | None = None) -> None:
    path = stay_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".new")
    since = time.time() if now is None else now
    new.write_text(json.dumps({"engine": engine, "since": since}))
    new.replace(path)


def end_stay(name: str) -> bool:
    """Go back to the engine of the spec; False when the file stays."""
    path = stay_path(name)
    # stx-allow: fallback (reason: this runs beside the start of an agent, which must go on. The error goes to this module's logger on stderr: the terminal, or the systemd journal for a timer run.)
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        logger.error(
            "%s: cannot delete %s (%s), so its next start takes the engine named there",
            name,
            path,
            exc,
        )
        return False
    return True


def read_stay(config: Any) -> Stay | None:
    """The stay of ``config``'s agent; ``None`` = the engine of its spec.

    Never raises. A file that cannot be read must not keep an agent down.
    """
    allowed = str(getattr(config, "engine_when_used_up", "") or "")
    if not allowed:
        return None
    path = stay_path(config.name)
    # stx-allow: fallback (reason: a damaged file must not keep an agent down, so the agent starts on the engine of its spec. The error goes to this module's logger on stderr: the terminal, or the systemd journal for a timer run.)
    try:
        stored = json.loads(path.read_text())
        stay = Stay(str(stored["engine"]), float(stored["since"]))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, KeyError) as exc:
        logger.error(
            "%s: cannot read %s (%s: %s), so sac takes the engine of its spec. "
            "Delete the file, or name an engine with --engine",
            config.name,
            path,
            type(exc).__name__,
            exc,
        )
        return None
    if stay.engine != allowed or allowed not in (config.engines or {}):
        logger.warning(
            "%s: %s names engine %r, which its spec does not allow any more; sac "
            "takes the engine of its spec",
            config.name,
            path,
            stay.engine,
        )
        return None
    return stay


__all__ = ["Stay", "begin_stay", "end_stay", "read_stay", "stay_path"]
