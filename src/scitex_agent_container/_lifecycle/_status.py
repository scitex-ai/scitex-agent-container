"""``agent_status`` / ``agent_logs`` — read-side lifecycle queries.

Extracted from the former monolithic ``lifecycle.py`` (split for the
512-line module limit). ``lifecycle`` re-exports both names.
"""

from __future__ import annotations

import time
import traceback
from typing import Any, Callable, Optional

from .._state.registry import Registry
from ..config import AgentConfig, load_config, resolve_config
from ._runtime_select import _fallback_workdir, _get_runtime
from ._status_fleet import _heartbeat_only_status, _remote_instance_status  # noqa: F401  (re-export)


def _a2a_status(
    name: str,
    config: AgentConfig | None,
    *,
    port_reader: Callable[[str], int | None] | None = None,
) -> dict[str, str | int | None]:
    """Separate the configured A2A request from its durable live claim.

    A static or ``auto`` spec value is intent, not evidence that a bridge
    bound successfully. The resolved value therefore comes only from the
    durable allocator claim used by ``agents send``; lookup failure remains
    unknown rather than falling back to the configured value.
    """
    configured = (
        getattr(getattr(config, "a2a", None), "port", None)
        if config is not None
        else None
    )
    resolved: int | None = None
    try:
        if port_reader is None:
            from .._state.port_allocator import get_port

            port_reader = get_port
        resolved = port_reader(name)
    except Exception:  # stx-allow: fallback (a status read must not infer or crash when the durable store is unavailable)
        resolved = None
    return {
        "configured_port": configured,
        "resolved_port": resolved,
        "resolution_source": "durable_port_claim" if resolved is not None else "none",
    }


def _resolve_account(config: AgentConfig | None) -> str:
    """Resolve stored Claude Code credential inventory for Anthropic only.

    Hermes and Codex specs retain legacy ``claude`` fields, but those harnesses
    do not authenticate through Claude Code OAuth. They return ``"unknown"``
    rather than publishing unrelated account metadata.

    Tolerant: a missing config or any resolver hiccup maps to
    ``"unknown"`` so status never fails on account lookup.
    """
    if (
        config is None
        or str(getattr(config, "harness", "") or "").strip().lower()
        != "anthropic"
    ):
        return "unknown"
    # stx-allow: fallback (reason: status output must never crash on an
    # account-resolution hiccup; ``"unknown"`` is the right degraded UX.)
    try:
        from .._account.agent_account import resolve_agent_account_label

        env = config.env if config is not None else None
        assigned = (
            getattr(getattr(config, "claude", None), "account", "") or None
            if config is not None
            else None
        )
        return resolve_agent_account_label(env, assigned_account=assigned)
    except Exception:  # stx-allow: fallback (reason: see inline comment)
        return "unknown"


def _runtime_identity(
    name: str,
    config: AgentConfig | None,
    running: bool,
    *,
    registry_entry: dict | None = None,
    active_instances: list[dict] | None = None,
    local_host: str | None = None,
    birth_reader=None,
    evidence_reader=None,
) -> dict:
    """Runtime selection/auth facts, preferring this incarnation's birth."""
    birth = None
    if running:
        try:  # stx-allow: fallback (unavailable birth -> labelled spec fallback)
            from .._state.state_store import _resolve_host, list_active_instances
            from ._runtime_identity import resolve_bound_birth_records

            host = local_host or _resolve_host(None)
            snapshot = (
                active_instances
                if active_instances is not None
                else list_active_instances(host=None)
            )
            births = resolve_bound_birth_records(
                [registry_entry or {"name": name}],
                active_instances=snapshot,
                local_host=host,
                evidence_reader=evidence_reader,
                birth_reader=birth_reader,
            )
            birth = births.get(name)
        except Exception:  # stx-allow: fallback (reason: see inline comment)
            birth = None
    from ._runtime_identity import resolve_runtime_identity

    return resolve_runtime_identity(config, running=running, birth_record=birth)


