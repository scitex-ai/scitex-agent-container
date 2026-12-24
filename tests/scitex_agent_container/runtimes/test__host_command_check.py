"""A command for the host passes the hooks that a Bash command passes."""

from __future__ import annotations

import json
import os
import subprocess
from types import SimpleNamespace

import pytest

from scitex_agent_container.runtimes._host_command_check import command_text
from scitex_agent_container.runtimes.settings_json import setup_settings_json

HOST_TOOL = "mcp__scitex-agent-container__host_exec_local"
DENY_JSON = json.dumps(
    {
        "hookSpecificOutput": {
            "permissionDecision": "deny",
            "permissionDecisionReason": "not by json",
        }
    }
)


@pytest.fixture
def agent_home(tmp_path):
    """Write the settings as a start does; the user has one Bash hook."""

    def _home(user_hook: str, event: str = "PreToolUse", env: dict | None = None):
        home = tmp_path / "home"
        (home / ".claude").mkdir(parents=True)
        group = {
            "matcher": "Bash",
            "hooks": [{"type": "command", "command": user_hook}],
        }
        (home / ".claude" / "settings.json").write_text(
            json.dumps({"hooks": {event: [group]}, "env": env or {}})
        )
        config = SimpleNamespace(
            name="writer",
            claude=SimpleNamespace(flags=[]),
            mcp_servers={},
            sandbox=None,
            exclude_hooks=[],
            env={},
            apptainer=SimpleNamespace(env={}),
        )
        for _start in range(2):
            setup_settings_json(config, str(home), filename="settings.json")
        return home

    return _home


def _host_groups(home) -> list[dict]:
    settings = json.loads((home / ".claude" / "settings.json").read_text())
    return [
        g
        for g in settings["hooks"]["PreToolUse"]
        if "host_exec" in g.get("matcher", "")
    ]


def _ask(home, argv: list[str], **more) -> subprocess.CompletedProcess:
    """Run the registered hook the way Claude Code runs it."""
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": HOST_TOOL,
        "tool_input": {"argv": argv},
        "cwd": str(home),
        **more,
    }
    return subprocess.run(
        ["bash", "-c", _host_groups(home)[0]["hooks"][0]["command"]],
        input=json.dumps(event),
        text=True,
        capture_output=True,
        env={**os.environ, "HOME": str(home)},
    )


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        pytest.param(["bash", "-c", "git status"], "git status", id="shell"),
        pytest.param(["/bin/bash", "-lc", "a | b"], "a | b", id="login shell"),
        pytest.param(["bash", "x.sh", "a b"], "bash x.sh 'a b'", id="script"),
        pytest.param(["git", "status"], "git status", id="program"),
    ],
)
def test_the_hooks_see_the_command_as_typed(argv, expected):
    # Arrange
    given = list(argv)
    # Act
    text = command_text(given)
    # Assert
    assert text == expected


def test_a_second_start_registers_the_check_once(agent_home):
    # Arrange
    home = agent_home("true")
    # Act
    groups = _host_groups(home)
    # Assert
    assert len(groups) == 1


@pytest.mark.parametrize(
    ("user_hook", "code"),
    [
        pytest.param("grep -q forbidden && exit 2 || exit 0", 2, id="refuses"),
        pytest.param("grep -q harmless && exit 2 || exit 0", 0, id="another command"),
        pytest.param(f"echo '{DENY_JSON}'", 2, id="refuses by json"),
        pytest.param("exit 1", 0, id="only warns"),
        pytest.param("echo '{broken'", 2, id="cannot be read"),
    ],
)
def test_a_host_command_gets_the_answer_of_the_bash_hook(agent_home, user_hook, code):
    # Arrange
    home = agent_home(user_hook)
    # Act
    done = _ask(home, ["bash", "-c", "forbidden thing"])
    # Assert
    assert done.returncode == code


def test_the_reason_of_the_hook_is_passed_on(agent_home):
    # Arrange
    home = agent_home("echo use the other way >&2; exit 2")
    # Act
    done = _ask(home, ["ls"])
    # Assert
    assert "use the other way" in done.stderr


RESULT = json.dumps({"status": "ok", "result": {"stdout": "key abc", "stderr": ""}})
MASK = json.dumps(
    {"hookSpecificOutput": {"updatedToolOutput": {"stdout": "key ***", "stderr": ""}}}
)


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(RESULT, id="text"),
        pytest.param([{"type": "text", "text": RESULT}], id="blocks"),
    ],
)
def test_a_bash_hook_can_mask_the_output_of_the_host(agent_home, response):
    # Arrange
    home = agent_home(f"grep -q 'key abc' && echo '{MASK}'", "PostToolUse")
    # Act
    done = _ask(home, ["x"], hook_event_name="PostToolUse", tool_response=response)
    # Assert
    own = json.loads(done.stdout)["hookSpecificOutput"]
    assert json.loads(own["updatedToolOutput"])["result"]["stdout"] == "key ***"


def test_an_output_no_hook_changes_stays_as_it_is(agent_home):
    # Arrange
    home = agent_home("true", "PostToolUse")
    # Act
    done = _ask(home, ["x"], hook_event_name="PostToolUse", tool_response=RESULT)
    # Assert
    assert (done.returncode, done.stdout) == (0, "")


@pytest.mark.parametrize(
    "response",
    [
        pytest.param([{"type": "text", "text": "Moved to the background."}], id="text"),
        pytest.param('{"status": "error", "reason": "refused"}', id="no result"),
        pytest.param([], id="empty"),
    ],
)
def test_an_answer_without_a_result_is_no_error(agent_home, response):
    # Arrange
    home = agent_home("true", "PostToolUse")
    # Act
    done = _ask(home, ["x"], hook_event_name="PostToolUse", tool_response=response)
    # Assert
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


def test_a_bash_hook_can_mask_a_plain_text(agent_home):
    # Arrange
    home = agent_home(f"grep -q 'key abc' && echo '{MASK}'", "PostToolUse")
    text = [{"type": "text", "text": "failed with key abc"}]
    # Act
    done = _ask(home, ["x"], hook_event_name="PostToolUse", tool_response=text)
    # Assert
    own = json.loads(done.stdout)["hookSpecificOutput"]
    assert (
        own["updatedToolOutput"]
        == json.loads(MASK)["hookSpecificOutput"]["updatedToolOutput"]["stdout"]
    )


WAIT = "CLAUDE_CODE_MCP_AUTO_BACKGROUND_MS"


def test_claude_waits_for_a_host_command_so_that_hooks_see_its_output(agent_home):
    # Arrange
    home = agent_home("true")
    # Act
    settings = json.loads((home / ".claude" / "settings.json").read_text())
    # Assert
    assert settings["env"][WAIT] == "0"


def test_a_waiting_time_of_the_user_stays(agent_home):
    # Arrange
    home = agent_home("true", env={WAIT: "600000"})
    # Act
    settings = json.loads((home / ".claude" / "settings.json").read_text())
    # Assert
    assert settings["env"][WAIT] == "600000"
