"""Which account a running agent uses, and how much of its quota is used.

The account comes from the process itself: the login in its environment, or the login
file of its home. Secrets are only compared, in memory; no login is renewed or written.
"""

from __future__ import annotations

import hmac
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping
from urllib.parse import urlsplit

import scitex_logging as slogging

logger = slogging.getLogger(__name__)

CLAUDE, OPENAI = "Claude", "OpenAI"
#: A login that is not among the stored ones has no name in sac.
UNNAMED = "own login"
API_KEY = "API key"
OTHER_PROVIDER = "other provider"
_KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
_CLOUDS = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX")
_TIMEOUT_S = 15
_DAY = 86400


@dataclass(frozen=True)
class Account:
    """``file`` is the login to ask for the quota; without it nobody can ask."""

    vendor: str
    name: str
    file: Path | None = None
    one_year_token: bool = False


@dataclass(frozen=True)
class Usage:
    """Percent used, 0 to 100. ``None`` means not known."""

    used_5h: float | None = None
    used_7d: float | None = None
    detail: str = ""


def stored_tokens() -> list[Path]:
    from .._account.claude_tokens import store_root

    return sorted(store_root().glob("*/token"))


def claude_account(
    environment: Mapping[str, str], home: Path, tokens: Iterable[Path] | None = None
) -> Account | None:
    """The account of a Claude Code; ``None`` when it is not known."""
    from .._state._claude_token_file import TOKEN_ENV

    server = urlsplit(environment.get("ANTHROPIC_BASE_URL") or "").hostname or ""
    elsewhere = server and not f".{server}".endswith(".anthropic.com")
    if elsewhere or any(environment.get(name) for name in _CLOUDS):
        return Account(OTHER_PROVIDER, OTHER_PROVIDER)
    if any(environment.get(name) for name in _KEYS):
        return Account(CLAUDE, API_KEY)
    token = environment.get(TOKEN_ENV)
    if token:
        return _named_token(token, stored_tokens() if tokens is None else tokens)
    # With CLAUDE_CONFIG_DIR, Claude Code keeps this file in that folder.
    own_folder = environment.get("CLAUDE_CONFIG_DIR")
    notes = home / ".claude" if own_folder else home
    return _browser_login(home / ".claude" / ".credentials.json", notes)


def _named_token(token: str, files: Iterable[Path]) -> Account | None:
    from .._state._claude_token_file import read_token_file

    for file in files:
        try:
            stored = read_token_file(file)
        except (OSError, ValueError) as exc:
            logger.warning("a stored login could not be read: %s", type(exc).__name__)
            continue
        if hmac.compare_digest(stored.encode(), token.strip().encode()):
            return Account(CLAUDE, file.parent.name, file, one_year_token=True)
    return None


def _browser_login(file: Path, notes: Path) -> Account | None:
    from .._account.agent_account import _match_saved_account
    from .._account.credentials import _load_json
    from .._account.token_refresh import _read_tokens_at

    try:
        login = file.is_file() and _read_tokens_at(file)[0]
        if not login:
            return None
        name = _stored_name(login)
        if name is None:
            owner = (_load_json(notes / ".claude.json") or {}).get("oauthAccount")
            email = owner.get("emailAddress") if isinstance(owner, dict) else None
            name = email and _match_saved_account(email, Path.home(), None)
    except OSError:  # a home that may not be read
        return None
    return Account(CLAUDE, name or UNNAMED, file)


def _stored_name(login: str) -> str | None:
    """The stored account that holds this same login."""
    from .._account.token_refresh import _read_tokens_at
    from .._state.account_store import _store_path

    for stored in sorted(_store_path(None, Path.home()).glob("*/.credentials.json")):
        if _read_tokens_at(stored)[0] == login:
            return stored.parent.name
    return None


