"""An old limit message, shown again after a restart, is not a new limit."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from scitex_agent_container._ratelimit._limit_age import LimitAge, limit_age

_HIT = "2026-12-23T20:52:47.003Z"
_HIT_AT = datetime(2026, 12, 23, 20, 52, 47, tzinfo=timezone.utc).timestamp()
_LIMIT = json.dumps(
    {
        "type": "assistant",
        "timestamp": _HIT,
        "isApiErrorMessage": True,
        "error": "rate_limit",
    }
)
_USER = json.dumps({"type": "user", "message": {"content": "go on"}})
_META = json.dumps({"type": "user", "isMeta": True, "message": {"content": "x"}})


@pytest.mark.parametrize(
    ("lines", "began", "expected"),
    [
        pytest.param([_USER, _LIMIT], -60, LimitAge.CURRENT, id="this session"),
        pytest.param([_USER, _LIMIT], 60, LimitAge.UNANSWERED, id="restarted"),
        pytest.param([_LIMIT, _META], 60, LimitAge.UNANSWERED, id="only meta"),
        pytest.param([_LIMIT, _USER], 60, LimitAge.ANSWERED, id="went on"),
        pytest.param([_LIMIT, _USER, _LIMIT], -60, LimitAge.CURRENT, id="hit again"),
        pytest.param([_USER, "{broken \"user\""], 60, LimitAge.CURRENT, id="no limit"),
    ],
)
def test_the_age_of_the_limit(lines, began, expected):
    # Arrange
    session_began = _HIT_AT + began
    # Act
    age = limit_age(lines, session_began)
    # Assert
    assert age is expected
