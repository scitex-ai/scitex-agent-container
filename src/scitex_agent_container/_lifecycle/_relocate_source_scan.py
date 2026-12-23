"""Count what is un-saved in the repos on the host being LEFT.

Supplies :class:`.._relocate_preflight.SourceFacts` — the one preflight check
that is about the source rather than the target. A relocation carries the spec
and (when the transport runs) the transcript; a half-finished branch, a stash and
an unpushed commit stay exactly where they are, on a machine the agent will no
longer be looking at.

WHY THE COUNTS ARE TAKEN LOCALLY AND NOT OVER ssh. The source is where the
coordinator runs. Routing this through the same batched remote probe would mean
measuring the machine the command is on by going out to the network and back —
more ways to fail for a question that needs none of them.

A FAILED SCAN IS ``None``, NEVER ZERO. This is the same rule as
:mod:`_relocate_probe_adapter` and it is even easier to break here, because
``git status --porcelain`` failing and a clean tree BOTH produce no output
lines. Counting lines on a failed run yields 0, "clean", and a relocation that
strands the work it was checking for. So every command's exit code is inspected
and anything other than a clean success leaves the count ``None``, which the
check reports as UNKNOWN and refuses on.

UNPUSHED MEANS: ON NO REMOTE-TRACKING BRANCH. Those are the commits a move
strands. The upstream of the branch is not asked: the branch of an agent's own
worktree normally has none, and its commits may well be on the remote. A
repository WITHOUT a remote has nowhere to push to; that is reported as
un-measured, never as zero.

The runner is injected, so the decision logic is testable against captured git
output with no repo and no subprocess.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from typing import Callable, Sequence

from ._relocate_origin import RepoWork
from ._relocate_preflight import SourceFacts

__all__ = [
    "CommandResult",
    "run_git",
    "scan_repo",
    "scan_session",
    "scan_source",
]


@dataclass(frozen=True)
class CommandResult:
    """One command's output and how it exited. ``exit_code`` is never assumed."""

    stdout: str
    stderr: str
    exit_code: int

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


