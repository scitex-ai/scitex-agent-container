"""``sac agents list-activity``: what every agent does now, also those outside sac."""

from __future__ import annotations

import json
from pathlib import Path

import click

from ._helpers import _json_flag

_STYLES = {"question": "bold red", "idle": "yellow", "working": "green"}
#: Columns of the table when it does not go to a terminal.
_PIPE_WIDTH = 150


def _cells(agent, now: float, short: dict[str, str], quota: bool) -> list[str]:
    from .._activity import _show as show

    return [
        agent.name,
        f"{agent.state}: {agent.note}" if agent.note else agent.state,
        show.idle(agent),
        show.model(agent),
        show.account(agent, short),
        *([show.left(agent.used_5h), show.left(agent.used_7d)] if quota else []),
        show.clock(agent, now),
        agent.host,
        "sac" if agent.sac else "tmux",
    ]


def _table(agents, now: float, quota: bool):
    from rich.table import Table
    from rich.text import Text

    from .._activity._show import short_names

    from ._terminal_text import terminal_safe

    table = Table()
    table.add_column("Agent", no_wrap=True)
    table.add_column("State")
    table.add_column("Idle (min)", justify="right")
    for name in ("Model, effort", "Account"):
        table.add_column(name, overflow="fold")
    left = ("Left 5 h (%)", "Left 7 d (%)") if quota else ()
    for name in (*left, "Last activity"):
        table.add_column(name, justify="right")
    for name in ("Host", "In"):
        table.add_column(name, overflow="fold")
    short = short_names(agents)
    for agent in agents:
        texts = _cells(agent, now, short, quota)
        cells = [Text(terminal_safe(text)) for text in texts]
        cells[1].stylize(_STYLES.get(agent.state, "dim"))
        table.add_row(*cells)
    return table


def _show_list(activity) -> None:
    """The table of the agents that run, and one line of stopped ones per host."""
    from .._activity._show import elsewhere
    from .._logging import render_rich
    from ._helpers import console
    from ._terminal_text import terminal_safe

    up = [agent for agent in activity.agents if agent.state != "stopped"]
    if up:
        width = console.width if console.is_terminal else _PIPE_WIDTH
        render_rich(_table(up, activity.at, activity.quota), __name__, width=width)
    else:
        click.echo("no agent runs")
    stopped: dict[str, list[str]] = {}
    for agent in activity.agents:
        if agent.state == "stopped":
            stopped.setdefault(agent.host, []).append(agent.name)
    for host, names in sorted(stopped.items()):
        click.echo(terminal_safe(f"stopped on {host}: {', '.join(names)}"))
    if activity.elsewhere:
        click.echo(elsewhere(activity))


@click.command("list-activity")
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output.")
@click.option(
    "--html",
    "page",
    type=click.Path(dir_okay=False, path_type=Path),
    metavar="FILE",
    help="Write one self-contained page to FILE. Its folder must exist.",
)
@click.option(
    "--no-quota",
    is_flag=True,
    help="Ask no account for its quota, and leave its columns out.",
)
@click.option(
    "--host",
    "hosts",
    multiple=True,
    metavar="HOSTNAME",
    help="Only this host; may be given several times. localhost is this one.",
)
@click.option(
    "--no-fanout", is_flag=True, hidden=True, help="Do not ask the other hosts."
)
@click.option(
    "--host-timeout",
    type=click.FloatRange(min=1),
    default=30.0,
    show_default=True,
    metavar="SECONDS",
    help="How long to wait for the other hosts.",
)
@click.option(
    "--socket",
    "socket_name",
    default=None,
    metavar="NAME",
    help="Look at another tmux server of this host (tmux -L NAME).",
)
@click.pass_context
def list_activity_cmd(
    ctx: click.Context,
    as_json: bool,
    page: Path | None,
    no_quota: bool,
    hosts: tuple[str, ...],
    no_fanout: bool,
    host_timeout: float,
    socket_name: str | None,
) -> None:
    """List every agent and what it does now, also those that sac did not start.

    Shows the agents that sac started and every Claude Code or Codex that runs in
    a tmux session, on this host and on those of `sac host list`: its state
    (question, idle, unknown, working, stopped), model and effort of its last
    turn, what is left of its account's quota, and its last activity. "?" means
    that it could not be read. Agents that are only on record for a host that was
    not asked or did not answer are counted below the list; --json names them.
    Agents that were never started are not listed; `sac agents list -v` has them.

    It only reads: no key is typed and no agent is changed. Asking a one-year
    Claude login for its quota is one tiny request to a model, once per host and
    account in use; --no-quota sends none.

    \b
    Example:
      $ sac agents list-activity
      $ sac agents list-activity --html agents.html
      $ sac agents list-activity --host localhost --no-quota --json

    Exit status: 0 also when a host or a session could not be read; the output
    names it.
    """
    from .._account.usage_page.files import write_file
    from .._activity import Quotas, look_everywhere, look_here, render_page
    from .._lifecycle._in_sif_broker import is_in_sif
    from .._screens import Screens
    from ._helpers._agent_list_fleet_model import UnknownHostFilter
    from ._terminal_text import terminal_safe

    if page is not None and not page.absolute().parent.is_dir():
        raise click.UsageError(f"no folder {page.absolute().parent}")

    def look(host: str):
        quotas = None if no_quota else Quotas()
        seen = look_here(host, screens=Screens(socket_name), quotas=quotas)
        if is_in_sif():
            seen.problems.append(f"{host}: read in a container, not its own tmux")
        return seen

    try:
        activity = look_everywhere(
            look,
            hosts=hosts,
            no_fanout=no_fanout,
            host_timeout_s=host_timeout,
            ask_quota=not no_quota,
        )
    except UnknownHostFilter as exc:
        raise click.UsageError(str(exc)) from exc
    if page is not None:
        write_file(page, render_page(activity))
    if _json_flag(ctx, as_json):
        click.echo(json.dumps(activity.to_dict(), indent=2, ensure_ascii=False))
        return
    if page is not None:
        click.echo(f"Wrote {page}")
    else:
        _show_list(activity)
    for problem in activity.problems:
        click.echo(terminal_safe(problem))


def register(agent_group: click.Group) -> None:
    agent_group.add_command(list_activity_cmd)


__all__ = ["list_activity_cmd", "register"]
