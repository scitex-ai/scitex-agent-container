"""Bring a plain Claude Code session of the host user into an agent's home.

``spec.claude.resume_id`` may name a session that was started without sac. Its
transcript is then in the host user's ``~/.claude/projects``, which the agent
cannot see. On the first start it is copied to where the agent's Claude looks:
the folder named after the agent's own workdir.

The folder next to it, ``<session id>/``, comes along: it holds the sub-agents
and long tool results. Without it Claude cannot continue a sub-agent that was
started before the move ("transcript cannot be found", measured 2026-12-24).

It is a copy. The original session may keep running; the two diverge.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

import scitex_logging as slogging

logger = slogging.getLogger(__name__)

__all__ = ["adopt_host_transcript", "copy_session_folder"]


def copy_session_folder(source: Path, target: Path) -> None:
    """Copy the sub-agents and tool results of the transcript ``source``.

    Call it before the transcript itself is written: a transcript that is there
    counts as "already copied", so a failure here is repeated at the next start.
    """
    folder = source.with_suffix("")
    if folder.is_dir():
        shutil.copytree(
            folder, target.with_suffix(""), symlinks=True, dirs_exist_ok=True
        )


def adopt_host_transcript(
    config: Any, state_dir: Path, session_id: str, host_home: Path | None = None
) -> Path | None:
    """Copy the transcript of ``session_id`` in; return its new path.

    ``None`` when the agent already has it, or when the host user has none.
    """
    from .._runners._session_candidates import encode_claude_project
    from ._session_owner import report_session_owner
    from ._twin import _container_home_dir, _find_transcript

    home = _container_home_dir(config, state_dir, existing=False)
    if _find_transcript(home, session_id) is not None:
        return None
    source = _find_transcript(host_home or Path.home(), session_id)
    if source is None:
        logger.warning(
            "%s: resume_id %s has no transcript in the agent's home or in "
            "~/.claude/projects of this host",
            config.name,
            session_id,
        )
        return None
    report_session_owner(config, source, host_home or Path.home())
    # The container opens at spec.workdir, and Claude names the folder after it.
    folder = encode_claude_project(str(Path(config.workdir).expanduser()))
    target = home / ".claude" / "projects" / folder / source.name
    target.parent.mkdir(parents=True, exist_ok=True)
    copy_session_folder(source, target)
    # A running session may be in the middle of writing its last line.
    lines = source.read_bytes()
    lines = lines[: lines.rfind(b"\n") + 1]
    with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT, 0o600), "wb") as out:
        out.write(lines)
    logger.info(
        "%s: continues host session %s, copied from %s", config.name, session_id, source
    )
    return target
