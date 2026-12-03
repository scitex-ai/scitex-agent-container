"""Board identity in the Claude settings ``env`` block.

Regression: a ``claude`` started in an agent's workspace outside sac's own
launch (a manual tmux restart, ``--resume`` in a bare shell) had no
``SCITEX_CARDS_AGENT_ID`` in any Bash tool shell or subagent, because the
identity existed only in the launch env (apptainer ``--env``) and a direnv
``.envrc`` that tool shells never load. scitex-cards then refused every write
with "creator unresolved". Claude Code applies settings ``env`` to every tool
shell, hook and subagent, so sac writes the identity there.
"""

import json
from pathlib import Path

from scitex_agent_container.config import AgentConfig
from scitex_agent_container.config._apptainer_spec import ApptainerSpec
from scitex_agent_container.runtimes._board_identity_env import (
    resolve_board_identity,
)
from scitex_agent_container.runtimes.settings_json import (
    cleanup_settings_json,
    setup_settings_json,
)


def _read(workdir: Path, filename: str = "settings.local.json") -> dict:
    return json.loads((workdir / ".claude" / filename).read_text())


def test_identity_defaults_to_agent_name(tmp_path):
    """With no declared identity, the agent's own name is written."""
    # Arrange
    cfg = AgentConfig(name="paper-agent")
    # Act
    setup_settings_json(cfg, str(tmp_path))
    # Assert
    assert _read(tmp_path)["env"] == {"SCITEX_CARDS_AGENT_ID": "paper-agent"}


def test_identity_from_apptainer_raw_args_wins(tmp_path):
    """A raw_args ``--env`` identity is what the container gets, so it wins."""
    # Arrange
    cfg = AgentConfig(
        name="worker-04",
        env={"SCITEX_CARDS_AGENT_ID": "from-spec-env"},
        apptainer=ApptainerSpec(raw_args=["--env=SCITEX_CARDS_AGENT_ID=alias"]),
    )
    # Act
    setup_settings_json(cfg, str(tmp_path), filename="settings.json")
    # Assert
    assert _read(tmp_path, "settings.json")["env"]["SCITEX_CARDS_AGENT_ID"] == "alias"


def test_identity_from_legacy_spelling_written_as_canonical(tmp_path):
    """A spec declaring only the retired name still yields the canonical key."""
    # Arrange
    cfg = AgentConfig(name="x", env={"SCITEX_TODO_AGENT_ID": "legacy-id"})
    # Act
    setup_settings_json(cfg, str(tmp_path))
    # Assert
    assert _read(tmp_path)["env"] == {"SCITEX_CARDS_AGENT_ID": "legacy-id"}


def test_existing_env_entries_survive(tmp_path):
    """User env keys are merged, not clobbered; a stale identity is replaced."""
    # Arrange
    sp = tmp_path / ".claude" / "settings.local.json"
    sp.parent.mkdir(parents=True)
    sp.write_text(
        json.dumps({"env": {"FOO": "bar", "SCITEX_CARDS_AGENT_ID": "old-name"}})
    )
    cfg = AgentConfig(name="new-name")
    # Act
    setup_settings_json(cfg, str(tmp_path))
    # Assert
    assert _read(tmp_path)["env"] == {
        "FOO": "bar",
        "SCITEX_CARDS_AGENT_ID": "new-name",
    }


def test_identity_survives_cleanup(tmp_path):
    """A stop must not strip the identity a later manual session relies on."""
    # Arrange
    cfg = AgentConfig(name="paper-agent")
    setup_settings_json(cfg, str(tmp_path))
    # Act
    cleanup_settings_json(cfg, str(tmp_path))
    # Assert
    assert _read(tmp_path)["env"]["SCITEX_CARDS_AGENT_ID"] == "paper-agent"


def test_unrelated_unexpanded_env_does_not_block_identity():
    """A runtime ``${VAR}`` elsewhere in spec.env is not an identity problem."""
    # Arrange
    cfg = AgentConfig(name="a", env={"OTHER": "${RUNTIME_ONLY}"})
    # Act
    identity = resolve_board_identity(cfg)
    # Assert
    assert identity == "a"
