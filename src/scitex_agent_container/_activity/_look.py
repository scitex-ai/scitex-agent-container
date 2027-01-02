"""Every agent of this host: those of sac, and those somebody started in tmux.

Reads only. Nothing is typed into a session and no agent is started or stopped.
"""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

import scitex_logging as slogging

from .._screens import Screens, ScreenUnreadable
from .._screens._life import agent_homes
from .._screens._tmux import Pane
from ._accounts import Account, Quotas
from ._conversation import Facts, read_facts
from ._processes import CLAUDE, Process, Processes
from ._state import IDLE, STOPPED_STATE, UNKNOWN, WORKING, read_state

logger = slogging.getLogger(__name__)

_WORK = {"active": WORKING, "idle": IDLE}


@dataclass
class Agent:
    """One line of the list. ``None`` and "unknown" mean that it could not be read."""

    name: str
    host: str
    #: True for an agent of sac, False for a session that somebody started.
    sac: bool = False
    program: str | None = None
    state: str = UNKNOWN
    note: str = ""
    #: Only for an idle agent.
    idle_minutes: int | None = None
    model: str | None = None
    effort: str | None = None
    vendor: str | None = None
    account: str | None = None
    #: Percent of the account's quota.
    used_5h: float | None = None
    used_7d: float | None = None
    #: Seconds since 1970.
    last_activity: float | None = None
    #: This host only knows of it; the agent runs on another one.
    second_hand: bool = False

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class Look:
    agents: list[Agent] = field(default_factory=list)
    #: What could not be read, in words.
    problems: list[str] = field(default_factory=list)


def rows_of_sac() -> list[dict]:
    """The rows of ``sac agents list``, without a question to another host."""
    from .._state.registry import Registry
    from ..cli_pkg._helpers._agent_list import get_agent_list_data
    from ..cli_pkg._helpers._agent_list_remote_rows import not_asked

    return get_agent_list_data(
        Registry(), detail_level=0, remote_status_probe=not_asked
    )


@dataclass
class _Found:
    pane: Pane
    process: Process
    alone: bool


def look_here(
    host: str,
    *,
    screens: Screens | None = None,
    rows: Callable[[], list[dict]] = rows_of_sac,
    quotas: Quotas | None = None,
    proc: Path = Path("/proc"),
    now: float | None = None,
) -> Look:
    """Look at this host. ``quotas=None`` asks no account."""
    look, screens = Look(), screens or Screens()
    now = time.time() if now is None else now
    # stx-allow: fallback (reason: without the registry the sessions in tmux must still be listed; the answer names the problem in its output.)
    try:
        known = rows()
    except Exception as exc:  # noqa: BLE001
        known = []
        look.problems.append(f"the agents of sac could not be read: {exc}")
    try:
        panes = screens.panes()
    except ScreenUnreadable as exc:
        panes = []
        look.problems.append(f"tmux could not be read: {exc}")
    found = _in_tmux(panes, Processes(proc))
    accounts: list[tuple[Agent, Account]] = []
    look.agents = _sessions(look, found, known, screens, host, proc, now, accounts)
    look.agents += _others(look.agents, known, panes, screens, host, now)
    if quotas is not None:
        used = quotas.of({account for _, account in accounts})
        for agent, account in accounts:
            agent.used_5h = used[account].used_5h
            agent.used_7d = used[account].used_7d
    return look


def _in_tmux(panes: list[Pane], processes: Processes) -> list[_Found]:
    found = []
    for pane in panes:
        agents = processes.agents_below(pane.pid)
        awake = sum(not agent.suspended for agent in agents)
        found += [_Found(pane, agent, awake == 1) for agent in agents]
    return found


def _is_up(row: dict) -> bool:
    from ..cli_pkg._helpers._agent_list_auth import is_live_status

    return is_live_status(row.get("status"))


def _is_here(row: dict, host: str) -> bool:
    return (row.get("host") or "local") in ("local", host)


def _agent_of(session: str) -> str:
    from ..runtimes._tui_session_names import agent_of_session

    return agent_of_session(session)


