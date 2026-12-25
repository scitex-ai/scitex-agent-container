"""When did a session last do something? Only reads files, never the screen.

Two traces, the newest counts:

* The transcript of Claude Code and those of its subagents. Several sessions may
  share one project folder, so the folder says nothing. Claude Code writes
  ``~/.claude/sessions/<pid>.json`` with the id of its conversation; the process
  is found below the pane of the session. When that chain breaks, the transcript
  is unknown and nothing is guessed. The time is that of the last entry of the
  agent: Claude Code touches the file, and adds notes, while a session is idle.
* Status files that the session writes itself.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import Callable, Iterable, Iterator, Sequence

import scitex_logging as slogging

logger = slogging.getLogger(__name__)

#: A session that is kept beside an agent of sac and idle on purpose.
IDLE_SUFFIX = "-plain"

#: Entries of a conversation: answers, and prompts or results of tools.
_ALIVE = ("assistant", "user")
_FIRST_BLOCK = 256 * 1024
#: A prompt so many seconds after the last entry begins a new stretch of work.
_PAUSE_S = 60.0


def agent_homes(session: str) -> list[Path]:
    """Where the home of this agent's container lies on the host."""
    from ..cli_pkg._auth_status import _agent_of, _config_for
    from ..runtimes._apptainer_inner_argv_tui import _candidate_transcript_homes

    # stx-allow: fallback (reason: without a readable spec the transcript is unknown, which the output says. The other sessions must still be looked at. The warning goes to stderr, which is the journal for a timer run.)
    try:
        config = _config_for(_agent_of(session))
        return _candidate_transcript_homes(config) if config else []
    except Exception as exc:  # noqa: BLE001
        logger.warning("the home of %s could not be found: %r", session, exc)
        return []


def _mtime(file: Path) -> float | None:
    try:
        return file.stat().st_mtime
    except OSError:
        return None


def entries_from_end(transcript: Path, word: bytes) -> Iterator[dict]:
    """The entries of a transcript that contain ``word``, each once, the last one first."""
    size, block, done = transcript.stat().st_size, _FIRST_BLOCK, 0
    while True:
        with transcript.open("rb") as handle:
            handle.seek(max(0, size - block))
            lines = handle.read(min(size, block)).splitlines()
        # The first line may be cut off, unless the block is the whole file.
        whole = lines if block >= size else lines[1:]
        for line in reversed(whole[: len(whole) - done]):
            if word not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                yield entry
        if block >= size:
            return
        block, done = block * 8, len(whole)


def entry_time(entry: dict) -> float | None:
    try:
        stamp = entry["timestamp"].replace("Z", "+00:00")
        return datetime.fromisoformat(stamp).timestamp()
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def _newest_first(transcript: Path) -> Iterator[tuple[float, dict]]:
    """The answers, prompts and results of the conversation with their times."""
    for entry in entries_from_end(transcript, b'"timestamp"'):
        if entry.get("type") in _ALIVE and (at := entry_time(entry)) is not None:
            yield at, entry


def last_entry(transcript: Path) -> float | None:
    """When the agent last wrote or got something, from the end of its transcript."""
    return next((at for at, _ in _newest_first(transcript)), None)


def _is_prompt(entry: dict) -> bool:
    """True for a message to the agent, not for the result of one of its tools."""
    if entry["type"] != "user":
        return False
    message = entry.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    blocks = content if isinstance(content, list) else []
    return not any(
        isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks
    )


def longest_stretch(transcript: Path, since: float) -> float:
    """Seconds of the longest work in one go after ``since``."""
    entries: dict[float, bool] = {}
    for at, entry in _newest_first(transcript):
        if at <= since:
            break
        entries[at] = _is_prompt(entry)
    longest, begin, before = 0.0, since, since
    for at in sorted(entries):
        if entries[at] and (at - before > _PAUSE_S or before == since):
            begin = at
        longest, before = max(longest, at - begin), at
    return longest


def _newest_entry(transcripts: Iterable[Path]) -> float | None:
    dated = [(at, file) for file in transcripts if (at := _mtime(file)) is not None]
    newest: float | None = None
    for written, file in sorted(dated, reverse=True):
        # No entry is younger than its file.
        if newest is not None and written <= newest:
            break
        try:
            found = last_entry(file)
        except OSError:
            continue
        if found is not None and (newest is None or found > newest):
            newest = found
    return newest


def own_transcripts(home: Path, conversation: str) -> list[Path]:
    """The files of a conversation itself, without those of its subagents."""
    return list((home / ".claude" / "projects").glob(f"*/{conversation}.jsonl"))


