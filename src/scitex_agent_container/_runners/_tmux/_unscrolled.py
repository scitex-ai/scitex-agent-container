"""Type into a pane only while nobody scrolls there.

In copy mode tmux still hands a paste to the program, but a key goes to copy mode.
So the text would stand unsent in the input box (measured with tmux 3.4). tmux
itself looks and types in one step here: nobody can start to scroll in between.
"""

from __future__ import annotations

import os
import secrets
import shlex
import subprocess
from typing import Protocol

from ._target import exact_target

_SCROLLED = "sac-somebody-scrolls-there"


class NotTyped(RuntimeError):
    """Nothing was typed into the pane; the text says why."""


class Tmux(Protocol):
    """Runs one tmux command, returns its output and raises when it fails."""

    def __call__(self, *args: str, given: str | None = None) -> str: ...


def _type(tmux: Tmux, target: str, *command: str) -> None:
    said = tmux(
        *["if-shell", "-F", "-t", target, "#{pane_in_mode}"],
        *[f"display-message -p {_SCROLLED}", shlex.join(command)],
    )
    if _SCROLLED in said:
        raise NotTyped("somebody scrolls in this pane")


def paste(tmux: Tmux, target: str, text: str) -> None:
    """Put ``text`` into the pane as one paste, without Enter."""
    name = f"sac-paste-{os.getpid()}-{secrets.token_hex(8)}"
    tmux("load-buffer", "-b", name, "-", given=text)
    try:
        _type(tmux, target, "paste-buffer", "-p", "-r", "-b", name, "-t", target)
    finally:
        tmux("delete-buffer", "-b", name)


def press(tmux: Tmux, target: str, key: str) -> None:
    _type(tmux, target, "send-keys", "-t", target, key)


def _default_server(*args: str, given: str | None = None) -> str:
    done = subprocess.run(
        ["tmux", *args], input=given, text=True, check=False, capture_output=True
    )
    if done.returncode != 0:
        raise NotTyped(f"tmux refused: {done.stderr.strip()}")
    return done.stdout


class UnscrolledInput:
    """The part of ``TmuxManager`` that types only while nobody scrolls."""

    @staticmethod
    def paste_unless_scrolled(session_name: str, text: str) -> None:
        """Paste without submitting; raises :class:`NotTyped` when it could not."""
        paste(_default_server, exact_target(session_name), text)

    @staticmethod
    def press_unless_scrolled(session_name: str, key: str) -> None:
        """Press one key; raises :class:`NotTyped` when it could not."""
        press(_default_server, exact_target(session_name), key)


__all__ = ["NotTyped", "UnscrolledInput", "paste", "press"]
