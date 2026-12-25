"""Tell a person, once, about agents that stand still at their limit.

The event log keeps the facts, but nobody reads it at night. A job can name a
command (``--alarm-command``). It gets the agents that have newly come to a
standstill as JSON on its standard input::

    [{"name": "writer", "verdict": "NO-FREE-ACCOUNT", "reason": "...", "detail": "..."}]

An agent is told about once. When it works again it may be told about anew. A
command that fails counts as not told, so the next pass tries again.
"""

from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path
from typing import Any, Callable, Iterable

import scitex_logging as slogging

from ._rule import Verdict

logger = slogging.getLogger(__name__)

__all__ = ["STUCK", "run_alarm", "tell_once", "told_path"]

#: sac cannot get these going by itself.
STUCK = (
    Verdict.NO_FREE_ACCOUNT,
    Verdict.ONE_ACCOUNT,
    Verdict.FAILED,
    Verdict.OVER_BUDGET,
)
#: These say nothing new: too early, or the terminal could not be read.
_UNDECIDED = (
    Verdict.COOLING_DOWN,
    Verdict.CAPPED,
    Verdict.UNREADABLE,
    Verdict.BUDGET_UNKNOWN,
)
_TIMEOUT_S = 120


def told_path() -> Path:
    from .._state.state_paths import runtime_root

    return runtime_root() / "limit-alarm-told.json"


def run_alarm(command: str, text: str) -> None:
    """Run ``command`` with ``text`` on its standard input; raise when it fails."""
    subprocess.run(
        shlex.split(command), input=text, text=True, timeout=_TIMEOUT_S, check=True
    )


def _read(state_file: Path) -> set[str]:
    """Names already told about; an unreadable file means at most one repeat."""
    try:
        return set(json.loads(state_file.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return set()


def tell_once(
    reports: Iterable[Any],
    command: str,
    *,
    state_file: Path | None = None,
    run: Callable[[str, str], None] = run_alarm,
) -> list[str]:
    """Run ``command`` for the newly stuck agents; return their names."""
    state_file = state_file or told_path()
    reports = list(reports)
    undecided = {r.name for r in reports if r.verdict in _UNDECIDED}
    stuck = [r for r in reports if r.verdict in STUCK]
    before = _read(state_file)
    told = before & (undecided | {r.name for r in stuck})
    new = [r for r in stuck if r.name not in told]
    if new:
        # stx-allow: fallback (reason: the alarm must not end the pass that moves agents. The failure is logged to stderr (the journal for a timer run), and the agents stay untold, so the next pass tries again.)
        try:
            run(command, json.dumps([r.to_dict() for r in new], ensure_ascii=False))
        except (OSError, ValueError, subprocess.SubprocessError):
            logger.exception("the alarm command failed; nobody was told")
            new = []
    told |= {r.name for r in new}
    if told != before:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(sorted(told)), encoding="utf-8")
    return [r.name for r in new]
