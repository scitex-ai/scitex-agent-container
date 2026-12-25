"""Read the sessions of one tmux server and press keys in them."""

from __future__ import annotations

import os
import secrets
import subprocess
from dataclasses import dataclass

from .._runners._tmux._target import exact_target
from .._runners._tmux._tmux_probe import list_sessions_activity

_TIMEOUT_S = 10


class ScreenUnreadable(RuntimeError):
    """tmux did not answer for this session or for the whole server."""


@dataclass(frozen=True)
class Screen:
    """What the active pane of a session shows."""

    text: str
    pane: str
    #: Somebody scrolls there (tmux copy mode): keys would not reach the program.
    scrolled: bool = False
    #: The process that tmux started in this pane.
    pid: int | None = None

    @property
    def place(self) -> str:
        """This pane with this process; tmux counts its panes anew after a restart."""
        return f"{self.pane} {self.pid}"


@dataclass(frozen=True)
class Pane:
    """One pane of the server, also when its window is not in front."""

    session: str
    #: Window and pane as people count them: "0.1".
    place: str
    pane: str
    pid: int


@dataclass(frozen=True)
class Screens:
    """The tmux server ``tmux -L socket_name``; the default one without a name."""

    socket_name: str | None = None

    def _tmux(self, *args: str, given: str | None = None) -> str:
        # -u: without a UTF-8 locale (a systemd unit) tmux would print "_" for signs.
        server = ["-u", *(["-L", self.socket_name] if self.socket_name else [])]
        try:
            done = subprocess.run(
                ["tmux", *server, *args],
                input=given,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=_TIMEOUT_S,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ScreenUnreadable(f"tmux: {type(exc).__name__}") from exc
        if done.returncode:
            raise ScreenUnreadable(done.stderr.strip() or f"tmux: {done.returncode}")
        return done.stdout

    def names(self) -> list[str]:
        sessions = list_sessions_activity(socket_name=self.socket_name)
        if sessions is None:
            raise ScreenUnreadable("tmux did not list its sessions")
        return sorted(sessions)

    def panes(self) -> list[Pane]:
        """Every pane of every session, once each."""
        if not self.names():  # also: no server runs
            return []
        form = "#{session_name}\t#{window_index}.#{pane_index}\t#{pane_id}\t#{pane_pid}"
        found: dict[str, Pane] = {}
        for row in self._tmux("list-panes", "-a", "-F", form).splitlines():
            session, place, pane, pid = row.split("\t")
            # Two sessions can share a window; its panes belong to the first.
            found.setdefault(pane, Pane(session, place, pane, int(pid)))
        return list(found.values())

    def read(self, session: str) -> Screen:
        at = ["-t", exact_target(session)]
        head, _, text = self._tmux(
            *[
                "display-message",
                "-p",
                *at,
                "#{pane_id} #{pane_pid} #{pane_in_mode}",
                ";",
            ],
            *["capture-pane", "-p", "-J", *at],
        ).partition("\n")
        pane, pid, mode = [*head.split(" "), "", ""][:3]
        if not pane.startswith("%"):
            raise ScreenUnreadable(f"tmux answered {head!r}")
        return Screen(
            text,
            pane,
            scrolled=mode not in ("", "0"),
            pid=int(pid) if pid.isdigit() else None,
        )

    def styled(self, pane: str) -> str:
        """The text of ``pane`` with its colours and styles as escape codes."""
        return self._tmux("capture-pane", "-p", "-e", "-J", "-t", pane)

    def press(self, screen: Screen, key: str) -> None:
        self.press_in(screen.pane, key)

    def press_in(self, pane: str, key: str) -> None:
        self._tmux("send-keys", "-t", pane, key)

    def paste(self, pane: str, text: str) -> None:
        """Put ``text`` into the pane as one paste, without Enter."""
        name = f"sac-{os.getpid()}-{secrets.token_hex(4)}"
        self._tmux("load-buffer", "-b", name, "-", given=text)
        self._tmux("paste-buffer", "-d", "-p", "-r", "-b", name, "-t", pane)


__all__ = ["Pane", "Screen", "ScreenUnreadable", "Screens"]
