"""``spec.container.network`` accepts only what sac really applies."""

from __future__ import annotations

import pytest

from scitex_agent_container.config._validation import validate_raw


def _network_errors(value: str) -> list[str]:
    raw = {
        "apiVersion": "scitex-agent-container/v3",
        "kind": "Agent",
        "spec": {"container": {"network": value}},
    }
    errors = validate_raw(raw, "spec.yaml")
    return [e for e in errors if "container.network must be" in e]


@pytest.mark.parametrize("value", ["none", "bridge", "typo"])
def test_network_value_that_is_not_applied_is_refused(value: str) -> None:
    # Arrange
    declared = value
    # Act
    errors = _network_errors(declared)
    # Assert
    assert len(errors) == 1


def test_host_network_is_accepted() -> None:
    # Arrange
    declared = "host"
    # Act
    errors = _network_errors(declared)
    # Assert
    assert errors == []
