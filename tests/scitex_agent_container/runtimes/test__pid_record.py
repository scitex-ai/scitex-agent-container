"""A pid file counts only for the process it was written for."""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from scitex_agent_container.config import AgentConfig
from scitex_agent_container.runtimes import _tui_turn_bridge_lifecycle as bridge
from scitex_agent_container.runtimes import a2a_sidecar
from scitex_agent_container.runtimes._apptainer_runtime import (
    APPTAINER_LOG_FILE,
    APPTAINER_PID_FILE,
    ApptainerContainerRuntime,
)
from scitex_agent_container.runtimes._pid_record import (
    is_recorded_process,
    record_pid,
)
from scitex_agent_container.runtimes._process_exit import exited_within

# Read while the real folders are set, not inside a test: it keeps what it sees first.
importlib.import_module("scitex_agent_container._runners._session_state")

CONFIG = AgentConfig(name="ag", runtime="headless")


@pytest.fixture
def spawn():
    """Start real processes; words after the code show in the command line."""
    started = []

    def _spawn(*words: str) -> subprocess.Popen:
        code = "import time; print('up', flush=True); time.sleep(60)"
        proc = subprocess.Popen(
            [sys.executable, "-c", code, *words], stdout=subprocess.PIPE
        )
        proc.stdout.readline()
        started.append(proc)
        return proc

    yield _spawn
    for proc in started:
        proc.kill()
        proc.wait()
        proc.stdout.close()


@pytest.fixture
def runtime(tmp_path):
    class Runtime(ApptainerContainerRuntime):
        @staticmethod
        def _state_dir(config: AgentConfig) -> Path:
            return tmp_path

    return Runtime()


@pytest.fixture
def state_root(tmp_path, env_save_restore):
    env_save_restore.set("HOME", str(tmp_path))
    env_save_restore.set("SCITEX_AGENT_CONTAINER_RUNTIME_DIR", str(tmp_path / "rt"))
    return tmp_path


def _write_old_file(pid_file: Path, pid: int, *, age_s: float = 0.0) -> Path:
    """A pid file as an older sac wrote it: the number and nothing else."""
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    pid_file.write_text(str(pid))
    written = pid_file.stat().st_mtime - age_s
    os.utime(pid_file, (written, written))
    return pid_file


def test_a_recorded_process_counts(spawn, tmp_path):
    # Arrange
    proc = spawn()
    record_pid(tmp_path / "x.pid", proc.pid)
    # Act
    ours = is_recorded_process(tmp_path / "x.pid", proc.pid, lambda argv: False)
    # Assert
    assert ours is True


def test_a_later_process_with_the_same_number_does_not_count(spawn, tmp_path):
    # Arrange -- the note names another start of the same number.
    proc = spawn()
    record_pid(tmp_path / "x.pid", proc.pid)
    (tmp_path / "x.pid.start").write_text(f"{proc.pid} 1 another-boot")
    # Act
    ours = is_recorded_process(tmp_path / "x.pid", proc.pid, lambda argv: True)
    # Assert
    assert ours is False


def test_an_old_file_counts_for_our_command(spawn, tmp_path):
    # Arrange
    proc = spawn("ours")
    pid_file = _write_old_file(tmp_path / "x.pid", proc.pid)
    # Act
    ours = is_recorded_process(pid_file, proc.pid, lambda argv: "ours" in argv)
    # Assert
    assert ours is True


def test_an_old_file_does_not_count_for_a_process_started_later(spawn, tmp_path):
    # Arrange
    proc = spawn("ours")
    pid_file = _write_old_file(tmp_path / "x.pid", proc.pid, age_s=3600)
    # Act
    ours = is_recorded_process(pid_file, proc.pid, lambda argv: "ours" in argv)
    # Assert
    assert ours is False


def test_a_headless_agent_is_not_running_when_its_number_is_someone_elses(
    spawn, runtime, tmp_path
):
    # Arrange
    _write_old_file(tmp_path / APPTAINER_PID_FILE, spawn().pid)
    # Act
    running = runtime.is_running(CONFIG)
    # Assert
    assert running is False


def test_a_headless_agent_started_by_an_older_sac_is_running(
    spawn, runtime, tmp_path
):
    # Arrange
    proc = spawn("Apptainer runtime parent")
    _write_old_file(tmp_path / APPTAINER_PID_FILE, proc.pid)
    # Act
    running = runtime.is_running(CONFIG)
    # Assert
    assert running is True


def test_an_older_headless_agent_is_running_also_when_the_clock_was_set(
    runtime, tmp_path
):
    # Arrange -- by the clock of today the process started after its pid file.
    code = "import time; print('up', flush=True); time.sleep(60)"
    with open(tmp_path / APPTAINER_LOG_FILE, "w") as log:
        proc = subprocess.Popen(
            [sys.executable, "-c", code, "apptainer"],
            stdout=log,
        )
    # Until its program runs, Linux shows an empty command line for it.
    while not (tmp_path / APPTAINER_LOG_FILE).read_text():
        time.sleep(0.01)
    _write_old_file(tmp_path / APPTAINER_PID_FILE, proc.pid, age_s=3600)
    # Act
    running = runtime.is_running(CONFIG)
    proc.kill()
    proc.wait()
    # Assert
    assert running is True


