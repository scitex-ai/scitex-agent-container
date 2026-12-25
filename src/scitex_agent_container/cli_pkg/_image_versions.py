"""The versions of the Workspace image: one list beside the images.

``versions.json`` says which version is current, which ones may still be used
and until when. The build adds a version as ``built``. The verdict of a trial
(:func:`set_verdict`) makes it ``current`` or ``failed``. ``sac image
list-versions`` prints the list and SciTeX Hub shows it. Its form is described in ``docs/images.md``; a change that
breaks a reader needs a new ``SCHEMA``.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from .._runners._atomic import atomic_write_text
from . import _image_activation
from ._image_build_lock import image_build_lock

SCHEMA = 1
FILE_NAME = "versions.json"
#: A version may be used this long after another one became current.
KEPT_FOR = timedelta(days=30)
_ANSWER_WITHIN_S = 60
_VERSION = re.compile(r"\d{4}-\d{4}-\d{6}")
_STATES = ("built", "current", "kept", "failed", "ended")


class VersionsUnusable(RuntimeError):
    """The list, or what it says about the images, cannot be relied on."""


class UseUnknown(RuntimeError):
    """Nobody could say whether a project uses a version."""


def load(folder: Path, image: str) -> dict[str, Any]:
    """The list of *image* in *folder*; without a file, a list with no version."""
    path = folder / FILE_NAME
    try:
        listed = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"schema": SCHEMA, "image": image, "versions": []}
    except (OSError, ValueError) as exc:
        raise VersionsUnusable(f"cannot read {path}: {exc}") from exc
    if not isinstance(listed, dict) or listed.get("schema") != SCHEMA:
        raise VersionsUnusable(f"{path} does not have schema {SCHEMA}")
    try:
        for entry in listed["versions"]:
            # The version becomes part of the name of a file that may be removed.
            if not _VERSION.fullmatch(entry["version"]):
                raise ValueError(f"version {entry['version']!r}")
            if entry["state"] not in _STATES:
                raise ValueError(f"state {entry['state']!r}")
            if not isinstance(entry["last_good"], bool):
                raise ValueError(f"last_good {entry['last_good']!r}")
            if entry["ends_on"] is not None:
                date.fromisoformat(entry["ends_on"])
    except (KeyError, TypeError, ValueError) as exc:
        raise VersionsUnusable(f"{path} has an entry that is wrong: {exc!r}") from exc
    return listed


def _save(folder: Path, listed: dict[str, Any]) -> None:
    path = folder / FILE_NAME
    atomic_write_text(path, json.dumps(listed, indent=2, ensure_ascii=False) + "\n")
    path.chmod(0o644)  # another program, maybe of another user, shows it


def _entry(sif: Path, version: str) -> dict[str, Any]:
    packages = sif.with_suffix(".packages.json")
    contents = json.loads(packages.read_text(encoding="utf-8"))
    built = datetime.fromtimestamp(int(sif.stat().st_mtime), UTC)
    return {
        "version": version,
        "built_at": built.isoformat(),
        "sha256": contents["sha256"],
        "size_bytes": contents["size_bytes"],
        "state": "built",
        "reason": None,
        "ends_on": None,
        "last_good": False,
        "packages_file": packages.name,
    }


def _live_version(folder: Path, image: str) -> str | None:
    link = folder / f"{image}.sif"
    if not link.is_symlink():
        return None
    return link.resolve().stem.removeprefix(f"{image}-")


def _current(listed: dict[str, Any]) -> list[dict[str, Any]]:
    return [entry for entry in listed["versions"] if entry["state"] == "current"]


def add_built(folder: Path, image: str, new: str, today: date) -> None:
    """Take the checked version *new* into the list; it waits for its verdict.

    Images from before there was a list are taken up as well: the live one is
    the current one, and what is older than it is kept.
    """
    listed = load(folder, image)
    versions = listed["versions"]
    known = {entry["version"] for entry in versions}
    live = _live_version(folder, image)
    no_current = not _current(listed)
    for sif in folder.glob(f"{image}-*.sif"):
        version = sif.stem.removeprefix(f"{image}-")
        if (
            version in known
            or not _VERSION.fullmatch(version)
            or not sif.with_suffix(".packages.json").is_file()
        ):
            continue
        entry = _entry(sif, version)
        if version == live and no_current:
            entry["state"] = "current"
        elif version != new and live is not None and version < live:
            entry.update(state="kept", ends_on=(today + KEPT_FOR).isoformat())
        versions.append(entry)
    versions.sort(key=lambda entry: entry["built_at"], reverse=True)
    _save(folder, listed)


def _go_back(containers_dir: Path, image: str, listed: dict[str, Any]) -> None:
    """Make the last good version the current one again."""
    good = next((e for e in listed["versions"] if e["last_good"]), None)
    if good is None:
        raise VersionsUnusable("there is no last good version to go back to")
    sif = containers_dir / image / f"{image}-{good['version']}.sif"
    if not sif.is_file():
        raise VersionsUnusable(f"the image of the last good version is missing: {sif}")
    _image_activation.activate_unlocked(containers_dir, image, sif)
    good.update(state="current", ends_on=None, last_good=False)


def set_verdict(
    containers_dir: Path, image: str, version: str, reason: str | None, today: date
) -> str:
    """Write down whether a version works; return its state.

    Without a *reason* a ``built`` version passed its trial and becomes the
    current one. With a reason a ``built`` or the current version failed; for
    the current one the last good one comes back. The same verdict a second
    time changes nothing. The links always move before the list is written:
    after a stop half-way the same verdict can be given again.
    """
    folder = containers_dir / image
    with image_build_lock(folder, layer=image):
        listed = load(folder, image)
        found = [e for e in listed["versions"] if e["version"] == version]
        if not found:
            raise VersionsUnusable(f"there is no version {version} of {image}")
        entry = found[0]
        if entry["state"] in (("failed",) if reason else ("current", "kept")):
            return entry["state"]
        if entry["state"] not in ("built", "current"):
            raise VersionsUnusable(
                f"version {version} is {entry['state']}: only a built one can pass, "
                "only a built or the current one can fail"
            )
        if reason:
            if entry["state"] == "current":
                _go_back(containers_dir, image, listed)
            entry.update(state="failed", reason=reason)
        else:
            _image_activation.activate_unlocked(
                containers_dir, image, folder / f"{image}-{version}.sif"
            )
            for other in listed["versions"]:
                other["last_good"] = other["state"] == "current"
                if other["last_good"]:
                    ends_on = (today + KEPT_FOR).isoformat()
                    other.update(state="kept", ends_on=ends_on)
            entry["state"] = "current"
        _save(folder, listed)
    return entry["state"]


def ask_command(command: str, version: str, within_s: float = _ANSWER_WITHIN_S) -> int:
    """How many projects use *version*: ``{"count": N}`` printed by *command*."""
    try:
        done = subprocess.run(
            [*shlex.split(command), version],
            capture_output=True,
            text=True,
            timeout=within_s,
            check=True,
        )
        answer = json.loads(done.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise UseUnknown(f"no answer about version {version}: {exc}") from exc
    count = answer.get("count") if isinstance(answer, dict) else None
    if type(count) is not int or count < 0:
        raise UseUnknown(f'the answer about version {version} has no "count"')
    return count


def _past_versions(
    folder: Path, image: str, today: date
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The list, and its entries whose files may go when nobody uses them."""
    listed = load(folder, image)
    live = _live_version(folder, image)
    current = [entry["version"] for entry in _current(listed)]
    if current != ([live] if live else []):
        raise VersionsUnusable(
            f"the list calls {current} current, but the live image is {live}"
        )
    tried = [e for e in listed["versions"] if e["state"] in ("built", "failed")]
    newest = max(tried, key=lambda entry: entry["built_at"], default=None)

    def may_go(entry: dict[str, Any]) -> bool:
        if entry["state"] == "kept":
            return (
                not entry["last_good"]
                and entry["ends_on"] is not None
                and date.fromisoformat(entry["ends_on"]) < today
            )
        if entry["state"] == "ended":  # a removal that was interrupted
            return (folder / f"{image}-{entry['version']}.sif").is_file()
        return entry in tried and entry is not newest

    return listed, [entry for entry in listed["versions"] if may_go(entry)]


