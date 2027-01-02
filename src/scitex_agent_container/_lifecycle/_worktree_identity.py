"""Tell one linked worktree from another that stands at the same path.

Path, repository and branch do not say WHICH worktree it is. A worktree can be
moved into the place of another; git gives the name of its administrative folder
(``.git/worktrees/NAME``) and even the inode to the next worktree; and
``git worktree repair`` can tie a foreign folder to the record of the one that
stood there before. So SAC leaves the same random token in two places: in git's
own folder and in the checkout itself. Both have to agree with the owner record.

Git keeps the one in its folder through ``gc``, ``prune``, ``repair`` and
``move`` and deletes it with the worktree. The one in the checkout is listed in
``info/exclude``, so ``git status`` does not show it; ``git clean -x`` deletes it.

An owner record from before the token needs another proof, see
:func:`branch_at_creation` and :func:`rewritten_since_creation`.
"""

from __future__ import annotations

import os
import re
import stat
import uuid
from pathlib import Path

__all__ = [
    "CHECKOUT_FILE",
    "ID_FILE",
    "UnsafeToken",
    "bind",
    "branch_at_creation",
    "new_id",
    "points_back",
    "read_checkout_id",
    "read_id",
    "rewritten_since_creation",
]

ID_FILE = "sac-worktree-id"
CHECKOUT_FILE = ".sac-worktree-id"

_ID = re.compile(r"[0-9a-f]{32}\n?")
#: The first line of a log that still begins with the creation of the worktree.
_CREATION = re.compile(r"(0{40}|0{64}) ")
_LEFT_BRANCH = re.compile(
    r"\t(?:checkout: moving from (\S+) to |Branch: renamed refs/heads/(\S+) to )"
)
_ON_BRANCH = "ref: refs/heads/"


class UnsafeToken(ValueError):
    """Something stands where the token belongs, and it is not a token."""


def _read_token(path: Path) -> str:
    """The token in ``path``, ``""`` when nothing is there; never follows a link."""
    try:
        status = path.lstat()
    except FileNotFoundError:
        return ""
    if not stat.S_ISREG(status.st_mode) or status.st_nlink != 1:
        raise UnsafeToken(f"{path} is a link or not a plain file")
    try:
        with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
            value = stream.read(64).decode("ascii", errors="replace")
    except OSError as exc:
        raise UnsafeToken(f"{path} cannot be read: {exc}") from exc
    if not _ID.fullmatch(value):
        raise UnsafeToken(f"{path} holds something else than a token of sac")
    return value.strip()


def read_id(admin_dir: Path) -> str:
    """The token in git's own folder for the worktree, or ``""``."""
    return _read_token(admin_dir / ID_FILE)


def read_checkout_id(worktree: Path) -> str:
    """The token in the checkout itself, or ``""``."""
    return _read_token(worktree / CHECKOUT_FILE)


def new_id() -> str:
    return uuid.uuid4().hex


def _write_token(path: Path, value: str) -> None:
    current = _read_token(path)  # raises on anything that is not ours
    if current == value:
        return
    if current:
        path.unlink()
    # Exclusive: a file that appears in between is never written over.
    with open(path, "x", encoding="ascii") as stream:
        stream.write(value + "\n")


def _hide_from_status(admin_dir: Path) -> None:
    """Name the file in ``info/exclude``, which all worktrees of a repo share."""
    common = (admin_dir / (admin_dir / "commondir").read_text().strip()).resolve()
    exclude = common / "info" / "exclude"
    line = f"/{CHECKOUT_FILE}"
    text = ""
    if exclude.exists():
        text = exclude.read_text(encoding="utf-8", errors="surrogateescape")
    if line in text.splitlines():
        return
    exclude.parent.mkdir(exist_ok=True)
    start = "\n" if text and not text.endswith("\n") else ""
    with open(exclude, "a", encoding="utf-8") as stream:
        stream.write(f"{start}{line}\n")


def bind(admin_dir: Path, worktree: Path, value: str) -> None:
    """Leave ``value`` in both places. Writes only what is not there yet."""
    read_checkout_id(worktree)  # refuse before anything is written
    _hide_from_status(admin_dir)
    _write_token(admin_dir / ID_FILE, value)
    _write_token(worktree / CHECKOUT_FILE, value)


def points_back(admin_dir: Path, worktree: Path) -> bool:
    """Whether git's own record of this worktree names this folder."""
    try:
        text = (admin_dir / "gitdir").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):  # stx-allow: fallback (reason: an unreadable record does not name the folder; the caller refuses)
        return False
    # Newer versions of git can write a path relative to the folder itself.
    return bool(text) and (admin_dir / text).resolve() == (worktree / ".git").resolve()


def rewritten_since_creation(admin_dir: Path, worktree: Path) -> bool:
    """Whether the ``.git`` file of the checkout is not the one of the creation.

    ``git worktree add`` writes that file and right after it ``commondir`` in its
    own folder. Only a repair, a hand or, with newer git (2.56, not 2.43), a
    ``git worktree move`` writes ``.git`` anew, and then it is the younger one. Such
    a move cannot be told from a repair, so it needs the approval too. The time of
    the last change of the inode is compared, because ``touch`` and ``mv`` cannot
    set that back.
    """
    try:
        link = (worktree / ".git").lstat()
        common = (admin_dir / "commondir").lstat()
    except OSError:  # stx-allow: fallback (reason: what cannot be read cannot be shown to be unchanged; the caller refuses)
        return True
    return not stat.S_ISREG(link.st_mode) or link.st_ctime_ns > common.st_ctime_ns


def branch_at_creation(admin_dir: Path) -> str:
    """The branch this worktree was created on, or ``""`` when not provable.

    Git writes no branch name at the creation. The FIRST move away from a
    branch names it: "checkout: moving from X to Y". Any later one proves
    nothing, because another worktree can have visited that branch too. Without
    any move it is still the branch of the creation. The log has to begin with
    the creation (old commit all zeros); when git has expired its beginning, the
    first move in it is not the first one made.
    """
    try:
        text = (admin_dir / "logs" / "HEAD").read_text(
            encoding="utf-8", errors="replace"
        )
        head = (admin_dir / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:  # stx-allow: fallback (reason: no log means no proof; the caller refuses)
        return ""
    if not _CREATION.match(text):
        return ""
    first = _LEFT_BRANCH.search(text)
    if first:
        return first.group(1) or first.group(2)
    return head.removeprefix(_ON_BRANCH) if head.startswith(_ON_BRANCH) else ""
