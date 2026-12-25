"""``sac agents list-activity``: what every agent does now, also those outside sac."""

from __future__ import annotations

import json
from pathlib import Path

import click

from ._account_render_usage_page import _pairs, _zone
from ._helpers import _json_flag

_STYLES = {"question": "bold red", "idle": "yellow", "working": "green"}
#: Columns of the table when it does not go to a terminal.
_PIPE_WIDTH = 150
_WORDS = {"done": "just finished"}


def _cells(row, activity, names: dict, zone, labels: dict) -> list[str]:
    from .._activity import _show as show

    agent, state = row.agent, _WORDS.get(row.state, row.state)
    left = [show.left(agent.used_5h), show.left(agent.used_7d)]
    return [
        agent.name,
        f"{state}: {agent.note}" if agent.note else state,
        show.idle(agent) if row.state == "idle" else "",
        show.model(agent),
        show.account(agent, names),
        *(left if activity.quota else []),
        show.clock(agent, activity.at, zone),
        labels.get(agent.host, agent.host),
        "sac" if agent.sac else "tmux",
    ]


def _table(rows, activity, zone, labels: dict):
    from rich.table import Table
    from rich.text import Text

    from .._activity._show import names
    from ._terminal_text import terminal_safe

    table = Table()
    table.add_column("Agent", no_wrap=True)
    table.add_column("State")
    table.add_column("Idle (min)", justify="right")
    for name in ("Model, effort", "Account"):
        table.add_column(name, overflow="fold")
    left = ("Left 5 h (%)", "Left 7 d (%)") if activity.quota else ()
    for name in (*left, "Last activity"):
        table.add_column(name, justify="right")
    for name in ("Host", "In"):
        table.add_column(name, overflow="fold")
    called = names(activity.agents, labels)
    for row in rows:
        texts = _cells(row, activity, called, zone, labels)
        cells = [Text(terminal_safe(text)) for text in texts]
        cells[1].stylize(_STYLES.get(row.state, "dim"))
        table.add_row(*cells)
    return table


def _show_list(activity, zone, idle_after: float, labels: dict, resting=()) -> None:
    """The table, then one line per host with the agents that have no row."""
    from .._activity._show import elsewhere
    from .._activity._view import arrange
    from .._logging import render_rich
    from ._helpers import console
    from ._terminal_text import terminal_safe

    view = arrange(activity, idle_after=idle_after, resting=resting)
    if view.rows:
        width = console.width if console.is_terminal else _PIPE_WIDTH
        table = _table(view.rows, activity, zone, labels)
        render_rich(table, __name__, width=width)
    elif not any(host.unread or host.silent for host in view.hosts):
        click.echo("no agent runs")
    for host in view.hosts:
        parts = [
            f"{len(names)} {word} ({', '.join(names)})"
            for names, word in ((host.unread, "not readable"), (host.stopped, "stopped"))
            if names
        ]
        if parts:
            name = labels.get(host.name, host.name)
            click.echo(terminal_safe(f"{name}: {', '.join(parts)}"))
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
    "--except-host",
    "except_hosts",
    multiple=True,
    metavar="HOSTNAME",
    help="Leave this host out; may be given several times.",
)
@click.option(
    "--idle-after",
    type=click.FloatRange(min=0),
    default=10,
    show_default=True,
    metavar="MINUTES",
    help="Idle for less than this is shown as just finished.",
)
@click.option(
    "--resting",
    multiple=True,
    metavar="AGENT",
    help="This agent is idle on purpose: shown as resting, last. Repeatable.",
)
@click.option(
    "--lang",
    type=click.Choice(["en", "ja"]),
    default="en",
    show_default=True,
    help="Language of the page.",
)
@click.option(
    "--timezone",
    "zone",
    callback=_zone,
    metavar="NAME",
    help="Time zone of the times, for example Asia/Tokyo. Default: this machine's.",
)
@click.option(
    "--label",
    "labels",
    multiple=True,
    callback=_pairs,
    metavar="NAME=TEXT",
    help="Show TEXT for the account or host NAME. Repeatable.",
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
    except_hosts: tuple[str, ...],
    idle_after: float,
    resting: tuple[str, ...],
    lang: str,
    zone,
    labels: dict[str, str],
    no_fanout: bool,
    host_timeout: float,
    socket_name: str | None,
) -> None:
    """List every agent and what it does now, also those that sac did not start.

    Shows the agents that sac started and every Claude Code or Codex that runs in
    a tmux session, on this host and on those of `sac host list`: its state
    (question, idle, just finished, working, unknown), model and effort of its last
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
      $ sac agents list-activity --html agents.html --lang ja --timezone Asia/Tokyo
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
            seen.problems.append("read in a container, not its own tmux")
        return seen

    try:
        activity = look_everywhere(
            look,
            hosts=hosts,
            except_hosts=except_hosts,
            no_fanout=no_fanout,
            host_timeout_s=host_timeout,
            ask_quota=not no_quota,
        )
    except UnknownHostFilter as exc:
        raise click.UsageError(str(exc)) from exc
    if page is not None:
        text = render_page(
            activity,
            lang=lang,
            tz=zone,
            idle_after=idle_after,
            labels=labels,
            resting=resting,
        )
        write_file(page, text)
    if _json_flag(ctx, as_json):
        click.echo(json.dumps(activity.to_dict(), indent=2, ensure_ascii=False))
        return
    if page is not None:
        click.echo(f"Wrote {page}")
    else:
        _show_list(activity, zone, idle_after, labels, resting)
    for problem in activity.said():
        click.echo(terminal_safe(problem))


def register(agent_group: click.Group) -> None:
    agent_group.add_command(list_activity_cmd)


__all__ = ["list_activity_cmd", "register"]
