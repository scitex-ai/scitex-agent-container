"""Ask git about a checkout that nobody has vouched for yet.

Reading a repository can start programs that its configuration names. Every read
of the worktree gate, the restore and the approval goes through :func:`read_git`,
which lets only these verbs pass:

- ``rev-parse``, ``show-ref``, ``branch --show-current``, ``worktree list``,
  ``config --null``: read refs, settings and git's own folder. No file of
  the checkout is read, no object is converted.
- ``check-attr``: reads the attribute files and prints the name of a filter; it
  does not look whether there is a program behind it.
- ``cat-file --batch`` and ``--batch-check``: print an object as it is stored.
  Only ``--filters`` and ``--textconv`` would convert it; they are not let in.
- ``ls-files``: lists the index and the folders. The one program it could start is
  the filesystem monitor, which is off.
- ``diff-index --cached``: compares a commit with the index, object name against
  object name. The checkout is not read.
- ``status`` and ``diff``: read files whose time changed, and would send them
  through the ``clean`` or ``process`` filter. Every filter that the settings of
  that repository name is overridden with an empty one, which git treats as none.
  What git converts by itself (line endings, ``ident``) stays on, with the
  attributes of the user too: they can only name a filter, never bring one. A
  file with a filter is called modified for that reason; :mod:`._git_status`
  judges it.
  Submodules have settings of their own, so git does not look for changes inside
  them here; the caller asks each one separately.

What else starts a program, and why it does not here: hooks (no folder for them,
and no index is written), external diff and textconv (switched off), a pager
(``cat``, and no terminal), aliases (never replace a verb of git), gpg (only
``log``, ``show``, ``commit``, ``tag``), ssh, remote and credential helpers (no
transport is allowed, which also covers the late fetch of a partial clone).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

__all__ = ["read_git"]

_SETTINGS = (
    "core.fsmonitor=false",
    "core.untrackedCache=false",
    "core.hooksPath=/dev/null",
    "core.pager=cat",
    "diff.external=",
)
#: These convert line endings, which the attributes of the user can ask for.
_WITH_USER_ATTRIBUTES = ("check-attr", "diff", "status")
#: verb -> the words of which one has to follow it, or ``None`` for any.
_VERBS = {
    "branch": ("--show-current",),
    "cat-file": ("--batch", "--batch-check"),
    "check-attr": ("-z",),
    "config": ("--null",),
    "diff": None,
    "diff-index": ("--cached",),
    "ls-files": None,
    "rev-parse": None,
    "show-ref": None,
    "status": None,
    "worktree": ("list",),
}
_NO_PROGRAMS = ("--no-ext-diff", "--no-textconv")
_ADDED = {
    "diff": (*_NO_PROGRAMS, "--ignore-submodules=dirty"),
    "diff-index": _NO_PROGRAMS,
    "status": ("--ignore-submodules=dirty",),
}


def _environment() -> dict[str, str]:
    """Nothing that is meant for git is inherited: GIT_DIR, GIT_CONFIG_*, ..."""
    kept = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return {
        **kept,
        "GIT_ALLOW_PROTOCOL": "none",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
    }


def _run(
    directory: Path,
    args: tuple[str, ...],
    env: dict[str, str],
    timeout_s: float,
    stdin: bytes = b"",
) -> subprocess.CompletedProcess:
    settings = [word for setting in _SETTINGS for word in ("-c", setting)]
    if args[0] not in _WITH_USER_ATTRIBUTES:
        settings += ["-c", "core.attributesFile=/dev/null"]
    return subprocess.run(
        ["git", "--no-optional-locks", *settings, "-C", str(directory), *args],
        check=False,
        input=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        timeout=timeout_s,
    )


def _without_filters(
    directory: Path, env: dict[str, str], timeout_s: float
) -> dict[str, str]:
    """Override each filter by name. By environment: a name may hold a ``=``."""
    asked = ("config", "--null", "--name-only", "--get-regexp", r"^filter\.")
    found = _run(directory, asked, env, timeout_s).stdout.split(b"\0")
    names = {os.fsdecode(name).rpartition(".")[0] for name in found if name}
    pairs = [
        (f"{name}.{key}", value)
        for name in sorted(names)
        for key, value in (
            ("clean", ""),
            ("smudge", ""),
            ("process", ""),
            ("required", "false"),
        )
    ]
    numbered = {"GIT_CONFIG_COUNT": str(len(pairs))}
    for number, (key, value) in enumerate(pairs):
        numbered[f"GIT_CONFIG_KEY_{number}"] = key
        numbered[f"GIT_CONFIG_VALUE_{number}"] = value
    return {**env, **numbered}


def read_git(
    directory: Path | str, *args: str, timeout_s: float, stdin: bytes = b""
) -> subprocess.CompletedProcess:
    """Run one reading verb of git; output in bytes, the exit code unchecked.

    Raises ``OSError`` or ``subprocess.TimeoutExpired`` like ``subprocess.run``.
    """
    verb, rest = args[0], args[1:]
    words = _VERBS.get(verb)
    if verb not in _VERBS or (words and rest[:1] not in [(w,) for w in words]):
        raise ValueError(f"git {' '.join(args[:2])} is not one of the reading verbs")
    if verb == "cat-file" and len(rest) > 1:
        raise ValueError("git cat-file takes no more options here")
    directory = Path(directory)
    env = _environment()
    if verb in ("status", "diff"):
        env = _without_filters(directory, env, timeout_s)
    args = (verb, *_ADDED.get(verb, ()), *rest)
    return _run(directory, args, env, timeout_s, stdin)
