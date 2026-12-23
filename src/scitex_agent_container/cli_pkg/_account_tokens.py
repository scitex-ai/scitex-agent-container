"""``sac accounts add-token`` and ``check-tokens``: one-year Claude logins."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import click


@click.command("add-token")
@click.argument("names", nargs=-1, required=True, metavar="NAME...")
@click.option(
    "--claude-bin", default="claude", show_default=True, help="The claude program."
)
@click.option(
    "--paste-only",
    is_flag=True,
    help="Do not run `claude setup-token`; only ask for the token.",
)
@click.option("--dry-run", is_flag=True, help="Show what would be stored where.")
@click.option("--yes", "-y", is_flag=True, help="Replace a stored token.")
def add_token_cmd(
    names: tuple[str, ...],
    claude_bin: str,
    paste_only: bool,
    dry_run: bool,
    yes: bool,
) -> None:
    """Log in to each account NAME for one year and store its token.

    For every NAME this runs `claude setup-token`. Approve it in the browser,
    signed in as that account, then paste the token it prints. The token is not
    shown and goes to ~/.scitex/agent-container/claude-login/NAME/token.

    \b
    Example:
      $ sac accounts add-token work private
    """
    from .._account.claude_tokens import (
        ask_state,
        describe,
        save_token,
        store_root,
        token_path,
    )
    from .._state._claude_token_file import read_token_file

    try:
        paths = {name: token_path(name) for name in names}
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    stored = [name for name, path in paths.items() if path.exists()]
    if dry_run:
        for name, path in paths.items():
            click.echo(f"{'replace' if name in stored else 'add'}: {path}")
        return
    if stored and not yes:
        raise click.UsageError(
            f"already stored: {', '.join(stored)}. Leave them out, or pass "
            "--yes/-y to replace them"
        )

    for number, name in enumerate(names, 1):
        click.echo(f"\n[{number}/{len(names)}] account: {name}")
        if not paste_only:
            click.echo(f"In the browser, sign in as {name} before you approve.")
            try:
                subprocess.run([claude_bin, "setup-token"], check=True)
            except (OSError, subprocess.CalledProcessError) as exc:
                raise click.ClickException(f"claude setup-token failed: {exc}") from exc
        # A person must approve this login in a browser and hand over the token.
        # Without a terminal it is read from stdin.
        # audit-cli: interactive-ok
        token = click.prompt("Paste the token (not shown)", hide_input=True)
        state = ask_state(token.strip())
        if state.usable is False and state.used is None:
            raise click.ClickException(
                f"{name}: Anthropic refused this token ({state.detail}); not stored"
            )
        for other in sorted(store_root().glob("*/token")):
            if other.parent.name == name or not state.organization:
                continue
            if ask_state(read_token_file(other)).organization == state.organization:
                raise click.ClickException(
                    f"this token belongs to the same account as "
                    f"{other.parent.name}; not stored. Sign out in the browser, "
                    f"sign in as {name}, and run this again."
                )
        try:
            path = save_token(name, token)
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
        click.echo(f"stored: {path} ({describe(state)})")


@click.command("check-tokens")
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output.")
def check_tokens_cmd(as_json: bool) -> None:
    """Show how much quota each stored one-year login has left.

    Sends one minimal request per account.

    \b
    Example:
      $ sac accounts check-tokens
    """
    from .._account.claude_tokens import ask_state, describe, store_root
    from .._state._claude_token_file import read_token_file

    files: list[Path] = sorted(store_root().glob("*/token"))
    if not files:
        raise click.ClickException(
            f"no token under {store_root()}; add one with `sac accounts add-token NAME`"
        )
    rows = []
    for path in files:
        row: dict[str, object] = {"account": path.parent.name}
        try:
            state = ask_state(read_token_file(path))
            row |= {"usable": state.usable, "used": state.used}
            row |= {"resets_at": state.resets_at, "detail": describe(state)}
        except ValueError as exc:
            row |= {"usable": False, "detail": str(exc)}
        rows.append(row)
    if as_json:
        click.echo(json.dumps(rows, indent=2))
        return
    for row in rows:
        click.echo(f"{row['account']}: {row['detail']}")


def register_token_commands(group: click.Group) -> None:
    group.add_command(add_token_cmd)
    group.add_command(check_tokens_cmd)