def plan_removal(
    folder: Path, image: str, ask: Callable[[str], int], today: date
) -> dict[str, int]:
    """Versions that may go, with the number of projects on them."""
    past = _past_versions(folder, image, today)[1]
    return {entry["version"]: ask(entry["version"]) for entry in past}


def remove_ended(
    folder: Path, image: str, ask: Callable[[str], int], today: date
) -> dict[str, int]:
    """Remove the images of the versions that nobody uses; answer like the plan.

    All questions come first: one without an answer raises, and nothing is
    removed. The package list stays, because the list of versions names it.
    """
    with image_build_lock(folder, layer=image):
        listed, past = _past_versions(folder, image, today)
        counts = {entry["version"]: ask(entry["version"]) for entry in past}
        free = [entry for entry in past if counts[entry["version"]] == 0]
        if free:
            for entry in free:
                entry["state"] = "ended"
            _save(folder, listed)  # first: nobody is offered a file that goes
        for entry in free:
            sif = folder / f"{image}-{entry['version']}.sif"
            sif.with_name(f"{sif.name}.sha256").unlink(missing_ok=True)
            sif.with_suffix(".lock").unlink(missing_ok=True)
            sif.unlink(missing_ok=True)
    return counts


__all__ = [
    "FILE_NAME",
    "KEPT_FOR",
    "SCHEMA",
    "UseUnknown",
    "VersionsUnusable",
    "add_built",
    "ask_command",
    "load",
    "plan_removal",
    "set_verdict",
    "remove_ended",
]
