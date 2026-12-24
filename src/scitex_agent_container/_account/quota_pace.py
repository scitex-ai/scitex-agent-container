"""Which of several accounts should do the next work, and where a week ends up.

A weekly quota that is not used before its reset is lost. So the account with
the most quota left per hour until its reset goes first, not the emptiest one.
"""

from __future__ import annotations

#: With less than this left, an agent would stop soon after its start.
RESERVE = 0.1

WEEK_HOURS = 168.0

#: So soon after a reset the speed says nothing about the week.
SETTLE_HOURS = 12.0


def rank(used: float | None, hours: float | None) -> tuple[int, float]:
    """Sort key, best account first. ``used`` runs from 0 to 1.

    Nearly used up accounts come after those with quota to spare, and accounts
    that did not answer come last.
    """
    if used is None:
        return 2, 0.0
    left = 1.0 - used
    if left < RESERVE:
        return 1, -left
    # Without a reset time, assume a full week.
    return 0, -left / max(hours if hours is not None else WEEK_HOURS, 1.0)


def forecast(used: float, hours: float | None) -> tuple[str, float | None]:
    """Where the present speed leads; ``used`` as in :func:`rank`.

    ``("reached", None)`` nothing is left; ``("runs_out", h)`` nothing will be
    left in ``h`` hours; ``("spare", x)`` the share ``x`` will be unused at the
    reset; ``("early", None)`` too soon to tell; ``("unknown", None)`` without a
    reset time, or when the reset has passed since ``used`` was read.
    """
    if hours is not None and hours <= 0:
        return "unknown", None
    if used >= 0.995:
        return "reached", None
    if hours is None:
        return "unknown", None
    passed = WEEK_HOURS - hours
    if passed < SETTLE_HOURS:
        return "early", None
    total = used / passed * WEEK_HOURS
    if total > 1:
        return "runs_out", (1 - used) / used * passed
    return "spare", 1 - total


__all__ = ["RESERVE", "SETTLE_HOURS", "WEEK_HOURS", "forecast", "rank"]
