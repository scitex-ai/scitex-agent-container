"""The immutable spec identity shown on a row of ``sac agents list``."""

from __future__ import annotations

from typing import Any, Iterable


def spec_uuid_of(
    name: str,
    cfg: Any,
    *,
    host: str = "",
    active_instances: Iterable[dict] = (),
) -> str:
    """Return the identity of the agent ``name`` on ``host``, or ``""``.

    The newest active instance on this host wins, then ``spec.uuid``, then the
    runtime state file where a start keeps the uuid of a spec without one
    (issue #1777). The file is only READ: ``runtime_spec_uuid`` would create a
    new identity, and a list command must not write. An instance of the same
    name on another host is another agent.
    """
    for row in active_instances:
        if row.get("name") == name and row.get("host") == host and row.get("spec_uuid"):
            return str(row["spec_uuid"])
    if cfg is None:
        return ""
    return str(getattr(cfg, "uuid", "") or "") or _runtime_state_uuid(cfg)


def _runtime_state_uuid(cfg: Any) -> str:
    """Read the state file. A missing or damaged one gives ``""``.

    The next start refuses a damaged file; it must not hide the whole list.
    """
    from ...config._spec_uuid import RUNTIME_UUID_FILE, parse_spec_uuid
    from ...runtimes.tui_session import state_dir_for_config

    path = state_dir_for_config(cfg) / RUNTIME_UUID_FILE
    try:
        return parse_spec_uuid(path.read_text(), path=str(path))
    except (OSError, ValueError):  # stx-allow: fallback (reason: see docstring)
        return ""
