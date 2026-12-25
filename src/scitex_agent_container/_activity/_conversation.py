"""Model, effort, last activity and account of one running agent, read from its files."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

import scitex_logging as slogging

from .._screens._life import Life, entries_from_end, entry_time, own_transcripts
from ._accounts import Account, claude_account, codex_account
from ._processes import CODEX, Process

logger = slogging.getLogger(__name__)

#: Entries of a Codex conversation that come from the agent or go to it.
_CODEX_ALIVE = ("response_item", "event_msg", "turn_context")


@dataclass
class Facts:
    """``None`` means not known."""

    model: str | None = None
    effort: str | None = None
    last: float | None = None
    account: Account | None = None


def _environment(proc: Path, pid: int) -> dict[str, str] | None:
    from ..cli_pkg._helpers._agent_observation_io import process_environment

    try:
        return process_environment(proc / str(pid))
    except (OSError, ValueError) as exc:
        logger.warning("process %d could not be read: %s", pid, type(exc).__name__)
        return None


def _inside(proc: Path, pid: int, path: str) -> Path:
    """``path`` as the process sees it, also when it runs in a container."""
    return proc / str(pid) / "root" / path.lstrip("/")


def read_facts(process: Process, homes: list[Path], proc: Path = Path("/proc")) -> Facts:
    """``homes`` are further places where the home of its container may lie."""
    environment = _environment(proc, process.pid)
    if process.program == CODEX:
        return _codex(process.pid, environment, proc)
    return _claude(process.pid, environment, homes, proc)


def _claude(
    pid: int, environment: Mapping[str, str] | None, homes: list[Path], proc: Path
) -> Facts:
    places = list(homes)
    if environment and environment.get("HOME"):
        home = _inside(proc, pid, environment["HOME"])
        folder = Path(environment.get("CLAUDE_CONFIG_DIR") or "")
        if folder.name == ".claude":
            home = _inside(proc, pid, str(folder.parent))
        places.insert(0, home)
    facts = Facts()
    if environment is not None and places:
        facts.account = claude_account(environment, places[0])
    for place in places:
        life = Life(proc=proc, home=place, homes_of=lambda session, at=place: [at])
        found = life.conversation("", pid)
        if found:
            facts.last = life.signs("", pid).transcript
            facts.model, facts.effort = _last_answer(own_transcripts(*found))
            break
    return facts


def _last_answer(transcripts: list[Path]) -> tuple[str | None, str | None]:
    """Model and effort of the last answer in the conversation itself."""
    for file in transcripts:
        try:
            for entry in entries_from_end(file, b'"assistant"'):
                said = entry.get("message")
                model = said.get("model") if isinstance(said, dict) else None
                # "<synthetic>" is a message of the program, not an answer.
                if entry.get("type") == "assistant" and _text(model) and model[0] != "<":
                    return model, _text(entry.get("effort"))
        except OSError:
            continue
    return None, None


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _codex(pid: int, environment: Mapping[str, str] | None, proc: Path) -> Facts:
    facts = Facts()
    if environment is not None:
        home = environment.get("CODEX_HOME") or f"{environment.get('HOME', '')}/.codex"
        facts.account = codex_account(_inside(proc, pid, home))
    rollout = _open_rollout(proc / str(pid) / "fd")
    if rollout is None:
        return facts
    try:
        for entry in entries_from_end(rollout, b'"timestamp"'):
            if facts.last is None and entry.get("type") in _CODEX_ALIVE:
                facts.last = entry_time(entry)
            if entry.get("type") == "turn_context":
                turn = entry.get("payload") or {}
                facts.model = _text(turn.get("model"))
                facts.effort = _text(turn.get("effort"))
                break
    except OSError as exc:
        logger.warning("a Codex conversation could not be read: %s", exc)
    return facts


def _open_rollout(descriptors: Path) -> Path | None:
    """The one conversation of a person or of sac that this Codex holds open."""
    from ..runtimes._codex_activity import CodexActivityError
    from ..runtimes._codex_activity_binding import _cli_root_header

    found: dict[tuple[int, int], Path] = {}
    try:
        for handle in sorted(descriptors.iterdir()):
            name = handle.readlink().name
            if not (name.startswith("rollout-") and name.endswith(".jsonl")):
                continue
            header = _cli_root_header(handle)
            if header:
                found[header[1]] = handle
    except (OSError, CodexActivityError) as exc:
        logger.warning("the files of a Codex could not be read: %s", type(exc).__name__)
        return None
    return next(iter(found.values())) if len(found) == 1 else None


__all__ = ["Facts", "read_facts"]
