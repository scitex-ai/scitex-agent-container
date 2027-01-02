"""Does waking work on this computer? The first broken stage is named.

It drops a text into a folder of its own and runs the same command as the timer. The
"agents" are two :mod:`._stand_in` windows on a tmux server of its own, so no agent
gets anything. Of the real folders it only looks how long their texts have waited.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .._screens import Screens, ScreenUnreadable
from ._folder import DELIVERED, folder_problem, state_file, texts_in
from ._settings import Settings, WakeConfigError
from ._text import Refused, named, printable
from ._window import why_not_now

#: A text at the head of its queue that no run looked at for so long.
UNTOUCHED_MIN = 10
_START_S = 20.0
_RUN_S = 300.0


@dataclass(frozen=True)
class Stage:
    """One step on the way of a text; ``problem`` is "" when it works."""

    name: str
    problem: str = ""


def check_wake() -> list[Stage]:
    """All stages in their order. A stage that could not be reached is left out."""
    try:
        settings = Settings.load()
    except WakeConfigError as exc:
        return [Stage("config", str(exc))]
    unset = "" if settings.folders else "wake.folders is not set in config.yaml"
    stages = [Stage("config", unset)]
    bad = [f"{f}: {why}" for f in settings.folders if (why := folder_problem(f))]
    stages.append(Stage("folders", "; ".join(bad)))
    if settings.folders and not bad:
        stages.append(Stage("timer", _untouched(settings, time.time())))
    with tempfile.TemporaryDirectory(prefix="sac-validate-wake-") as folder:
        for kind in ("claude", "codex"):
            home = Path(folder) / kind
            home.mkdir()
            stages.extend(_way_to(kind, home, settings))
    return stages


def _untouched(settings: Settings, now: float) -> str:
    """The first text that waits although it is its turn, "" for none."""
    for folder in settings.folders:
        seen = set()
        for path, info in texts_in(folder):
            try:
                agent, _ = named(path.name)
            except Refused:
                agent = path.name  # a run would have refused it at once
            if agent in seen:
                continue
            seen.add(agent)
            state = state_file(path)
            looked = state.stat().st_mtime if state.exists() else info.st_mtime
            minutes = int((now - looked) // 60)
            if minutes >= UNTOUCHED_MIN:
                return f"no run has looked at {printable(path.name)} for {minutes} min"
    return ""


@contextmanager
def stand_in(kind: str, home: Path, name: str) -> Iterator[Screens]:
    """A tmux server of its own with one stand-in window; ends with the block."""
    screens = Screens(f"sac-validate-wake-{os.getpid()}-{uuid.uuid4().hex[:8]}")
    program = Path(__file__).with_name("_stand_in.py")
    command = [sys.executable, "-I", str(program), kind, str(home)]
    size = ["-x", "100", "-y", "50"]
    socket = None
    try:
        # sac's own answer when there is no tmux, and not a trace of a user's file.
        screens._tmux(
            *["-f", "/dev/null", "new-session", "-d", "-s", name, *size, "--"], *command
        )
        socket = Path(screens._tmux("display-message", "-p", "#{socket_path}").strip())
        yield screens
    finally:
        try:
            screens._tmux("kill-server")
        except ScreenUnreadable:
            pass  # it never started, or has ended with its only window
        if socket is not None:
            socket.unlink(missing_ok=True)


def _way_to(kind: str, home: Path, settings: Settings) -> Iterator[Stage]:
    """The stages of one text to one kind of window."""
    agent = f"check-{kind}"
    try:
        with stand_in(kind, home, agent) as screens:
            yield Stage(f"{kind}: tmux")
            yield (window := Stage(f"{kind}: window", _until_ready(screens, agent)))
            if not window.problem:
                yield from _one_text(kind, home, agent, screens, settings)
    except ScreenUnreadable as exc:
        yield Stage(f"{kind}: tmux", str(exc))


def _until_ready(screens: Screens, agent: str) -> str:
    end = time.monotonic() + _START_S
    while (why := why_not_now(screens, agent)) and time.monotonic() < end:
        time.sleep(0.1)
    return why or ""


def _one_text(
    kind: str, home: Path, agent: str, screens: Screens, settings: Settings
) -> Iterator[Stage]:
    folder = home / "wake"
    folder.mkdir(mode=0o700)
    long = min(settings.text_bytes, settings.part_bytes * 5 // 2)
    text = ("0123456789" * (long // 10 + 1))[:long]
    file = folder / f"{agent}--check.txt"
    file.write_text(text)
    old = time.time() - settings.settle_seconds - 1
    os.utime(file, (old, old))
    outcome, problem = _run_as_the_timer(folder, str(screens.socket_name))
    yield Stage(f"{kind}: command", problem)
    if problem:
        return
    taken = outcome.get("result") == DELIVERED
    yield Stage(f"{kind}: typing", "" if taken else str(outcome.get("reason")))
    if not taken:
        return
    sent = [json.loads(row) for row in (home / "sent").read_text().splitlines()]
    got = "".join(part.split(") ", 1)[-1] for part in sent)
    parts = f"{len(sent)} of {outcome.get('parts')} parts, {len(got)} of {long} bytes"
    yield Stage(f"{kind}: whole text", "" if got == text else f"arrived: {parts}")
    receipt = file.with_name(f"{file.name}.{DELIVERED}")
    kept = receipt.is_file() and not file.exists()
    yield Stage(f"{kind}: receipt", "" if kept else f"no {receipt.name}")


def _run_as_the_timer(folder: Path, socket: str) -> tuple[dict, str]:
    """The answer of the command for the one text, and what is wrong with it."""
    command = [sys.executable, "-m", "scitex_agent_container", "agents"]
    options = [str(folder), "--socket", socket, "--apply", "--json"]
    try:
        done = subprocess.run(
            [*command, "send-from-folder", *options],
            capture_output=True,
            text=True,
            timeout=_RUN_S,
        )
        return json.loads(done.stdout)["texts"][0], ""
    except subprocess.TimeoutExpired:
        return {}, f"no answer within {_RUN_S:.0f} s"
    except (ValueError, KeyError, IndexError):
        said = (done.stderr.strip().splitlines() or ["nothing"])[-1]
        return {}, f"exit status {done.returncode}, it said: {said}"


__all__ = ["Stage", "check_wake", "stand_in"]
