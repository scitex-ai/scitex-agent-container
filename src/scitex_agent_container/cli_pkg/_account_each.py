"""Log in to several accounts in a row; shared by add-token and add-codex."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import click


def each_account(
    targets: dict[str, Path],
    login: Callable[[str], str],
    *,
    dry_run: bool,
    yes: bool,
) -> None:
    """Run ``login`` for every account whose target file does not exist yet.

    One failed login does not stop the others, and running the same command
    again asks only for what is missing. ``yes`` renews stored logins too.
    """
    if dry_run:
        for path in targets.values():
            known = path.exists()
            verb = "add" if not known else "renew" if yes else "keep"
            click.echo(f"{verb}: {path}")
        return
    failed: list[str] = []
    for number, (name, path) in enumerate(targets.items(), 1):
        click.echo(f"\n[{number}/{len(targets)}] account: {name}")
        if path.exists() and not yes:
            click.echo("already stored, skipped (--yes renews it)")
            continue
        click.echo(f"In the browser, sign in as {name} before you approve.")
        try:
            click.echo(login(name))
        except click.ClickException as exc:
            click.echo(f"not stored: {exc.message}", err=True)
            failed.append(name)
    if failed:
        raise click.ClickException(
            f"no login for: {', '.join(failed)}. Run the same command again; "
            "it skips the accounts that are stored."
        )
