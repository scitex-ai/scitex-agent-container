"""The operator token file: who may read it, what is compared, what is said."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest

from scitex_agent_container._listen._agent_name import is_agent_name
from scitex_agent_container._listen._config import REQUIRE_AGENT_TOKEN_ENV
from scitex_agent_container._listen.operator_token import (
    OperatorTokenError,
    ensure_operator_token,
    is_operator_token,
    lines_for_listener_start,
    operator_token_path,
    read_operator_token,
)


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _error(path: Path) -> str:
    with pytest.raises(OperatorTokenError) as caught:
        read_operator_token(path)
    return str(caught.value)


@pytest.fixture
def made(tmp_path):
    return ensure_operator_token(tmp_path / ".operator-token" / "token")


def test_file_and_folder_are_for_the_owner_only(made) -> None:
    # Arrange
    paths = (made, made.parent)
    # Act
    modes = [_mode(path) for path in paths]
    # Assert
    assert modes == [0o600, 0o700]


def test_second_start_keeps_the_token(made) -> None:
    # Arrange
    first = read_operator_token(made)
    # Act
    ensure_operator_token(made)
    # Assert
    assert read_operator_token(made) == first


@pytest.mark.parametrize("mode", [0o644, 0o640])
def test_token_that_others_could_read_is_replaced_at_start(made, mode) -> None:
    # Arrange
    before = made.read_text()
    made.chmod(mode)
    # Act
    ensure_operator_token(made)
    # Assert
    assert (made.read_text() != before, _mode(made)) == (True, 0o600)


def test_right_value_is_the_operator(made) -> None:
    # Arrange
    value = read_operator_token(made)
    # Act
    got = is_operator_token(value, path=made)
    # Assert
    assert got is True


@pytest.mark.parametrize("value", ["", "other", "\u00e9"])
def test_wrong_value_is_not_the_operator(made, value) -> None:
    # Arrange
    path = made
    # Act
    got = is_operator_token(value, path=path)
    # Assert
    assert got is False


def test_missing_file_makes_nobody_the_operator(tmp_path) -> None:
    # Arrange
    path = tmp_path / "none"
    # Act
    got = is_operator_token("", path=path)
    # Assert
    assert got is False


def test_missing_file_is_named_in_the_error(tmp_path) -> None:
    # Arrange
    path = tmp_path / "none"
    # Act
    text = _error(path)
    # Assert
    assert str(path) in text


def test_error_never_shows_the_value(made) -> None:
    # Arrange
    value = made.read_text()
    made.chmod(0o644)
    # Act
    text = _error(made)
    # Assert
    assert value not in text


def test_link_is_not_followed(made, tmp_path) -> None:
    # Arrange
    link = tmp_path / "link"
    link.symlink_to(made)
    # Act
    text = _error(link)
    # Assert
    assert "cannot use" in text


def test_no_agent_can_have_the_name_of_the_folder() -> None:
    # Arrange
    folder = operator_token_path().parent.name
    # Act
    usable = is_agent_name(folder)
    # Assert
    assert usable is False


@pytest.mark.parametrize(("switch", "word"), [("1", "is on"), ("", "is off")])
def test_listener_start_says_which_rule_holds(
    listener_env, env_save_restore, switch, word
) -> None:
    # Arrange
    env_save_restore.set("SCITEX_AGENT_CONTAINER_CONFIG", str(listener_env.root / "no"))
    env_save_restore.set(REQUIRE_AGENT_TOKEN_ENV, switch)
    # Act
    first, _ = lines_for_listener_start()
    # Assert
    assert f"listen.require_agent_tokens {word}" in first