def run_git(argv: Sequence[str], *, timeout_s: float = 20.0) -> CommandResult:
    """Run a git command, returning its result rather than raising on failure.

    A non-zero exit is DATA here — it is what tells :func:`scan_repo` to leave a
    count unmeasured instead of reading an empty stdout as "clean". Only a
    failure to run git at all becomes an exceptional exit code (127), so the
    caller still sees "this was not measured" rather than a crash mid-preflight.
    """
    try:
        proc = subprocess.run(  # noqa: S603
            list(argv),
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except Exception as exc:  # stx-allow: fallback (reason: a git that could not run must leave the count UNMEASURED, never 0; the reason is preserved on stderr)
        return CommandResult(
            stdout="", stderr=f"{type(exc).__name__}: {exc}", exit_code=127
        )
    return CommandResult(
        stdout=proc.stdout or "", stderr=proc.stderr or "", exit_code=proc.returncode
    )


#: The folder in a main checkout that holds sac's own worktrees.
_WORKTREES = "?? .worktrees/"


def scan_repo(
    path: str,
    *,
    runner: Callable[[Sequence[str]], CommandResult] = run_git,
    skip_worktrees: bool = True,
) -> RepoWork:
    """Measure one repo. Any command that did not succeed leaves its count ``None``.

    Three questions, each independent so a failure costs only its own answer:
    the branch name, the working-tree status, and the commits on no remote. A
    repo whose branch could not be read is still worth counting files in.

    ``skip_worktrees`` leaves out an untracked ``.worktrees/``: it holds the
    separate checkouts of agents, not work of this checkout.
    """
    if not path:
        raise ValueError("scan_repo needs a repo path")

    branch_run = runner(["git", "-C", path, "rev-parse", "--abbrev-ref", "HEAD"])
    branch = branch_run.stdout.strip() if branch_run.ok else ""

    status_run = runner(["git", "-C", path, "status", "--porcelain"])
    uncommitted: int | None
    if status_run.ok:
        uncommitted = len(
            [
                ln
                for ln in status_run.stdout.splitlines()
                if ln.strip() and not (skip_worktrees and ln.startswith(_WORKTREES))
            ]
        )
    else:
        # An empty stdout from a FAILED status is indistinguishable from a clean
        # tree. Refusing to count it is the whole reason this branch exists.
        uncommitted = None

    remote_run = runner(["git", "-C", path, "remote"])
    ahead_run = runner(
        ["git", "-C", path, "rev-list", "--count", "HEAD", "--not", "--remotes"]
    )
    unpushed: int | None
    if remote_run.ok and remote_run.stdout.strip() and ahead_run.ok:
        raw = ahead_run.stdout.strip()
        unpushed = int(raw) if raw.isdigit() else None
    else:
        # Usually "no remote configured". That is NOT zero unpushed commits: all
        # of them exist on this machine only.
        unpushed = None

    return RepoWork(
        path=path, branch=branch, uncommitted=uncommitted, unpushed=unpushed
    )


def scan_source(
    repo_paths: Sequence[str],
    *,
    worktree: str = "",
    runner: Callable[[Sequence[str]], CommandResult] = run_git,
) -> SourceFacts:
    """Scan every repo the agent works in, into the facts preflight consumes.

    ``worktree`` is the agent's own recorded worktree, where its real work is. It
    is scanned as one more repo, unless it is already in ``repo_paths``.

    An empty ``repo_paths`` yields an empty tuple, which is an OBSERVED "no
    repos to strand" and passes the check. That is different from passing no
    facts at all (``SourceFacts()``), which is "nobody looked" and refuses —
    and the difference is the caller's to state deliberately, which is why this
    function does not try to discover repos on its own.
    """
    repos = [scan_repo(p, runner=runner) for p in repo_paths]
    if worktree and worktree not in repo_paths:
        repos.append(scan_repo(worktree, runner=runner, skip_worktrees=False))
    return SourceFacts(repos=tuple(repos))


def scan_session(
    facts: SourceFacts,
    *,
    transcript_dir: str,
    state_dir: str,
    problem: str = "",
) -> SourceFacts:
    """Add the source's transcripts and its runtime session marker to ``facts``.

    Read from the local filesystem for the same reason the repo scan is: the
    source is where the coordinator runs, and going out to the network to measure
    the machine the command is on adds ways to fail and no information.

    A DIRECTORY THAT IS NOT THERE IS ``None``, NOT ``()``. The coordinator is
    usually standing on the source, but it is not guaranteed to be, and a path
    that does not exist HERE is not evidence that it does not exist THERE.
    Reporting an empty scan would turn "I am on the wrong machine" into "this
    agent has no conversation", which is a confident wrong answer about the one
    thing the relocation exists to carry. A directory that IS there and holds no
    transcript is ``()`` — that one is a real observation.

    A missing marker file yields ``""`` (looked, absent) and NOT ``None`` (nobody
    looked): with several transcripts those two lead to different answers, since
    an unread marker may name a file other than the newest.

    ``problem`` says why the folder of the conversation cannot be used, if that
    is already known; the check then reports it instead of "not listed".
    """
    from pathlib import Path

    transcripts: tuple[tuple[str, int | None], ...] | None = None
    directory = Path(transcript_dir) if transcript_dir else None
    if directory is not None and directory.is_dir():
        found: list[tuple[str, int | None]] = []
        for path in sorted(directory.glob("*.jsonl")):
            try:
                mtime: int | None = int(path.stat().st_mtime)
            except OSError:  # stx-allow: fallback (reason: an unreadable mtime must stay UNMEASURED so the choice refuses, never default to 0 and win the "newest" comparison)
                mtime = None
            found.append((path.name, mtime))
        transcripts = tuple(found)

    marker: str | None = None
    if state_dir:
        marker_path = Path(state_dir) / "session_id"
        if marker_path.is_file():
            try:
                marker = marker_path.read_text(encoding="utf-8").strip()
            except OSError:  # stx-allow: fallback (reason: a marker that exists and cannot be read is NOT MEASURED; reading it as absent would silently promote the newest-file rule)
                marker = None
        else:
            marker = ""

    return SourceFacts(
        repos=facts.repos,
        transcripts=transcripts,
        session_marker=marker,
        session_problem=problem,
    )
