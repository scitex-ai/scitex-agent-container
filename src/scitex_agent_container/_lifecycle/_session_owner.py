"""Refuse to continue a Claude session under another account than its own.

Claude Code writes the owner into the transcript (``session-owner`` lines) and
the login's account into the ``.claude.json`` of the login's folder. A terminal
agent gets a menu on a mismatch; a headless one says nothing and carries on, so
the conversation would move to the other account unnoticed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import scitex_logging as slogging

logger = slogging.getLogger(__name__)

__all__ = ["SessionOwnerError", "check_session_owner"]


class SessionOwnerError(RuntimeError):
    """The session belongs to another Claude account than the agent's login."""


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


def check_session_owner(config: Any, transcript: Path, host_home: Path) -> None:
    """Raise :class:`SessionOwnerError` when the two accounts differ.

    An account that is not recorded on either side is only warned about.
    """
    owner = _session_owner(transcript)
    if not owner:
        return
    record = _login_record(config, host_home)
    try:
        login = json.loads(record.read_text())["oauthAccount"]["accountUuid"]
    except (OSError, ValueError, KeyError, TypeError):
        logger.warning(
            "%s: cannot tell whether the session it continues belongs to its "
            "Claude account; %s does not name one",
            config.name,
            record,
        )
        return
    if login != owner:
        raise SessionOwnerError(
            f"{config.name}: the session in {transcript} belongs to another "
            f"Claude account than the agent's login ({record.parent}). Select "
            "the account that owns the session (spec.claude.account or "
            "credentials_file) and start again."
        )
