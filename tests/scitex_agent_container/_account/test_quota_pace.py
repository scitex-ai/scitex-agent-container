"""Tests for the order in which accounts are used."""

from __future__ import annotations

import pytest

from scitex_agent_container._account.quota_pace import forecast, rank


@pytest.mark.parametrize(
    ("better", "worse"),
    [
        pytest.param((0.0, 100), (0.5, 100), id="more left"),
        pytest.param((0.4, 10), (0.0, 150), id="resets sooner"),
        pytest.param((0.0, 150), (0.95, 1), id="nearly used up waits"),
        pytest.param((0.95, 1), (None, None), id="silent comes last"),
        pytest.param((0.5, 24), (0.5, None), id="no reset time counts as a week"),
    ],
)
def test_the_better_account_sorts_first(better, worse):
    # Arrange
    accounts = [worse, better]
    # Act
    first = min(accounts, key=lambda account: rank(*account))
    # Assert
    assert first == better


@pytest.mark.parametrize(
    ("used", "hours", "expected"),
    [
        pytest.param(1.0, 50, ("reached", None), id="nothing left"),
        pytest.param(1.0, None, ("reached", None), id="nothing left, reset unknown"),
        pytest.param(0.5, 84, ("spare", 0.0), id="exactly on pace"),
        pytest.param(0.25, 84, ("spare", 0.5), id="half stays unused"),
        pytest.param(0.0, 84, ("spare", 1.0), id="nothing used"),
        pytest.param(0.75, 84, ("runs_out", 28.0), id="too fast"),
        pytest.param(0.1, 160, ("early", None), id="just reset"),
        pytest.param(0.5, None, ("unknown", None), id="no reset time"),
        pytest.param(1.0, -1, ("unknown", None), id="reset since then"),
    ],
)
def test_the_forecast_follows_the_present_speed(used, hours, expected):
    # Arrange
    reading = (used, hours)
    # Act
    result = forecast(*reading)
    # Assert
    assert result == pytest.approx(expected)
