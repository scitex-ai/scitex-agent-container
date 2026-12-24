"""Read-only LOCAL spec-source drift diagnostics.

When ``sac agents start`` (or any lifecycle path that loads a spec)
runs, the agent's spec.yaml may have come from a git-tracked source
directory — on these hosts ``~/.scitex/agent-container/agents`` is a
symlink into ``~/.dotfiles/src/.scitex/...``. If that source repo is
stale (behind its remote) or has unpushed local commits (ahead /
diverged), the agent might run an old spec or have a spec that never
propagates to other hosts.

This module compares the spec source's git working tree against its upstream
tracking branch and returns a :class:`DriftStatus` for ``sac doctor`` and
other diagnostics. Lifecycle launch authority is deliberately stricter and
lives in :mod:`._authority`; diagnostic uncertainty must never be mistaken
for launch permission.

Design constraints (per the work item):

* **FAST** — a single ``git fetch`` per repo, cached for
  ``_FETCH_TTL_S`` seconds so repeated launches don't pay the network
  cost. The rev-list compare itself is local + instant.
* **RESILIENT FOR DIAGNOSTICS** — never raises. A missing git binary, a
  non-repo source dir, an unreachable remote, or any subprocess error
  degrades to ``NOT_A_REPO`` / ``UNREACHABLE`` and the launch proceeds.
* **NO AUTHORITY DECISION** — callers may render these states, but lifecycle
  launch uses :func:`._authority.validate_spec_authority`, which refuses every
  unknown or non-current live source and has no bypass.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from .._logging import write_stream
from ._sibling import warn_if_newer_sibling
from ._status import DriftState, DriftStatus

# How long a successful ``git fetch`` for a given repo stays "fresh".
# Repeated ``sac agents start`` within this window skip the network
# round-trip and reuse the cached fetch. Keeps the hot path cheap.
_FETCH_TTL_S = 60

# Per-git-subprocess wall-clock cap. ``git fetch`` against an
# unreachable remote must not hang a launch; we bound it and treat a
# timeout as UNREACHABLE.
_GIT_TIMEOUT_S = 15

def _run_git(repo: Path, *args: str, timeout: float = _GIT_TIMEOUT_S):
    """Run ``git -C <repo> <args>``; return the CompletedProcess.

    Real subprocess (no mocks). Tests install a ``git`` shim on PATH or
    operate on a real ``git init`` repo. A missing git binary or a
    timeout is raised to the caller.
    """
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def spec_source_repo(
    spec_path: str | Path, *, git_timeout_s: float = _GIT_TIMEOUT_S
) -> Path | None:
    """Return the git working-tree root that contains ``spec_path``.

    Resolves the path first (so a symlinked
    ``~/.scitex/agent-container/agents`` is followed into the real
    ``~/.dotfiles/...`` checkout) and asks git for the toplevel. Returns
    ``None`` when the path is not inside a git working tree or git is
    unavailable. Raises ``subprocess.TimeoutExpired`` when git is too slow
    to answer: that says nothing about the path.
    """
    p = Path(spec_path)
    # Resolve through symlinks so ``git -C`` sees the real checkout, not
    # the symlink-into-dotfiles. ``strict=False`` tolerates a path that
    # doesn't fully exist yet (defensive — caller passes a real file).
    try:
        resolved = p.resolve()
    except OSError:  # stx-allow: fallback (reason: a broken symlink in the spec path must degrade to "no repo", never crash the launch)
        return None
    start = resolved if resolved.is_dir() else resolved.parent
    try:
        proc = _run_git(start, "rev-parse", "--show-toplevel", timeout=git_timeout_s)
    except subprocess.TimeoutExpired:
        raise
    except (
        FileNotFoundError,
        OSError,
        subprocess.SubprocessError,
    ):  # stx-allow: fallback (reason: git missing / unusable → no repo, warn-and-continue)
        return None
    if proc.returncode != 0:
        return None
    top = proc.stdout.strip()
    return Path(top) if top else None


def _upstream_ref(repo: Path, *, git_timeout_s: float) -> str | None:
    """Return the upstream tracking ref of the current branch, or None.

    e.g. ``origin/develop``. ``None`` when no upstream is configured —
    a detached HEAD or a branch with no ``@{upstream}`` — in which case
    drift is undefined and we report UNREACHABLE. Raises
    ``subprocess.TimeoutExpired`` when git is too slow to answer.
    """
    try:
        proc = _run_git(
            repo,
            "rev-parse",
            "--abbrev-ref",
            "--symbolic-full-name",
            "@{upstream}",
            timeout=git_timeout_s,
        )
    except subprocess.TimeoutExpired:
        raise
    except (
        FileNotFoundError,
        OSError,
        subprocess.SubprocessError,
    ):  # stx-allow: fallback (reason: git unusable → treat as no upstream, warn-and-continue)
        return None
    if proc.returncode != 0:
        return None
    ref = proc.stdout.strip()
    return ref or None


def _fetch_cache_path() -> Path:
    """Host-stable cache file for last-fetch timestamps per repo.

    Uses the user-scope runtime dir (NOT project-scope) so the cache is
    one-per-host regardless of which project directory the launch was
    invoked from.
    """
    # Import lazily so a missing scitex_config (optional dep elsewhere)
    # never breaks module import; sac depends on it but be defensive.
    from scitex_config._ecosystem import local_state

    return local_state.user_path("agent-container", "runtime", "drift-fetch.json")


def _load_fetch_cache(cache_path: Path) -> dict:
    """Read the per-repo last-fetch timestamp map; {} on any problem."""
    if not cache_path.exists():
        return {}
    try:
        data = json.loads(cache_path.read_text())
    except (
        OSError,
        ValueError,
    ):  # stx-allow: fallback (reason: a corrupt cache must not break drift detection; treat as empty)
        return {}
    return data if isinstance(data, dict) else {}


def _save_fetch_cache(cache_path: Path, data: dict) -> None:
    """Persist the last-fetch timestamp map; swallow write errors."""
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(data, indent=2))
    except OSError:  # stx-allow: fallback (reason: read-only home / disk-full must not break a launch — the only cost is re-fetching next time)
        pass


def _maybe_fetch(repo: Path, *, now: float, ttl: int) -> bool:
    """Run ``git fetch`` for ``repo`` unless fetched within ``ttl`` seconds.

    Returns True when the remote is reachable (a fresh-cached fetch
    counts as reachable). Returns False when a fetch was attempted and
    failed (unreachable remote / timeout) — the caller maps that to
    UNREACHABLE. The cache is keyed on the resolved repo path.
    """
    cache_path = _fetch_cache_path()
    cache = _load_fetch_cache(cache_path)
    key = str(repo)
    last = cache.get(key)
    if isinstance(last, (int, float)) and (now - last) < ttl:
        return True  # fetched recently — assume still reachable
    try:
        proc = _run_git(repo, "fetch", "--quiet")
    except subprocess.TimeoutExpired:
        return False
    except (
        FileNotFoundError,
        OSError,
        subprocess.SubprocessError,
    ):  # stx-allow: fallback (reason: git missing / unusable → unreachable, warn-and-continue)
        return False
    if proc.returncode != 0:
        return False
    cache[key] = now
    _save_fetch_cache(cache_path, cache)
    return True


def _count_rev_list(repo: Path, range_spec: str, *, git_timeout_s: float) -> int | None:
    """Return ``git rev-list --count <range_spec>`` as an int, or None.

    Raises ``subprocess.TimeoutExpired`` when git is too slow to answer.
    """
    try:
        proc = _run_git(repo, "rev-list", "--count", range_spec, timeout=git_timeout_s)
    except subprocess.TimeoutExpired:
        raise
    except (
        FileNotFoundError,
        OSError,
        subprocess.SubprocessError,
    ):  # stx-allow: fallback (reason: git unusable → cannot count, caller maps to UNREACHABLE)
        return None
    if proc.returncode != 0:
        return None
    out = proc.stdout.strip()
    try:
        return int(out)
    except ValueError:  # stx-allow: fallback (reason: non-numeric git output is malformed; treat as uncountable)
        return None


def check_spec_source_drift(
    spec_path: str | Path,
    *,
    do_fetch: bool = True,
    ttl: int = _FETCH_TTL_S,
    now_fn=time.time,
    git_timeout_s: float = _GIT_TIMEOUT_S,
) -> DriftStatus:
    """Compute the drift of the git repo that contains ``spec_path``.

    Args:
        spec_path: Path to the agent spec.yaml (or its directory).
        do_fetch: When True (default) refresh the remote via a cached
            ``git fetch`` before comparing. Set False to compare against
            whatever the local repo already knows (used by the fleet
            check, which does its own remote refresh).
        ttl: Seconds a successful fetch stays fresh before re-fetching.
        now_fn: Injectable clock (real ``time.time``); tests pass a
            real callable returning a fixed value to exercise the TTL
            without sleeping.
        git_timeout_s: Seconds each local git call may take.

    Returns:
        A :class:`DriftStatus`. NEVER raises — every failure mode maps
        to NOT_A_REPO or UNREACHABLE so a launch is never crashed.
    """
    try:
        return _compute_drift(
            spec_path,
            do_fetch=do_fetch,
            ttl=ttl,
            now_fn=now_fn,
            git_timeout_s=git_timeout_s,
        )
    except subprocess.TimeoutExpired:  # stx-allow: fallback (reason: a loaded host makes git slow; that is "unknown", never a statement about the repo)
        return DriftStatus(state=DriftState.UNREACHABLE, detail="drift check timed out")


def _compute_drift(
    spec_path: str | Path, *, do_fetch: bool, ttl: int, now_fn, git_timeout_s: float
) -> DriftStatus:
    """:func:`check_spec_source_drift` before a time-out is translated."""
    repo = spec_source_repo(spec_path, git_timeout_s=git_timeout_s)
    if repo is None:
        return DriftStatus(
            state=DriftState.NOT_A_REPO,
            detail="spec source is not inside a git working tree",
        )
    upstream = _upstream_ref(repo, git_timeout_s=git_timeout_s)
    if upstream is None:
        return DriftStatus(
            state=DriftState.UNREACHABLE,
            repo=str(repo),
            detail="no upstream tracking branch configured",
        )
    if do_fetch and not _maybe_fetch(repo, now=now_fn(), ttl=ttl):
        return DriftStatus(
            state=DriftState.UNREACHABLE,
            repo=str(repo),
            upstream=upstream,
            detail="git fetch failed (offline / auth / timeout)",
        )
    behind = _count_rev_list(repo, f"HEAD..{upstream}", git_timeout_s=git_timeout_s)
    ahead = _count_rev_list(repo, f"{upstream}..HEAD", git_timeout_s=git_timeout_s)
    if behind is None or ahead is None:
        return DriftStatus(
            state=DriftState.UNREACHABLE,
            repo=str(repo),
            upstream=upstream,
            detail="could not compare HEAD with upstream",
        )
    if behind and ahead:
        state = DriftState.DIVERGED
    elif behind:
        state = DriftState.BEHIND
    elif ahead:
        state = DriftState.AHEAD
    else:
        state = DriftState.CURRENT
    return DriftStatus(
        state=state,
        behind=behind,
        ahead=ahead,
        repo=str(repo),
        upstream=upstream,
    )


def drift_warning_lines(
    status: DriftStatus, *, agent: str | None = None, refusing: bool = False
) -> list[str]:
    """Build the loud stderr lines for a drifted spec source.

    Returns an empty list when ``status`` is CURRENT (nothing to warn).
    NOT_A_REPO / UNREACHABLE produce a single soft note (drift unknown).
    BEHIND / AHEAD / DIVERGED produce a prominent banner that names the
    drift and the exact fix command.

    ``refusing`` switches the banner from WARNING to ERROR and adds the named
    override, so the message the operator reads matches what actually happened.
    A refusal that still says "WARNING" trains the reader to expect a launch.
    """
    if status.state is DriftState.CURRENT:
        return []

    who = f" for agent '{agent}'" if agent else ""
    if status.state in (DriftState.NOT_A_REPO, DriftState.UNREACHABLE):
        return [
            f"sac-drift: spec source{who} could not be drift-checked "
            f"({status.summary()}). Continuing.",
        ]

    repo = status.repo or "<spec-source-repo>"
    if status.state is DriftState.BEHIND:
        fix = f"git -C {repo} pull --ff-only"
        why = (
            f"the spec source is {status.behind} commit(s) BEHIND "
            f"{status.upstream} — you may be launching a STALE spec."
        )
    elif status.state is DriftState.AHEAD:
        fix = f"git -C {repo} push"
        why = (
            f"the spec source has {status.ahead} unpushed local commit(s) "
            f"(AHEAD of {status.upstream}) — this spec will NOT propagate "
            "to other hosts until pushed."
        )
    else:  # DIVERGED
        fix = f"git -C {repo} pull --ff-only   # then resolve, then  git -C {repo} push"
        why = (
            f"the spec source has DIVERGED from {status.upstream} "
            f"({status.ahead} ahead / {status.behind} behind) — it is both "
            "stale AND unpushed."
        )
    bar = "!" * 72
    lines = [
        bar,
        f"sac-drift {'ERROR' if refusing else 'WARNING'}{who}:",
        f"  {why}",
        f"  repo:     {repo}",
        f"  fix:      {fix}",
    ]
    if refusing:
        lines.append("  refusing to start — synchronize the authority source")
    lines.append(bar)
    return lines


def warn_if_spec_source_drifted(
    spec_path: str | Path,
    *,
    agent: str | None = None,
    strict: bool = False,
    do_fetch: bool = True,
    stream=None,
) -> DriftStatus:
    """Check + emit the launch-time drift report to ``stream``.

    Always returns the computed :class:`DriftStatus`. When ``strict`` is
    True AND the local spec is STALE (BEHIND / DIVERGED — see
    :attr:`DriftStatus.is_stale`), raises :class:`SpecSourceDriftError` so
    the caller hard-blocks the launch.

    AHEAD does NOT block even under strict: the spec about to launch is the
    newest one that exists, it merely has not propagated. NOT_A_REPO /
    UNREACHABLE never block either — drift is *unknown* there, not present.

    ``stream=None`` (the default) routes the report through
    ``scitex-logging`` — level-tagged, module-stamped, mirrored to the
    rotating file — because a bare unprefixed line in lifecycle output is
    exactly the no-discipline print the operator called out on 2026-08-15
    (a ``sac-drift:`` line with no level sat between properly-tagged
    ``WARN:`` lines in ``sac-restart``'s output). scitex-logging emits to
    stderr, so ``capsys`` still observes it. Passing an EXPLICIT stream
    keeps the old raw-print contract — that seam is deliberate and some
    callers own their report's destination.

    NEVER raises for any reason other than the deliberate strict-mode
    block: the drift computation itself is fully guarded.
    """
    # stx-allow: fallback (reason: the drift check is a best-effort guard;
    # an unforeseen bug in it must NEVER crash a launch — degrade to a
    # silent "unknown" status and let the agent start)
    try:
        status = check_spec_source_drift(spec_path, do_fetch=do_fetch)
    except (
        Exception
    ) as exc:  # stx-allow: fallback (reason: see above — resilience is the contract)
        status = DriftStatus(
            state=DriftState.UNREACHABLE,
            detail=f"drift check raised {type(exc).__name__}: {exc}",
        )
    refusing = bool(strict and status.is_stale)
    lines = drift_warning_lines(status, agent=agent, refusing=refusing)
    if lines:
        if stream is None:
            # scitex-logging DIRECTLY — no sac-side wrapper, no sac-side
            # logger. Operator ruling 2026-08-15: 「use scitex-logging」/
            # 「you must not re-create logger on your side」/「it is not
            # ssot」. The import is inside the function, not at module
            # scope, because scitex_logging configures handlers on first
            # import and a launch must not pay that at import time.
            import scitex_logging

            log = scitex_logging.getLogger(__name__)
            # A refusal is an error; EVERYTHING ELSE is a warning — including
            # NOT_A_REPO / UNREACHABLE, where drift is merely UNKNOWN.
            #
            # Those two were briefly routed to ``info`` on the grounds that an
            # unknown is not a problem. Measured against the installed sac,
            # that made the line VANISH: the default handler level filters
            # info, so "give this diagnostic a level" turned into "delete this
            # diagnostic". Downgrading a line that always printed is a
            # REGRESSION dressed as tidying — the operator loses the report
            # and nothing announces the loss.
            #
            # Level is chosen by what the READER must do, not by how the
            # emitter feels about the state: "I could not check whether your
            # spec is stale" is a caveat on the launch that just happened, and
            # it has to be visible for that launch to be trusted.
            emit = log.error if refusing else log.warning
            for line in lines:
                emit(line)
        else:
            for line in lines:
                write_stream(line, stream, flush=True)
    # Sibling-copy staleness — a DIFFERENT mechanism from git drift, and
    # deliberately INDEPENDENT of it: it must fire even when the spec
    # source is NOT_A_REPO (the deliberately-not-a-repo live layout is the
    # exact incident case), and it NEVER refuses. It is advisory and
    # degrades to silence on any internal error.
    try:
        warn_if_newer_sibling(spec_path, agent=agent, stream=stream)
    except (
        Exception
    ):  # stx-allow: fallback (reason: the sibling check is advisory and already fully guarded inside _sibling; this second guard keeps "a warning must never crash a launch" true even if that guarantee regressed)
        pass
    if refusing:
        raise SpecSourceDriftError(status, agent=agent)
    return status


class SpecSourceDriftError(RuntimeError):
    """Raised when the spec source is STALE and the start was not overridden.

    Carries the offending :class:`DriftStatus` so the CLI layer can set
    a clear non-zero exit. Only fires for BEHIND / DIVERGED — AHEAD,
    NOT_A_REPO and UNREACHABLE never escalate.
    """

    def __init__(self, status: DriftStatus, *, agent: str | None = None):
        self.status = status
        self.agent = agent
        who = f" for agent '{agent}'" if agent else ""
        super().__init__(
            f"sac-drift: spec source{who} is STALE ({status.summary()}); "
            f"refusing to launch a spec that may be out of date. Synchronize "
            "the authority source before launching."
        )


__all__ = [
    "SpecSourceDriftError",
    "check_spec_source_drift",
    "drift_warning_lines",
    "spec_source_repo",
    "warn_if_spec_source_drifted",
]
