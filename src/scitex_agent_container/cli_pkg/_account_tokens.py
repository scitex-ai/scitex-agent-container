"""``sac accounts add-token`` and ``check-tokens``: one-year Claude logins."""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Callable

import click

if TYPE_CHECKING:
    from .._account.claude_tokens import TokenState
    from .._account.quota_left_over import Weekly

WIPE_SCREEN = "\033[H\033[2J\033[3J"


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
@click.option("--yes", "-y", is_flag=True, help="Renew stored tokens too.")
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
    Accounts that are stored already are skipped.

    \b
    Example:
      $ sac accounts add-token work private
    """
    from .._account.claude_tokens import token_path
    from ._account_each import each_account

    try:
        targets = {name: token_path(name) for name in names}
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    def login(name: str) -> str:
        if not paste_only:
            try:
                subprocess.run([claude_bin, "setup-token"], check=True)
            except (OSError, subprocess.CalledProcessError) as exc:
                raise click.ClickException(f"claude setup-token failed: {exc}") from exc
        return _store(name, _ask_token())

    each_account(targets, login, dry_run=dry_run, yes=yes)


def _ask_token() -> str:
    """Read the pasted token, then wipe the one ``setup-token`` printed.

    People copy their terminal into mails, so it must not stay on the screen or
    in the scrollback.
    """
    # A person must approve this login in a browser and hand over the token.
    # Without a terminal it is read from stdin.
    # audit-cli: interactive-ok
    token = click.prompt("Paste the token (not shown)", hide_input=True)
    click.echo(WIPE_SCREEN, nl=False, color=True)
    return token


def _store(name: str, token: str) -> str:
    """Check ``token`` with Anthropic and store it; return a line to show."""
    from .._account.claude_tokens import ask_state, describe, save_token, store_root
    from .._state._claude_token_file import read_token_file

    state = ask_state(token.strip())
    if state.usable is False and state.used is None:
        raise click.ClickException(f"Anthropic refused this token ({state.detail})")
    for other in sorted(store_root().glob("*/token")):
        if other.parent.name == name or not state.organization:
            continue
        if ask_state(read_token_file(other)).organization == state.organization:
            raise click.ClickException(
                f"this token belongs to the same account as {other.parent.name}; "
                f"sign out in the browser and sign in as {name}"
            )
    try:
        path = save_token(name, token)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    return f"stored: {path} ({describe(state)})"


def _duration(
    ctx: click.Context, param: click.Parameter, value: str | None
) -> timedelta | None:
    from .._state.recall import parse_duration

    if value is None:
        return None
    try:
        duration = parse_duration(value)
    except (ValueError, OverflowError) as exc:
        raise click.BadParameter(f"{value!r}: write it like 24h or 90m") from exc
    if not duration:
        raise click.BadParameter("must be longer than nothing")
    return duration


@click.command("check-tokens")
@click.option(
    "--left-over-above",
    type=click.FloatRange(0, 100),
    default=None,
    metavar="PERCENT",
    help="Report accounts with more than PERCENT of their weekly quota left "
    "shortly before its reset. Needs --within.",
)
@click.option(
    "--within",
    callback=_duration,
    default=None,
    metavar="DURATION",
    help="How near the weekly reset must be, e.g. 24h or 90m.",
)
@click.option(
    "--alarm-command",
    default="",
    metavar="COMMAND",
    help="Run COMMAND with these accounts on its standard input, one line each, "
    "once per account and reset. Needs --left-over-above.",
)
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output.")
def check_tokens_cmd(
    left_over_above: float | None,
    within: timedelta | None,
    alarm_command: str,
    as_json: bool,
) -> None:
    """Show how much quota each stored one-year login has left.

    Sends one minimal request per account. With --left-over-above and --within
    each account is left-over, fine or unknown (no quota or reset time read).

    \b
    Example:
      $ sac accounts check-tokens
      $ sac accounts check-tokens --left-over-above 30 --within 24h \\
            --alarm-command /path/to/send-alarm

    Exit status with --left-over-above: 0 all accounts were read, 1 the alarm
    command failed, 2 an account is unknown.
    """
    from .._account.claude_tokens import store_root

    if (left_over_above is None) != (within is None):
        raise click.UsageError("--left-over-above and --within need each other")
    if alarm_command and within is None:
        raise click.UsageError("--alarm-command needs --left-over-above and --within")
    files: list[Path] = sorted(store_root().glob("*/token"))
    if not files:
        raise click.ClickException(
            f"no token under {store_root()}; add one with `sac accounts add-token NAME`"
        )
    code = check_tokens(
        files,
        above=left_over_above,
        within=within,
        alarm_command=alarm_command,
        as_json=as_json,
    )
    raise SystemExit(code)


def check_tokens(
    files: list[Path],
    *,
    above: float | None = None,
    within: timedelta | None = None,
    alarm_command: str = "",
    as_json: bool = False,
    ask: Callable[[str], TokenState] | None = None,
    state_file: Path | None = None,
) -> int:
    """Ask about every token file, print the answers; return the exit status."""
    from .._account.claude_tokens import ask_state, describe
    from .._account.quota_left_over import UNKNOWN, judge, tell_left_over
    from .._state._claude_token_file import read_token_file

    rows: list[dict[str, object]] = []
    accounts: dict[str, Weekly] = {}
    for path in files:
        name = path.parent.name
        row: dict[str, object] = {"account": name}
        state = None
        try:
            state = (ask or ask_state)(read_token_file(path))
            row |= {"usable": state.usable, "used": state.used}
            row |= {"resets_at": state.resets_at, "detail": describe(state)}
        except (OSError, ValueError) as exc:
            row |= {"usable": False, "detail": str(exc)}
        if above is not None and within is not None:
            accounts[name] = judge(state, above=above, within=within)
            row["weekly"] = asdict(accounts[name])
        rows.append(row)
    if as_json:
        click.echo(json.dumps(rows, indent=2))
    else:
        for row in rows:
            weekly = accounts.get(str(row["account"]))
            verdict = f"{weekly.describe()}; now " if weekly else ""
            click.echo(f"{row['account']}: {verdict}{row['detail']}")
    if alarm_command and not tell_left_over(
        accounts, alarm_command, state_file=state_file
    ):
        return 1
    return 2 if any(w.state == UNKNOWN for w in accounts.values()) else 0


def register_token_commands(group: click.Group) -> None:
    group.add_command(add_token_cmd)
    group.add_command(check_tokens_cmd)
