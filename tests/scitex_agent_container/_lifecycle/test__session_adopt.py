"""An agent can continue a Claude session that was started without sac."""

from __future__ import annotations

from pathlib import Path

import pytest

from scitex_agent_container._lifecycle._session_adopt import adopt_host_transcript
from scitex_agent_container.config import AgentConfig

_ID = "123e4567-e89b-12d3-a456-426614174000"
_LINE = b'{"type":"user"}\n'


@pytest.fixture
def config() -> AgentConfig:
    return AgentConfig(name="twin", runtime="headless", workdir="/work/my.repo")


@pytest.fixture
def host(tmp_path: Path) -> Path:
    folder = tmp_path / "host/.claude/projects/-home-me-elsewhere"
    folder.mkdir(parents=True)
    (folder / f"{_ID}.jsonl").write_bytes(_LINE)
    return tmp_path / "host"


def test_the_transcript_lands_in_the_folder_of_the_agents_workdir(
    tmp_path: Path, config: AgentConfig, host: Path
) -> None:
    # Arrange
    expected = tmp_path / f"state/home/.claude/projects/-work-my-repo/{_ID}.jsonl"
    # Act
    target = adopt_host_transcript(config, tmp_path / "state", _ID, host)
    # Assert
    assert target == expected and target.read_bytes() == _LINE


def test_a_half_written_last_line_is_left_out(
    tmp_path: Path, config: AgentConfig, host: Path
) -> None:
    # Arrange -- the original session is still running.
    source = host / f".claude/projects/-home-me-elsewhere/{_ID}.jsonl"
    source.write_bytes(_LINE + b'{"type":"assis')
    # Act
    target = adopt_host_transcript(config, tmp_path / "state", _ID, host)
    # Assert
    assert target.read_bytes() == _LINE


def test_a_transcript_the_agent_already_has_is_kept(
    tmp_path: Path, config: AgentConfig, host: Path
) -> None:
    # Arrange
    own = adopt_host_transcript(config, tmp_path / "state", _ID, host)
    own.write_bytes(_LINE * 3)
    # Act
    adopt_host_transcript(config, tmp_path / "state", _ID, host)
    # Assert
    assert own.read_bytes() == _LINE * 3


def test_an_unknown_session_copies_nothing(tmp_path: Path, config: AgentConfig) -> None:
    # Arrange
    empty = tmp_path / "nobody"
    # Act
    target = adopt_host_transcript(config, tmp_path / "state", _ID, empty)
    # Assert
    assert target is None


def test_the_subagents_of_the_session_come_along(
    tmp_path: Path, config: AgentConfig, host: Path
) -> None:
    # Arrange
    folder = host / f".claude/projects/-home-me-elsewhere/{_ID}/subagents"
    folder.mkdir(parents=True)
    (folder / "agent-a1.jsonl").write_bytes(_LINE)
    # Act
    target = adopt_host_transcript(config, tmp_path / "state", _ID, host)
    # Assert
    copied = target.with_suffix("") / "subagents/agent-a1.jsonl"
    assert copied.read_bytes() == _LINE
