"""Say so when an agent continues a Claude session of another account.

Claude Code writes the owner into the transcript (``session-owner`` lines) and
the login's account into the ``.claude.json`` of the login's folder. The spec
chose the login, so the conversation goes with it: a terminal agent answers
Claude's question (:mod:`.._runners._tmux._account_prompt`), a headless one is
not asked. This line in the log is then the only trace that the other account
now sees the history.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import scitex_logging as slogging

logger = slogging.getLogger(__name__)

__all__ = ["report_session_owner"]


def _session_owner(transcript: Path) -> str:
    """Return the account of the newest ``session-owner`` line, or ``""``."""
    owner = ""
    with transcript.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if '"session-owner"' not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and entry.get("type") == "session-owner":
                owner = str(entry.get("accountUuid") or owner)
    return owner


def _login_record(config: Any, host_home: Path) -> Path:
    """Return the ``.claude.json`` that belongs to the agent's login."""
    from .._state.account_store import _store_path

    explicit = (
        getattr(config.claude, "credentials_file", "")
        or getattr(config.claude, "token_file", "")
        or ""
    )
    if explicit:
        return Path(explicit).expanduser().parent / ".claude.json"
    account = getattr(config.claude, "account", "") or ""
    if account:
        return _store_path(None, host_home) / account / ".claude.json"
    return host_home / ".claude.json"


def report_session_owner(config: Any, transcript: Path, host_home: Path) -> bool:
    """Log a warning and return True when the two accounts differ.

    An account that is not recorded on either side counts as no difference.
    """
    owner = _session_owner(transcript)
    if not owner:
        return False
    record = _login_record(config, host_home)
    try:
        login = json.loads(record.read_text())["oauthAccount"]["accountUuid"]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if login == owner:
        return False
    logger.warning(
        "%s: the session in %s was started under another Claude account; its "
        "history goes to the account of the login in %s",
        config.name,
        transcript,
        record.parent,
    )
    return True
