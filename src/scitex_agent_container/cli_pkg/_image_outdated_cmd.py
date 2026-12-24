"""``sac image list-outdated`` — images with old packages, and who uses them."""

from __future__ import annotations

import json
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


def exit_status(reports: list, failed: dict[str, str]) -> int:
    """Old wins over not checked: it already asks for a rebuild."""
    states = {report.state for report in reports}
    if "old" in states:
        return EXIT_OLD
    if failed or not reports or states != {"current"}:
        return EXIT_NOT_CHECKED
    return EXIT_CURRENT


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
    **sources,
) -> int:
    """Check, print and return the exit status.

    ``load`` gives the agent definitions; ``sources`` go to
    ``check_images`` (``read_packages``, ``latest_of``, ``family``).
    """
    from .._drift import _image_packages as core
    from ._helpers._console import logger

    definitions, failed = (load or core.load_definitions)()
    for agent, why in sorted(failed.items()):
        logger.warning(f"definition of {agent} could not be read: {why}")
    uses = core.images_of_agents(definitions)
    if images:
        try:
            uses = core.images_by_name(images, uses)
        except ValueError as exc:
            raise click.UsageError(str(exc)) from exc
    elif not uses:
        logger.warning("no agent definition names an image; nothing was checked")
    reports = core.check_images(uses, progress=logger.info, **sources)
    # A broken definition can hide an image only when definitions choose them.
    status = exit_status(reports, {} if images else failed)
    if as_json:
        payload = {
            "exit_status": status,
            "images": [report.to_dict() for report in reports],
            "unreadable_definitions": failed,
        }
        click.echo(json.dumps(payload, indent=2))
        return status
    for report in reports:
        for line in report_lines(report):
            _console_out.info(line)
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
    every image named by an agent definition is checked. The versions are read
    inside each image and compared with PyPI. Nothing is built or restarted.

    A running agent keeps the image it was started with; this command looks at
    the image its definition names now.

    \b
    Exit status:
      0  all packages are current
      1  at least one package is old
      2  wrong use
      3  nothing old was found, but an image, a definition or PyPI
         could not be read

    \b
    Example:
      $ sac image list-outdated
      $ sac image list-outdated base --json
      $ sac image list-outdated /data/images/my-image-2026-1224.sif
    """
    ctx.exit(run_list_outdated(images, _json_flag(ctx, as_json)))


__all__ = ["exit_status", "image_list_outdated", "report_lines", "run_list_outdated"]
