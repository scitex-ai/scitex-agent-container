"""``launch_guard`` and ``memory_max`` are applied or refused, never ignored."""

from __future__ import annotations

import pytest
import yaml

from scitex_agent_container.config import load_config
from scitex_agent_container.config._explicit_validation import explicit_spec_defaults
from scitex_agent_container.config._parsers import parse_apptainer
from scitex_agent_container.config._validation import validate_raw

NOT_TEXT = [False, True, 0, 1, 1.5, [], ["/opt/guard"], {}]


@pytest.fixture
def definition(tmp_path):
    """Write a complete definition with the given values and return its path."""

    def write(runtime, **block):
        spec = explicit_spec_defaults("Agent")
        spec.update(runtime=runtime, host="${HOSTNAME}")
        spec["apptainer"].update(block)
        path = tmp_path / "tester" / "spec.yaml"
        path.parent.mkdir()
        document = {
            "apiVersion": "scitex-agent-container/v3",
            "kind": "Agent",
            "metadata": {},
            "spec": spec,
        }
        path.write_text(yaml.safe_dump(document))
        return path

    return write


@pytest.mark.parametrize("value", [*NOT_TEXT, None])
def test_a_guard_that_is_not_text_is_refused(value):
    # Arrange
    spec = {"apptainer": {"launch_guard": value}}
    # Act
    refusal = pytest.raises(ValueError, match="spec.apptainer.launch_guard must be")
    # Assert
    with refusal:
        parse_apptainer(spec)


@pytest.mark.parametrize("value", ["guard", "./guard", "~/guard", "$HOME/guard", " "])
def test_a_guard_without_an_absolute_path_is_refused(value):
    # Arrange
    spec = {"apptainer": {"launch_guard": value}}
    # Act
    refusal = pytest.raises(ValueError, match="launch_guard .* must be an absolute")
    # Assert
    with refusal:
        parse_apptainer(spec)


@pytest.mark.parametrize("value", NOT_TEXT)
def test_a_limit_that_is_not_text_is_refused(value):
    # Arrange
    spec = {"apptainer": {"memory_max": value}}
    # Act
    refusal = pytest.raises(ValueError, match="spec.apptainer.memory_max must be")
    # Assert
    with refusal:
        parse_apptainer(spec)


@pytest.mark.parametrize(
    "block",
    [{}, {"launch_guard": ""}, {"memory_max": ""}, {"memory_max": None}],
)
def test_nothing_stated_means_no_guard_and_no_limit(block):
    # Arrange
    spec = {"apptainer": block}
    # Act
    parsed = parse_apptainer(spec)
    # Assert
    assert (parsed.launch_guard, parsed.memory_max) == ("", "")


@pytest.mark.parametrize("name", ["launch_guard", "memory_max"])
def test_a_definition_with_false_does_not_load(definition, name):
    # Arrange
    path = definition("tui", **{name: False})
    # Act
    refusal = pytest.raises(ValueError, match=f"failed for .*\n.*{name} must be")
    # Assert
    with refusal:
        load_config(path)


@pytest.mark.parametrize("block", [{"launch_guard": "/opt/g"}, {"memory_max": "2G"}])
def test_a_headless_definition_with_a_limit_does_not_load(definition, block):
    # Arrange
    path = definition("headless", **block)
    # Act
    refusal = pytest.raises(ValueError, match="would start without it")
    # Assert
    with refusal:
        load_config(path)


def test_an_interactive_definition_with_both_loads(definition):
    # Arrange
    path = definition("tui", launch_guard="/opt/guard", memory_max="2G")
    # Act
    block = load_config(path).apptainer
    # Assert
    assert (block.launch_guard, block.memory_max) == ("/opt/guard", "2G")


@pytest.mark.parametrize(
    ("runtime", "harness", "kind", "refused"),
    [
        ("tui", "anthropic", "Agent", 0),
        ("", "anthropic", "Agent", 0),
        ("tui", "codex", "Agent", 0),
        ("tui", "hermes", "Agent", 0),
        ("tui", "opencode", "Agent", 0),
        ("tui", "anthropic", "AgentProxy", 0),
        ("claude-agent-sdk", "anthropic", "Agent", 1),
        ("apptainer", "anthropic", "Agent", 1),
        ("headless", "codex", "Agent", 1),
        ("tui", "openai", "Agent", 1),
        ("headless", "anthropic", "AgentProxy", 1),
    ],
)
def test_only_a_runtime_that_applies_the_guard_may_declare_it(
    runtime, harness, kind, refused
):
    # Arrange
    block = {"launch_guard": "/opt/guard"}
    spec = {"runtime": runtime, "harness": harness, "apptainer": block}
    # Act
    errors = validate_raw({"kind": kind, "spec": spec}, "spec.yaml")
    # Assert
    assert len([e for e in errors if "would start without it" in e]) == refused
