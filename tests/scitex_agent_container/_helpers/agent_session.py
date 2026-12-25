"""Tmux sessions on a server of their own whose program is called claude or codex.

The program is a small Python script that draws one screen and waits. It has the name,
the environment and the files by which a real one is found.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .drawn_sessions import DrawnSessions

T0 = 1_700_000_000.0
MODEL = "claude-example-5"
THREAD = "00000000-0000-4000-8000-000000000001"
_DRAW = """
import pathlib, sys, time
kept = [open(name) for name in sys.argv[2:]]
print(pathlib.Path(sys.argv[1]).read_text(), end="", flush=True)
time.sleep(600)
"""


def stamp(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")


def answer(at: float, model: str = MODEL, **more) -> str:
    entry = {"type": "assistant", "timestamp": stamp(at), "message": {"model": model}}
    return json.dumps({**entry, **more}) + "\n"


def rollout(at: float, source: str = "cli") -> str:
    """A conversation file of Codex."""
    rows = (
        ("session_meta", {"id": THREAD, "source": source}),
        ("turn_context", {"model": "gpt-example", "effort": "high"}),
        ("response_item", {"type": "message"}),
    )
    return "".join(
        json.dumps({"type": kind, "timestamp": stamp(at), "payload": payload}) + "\n"
        for kind, payload in rows
    )


class AgentSessions(DrawnSessions):
    def start(
        self,
        name: str,
        screen: str,
        *,
        program: str = "claude",
        opened: tuple[Path, ...] = (),
        **environment: str,
    ) -> int:
        """Start a session and return the number of its process."""
        home = self.folder / name
        home.mkdir()
        (home / "screen").write_text(screen, encoding="utf-8")
        words = [f"{k}={v}" for k, v in {"HOME": str(home), **environment}.items()]
        draw = [sys.executable, "-I", "-c", _DRAW, str(home / "screen")]
        self.tmux(
            *("-f", "/dev/null", "new-session", "-d", "-s", name, "-x", "90", "-y", "30"),
            *("--", "env", *words, "bash", "-c", 'exec -a "$0" "$@" 2>/dev/null', program),
            *(*draw, *map(str, opened)),
        )
        self.wait_until_drawn(name)
        shown = self.tmux("display-message", "-p", "-t", f"={name}:", "#{pane_pid}")
        return int(shown)

    def converse(self, name: str, pid: int, *entries: str) -> None:
        """Write the note and the transcript that Claude Code keeps for ``pid``."""
        folder = self.folder / name / ".claude"
        fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
        note = {"pid": pid, "procStart": fields[19], "sessionId": "mine"}
        (folder / "sessions").mkdir(parents=True)
        (folder / "sessions" / f"{pid}.json").write_text(json.dumps(note))
        (folder / "projects" / "work").mkdir(parents=True)
        (folder / "projects" / "work" / "mine.jsonl").write_text("".join(entries))
