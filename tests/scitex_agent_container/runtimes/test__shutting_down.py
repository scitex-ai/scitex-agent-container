"""A start after a stop waits for the old container to finish unmounting.

Regression, 2026-12-22: the agent had ended, its Apptainer process was still
waiting for the disk, and ``start`` said "already running, nothing launched".
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scitex_agent_container.runtimes._pid_record import record_pid
from scitex_agent_container._lifecycle._runtime_select import _get_runtime
from scitex_agent_container._lifecycle._stop_escalate import (
    ensure_previous_runtime_down,
)
from scitex_agent_container.config import AgentConfig
from scitex_agent_container.runtimes._apptainer_runtime import (
    APPTAINER_PID_FILE,
    ApptainerContainerRuntime,
)
from scitex_agent_container.runtimes._shutting_down import (
    PreviousContainerShuttingDown,
)

CONFIG = AgentConfig(name="ag", runtime="headless")


@pytest.fixture
def spawn():
    """Start real processes that live for the given number of seconds."""
    started = []

    def _spawn(seconds: float) -> subprocess.Popen:
        proc = subprocess.Popen(
            [sys.executable, "-c", f"import time; time.sleep({seconds})"]
        )
        started.append(proc)
        return proc

    yield _spawn
    for proc in started:
        proc.kill()
        proc.wait()


@pytest.fixture
def runtime(tmp_path):
    class Runtime(ApptainerContainerRuntime):
        """The real runtime, with its state under ``tmp_path``."""

        @staticmethod
        def _state_dir(config: AgentConfig) -> Path:
            return tmp_path

    return Runtime()


def _record_launch(state_dir: Path, pid: int) -> None:
    record_pid(state_dir / APPTAINER_PID_FILE, pid)


def _record_exit(state_dir: Path, ts: float) -> None:
    (state_dir / "exit.json").write_text(json.dumps({"ts": ts, "code": 0}))


def test_an_ended_agent_is_not_running_after_the_wait(runtime, spawn, tmp_path):
    # Arrange
    _record_launch(tmp_path, spawn(1.0).pid)
    _record_exit(tmp_path, time.time() + 1)
    # Act
    runtime.wait_for_teardown(CONFIG, timeout_s=30)
    # Assert
    assert runtime.is_running(CONFIG) is False


def test_a_container_that_never_goes_away_is_an_error(runtime, spawn, tmp_path):
    # Arrange
    _record_launch(tmp_path, spawn(60).pid)
    _record_exit(tmp_path, time.time() + 1)
    # Act
    wait = lambda: runtime.wait_for_teardown(CONFIG, timeout_s=0.3)  # noqa: E731
    # Assert
    with pytest.raises(PreviousContainerShuttingDown, match="Nothing was started"):
        wait()


def test_a_live_agent_with_an_older_exit_record_stays_running(
    runtime, spawn, tmp_path
):
    # Arrange
    _record_exit(tmp_path, time.time() - 60)
    _record_launch(tmp_path, spawn(60).pid)
    # Act
    runtime.wait_for_teardown(CONFIG, timeout_s=0.3)
    # Assert
    assert runtime.is_running(CONFIG) is True


def test_a_live_agent_without_an_exit_record_stays_running(runtime, spawn, tmp_path):
    # Arrange
    _record_launch(tmp_path, spawn(60).pid)
    # Act
    runtime.wait_for_teardown(CONFIG, timeout_s=0.3)
    # Assert
    assert runtime.is_running(CONFIG) is True


def test_a_restart_does_not_kill_a_container_that_is_unmounting(
    runtime, spawn, tmp_path
):
    # Arrange
    _record_launch(tmp_path, spawn(1.5).pid)
    _record_exit(tmp_path, time.time() + 1)
    spec = Path(__file__).parents[3] / "examples/agents/minimal-agent/spec.yaml"
    killed = []
    # Act
    ensure_previous_runtime_down(
        "ag",
        str(spec),
        runtime_factory=lambda config: runtime,
        sleep_fn=time.sleep,
        timeout_s=0.2,
        kill_fn=lambda pid, sig: killed.append(pid),
    )
    # Assert
    assert killed == []


def test_a_restart_does_not_kill_an_agent_that_ends_during_the_grace(
    runtime, spawn, tmp_path
):
    # Arrange -- the exit record appears while the restart already polls.
    _record_launch(tmp_path, spawn(1.5).pid)
    spec = Path(__file__).parents[3] / "examples/agents/minimal-agent/spec.yaml"
    killed = []

    def sleep_while_the_agent_ends(seconds: float) -> None:
        _record_exit(tmp_path, time.time() + 1)
        time.sleep(seconds)

    # Act
    ensure_previous_runtime_down(
        "ag",
        str(spec),
        runtime_factory=lambda config: runtime,
        sleep_fn=sleep_while_the_agent_ends,
        timeout_s=0.2,
        kill_fn=lambda pid, sig: killed.append(pid),
    )
    # Assert
    assert killed == []


@pytest.mark.parametrize("harness", ["anthropic", "codex"])
def test_the_runtime_a_start_selects_waits_as_well(harness, spawn):
    """``start`` talks to a wrapper, which has to pass the wait on."""
    # Arrange
    config = AgentConfig(name=f"ends-{harness}", runtime="headless", harness=harness)
    selected = _get_runtime(config)
    state_dir = ApptainerContainerRuntime._state_dir(config)
    state_dir.mkdir(parents=True, exist_ok=True)
    _record_launch(state_dir, spawn(1.0).pid)
    _record_exit(state_dir, time.time() + 1)
    was_running = selected.is_running(config)
    # Act
    selected.wait_for_teardown(config)
    # Assert
    assert (was_running, selected.is_running(config)) == (True, False)
