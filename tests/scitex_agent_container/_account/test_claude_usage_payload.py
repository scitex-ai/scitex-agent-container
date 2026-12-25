"""Extra credit, gift credit and per-model limits in the Claude usage answer."""

import pytest

from scitex_agent_container._account.claude_usage_payload import _parse_details


def test_a_full_answer_keeps_all_four_details():
    # Arrange
    payload = {
        "seven_day": {"utilization": 40, "utilization_precise": 40.44},
        "extra_usage": {"is_enabled": False, "disabled_reason": "out_of_credits", "used_credits": 9},
        "promo_credits": {"amount": 1},
        "limits": [
            {"percent": 40, "scope": None},
            {"percent": 7, "resets_at": "later", "scope": {"model": {"display_name": "Big"}}},
        ],
    }
    # Act
    details = _parse_details(payload)
    # Assert
    assert details == {
        "used_pct_7d_precise": 40.44,
        "extra_usage": {"is_enabled": False, "disabled_reason": "out_of_credits"},
        "promo_credits": True,
        "model_limits": [{"model": "Big", "used_pct": 7.0, "reset_at": "later"}],
    }


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"seven_day": None, "extra_usage": None, "limits": None},
        {"seven_day": [], "extra_usage": "yes", "limits": {}},
    ],
)
def test_absent_or_odd_fields_are_unknown(payload):
    # Arrange
    answer = payload
    # Act
    details = _parse_details(answer)
    # Assert
    assert set(details.values()) == {None}


@pytest.mark.parametrize("item", [None, {}, {"scope": {}}, {"scope": {"model": {}}}])
def test_a_limit_without_a_model_is_skipped(item):
    # Arrange
    payload = {"limits": [item]}
    # Act
    details = _parse_details(payload)
    # Assert
    assert details["model_limits"] == []
