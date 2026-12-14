"""Status for names with no local registry entry: fleet fallbacks.

Extracted from :mod:`._status` (512-line module limit). A cross-host
dispatched agent resolves from its active ``instances`` row; a resident
seen only through its authoritative heartbeat resolves from that lease,
with aliveness UNKNOWN by construction. ``_status`` re-exports both.
"""

from __future__ import annotations

import time
from typing import Callable


def _remote_instance_status(
    name: str,
    *,
    instance_reader: Callable[[], list[dict]] | None = None,
    heartbeat_reader: Callable[[], list[dict]] | None = None,
) -> dict | None:
    """Build a status dict from the active ``instances`` row for ``name``.

    Used when the LOCAL file registry has no entry — the case for a
    cross-host-dispatched agent, whose row was written into the
    ``instances`` table by the dispatcher (``remote=1`` + peer ``host``
    + peer-resolved ``bound_port``). Returns ``None`` when no active row
    exists (caller raises the normal "not found" error), or on any
    lookup failure.

    The shape mirrors the canonical ``agent_status`` keys callers
    expect, surfacing the family-tree fields (``host``, ``a2a_port`` /
    ``bound_port``, ``remote``, ``spawned_by``) so a remote agent
    resolves rather than erroring.
    """
    try:
        if instance_reader is None:
            from .._state.state_store import list_active_instances

            instance_reader = list_active_instances
        rows = [r for r in instance_reader() if r.get("name") == name]
        if not rows:
            return None
        # list_active_instances orders started_at DESC → newest first.
        row = rows[0]
        bound = row.get("bound_port")
        if bound is None:
            bound = row.get("a2a_port")
        result = {
            "name": name,
            "config": "",
            "screen": row.get("screen", "") or "",
            "started_at": row.get("started_at", "") or "",
            # An unended instances row is ownership/placement evidence, not a
            # live process observation.  Keep the process projection UNKNOWN
            # until host evidence or a fresh heartbeat resolves it.
            "status": "unknown",
            "model": "unknown",
            "runtime": "unknown",
            "harness": "unknown",
            "engine": "unknown",
            "billing_mode": "unspecified",
            "auth_identity": "unknown",
            "runtime_identity_source": "unknown",
            # Cross-host agent: its credentials live on the remote host,
            # not resolvable from here. Keep compatibility alias explicit.
            "stored_credential": "unknown",
            "account": "unknown",
            "host": row.get("host", "") or "",
            "a2a_port": row.get("a2a_port"),
            "bound_port": bound,
            "a2a": {
                # The remote active row records the observed endpoint but not
                # the original spec intent.  Do not infer one from the other.
                "configured_port": None,
                "resolved_port": bound,
                "resolution_source": (
                    "active_instance_bound_port" if bound is not None else "none"
                ),
            },
            "remote": bool(row.get("remote")),
            "spawned_by": row.get("spawned_by"),
        }
        try:
            if heartbeat_reader is None:
                from .._state.state_store import latest_authoritative_heartbeats

                heartbeat_reader = latest_authoritative_heartbeats
            beat = next(
                (
                    value
                    for value in heartbeat_reader()
                    if value.get("agent_id") == name
                ),
                None,
            )
        except Exception:  # stx-allow: fallback (optional lease enrichment must not discard an already-resolved remote instance)
            beat = None
        process_alive: bool | None = None
        resident_state = "unknown"
        if beat is not None:
            from .._state.authoritative_heartbeat import classify_resident_state

            resident_state = classify_resident_state(beat, now=time.time())
            result.update(
                {
                    "model": beat.get("model") or "unknown",
                    "runtime": beat.get("runtime") or "unknown",
                    "harness": beat.get("harness") or "unknown",
                    "engine": beat.get("engine") or "unknown",
                    "host": beat.get("host") or result["host"],
                    "heartbeat": beat,
                    "resident_state": resident_state,
                }
            )
        from .._state.observation import DefinitionState, build_agent_observation

        heartbeat_alive = resident_state == "working"
        process_verdict = (
            "dead"
            if process_alive is False
            else "alive"
            if process_alive is True
            else "unknown"
        )
        evidence = [
            {
                "source": "process",
                "verdict": process_verdict,
                "detail": (
                    "host process evidence"
                    if process_alive is not None
                    else "remote active row is not a live process observation"
                ),
            }
        ]
        if beat is not None:
            evidence.append(
                {
                    "source": "heartbeat",
                    "verdict": "alive" if heartbeat_alive else "unknown",
                    "detail": f"authoritative heartbeat resident state: {resident_state}",
                }
            )
        liveness_verdict = (
            process_verdict
            if process_verdict != "unknown"
            else "alive"
            if heartbeat_alive
            else "unknown"
        )
        result["liveness"] = {"verdict": liveness_verdict, "evidence": evidence}
        result["observation"] = build_agent_observation(
            result, definition_state=DefinitionState.MISSING
        )
        process_state = result["observation"]["process"]["state"]
        result["status"] = {
            "alive": "running",
            "absent": "stopped",
            "exited": "stopped",
        }.get(process_state, "unknown")
        return result
    except Exception:  # stx-allow: fallback (reason: best-effort cross-host status — caller raises the normal "not found" error when None)
        return None


