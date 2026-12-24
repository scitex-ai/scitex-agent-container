"""Official quota evidence may cause one fresh restart, never an unknown/stale loop."""

from datetime import datetime, timezone
import json

import pytest

from scitex_agent_container._account.api_key_liveness import classify_status, capped_windows
from scitex_agent_container._account.quota_restart import restart_capped_agents


@pytest.mark.parametrize("hours", [5, 24, 168, 720, 744])
def test_official_quota_window_cap_retains_reset_and_does_not_outlive_it(hours):
    # Arrange: Go's official usage payload, with a provider-owned reset.
    now = 1_700_000_000.0
    reset = datetime.fromtimestamp(now + hours * 3600, timezone.utc).isoformat()
    body = json.dumps({"usage": {"rolling": {"percent": 100, "resetsAt": reset}}})
    # Act
    verdict = classify_status("opencode-go", 200, body, now=now)
    windows = capped_windows("opencode-go", body, now=now)
    expired = capped_windows("opencode-go", body, now=now + hours * 3600 + 1)
    # Assert
    assert (verdict[0], windows[0]["resetAt"], expired) == ("exhausted", reset, [])


def test_quota_event_causes_one_fresh_restart_only_for_running_consumers(tmp_path):
    # Arrange
    now = 1_700_000_000.0
    document = {"checked_at": now, "slots": {"KEY": {
        "verdict": "exhausted", "reason": "http-200-quota-weekly",
        "agents": ["running", "stopped"],
    }}}
    calls = []

    def restart(name, **options):
        calls.append((name, options))
        return True

    path = tmp_path / "quota-restarts.json"
    # Act
    first = restart_capped_agents(document, state_path=path, running_names=["running"], restart=restart, now=now)
    second = restart_capped_agents(document, state_path=path, running_names=["running"], restart=restart, now=now + 1)
    # Assert
    assert (first[0]["status"], second[0]["status"], calls) == (
        "restarted-fresh", "already-restarted",
        [("running", {"session_override": "fresh", "drain_timeout_s": 30})],
    )


@pytest.mark.parametrize("verdict,age", [("unknown", 0), ("alive", 0), ("exhausted", 301)])
def test_unknown_healthy_or_stale_evidence_never_restarts(tmp_path, verdict, age):
    # Arrange
    document = {"checked_at": 1000, "slots": {"KEY": {"verdict": verdict, "agents": ["running"]}}}
    calls = []
    # Act
    restart_capped_agents(document, state_path=tmp_path / "state.json", running_names=["running"],
                          restart=lambda *a, **k: calls.append((a, k)), now=1000 + age)
    # Assert
    assert calls == []


NOW = 1_700_000_000.0
RESET = NOW + 86_400


def _capped(*, reset=RESET, agents=("running",)):
    """One exhausted slot, built by the real provider-usage code."""
    resets_at = datetime.fromtimestamp(reset, timezone.utc).isoformat()
    body = json.dumps({"usage": {"weekly": {"percent": 100, "resetsAt": resets_at}}})
    verdict, reason = classify_status("opencode-go", 200, body, now=NOW)
    return {
        "verdict": verdict,
        "reason": reason,
        "agents": list(agents),
        "capped_windows": capped_windows("opencode-go", body, now=NOW),
    }


def _statuses(tmp_path, sweeps):
    """Run one sweep per (seconds, slots) pair; return the last status of each."""
    statuses = []
    for offset, slots in sweeps:
        reports = restart_capped_agents(
            {"checked_at": NOW + offset, "slots": slots},
            state_path=tmp_path / "quota-restarts.json",
            running_names=["running"],
            restart=lambda name, **options: True,
            now=NOW + offset,
        )
        statuses.append(reports[-1]["status"] if reports else None)
    return statuses


@pytest.mark.parametrize(
    "gap",
    [
        {"KEY": {"verdict": "unknown", "agents": ["running"]}},
        {"KEY": {"verdict": "dead", "agents": ["running"]}},
        {"KEY": _capped(agents=())},
        {},
    ],
    ids=["unknown", "dead", "agent-not-listed", "slot-missing"],
)
def test_a_sweep_without_the_cap_does_not_restart_again_for_it(tmp_path, gap):
    # Arrange
    capped = {"KEY": _capped()}
    # Act
    statuses = _statuses(tmp_path, [(0, capped), (3600, gap), (7200, capped)])
    # Assert
    assert statuses == ["restarted-fresh", None, "already-restarted"]


def test_one_unknown_slot_of_two_does_not_restart_again(tmp_path):
    # Arrange
    both = {"A": _capped(), "B": _capped()}
    one = {"A": {"verdict": "unknown", "agents": ["running"]}, "B": _capped()}
    # Act
    statuses = _statuses(tmp_path, [(0, both), (7200, one)])
    # Assert
    assert statuses == ["restarted-fresh", "already-restarted"]


def test_a_reset_time_that_moves_by_seconds_is_the_same_cap(tmp_path):
    # Arrange
    moved = {"KEY": _capped(reset=RESET + 2)}
    # Act
    statuses = _statuses(tmp_path, [(0, {"KEY": _capped()}), (7200, moved)])
    # Assert
    assert statuses == ["restarted-fresh", "already-restarted"]


def test_a_recovered_slot_that_caps_again_restarts_again(tmp_path):
    # Arrange
    capped = {"KEY": _capped()}
    alive = {"KEY": {"verdict": "alive", "agents": ["running"]}}
    # Act
    statuses = _statuses(tmp_path, [(0, capped), (3600, alive), (7200, capped)])
    # Assert
    assert statuses == ["restarted-fresh", None, "restarted-fresh"]


def test_a_cap_after_the_reset_time_is_a_new_cap(tmp_path):
    # Arrange
    following = {"KEY": _capped(reset=RESET + 604_800)}
    # Act
    statuses = _statuses(tmp_path, [(0, {"KEY": _capped()}), (86_401, following)])
    # Assert
    assert statuses == ["restarted-fresh", "restarted-fresh"]


def test_a_second_capped_slot_is_a_new_cap(tmp_path):
    # Arrange
    both = {"A": _capped(), "B": _capped()}
    # Act
    statuses = _statuses(tmp_path, [(0, {"A": _capped()}), (7200, both)])
    # Assert
    assert statuses == ["restarted-fresh", "restarted-fresh"]


def test_memory_of_the_older_version_is_taken_over(tmp_path):
    # Arrange
    old = {"history": {}, "seen": {"running": "f" * 64}}
    (tmp_path / "quota-restarts.json").write_text(json.dumps(old))
    # Act
    statuses = _statuses(tmp_path, [(0, {"KEY": _capped()})])
    # Assert
    assert statuses == ["already-restarted"]
