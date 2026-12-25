"""The configuration classes can be built with values by position."""

from __future__ import annotations

from dataclasses import fields

import pytest

from scitex_agent_container.config._apptainer_spec import ApptainerSpec
from scitex_agent_container.config._claude_spec import ClaudeSpec
from scitex_agent_container.config._types import AgentConfig


def test_a_positional_reasoning_effort_stays_one():
    # Arrange -- the order of 0.47.2.
    values = ("a", "", "tui", "codex", False, {}, "", "high")
    # Act
    config = AgentConfig(*values)
    # Assert
    assert config.reasoning_effort == "high"


@pytest.mark.parametrize(
    ("cls", "last_of_0472", "added"),
    [
        (AgentConfig, "to_home_layers", {"host_programs", "engine_when_used_up"}),
        (ClaudeSpec, "provider", {"token_file"}),
        (ApptainerSpec, "nested_build", {"memory_max"}),
    ],
)
def test_fields_newer_than_0472_come_last(cls, last_of_0472, added):
    # Arrange
    names = [field.name for field in fields(cls)]
    # Act
    after = set(names[names.index(last_of_0472) + 1 :])
    # Assert
    assert added <= after
