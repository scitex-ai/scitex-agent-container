"""A sealed run hides sac, so its settings must not call sac."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scitex_agent_container._sandbox._spec import SandboxSpec
from scitex_agent_container.config import AgentConfig
from scitex_agent_container.runtimes.settings_json import setup_settings_json

OWN_HOOK = {"matcher": "", "hooks": [{"type": "command", "command": "my-check"}]}


@pytest.fixture
def sealed_settings(tmp_path: Path) -> dict:
    """The settings of a sealed agent whose definition brings one Stop hook."""
    path = tmp_path / ".claude" / "settings.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"hooks": {"Stop": [OWN_HOOK]}}))
    config = AgentConfig(name="reviewer")
    config.sandbox = SandboxSpec(
        egress_allow=(("api.anthropic.com", 443),),
        env_allow=(),
        model_key="CLAUDE_CODE_OAUTH_TOKEN",
        run_root=str(tmp_path / "runs"),
        run_size_mb=1024,
        run_after="archive",
    )
    setup_settings_json(config, str(tmp_path), filename="settings.json")
    return json.loads(path.read_text())


def test_only_the_hooks_of_the_definition_are_kept(sealed_settings: dict):
    # Arrange
    expected = {"Stop": [OWN_HOOK]}
    # Act
    hooks = sealed_settings["hooks"]
    # Assert
    assert hooks == expected


def test_no_status_line_of_sac_is_set(sealed_settings: dict):
    # Arrange
    key = "statusLine"
    # Act
    present = key in sealed_settings
    # Assert
    assert not present
