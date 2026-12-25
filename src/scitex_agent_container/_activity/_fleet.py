"""The agents of all hosts: each host looks at its own, over the ssh of ``sac agents list``."""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass, field, fields
from typing import Callable, Sequence

from ..cli_pkg._helpers import _agent_list_fleet as fleet
from ._look import Agent, Look
from ._state import STATES, STOPPED_STATE

COMMAND = ("sac", "agents", "list-activity", "--json", "--no-fanout")
_FIELDS = tuple(f.name for f in fields(Agent))


@dataclass
class Activity:
    at: float
    agents: list[Agent] = field(default_factory=list)
    #: What could not be read, in words; also each host without an answer.
    problems: list[str] = field(default_factory=list)
    hosts: dict = field(default_factory=dict)
    #: Only on record here, for hosts that did not say it themselves; the note says why.
    elsewhere: list[Agent] = field(default_factory=list)
    #: False when no account was asked.
    quota: bool = True

    def to_dict(self) -> dict[str, object]:
        return {
            "at": self.at,
            "agents": [agent.to_dict() for agent in self.agents],
            "elsewhere": [agent.to_dict() for agent in self.elsewhere],
            "problems": self.problems,
            "hosts": self.hosts,
        }


def _agent(row: dict) -> Agent:
    return Agent(**{name: row[name] for name in _FIELDS if name in row})


def _older(row: dict, host: str) -> Agent | None:
    """An agent of a host whose sac does not know this command yet."""
    states = {"stopped": STOPPED_STATE, "defined": None, "invalid": None}
    state = states.get(row.get("status"), "unknown")
    if state is None:
        return None
    return Agent(str(row.get("name")), host, sac=True, state=state)


@dataclass
class _Peers:
    """Asks the other hosts; keeps what they answered beside the agents."""

    ask_quota: bool
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run
    #: How to reach them; ``None`` reads the configuration.
    peers: dict | None = None
    problems: list[str] = field(default_factory=list)

    def __call__(self, target, timeout_s: float):
        answers = []

        def run(*args, **options):
            answers.append(self.runner(*args, **options))
            return answers[-1]

        command = [*COMMAND, *([] if self.ask_quota else ["--no-quota"])]
        started = time.monotonic()
        report, _ = fleet.ssh_json_probe(
            target, timeout_s, argv=command, peers=self.peers, runner=run
        )
        if report.responded:
            # The rows as sent: the probe rewrites fields that mean something else here.
            answer = json.loads(answers[-1].stdout)
            self.problems += [f"{target.name}: {p}" for p in answer["problems"]]
            return report, [
                _agent(row) for row in [*answer["agents"], *answer.get("elsewhere", [])]
            ]
        if not (answers and "no such command" in (answers[-1].stderr or "").lower()):
            return report, []
        left = max(1.0, timeout_s - (time.monotonic() - started))
        report, rows = fleet.ssh_peer_probe(
            target, left, peers=self.peers, runner=self.runner
        )
        if not report.responded:
            return report, []
        self.problems.append(f"{target.name}: older sac, it lists only its own agents")
        agents = [_older(row, target.name) for row in rows]
        return report, [agent for agent in agents if agent]


def _split(agents: list[Agent], reports) -> tuple[list[Agent], list[Agent]]:
    """The agents that a host saw itself, and what is only on record for others.

    A record counts for nothing when its host answered, or another one saw the agent.
    """
    seen = {agent.name for agent in agents if not agent.second_hand}
    answered = {report.host for report in reports if report.responded}
    asked = {report.host for report in reports if report.status != fleet.NOT_QUERIED}
    here: dict[tuple[str, str], Agent] = {}
    elsewhere: dict[tuple[str, str], Agent] = {}
    for agent in agents:
        key = (agent.host, agent.name)
        if not agent.second_hand:
            here.setdefault(key, agent)
        elif agent.name not in seen and agent.host not in answered:
            agent.note = "no answer" if agent.host in asked else "not asked"
            elsewhere.setdefault(key, agent)
    return list(here.values()), list(elsewhere.values())


def _order(agent: Agent) -> tuple:
    state = STATES.index(agent.state) if agent.state in STATES else len(STATES)
    return state, -(agent.idle_minutes or 0), agent.name, agent.host


def look_everywhere(
    look_here: Callable[[str], Look],
    *,
    hosts: Sequence[str] = (),
    no_fanout: bool = False,
    host_timeout_s: float = 30.0,
    ask_quota: bool = True,
    targets=None,
    peers: dict | None = None,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    now: float | None = None,
) -> Activity:
    """Look here and ask every other host; one that does not answer is named."""
    from ..cli_pkg._helpers._agent_list_fleet_render import hosts_payload
    from ..cli_pkg._helpers._agent_list_host import _resolve_display_host

    others = _Peers(ask_quota, runner, peers)

    def local() -> list[Agent]:
        look = look_here(_resolve_display_host())
        others.problems += look.problems
        return look.agents

    listing = fleet.collect_fleet(
        hosts=hosts,
        no_fanout=no_fanout,
        host_timeout_s=host_timeout_s,
        targets=targets,
        local_lister=local,
        peer_probe=others,
    )
    silent = [f"{r.host}: no answer, {r.detail}" for r in listing.unanswered]
    agents, elsewhere = _split(listing.agents, listing.reports)
    return Activity(
        time.time() if now is None else now,
        sorted(agents, key=_order),
        [*silent, *others.problems],
        hosts_payload(listing),
        sorted(elsewhere, key=_order),
        ask_quota,
    )


__all__ = ["Activity", "look_everywhere"]
