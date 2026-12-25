"""What a person sees first: who asks, who stands still, who works, what is left.

The list itself keeps the facts; here they are put in order, and old agents are folded.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field

from ._accounts import API_KEY, OTHER_PROVIDER, UNNAMED
from ._fleet import Activity
from ._look import Agent
from ._state import IDLE, QUESTION, STOPPED_STATE, UNKNOWN

#: Idle for less than the limit: a pause between two turns.
DONE = "done"
#: Idle on purpose: the caller says which agents rest.
RESTING = "resting"
IDLE_AFTER_MIN = 10.0


@dataclass
class Row:
    agent: Agent
    state: str


@dataclass
class Host:
    """One line for what a host has beside its rows."""

    name: str
    unread: list[str] = field(default_factory=list)
    stopped: list[str] = field(default_factory=list)
    #: Known here only, because the host did not answer.
    recorded: list[str] = field(default_factory=list)
    silent: bool = False
    problems: list[str] = field(default_factory=list)


@dataclass
class Quota:
    """What was used of one account, in percent."""

    vendor: str
    name: str
    #: Only for a login without a name: another host may have another one.
    host: str = ""
    used_7d: float | None = None
    used_5h: float | None = None


@dataclass
class View:
    rows: list[Row]
    hosts: list[Host]
    accounts: list[Quota]
    #: On record for hosts that were not asked.
    elsewhere: list[Agent]


def _state(agent: Agent, idle_after: float, resting: Collection[str]) -> str:
    """An idle agent with a note cannot go on by itself, however short its pause."""
    if agent.state == IDLE and agent.name in resting:
        return RESTING
    minutes = agent.idle_minutes
    pause = minutes is not None and minutes < idle_after and not agent.note
    return DONE if agent.state == IDLE and pause else agent.state


def _order(row: Row) -> tuple:
    first = (QUESTION, IDLE, UNKNOWN)
    place = first.index(row.state) if row.state in first else len(first)
    place += row.state == RESTING
    minutes = -(row.agent.idle_minutes or 0) if row.state == IDLE else 0
    return place, minutes, row.agent.name, row.agent.host


def _hosts(activity: Activity, folded: Iterable[Agent]) -> list[Host]:
    hosts: dict[str, Host] = {}

    def host(name: str) -> Host:
        return hosts.setdefault(name, Host(name))

    for agent in folded:
        line = host(agent.host)
        stopped = agent.state == STOPPED_STATE
        (line.stopped if stopped else line.unread).append(agent.name)
    for name in activity.silent:
        host(name).silent = True
    for name, problems in activity.problems.items():
        host(name).problems += problems
    for agent in activity.elsewhere:
        if agent.host in activity.silent:
            host(agent.host).recorded.append(agent.name)
    return [hosts[name] for name in sorted(hosts)]


def _accounts(agents: Iterable[Agent]) -> list[Quota]:
    """Each account once; hosts ask on their own, so the first known answer counts."""
    found: dict[tuple, Quota] = {}
    for agent in agents:
        if agent.account in (None, API_KEY, OTHER_PROVIDER):
            continue
        used = (agent.used_7d, agent.used_5h)
        unnamed = agent.account == UNNAMED
        host = agent.host if unnamed else ""
        # Two logins without a name differ when their quotas do.
        key = (agent.vendor, agent.account, host, used if unnamed else None)
        if key not in found or found[key].used_7d is None:
            found[key] = Quota(agent.vendor or "", agent.account, host, *used)
    return sorted(found.values(), key=lambda q: (q.vendor, q.name, q.host))


def arrange(
    activity: Activity,
    *,
    idle_after: float = IDLE_AFTER_MIN,
    resting: Collection[str] = (),
) -> View:
    rows, folded = [], []
    for agent in activity.agents:
        unread = agent.state == UNKNOWN and agent.last_activity is None
        if unread or agent.state == STOPPED_STATE:
            folded.append(agent)
        else:
            rows.append(Row(agent, _state(agent, idle_after, resting)))
    return View(
        sorted(rows, key=_order),
        _hosts(activity, sorted(folded, key=lambda agent: agent.name)),
        _accounts(activity.agents) if activity.quota else [],
        [agent for agent in activity.elsewhere if agent.host not in activity.silent],
    )


__all__ = [
    *("DONE", "IDLE_AFTER_MIN", "RESTING"),
    *("Host", "Quota", "Row", "View", "arrange"),
]
