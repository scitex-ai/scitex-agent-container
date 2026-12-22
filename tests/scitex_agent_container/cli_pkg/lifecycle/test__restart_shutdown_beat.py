"""The old runner's last beat must not make a good restart look failed.

Regression, 2026-12-22: a headless agent cycled, but the verdict read the beat
its old runner wrote while shutting down and said "did NOT cycle".
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

import scitex_agent_container.cli_pkg.lifecycle._restart_local as restart_local
from scitex_agent_container.cli_pkg.lifecycle._restart_verify import SessionObservation

_RUNTIME_KEY = "SCITEX_AGENT_CONTAINER_RUNTIME_DIR"


@pytest.fixture
def agent(tmp_path: Path, env_save_restore):
    """An agent that runs as ``old``; its state dir."""
    import scitex_agent_container._runners._session_state as _session_state

    env_save_restore.set(_RUNTIME_KEY, str(tmp_path))
    env_save_restore.reload_after_restore(_session_state)
    state = tmp_path / "ag"
    state.mkdir()
    _beat(state, "old")
    return state


@pytest.fixture
def swap():
    saved = {}

    def _swap(name: str, value) -> None:
        saved.setdefault(name, getattr(restart_local, name))
        setattr(restart_local, name, value)

    yield _swap
    for name, value in saved.items():
        setattr(restart_local, name, value)


def _beat(state: Path, run: str) -> None:
    beat = {"ts": time.time(), "pid": 19, "incarnation_id": run}
    part = state / f"beat-{run}.part"
    part.write_text(json.dumps(beat))
    part.replace(state / "heartbeat.json")


def _restart(agent: Path, swap, next_run: str) -> dict:
    """Restart: the old runner beats on its way out, ``next_run`` beats later."""
    runs = iter(["old", "new"])

    def cycle(name: str, **_kw) -> bool:
        _beat(agent, "old")
        threading.Timer(0.3, _beat, (agent, next_run)).start()
        return True

    swap("try_dispatch_remote", lambda *a, **k: False)
    swap("spec_host_fallback_peer", lambda *a, **k: None)
    swap("agent_restart", cycle)
    swap("read_run_identity", lambda name: next(runs))
    swap("read_session_identity", lambda name: SessionObservation())
    out, _ok = restart_local._restart_locally("ag", as_json=True)
    return out


def test_a_beat_from_the_shutdown_does_not_refute_the_restart(agent, swap) -> None:
    # Arrange
    next_run = "new"
    # Act
    out = _restart(agent, swap, next_run)
    # Assert
    assert out["verified"] is True


def test_an_old_runner_that_beats_on_still_refutes_the_restart(agent, swap) -> None:
    # Arrange -- the process was never touched.
    next_run = "old"
    # Act
    out = _restart(agent, swap, next_run)
    # Assert
    assert out["verified"] is False
