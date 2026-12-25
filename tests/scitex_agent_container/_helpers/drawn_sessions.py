"""Real tmux sessions on an own server, each a small program that draws a menu.

The program writes down every key it gets. After a key it shows another screen
when there is one. Never the default tmux server: real agents live there.
"""

from __future__ import annotations

import os
import subprocess
import time
import uuid
from pathlib import Path

LIMIT_MENU = """\
● Reading the results of the last run
▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔
  What do you want to do?
  ❯ 1. Stop and wait for limit to reset
    2. Wait here, then continue automatically at Dec 29, 8am
    3. Add funds to continue with usage credits
  Enter to confirm · Esc to cancel
"""
PERMISSION = """\
 │ rm -r build
╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
 This shell -c script runs rm and could not be checked
 Do you want to proceed?
 ❯ 1. Yes
   2. No
 ↑ 73 more lines
 tab to amend · ctrl+x ctrl+k twice to stop background agents · esc to cancel
 You are the example agent, restarted (ma… ─
"""
RESUME = """\
 This session is 5h 12m old and 312k tokens.
 ❯ 1. Resume from summary (recommended)
   2. Resume full session as-is
   3. Don't ask me again
 Enter to confirm · Esc to cancel
"""
#: sac answers it never; it is told after ten minutes.
OTHER_QUESTION = """\
 Which colour do you want?
 ❯ 1. Red
   2. Blue
 Enter to select · Esc to cancel
"""
INPUT_BOX = """\
────────────────────────────────────────
❯\u00a0
────────────────────────────────────────
  ⏵⏵ bypass permissions on (shift+tab to cycle)
"""
IDLE = "● Done, the report is written.\n" + INPUT_BOX
WORKING = "✻ Wandering… (12s · ↓ 815 tokens)\n" + INPUT_BOX

_PROGRAM = r"""
cd "$1"; shown=
stty -echo -icanon min 1 time 0  # like Claude Code; else a key can get lost
while :; do
    now=$(cat screen; echo .)
    [ "$now" = "$shown" ] || { shown=$now; printf '\033[H\033[2J\033[3J%s' "${now%.}"; }
    [ -f asked ] && mv asked answered
    # A key that comes as the time runs out is in $key although rc says timeout.
    IFS= read -rsN1 -t 0.05 key; rc=$?
    [ -z "$key" ] && { [ $rc -gt 128 ] && continue; exit; }
    [ "$key" = $'\n' ] && key=
    printf '%q\n' "$key" >> keys
    [ -f after ] && mv after screen
done
"""


class DrawnSessions:
    """``add`` starts a session, ``keys`` tells which keys its program got."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.socket = f"sac-screens-{os.getpid()}-{uuid.uuid4().hex[:8]}"

    def tmux(self, *args: str) -> str:
        return subprocess.run(
            ["tmux", "-u", "-L", self.socket, *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        ).stdout

    def add(self, name: str, screen: str, after: str | None = None) -> None:
        home = self.folder / name
        home.mkdir()
        self.draw(name, screen)
        if after is not None:
            (home / "after").write_text(after, encoding="utf-8")
        size = ["-x", "90", "-y", "30"]
        program = ["bash", "--norc", "-c", _PROGRAM, "bash", str(home)]
        no_config = ["-f", "/dev/null"]
        self.tmux(*no_config, "new-session", "-d", "-s", name, *size, "--", *program)
        self.wait_until_drawn(name)

    def draw(self, name: str, screen: str) -> None:
        new = self.folder / name / "new"
        new.write_text(screen, encoding="utf-8")
        new.replace(self.folder / name / "screen")

    def redraw(self, name: str, screen: str) -> None:
        self.draw(name, screen)
        self.wait_until_drawn(name)

    def wait_until_drawn(self, name: str) -> None:
        wanted = (self.folder / name / "screen").read_text(encoding="utf-8")
        wanted_words = wanted.replace("\u00a0", " ").split()
        end = time.monotonic() + 20
        while True:
            shown = self.tmux("capture-pane", "-p", "-t", f"={name}:")
            if shown.replace("\u00a0", " ").split() == wanted_words:
                return
            if time.monotonic() > end:
                raise RuntimeError(f"{name} shows {shown!r}")
            time.sleep(0.05)

    def settle(self) -> None:
        """Wait until every program has read its keys and drawn its screen."""
        for name in self.tmux("list-sessions", "-F", "#{session_name}").split():
            for _ in range(3):
                asked = self.folder / name / "asked"
                asked.touch()
                end = time.monotonic() + 20
                while asked.exists():
                    if time.monotonic() > end:
                        raise RuntimeError(f"{name} does not run")
                    time.sleep(0.02)
            self.wait_until_drawn(name)

    def keys(self, name: str) -> list[str]:
        """The keys in the words of bash: ``$'\\E'`` is Esc, ``''`` is Enter."""
        log = self.folder / name / "keys"
        return log.read_text().split() if log.exists() else []

    def close(self) -> None:
        subprocess.run(
            ["tmux", "-L", self.socket, "kill-server"], capture_output=True, timeout=30
        )
        folder = Path(os.environ.get("TMUX_TMPDIR", "/tmp")) / f"tmux-{os.getuid()}"
        (folder / self.socket).unlink(missing_ok=True)
