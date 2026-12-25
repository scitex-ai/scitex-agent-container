"""sac continues a session of another Claude account and says so."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scitex_agent_container._lifecycle._session_adopt import adopt_host_transcript
from scitex_agent_container._lifecycle._session_owner import report_session_owner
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


@pytest.mark.parametrize(
    ("owners", "login", "expected"),
    [
        pytest.param(["mine"], "mine", False, id="same account"),
        pytest.param(["mine"], "other", True, id="another account"),
        pytest.param(["before", "mine"], "mine", False, id="the newest owner counts"),
        pytest.param([], "mine", False, id="no owner recorded"),
    ],
)
def test_another_account_is_reported(
    tmp_path: Path, config: AgentConfig, host: Path, owners, login, expected
) -> None:
    # Arrange
    source = host / f".claude/projects/-home-me/{_ID}.jsonl"
    source.write_text("".join(_owner(owner) for owner in owners))
    _log_in(tmp_path, login)
    # Act
    differs = report_session_owner(config, source, host)
    # Assert
    assert differs is expected


def test_an_unrecorded_login_counts_as_no_difference(
    config: AgentConfig, host: Path
) -> None:
    # Arrange -- no .claude.json beside the login.
    source = host / f".claude/projects/-home-me/{_ID}.jsonl"
    # Act
    differs = report_session_owner(config, source, host)
    # Assert
    assert differs is False


def test_the_host_login_is_compared_when_none_is_named(host: Path) -> None:
    # Arrange
    config = AgentConfig(name="twin", runtime="headless", workdir="/work")
    record = {"oauthAccount": {"accountUuid": "other"}}
    (host / ".claude.json").write_text(json.dumps(record))
    source = host / f".claude/projects/-home-me/{_ID}.jsonl"
    # Act
    differs = report_session_owner(config, source, host)
    # Assert
    assert differs is True


def test_another_account_continues_the_session(
    tmp_path: Path, config: AgentConfig, host: Path
) -> None:
    # Arrange
    _log_in(tmp_path, "other")
    # Act
    target = adopt_host_transcript(config, tmp_path / "state", _ID, host)
    # Assert
    assert target.is_file()
