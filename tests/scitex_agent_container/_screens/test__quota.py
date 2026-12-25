"""Whether the account of a session has quota left."""

from __future__ import annotations

from pathlib import Path

import pytest

from scitex_agent_container._account.claude_tokens import TokenState
from scitex_agent_container._ratelimit._running import Running
from scitex_agent_container._screens._quota import (
    Login,
    Quota,
    login_of_session,
    started_by_sac,
)

FREE = TokenState(True, used_7d=0.4)
FULL = TokenState(False, used_7d=1.0, detail="HTTP 429")
ALPHA = Login("alpha", Path("/logins/alpha/token"))


def quota(state: TokenState) -> Quota:
    return Quota(lambda token_file: state)


@pytest.mark.parametrize(
    ("state", "left"),
    [
        pytest.param(FREE, True, id="some left"),
        pytest.param(FULL, False, id="used up"),
        pytest.param(TokenState(True, used_7d=0.99), False, id="nearly used up"),
        pytest.param(TokenState(None, detail="no answer"), None, id="no answer"),
    ],
)
def test_quota_left_is_yes_no_or_not_known(state, left):
    # Arrange
    asked = quota(state)
    # Act
    answer = asked.left(ALPHA)
    # Assert
    assert answer is left


@pytest.mark.parametrize(
    ("login", "text"),
    [
        (ALPHA, "account alpha: ok, 40% used"),
        (Login("alpha"), "account alpha: its quota is not known, no stored login"),
        (Login(), "its account is not known"),
    ],
)
def test_the_quota_is_described(login, text):
    # Arrange
    asked = quota(FREE)
    # Act
    described = asked.describe(login)
    # Assert
    assert described == text


def test_a_login_that_cannot_be_read_means_not_known(tmp_path):
    # Arrange
    gone = Login("alpha", tmp_path / "alpha" / "token")
    # Act
    left = Quota().left(gone)
    # Assert
    assert left is None


def test_a_session_nobody_defined_was_not_started_by_sac():
    # Arrange
    name = "a-session-of-nobody"
    # Act
    known = started_by_sac(name)
    # Assert
    assert not known


ROW = {"name": "alpha", "host": "here"}
WORK = Running("anthropic", "opus", "/logins/work/token", "work")
BROWSER = Running("anthropic", "opus")


@pytest.mark.parametrize(
    ("rows", "running", "expected"),
    [
        pytest.param([], None, None, id="sac does not run it"),
        pytest.param([{**ROW, "host": "far"}], None, None, id="another host"),
        pytest.param([ROW], WORK, Login("work", Path(WORK.token_file)), id="stored"),
        pytest.param([ROW], BROWSER, Login(), id="another login"),
        pytest.param([ROW], None, Login(), id="no birth record"),
    ],
)
def test_the_login_of_a_session_comes_from_its_birth(rows, running, expected):
    # Arrange
    seams = {"rows": lambda: rows, "host": "here", "read": lambda config: running}
    # Act
    login = login_of_session("alpha", **seams)
    # Assert
    assert login == expected


@pytest.mark.parametrize(("defined", "expected"), [(True, Login()), (False, None)])
def test_without_the_database_an_agent_has_no_known_account(defined, expected):
    # Arrange
    def broken():
        raise OSError("database is away")

    # Act
    login = login_of_session("alpha", rows=broken, is_agent=lambda name: defined)
    # Assert
    assert login == expected
