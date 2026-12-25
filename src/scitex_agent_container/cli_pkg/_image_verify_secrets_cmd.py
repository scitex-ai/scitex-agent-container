"""``sac image verify-no-secrets`` — may this image be given to other people?"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from . import _image_files, _image_secrets
from ._helpers._console import logger

CLEAN, FOUND, NOT_CHECKED = 0, 1, 3
_OWN_LIST = "~/.scitex/agent-container/image-own-names.yaml"


def own_names(own_list: Path | None, skip: bool) -> _image_secrets.OwnNames:
    if skip:
        return _image_secrets.OwnNames()
    path = own_list or Path(_OWN_LIST).expanduser()
    if not path.is_file():
        raise _image_secrets.OwnListInvalid(
            f"no list of own names at {path}: give one with --own-list, or "
            "--no-own-list to look for keys and tokens only"
        )
    return _image_secrets.OwnNames.load(path)


def inspect(
    image: Path, own: _image_secrets.OwnNames, internal: bool = False
) -> _image_secrets.Report:
    """Look through every file of *image*; raise when that is not possible."""
    report = _image_secrets.inspect(_image_files.read_image(image), own, internal)
    if not report.files:
        raise _image_files.ImageUnreadable(f"{image} has no files")
    return report


@click.command("verify-no-secrets")
@click.argument("image", type=click.Path(exists=True, path_type=Path))
@click.option(
    "--own-list",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="YAML file with private_packages (names) and private_text (patterns) "
    f"that must not be in the image. Default: {_OWN_LIST}",
)
@click.option(
    "--no-own-list",
    is_flag=True,
    help="Look for keys and tokens only, not for own names.",
)
@click.option(
    "--internal",
    is_flag=True,
    help="The image stays with us: own addresses inside installed packages "
    "do not count.",
)
@click.option("--json", "as_json", is_flag=True, help="Output as JSON.")
def image_verify_no_secrets(
    image: Path,
    own_list: Path | None,
    no_own_list: bool,
    internal: bool,
    as_json: bool,
) -> None:
    """Read every file of IMAGE (.sif or sandbox folder) and look for secrets.

    Looks for keys and tokens, files that usually hold them, git histories,
    secrets in the environment, private packages and own addresses. Prints
    paths, never the text that was found. Nothing of the image is run.

    \b
    Exit status:
      0  nothing found
      1  something found
      3  could not check everything

    \b
    Examples:
      $ sac image verify-no-secrets scitex-workspace.sif
      $ sac image verify-no-secrets scitex-workspace.sif --json
    """
    if own_list and no_own_list:
        raise click.UsageError("--own-list and --no-own-list exclude each other.")
    problem, report = "", _image_secrets.Report()
    try:
        own = own_names(own_list, no_own_list)
        report = inspect(image, own, internal)
    except (_image_files.ImageUnreadable, _image_secrets.OwnListInvalid) as exc:
        problem = str(exc)
    status = NOT_CHECKED if problem else FOUND if report.findings else CLEAN
    if as_json:
        payload = {
            "image": str(image),
            "status": {CLEAN: "clean", FOUND: "found", NOT_CHECKED: "not checked"}[
                status
            ],
            "problem": problem,
            "own_names_checked": not no_own_list and not problem,
            "internal": internal,
            "files": report.files,
            "size_bytes": report.size_bytes,
            "findings": [{"rule": f.rule, "path": f.path} for f in report.findings],
            "known": [vars(f) for f in report.known],
        }
        click.echo(json.dumps(payload, indent=2, ensure_ascii=False))
        sys.exit(status)
    if problem:
        logger.error("could not check: %s", problem)
        sys.exit(status)
    for finding in report.findings:
        click.echo(f"{finding.rule}: {finding.path}")
    click.echo(
        f"{len(report.findings)} found in {report.files} files "
        f"({report.size_bytes / 1e9:.1f} GB); {len(report.known)} known and "
        "not counted (--json lists them)"
    )
    if internal:
        click.echo("--internal: not a check for giving the image to others")
    if no_own_list:
        click.echo("own names were not looked for (--no-own-list)")
    sys.exit(status)


__all__ = ["image_verify_no_secrets", "inspect", "own_names"]