def _sessions(look, found, known, screens, host, proc, now, accounts) -> list[Agent]:
    """The agents whose process runs in a pane of tmux."""
    of_sac = {
        row["name"]: row
        for row in known
        if _is_here(row, host) and (_is_up(row) or row.get("status") == "unknown")
    }
    several = Counter(one.pane.session for one in found)
    agents: list[Agent] = []
    for one in found:
        session, row = one.pane.session, of_sac.pop(_agent_of(one.pane.session), None)
        name = row["name"] if row else session
        if several[session] > 1 and not row:
            name = f"{session}:{one.pane.place}"
            if any(agent.name == name for agent in agents):
                name = f"{name}/{one.process.pid}"
        agent = Agent(name, host, sac=row is not None, program=one.process.program)
        facts = read_facts(one.process, agent_homes(session) if row else [], proc)
        _fill(agent, facts, accounts, session if row else "")
        try:
            _see(agent, one, screens, now)
        except ScreenUnreadable as exc:
            look.problems.append(f"{name}: its screen could not be read: {exc}")
        _note_login(agent, row)
        agents.append(agent)
    return agents


def _fill(agent: Agent, facts: Facts, accounts, session: str) -> None:
    agent.model, agent.effort = facts.model, facts.effort
    agent.last_activity = facts.last
    account = facts.account
    if account is None and session and agent.program == CLAUDE:
        account = _birth_account(session)
    if account:
        agent.vendor, agent.account = account.vendor, account.name
        accounts.append((agent, account))


def _birth_account(session: str) -> Account | None:
    """The login sac started this agent with."""
    from .._screens._quota import login_of_session

    login = login_of_session(session)
    if not login or not login.account:
        return None
    return Account("Claude", login.account, login.token_file, one_year_token=True)


def _see(agent: Agent, one: _Found, screens: Screens, now: float) -> None:
    if one.process.suspended:
        agent.state, agent.note = STOPPED_STATE, "suspended"
    elif one.alone:  # else the screen may be that of the other one
        text = screens.read(one.pane.pane).text
        agent.state, agent.note = read_state(text, one.process.program)
        _count_idle(agent, now)


def _count_idle(agent: Agent, now: float) -> None:
    if agent.state == IDLE and agent.last_activity is not None:
        agent.idle_minutes = int(max(0.0, now - agent.last_activity) // 60)


def _note_login(agent: Agent, row: dict | None) -> None:
    if row and row.get("status") == "auth-failed":
        agent.note = "login refused"


def _others(seen, known, panes, screens, host, now) -> list[Agent]:
    """The agents of sac that run without such a process, elsewhere, or not at all."""
    from ..cli_pkg._helpers._agent_list_render import _is_ghost_row

    names = {agent.name for agent in seen}
    agents = []
    for row in known:
        name, status = row.get("name"), row.get("status")
        here = _is_here(row, host)
        if not name or (here and name in names) or _is_ghost_row(row):
            continue
        if status in ("defined", "invalid"):  # a spec that was never started
            continue
        agent = Agent(name, host if here else str(row["host"]), sac=True)
        agent.second_hand = not here
        agent.program = _known(row.get("harness"))
        if not here:  # what this host remembers of another one may be old
            pass
        elif status == "stopped":
            agent.state = STOPPED_STATE
        elif _is_up(row):
            _from_row(agent, row, panes, screens, now)
        _note_login(agent, row)
        agents.append(agent)
    return agents


def _known(value: object) -> str | None:
    return value if isinstance(value, str) and value not in ("", "unknown") else None


def _from_row(agent: Agent, row: dict, panes, screens, now: float) -> None:
    from .._account.usage_page.files import epoch

    # A spec says what the next start takes, not what runs.
    if row.get("runtime_identity_source") == "birth_certificate":
        agent.model = _known(row.get("model"))
    seen = row.get("observation") or {}
    agent.last_activity = (seen.get("activity") or {}).get("activity_at")
    if agent.last_activity is None:
        agent.last_activity = epoch(row.get("session_jsonl_last_write"))
    agent.state = _WORK.get(seen.get("work"), UNKNOWN)
    own = [pane for pane in panes if _agent_of(pane.session) == agent.name]
    if agent.state == UNKNOWN and own:
        try:
            text = screens.read(own[0].pane).text
        except ScreenUnreadable as exc:
            logger.warning("%s could not be read: %s", agent.name, exc)
        else:
            agent.state, agent.note = read_state(text, agent.program or "")
    _count_idle(agent, now)


__all__ = ["Agent", "Look", "look_here", "rows_of_sac"]
