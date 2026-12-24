"""The image each running agent was started with, next to its definition's.

The start of an agent records the resolved image file in its birth
certificate (ADR-0028, ``launch_artifacts.apptainer_image``). A definition
names a logical image whose link can move afterwards, so only that record says
what a running agent really uses.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping

from ._image_packages import CURRENT, OLD, UNKNOWN, ImageUse


@dataclass(frozen=True)
class StartedAgent:
    """A running agent and its recorded image, or why that is not known."""

    agent: str
    image: Path | None
    problem: str = ""
    definition_file: str = ""


@dataclass(frozen=True)
class RunningRow:
    """One running agent compared with its definition."""

    agent: str
    started_on: str | None
    definition_image: str | None
    state: str
    reason: str = ""


def recorded_image(birth: Mapping | None) -> tuple[Path | None, str]:
    """``(file, "")`` from a birth certificate, else ``(None, why not)``."""
    from .._lifecycle._runtime_identity import _birth_snapshot

    if birth is None:
        return None, "no record of its start was found"
    artifacts = (_birth_snapshot(birth) or {}).get("launch_artifacts")
    image = artifacts.get("apptainer_image") if isinstance(artifacts, Mapping) else None
    path = image.get("path") if isinstance(image, Mapping) else None
    if not path:
        return None, "the record of its start names no image"
    # A file that was moved and left a link behind is still the same image.
    return Path(str(path)).resolve(), ""


def started_agents(
    rows: Iterable[Mapping],
    read_births: Callable[[list[dict]], Mapping[str, Mapping]],
    *,
    local_host: str,
    defined_here: Iterable[str],
) -> list[StartedAgent]:
    """The agents that run on this host, from the rows of ``sac agents list``."""
    from ..cli_pkg._helpers._agent_list_auth import is_live_status

    here = set(defined_here)
    live: dict[str, str] = {}
    unsure: list[str] = []
    for row in rows:
        if row.get("remote") or row.get("host") not in ("local", local_host):
            continue
        if is_live_status(row.get("status")):
            live[row["name"]] = row.get("path") or ""
        elif row.get("liveness_unknown") and row["name"] in here:
            unsure.append(row["name"])
    births = read_births([{"name": name} for name in live]) if live else {}
    found = [
        StartedAgent(name, *recorded_image(births.get(name)), definition_file)
        for name, definition_file in live.items()
    ]
    found += [
        StartedAgent(name, None, "it is not known whether it runs") for name in unsure
    ]
    return sorted(found, key=lambda started: started.agent)


def load_started_agents(
    defined_here: Iterable[str], *, env: dict | None = None
) -> list[StartedAgent]:
    """:func:`started_agents` of this host.

    Raises when the store is unreachable, and inside a container: every agent
    reads as stopped from there (``liveness_vantage``).
    """
    from .._maintenance._scratch_migrate_liveness import liveness_vantage

    if liveness_vantage(env):
        raise RuntimeError(
            "this is a container, where running agents cannot be seen; "
            "run the command on the host"
        )
    from .._lifecycle._runtime_identity import resolve_bound_birth_records
    from .._state.registry import Registry
    from .._state.state_store import _resolve_host, list_active_instances
    from ..cli_pkg._helpers import get_agent_list_data

    registry = Registry()
    local_host = _resolve_host(None)
    # Agents of other hosts are not looked at, so do not ask those hosts.
    rows = get_agent_list_data(
        registry, running_only=True, remote_status_probe=lambda name, host: "unknown"
    )

    def read_births(wanted: list[dict]) -> Mapping[str, Mapping]:
        entries = {entry.get("name"): entry for entry in registry.list_all()}
        return resolve_bound_birth_records(
            [entries.get(row["name"], row) for row in wanted],
            active_instances=list_active_instances(host=None),
            local_host=local_host,
        )

    return started_agents(
        rows, read_births, local_host=local_host, defined_here=defined_here
    )


def definitions_of(
    started: Iterable[StartedAgent], known: Iterable[str]
) -> tuple[list[tuple[str, object]], dict[str, str]]:
    """``(definitions, failures)`` of running agents that are not in ``known``.

    An agent can be started from a folder that the search of this process does
    not cover; the registry still names the file it came from.
    """
    from ..config import load_config

    names = set(known)
    loaded: list[tuple[str, object]] = []
    failed: dict[str, str] = {}
    for item in started:
        if item.agent in names or not item.definition_file:
            continue
        try:
            loaded.append((item.agent, load_config(item.definition_file)))
        except Exception as exc:  # stx-allow: fallback (reason: one broken definition must not end the check; it is returned by name, printed on stderr and in the JSON by `sac image list-outdated`, and gives exit status 3)
            failed[item.agent] = " ".join((str(exc) or type(exc).__name__).split())[:400]
    return loaded, failed


def compare_running(
    started: Iterable[StartedAgent], uses: Iterable[ImageUse]
) -> list[RunningRow]:
    """Old means: started with another image than the definition names now."""
    named = {agent: use for use in uses for agent in use.agents}
    rows: list[RunningRow] = []
    for item in started:
        use = named.get(item.agent)
        if item.image is None:
            state, reason = UNKNOWN, item.problem
        elif use is None:
            state, reason = UNKNOWN, "no readable definition for this host"
        elif use.path is None:
            state, reason = UNKNOWN, f"its definition's image: {use.problem}"
        else:
            state, reason = (CURRENT if use.path == item.image else OLD), ""
        rows.append(
            RunningRow(
                item.agent,
                str(item.image) if item.image else None,
                use.image if use else None,
                state,
                reason,
            )
        )
    return rows


def with_started_images(
    uses: list[ImageUse], rows: Iterable[RunningRow]
) -> list[ImageUse]:
    """``uses`` plus the images that only a running agent still holds."""
    from ._image_packages import locate_image

    known = {use.image for use in uses}
    extra: dict[str, ImageUse] = {}
    for row in rows:
        if row.started_on and row.started_on not in known | set(extra):
            path, problem = locate_image(row.started_on)
            extra[row.started_on] = ImageUse(row.started_on, path, problem=problem)
    return [*uses, *(extra[key] for key in sorted(extra))]


def rows_about(
    rows: Iterable[RunningRow], uses: Iterable[ImageUse]
) -> list[RunningRow]:
    """The rows that concern ``uses``; one that names no image may concern any."""
    chosen = {name for use in uses for name in (use.image, *use.names)}
    return [
        row
        for row in rows
        if {row.started_on, row.definition_image} & chosen
        or (row.started_on is None and row.definition_image is None)
    ]


__all__ = [
    "RunningRow",
    "StartedAgent",
    "compare_running",
    "definitions_of",
    "load_started_agents",
    "recorded_image",
    "rows_about",
    "started_agents",
    "with_started_images",
]
