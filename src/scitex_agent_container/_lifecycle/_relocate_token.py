"""Whether the target host holds a one-year Claude token this agent can use.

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


def token_patterns_from_spec(spec: dict) -> tuple[str, ...]:
    """The token files the spec can log in with, as written; ``*`` is allowed."""
    claude = spec_body(spec).get("claude")
    if not isinstance(claude, dict):
        return ()
    named = str(claude.get("token_file") or "").strip()
    if named:
        return (named,)
    files = claude.get("credentials_file") or claude.get("credentials_files")
    account = str(claude.get("account") or "").strip()
    if files or not account:
        return ()
    try:
        return (f"~/{token_path(account, _STORE).as_posix()}",)
    except ValueError:  # not a name an account can have
        return ()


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


__all__ = ["quote_for_target", "token_patterns_from_spec", "token_section"]
