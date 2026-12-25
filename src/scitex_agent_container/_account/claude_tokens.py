"""Long-lived Claude tokens of several accounts: store them, pick a free one.

One folder per account, one token file in it::

    ~/.scitex/agent-container/claude-login/<account>/token

``spec.claude.token_file`` may name one of them, or all with ``*``. A start
then asks each account how much of its quota is used and takes the one whose
quota would be lost first (:mod:`.quota_pace`).

A token from ``claude setup-token`` can run Claude but may not read the usage
page, so the numbers come from the headers of a one-token answer.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .._state._claude_token_file import (
    declared_token_file,
    read_token_file,
    usable_token_files,
)
from .quota_pace import rank

_API_URL = "https://api.anthropic.com/v1/messages"
_MODEL = "claude-haiku-4-5-20251001"
_HEADER = "anthropic-ratelimit-unified-"
_TIMEOUT_S = 15
_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
_PREFIX = "sk-ant-oat"


@dataclass(frozen=True)
class TokenState:
    """What Anthropic says about one token. ``None`` means not known."""

    usable: bool | None
    used_5h: float | None = None
    used_7d: float | None = None
    resets_at: float | None = None
    organization: str = ""
    detail: str = ""
    #: ``resets_at`` is that of the window Anthropic names first, this is the week.
    resets_7d_at: float | None = None

    @property
    def used(self) -> float | None:
        """The fuller of the two windows, 0.0 to 1.0."""
        known = [u for u in (self.used_5h, self.used_7d) if u is not None]
        return max(known) if known else None

    def hours_until_reset(self, now: float | None = None) -> float | None:
        if not self.resets_at:
            return None
        return max(0.0, self.resets_at - (now or time.time())) / 3600


def store_root(home: Path | None = None) -> Path:
    return (home or Path.home()) / ".scitex" / "agent-container" / "claude-login"


def token_path(account: str, root: Path | None = None) -> Path:
    if not _NAME.fullmatch(account):
        raise ValueError(
            f"account name {account!r}: use lowercase letters, digits and hyphens"
        )
    return (root or store_root()) / account / "token"


def stored_token_file(account: str, root: Path | None = None) -> Path | None:
    """The one-year token kept for ``account``, or None when there is none."""
    if not _NAME.fullmatch(account or ""):
        return None
    path = token_path(account, root)
    return path if path.is_file() else None


def login_token_file(claude_spec: object) -> Path | None:
    """The token file a start logs in with, or None when it uses another login.

    That is the file the spec names, or the one kept for its ``account``.
    """
    declared = declared_token_file(claude_spec)
    if declared is not None:
        return declared
    for other in ("credentials_file", "credentials_files"):
        if getattr(claude_spec, other, None):
            return None
    return stored_token_file(str(getattr(claude_spec, "account", "") or "").strip())


def save_token(account: str, token: str, root: Path | None = None) -> Path:
    """Write ``token`` for ``account``, readable by the owner only."""
    path = token_path(account, root)
    token = token.strip()
    if not token.startswith(_PREFIX) or len(token.split()) != 1:
        raise ValueError(
            f"this is not a token from `claude setup-token` (they start with {_PREFIX})"
        )
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f".token-{os.getpid()}")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(token + "\n")
    temporary.replace(path)
    return path


def _number(headers: Any, name: str) -> float | None:
    try:
        value = float(headers.get(_HEADER + name))
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def ask_state(token: str, *, url: str = _API_URL) -> TokenState:
    """Ask Anthropic about ``token`` with one minimal request; never raises."""
    request = urllib.request.Request(
        url,
        data=json.dumps(
            {
                "model": _MODEL,
                "max_tokens": 1,
                "messages": [{"role": "user", "content": "hi"}],
            }
        ).encode(),
        headers={
            "authorization": f"Bearer {token}",
            "anthropic-version": "2023-06-01",
            "anthropic-beta": "oauth-2025-04-20",
            "content-type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_S) as answer:
            status, headers = answer.status, answer.headers
    except urllib.error.HTTPError as exc:
        status, headers = exc.code, exc.headers
    except OSError as exc:
        return TokenState(None, detail=f"no answer: {type(exc).__name__}")
    # 401/403: the login is refused. 429 with this header: the quota is used
    # up. Other errors say nothing about the account.
    usable = {200: True, 401: False, 403: False}.get(status)
    if status == 429 and headers.get(_HEADER + "status") == "rejected":
        usable = False
    return TokenState(
        usable,
        used_5h=_number(headers, "5h-utilization"),
        used_7d=_number(headers, "7d-utilization"),
        resets_at=_number(headers, "reset"),
        resets_7d_at=_number(headers, "7d-reset"),
        organization=str(headers.get("anthropic-organization-id") or ""),
        detail=f"HTTP {status}",
    )


def describe(state: TokenState, now: float | None = None) -> str:
    """One line for people, e.g. ``ok, 36 % used, resets in 61 h``."""
    head = {True: "ok", False: "not usable now", None: "not known"}[state.usable]
    parts = [head if state.usable else f"{head} ({state.detail})"]
    if state.used is not None:
        parts.append(f"{state.used:.0%} used")
    hours = state.hours_until_reset(now)
    if hours is not None:
        parts.append(f"resets in {hours:.0f} h")
    return ", ".join(parts)


def read_states(
    pattern: Path, *, ask: Callable[[str], TokenState] = ask_state
) -> dict[Path, TokenState]:
    """Ask every account that ``pattern`` names."""
    return {p: ask(read_token_file(p)) for p in usable_token_files(pattern)}


def best_first(states: dict[Path, TokenState]) -> Path | None:
    """The token file a start takes: the order of :mod:`.quota_pace`.

    ``None`` when every account is refused or used up.
    """

    def order(path: Path) -> tuple[int, float]:
        return rank(states[path].used, states[path].hours_until_reset())

    open_ones = [p for p, s in states.items() if s.usable is not False]
    return min(open_ones, key=order, default=None)


def pick_token_file(
    pattern: Path,
    *,
    ask: Callable[[str], TokenState] = ask_state,
    spent: str = "",
) -> tuple[Path, str]:
    """The token file whose quota should be used first, and why.

    The order is that of :mod:`.quota_pace`. When every account is refused or
    used up, starting would only fail later, so this raises.

    ``spent`` is the name of the account of an agent that stands at its limit.
    When that one would be taken again and gives no answer, nothing says that it
    has quota, so this raises too.
    """
    states = read_states(pattern, ask=ask)
    best = best_first(states)
    summary = "; ".join(f"{p.parent.name}: {describe(s)}" for p, s in states.items())
    if best is None:
        raise RuntimeError(f"no Claude account can run now. {summary}")
    if best.parent.name == spent and states[best].usable is not True:
        raise RuntimeError(f"only {spent} is left, which reached its limit. {summary}")
    return best, summary


__all__ = [
    "TokenState",
    "ask_state",
    "best_first",
    "describe",
    "login_token_file",
    "pick_token_file",
    "read_states",
    "save_token",
    "store_root",
    "stored_token_file",
    "token_path",
]
