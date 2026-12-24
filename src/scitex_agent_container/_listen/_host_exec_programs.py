"""Hold a ``host_exec`` caller to the programs its spec names.

Runs AFTER the group gate and only narrows it. The list comes the same way as
the caller's groups (:mod:`.._state.state_store_groups`): from ``spec.yaml`` in
the fleet's agent folders, else from the policy row written at agent start.
So an edited spec counts from the next request.

With a list in force a request carries only ``argv`` and ``timeout_s``:

* ``env`` is refused. PATH, LD_PRELOAD, BASH_ENV, PYTHONPATH, GIT_* and many
  more change what a permitted program does; no list of bad names is complete.
* ``cwd`` is refused. Programs read settings from the folder they start in
  (``.env``, ``.git/config``, a Makefile). The program starts in the
  listener's own folder.

FAIL CLOSED: a spec that exists but cannot be read, an invalid list, no policy
row, or an unreachable store refuses the call. "No restriction" is only ever
the answer of a policy that was read.

This prevents mistakes; it is no wall against an attacker. sac compares text:
who can write the spec, a permitted script, or a link on its path decides what
runs. ``docs/spec-reference.md`` lists the ways around it.
"""

from __future__ import annotations

import json
from typing import Callable

import yaml

from .._logging import get_logger
from ..config._host_programs import (
    FIELD,
    decode_host_programs,
    parse_host_programs,
    permits,
)

__all__ = ["program_refusal", "resolve_host_programs"]

logger = get_logger(__name__)

Resolver = Callable[..., "list[list[str]] | None"]


def resolve_host_programs(*, name: str) -> list[list[str]] | None:
    """``name``'s list, or ``None`` when its policy names none. RAISES when
    the policy cannot be read."""
    from ..config._group_authority import _default_spec_path

    path = _default_spec_path(name)
    if path is None:
        from .._state.state_store_acl_policy import read_host_programs

        raw = read_host_programs(name=name)
        if raw is None:
            raise LookupError(f"no spec and no policy row found for {name!r}")
        return decode_host_programs(raw)
    with open(path, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh)
    spec = doc.get("spec") if isinstance(doc, dict) else None
    if not isinstance(spec, dict):
        raise ValueError(f"{path} has no 'spec' mapping")
    return parse_host_programs(spec)


def program_refusal(
    caller: str,
    argv: list[str],
    cwd: str | None,
    env: dict[str, str] | None,
    resolver: Resolver = resolve_host_programs,
) -> str | None:
    """Why this call is refused, or ``None`` when it may run."""
    # stx-allow: fallback (reason: not a fallback — every failure to read the
    # policy becomes a refusal, never permission)
    try:
        programs = resolver(name=caller)
    except Exception as exc:
        logger.error(f"host_exec: {FIELD} of {caller!r} unreadable: {exc}")
        return (
            f"host_exec refused: the permitted host programs ({FIELD}) of "
            f"{caller!r} could not be read, so nothing was run. "
            f"{type(exc).__name__}: {exc}"
        )
    if programs is None:
        return None
    if not permits(programs, argv):
        problem = "this command is not one of them"
    elif env:
        problem = f"'env' may not be set (got {', '.join(sorted(env))})"
    elif cwd is not None:
        problem = "'cwd' may not be set; use absolute paths in argv"
    else:
        return None
    listed = "; ".join(json.dumps(entry) for entry in programs) or "none"
    return (
        f"host_exec refused: {FIELD} in the spec of {caller!r} limits it to "
        f"named host programs, and {problem}. Permitted (argv must begin with "
        f"exactly these elements): {listed}"
    )
