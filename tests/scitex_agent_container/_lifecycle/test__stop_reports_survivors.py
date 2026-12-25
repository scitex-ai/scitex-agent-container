"""A stop is reported only when the agent no longer runs."""

from __future__ import annotations

from pathlib import Path

import pytest

from scitex_agent_container._lifecycle._stop import agent_stop
from scitex_agent_container._lifecycle._stop_escalate import (
    StopEscalationError,
    raise_if_still_running,
)
from scitex_agent_container._state.registry import Registry
from scitex_agent_container.config import AgentConfig
from scitex_agent_container.runtimes._shutting_down import (
    PreviousContainerShuttingDown,
)

SPEC = Path(__file__).parents[3] / "examples/agents/minimal-agent/spec.yaml"


class Survivor:
    """A runtime whose agent does not stop."""

    def __init__(self, stop=lambda: False):
        self._stop = stop

    def is_running(self, config) -> bool:
        return True

    def stop(self, config) -> bool:
        return self._stop()


class NoHandover:
    @staticmethod
    def push_pre_stop_snapshot(config) -> None:
        return None


@pytest.fixture
def registry(tmp_path):
    return Registry(tmp_path / "registry")


@pytest.fixture
def headless_spec(tmp_path):
    """The example agent, run without a terminal."""
    spec = tmp_path / "ag" / "spec.yaml"
    spec.parent.mkdir()
    spec.write_text(SPEC.read_text())
    return spec


def _raise():
    raise OSError("the runtime failed")


@pytest.mark.parametrize("stop", [lambda: False, _raise])
def test_a_stop_that_leaves_the_agent_running_is_an_error(
    registry, headless_spec, stop
):
    # Arrange
    registry.add("ag", str(headless_spec), "ag")
    # Act
    call = lambda: agent_stop(  # noqa: E731
        "ag",
        registry,
        force=True,
        runtime_factory=lambda config: Survivor(stop),
        handover_mod=NoHandover,
    )
    # Assert
    with pytest.raises(StopEscalationError, match="still running"):
        call()


def test_an_agent_that_still_runs_stays_registered(registry, headless_spec):
    # Arrange
    registry.add("ag", str(headless_spec), "ag")
    # Act
    try:
        agent_stop(
            "ag",
            registry,
            runtime_factory=lambda config: Survivor(),
            handover_mod=NoHandover,
        )
    except StopEscalationError:
        pass
    # Assert
    assert registry.exists("ag")


def test_a_running_agent_with_an_unreadable_spec_is_not_called_stopped(
    registry, tmp_path
):
    # Arrange
    spec = tmp_path / "spec.yaml"
    spec.write_text("spec: [")
    registry.add("ag", str(spec), "ag")
    # Act
    call = lambda: agent_stop(  # noqa: E731
        "ag", registry, force=True, runtime_factory=lambda config: Survivor()
    )
    # Assert
    with pytest.raises(StopEscalationError, match="still running"):
        call()


class Unmounting(Survivor):
    """An agent that has ended; its container needs longer than the stop waits."""

    gone = False

    def wait_for_teardown(self, config) -> None:
        self.gone = True

    def is_running(self, config) -> bool:
        return not self.gone


def test_a_container_that_only_unmounts_is_waited_for():
    # Arrange
    runtime = Unmounting()
    # Act
    raise_if_still_running("ag", AgentConfig(name="ag"), runtime)
    # Assert
    assert runtime.gone


def test_a_container_that_unmounts_too_long_is_a_failed_stop():
    # Arrange
    runtime = Survivor()

    def _too_long(config):
        raise PreviousContainerShuttingDown("still unmounting")

    runtime.wait_for_teardown = _too_long
    # Act
    call = lambda: raise_if_still_running(  # noqa: E731
        "ag", AgentConfig(name="ag"), runtime
    )
    # Assert
    with pytest.raises(StopEscalationError, match="sac agents stop ag"):
        call()
