"""``sac image list-versions``, ``set-verdict`` and ``remove-ended-versions``."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import click

from . import _image_versions
from ._helpers._console import logger
from ._image_workspace import IMAGE_NAME


def _folder() -> Path:
    from . import image_group as ig

    return ig._CONTAINERS_DIR / IMAGE_NAME


def _text(entry: dict) -> str:
    state = entry["state"]
    if state == "kept":
        state = f"kept until {entry['ends_on']}"
    if entry["last_good"]:
        state += ", last good one before the current"
    if entry["reason"]:
        state += f", trial failed: {entry['reason']}"
    size = entry["size_bytes"] / 1e9
    return f"{entry['version']}  {entry['built_at']}  {size:.1f} GB  {state}"


@click.command("list-versions")
@click.option("--json", "as_json", is_flag=True, help="Print the list as it is.")
def image_list_versions(as_json: bool) -> None:
    """List the versions of the Workspace image, the newest first.

    \b
    Examples:
      $ sac image list-versions
      $ sac image list-versions --json
    """
    try:
        listed = _image_versions.load(_folder(), IMAGE_NAME)
    except _image_versions.VersionsUnusable as exc:
        logger.error("%s", exc)
        sys.exit(1)
    if as_json:
        click.echo(json.dumps(listed, indent=2, ensure_ascii=False))
        return
    for entry in listed["versions"]:
        click.echo(_text(entry))
    if not listed["versions"]:
        click.echo(f"no version of {IMAGE_NAME} in {_folder()}")


@click.command("set-verdict")
@click.argument("version")
@click.option("--passed", is_flag=True, help="It works: make it the current one.")
@click.option("--failed", "reason", metavar="REASON", help="It does not, and why.")
def image_set_verdict(version: str, passed: bool, reason: str | None) -> None:
    """Say whether VERSION of the Workspace image works.

    Passed, for a newly built one: it becomes the current one, and the one
    before may be used for 30 more days.

    Failed, for a newly built one: the current one stays as it is. Failed, for
    the current one: the last good one before it becomes current again; without
    one, or without its image, this is refused.

    The same verdict twice changes nothing. Any other verdict is refused.

    \b
    Exit status: 0 the verdict is in the list, 1 refused, 2 wrong use.

    \b
    Examples:
      $ sac image set-verdict 2026-1227-223015 --passed
      $ sac image set-verdict 2026-1227-223015 --failed 'no PDF of a paper'
    """
    reason = reason.strip() if reason is not None else None
    if passed == (reason is not None) or reason == "":
        raise click.UsageError("Give either --passed or --failed with a reason.")
    today = datetime.now(UTC).date()
    try:
        state = _image_versions.set_verdict(
            _folder().parent, IMAGE_NAME, version, reason, today
        )
        listed = _image_versions.load(_folder(), IMAGE_NAME)
    except (OSError, RuntimeError) as exc:
        logger.error("refused: %s", exc)
        sys.exit(1)
    if state == "kept":
        click.echo(f"{version} is kept: it was already replaced, nothing changed")
    else:
        click.echo(f"{version} is {state}")
    for entry in listed["versions"]:
        if entry["state"] == "current" and entry["version"] != version:
            click.echo(f"{entry['version']} is current")


@click.command("remove-ended-versions")
@click.option(
    "--in-use-command",
    required=True,
    metavar="COMMAND",
    help="Run COMMAND with a version as its last argument. It prints one JSON "
    'object, {"count": N}: how many projects use this version.',
)
@click.option(
    "--apply",
    "--yes",
    "-y",
    is_flag=True,
    help="Remove; without it only say what would go.",
)
@click.option("--dry-run", is_flag=True, help="Only say what would go (the default).")
def image_remove_ended_versions(
    in_use_command: str, apply: bool, dry_run: bool
) -> None:
    """Remove versions of the Workspace image that are not needed any more.

    These are versions whose last day has passed, failed ones, and ones that a
    newer build came after before they had a verdict. What always stays: the
    current version, the good one before it, the newest one that is built or
    failed, and every version that a project uses.

    When one question has no clear answer within a minute, nothing at all is
    removed. A removed version stays in the list.

    \b
    Exit status: 0 done, 1 nothing removed because something is not clear.

    \b
    Examples:
      $ sac image remove-ended-versions --in-use-command 'count-projects --json'
      $ sac image remove-ended-versions --in-use-command count-projects --apply
    """
    if apply and dry_run:
        raise click.UsageError("--apply and --dry-run exclude each other.")
    act = _image_versions.remove_ended if apply else _image_versions.plan_removal
    ask = partial(_image_versions.ask_command, in_use_command)
    try:
        counts = act(_folder(), IMAGE_NAME, ask, datetime.now(UTC).date())
    except (OSError, RuntimeError) as exc:
        logger.error("stopped: %s", exc)
        sys.exit(1)
    for version, count in counts.items():
        if count:
            click.echo(f"{version} stays, {count} projects use it")
        else:
            click.echo(f"{version} {'removed' if apply else 'would be removed'}")
    if not counts:
        click.echo("no version that may go")


def register(group: click.Group) -> None:
    group.add_command(image_list_versions)
    group.add_command(image_set_verdict)
    group.add_command(image_remove_ended_versions)


__all__ = [
    "image_list_versions",
    "image_set_verdict",
    "image_remove_ended_versions",
    "register",
]