def _liveness_block(
    name: str,
    config: AgentConfig | None,
    runtime_factory: Optional[Callable[[AgentConfig], Any]],
) -> dict:
    """The ternary liveness verdict + its evidence, for ``agent_status``.

    Tolerant by construction: any failure to gather degrades to an UNKNOWN
    verdict with the reason attached — never to a fabricated DEAD, and never to
    an exception that takes the whole status command down with it.
    """
    from ._verdict import (
        INSTRUMENT_NO_OBSERVATION,
        SOURCE_RESOLVER,
        UNKNOWN,
        LivenessVerdict,
        Signal,
    )
    from ._verdict_resolve import resolve_verdict

    try:
        runtime = None
        if config is not None:
            factory = runtime_factory or _get_runtime
            runtime = factory(config)
        return resolve_verdict(name, config, runtime).to_dict()
    except Exception as exc:  # stx-allow: fallback (reason: an un-gatherable verdict is UNKNOWN with its reason — never a fabricated DEAD, and never a crashed status command)
        return LivenessVerdict(
            agent=name,
            verdict=UNKNOWN,
            signals=(
                Signal(
                    SOURCE_RESOLVER,
                    UNKNOWN,
                    f"could not gather liveness evidence ({type(exc).__name__}: {exc})",
                    INSTRUMENT_NO_OBSERVATION,
                ),
            ),
        ).to_dict()


