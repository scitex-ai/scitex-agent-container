"""``sac accounts add-codex``: log in to several Codex accounts."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

import click


@click.command("add-codex")
@click.argument("names", nargs=-1, required=True, metavar="NAME...")
@click.option(
    "--codex-bin", default="codex", show_default=True, help="The codex program."
)
@click.option("--dry-run", is_flag=True, help="Show what would be stored where.")
@click.option("--yes", "-y", is_flag=True, help="Renew a stored login.")
def add_codex_cmd(
    names: tuple[str, ...], codex_bin: str, dry_run: bool, yes: bool
) -> None:
    """Log in to each Codex account NAME and store the login.

    For every NAME this runs `codex login --device-auth`: open the address it
    prints, signed in as that account, and enter the code. The login goes to
    ~/.scitex/agent-container/accounts/openai/NAME/. Codex renews it by itself.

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

    root = _openai_store_root()
    try:
        for name in names:
            if _account_alias({}, name) != name:
                raise CodexAccountSyncError(f"use lowercase letters: {name}")
    except CodexAccountSyncError as exc:
        raise click.ClickException(str(exc)) from exc
    stored = [name for name in names if (root / name / "auth.json").exists()]
    if dry_run:
        for name in names:
            click.echo(f"{'renew' if name in stored else 'add'}: {root / name}")
        return
    if stored and not yes:
        raise click.UsageError(
            f"already stored: {', '.join(stored)}. Leave them out, or pass "
            "--yes/-y to renew them"
        )
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for number, name in enumerate(names, 1):
        click.echo(f"\n[{number}/{len(names)}] account: {name}")
        click.echo(f"In the browser, sign in as {name} before you enter the code.")
        with tempfile.TemporaryDirectory(prefix=".login-", dir=root) as folder:
            try:
                subprocess.run(
                    [codex_bin, "login", "--device-auth"],
                    check=True,
                    env={**os.environ, "CODEX_HOME": folder},
                )
                login = Path(folder) / "auth.json"
                _refuse_known_account(login, name, root)
                path = sync_codex_account(name=name, source=login)
            except (OSError, subprocess.CalledProcessError) as exc:
                raise click.ClickException(f"codex login failed: {exc}") from exc
            except CodexAccountSyncError as exc:
                raise click.ClickException(str(exc)) from exc
        click.echo(f"stored: {path.parent}")


def _refuse_known_account(login: Path, name: str, root: Path) -> None:
    """The browser may still be signed in as the previous account."""
    from .._account.codex_account import CodexAccountSyncError, _read_metadata_at

    new_id = _read_metadata_at(login).get("account_id")
    for other in sorted(root.glob("*/account.json")):
        if other.parent.name == name or not new_id:
            continue
        if json.loads(other.read_text()).get("account_id") == new_id:
            raise CodexAccountSyncError(
                f"this is the same account as {other.parent.name}; not stored. "
                f"Sign in as {name} in the browser and run this again."
            )


def register_add_codex_command(group: click.Group) -> None:
    group.add_command(add_codex_cmd)
