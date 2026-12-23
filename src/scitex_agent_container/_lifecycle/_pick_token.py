"""Settle ``spec.claude.token_file`` on one account before a launch."""

from __future__ import annotations

from typing import Any

from .._state._claude_token_file import declared_token_file, is_pattern
from ..config import AgentConfig


def use_free_token_file(config: AgentConfig, log_stream: Any = None) -> bool:
    """Replace a ``*`` pattern by the freest account's file.

    Returns True when the spec logs in with a token file, so no other login
    needs to be chosen.
    """
    path = declared_token_file(getattr(config, "claude", None))
    if path is None:
        return False
    if is_pattern(path):
        from .._account.claude_tokens import pick_token_file

        picked, summary = pick_token_file(path)
        config.claude.token_file = str(picked)
        notice = f"{config.name}: Claude account {picked.parent.name} ({summary})"
        if log_stream is not None:
            log_stream.write(f"[sac:creds] {notice}\n")
        else:
            from ..cli_pkg._helpers._console import system_msg

            system_msg(notice, style="info")
    return True


__all__ = ["use_free_token_file"]