def agent_status(
    name: str,
    registry: Registry | None = None,
    *,
    runtime_factory: Optional[Callable[[AgentConfig], Any]] = None,
    instance_reader: Callable[[], list[dict]] | None = None,
    heartbeat_reader: Callable[[], list[dict]] | None = None,
    process_probe: Callable[[AgentConfig, Any], Any] | None = None,
    reachability_grace: float | None = None,
) -> dict:
    """Get detailed status for an agent.

    Args:
        name: Agent name.
        registry: Optional registry instance.
        runtime_factory: Real runtime factory (default :func:`_get_runtime`).
        instance_reader: Active placement reader for unregistered names.
        heartbeat_reader: Fleet fallback reader when no local spec exists.
        process_probe: Local process observation for discovered definitions.
        reachability_grace: Seconds a connection failure may stand before
            ``model_reachability`` says ``unreachable`` (default 120).
    """
    registry = registry or Registry()
    entry = registry.get(name)
    if entry is None:
        # An on-disk definition does not need a launch registration. Resolve
        # it before foreign placement, and catch only a true discovery miss:
        # ambiguity and a selected invalid/unreadable spec must stay loud.
        try:
            path = resolve_config(name)
        except FileNotFoundError:
            path = None
        if path is not None:
            from ._status_definition import defined_status

            return defined_status(
                name, path, load_config(path),
                runtime_factory=runtime_factory or _get_runtime,
                instance_reader=instance_reader,
                process_probe=process_probe,
            )
        # Cross-host fallback (sac-agent-spawn design, Rule B/F): a
        # remote-dispatched agent has no LOCAL file-registry entry — its
        # row lives in the ``instances`` table written by the cross-host
        # dispatcher. Resolve status from there so ``sac agents status
        # <remote>`` reports host + bound_port + remote + spawned_by
        # instead of raising "not found in registry".
        remote_status = _remote_instance_status(
            name, instance_reader=instance_reader, heartbeat_reader=heartbeat_reader
        )
        if remote_status is not None:
            return remote_status
        heartbeat_status = _heartbeat_only_status(name, heartbeat_reader=heartbeat_reader)
        if heartbeat_status is not None:
            return heartbeat_status
        raise RuntimeError(f"Agent '{name}' not found in registry")

    runtime_factory = runtime_factory or _get_runtime
    # Config intent and runtime observation are independent evidence.  A failed
    # runtime probe must not erase a successfully loaded configured A2A value.
    try:
        config = load_config(entry["config"])
    except Exception:  # stx-allow: fallback (reason: catch-all safety net — see inline comment for context)
        traceback.print_exc()
        config = None
    running = False
    runtime = None
    if config is not None:
        try:
            runtime = runtime_factory(config)
            running = runtime.is_running(config)
        except Exception:  # stx-allow: fallback (reason: runtime observation is optional evidence; preserve successfully loaded config intent)
            traceback.print_exc()

    result = {
        "name": name,
        "config": entry.get("config", ""),
        "screen": entry.get("screen", ""),
        "started_at": entry.get("started_at", ""),
        "status": "running" if running else "stopped",
        # Stored credential inventory is not actual runtime auth identity.
        "stored_credential": _resolve_account(config),
        "a2a": _a2a_status(name, config),
    }
    result["account"] = result["stored_credential"]  # deprecated inventory alias

    # Runtime-specific detection stays behind a neutral control-plane shape.
    # A live process can still be unable to admit turns (for example a
    # circuit-breaker latch), which is distinct from liveness and idle state.
    if config is not None:
        try:
            control = runtime.observe_control_state(config) if runtime is not None else None
        except Exception:  # stx-allow: fallback (reason: optional adapter observation must not break status)
            control = None
        if control is not None:
            result["runtime_control"] = control

    # TERNARY liveness verdict + THE EVIDENCE FOR IT.
    #
    # ``status`` above is the legacy BOOL ("running"/"stopped"), and it cannot
    # say "I don't know" — so it says one of the two poles and the reader has no
    # way to tell a confident verdict from a coin-flip. An operator staring at
    # ``running | pid=None`` learns nothing at all.
    #
    # ``liveness`` says WHICH and WHY: "ALIVE (delivery: 1 live inbox
    # subscriber)" / "UNKNOWN (heartbeat: beat is 5086s stale …; registry: …)".
    # Aggregate ALIVE must not promote process state: delivery and process are
    # independent dimensions, and the typed observation below owns the legacy
    # running/stopped/unknown projection.
    liveness = _liveness_block(name, config, runtime_factory)
    result["liveness"] = liveness
    result.update(
        _runtime_identity(
            name,
            config,
            running,
            registry_entry=entry,
        )
    )
    # ``config.remote`` was deleted in WI-6; spec.host (host pinning)
    # is the v3 equivalent and is recorded in state.db's ``instances``
    # table rather than echoed back through ``status``.

    # Hook-points / listen / extensions plumbing (todo#286 Phase 4).
    # Counts are exposed so consumers can see what's wired up; command
    # bodies are intentionally NOT echoed to avoid leaking URLs or
    # secrets through status --json.
    if config is not None:
        hooks = config.hooks or {}
        result["hooks_configured"] = {
            key: len(hooks.get(key, []) or [])
            for key in (
                "pre_start",
                "post_start",
                "pre_stop",
                "post_stop",
                "on_compact",
                "on_restart",
                "on_diff",
            )
        }
        result["listen"] = [
            {
                "port": lp.port,
                "proto": lp.proto,
                "path": lp.path,
                "name": lp.name,
                "owner": lp.owner,
            }
            for lp in (config.listen or [])
        ]
        # Opaque pass-through — echoed verbatim.
        result["extensions"] = dict(config.extensions or {})
    else:
        result["hooks_configured"] = {}
        result["listen"] = []
        result["extensions"] = {}

    # Snapshot block — cheap read from cache (todo#286). Never re-gathers.
    # stx-allow: fallback (reason: snapshot module may not yet exist or cache may be absent on first run; None snapshot is valid initial state)
    try:
        from .._state.snapshot import read_latest

        latest = read_latest(name)
        if latest is not None:
            result["snapshot"] = {
                "timestamp": latest.get("timestamp"),
                "has_diff": latest.get("has_diff", False),
                "diff_fields": latest.get("diff_fields", []),
            }
        else:
            result["snapshot"] = None
    except Exception:  # stx-allow: fallback (reason: catch-all safety net — see inline comment for context)
        result["snapshot"] = None

    # Enrich with the rich metadata payload. Canonical source for the
    # Agents-tab dashboard; the MCP sidecar heartbeat shells out to this
    # command rather than duplicating the logic in TypeScript.
    # stx-allow: fallback (reason: agent_meta requires psutil and an active tmux session; metadata enrichment is optional and must never break status)
    try:
        from .._state.agent_meta import collect_rich
        from ._runtime_identity import _is_claude_harness

        workdir = config.expanded_workdir if config else _fallback_workdir(name)
        session = entry.get("screen", "") or (config.screen_name if config else name)
        rich = collect_rich(
            name=name,
            workdir=workdir,
            session=session,
            claude_harness=_is_claude_harness(result),
        )
        # Prefer transcript-derived started_at only if the registry
        # doesn't have one.
        if not result.get("started_at") and rich.get("started_at_transcript"):
            result["started_at"] = rich["started_at_transcript"]
        rich.pop("started_at_transcript", None)
        rich.pop("model_transcript", None)
        # Never let rich overwrite the canonical registry/config fields.
        for k, v in rich.items():
            result.setdefault(k, v)
    except Exception:  # stx-allow: fallback (reason: catch-all safety net — see inline comment for context)
        # Never let metadata collection break status.
        pass

    # Operator mandate (lead a2a 1781e82a, 2026-06-14): surface
    # ``session_jsonl_bytes`` / ``session_jsonl_last_write`` /
    # ``heartbeat_at`` at the TOP level of the status JSON so the
    # kick-cycle can read MOVEMENT objectively without scraping
    # ``heartbeat.json`` or walking the SDK ``sdk_session`` block.
    # All three keys are always present; missing-data renders as
    # ``0`` / ``""`` (explicit empty values, NOT null) so consumers
    # never need a key-existence check.
    # stx-allow: fallback (reason: a state-dir read failure should never break
    # the status command — degrade to the explicit empty shape)
    state_dir = None
    try:
        from ._session_movement import resolve_state_dir, status_movement_fields

        state_dir = resolve_state_dir(name)
        movement = status_movement_fields(state_dir)
    except Exception:  # stx-allow: fallback (reason: catch-all safety net — see inline comment for context)
        movement = {
            "session_jsonl_bytes": 0,
            "session_jsonl_last_write": "",
            "heartbeat_at": "",
        }
    for k, v in movement.items():
        # Don't overwrite a field that a prior enrich step already set —
        # the additive contract says NEW keys, not "always replaces".
        result.setdefault(k, v)

    # Can the harness reach its model endpoint? ok | unreachable | unknown.
    from ._status_reachability import reachability_block

    result["model_reachability"] = reachability_block(
        config, state_dir, grace_seconds=reachability_grace
    )

    try:
        from .._runners._session_state import read_heartbeat

        local_heartbeat = read_heartbeat(state_dir) if state_dir is not None else None
        if isinstance(local_heartbeat, dict) and isinstance(
            local_heartbeat.get("authoritative_heartbeat"), dict
        ):
            from .._state.authoritative_heartbeat import classify_resident_state
            from .._state.state_store import latest_authoritative_heartbeats

            local_resident = dict(local_heartbeat["authoritative_heartbeat"])
            result["heartbeat"] = local_resident
            result["resident_state"] = "dead"
            shared = next(
                (
                    beat
                    for beat in latest_authoritative_heartbeats()
                    if beat.get("agent_id") == name
                ),
                None,
            )
            if shared is not None:
                result["heartbeat"] = shared
                result["resident_state"] = classify_resident_state(
                    shared, now=time.time()
                )
    except Exception:  # stx-allow: fallback (reason: heartbeat enrichment is optional and must not break status)
        pass

    from .._state.observation import DefinitionState, build_agent_observation

    result["observation"] = build_agent_observation(
        result,
        definition_state=(
            DefinitionState.VALID if config is not None else DefinitionState.INVALID
        ),
    )
    # Legacy ``status`` follows the PROCESS dimension only. Communication is a
    # separate fact: a stale inbox subscriber must never promote an unread or
    # exited process to ``running``.
    process_state = result["observation"]["process"]["state"]
    result["status"] = {
        "alive": "running",
        "absent": "stopped",
        "exited": "stopped",
    }.get(process_state, "unknown")

    return result


def agent_logs(
    name: str,
    lines: int = 50,
    registry: Registry | None = None,
    *,
    runtime_factory: Optional[Callable[[AgentConfig], Any]] = None,
) -> str:
    """Get recent logs from an agent.

    Args:
        name: Agent name.
        lines: Number of trailing log lines to return.
        registry: Optional registry instance.
        runtime_factory: Real runtime factory (default :func:`_get_runtime`).
    """
    registry = registry or Registry()
    entry = registry.get(name)
    if entry is None:
        raise RuntimeError(f"Agent '{name}' not found in registry")

    runtime_factory = runtime_factory or _get_runtime
    config = load_config(entry["config"])
    runtime = runtime_factory(config)
    return runtime.logs(config, lines)
