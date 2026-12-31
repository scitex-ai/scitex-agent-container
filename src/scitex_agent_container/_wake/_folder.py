"""One run over the wake folders.

``NAME--ID.txt`` becomes ``.delivered`` or ``.failed``. Until then, and for a failed
text, ``NAME--ID.txt.state`` says how often it was tried, how many parts the agent
already has, and why the last try did not work.

An agent gets one text per run, the oldest first. A text that its window refuses keeps
its place, so that texts never overtake each other.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator, Sequence

from .._screens import Screens
from ._settings import Settings
from ._text import Refused, named, parts_of, printable, refuse_unless_plain, text_in
from ._window import type_part, why_not_now, window_of

DELIVERED, RETRY, FAILED = "delivered", "retry", "failed"
#: Nothing was tried: it is not its turn yet, or this run only looks.
WAITING, READY = "waiting", "ready"
#: The folder itself cannot be used.
FOLDER = "folder-problem"

_NO_WINDOW = "the agent has no window on this tmux server"


@dataclass(frozen=True)
class Outcome:
    """What became of one text, never the text itself."""

    file: str
    result: str
    reason: str = ""
    agent: str = ""
    tries: int = 0
    parts: int = 0
    parts_done: int = 0


@dataclass
class _State:
    digest: str
    tries: int = 0
    parts_done: int = 0
    reason: str = ""

    @classmethod
    def read(cls, path: Path, digest: str) -> _State:
        """What is known of this very text; another text under its name begins anew."""
        try:
            known = json.loads(state_file(path).read_text(encoding="utf-8"))
            state = cls(known["digest"], int(known["tries"]), int(known["parts_done"]))
        except (OSError, ValueError, KeyError, TypeError):
            return cls(digest)
        return state if state.digest == digest else cls(digest)

    def write(self, path: Path) -> None:
        new = path.with_name(f".{path.name}.state.new")
        new.write_text(json.dumps(vars(self)), encoding="utf-8")
        new.replace(state_file(path))


def state_file(path: Path) -> Path:
    return path.with_name(f"{path.name}.state")


def texts_in(folder: Path) -> list[tuple[Path, os.stat_result]]:
    """The files of ``folder`` that wait, the oldest first."""
    with os.scandir(folder) as entries:
        found = [
            (Path(entry.path), entry.stat(follow_symlinks=False))
            for entry in entries
            if entry.name.endswith(".txt") and not entry.name.startswith(".")
        ]
    return sorted(found, key=lambda one: (one[1].st_mtime_ns, one[0].name))


@dataclass
class _Run:
    settings: Settings
    screens: Screens
    apply: bool
    sleep: Callable[[float], None]
    sessions: Sequence[str]
    #: Agents that had their text in this run.
    served: set[str] = field(default_factory=set)

    def folder(self, folder: Path) -> Iterator[Outcome]:
        for path, info in texts_in(folder):
            yield self._file(path, info)

    def _file(self, path: Path, info: os.stat_result) -> Outcome:
        agent = ""
        try:
            agent, id_ = named(path.name)
            refuse_unless_plain(info)
            if 0 <= time.time() - info.st_mtime < self.settings.settle_seconds:
                return Outcome(str(path), WAITING, "it may still be written", agent)
            text = text_in(path, self.settings.text_bytes)
        except Refused as exc:
            return self._fail(path, Outcome(str(path), FAILED, str(exc), agent))
        parts = parts_of(text, id_, self.settings.part_bytes)
        state = _State.read(path, hashlib.sha256("\0".join(parts).encode()).hexdigest())

        def told(result: str, why: str = "") -> Outcome:
            known = (state.tries, len(parts), state.parts_done)
            return Outcome(str(path), result, why, agent, *known)

        if agent in self.served:
            return told(WAITING, "an earlier text comes first")
        self.served.add(agent)
        session = window_of(agent, self.sessions)
        if not self.apply:
            why = why_not_now(self.screens, session) if session else _NO_WINDOW
            return told(RETRY, why) if why else told(READY)
        why = self._type(path, session, state, parts)
        if why is None:
            os.replace(path, f"{path}.{DELIVERED}")
            state_file(path).unlink(missing_ok=True)
            return told(DELIVERED)
        if state.tries < self.settings.tries:
            state.reason = why
            state.write(path)
            return told(RETRY, why)
        return self._fail(path, told(FAILED, f"{why}; tried {state.tries} times"))

    def _type(
        self, path: Path, session: str | None, state: _State, parts: list[str]
    ) -> str | None:
        """Type the parts that the agent does not have; None once it has them all."""
        state.tries += 1
        # Written before anything is typed: when it cannot be, for example on a full
        # disk, the next run would type the same text again, minute after minute.
        state.write(path)
        if session is None:
            return _NO_WINDOW
        for part in parts[state.parts_done :]:
            why = type_part(self.screens, session, part, self.sleep)
            if why is not None:
                return why
            state.parts_done += 1
            state.write(path)
        return None

    def _fail(self, path: Path, outcome: Outcome) -> Outcome:
        if self.apply:
            os.replace(path, f"{path}.{FAILED}")
            _State("", outcome.tries, outcome.parts_done, outcome.reason).write(path)
            self._report(path, outcome)
        return outcome

    def _report(self, path: Path, outcome: Outcome) -> None:
        """Lay a text for the agent that hears of failures into the same folder."""
        to = self.settings.report_to
        if not to or to == outcome.agent:
            return
        name = f"{to}--failed-{time.time_ns()}.txt"
        new = path.with_name(f".{name}.new")
        new.write_text(
            f"The text {printable(path.name)} in {path.parent} was not delivered: "
            f"{outcome.reason}.",
            encoding="utf-8",
        )
        new.replace(path.with_name(name))


def folder_problem(folder: Path) -> str | None:
    """Why ``folder`` cannot be used, or None."""
    try:
        info = folder.stat()
    except OSError as exc:
        return f"the folder cannot be read ({type(exc).__name__})"
    if not stat.S_ISDIR(info.st_mode):
        return "it is not a folder"
    if info.st_mode & stat.S_IWOTH:
        return "every user of this computer may write there"
    if not os.access(folder, os.R_OK | os.W_OK | os.X_OK):
        return "sac may not read and write there"
    return None


def _work_in(run: _Run, folder: Path) -> Iterator[Outcome]:
    problem = folder_problem(folder)
    if problem:
        yield Outcome(str(folder), FOLDER, problem)
        return
    handle = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield from run.folder(folder)
    except BlockingIOError:
        yield Outcome(str(folder), WAITING, "another run works here")
    except OSError as exc:
        why = f"reading or writing failed there ({exc.strerror})"
        yield Outcome(str(folder), FOLDER, why)
    finally:
        os.close(handle)


def wake_from_folders(
    settings: Settings,
    screens: Screens,
    *,
    apply: bool,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Outcome]:
    """One run. Without ``apply`` it only looks. Raises ``ScreenUnreadable``."""
    run = _Run(settings, screens, apply, sleep, screens.names())
    return [one for folder in settings.folders for one in _work_in(run, folder)]


__all__ = [
    "DELIVERED",
    "FAILED",
    "FOLDER",
    "READY",
    "RETRY",
    "WAITING",
    "Outcome",
    "folder_problem",
    "state_file",
    "texts_in",
    "wake_from_folders",
]
