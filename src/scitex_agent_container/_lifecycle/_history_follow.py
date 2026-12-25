"""Let the conversation follow an agent from Claude Code to Codex and back.

Each harness keeps its own sessions, so an agent started with another
``--engine`` used to begin empty. A start now looks at both stores. When the
newer conversation belongs to the other harness, it is converted
(:mod:`.._history`) and continued.

Nothing happens for ``session: fresh``, for an explicit ``--resume ID``, or for
an agent that never changed its harness. A conversation that cannot be converted
refuses the start: an agent that forgot everything looks like one that works.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import scitex_logging as slogging

from .._history._convert import (
    CONVERTER_SHA256,
    Converted,
    HistoryError,
    convert_history,
)

logger = slogging.getLogger(__name__)

__all__ = ["check_history_can_follow", "follow_history", "why_history_stays"]

_STORE = {
    "anthropic": "claude",
    "claude": "claude",
    "claude-code": "claude",
    "codex": "codex",
}
#: ``claude.resume_id`` names a session from before a change of harness, or none.
#: This file says in which session of each harness that conversation goes on.
_NOTE = "harness_sessions.json"


@dataclass(frozen=True)
class _Stores:
    """Where one agent keeps the sessions of both harnesses, on the host."""

    claude: list[Path]
    codex: Path
    workdir: Path


def _stores(config: Any, state_dir: Path) -> _Stores:
    from ..runtimes._apptainer_codex_env import resolve_codex_home
    from ..runtimes._apptainer_inner_argv_tui import _candidate_transcript_homes
    from ._twin import _container_home_dir

    # The first home is the one a new session is written to.
    homes = [_container_home_dir(config, state_dir, existing=False)]
    homes += _candidate_transcript_homes(config)
    return _Stores(
        claude=[home / ".claude" / "projects" for home in dict.fromkeys(homes)],
        codex=resolve_codex_home(state_dir) / "sessions",
        workdir=Path(config.workdir).expanduser(),
    )


def _newest(files: list[Path]) -> Path | None:
    return max(files, key=lambda path: path.stat().st_mtime, default=None)


def _read_note(config: Any, state_dir: Path) -> dict[str, str]:
    """The sessions noted for the id in the definition, by harness."""
    pinned = str(getattr(config.claude, "resume_id", "") or "").strip()
    try:
        note = json.loads((state_dir / _NOTE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        note = {}
    # A note about another id is from before the definition was changed.
    return note if note.get("pinned") == pinned else {"pinned": pinned}


def _to_resume(config: Any, state_dir: Path, harness: str) -> str:
    """The session ``harness`` would resume by id in this start, or ``""``."""
    from ..config._session_continuity import SESSION_RESUME

    if _mode(config) != SESSION_RESUME:
        return ""
    note = _read_note(config, state_dir)
    return note.get(harness) or note["pinned"]


def _claude_session(stores: _Stores, pinned: str) -> Path | None:
    """The session Claude Code itself would continue."""
    from .._runners._session_candidates import encode_claude_project
    from ._carried_session import follow_carried_session

    if pinned:
        current = follow_carried_session(
            [root.parent.parent for root in stores.claude], pinned
        )
        return _newest(
            [p for root in stores.claude for p in root.glob(f"*/{current}.jsonl")]
        )
    folder = encode_claude_project(str(stores.workdir))
    return _newest(
        [p for root in stores.claude for p in root.glob(f"{folder}/*.jsonl")]
    )


def _mode(config: Any) -> str:
    return str(getattr(config.claude, "session", "") or "").strip().lower()


def why_history_stays() -> str:
    """Why no start converts a conversation here; ``""`` when starts do."""
    from ..runtimes._apptainer_codex_env import CODEX_HOME_ENV

    folder = os.environ.get(CODEX_HOME_ENV, "").strip()
    if not folder:
        return ""
    # A folder the operator named: its sessions need not be this agent's.
    return (
        f"{CODEX_HOME_ENV} is set to {folder}, and sac does not carry a "
        "conversation to or from a folder that may hold those of others"
    )


def _source(config: Any, state_dir: Path) -> tuple[str, Path | None, _Stores | None]:
    """The harness that starts, and the other one's session when it is newer."""
    from ..config._session_continuity import SESSION_CONTINUE, SESSION_RESUME
    from ..runtimes._apptainer_provider import resolve_agent_harness

    target = _STORE.get(resolve_agent_harness(config), "")
    if not target or _mode(config) not in (SESSION_CONTINUE, SESSION_RESUME):
        return target, None, None
    if why_history_stays():
        return target, None, None
    stores = _stores(config, state_dir)
    codex = _newest(list(stores.codex.rglob("rollout-*.jsonl")))
    if codex is None and target == "claude":
        return target, None, stores
    claude = _claude_session(stores, _to_resume(config, state_dir, "claude"))
    own, other = (claude, codex) if target == "claude" else (codex, claude)
    if other is None:
        return target, None, stores
    if own is not None and own.stat().st_mtime >= other.stat().st_mtime:
        return target, None, stores
    return target, other, stores


