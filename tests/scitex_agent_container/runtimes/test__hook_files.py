"""An agent does not start without a hook script that its settings name."""

from __future__ import annotations

import json

import pytest

from scitex_agent_container.runtimes._hook_files import (
    missing_hook_files,
    require_hook_files,
)
from scitex_agent_container.runtimes._to_home_errors import MissingHookFiles

RULE = ".claude/hooks/pre-tool-use/rule.sh"


@pytest.fixture
def home_with(tmp_path):
    """A home whose settings hold one hook command; the script may be there."""

    def _home(command: str, script: str = ""):
        hook = {"type": "command", "command": command}
        settings = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [hook]}]}}
        (tmp_path / ".claude").mkdir()
        (tmp_path / ".claude" / "settings.json").write_text(json.dumps(settings))
        if script:
            (tmp_path / script).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / script).write_text("exit 0")
        return tmp_path

    return _home


@pytest.mark.parametrize(
    "command",
    [
        pytest.param(f"$HOME/{RULE}", id="plain"),
        pytest.param(f'bash "${{HOME}}/{RULE}" --strict', id="quoted"),
        pytest.param(f"~/{RULE}; true", id="tilde"),
    ],
)
def test_a_script_that_is_not_there_is_found(home_with, command):
    # Arrange
    home = home_with(command)
    # Act
    missing = missing_hook_files(home)
    # Assert
    assert missing == [RULE]


@pytest.mark.parametrize(
    ("command", "script"),
    [
        pytest.param(f"$HOME/{RULE}", RULE, id="script is there"),
        pytest.param("sac event ingest stop", "", id="program"),
    ],
)
def test_a_complete_home_misses_nothing(home_with, command, script):
    # Arrange
    home = home_with(command, script)
    # Act
    missing = missing_hook_files(home)
    # Assert
    assert missing == []


def test_a_home_without_settings_misses_nothing(tmp_path):
    # Arrange
    home = tmp_path
    # Act
    missing = missing_hook_files(home)
    # Assert
    assert missing == []


def test_the_refusal_names_the_missing_script(home_with):
    # Arrange
    home = home_with(f"$HOME/{RULE}")
    # Act
    refused = pytest.raises(MissingHookFiles, match="rule.sh")
    # Assert
    with refused:
        require_hook_files(home, "writer")
