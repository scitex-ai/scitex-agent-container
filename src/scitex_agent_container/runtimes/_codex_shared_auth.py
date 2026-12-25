"""One login file per OpenAI account, shared by every Codex agent on it.

A Codex refresh token works once. While each agent had its own copy of
``auth.json``, the first agent to renew the login left the others, and the
account store, with a dead one. Now ``<codex_home>/auth.json`` is a symlink to
the account store. Codex (read at rust-v0.179.0) supports this: it writes
through the link by replacing the target atomically, and before renewing it
reads the file again and uses a login somebody else already renewed.

``auth.lock`` is linked as well, because Codex takes that lock in its own home
and it must be the same lock for every writer. Sessions and config stay in the
agent's home.
"""

from __future__ import annotations

import os
from pathlib import Path

AUTH_FILE = "auth.json"
_LOCK_FILE = "auth.lock"
#: Where a login that is not a copy of the selected account is kept.
KEPT_FILE = "auth.json.before-sharing"


def store_renewed_login(own: Path, stored: Path) -> bool:
    """Bring ``own`` into the store when it is a renewed copy of that account.

    It then holds the only token that still works. ``own`` itself is not
    changed. False when it cannot be compared, so it must not be dropped.
    """
    from .._account.codex_account import (
        CodexAccountSyncError,
        _assert_safe_update,
        _atomic_write,
        _read_metadata_at,
    )

    raw = own.read_bytes()
    if raw == stored.read_bytes():
        return True
    own_meta = _read_metadata_at(own)
    same_account = own_meta.get("account_id") and own_meta.get(
        "account_id"
    ) == _read_metadata_at(stored).get("account_id")
    try:
        if same_account:
            if _assert_safe_update(stored, own_meta, raw):
                _atomic_write(stored, raw, 0o600)
            return True
    except CodexAccountSyncError:
        pass  # not comparable
    return False


def _link(link: Path, target: Path) -> None:
    """Point ``link`` at ``target`` in one step, replacing what is there.

    Nothing to do where both are the same place, because ``CODEX_HOME`` names
    the account's own folder: a link to itself would destroy the login.
    """
    if link.parent.resolve() / link.name == target:
        return
    if link.is_symlink() and os.readlink(link) == str(target):
        return
    temporary = link.with_name(f".{link.name}-{os.getpid()}")
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(target)
    os.replace(temporary, link)


def share_login(account_dir: Path, codex_home: Path) -> Path:
    """Link the account's login into ``codex_home`` and return the link.

    The links hold the real path of ``account_dir``, which must be mounted at
    that same path in the container, as a directory and writable: Codex puts
    its temporary file next to the login before replacing it.
    """
    account_dir = account_dir.resolve()
    codex_home.mkdir(parents=True, exist_ok=True, mode=0o700)
    link = codex_home / AUTH_FILE
    if link.is_file() and not link.is_symlink():
        if not store_renewed_login(link, account_dir / AUTH_FILE):
            os.replace(link, link.with_name(KEPT_FILE))
    _link(link, account_dir / AUTH_FILE)
    _link(codex_home / _LOCK_FILE, account_dir / _LOCK_FILE)
    return link


__all__ = ["AUTH_FILE", "KEPT_FILE", "share_login", "store_renewed_login"]
