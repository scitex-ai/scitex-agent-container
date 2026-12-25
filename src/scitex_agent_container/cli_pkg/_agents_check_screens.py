"""``sac agents check-screens``: sessions that stand still at a menu."""

from __future__ import annotations

import json

import click

from ._helpers import _json_flag


@click.command("check-screens")
@click.argument("patterns", nargs=-1, required=True, metavar="NAME_PATTERN...")
@click.option(
    "--apply",
    "--yes",
    "-y",
    "apply",
    is_flag=True,
    help="Press the keys, send the alarm and remember what was seen.",
)
@click.option(
    "--account",
    default="",
    metavar="NAME",
    help="The account of the sessions that sac does not run, as in "
    "`sac accounts check-tokens`.",
)
@click.option(
    "--alarm-command",
    default="",
    metavar="COMMAND",
    help="Run COMMAND with the alarm on its standard input, one line per session. "
    "Needs --apply.",
)
@click.option(
    "--silent-after",
    "--report-age-max",
    "silent_after",
    type=click.FloatRange(min=1),
    default=None,
    metavar="MINUTES",
    help="Report a session without a sign of life for so long: neither its transcript "
    "nor a status file was written. Never acts on it.",
)
@click.option(
    "--report-age-file",
    "status_files",
    multiple=True,
    metavar="PATTERN",
    help="Status file that a session writes itself, with {name} for the session. May "
    "be given several times. Needs --silent-after.",
)
@click.option(
    "--except",
    "left_out",
    multiple=True,
    metavar="NAME",
    help="Session that may be silent; so may every session that ends in -plain.",
)
@click.option(
    "--socket",
    "socket_name",
    default=None,
    metavar="NAME",
    help="Look at another tmux server (tmux -L NAME).",
)
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output.")
@click.pass_context
def check_screens_cmd(
    ctx: click.Context,
    patterns: tuple[str, ...],
    apply: bool,
    account: str,
    alarm_command: str,
    silent_after: float | None,
    status_files: tuple[str, ...],
    left_out: tuple[str, ...],
    socket_name: str | None,
    as_json: bool,
) -> None:
    """Find tmux sessions of Claude Code that stand still at a menu.

    Looks at every session whose name matches a NAME_PATTERN (* and ? work),
    also at those that sac did not start. Without --apply it only looks: no
    key, no alarm, nothing written down, no account asked for its quota.

    \b
    With --apply:
      usage-limit menu      closed with Esc once the account has quota again;
                            asking that is one tiny request to a model
      permission question   reported at once; answered No after 10 minutes,
                            never Yes
      resume question       the full session is chosen
      any other question    reported after 10 minutes

    The alarm names a session at most once an hour, and once when it is over.

    \b
    Example:
      $ sac agents check-screens 'work-*'
      $ sac agents check-screens 'work-*' helper --account my-account \\
            --apply --alarm-command /path/to/send-alarm

    Exit status: 0 looked at everything, 1 the alarm command failed, 2 tmux or
    a session could not be read.
    """
    from .._screens import Life, Login, Screens, ScreenUnreadable, check_screens

    if status_files and silent_after is None:
        raise click.UsageError("--report-age-file needs --silent-after")
    if any("{name}" not in pattern for pattern in status_files):
        raise click.UsageError("--report-age-file needs {name} in its path")
    try:
        outcome = check_screens(
            patterns,
            screens=Screens(socket_name),
            login=Login.named(account),
            apply=apply,
            alarm_command=alarm_command,
            silent_after=silent_after,
            life=Life(status_files),
            left_out=left_out,
        )
    except ScreenUnreadable as exc:
        click.echo(f"tmux could not be read: {exc}", err=True)
        raise SystemExit(2) from exc
    code = outcome.exit_code()
    if _json_flag(ctx, as_json):
        payload = {
            "mode": "apply" if apply else "look",
            "exit_code": code,
            "skipped": outcome.skipped,
            "sessions": [session.to_dict() for session in outcome.sessions],
            "alarm": outcome.alarm,
        }
        click.echo(json.dumps(payload, indent=2, ensure_ascii=False))
    elif outcome.skipped:
        click.echo("another check is running, nothing done")
    else:
        if not outcome.sessions:
            click.echo(f"no session matches {' '.join(patterns)}")
        for session in outcome.sessions:
            row = session.to_dict()
            minutes = f" for {row['minutes']} min" if row["minutes"] else ""
            detail = f": {row['detail']}" if row["detail"] else ""
            click.echo(f"{row['session']}: {row['state']}{minutes}{detail}")
        if outcome.alarm:
            sent = apply and alarm_command and not outcome.alarm_failed
            click.echo("\nalarm sent:" if sent else "\nalarm, not sent:")
            for line in outcome.alarm:
                click.echo(f"  {line}")
    raise SystemExit(code)


def register(agent_group: click.Group) -> None:
    agent_group.add_command(check_screens_cmd)


__all__ = ["check_screens_cmd", "register"]