@dataclass(frozen=True)
class Signs:
    """Seconds since 1970 of the last traces; ``None`` means unknown."""

    transcript: float | None = None
    status_file: float | None = None

    @property
    def newest(self) -> float | None:
        known = [t for t in (self.transcript, self.status_file) if t is not None]
        return max(known, default=None)

    def minutes(self, now: float) -> dict[str, int | None]:
        return {
            name: None if at is None else int(max(0.0, now - at) // 60)
            for name, at in (
                ("transcript", self.transcript),
                ("status_file", self.status_file),
            )
        }


@dataclass
class Life:
    """The traces of the sessions of this host; processes are listed once."""

    status_files: Sequence[str] = ()
    proc: Path = Path("/proc")
    home: Path = field(default_factory=Path.home)
    homes_of: Callable[[str], list[Path]] = agent_homes

    def signs(self, session: str, pane_pid: int | None) -> Signs:
        named = [p.replace("{name}", session) for p in self.status_files]
        written = [_mtime(Path(name).expanduser()) for name in named]
        return Signs(
            transcript=self._transcript(session, pane_pid),
            status_file=max((at for at in written if at is not None), default=None),
        )

    @cached_property
    def _children(self) -> dict[int, list[int]]:
        children: dict[int, list[int]] = defaultdict(list)
        for folder in self.proc.glob("[0-9]*"):
            fields = self._stat(int(folder.name))
            if fields:
                children[int(fields[1])].append(int(folder.name))
        return children

    def _stat(self, pid: int) -> list[str]:
        """The fields of ``/proc/<pid>/stat`` behind the name of the program."""
        try:
            text = (self.proc / str(pid) / "stat").read_text(errors="replace")
        except OSError:
            return []
        return text.rpartition(")")[2].split()

    def _pids(self, pid: int) -> list[str]:
        """The numbers of a process, the last one as it is inside its container."""
        try:
            status = (self.proc / str(pid) / "status").read_text(errors="replace")
        except OSError:
            return []
        rows = [row for row in status.splitlines() if row.startswith("NSpid:")]
        return rows[0].split()[1:] if rows else []

    def _conversation(self, pid: int, homes: list[Path]) -> tuple[Path, str] | None:
        """The home and conversation id that Claude Code noted for this process."""
        pids = self._pids(pid)
        started = self._stat(pid)[19:20]
        for home in homes if len(pids) > 1 else [self.home]:
            if not pids:
                return None
            file = home / ".claude" / "sessions" / f"{pids[-1]}.json"
            try:
                noted = json.loads(file.read_text(encoding="utf-8"))
                # The number may belong to an older process: the start must agree.
                if [str(noted["procStart"])] == started:
                    return home, str(noted["sessionId"])
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return None

    def _claude(
        self, session: str, pane_pid: int | None
    ) -> tuple[int, Path, str] | None:
        """The Claude Code of this pane: its process, home and conversation."""
        if pane_pid is None:
            return None
        homes = self.homes_of(session)
        level = [pane_pid]
        while level:
            # A claude that the session itself started stands further down.
            found = [
                (pid, *c) for pid in level if (c := self._conversation(pid, homes))
            ]
            if found:
                return found[0] if len(found) == 1 else None
            level = [child for pid in level for child in self._children[pid]]
        return None

    def conversation(
        self, session: str, pane_pid: int | None
    ) -> tuple[Path, str] | None:
        """The home and the conversation id of the Claude Code of this pane."""
        claude = self._claude(session, pane_pid)
        return claude[1:] if claude else None

    def in_front(self, session: str, pane_pid: int | None) -> bool:
        """Is Claude Code the program that gets the keys of this pane now?

        Its picture may stay on the screen after it was stopped or has ended. The
        kernel knows which processes stand in front of the terminal.
        """
        claude = self._claude(session, pane_pid)
        if claude is None or pane_pid is None:
            return False
        # Behind the name: state, parent, group, session, terminal, group in front.
        own, pane = self._stat(claude[0]), self._stat(pane_pid)
        if len(own) < 6 or len(pane) < 6 or own[0] in "TtZX":
            return False
        return (own[2], own[4]) == (pane[5], pane[4])

    def worked_since(self, session: str, pane_pid: int | None, since: float) -> float:
        """Seconds that the agent or a subagent worked in one go after ``since``."""
        longest = 0.0
        for file in self._transcripts(session, pane_pid):
            if (_mtime(file) or 0.0) <= since:
                continue
            try:
                longest = max(longest, longest_stretch(file, since))
            except OSError:
                continue
        return longest

    def _transcript(self, session: str, pane_pid: int | None) -> float | None:
        return _newest_entry(self._transcripts(session, pane_pid))

    def _transcripts(self, session: str, pane_pid: int | None) -> list[Path]:
        """The transcript of this conversation, then those of its subagents."""
        claude = self._claude(session, pane_pid)
        if claude is None:
            return []
        _, home, conversation = claude
        own = own_transcripts(home, conversation)
        projects = home / ".claude" / "projects"
        helpers = projects.glob(f"*/{conversation}/subagents/**/*.jsonl")
        return [*own, *helpers] if own else []


__all__ = [
    "IDLE_SUFFIX",
    "Life",
    "Signs",
    "agent_homes",
    "entries_from_end",
    "entry_time",
    "own_transcripts",
]
