"""Runs of ``check_screens`` at chosen times against drawn sessions."""

from __future__ import annotations

import sys
from pathlib import Path

from scitex_agent_container._account.claude_tokens import TokenState
from scitex_agent_container._screens import Quota, Screens, check_screens

MINUTE = 60.0
T0 = 1_800_000_000.0
FREE = TokenState(True, used_7d=0.1)


class Watch:
    """``look(minutes)`` is one run at that time; ``heard`` are the alarms."""

    def __init__(self, drawn, tmp_path: Path):
        self.drawn = drawn
        self.tmp_path = tmp_path
        self.states = {"main": FREE}
        self.agents: set[str] = set()
        self.before_quota = lambda: None
        script = tmp_path / "alarm.py"
        script.write_text(
            "import sys; open(sys.argv[1], 'a').write(sys.stdin.read() + '--\\n')"
        )
        self.command = f"{sys.executable} {script} {tmp_path / 'heard'}"

    def read(self, pattern):
        self.before_quota()
        return {Path("/logins") / n / "token": s for n, s in self.states.items()}

    def look(self, minutes: float = 0, *patterns: str, **options):
        options = {
            "apply": True,
            "alarm_command": self.command,
            "screens": Screens(self.drawn.socket),
            **options,
        }
        return check_screens(
            patterns or ("cc-*",),
            account="main",
            quota=Quota(read=self.read),
            is_agent=self.agents.__contains__,
            agent_account=lambda name: "",
            memory=self.tmp_path / "memory.json",
            now=T0 + minutes * MINUTE,
            sleep=lambda seconds: self.drawn.settle(),
            **options,
        )

    def keys(self, name: str) -> list[str]:
        self.drawn.settle()
        return self.drawn.keys(name)

    @property
    def heard(self) -> list[str]:
        file = self.tmp_path / "heard"
        return file.read_text().split("--\n")[:-1] if file.exists() else []
