"""``run.in_memory``: is a folder really on a tmpfs that is never swapped out?

A path below ``/dev/shm`` proves nothing by itself: a link can be swapped in
after the definition was read, a disk can be mounted there, and the pages of an
ordinary tmpfs go to the swap file. So the launcher asks the kernel's own list,
``/proc/self/mountinfo``, right before it writes. ``noswap`` is demanded
always, also on a machine without swap: swap can be switched on later.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

__all__ = ["memory_fault", "mount_of"]

MOUNTINFO = Path("/proc/self/mountinfo")


def _plain(field: str) -> str:
    """Undo the kernel's octal escapes (space, tab, newline, backslash)."""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def mount_of(path: str, mountinfo: str) -> tuple[str, str, frozenset[str]] | None:
    """``(mount point, filesystem, options)`` of the longest mount above ``path``.

    Of two mounts on one point the later one counts: it covers the other.
    """
    best = None
    for line in mountinfo.splitlines():
        left, dash, right = line.partition(" - ")
        fields, tail = left.split(), right.split()
        if not dash or len(fields) < 6 or len(tail) < 3:
            continue
        point = _plain(fields[4])
        if path != point and not path.startswith(point.rstrip("/") + "/"):
            continue
        if best is None or len(point) >= len(best[0]):
            best = (point, tail[0], frozenset((fields[5] + "," + tail[2]).split(",")))
    return best


def memory_fault(path: str | Path, mountinfo: str | None = None) -> str | None:
    """Why ``path`` may not hold a run in memory; ``None`` when it may.

    ``path`` need not exist yet. ``mountinfo`` is the text to read instead of
    the kernel's list.
    """
    path = str(path)
    real = os.path.realpath(path)
    if real != path:
        return f"{path} now leads to {real}; a link was put in its way"
    text = MOUNTINFO.read_text() if mountinfo is None else mountinfo
    found = mount_of(path, text)
    if found is None:
        return f"no mount is known for {path}"
    point, kind, options = found
    if kind != "tmpfs":
        return f"{path} lies on {point} ({kind}), not in memory"
    if "noswap" not in options:
        return f"{path} lies on {point}, a tmpfs without noswap: it can be swapped to a disk"
    return None
