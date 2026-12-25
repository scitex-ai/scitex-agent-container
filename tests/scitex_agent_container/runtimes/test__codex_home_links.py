"""The role and helpers of a Codex agent are found through CODEX_HOME."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from scitex_agent_container.config import AgentConfig
from scitex_agent_container.runtimes._apptainer_codex_env import prepare_codex_home
from scitex_agent_container.runtimes._codex_home_links import link_codex_definition


@pytest.mark.parametrize("name", ["AGENTS.md", "agents"])
def test_a_start_links_the_definition_to_the_container_home(
    tmp_path: Path, env_save_restore, name: str
) -> None:
    # Arrange
    env_save_restore.set("CODEX_HOME", "")
    config = AgentConfig(name="native", harness="codex")
    # Act
    prepare_codex_home(config, tmp_path)
    # Assert
    link = tmp_path / "codex-home" / name
    assert os.readlink(link) == f"/home/agent/.codex/{name}"


def test_a_folder_named_by_the_operator_gets_no_links(
    tmp_path: Path, env_save_restore
) -> None:
    # Arrange
    env_save_restore.set("CODEX_HOME", str(tmp_path / "operator"))
    config = AgentConfig(name="native", harness="codex")
    # Act
    prepare_codex_home(config, tmp_path)
    # Assert
    assert list((tmp_path / "operator").iterdir()) == []


def test_a_file_of_the_agent_is_kept(tmp_path: Path) -> None:
    # Arrange
    (tmp_path / "AGENTS.md").write_text("mine\n")
    # Act
    link_codex_definition(tmp_path, Path("/home/agent"))
    # Assert
    assert (tmp_path / "AGENTS.md").read_text() == "mine\n"


def test_an_old_link_is_replaced(tmp_path: Path) -> None:
    # Arrange
    (tmp_path / "agents").symlink_to("/elsewhere/agents")
    # Act
    link_codex_definition(tmp_path, Path("/home/agent"))
    # Assert
    assert os.readlink(tmp_path / "agents") == "/home/agent/.codex/agents"
