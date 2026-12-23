"""``spec.claude.token_file``: a long-lived Claude login read from a file.

``claude setup-token`` prints a one-year token for a Claude subscription.
Claude Code reads it from ``CLAUDE_CODE_OAUTH_TOKEN`` and never renews it, so
several agents can use the same token at once. A ``.credentials.json`` cannot
be shared like that: its refresh token works only once.

The spec names the FILE. The value reaches the container through the owner-only
env-file of :mod:`..runtimes._apptainer_secret_env`, never through argv.
"""

from __future__ import annotations

import stat
from pathlib import Path

TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"


def declared_token_file(claude_spec: object) -> Path | None:
    """The token file the spec names, or ``None``."""
    raw = str(getattr(claude_spec, "token_file", "") or "").strip()
    return Path(raw).expanduser() if raw else None


def read_token_file(path: Path) -> str:
    """Return the token in ``path``; refuse a file that cannot be right.

    The messages name the path and the fault, never the content.
    """
    if not path.is_file():
        raise FileNotFoundError(
            f"spec.claude.token_file points at {path}, which is not a file. "
            "Create it with `claude setup-token`."
        )
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError(
            f"spec.claude.token_file {path} is readable by other users. "
            f"Run `chmod 600 {path}`."
        )
    token = path.read_text(encoding="utf-8").strip()
    if not token or len(token.split()) != 1:
        raise ValueError(
            f"spec.claude.token_file {path} must hold exactly one token, as "
            "`claude setup-token` prints it."
        )
    return token


__all__ = ["TOKEN_ENV", "declared_token_file", "read_token_file"]
