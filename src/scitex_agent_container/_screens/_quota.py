"""Which login a session uses, and whether that account has quota left."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import scitex_logging as slogging

from .._account.claude_tokens import (
    TokenState,
    ask_state,
    describe,
    stored_token_file,
)
from .._state._claude_token_file import read_token_file

logger = slogging.getLogger(__name__)

#: From here on an account counts as used up: a session would stop again at once.
FULL = 0.98


@dataclass(frozen=True)
class Login:
    """The account of a session; both fields are empty when it is not known.

    Without ``token_file`` nobody can ask how much quota is left: a browser login,
    another provider, or no stored one-year login.
    """

    account: str = ""
    token_file: Path | None = None

    @classmethod
    def named(cls, account: str) -> Login:
        return cls(account, stored_token_file(account))


def _ask(token_file: Path) -> TokenState:
    return ask_state(read_token_file(token_file))


@dataclass
class Quota:
    """Asks a login once, and only when somebody wants to know.

    Each question is one tiny request to a model, paid from that account.
    """

    ask: Callable[[Path], TokenState] = _ask
    known: dict[Path, TokenState | None] = field(default_factory=dict)

    def state(self, login: Login) -> TokenState | None:
        file = login.token_file
        if file is None:
            return None
        if file not in self.known:
            # stx-allow: fallback (reason: without a readable login the quota is not known. Then no menu is closed. The warning goes to stderr, which is the journal for a timer run.)
            try:
                self.known[file] = self.ask(file)
            except (OSError, ValueError) as exc:
                logger.warning("no quota could be read: %s", exc)
                self.known[file] = None
        return self.known[file]

    def left(self, login: Login) -> bool | None:
        """``None`` means not known."""
        state = self.state(login)
        if state is None or state.usable is None:
            return None
        return state.usable and (state.used is None or state.used < FULL)

    def describe(self, login: Login) -> str:
        if not login.account:
            return "its account is not known"
        state = self.state(login)
        if state is None:
            return f"account {login.account}: its quota is not known, no stored login"
        return f"account {login.account}: {describe(state)}"


def started_by_sac(session: str) -> bool:
    from ..cli_pkg._auth_status import _agent_of, _known_agent_names

    return _agent_of(session) in _known_agent_names()


def _rows() -> list[dict]:
    from .._state.state_store import list_active_instances

    return list_active_instances(host=None)


def login_of_session(
    session: str,
    *,
    rows: Callable[[], list[dict]] = _rows,
    host: str = "",
    read: Callable[[Any], Any] | None = None,
    is_agent: Callable[[str], bool] = started_by_sac,
) -> Login | None:
    """What sac started this session with; ``None`` when sac does not run it.

    An agent whose login is not known gets an empty :class:`Login`, never that of
    somebody else. A spec alone says nothing: a person may have started a session
    with the name of an agent.
    """
    from .._ratelimit._running import read_running
    from .._state.state_store import _resolve_host
    from ..cli_pkg._auth_status import _agent_of

    name = _agent_of(session)
    # stx-allow: fallback (reason: the birth record is in a database that may not answer. Then the account of an agent is not known, no menu of it is closed, and the output says so. The warning goes to stderr, which is the journal for a timer run.)
    try:
        here = host or _resolve_host(None)
        if not any(r.get("name") == name and r.get("host") == here for r in rows()):
            return None
        running = (read or read_running)(SimpleNamespace(name=name))
    except Exception as exc:  # noqa: BLE001
        logger.warning("the account of %s could not be read: %r", session, exc)
        return Login() if is_agent(session) else None
    if running is None or not running.token_file:
        return Login()
    file = Path(running.token_file).expanduser()
    return Login(file.parent.name, file)


__all__ = ["FULL", "Login", "Quota", "login_of_session", "started_by_sac"]
