"""The short forms that the table and the page share."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from datetime import datetime, tzinfo

from ._fleet import Activity
from ._look import Agent
from ._state import IDLE

UNKNOWN = "?"
_DATE = re.compile(r"-\d{8}$")
#: A stored login is often called after its mail address, "jane-example-com".
_MAIL = re.compile(
    r"(.+?)-[^-]+(-(co|ac|ne|or|go|com|net|org|edu))?"
    r"-(com|net|org|edu|gov|info|dev|app|cloud|[a-z]{2})"
)


def local(seconds: float, tz: tzinfo | None = None) -> datetime:
    at = datetime.fromtimestamp(seconds, tz)
    return at if tz else at.astimezone()


def model(agent: Agent) -> str:
    """``opus-5-6 high``; each part that is not known is a question mark."""
    if not (agent.model or agent.effort):
        return UNKNOWN
    name = _DATE.sub("", (agent.model or UNKNOWN).removeprefix("claude-"))
    return f"{name} {agent.effort or UNKNOWN}"


def short_names(agents: Iterable[Agent]) -> dict[str, str]:
    """Each account without the provider of its mail address, unless two look the same."""
    names = {agent.account for agent in agents if agent.account}
    short = {n: m[1] if (m := _MAIL.fullmatch(n)) else n for n in names}
    often = Counter(short.values())
    return {n: s if often[s] == 1 else n for n, s in short.items()}


def names(agents: Iterable[Agent], labels: dict[str, str]) -> dict[str, str]:
    """What each account is called: its label, else its short name."""
    return {n: labels.get(n, short) for n, short in short_names(agents).items()}


def account(agent: Agent, short: dict[str, str]) -> str:
    if not agent.account:
        return UNKNOWN
    name = short.get(agent.account, agent.account)
    return " ".join(dict.fromkeys(filter(None, (agent.vendor, name))))


def elsewhere(activity: Activity) -> str:
    """How many agents are only on record for other hosts, in one line."""
    count = Counter(agent.note for agent in activity.elsewhere)
    return " · ".join(
        f"{number} defined elsewhere, {note}" for note, number in count.most_common()
    )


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


__all__ = [
    "UNKNOWN",
    "account",
    "clock",
    "elsewhere",
    "idle",
    "left",
    "local",
    "model",
    "names",
    "short_names",
]
