"""Which account a session uses, and whether that account has quota left."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Callable

import scitex_logging as slogging

from .._account.claude_tokens import TokenState, describe, read_states, store_root

logger = slogging.getLogger(__name__)

#: From here on an account counts as used up: a session would stop again at once.
FULL = 0.98


def _has_quota(state: TokenState | None) -> bool | None:
    if state is None or state.usable is None:
        return None
    return state.usable and (state.used is None or state.used < FULL)


@dataclass
class Quota:
    """The stored one-year logins, asked once and only when somebody wants to know."""

    pattern: Path = field(default_factory=lambda: store_root() / "*" / "token")
    read: Callable[[Path], dict[Path, TokenState]] = read_states

    @cached_property
    def states(self) -> dict[str, TokenState]:
        # stx-allow: fallback (reason: without a readable login the quota is not known. Then no menu is closed. The warning goes to stderr, which is the journal for a timer run.)
        try:
            return {p.parent.name: s for p, s in self.read(self.pattern).items()}
        except (OSError, ValueError) as exc:
            logger.warning("no quota could be read: %s", exc)
            return {}

    def left(self, account: str) -> bool | None:
        """``None`` means not known."""
        return _has_quota(self.states.get(account))

    def free_others(self, account: str) -> list[str]:
        return [n for n, s in self.states.items() if n != account and _has_quota(s)]

    def nothing_left(self, account: str) -> bool:
        """This account and every other one are known to be used up."""
        return self.left(account) is False and all(
            _has_quota(state) is False for state in self.states.values()
        )

    def describe(self, account: str) -> str:
        if not account:
            return "its account is not known, name it with --account"
        state = self.states.get(account)
        if state is None:
            return f"the quota of account {account} is not known, no stored login"
        text = f"account {account}: {describe(state)}"
        if _has_quota(state):
            return text
        free = ", ".join(self.free_others(account))
        return f"{text}; free: {free}" if free else f"{text}; no other account is free"


def started_by_sac(session: str) -> bool:
    from ..cli_pkg._auth_status import _agent_of, _known_agent_names

    return _agent_of(session) in _known_agent_names()


def account_of_agent(session: str) -> str:
    """The stored login that an agent of sac was started with, or an empty text."""
    from .._ratelimit._early_move import real_running
    from ..cli_pkg._auth_status import _agent_of, _config_for

    # stx-allow: fallback (reason: the birth record is in a database that may not answer. Then the account given with --account counts, and the other sessions must still be looked at. The warning goes to stderr, which is the journal for a timer run.)
    try:
        running = real_running(_config_for(_agent_of(session)))
    except Exception as exc:  # noqa: BLE001
        logger.warning("the account of %s could not be read: %r", session, exc)
        return ""
    return Path(running.token_file).parent.name if running else ""


__all__ = ["FULL", "Quota", "account_of_agent", "started_by_sac"]
