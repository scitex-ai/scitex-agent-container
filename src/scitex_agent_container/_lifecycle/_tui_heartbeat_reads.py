"""What the heartbeat tick reads once for all agents instead of once per agent.

Measured 2027-01-01 with 81 Codex agents: one tick took 140 s, of which 96 s went
into fetching all instance records 223 times and 31 s into reading all of
``/proc`` 304 times. With the limit of 30 s the tick was given up each time.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import scitex_logging as slogging

from ..runtimes._codex_activity_follow import (
    CodexActivityFollower,
    CodexActivityUnfinished,
)

__all__ = ["FleetReads"]

logger = slogging.getLogger(__name__)


class FleetReads:
    """Lives as long as the loop; :meth:`start_tick` begins each tick."""

    def __init__(self, follower: CodexActivityFollower | None = None) -> None:
        self._follower = follower or CodexActivityFollower()
        self._processes: tuple | None = None
        self._births: dict[str, dict | None] = {}
        self._births_error: Exception | None = None
        self._stopped_at: tuple[str, bool] | None = None
        self._unreadable: set[str] = set()

    def start_tick(self, agents: list[dict], snapshot: dict[str, int]) -> list[dict]:
        """Read for all agents; returns them in the order to ask for.

        When the bound on session files was reached, the next tick begins with the
        agent that was cut short, or behind it when it had the bound for itself. So
        the beginning passes nobody who was not read to the end or had all of the
        bound, and it moves in at least every second tick: every agent has its turn
        within twice as many ticks as there are agents, whatever the others write.
        """
        agents = self._from_where_the_last_tick_stopped(agents)
        self._follower.start_round()
        self._processes = None
        self._births, self._births_error = {}, None
        from .._runners._session_state import read_instance_id

        ids = []
        for agent in agents:
            name, state_dir = agent.get("name", ""), agent.get("state_dir")
            live = name in snapshot or f"tui-{name}" in snapshot
            if live and state_dir is not None and agent.get("config") is not None:
                try:
                    ids.append(read_instance_id(Path(state_dir)))
                except Exception as exc:  # stx-allow: fallback (reason: its own beat fails on it; no agent's fault may reach another)
                    if name not in self._unreadable:
                        self._unreadable.add(name)
                        logger.warning(
                            "tui_heartbeat: no beat for %r, its state folder "
                            "cannot be read (said once): %s",
                            name,
                            exc,
                        )
                else:
                    self._unreadable.discard(name)
        # A damaged id would fail the one query for all; ``birth`` asks for it alone.
        ids = [i for i in ids if i and i.isprintable()]
        if not ids:
            return agents
        from .._state.state_store_incarnations import get_incarnations

        self._births = dict.fromkeys(ids)
        try:
            self._births.update(get_incarnations(ids))
        except Exception as exc:  # stx-allow: fallback (reason: raised again in ``birth`` for each agent that needs it; the others still get their beat)
            self._births_error = exc
        return agents

    def _from_where_the_last_tick_stopped(self, agents: list[dict]) -> list[dict]:
        stopped_at, self._stopped_at = self._stopped_at, None
        names = [agent.get("name", "") for agent in agents]
        if stopped_at is None or stopped_at[0] not in names:
            return agents
        name, alone = stopped_at
        first = names.index(name) + (1 if alone else 0)
        return agents[first:] + agents[:first]

    def birth(self, instance_id: str) -> dict | None:
        """``get_incarnation``, from the one query of this tick."""
        if instance_id not in self._births:  # started since then
            from .._state.state_store_incarnations import get_incarnation

            return get_incarnation(instance_id)
        if self._births_error is not None:
            raise self._births_error
        return self._births[instance_id]

    def promote_codex(self, state_dir: Path, agent_name: str, **kwargs: Any) -> Any:
        """``promote_codex_activity`` with the process list and the follower."""
        from .._runners._tmux._process_group import own_processes
        from ..runtimes._codex_activity_projection import promote_codex_activity

        if self._processes is None:
            self._processes = own_processes()
        try:
            return promote_codex_activity(
                state_dir,
                agent_name,
                processes=self._processes,
                activity_reader=self._follower.read,
                **kwargs,
            )
        except CodexActivityUnfinished as unfinished:
            if self._stopped_at is None:
                self._stopped_at = (agent_name, unfinished.alone)
            raise
