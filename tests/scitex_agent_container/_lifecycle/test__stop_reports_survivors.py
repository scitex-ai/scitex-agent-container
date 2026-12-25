"""A stop is reported only when the agent no longer runs."""

from __future__ import annotations

from pathlib import Path

import pytest

from scitex_agent_container._lifecycle._stop import agent_stop
from scitex_agent_container._lifecycle._stop_escalate import StopEscalationError
from scitex_agent_container._state.registry import Registry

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
