"""What the vendors say about a plan, in the shapes they send today."""

from copy import deepcopy

import pytest

from scitex_agent_container._account.usage_page.plans import parse_claude, parse_codex

from .conftest import ACCOUNT_ID, CLAUDE_PLAN, CODEX_PLAN


@pytest.fixture
def codex():
    return deepcopy(CODEX_PLAN)


def test_a_cancelled_codex_plan_ends_at_its_cancel_date(codex):
    # Arrange
    answer = codex
    # Act
    plan = parse_codex(answer, ACCOUNT_ID)
    # Assert
    assert plan == {
        "plan_state": "ends",
        "plan_ends_at": "2026-03-20T00:00:00+00:00",
    }


def test_without_a_cancel_date_the_expiry_counts(codex):
    # Arrange
    codex["accounts"][ACCOUNT_ID]["entitlement"]["cancels_at"] = None
    # Act
    plan = parse_codex(codex, ACCOUNT_ID)
    # Assert
    assert plan["plan_ends_at"] == "2026-03-20T06:00:00+00:00"


def test_a_running_codex_plan_names_its_next_payment(codex):
    # Arrange
    codex["accounts"][ACCOUNT_ID]["last_active_subscription"]["will_renew"] = True
    # Act
    plan = parse_codex(codex, ACCOUNT_ID)
    # Assert
    assert plan == {
        "plan_state": "renews",
        "plan_renews_at": "2026-03-20T00:00:00+00:00",
    }


def test_the_account_of_the_login_wins_over_the_default(codex):
    # Arrange
    codex["accounts"]["default"]["last_active_subscription"]["will_renew"] = True
    # Act
    plan = parse_codex(codex, ACCOUNT_ID)
    # Assert
    assert plan["plan_state"] == "ends"


def test_an_unlisted_account_falls_back_to_the_default(codex):
    # Arrange
    del codex["accounts"][ACCOUNT_ID]
    # Act
    plan = parse_codex(codex, ACCOUNT_ID)
    # Assert
    assert plan["plan_state"] == "ends"


@pytest.mark.parametrize(
    "answer",
    [None, [], {}, {"accounts": []}, {"accounts": {"default": {"entitlement": None}}}],
)
def test_an_odd_codex_answer_is_unknown(answer):
    # Arrange
    account = ACCOUNT_ID
    # Act
    plan = parse_codex(answer, account)
    # Assert
    assert plan is None


def test_an_active_claude_plan_never_claims_to_renew():
    # Arrange
    answer = CLAUDE_PLAN
    # Act
    plan = parse_claude(answer)
    # Assert
    assert plan == {"plan_state": "active"}


@pytest.mark.parametrize("status", [None, "past_due", "canceled"])
def test_any_other_claude_status_is_unknown(status):
    # Arrange
    answer = {"organization": {"subscription_status": status}}
    # Act
    plan = parse_claude(answer)
    # Assert
    assert plan is None