def codex_account(codex_home: Path) -> Account | None:
    """The account of a Codex, by the login file in its home."""
    from .._account.codex_account import _openai_store_root, _read_metadata_at

    file = codex_home / "auth.json"
    mine = _read_metadata_at(file)
    if mine.get("auth_mode") == "apikey":
        return Account(OPENAI, API_KEY)
    number = mine.get("account_id")
    if not number:
        return None
    for stored in sorted(_openai_store_root().glob("*/auth.json")):
        if _read_metadata_at(stored).get("account_id") == number:
            return Account(OPENAI, stored.parent.name, file)
    return Account(OPENAI, UNNAMED, file)


def ask_usage(account: Account) -> Usage:
    """Ask the vendor. A one-year Claude token costs one tiny request to a model."""
    if account.file is None:
        return Usage(detail="this login has no quota to ask for")
    if account.vendor == OPENAI:
        return _codex_usage(account)
    return _token_usage(account.file) if account.one_year_token else _login_usage(account.file)


def _token_usage(file: Path) -> Usage:
    from .._account.claude_tokens import ask_state
    from .._state._claude_token_file import read_token_file

    state = ask_state(read_token_file(file))
    used = [None if u is None else 100 * u for u in (state.used_5h, state.used_7d)]
    return Usage(*used, detail=state.detail)


def _login_usage(file: Path) -> Usage:
    """The usage page, as in ``sac accounts list``, but without its cache file."""
    from .._account.claude_usage import _fetch_from_api, _is_token_expired
    from .._account.claude_usage_payload import _parse_windows
    from .._account.token_refresh import _read_tokens_at

    access, _, _, expires = _read_tokens_at(file)
    if not access or _is_token_expired(expires):
        return Usage(detail="login expired")
    got = _parse_windows(_fetch_from_api(access) or {})
    return Usage(got.get("used_pct_5h"), got.get("used_pct_7d"))


def _codex_usage(account: Account) -> Usage:
    from .._account.provider_usage_http import fetch
    from .._account.provider_usage_inventory import UsageTarget

    target = UsageTarget("openai", account.name, [account.name], auth_path=account.file)
    got = fetch(target, time.monotonic() + _TIMEOUT_S)
    used: dict[str, float | None] = {}
    for window in got.get("windows") or []:
        length = window["duration_seconds"] or 0
        if length:
            used["used_7d" if length >= _DAY else "used_5h"] = window["used"]
    return Usage(**used, detail=got.get("error") or "")


@dataclass
class Quotas:
    """Asks each account once, all at the same time."""

    ask: Callable[[Account], Usage] = ask_usage
    known: dict[Account, Usage] = field(default_factory=dict)

    def of(self, accounts: Iterable[Account]) -> dict[Account, Usage]:
        """The usage of each account; agents that share a login file share one question."""
        logins = {account: self._login(account) for account in accounts}
        first = {login: account for account, login in logins.items()}
        with ThreadPoolExecutor(max_workers=8) as pool:
            jobs = {login: pool.submit(self._one, a) for login, a in first.items()}
            got = {login: job.result() for login, job in jobs.items()}
        return {account: got[login] for account, login in logins.items()}

    @staticmethod
    def _login(account: Account) -> tuple:
        if account.name != UNNAMED or account.file is None:
            return account.vendor, account.name, account.one_year_token
        try:
            seen = account.file.stat()
        except OSError:
            return account.vendor, str(account.file)
        return account.vendor, seen.st_dev, seen.st_ino

    def _one(self, account: Account) -> Usage:
        # stx-allow: fallback (reason: a login that cannot be read or asked means that the quota is not known; the page and the table show it as unknown, and the other agents must still be shown.)
        try:
            return self.ask(account)
        except Exception as exc:  # noqa: BLE001
            logger.warning("no quota could be read: %s", type(exc).__name__)
            return Usage(detail=type(exc).__name__)


__all__ = [
    "API_KEY",
    "OTHER_PROVIDER",
    "UNNAMED",
    "Account",
    "Quotas",
    "Usage",
    "ask_usage",
    "claude_account",
    "codex_account",
]
