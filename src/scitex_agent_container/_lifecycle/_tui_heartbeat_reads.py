"""What the heartbeat tick reads once for all agents instead of once per agent.

Measured 2027-01-01 with 81 Codex agents: one tick took 140 s, of which 96 s went
into fetching all instance records 223 times and 31 s into reading all of
``/proc`` 304 times. With the limit of 30 s the tick was given up each time.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..runtimes._codex_activity_follow import CodexActivityFollower

__all__ = ["FleetReads"]


class FleetReads:
    """Lives as long as the loop; :meth:`start_tick` begins each tick."""

    def __init__(self) -> None:
        self._follower = CodexActivityFollower()
        self._processes: tuple | None = None
        self._births: dict[str, dict | None] = {}
        self._births_error: Exception | None = None

    def start_tick(self, agents: list[dict], snapshot: dict[str, int]) -> None:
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
                except ValueError:  # its own beat fails on it, not this tick
                    continue
        ids = [i for i in ids if i]
        if not ids:
            return
        from .._state.state_store_incarnations import get_incarnations

        self._births = dict.fromkeys(ids)
        try:
            self._births.update(get_incarnations(ids))
        except Exception as exc:  # stx-allow: fallback (reason: raised again in ``birth`` for each agent that needs it; the others still get their beat)
            self._births_error = exc

    def birth(self, instance_id: str) -> dict | None:
        """``get_incarnation``, from the one query of this tick."""
        if instance_id not in self._births:  # started since then
            from .._state.state_store_incarnations import get_incarnation

            return get_incarnation(instance_id)
        if self._births_error is not None:
            raise self._births_error
        return self._births[instance_id]

    def promote_codex(self, *args: Any, **kwargs: Any) -> Any:
        """``promote_codex_activity`` with the process list and the follower."""
        from .._runners._tmux._process_group import own_processes
        from ..runtimes._codex_activity_projection import promote_codex_activity

        if self._processes is None:
            self._processes = own_processes()
        return promote_codex_activity(
            *args,
            processes=self._processes,
            activity_reader=self._follower.read,
            **kwargs,
        )
