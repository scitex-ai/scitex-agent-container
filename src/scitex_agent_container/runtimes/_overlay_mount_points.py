"""Make room in the overlay for mounts below a folder the agent created itself.

Apptainer prepares the mount points a container lacks in a layer below the
overlay. A folder that the agent created is "opaque": the overlay shows nothing
of the layers below it. A mount added later below such a folder has no place, and
the container does not start ("destination ... doesn't exist in container").
Measured 2026-12-24: an agent wrote below ``/home/ywatanabe`` as Claude Code, was
then started as Codex, and the mount of its Codex login failed.

Only this case is touched; every other mount point stays Apptainer's business.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterator

import scitex_logging as slogging

logger = slogging.getLogger(__name__)

__all__ = ["prepare_mount_points"]

_OPAQUE_FILE = ".wh..wh..opq"
_OPAQUE_ATTRIBUTES = ("user.fuseoverlayfs.opaque", "user.overlay.opaque")


def _values(argv: list[str], *flags: str) -> Iterator[str]:
    """The values of ``--flag VALUE`` and ``--flag=VALUE``, in order."""
    for number, item in enumerate(argv):
        name, joined, value = str(item).partition("=")
        if item in flags and number + 1 < len(argv):
            yield str(argv[number + 1])
        elif joined and name in flags:
            yield value


def _is_opaque(folder: Path) -> bool:
    if (folder / _OPAQUE_FILE).exists():
        return True
    present = set(os.listxattr(folder))
    return any(
        name in present and os.getxattr(folder, name) == b"y"
        for name in _OPAQUE_ATTRIBUTES
    )


def _hidden_mount_point(upper: Path, target: Path) -> Path | None:
    """``target`` in the overlay when an opaque folder hides it, else ``None``."""
    node, opaque = upper, False
    for part in target.parts[1:]:
        node = node / part
        if node.is_symlink() or node.is_file():
            return None
        if not node.exists():
            return upper / target.relative_to("/") if opaque else None
        opaque = opaque or _is_opaque(node)
    return None


def prepare_mount_points(argv: list[str]) -> list[Path]:
    """Create the mount points of ``argv`` that its overlay would hide.

    ``argv`` is the finished launch command. Returns what was created.
    """
    uppers = [
        Path(value.removesuffix(":ro").removesuffix(":rw")) / "upper"
        for value in _values(argv, "--overlay")
    ]
    created: list[Path] = []
    for value in _values(argv, "--bind", "-B"):
        source, *rest = value.split(":")
        target = Path(rest[0] if rest and rest[0] else source)
        if not target.is_absolute() or ".." in target.parts:
            continue
        for upper in uppers:
            point = _hidden_mount_point(upper, target) if upper.is_dir() else None
            if point is None:
                continue
            if Path(source).is_dir():
                point.mkdir(parents=True)
            else:
                point.parent.mkdir(parents=True, exist_ok=True)
                point.touch()
            logger.info("overlay: made the mount point %s", target)
            created.append(point)
    return created
