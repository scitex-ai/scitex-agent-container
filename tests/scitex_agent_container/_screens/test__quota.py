"""Whether the account of a session has quota left."""

from __future__ import annotations

from pathlib import Path

import pytest

from scitex_agent_container._account.claude_tokens import TokenState
from scitex_agent_container._screens._quota import (
    Quota,
    account_of_agent,
    started_by_sac,
)

FREE = TokenState(True, used_7d=0.4)
FULL = TokenState(False, used_7d=1.0, detail="HTTP 429")


def quota(**states: TokenState) -> Quota:
    found = {Path("/logins") / name / "token": state for name, state in states.items()}
    return Quota(read=lambda pattern: found)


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
    asked = quota(alpha=state)
    # Act
    answer = asked.left("alpha")
    # Assert
    assert answer is left


@pytest.mark.parametrize(
    ("other", "nothing"),
    [(FULL, True), (FREE, False), (TokenState(None), False)],
)
def test_nothing_is_left_only_when_every_account_is_used_up(other, nothing):
    # Arrange
    asked = quota(alpha=FULL, beta=other)
    # Act
    answer = asked.nothing_left("alpha")
    # Assert
    assert answer is nothing


def test_a_free_account_is_named():
    # Arrange
    asked = quota(alpha=FULL, beta=FREE)
    # Act
    text = asked.describe("alpha")
    # Assert
    assert text.endswith("; free: beta")


def test_without_a_stored_login_the_quota_is_not_known(tmp_path):
    # Arrange
    asked = Quota(pattern=tmp_path / "*" / "token")
    # Act
    left = asked.left("alpha")
    # Assert
    assert left is None


def test_a_session_nobody_defined_was_not_started_by_sac():
    # Arrange
    name = "a-session-of-nobody"
    # Act
    known = started_by_sac(name)
    # Assert
    assert not known


def test_the_account_of_an_unknown_agent_is_empty():
    # Arrange
    name = "a-session-of-nobody"
    # Act
    account = account_of_agent(name)
    # Assert
    assert account == ""
