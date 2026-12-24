"""``sac image list-outdated`` — images with old packages, and who uses them."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Callable

import click
import scitex_logging as slogging

from ._helpers import _json_flag

EXIT_CURRENT = 0
EXIT_OLD = 1
# 2 is click's own status for wrong use.
EXIT_NOT_CHECKED = 3

# The report is the result of the command: shown at every log level.
_console_out = slogging.getConsole(__name__, level=slogging.INFO)

_COLUMNS = ("PACKAGE", "INSTALLED", "LATEST", "RELEASED", "STATE")


def exit_status(reports: list, running: list, *, incomplete: bool) -> int:
    """Old wins over not checked: it already asks for a rebuild or a restart."""
    states = {item.state for item in (*reports, *running)}
    if "old" in states:
        return EXIT_OLD
    if incomplete or states - {"current"}:
        return EXIT_NOT_CHECKED
    return EXIT_CURRENT


def running_line(row) -> str:
    """One running agent for people."""
    if row.state == "old":
        return (
            f"running {row.agent} on {row.started_on}, its definition names "
            f"{row.definition_image}: takes effect at its next start"
        )
    where = f" on {row.started_on}" if row.started_on else ""
    return f"running {row.agent}{where}: NOT CHECKED: {row.reason}"


def other_hosts_line(elsewhere: dict[str, list[str]]) -> str:
    count = sum(map(len, elsewhere.values()))
    noun = "definition belongs" if count == 1 else "definitions belong"
    hosts = ", ".join(f"{host} ({len(agents)})" for host, agents in elsewhere.items())
    return f"{count} {noun} to other hosts: {hosts}; not checked here"


def report_lines(report) -> list[str]:
    """One image for people."""
    lines = [report.image]
    names = [name for name in report.names if name != report.image]
    if names:
        lines.append(f"  named as: {', '.join(names)}")
    lines.append(f"  agents: {', '.join(report.agents) or 'none'}")
    if report.state == "unreadable":
        return [*lines, f"  NOT CHECKED: {report.reason}"]
    total = report.packages_checked
    if not report.packages:
        return [*lines, f"  all {total} packages are current"]
    counts = [
        f"{count} {state}"
        for state in ("old", "unknown", "ahead")
        if (count := sum(row.state == state for row in report.packages))
    ]
    lines.append(f"  {total} packages: {', '.join(counts)}")
    table = [_COLUMNS] + [
        (
            row.name,
            row.installed,
            row.latest or "-",
            row.released or "-",
            f"{row.state} ({row.reason})" if row.reason else row.state,
        )
        for row in report.packages
    ]
    widths = [max(len(row[i]) for row in table) for i in range(len(_COLUMNS))]
    for row in table:
        cells = (cell.ljust(width) for cell, width in zip(row, widths))
        lines.append(f"    {'  '.join(cells)}".rstrip())
    return lines


def run_list_outdated(
    images: tuple[str, ...],
    as_json: bool,
    *,
    load: Callable | None = None,
    load_running: Callable | None = None,
    pinned_elsewhere: Callable | None = None,
    **sources,
) -> int:
    """Check, print and return the exit status.

    ``load`` gives the agent definitions and ``load_running`` the running
    agents; ``sources`` go to ``check_images`` (``read_packages``,
    ``latest_of``, ``family``).
    """
    from .._drift import _image_packages as core
    from .._drift import _running_images as live
    from ._helpers._console import logger

    definitions, failed = (load or core.load_definitions)()
    here, elsewhere = core.split_by_host(
        definitions, pinned_elsewhere=pinned_elsewhere or core._pinned_elsewhere
    )
    running_problem = ""
    try:
        started = (load_running or live.load_started_agents)([name for name, _ in here])
    except Exception as exc:  # stx-allow: fallback (reason: an unreachable store must not hide the image report; the reason is printed on stderr and in the JSON as running_problem, and gives exit status 3)
        started = []
        running_problem = " ".join((str(exc) or type(exc).__name__).split())[:400]
        logger.warning(f"the running agents could not be read: {running_problem}")
    away = [agent for agents in elsewhere.values() for agent in agents]
    known = [*(name for name, _ in here), *failed, *away]
    found, broken = live.definitions_of(started, known)
    failed = {**failed, **broken}
    for agent, why in sorted(failed.items()):
        logger.warning(f"definition of {agent} could not be read: {why}")
    uses = core.images_of_agents([*here, *found])
    running = live.compare_running(started, uses)
    # A broken definition can hide an image only when definitions choose them.
    incomplete = bool(running_problem) or bool(failed and not images)
    if images:
        try:
            uses = core.images_by_name(images, uses)
        except ValueError as exc:
            raise click.UsageError(str(exc)) from exc
        running = live.rows_about(running, uses)
    else:
        uses = live.with_started_images(uses, running)
        if not uses:
            logger.warning("no agent of this host names an image; none was checked")
            incomplete = incomplete or not elsewhere
    reports = core.check_images(uses, progress=logger.info, **sources)
    status = exit_status(reports, running, incomplete=incomplete)
    if as_json:
        payload = {
            "exit_status": status,
            "images": [report.to_dict() for report in reports],
            "running_agents": [asdict(row) for row in running],
            "running_problem": running_problem,
            "other_hosts_not_checked": {} if images else elsewhere,
            "unreadable_definitions": failed,
        }
        click.echo(json.dumps(payload, indent=2))
        return status
    for report in reports:
        for line in report_lines(report):
            _console_out.info(line)
    for row in running:
        if row.state != "current":
            _console_out.info(running_line(row))
    if elsewhere and not images:
        _console_out.info(other_hosts_line(elsewhere))
    return status


@click.command("list-outdated")
@click.argument("images", nargs=-1, metavar="[IMAGE]...")
@click.option("--json", "as_json", is_flag=True, help="Print only JSON on stdout.")
@click.pass_context
def image_list_outdated(
    ctx: click.Context, images: tuple[str, ...], as_json: bool
) -> None:
    """List images that hold old SciTeX packages and the agents that use them.

    IMAGE is an image file or a layer name (base, scitex, proxy). Without it,
    every image named by an agent definition of this host is checked, and every
    image a running agent was started with. The versions are read inside each
    image and compared with PyPI. Nothing is built or restarted.

    A running agent keeps the image it was started with. When its definition
    names another image by now, both are shown and the agent counts as old.
    Definitions of other hosts are only counted; run the command there.

    \b
    Exit status:
      0  all packages are current
      1  a package is old, or a running agent uses an older image
      2  wrong use
      3  nothing old was found, but an image, a definition, a running
         agent or PyPI could not be read

    \b
    Example:
      $ sac image list-outdated
      $ sac image list-outdated base --json
      $ sac image list-outdated /data/images/my-image-2026-1224.sif
    """
    ctx.exit(run_list_outdated(images, _json_flag(ctx, as_json)))


__all__ = ["exit_status", "image_list_outdated", "report_lines", "run_list_outdated"]
