"""Which tmux panes hold an agent: found by its process, never by a name or a screen."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

CLAUDE, CODEX = "claude", "codex"
_PROGRAMS = (CLAUDE, CODEX)
#: A wrapper script carries the name of the program; the program is below it.
_INTERPRETERS = ("bash", "sh", "dash", "zsh", "fish", "env", "node", "python", "python3")
#: ``claude mcp serve`` and the like are no agents.
_NO_AGENT = (
    *("mcp", "mcp-server", "app-server", "login", "logout", "setup-token"),
    *("update", "install", "doctor", "plugin", "completion"),
)


@dataclass(frozen=True)
class Process:
    """One running Claude Code or Codex."""

    pid: int
    program: str
    #: Put aside with Ctrl-Z: it does nothing and shows nothing.
    suspended: bool = False


@dataclass
class Processes:
    """The processes of this host, listed once."""

    proc: Path = Path("/proc")
    _states: dict[int, str] = field(default_factory=dict)

    @cached_property
    def _children(self) -> dict[int, list[int]]:
        children: dict[int, list[int]] = defaultdict(list)
        for folder in self.proc.glob("[0-9]*"):
            try:
                text = (folder / "stat").read_text(errors="replace")
            except OSError:  # it has ended
                continue
            state, parent = text.rpartition(")")[2].split()[:2]
            children[int(parent)].append(int(folder.name))
            self._states[int(folder.name)] = state
        return children

    def _program(self, pid: int) -> str:
        """``claude``, ``codex``, "" for one of their helpers, else "other"."""
        folder = self.proc / str(pid)
        try:
            comm = (folder / "comm").read_text(errors="replace").strip()
            line = (folder / "cmdline").read_bytes().decode(errors="replace")
        except OSError:
            return "other"
        words = line.split("\0")
        first = words[0].split(" ")[0].rpartition("/")[2].lstrip("-")
        name = comm if first not in _INTERPRETERS else first
        found = next((p for p in _PROGRAMS if p in (first, name)), "")
        if not found:
            return "other"
        return "" if len(words) > 1 and words[1] in _NO_AGENT else found

    def agents_below(self, pid: int) -> list[Process]:
        """The agents in this process tree; not those that an agent itself started."""
        found, level = [], [pid]
        children = self._children
        while level:
            below = []
            for number in sorted(level):
                program = self._program(number)
                if program in _PROGRAMS:
                    asleep = self._states.get(number) in ("T", "t")
                    found.append(Process(number, program, asleep))
                elif program:
                    below += children[number]
            level = below
        return found


__all__ = ["CLAUDE", "CODEX", "Process", "Processes"]
