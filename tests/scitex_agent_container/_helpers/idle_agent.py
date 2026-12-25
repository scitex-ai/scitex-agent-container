"""An agent as the idle watcher meets it: a drawn box and a real transcript."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from scitex_agent_container._screens import Idle, Life, Screens

from .box_session import sent
from .screen_watch import MINUTE, T0, Watch

WORDS = "Go on with the next item."


def _starttime(pid: int) -> str:
    return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[19]


@dataclass
class IdleAgent:
    """Times are minutes after ``T0``. It has been idle since minute -20."""

    watch: Watch
    pid: int
    name: str = "cc-a"
    after: float = 10
    #: More fields of :class:`Idle`.
    more: dict = field(default_factory=dict)

    def __post_init__(self):
        self.home = self.watch.tmp_path / f"home-{self.name}"
        noted = {"procStart": _starttime(self.pid), "sessionId": "mine"}
        file = self.home / ".claude" / "sessions" / f"{self.pid}.json"
        file.parent.mkdir(parents=True)
        file.write_text(json.dumps(noted))
        self.transcript = self.home / ".claude" / "projects" / "work" / "mine.jsonl"
        self.transcript.parent.mkdir(parents=True)
        self.turn(-21, 1)

    def turn(self, start: float, minutes: float) -> None:
        """A prompt at ``start`` and the last word of the agent ``minutes`` later."""
        with self.transcript.open("a") as file:
            for kind, at in (("user", start), ("assistant", start + minutes)):
                time = datetime.fromtimestamp(T0 + at * MINUTE, timezone.utc)
                entry = {"type": kind, "timestamp": time.isoformat()}
                file.write(json.dumps(entry) + "\n")
        written = T0 + (start + minutes) * MINUTE
        os.utime(self.transcript, (written, written))

    def look(self, minutes: float, screens: Screens | None = None, *names: str):
        life = Life(home=self.home)
        idle = Idle(self.after, WORDS, life, **self.more)
        options = {"screens": screens} if screens else {}
        return self.watch.look(minutes, *names, idle=idle, **options)

    def days_without_work(self, times, answer: float = 0.5) -> None:
        """Look at these times; the agent answers each message within a minute."""
        for minutes in times:
            before = len(self.sent)
            self.look(minutes)
            if len(self.sent) > before:
                self.turn(minutes, answer)

    @property
    def sent(self) -> list[str]:
        return sent(self.watch.drawn, self.name)


@dataclass(frozen=True)
class Meanwhile(Screens):
    """The real server; somebody does something at a certain tmux command."""

    #: A word in the command, what happens, and whether before or after it.
    word: str = ""
    happens: Callable[[], object] = lambda: None
    before: bool = True
    done: list = field(default_factory=list)

    def _tmux(self, *args: str, given: str | None = None) -> str:
        now = any(self.word in arg.split() for arg in args) and not self.done
        if now:
            self.done.append(self.word)
        if now and self.before:
            self.happens()
        said = super()._tmux(*args, given=given)
        if now and not self.before:
            self.happens()
        return said
