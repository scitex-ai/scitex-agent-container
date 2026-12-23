"""The memory limit of an agent: which words come before the launch."""

import subprocess
from types import SimpleNamespace

import pytest

from scitex_agent_container._runners._tmux.tmux import TmuxManager
from scitex_agent_container.config._parsers._apptainer import parse_apptainer
from scitex_agent_container.runtimes._memory_scope import (
    MemoryLimitError,
    memory_scope_prefix,
)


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