def _heartbeat_only_status(
    name: str,
    *,
    heartbeat_reader: Callable[[], list[dict]] | None = None,
) -> dict | None:
    """Resolve a fleet-visible resident from its current host lease alone.

    OPERATOR ORDER 2026-10-07 (CCT 4187): a heartbeat read by ANOTHER
    agent (which is every reader of this fallback — the local agent has
    a registry entry and never reaches here) must NOT yield a liveness
    verdict. Presence without a local process probe is UNKNOWN, always.
    Work evidence (session-jsonl byte deltas) is surfaced; aliveness
    is not claimed.
    """
    try:
        from .._state.authoritative_heartbeat import classify_resident_state
        if heartbeat_reader is None:
            from .._state.state_store import latest_authoritative_heartbeats

            heartbeat_reader = latest_authoritative_heartbeats

        beat = next(
            (
                value
                for value in heartbeat_reader()
                if value.get("agent_id") == name
            ),
            None,
        )
        if beat is None:
            return None
        resident_state = classify_resident_state(beat, now=time.time())
        # CCT 4187: no local process probe exists on this path (the local
        # agent has a registry entry and never reaches this fallback), so
        # the reader learns NOTHING about aliveness. running/dead collapse
        # to unknown; the heartbeat's work evidence (session-jsonl deltas)
        # is still surfaced on the row.
        running = False
        dead = False
        process_verdict = "unknown"
        liveness_verdict = "unknown"
        result = {
            "name": name,
            "config": "",
            "screen": "",
            "started_at": "",
            "status": "running" if running else "stopped" if dead else "unknown",
            "model": beat.get("model") or "unknown",
            "runtime": beat.get("runtime") or "unknown",
            "harness": beat.get("harness") or "unknown",
            "engine": beat.get("engine") or "unknown",
            "billing_mode": "unspecified",
            "auth_identity": "unknown",
            "runtime_identity_source": "authoritative-heartbeat",
            "stored_credential": "unknown",
            "account": "unknown",
            "host": beat.get("host") or "",
            "resident_state": resident_state,
            "heartbeat": beat,
            "liveness": {
                "verdict": liveness_verdict,
                "evidence": [
                    {
                        "source": "process",
                        "verdict": process_verdict,
                        "detail": "no local process probe on the heartbeat-only path — aliveness unknown by construction (CCT 4187)",
                    },
                    {
                        "source": "heartbeat",
                        # CCT 4187: the heartbeat carries WORK evidence, never
                        # aliveness, to another agent. resident_state stays
                        # visible as binary work-state vocabulary
                        # (working/dead), but the verdict is unknown:
                        # presence is not aliveness.
                        "verdict": "unknown",
                        "detail": f"authoritative heartbeat work state: {resident_state} (presence only, not aliveness)",
                    }
                ],
            },
        }
        from .._state.observation import DefinitionState, build_agent_observation

        result["observation"] = build_agent_observation(
            result, definition_state=DefinitionState.MISSING
        )
        return result
    except Exception:  # stx-allow: fallback (unavailable fleet lease is UNKNOWN and caller retains the normal not-found verdict)
        return None
