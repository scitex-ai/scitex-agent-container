"""A tmux session with an input box like that of Claude Code: it takes a paste."""

from __future__ import annotations

import shlex
import sys
import time
from pathlib import Path

GREY = "\x1b[2mTry a suggestion\x1b[0m"
#: The same with the cursor of Claude Code on its first sign.
GREY_WITH_CURSOR = "\x1b[7mT\x1b[27m\x1b[2mry a suggestion\x1b[0m"

_PROGRAM = r"""
import os, select, sys, termios, tty
home, hint, kept = sys.argv[1:4]
tty.setraw(0)
os.write(1, b"\x1b[?2004h")
text, works = kept, False
def draw():
    line = "\x1b[39m\u276f\u00a0" + (text or hint)
    rule = "\u2500" * 60
    head = "\u273b Wandering\u2026 (12s \u00b7 \u2193 815 tokens)" if works else "\u25cf Done."
    rows = [head, rule, line, rule, "  bypass permissions on"]
    os.write(1, ("\x1b[H\x1b[2J" + "\r\n".join(rows)).encode())
draw()
while True:
    data = os.read(0, 65536).decode()
    data = data.replace("\x1b[200~", "").replace("\x1b[201~", "")
    for sign in data:
        if sign == "\r" and os.path.exists(os.path.join(home, "deaf")):
            continue
        if sign == "\r":
            open(os.path.join(home, "sent"), "a").write(text + "\n")
            text, works = "", os.path.exists(os.path.join(home, "works"))
        elif sign == "\x03":
            text = ""
        else:
            text += sign
    draw()
"""


def add_box(drawn, name: str, hint: str = "", kept: str = "", works: bool = True):
    """Start session ``name``. ``kept`` is text that somebody typed and left there."""
    home = drawn.folder / name
    home.mkdir()
    (home / "program.py").write_text(_PROGRAM, encoding="utf-8")
    if works:
        (home / "works").touch()
    start(drawn, name, shlex.join(program_of(home, hint, kept)))


def program_of(home: Path, hint: str = "", kept: str = "") -> list[str]:
    return [sys.executable, "-I", str(home / "program.py"), str(home), hint, kept]


def add_box_below_a_shell(drawn, name: str) -> None:
    """The same, started by hand in a shell that takes over when it stops."""
    home = drawn.folder / name
    home.mkdir()
    (home / "program.py").write_text(_PROGRAM, encoding="utf-8")
    shell = "PS1='$ ' exec bash --norc -i"
    drawn.tmux("-f", "/dev/null", "new-session", "-d", "-s", name, "sh", "-c", shell)
    drawn.tmux("send-keys", "-t", name, shlex.join(program_of(home)), "Enter")
    wait_for(drawn, name, "bypass permissions on")


def start(drawn, name: str, command: str) -> None:
    size = ["-x", "90", "-y", "30"]
    drawn.tmux("-f", "/dev/null", "new-session", "-d", "-s", name, *size, command)
    wait_for(drawn, name, "bypass permissions on")


def screen_of(drawn, name: str) -> str:
    return drawn.tmux("capture-pane", "-p", "-J", "-t", name)


def wait_for(drawn, name: str, words: str) -> None:
    end = time.monotonic() + 20
    while words not in screen_of(drawn, name):
        if time.monotonic() > end:
            raise RuntimeError(f"{name} does not show {words!r}")
        time.sleep(0.05)


def sent(drawn, name: str) -> list[str]:
    file: Path = drawn.folder / name / "sent"
    return file.read_text().splitlines() if file.exists() else []
