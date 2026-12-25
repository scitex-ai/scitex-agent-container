"""Whether the target host holds a one-year Claude token this agent can use.

An ``account`` without such a token logs in with its own ``.credentials.json``.

Such a token carries no expiry date and no refresh token, so the check for a
``.credentials.json`` cannot see it. The probe reports only the PATH of a file
that is there and not empty, never its content.
"""

from __future__ import annotations

import shlex
from pathlib import Path

from .._account.claude_tokens import store_root, token_path
from ._relocate_spec_reads import spec_body

_HOME = '"$HOME"/'
#: Below the TARGET's home, so not resolved against ours.
_STORE = store_root(Path("."))
_LOGINS = ".scitex/agent-container/accounts"


def _account(claude: dict) -> str:
    """The account the spec logs in with, or "" when it names files."""
    files = ("token_file", "credentials_file", "credentials_files")
    account = str(claude.get("account") or "").strip()
    if not account or any(claude.get(name) for name in files):
        return ""
    try:
        token_path(account, _STORE)
    except ValueError:  # not a name an account can have
        return ""
    return account


def token_patterns_from_spec(spec: dict) -> tuple[str, ...]:
    """The token files the spec can log in with, as written; ``*`` is allowed."""
    claude = spec_body(spec).get("claude")
    if not isinstance(claude, dict):
        return ()
    named = str(claude.get("token_file") or "").strip()
    if named:
        return (named,)
    account = _account(claude)
    return (f"~/{token_path(account, _STORE).as_posix()}",) if account else ()


def account_login_from_spec(spec: dict) -> tuple[str, ...]:
    """The browser login of the account the spec names."""
    claude = spec_body(spec).get("claude")
    account = _account(claude) if isinstance(claude, dict) else ""
    return (f"~/{_LOGINS}/{account}/.credentials.json",) if account else ()


def usable_logins(spec: dict, found: tuple) -> tuple:
    """Those of the ``found`` login files the agent can use.

    With an account that is only the account's own, not the host's
    ``~/.claude/.credentials.json``.
    """
    own = account_login_from_spec(spec)
    if not own:
        return tuple(found)
    return tuple(c for c in found if c.path.endswith(own[0].removeprefix("~")))


def token_fact(spec: dict, answer: str, found: tuple) -> str | None:
    """The token file; "" when the agent has no login; None to judge ``found``."""
    if answer != "none":
        return answer
    if account_login_from_spec(spec) and usable_logins(spec, found):
        return None
    return ""


def quote_for_target(pattern: str) -> str:
    """Quote everything except ``*`` and a leading ``~/`` (the TARGET's home)."""
    home, rest = (_HOME, pattern[2:]) if pattern.startswith("~/") else ("", pattern)
    return home + "*".join(
        shlex.quote(part) if part else "" for part in rest.split("*")
    )


def token_section(patterns: tuple[str, ...]) -> str:
    """Shell lines that report the first usable token file, or "" for none asked."""
    if not patterns:
        return ""
    listed = " ".join(quote_for_target(p) for p in patterns)
    return (
        "tok=none\n"
        f"for t in {listed}; do\n"
        '  if [ "$tok" = none ] && [ -s "$t" ] && [ -r "$t" ]; then tok="$t"; fi\n'
        "done\n"
        'echo "$M token=$tok"'
    )


__all__ = [
    "account_login_from_spec",
    "quote_for_target",
    "token_fact",
    "token_patterns_from_spec",
    "token_section",
    "usable_logins",
]
