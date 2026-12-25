"""``sac accounts add-codex``: log in to several Codex accounts."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import click

if TYPE_CHECKING:
    from .._account.codex_pick import Quota


@click.command("add-codex")
@click.argument("names", nargs=-1, required=True, metavar="NAME...")
@click.option(
    "--codex-bin", default="codex", show_default=True, help="The codex program."
)
@click.option("--dry-run", is_flag=True, help="Show what would be stored where.")
@click.option("--yes", "-y", is_flag=True, help="Renew stored logins too.")
def add_codex_cmd(
    names: tuple[str, ...], codex_bin: str, dry_run: bool, yes: bool
) -> None:
    """Log in to each Codex account NAME and store the login.

    For every NAME this runs `codex login --device-auth`: open the address it
    prints, signed in as that account, and enter the code. The login goes to
    ~/.scitex/agent-container/accounts/openai/NAME/. Codex renews it by itself.
    Accounts that are stored already are skipped.

    \b
    Example:
      $ sac accounts add-codex work private
    """
    from .._account.codex_account import (
        CodexAccountSyncError,
        _account_alias,
        _openai_store_root,
        sync_codex_account,
    )
    from ._account_each import each_account

    root = _openai_store_root()
    try:
        for name in names:
            if _account_alias({}, name) != name:
                raise CodexAccountSyncError(f"use lowercase letters: {name}")
    except CodexAccountSyncError as exc:
        raise click.ClickException(str(exc)) from exc

    def login(name: str) -> str:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(prefix=".login-", dir=root) as folder:
            try:
                subprocess.run(
                    [codex_bin, "login", "--device-auth"],
                    check=True,
                    env={**os.environ, "CODEX_HOME": folder},
                )
                fresh = Path(folder) / "auth.json"
                _refuse_known_account(fresh, name, root)
                path = sync_codex_account(name=name, source=fresh)
            except (OSError, subprocess.CalledProcessError) as exc:
                raise click.ClickException(f"codex login failed: {exc}") from exc
            except CodexAccountSyncError as exc:
                raise click.ClickException(str(exc)) from exc
        return f"stored: {path.parent}"

    targets = {name: root / name / "auth.json" for name in names}
    each_account(targets, login, dry_run=dry_run, yes=yes)


def _refuse_known_account(
    login: Path,
    name: str,
    root: Path,
    ask: Callable[[Path], Quota] | None = None,
) -> None:
    """The browser may still be signed in as the previous account.

    A stored login that no longer answers does not count: the new one is then
    the way to get that account back.
    """
    from .._account.codex_account import CodexAccountSyncError, _read_metadata_at
    from .._account.codex_pick import read_quota

    ask = ask or read_quota
    new_id = _read_metadata_at(login).get("account_id")
    for other in sorted(root.glob("*/account.json")):
        if other.parent.name == name or not new_id:
            continue
        if json.loads(other.read_text()).get("account_id") != new_id:
            continue
        if ask(other.parent / "auth.json").percent is not None:
            raise CodexAccountSyncError(
                f"this is the same account as {other.parent.name}; "
                f"sign out in the browser and sign in as {name}"
            )


def register_add_codex_command(group: click.Group) -> None:
    group.add_command(add_codex_cmd)
