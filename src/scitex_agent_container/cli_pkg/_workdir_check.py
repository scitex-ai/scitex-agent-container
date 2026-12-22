"""Can an agent start in ``spec.workdir``? (``sac agents check``)

``spec.workdir`` only names the directory the agent starts in; it mounts
nothing. A spec without a matching bind passed the preflight as "Ready to
deploy" and then died at launch, because the directory did not exist inside
the container (2026-12-22).

``start`` also refuses a directory that its worktree policy does not admit, for
example one that is not a git repository, so that question is asked here too.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

OK = "ok"
WARN = "warn"
FAIL = "fail"


@dataclass(frozen=True)
class WorkdirVerdict:
    state: str
    message: str


def check_workdir(config: Any) -> WorkdirVerdict:
    """Judge the workdir of a spec that starts on this machine.

    Fails only on proof: the bound host directory is missing, or the workdir
    is a host directory that no bind provides. A workdir that may exist inside
    the image is a warning, since the image is not opened here.
    """
    workdir = str(getattr(config, "expanded_workdir", "") or "")
    if not workdir:
        return WorkdirVerdict(OK, "not set")
    if not _starts_here(config):
        return WorkdirVerdict(WARN, f"{workdir} not checked: starts on another host")

    source = _host_source(config, workdir)
    if source is not None:
        if source.is_dir():
            refusal = _start_refusal(config)
            if refusal:
                return WorkdirVerdict(FAIL, f"start would refuse it: {refusal}")
            return WorkdirVerdict(OK, workdir)
        return WorkdirVerdict(
            FAIL,
            f"{source} does not exist on this machine; create it (for a "
            "repository: clone it there) before starting the agent",
        )

    apptainer = getattr(config, "apptainer", None)
    if getattr(apptainer, "relaxed", False) or getattr(apptainer, "raw_args", None):
        return WorkdirVerdict(
            WARN, f"{workdir} has no bind; relaxed/raw_args may still provide it"
        )
    if _is_host_path(workdir):
        return WorkdirVerdict(
            FAIL,
            f"{workdir} is not mounted into the container; add "
            f"`- {workdir}:{workdir}:rw` to spec.apptainer.binds",
        )
    return WorkdirVerdict(WARN, f"{workdir} has no bind; it must exist in the image")


def _start_refusal(config: Any) -> str:
    """Why ``start`` would refuse this directory; empty when it would not."""
    from .._lifecycle._worktree_policy import (
        WorktreePolicyError,
        check_task_worktree_policy,
    )

    try:
        check_task_worktree_policy(config)
    except WorktreePolicyError as exc:
        return str(exc)
    return ""


def _starts_here(config: Any) -> bool:
    from ..config._host import resolve_hostname
    from .lifecycle._host_chain import chain_hosts
    from .lifecycle._host_identity import _local_host_names

    pinned = chain_hosts(getattr(getattr(config, "hosts_spec", None), "host", None))
    if not pinned:
        return True
    local = _local_host_names(resolve_hostname())
    return any(host in local for host in pinned)


def _host_source(config: Any, workdir: str) -> Path | None:
    """The host directory that a bind mounts at ``workdir``, if any."""
    from ..runtimes._apptainer_bind_guard import _split_bind

    target = PurePosixPath(workdir)
    best: tuple[int, Path] | None = None
    for bind in getattr(getattr(config, "apptainer", None), "binds", None) or []:
        pair = _split_bind(str(bind))
        if pair is None:
            continue
        mounted_at = PurePosixPath(pair[1])
        if not target.is_relative_to(mounted_at):
            continue
        depth = len(mounted_at.parts)
        # The deepest mount wins, as it does in the container.
        if best is None or depth >= best[0]:
            source = Path(pair[0]).expanduser() / target.relative_to(mounted_at)
            best = (depth, source)
    return best[1] if best else None


def _is_host_path(workdir: str) -> bool:
    return Path(workdir).is_relative_to(Path.home()) or Path(workdir).is_dir()


__all__ = ["FAIL", "OK", "WARN", "WorkdirVerdict", "check_workdir"]
