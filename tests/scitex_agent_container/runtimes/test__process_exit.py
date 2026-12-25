"""Stopping a headless agent waits for its process.

Regression, 2026-12-22: ``stop`` deleted the pid file right after SIGTERM, so a
restart believed the agent was down and started the next container beside it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from scitex_agent_container.runtimes._pid_record import record_pid
from scitex_agent_container.config import AgentConfig
from scitex_agent_container.runtimes._apptainer_runtime import (
    APPTAINER_PID_FILE,
    ApptainerContainerRuntime,
)
from scitex_agent_container.runtimes._process_exit import exited_within

_SLOW_EXIT = """
import signal, sys, time
signal.signal(signal.SIGTERM, lambda *_: (time.sleep(0.7), sys.exit(0)))
print("up", flush=True)
time.sleep(60)
"""


@pytest.fixture
def slow_process():
    """A process that needs 0.7 s to shut down after SIGTERM."""
    proc = subprocess.Popen(
        [sys.executable, "-c", _SLOW_EXIT], stdout=subprocess.PIPE
    )
    proc.stdout.readline()
    yield proc
    proc.kill()
    proc.wait()
    proc.stdout.close()


@pytest.fixture
def agent(tmp_path, slow_process):
    class Runtime(ApptainerContainerRuntime):
        """The real runtime, with its state under ``tmp_path``."""

        @staticmethod
        def _state_dir(config: AgentConfig) -> Path:
            return tmp_path

    runtime = Runtime()
    config = AgentConfig(name="ag", runtime="headless")
    record_pid(tmp_path / APPTAINER_PID_FILE, slow_process.pid)
    return runtime, config


def test_stop_returns_after_the_process_has_exited(agent, slow_process) -> None:
    # Arrange
    runtime, config = agent
    # Act
    runtime.stop(config)
    # Assert
    with pytest.raises(ProcessLookupError):
        os.kill(slow_process.pid, 0)


def test_stop_removes_the_pid_file(agent) -> None:
    # Arrange
    runtime, config = agent
    # Act
    runtime.stop(config)
    # Assert
    assert not (runtime._state_dir(config) / APPTAINER_PID_FILE).exists()


def test_a_process_that_keeps_running_is_reported(slow_process) -> None:
    # Arrange
    pid = slow_process.pid
    # Act
    exited = exited_within(pid, 0.3)
    # Assert
    assert exited is False
