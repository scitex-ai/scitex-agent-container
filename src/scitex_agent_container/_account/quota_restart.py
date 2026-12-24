"""Bound fresh restarts to confirmed quota events from official API probes."""

import fcntl
import json
import os
import time
from datetime import datetime
from pathlib import Path

from .._reconcile._budget import Budget
from .provider_usage_projection import timestamp


def _caps(row):
    """The capped windows of one slot, as {window name: reset time or None}."""
    windows = row.get("capped_windows") or [{}]
    return {str(w.get("name") or ""): timestamp(w.get("resetAt")) for w in windows}


def _forget_ended_caps(handled, slots, now):
    """Drop a handled cap only when its slot is alive or its reset time passed.

    An unknown probe or an absent agent says nothing about the cap.
    """
    for caps in handled.values():
        for slot in list(caps):
            alive = slots.get(slot, {}).get("verdict") == "alive"
            for window, reset in list(caps[slot].items()):
                if alive or (
                    reset and datetime.fromisoformat(reset).timestamp() <= now
                ):
                    del caps[slot][window]
            if not caps[slot]:
                del caps[slot]


def restart_capped_agents(document, *, state_path: Path, running_names, restart, now=None):
    """Restart running consumers once per cap event; unknown never triggers it.

    The lifecycle callback must preflight both roles before replacing a process.
    A restart cannot replenish quota; exhausted credentials retain their reset
    metadata and the successor must select a usable declared credential.
    """
    stamp = time.time() if now is None else now
    observed = document.get("checked_at")
    if not isinstance(observed, (int, float)) or not 0 <= stamp - observed <= 300:
        return [{"status": "unknown", "reason": "quota evidence is stale or missing"}]
    slots = document.get("slots", {})
    candidates = {}
    for alias, row in slots.items():
        if row.get("verdict") != "exhausted":
            continue
        for name in row.get("agents", ()):
            if name in running_names:
                candidates.setdefault(name, {})[alias] = _caps(row)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    reports = []
    with state_path.with_suffix(".lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(state_path.read_text()) if state_path.exists() else {}
        history = state.setdefault("history", {})
        # {agent: {slot: {window: reset time or None}}}
        handled = state.setdefault("handled", {})
        # Up to 0.48.0 "seen" named the agents already restarted for their cap.
        for name in state.pop("seen", {}):
            if name in candidates:
                handled[name] = candidates[name]
        _forget_ended_caps(handled, slots, stamp)
        budget = Budget(history=history, pass_cap=2)

        def persist():
            temporary = state_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(state, sort_keys=True) + "\n")
            os.replace(temporary, state_path)

        for name, caps in sorted(candidates.items()):
            known = handled.get(name, {})
            if all(
                set(windows) <= set(known.get(slot, {}))
                for slot, windows in caps.items()
            ):
                reports.append({"agent": name, "status": "already-restarted"})
                continue
            admission = budget.check(name, stamp)
            if not admission.allowed:
                reports.append({"agent": name, "status": admission.reason})
                continue
            budget.record(name, stamp)
            persist()  # A crashed callback must not lose its restart budget.
            from .._lifecycle._hermes_restart_preflight import reset_probe_cache

            reset_probe_cache()  # A new authoritative cap supersedes recent successes.
            try:
                completed = restart(name, session_override="fresh", drain_timeout_s=30) is not False
            except Exception as exc:
                reports.append({"agent": name, "status": "failed", "error_type": type(exc).__name__})
                continue
            if completed:
                for slot, windows in caps.items():
                    handled.setdefault(name, {}).setdefault(slot, {}).update(windows)
            reports.append({"agent": name, "status": "restarted-fresh" if completed else "refused"})
        persist()
    return reports
