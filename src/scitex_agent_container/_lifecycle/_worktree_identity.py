"""Tell one linked worktree from another that stands at the same path.

Path, repository and branch do not say WHICH worktree it is: a worktree can be
moved into the place of another, and git gives the name of its administrative
folder (``.git/worktrees/NAME``) and even the inode to the next worktree once
the old one is pruned. So SAC leaves a random token in that folder. Git keeps
files it does not know there through ``gc``, ``worktree prune``, ``repair`` and
``move``, and deletes them together with the worktree.

An owner record from before the token needs another proof, see
:func:`branch_at_creation`.
"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

__all__ = [
    "ID_FILE",
    "branch_at_creation",
    "ensure_id",
    "points_back",
    "read_id",
    "write_id",
]

ID_FILE = "sac-worktree-id"

_ID = re.compile(r"[0-9a-f]{32}")
#: The first line of a log that still begins with the creation of the worktree.
_CREATION = re.compile(r"(0{40}|0{64}) ")
_LEFT_BRANCH = re.compile(
    r"\t(?:checkout: moving from (\S+) to |Branch: renamed refs/heads/(\S+) to )"
)


def read_id(admin_dir: Path) -> str:
    """The token in this administrative folder, or ``""``."""
    try:
        value = (admin_dir / ID_FILE).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):  # stx-allow: fallback (reason: no readable token is a valid answer; the caller refuses a worktree whose token is missing)
        return ""
    return value if _ID.fullmatch(value) else ""


def write_id(admin_dir: Path, value: str) -> None:
    temporary = admin_dir / f"{ID_FILE}.{os.getpid()}.tmp"
    temporary.write_text(value + "\n", encoding="utf-8")
    temporary.replace(admin_dir / ID_FILE)


def ensure_id(admin_dir: Path) -> str:
    """The token of this worktree; the first call makes it."""
    value = read_id(admin_dir)
    if not value:
        value = uuid.uuid4().hex
        write_id(admin_dir, value)
    return value


def points_back(admin_dir: Path, worktree: Path) -> bool:
    """Whether git's own record of this worktree names this folder."""
    try:
        text = (admin_dir / "gitdir").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):  # stx-allow: fallback (reason: an unreadable record does not name the folder; the caller refuses)
        return False
    # Newer versions of git can write a path relative to the folder itself.
    return bool(text) and (admin_dir / text).resolve() == (worktree / ".git").resolve()


def branch_at_creation(admin_dir: Path) -> str:
    """The branch this worktree was created on, or ``""`` when not provable.

    Git writes no branch name at the creation. The FIRST move away from a
    branch names it: "checkout: moving from X to Y". Any later one proves
    nothing, because another worktree can have visited that branch too. The
    log has to begin with the creation (old commit all zeros); when git has
    expired its beginning, the first move in it is not the first one made.
    """
    try:
        text = (admin_dir / "logs" / "HEAD").read_text(
            encoding="utf-8", errors="replace"
        )
    except OSError:  # stx-allow: fallback (reason: no log means no proof; the caller refuses)
        return ""
    if not _CREATION.match(text):
        return ""
    first = _LEFT_BRANCH.search(text)
    return (first.group(1) or first.group(2)) if first else ""
