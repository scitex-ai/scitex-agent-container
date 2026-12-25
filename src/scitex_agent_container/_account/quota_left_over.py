"""Accounts whose weekly quota would be lost: much left, reset near.

A weekly quota that is not used before its reset is gone. :func:`judge` finds the
accounts where that is about to happen, :func:`tell_left_over` tells a person once
per account and reset, through the alarm command that other checks use too.
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import scitex_logging as slogging

from .claude_tokens import TokenState

logger = slogging.getLogger(__name__)

LEFT_OVER = "left-over"
FINE = "fine"
UNKNOWN = "unknown"

#: Two reset times of one account that are closer than this are the same reset.
_SAME_RESET_S = 3600.0


@dataclass(frozen=True)
class Weekly:
    """The weekly quota of one account. ``None`` means not known."""

    state: str
    left_percent: float | None = None
    resets_at: float | None = None
    hours_until_reset: float | None = None

    def describe(self) -> str:
        """One line for people."""
        left, reset = "quota left not known", "reset time not known"
        if self.left_percent is not None:
            left = f"{self.left_percent:.0f} % of the weekly quota left"
        if self.resets_at is not None and self.hours_until_reset is not None:
            at = datetime.fromtimestamp(self.resets_at, timezone.utc)
            reset = f"resets {at:%Y-%m-%d %H:%M} UTC, in {self.hours_until_reset:.1f} h"
        return f"{self.state}: {left}, {reset}"


def judge(
    state: TokenState | None,
    *,
    above: float,
    within: timedelta,
    now: float | None = None,
) -> Weekly:
    """Is more than ``above`` percent left at most ``within`` before the reset?

    Without a number for the week, or without a reset time that lies ahead, the
    answer is ``unknown``, never ``fine``.
    """
    now = time.time() if now is None else now
    used = state.used_7d if state else None
    resets = state.resets_7d_at if state else None
    left = None if used is None else max(0.0, round(100 - 100 * used, 2))
    if resets is not None and resets <= now:
        resets = None
    hours = None if resets is None else round((resets - now) / 3600, 2)
    if left is None or resets is None:
        verdict = UNKNOWN
    elif left > above and resets - now <= within.total_seconds():
        verdict = LEFT_OVER
    else:
        verdict = FINE
    return Weekly(verdict, left, resets, hours)


def told_path() -> Path:
    from .._state.state_paths import runtime_root

    return runtime_root() / "quota-left-over-told.json"


def _read(state_file: Path) -> dict[str, float]:
    """The reset last told about, per account; damaged means at most one repeat."""
    try:
        held = json.loads(state_file.read_text(encoding="utf-8"))
        return {str(name): float(reset) for name, reset in held.items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def tell_left_over(
    accounts: dict[str, Weekly], command: str, *, state_file: Path | None = None
) -> bool:
    """Give ``command`` one line per account not told about; False when it failed.

    A command that fails counts as not told, so the next run tries again.
    """
    from .._ratelimit._tell import run_alarm

    state_file = state_file or told_path()
    told = _read(state_file)
    new = {
        name: weekly
        for name, weekly in accounts.items()
        if weekly.state == LEFT_OVER
        and abs(weekly.resets_at - told.get(name, 0.0)) >= _SAME_RESET_S
    }
    if not new:
        return True
    text = "".join(f"{name}: {weekly.describe()}\n" for name, weekly in new.items())
    # stx-allow: fallback (reason: the list of accounts must still be printed. The failure goes to stderr, which is the journal for a timer run, and into the exit status; the next run tries again.)
    try:
        run_alarm(command, text)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        logger.error("the alarm command failed, nobody was told: %s", exc)
        return False
    told.update({name: weekly.resets_at for name, weekly in new.items()})
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(told, sort_keys=True), encoding="utf-8")
    return True


__all__ = [
    "FINE",
    "LEFT_OVER",
    "UNKNOWN",
    "Weekly",
    "judge",
    "tell_left_over",
    "told_path",
]
