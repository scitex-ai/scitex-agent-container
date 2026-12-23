"""Which of several accounts should do the next work.

A weekly quota that is not used before its reset is lost. So the account with
the most quota left per hour until its reset goes first, not the emptiest one.
"""

from __future__ import annotations

#: With less than this left, an agent would stop soon after its start.
RESERVE = 0.1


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
    return 0, -left / max(hours if hours is not None else 168.0, 1.0)


__all__ = ["RESERVE", "rank"]
