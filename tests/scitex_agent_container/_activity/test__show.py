"""The short forms of the table and the page."""

from __future__ import annotations

from datetime import timezone

import pytest

from scitex_agent_container._activity import Agent
from scitex_agent_container._activity import _show as show

T0 = 1_700_000_000.0  # 2023-11-14 22:13 UTC


@pytest.mark.parametrize(
    ("model", "effort", "text"),
    [
        ("claude-example-5-20260101", "high", "example-5 high"),
        ("gpt-example", None, "gpt-example ?"),
        (None, None, "?"),
    ],
)
def test_the_model_is_short_and_says_what_is_unknown(model, effort, text):
    # Arrange
    agent = Agent("a", "host-a", model=model, effort=effort)
    # Act
    shown = show.model(agent)
    # Assert
    assert shown == text


@pytest.mark.parametrize(
    ("ago", "text"), [(60, "22:12"), (86400, "11-13 22:13"), (None, "?")]
)
def test_the_day_is_shown_only_when_it_is_not_today(ago, text):
    # Arrange
    last = None if ago is None else T0 - ago
    agent = Agent("a", "host-a", last_activity=last)
    # Act
    shown = show.clock(agent, T0, timezone.utc)
    # Assert
    assert shown == text
