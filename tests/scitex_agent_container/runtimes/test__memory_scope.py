"""The memory limit of an agent: which words come before the launch."""

import subprocess
from types import SimpleNamespace

import pytest

from scitex_agent_container._runners._tmux.tmux import TmuxManager
from scitex_agent_container.config._parsers._apptainer import parse_apptainer
from scitex_agent_container.runtimes._memory_scope import (
    LaunchGuardError,
    MemoryLimitError,
    launch_guard_prefix,
    memory_scope_prefix,
)


def _guarded(path):
    spec = parse_apptainer({"apptainer": {"launch_guard": str(path)}})
    return SimpleNamespace(name="tester", apptainer=spec)


def _program(tmp_path, text):
    guard = tmp_path / "guard"
    guard.write_text(text)
    guard.chmod(0o755)
    return guard


def test_without_a_guard_the_launch_is_unchanged():
    # Arrange
    config = _guarded("")
    # Act
    prefix = launch_guard_prefix(config)
    # Assert
    assert prefix == []


@pytest.mark.parametrize("path", ["guard", "/does/not/exist", "/etc/hostname"])
def test_a_guard_that_cannot_run_refuses_the_start(path):
    # Arrange
    config = _guarded(path)
    # Act
    refusal = pytest.raises(LaunchGuardError, match="does not start without it")
    # Assert
    with refusal:
        launch_guard_prefix(config)


@pytest.mark.parametrize(
    ("guard", "said"),
    [('#!/bin/sh\nshift\nexec "$@"\n', "agent\n"), ("#!/bin/sh\nexit 78\n", "")],
)
def test_the_agent_runs_only_when_its_guard_agrees(tmp_path, guard, said):
    # Arrange
    prefix = launch_guard_prefix(_guarded(_program(tmp_path, guard)))
    # Act
    done = subprocess.run(
        [*prefix, "echo", "agent"], capture_output=True, text=True, check=False
    )
    # Assert
    assert done.stdout == said


def _config(size):
    spec = parse_apptainer({"apptainer": {"memory_max": size}})
    return SimpleNamespace(name="tester", apptainer=spec)


def test_without_a_limit_the_launch_is_unchanged():
    # Arrange
    config = _config("")
    # Act
    prefix = memory_scope_prefix(config, systemd_answers=lambda: False)
    # Assert
    assert prefix == []


@pytest.mark.parametrize(
    "word",
    [
        "--property=OOMPolicy=continue",
        "--property=MemoryMax=2147483648",
        "--property=MemorySwapMax=0",
    ],
)
def test_a_limit_ends_only_the_process_at_fault(word):
    # Arrange
    config = _config("2G")
    # Act
    prefix = memory_scope_prefix(config, systemd_answers=lambda: True)
    # Assert
    assert word in prefix


def test_a_limit_that_is_not_a_size_is_refused():
    # Arrange
    config = _config("a lot")
    # Act
    refusal = pytest.raises(MemoryLimitError, match="is not a size")
    # Assert
    with refusal:
        memory_scope_prefix(config, systemd_answers=lambda: True)


def test_a_host_that_cannot_limit_refuses_the_start():
    # Arrange
    config = _config("2G")
    # Act
    refusal = pytest.raises(MemoryLimitError, match="needs systemd")
    # Assert
    with refusal:
        memory_scope_prefix(config, systemd_answers=lambda: False)


@pytest.mark.parametrize(
    ("prefix", "line"),
    [("", "exec apptainer exec x"), ("limit --", "exec limit -- apptainer exec x")],
)
def test_the_prefix_runs_the_command(tmp_path, prefix, line):
    # Arrange
    seen = []

    def runner(argv, **_):
        seen.append(argv[-1])
        return subprocess.CompletedProcess(argv, 1, "", "")

    # Act
    TmuxManager.start(
        "tester", "apptainer exec x", str(tmp_path), runner=runner, launch_prefix=prefix
    )
    # Assert
    assert line in seen[0].splitlines()
