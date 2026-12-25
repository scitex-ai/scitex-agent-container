"""Settle a login that names several accounts on one, before a launch."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .._account.claude_tokens import login_token_file
from .._state._claude_token_file import declared_token_file, is_pattern
from ..config import AgentConfig


def use_free_token_file(config: AgentConfig, log_stream: Any = None) -> bool:
    """Replace a ``*`` pattern by the file of the account to use first.

    Returns True when the agent logs in with a one-year token, so no other
    login needs to be chosen.
    """
    claude = getattr(config, "claude", None)
    path = declared_token_file(claude)
    if path is None:
        return login_token_file(claude) is not None and not _is_paused(claude.account)
    if is_pattern(path):
        from .._account.claude_tokens import pick_token_file

        picked, summary = pick_token_file(path)
        config.claude.token_file = str(picked)
        _tell(config, f"Claude account {picked.parent.name} ({summary})", log_stream)
    return True


def _is_paused(account: str) -> bool:
    """A paused account is out of service, whichever login it has."""
    from .._creds._pause import read_pause
    from .._state.account_store import _store_path

    return read_pause(account, _store_path(None, Path.home()) / account).active


def use_free_codex_account(config: AgentConfig, log_stream: Any = None) -> None:
    """Replace ``openai:*`` by the stored Codex account to use first."""
    from .._account.codex_pick import ANY_ACCOUNT, pick_codex_account

    if getattr(config, "subscription_account", "") != ANY_ACCOUNT:
        return
    picked, summary = pick_codex_account()
    config.subscription_account = picked
    _tell(config, f"Codex account {picked} ({summary})", log_stream)


def _tell(config: AgentConfig, what: str, log_stream: Any) -> None:
    notice = f"{config.name}: {what}"
    if log_stream is not None:
        log_stream.write(f"[sac:creds] {notice}\n")
        return
    from ..cli_pkg._helpers._console import system_msg

    system_msg(notice, style="info")


__all__ = ["use_free_codex_account", "use_free_token_file"]
