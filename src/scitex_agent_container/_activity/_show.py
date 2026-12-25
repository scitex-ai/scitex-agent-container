"""The short forms that the table and the page share."""

from __future__ import annotations

import re
from datetime import datetime, tzinfo

from ._look import Agent
from ._state import IDLE

UNKNOWN = "?"
_DATE = re.compile(r"-\d{8}$")


def local(seconds: float, tz: tzinfo | None = None) -> datetime:
    at = datetime.fromtimestamp(seconds, tz)
    return at if tz else at.astimezone()


def model(agent: Agent) -> str:
    """``opus-5-6 high``; each part that is not known is a question mark."""
    if not (agent.model or agent.effort):
        return UNKNOWN
    name = _DATE.sub("", (agent.model or UNKNOWN).removeprefix("claude-"))
    return f"{name} {agent.effort or UNKNOWN}"


def account(agent: Agent) -> str:
    if not agent.account:
        return UNKNOWN
    return " ".join(dict.fromkeys(filter(None, (agent.vendor, agent.account))))


def clock(agent: Agent, now: float, tz: tzinfo | None = None) -> str:
    """The time of the last activity; with the day when that is not today."""
    if agent.last_activity is None:
        return UNKNOWN
    at = local(agent.last_activity, tz)
    today = at.date() == local(now, tz).date()
    return f"{at:%H:%M}" if today else f"{at:%m-%d %H:%M}"


def left(used: float | None) -> str:
    return UNKNOWN if used is None else f"{max(0.0, 100 - used):.0f}"


def idle(agent: Agent) -> str:
    """Whole minutes for an idle agent, "" for the others."""
    if agent.state != IDLE:
        return ""
    return UNKNOWN if agent.idle_minutes is None else str(agent.idle_minutes)


__all__ = ["UNKNOWN", "account", "clock", "idle", "left", "local", "model"]