def test_stopping_a_headless_agent_leaves_another_process_alone(
    spawn, runtime, tmp_path
):
    # Arrange
    other = spawn()
    _write_old_file(tmp_path / APPTAINER_PID_FILE, other.pid)
    # Act
    runtime.stop(CONFIG)
    # Assert
    with pytest.raises(subprocess.TimeoutExpired):
        other.wait(timeout=0.5)


def test_stopping_the_turn_bridge_leaves_another_process_alone(spawn, state_root):
    # Arrange
    config = SimpleNamespace(name="ag", config_path="/x/spec.yaml", a2a=None)
    other = spawn()
    _write_old_file(bridge._pid_path(config), other.pid)
    # Act
    bridge.stop_turn_bridge(config)
    # Assert
    with pytest.raises(subprocess.TimeoutExpired):
        other.wait(timeout=0.5)


def test_a_turn_bridge_started_by_an_older_sac_is_stopped(spawn, state_root):
    # Arrange
    config = SimpleNamespace(name="ag", config_path="/x/spec.yaml", a2a=None)
    old = spawn(bridge.MODULE_PATH, "--config-path", "/x/spec.yaml")
    _write_old_file(bridge._pid_path(config), old.pid)
    # Act
    stopped = bridge.stop_turn_bridge(config)
    # Assert
    assert stopped is True


def test_stopping_the_sidecar_leaves_another_process_alone(spawn, state_root):
    # Arrange
    config = AgentConfig(name="ag", config_path="/x/spec.yaml")
    other = spawn()
    _write_old_file(a2a_sidecar._pid_path(config), other.pid)
    # Act
    stopped = a2a_sidecar.stop_sidecar(config)
    # Assert
    assert (stopped, other.poll()) == (False, None)


_LISTEN = """
import socket, time
s = socket.create_server(("127.0.0.1", 0))
print(s.getsockname()[1], flush=True)
time.sleep(60)
"""


def test_a_bridge_that_the_pid_file_no_longer_names_is_stopped(spawn, state_root):
    # Arrange -- the file names another process; the old bridge holds the port.
    holder = subprocess.Popen([sys.executable, "-c", _LISTEN], stdout=subprocess.PIPE)
    port = int(holder.stdout.readline())
    a2a = SimpleNamespace(host="127.0.0.1", port=port)
    config = SimpleNamespace(name="ag", config_path="/x/spec.yaml", a2a=a2a)
    _write_old_file(bridge._pid_path(config), spawn().pid)
    # Act
    bridge.stop_turn_bridge(config)
    ended = holder.poll() is not None or exited_within(holder.pid, 2)
    holder.kill()
    holder.wait()
    holder.stdout.close()
    # Assert
    assert ended


@pytest.fixture
def seen_from_a_container(spawn, tmp_path, env_save_restore):
    """An agent that the host started, looked at by sac inside a container."""
    env_save_restore.set("APPTAINER_CONTAINER", "/images/sac.sif")
    record_pid(tmp_path / APPTAINER_PID_FILE, spawn().pid)
    note = tmp_path / f"{APPTAINER_PID_FILE}.start"
    boot = note.read_text().split()[2]
    note.write_text(f"999999999 1 {boot} pid:[1]")
    (tmp_path / APPTAINER_PID_FILE).write_text("999999999")


def test_a_container_does_not_say_that_it_stopped_an_agent_of_the_host(
    seen_from_a_container, runtime
):
    # Arrange
    # (the fixture)
    # Act
    stopped = runtime.stop(CONFIG)
    # Assert
    assert stopped is False


def test_a_container_keeps_the_pid_file_of_an_agent_of_the_host(
    seen_from_a_container, runtime, tmp_path
):
    # Arrange
    pid_file = tmp_path / APPTAINER_PID_FILE
    # Act
    runtime.stop(CONFIG)
    # Assert
    assert pid_file.exists()


def test_an_agent_of_the_host_counts_as_running_in_a_container(
    seen_from_a_container, runtime
):
    # Arrange
    # (the fixture)
    # Act
    running = runtime.is_running(CONFIG)
    # Assert
    assert running is True


def test_a_note_of_an_earlier_boot_is_stale_in_a_container_too(
    seen_from_a_container, runtime, tmp_path
):
    # Arrange
    note = tmp_path / f"{APPTAINER_PID_FILE}.start"
    note.write_text("999999999 1 another-boot pid:[1]")
    # Act
    running = runtime.is_running(CONFIG)
    # Assert
    assert running is False
