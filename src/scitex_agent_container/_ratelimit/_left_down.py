"""Start an agent again that a move to another account left down.

A move is a stop and then a start. When the start fails, the agent has no
session any more, and a pass that looks for a limit message on its screen sees
nothing. So the move writes the name down before it stops the agent, and a
later pass that finds no session for that name starts it. The name is struck
out as soon as the agent is seen running.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from ._account_move import MOVE
from ._rule import Decision, Verdict


class LeftDown:
    """The names of agents in the middle of a move, in one small file."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def names(self) -> list[str]:
        if not self.path.exists():
            return []
        return json.loads(self.path.read_text())

    def _write(self, names: list[str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = self.path.with_suffix(".new")
        new.write_text(json.dumps(sorted(names)))
        new.replace(self.path)

    def decide(
        self, name: str, seen: Decision, session_present: bool | None
    ) -> Decision | None:
        """Start ``name`` when a move left it without a session, else ``None``."""
        if name not in self.names():
            return None
        if session_present:
            self._write([n for n in self.names() if n != name])
            return None
        if seen.verdict is not Verdict.NO_SESSION:
            return None
        return Decision(
            Verdict.RESUME,
            MOVE,
            f"a move to another account stopped {name} and did not start it again",
        )

    def noting(
        self, move: Callable[[str], bool | None]
    ) -> Callable[[str], bool | None]:
        """``move`` that writes the name down first and strikes it out when done.

        ``None`` from ``move`` means that it did not touch the agent.
        """

        def noted(name: str) -> bool | None:
            self._write([*{*self.names(), name}])
            moved = move(name)
            if moved is not False:
                self._write([n for n in self.names() if n != name])
            return moved

        return noted


__all__ = ["LeftDown"]