def check_history_can_follow(
    config: Any,
    state_dir: Path,
    *,
    converter: Path | None = None,
    sha256: str = CONVERTER_SHA256,
) -> None:
    """Refuse while the old process still runs, not after it was stopped.

    Converts the conversation as it is now into a folder that is thrown away. The
    start converts it again, because until the stop it still grows.
    """
    target, source, stores = _source(config, state_dir)
    if source is None or stores is None:
        return
    _check_writable(config, state_dir)
    with tempfile.TemporaryDirectory(prefix="sac-history-check-") as trial:
        done = _convert(config, source, target, Path(trial), stores, converter, sha256)
        # The session goes into a folder below this one, which may be closed.
        folder = done.path.parent.relative_to(trial)
    _check_writable(config, _sessions_of(stores, target) / folder)


def _sessions_of(stores: _Stores, target: str) -> Path:
    """The folder a converted session is written to."""
    return stores.claude[0] if target == "claude" else stores.codex


def _check_writable(config: Any, folder: Path) -> None:
    """Refuse when ``folder``, or the one it would be made in, takes no files."""
    there = next(path for path in (folder, *folder.parents) if path.exists())
    if not (there.is_dir() and os.access(there, os.W_OK | os.X_OK)):
        raise HistoryError(
            f"{config.name}: its conversation has to be converted, but {there} "
            "cannot be written to. Nothing was changed."
        )


def _convert(
    config: Any,
    source: Path,
    target: str,
    out: Path,
    stores: _Stores,
    converter: Path | None,
    sha256: str,
) -> Converted:
    try:
        return convert_history(
            source,
            target,
            out,
            workdir=stores.workdir,
            converter=converter,
            sha256=sha256,
            new_id_if_taken=True,
        )
    except (HistoryError, OSError, ValueError) as exc:
        raise HistoryError(
            f"{config.name}: its conversation is in {source} and could not be "
            f"converted for {target}: {exc}. Nothing was changed. Start it with "
            "the engine it had before, or with --fresh to begin empty."
        ) from exc


def follow_history(
    config: Any,
    state_dir: Path,
    *,
    converter: Path | None = None,
    sha256: str = CONVERTER_SHA256,
) -> Converted | None:
    """Continue the other harness's newer conversation in this start.

    Points ``config.claude`` and the runner's marker at the converted session.
    Call it when the old process has ended: until then its session still grows.
    """
    from .._runners._session_state import write_session_id
    from ..config._session_continuity import SESSION_RESUME

    target, source, stores = _source(config, state_dir)
    if source is None or stores is None:
        if stores is not None and _mode(config) == SESSION_RESUME:
            # An earlier change of harness may have moved the conversation on.
            config.claude.resume_id = _to_resume(config, state_dir, target)
        return None
    out = _sessions_of(stores, target)
    done = _convert(config, source, target, out, stores, converter, sha256)
    note = {**_read_note(config, state_dir), target: done.session_id}
    (state_dir / _NOTE).write_text(json.dumps(note), encoding="utf-8")
    config.claude.session = SESSION_RESUME
    config.claude.resume_id = done.session_id
    write_session_id(state_dir, done.session_id)
    logger.info(
        "%s: goes on with its %s conversation in %s (%s): %s",
        config.name,
        done.source,
        target,
        done.summary,
        done.path,
    )
    return done
