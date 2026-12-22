"""sac continues a Claude session only under the account that owns it."""

from __future__ import annotations

import json
from contextlib import suppress
from pathlib import Path

import pytest

from scitex_agent_container._lifecycle._session_adopt import adopt_host_transcript
from scitex_agent_container._lifecycle._session_owner import SessionOwnerError
from scitex_agent_container.config import AgentConfig

_ID = "123e4567-e89b-12d3-a456-426614174000"


def _owner(account: str) -> str:
    return json.dumps({"type": "session-owner", "accountUuid": account}) + "\n"


@pytest.fixture
def host(tmp_path: Path) -> Path:
    folder = tmp_path / "host/.claude/projects/-home-me"
    folder.mkdir(parents=True)
    (folder / f"{_ID}.jsonl").write_text(_owner("mine"))
    return tmp_path / "host"


@pytest.fixture
def config(tmp_path: Path) -> AgentConfig:
    config = AgentConfig(name="twin", runtime="headless", workdir="/work")
    config.claude.credentials_file = str(tmp_path / "login/.credentials.json")
    return config


def _log_in(tmp_path: Path, account: str) -> None:
    (tmp_path / "login").mkdir()
    record = {"oauthAccount": {"accountUuid": account}}
    (tmp_path / "login/.claude.json").write_text(json.dumps(record))


def test_another_account_is_refused(
    tmp_path: Path, config: AgentConfig, host: Path
) -> None:
    # Arrange
    _log_in(tmp_path, "other")
    # Act
    refused = pytest.raises(SessionOwnerError, match="another Claude account")
    # Assert
    with refused:
        adopt_host_transcript(config, tmp_path / "state", _ID, host)


def test_nothing_is_copied_when_refused(
    tmp_path: Path, config: AgentConfig, host: Path
) -> None:
    # Arrange
    _log_in(tmp_path, "other")
    # Act
    with suppress(SessionOwnerError):
        adopt_host_transcript(config, tmp_path / "state", _ID, host)
    # Assert
    assert list((tmp_path / "state").rglob("*.jsonl")) == []


def test_the_owning_account_continues(
    tmp_path: Path, config: AgentConfig, host: Path
) -> None:
    # Arrange
    _log_in(tmp_path, "mine")
    # Act
    target = adopt_host_transcript(config, tmp_path / "state", _ID, host)
    # Assert
    assert target.is_file()


def test_the_newest_owner_counts(
    tmp_path: Path, config: AgentConfig, host: Path
) -> None:
    # Arrange
    _log_in(tmp_path, "mine")
    source = host / f".claude/projects/-home-me/{_ID}.jsonl"
    source.write_text(_owner("before") + _owner("mine"))
    # Act
    target = adopt_host_transcript(config, tmp_path / "state", _ID, host)
    # Assert
    assert target.is_file()


def test_the_host_login_is_compared_when_none_is_named(
    tmp_path: Path, host: Path
) -> None:
    # Arrange
    config = AgentConfig(name="twin", runtime="headless", workdir="/work")
    record = {"oauthAccount": {"accountUuid": "other"}}
    (host / ".claude.json").write_text(json.dumps(record))
    # Act
    refused = pytest.raises(SessionOwnerError)
    # Assert
    with refused:
        adopt_host_transcript(config, tmp_path / "state", _ID, host)


def test_an_unrecorded_login_account_does_not_block(
    tmp_path: Path, config: AgentConfig, host: Path
) -> None:
    # Arrange -- no .claude.json beside the login.
    state = tmp_path / "state"
    # Act
    target = adopt_host_transcript(config, state, _ID, host)
    # Assert
    assert target.is_file()
