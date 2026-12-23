"""``spec.sandbox.tools``: which built-in tools a sealed Claude Code agent gets."""

from __future__ import annotations

import pytest

from scitex_agent_container._sandbox._env_policy import validate_sandbox_config
from scitex_agent_container._sandbox._spec import parse_sandbox
from scitex_agent_container._sandbox._tools import parse_tools, sealed_tool_flags
from scitex_agent_container.config import AgentConfig, ClaudeSpec
from scitex_agent_container.runtimes._apptainer_inner_argv_tui import _tui_runner_argv


def _config(tools=None, *, harness="anthropic", flags=(), sealed=True):
    block = {
        "egress": {"allow": ["api.anthropic.com:443"]},
        "env": {"allow": [], "model_key": "MODEL_KEY"},
        "run": {"root": "/scratch/x", "size": "1G", "after": "archive"},
    }
    if tools is not None:
        block["tools"] = tools
    return AgentConfig(
        name="reader",
        runtime="tui",
        harness=harness,
        sandbox=parse_sandbox({"sandbox": block}) if sealed else None,
        claude=ClaudeSpec(flags=list(flags)),
    )


def test_a_sealed_claude_agent_without_a_tool_list_is_refused():
    # Arrange
    config = _config()
    # Act
    check = pytest.raises(ValueError, match="needs spec.sandbox.tools")
    # Assert
    with check:
        validate_sandbox_config(config)


def test_a_sealed_claude_agent_with_a_tool_list_is_accepted():
    # Arrange
    config = _config(["Bash", "Read"])
    # Act
    result = validate_sandbox_config(config)
    # Assert
    assert result is None


def test_a_harness_that_would_ignore_the_list_is_refused():
    # Arrange
    config = _config(["Bash"], harness="codex")
    # Act
    check = pytest.raises(ValueError, match="only for Claude Code")
    # Assert
    with check:
        validate_sandbox_config(config)


def test_another_harness_needs_no_list():
    # Arrange
    config = _config(harness="codex")
    # Act
    result = validate_sandbox_config(config)
    # Assert
    assert result is None


@pytest.mark.parametrize("flag", ["--tools=default", "--tools", "--allowedTools=Bash"])
def test_a_flag_cannot_widen_the_list(flag):
    # Arrange
    config = _config(["Bash"], flags=[flag])
    # Act
    check = pytest.raises(ValueError, match="spec.sandbox.tools controls")
    # Assert
    with check:
        validate_sandbox_config(config)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ([], "non-empty list"),
        ("Bash", "non-empty list"),
        (["default"], "not a built-in tool name"),
        (["Bash,Read"], "not a built-in tool name"),
        (["mcp__claude-artifacts"], "not a built-in tool name"),
        (["ToolSearch"], "not in the list"),
    ],
)
def test_a_wrong_list_is_refused_with_the_reason(raw, message):
    # Arrange
    check = pytest.raises(ValueError, match=message)
    # Act
    # Assert
    with check:
        parse_tools(raw)


def test_a_sealed_claude_start_registers_only_the_listed_tools():
    # Arrange
    config = _config(["Bash", "Read", "Bash"])
    # Act
    argv = _tui_runner_argv(config)
    # Assert
    assert argv[-3:] == [
        "--tools=Bash,Read",
        "--strict-mcp-config",
        "--disallowedTools=mcp__claude-artifacts",
    ]


def test_an_agent_without_a_seal_keeps_all_its_tools():
    # Arrange
    config = _config(sealed=False)
    # Act
    flags = sealed_tool_flags(config)
    # Assert
    assert flags == []
