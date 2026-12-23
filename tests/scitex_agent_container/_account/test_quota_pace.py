"""Tests for the order in which accounts are used."""

from __future__ import annotations

import pytest

from scitex_agent_container._account.quota_pace import rank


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
