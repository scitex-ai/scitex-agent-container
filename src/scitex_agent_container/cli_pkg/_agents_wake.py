"""``sac agents send-from-folder`` and ``sac agents validate-wake``."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import click

from ._helpers import _json_flag


@click.command("send-from-folder")
@click.argument("folders", nargs=-1, metavar="[FOLDER...]")
@click.option(
    "--apply", "--yes", "-y", "apply", is_flag=True, help="Type the texts that wait."
)
@click.option("--dry-run", is_flag=True, help="Only look (the default).")
@click.option(
    "--socket",
    "socket_name",
    default=None,
    metavar="NAME",
    help="Look at another tmux server (tmux -L NAME).",
)
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output.")
@click.pass_context
def send_from_folder_cmd(
    ctx: click.Context,
    folders: tuple[str, ...],
    apply: bool,
    dry_run: bool,
    socket_name: str | None,
    as_json: bool,
) -> None:
    """Type the texts that programs left for agents into their windows.

    A program writes NAME--ID.txt into a FOLDER; this command, run by a timer, types
    it into the window of the agent NAME, Claude Code or Codex. The folders and limits
    are in the section `wake:` of config.yaml; a FOLDER given here takes their place.
    Without --apply nothing is typed and no file is changed.

    \b
    Each file is named with its result, never with its text:
      delivered   the window took every part; the file is now .delivered
      retry       not now, for example text of a person stands in the input box
      failed      it can never go, or the last try was used; the file is now .failed
      waiting     an earlier text for the same agent comes first
      ready       would be typed (only without --apply)

    \b
    Example:
      $ sac agents send-from-folder --dry-run
      $ sac agents send-from-folder --apply
      $ sac agents send-from-folder /srv/wake --apply --json

    Exit status: 0 nothing failed, 1 a text failed, 2 the configuration, a folder or
    tmux cannot be used.
    """
    from .._screens import Screens, ScreenUnreadable
    from .._wake import Settings, WakeConfigError, wake_from_folders
    from .._wake._folder import FAILED, FOLDER
    from .._wake._text import printable

    if apply and dry_run:
        raise click.UsageError("--dry-run cannot be combined with --apply/--yes/-y")
    try:
        settings = Settings.load()
        if folders:
            given = tuple(Path(folder).absolute() for folder in folders)
            settings = dataclasses.replace(settings, folders=given)
        outcomes = wake_from_folders(settings, Screens(socket_name), apply=apply)
    except WakeConfigError as exc:
        click.echo(str(exc), err=True)
        raise SystemExit(2) from exc
    except ScreenUnreadable as exc:
        click.echo(f"tmux could not be read: {exc}", err=True)
        raise SystemExit(2) from exc
    results = {one.result for one in outcomes}
    code = 2 if FOLDER in results else 1 if FAILED in results else 0
    if _json_flag(ctx, as_json):
        texts = [dataclasses.asdict(one) for one in outcomes]
        mode = "apply" if apply else "look"
        click.echo(json.dumps({"mode": mode, "exit_code": code, "texts": texts}, indent=2))
        raise SystemExit(code)
    if not settings.folders:
        click.echo("no folder: name one, or set wake.folders in config.yaml")
    for one in outcomes:
        parts = f" ({one.parts_done} of {one.parts} parts)" if one.parts > 1 else ""
        reason = f": {one.reason}" if one.reason else ""
        click.echo(f"{one.result}{parts} {printable(one.file)}{reason}")
    raise SystemExit(code)


@click.command("validate-wake")
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output.")
@click.pass_context
def check_wake_cmd(ctx: click.Context, as_json: bool) -> None:
    """Test the whole way of `sac agents send-from-folder`; name the broken stage.

    Two stand-in windows, one like Claude Code and one like Codex, get a long text
    through a folder of their own, on a tmux server of their own. No agent gets
    anything. It also looks whether a text in the configured folders has waited 10
    minutes without any run: then the timer does not work. Takes about ten seconds.

    \b
    Example:
      $ sac agents validate-wake
      $ sac agents validate-wake --json

    Exit status: 0 everything works, 1 a stage is broken.
    """
    from .._wake import check_wake

    stages = check_wake()
    broken = next((stage.name for stage in stages if stage.problem), None)
    if _json_flag(ctx, as_json):
        rows = [dataclasses.asdict(stage) for stage in stages]
        click.echo(json.dumps({"broken": broken, "stages": rows}, indent=2))
    else:
        for stage in stages:
            click.echo(f"{stage.name}: {stage.problem or 'ok'}")
        click.echo(f"BROKEN: {broken}" if broken else "waking works")
    raise SystemExit(1 if broken else 0)


def register(agent_group: click.Group) -> None:
    agent_group.add_command(send_from_folder_cmd)
    agent_group.add_command(check_wake_cmd)


__all__ = ["check_wake_cmd", "register", "send_from_folder_cmd"]
