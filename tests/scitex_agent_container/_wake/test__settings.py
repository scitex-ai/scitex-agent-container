"""The ``wake:`` section of config.yaml."""

from __future__ import annotations

from pathlib import Path

import pytest

from scitex_agent_container._wake import Settings, WakeConfigError


def refusal() -> str:
    with pytest.raises(WakeConfigError) as caught:
        Settings.load()
    return str(caught.value)


@pytest.fixture
def config(tmp_path, env_save_restore):
    file = tmp_path / "config.yaml"
    env_save_restore.set("SCITEX_AGENT_CONTAINER_CONFIG", str(file))
    return file


def test_without_a_file_no_folder_is_watched(config):
    # Arrange
    # Act
    settings = Settings.load()
    # Assert
    assert settings.folders == ()


def test_folders_and_limits_come_from_the_file(config):
    # Arrange
    config.write_text("wake: {folders: [/srv/wake], tries: 3, report_to: beta}")
    # Act
    settings = Settings.load()
    # Assert
    assert settings == Settings((Path("/srv/wake"),), tries=3, report_to="beta")


@pytest.mark.parametrize(
    "section, reason",
    [
        ("[]", "wake: must be a mapping"),
        ("{folder: [/a]}", "wake: does not know folder"),
        ("{folders: /a}", "wake.folders must be a list of folders"),
        ("{folders: [a]}", "wake.folders must be absolute paths"),
        ("{part_bytes: 199}", "wake.part_bytes must be a whole number >= 200"),
        ("{tries: true}", "wake.tries must be a whole number >= 1"),
        ("{report_to: ../x}", "wake.report_to must be the name of an agent"),
    ],
)
def test_an_unclear_section_is_refused(config, section, reason):
    # Arrange
    config.write_text(f"wake: {section}")
    # Act
    said = refusal()
    # Assert
    assert said == f"{config}: {reason}"


def test_a_broken_file_is_named_without_its_content(config):
    # Arrange
    config.write_text("wake: {secret: [")
    # Act
    said = refusal()
    # Assert
    assert said == f"{config} cannot be read: ParserError"
