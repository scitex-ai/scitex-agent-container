"""The operator's own credential for ``sac listen``.

With ``listen.require_agent_tokens`` on, the host-wide key alone does not say who
asks. An agent proves its name with its own token (:mod:`.agent_tokens`); the
``sac`` command on the host proves that the operator asks with this one, in the
header :data:`OPERATOR_TOKEN_HEADER`.

``sac listen`` creates it at start when it is missing, in
``<runtime base>/.operator-token/token`` (folder 0700, file 0600). No agent can
have that folder name, so no agent's state folder holds it. sac puts the value
into no environment variable and mounts the file nowhere.

LIMIT: the file is as safe as the user's own files. An agent whose spec mounts
the operator's home folder, or that may run host commands, can read it.
"""

from __future__ import annotations

import hmac
import os
import secrets
import stat
from pathlib import Path

from .._logging import get_logger
from .._runtime_paths import runtime_base_dir
from ._config import caller_rule_line
from .agent_tokens import _write_owner_only, token_sha256

OPERATOR_TOKEN_HEADER = "X-SAC-Operator-Token"

logger = get_logger(__name__)


class OperatorTokenError(RuntimeError):
    """The operator token cannot be read. The text names the file, never the value."""


def operator_token_path() -> Path:
    """Where the operator token of this user's listener is."""
    return runtime_base_dir() / ".operator-token" / "token"


def read_operator_token(path: Path | None = None) -> str:
    """Return the token, or raise :class:`OperatorTokenError` that says why not."""
    path = path if path is not None else operator_token_path()
    problem = None
    text = ""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, encoding="utf-8") as fh:
            if stat.S_IMODE(os.fstat(fh.fileno()).st_mode) & 0o077:
                problem = "other users may read it"
            text = fh.read().strip()
    except OSError as exc:
        problem = exc.strerror or type(exc).__name__
    except UnicodeDecodeError:
        problem = "it is not text"
    if problem is None and not (text and text.isascii() and text.isprintable()):
        problem = "it holds no usable value"
    if problem is not None:
        raise OperatorTokenError(
            f"cannot use the operator token file {path}: {problem}. `sac listen` "
            "writes it at its start: run this command as the user of the listener, "
            "or restart the listener so that it writes a new one."
        )
    return text


def ensure_operator_token(path: Path | None = None) -> Path:
    """Create the token when there is no usable one; return its path."""
    path = path if path is not None else operator_token_path()
    try:
        read_operator_token(path)
    except OperatorTokenError as exc:
        if path.exists():
            logger.warning(f"writing a new operator token: {exc}")
        _write_owner_only(path, secrets.token_urlsafe(32))
    return path


def lines_for_listener_start() -> list[str]:
    """Make sure the token is there; say which rule holds and where the token is."""
    try:
        where = f"operator token file: {ensure_operator_token()}"
    except OSError as exc:
        where = f"operator token file not written: {exc}"
        logger.error(where)
    return [caller_rule_line(), where]


def is_operator_token(presented: str, *, path: Path | None = None) -> bool:
    """Is ``presented`` the operator token? Constant time; never raises."""
    try:
        want = read_operator_token(path)
    except OperatorTokenError as exc:
        logger.warning(f"operator token not checked: {exc}")
        return False
    return hmac.compare_digest(token_sha256(presented), token_sha256(want))


__all__ = [
    "OPERATOR_TOKEN_HEADER",
    "OperatorTokenError",
    "ensure_operator_token",
    "is_operator_token",
    "lines_for_listener_start",
    "operator_token_path",
    "read_operator_token",
]
