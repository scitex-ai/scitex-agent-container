"""What each vendor answers, and what is shown when it does not."""

import json
from copy import deepcopy
from datetime import datetime, timezone

import pytest

from scitex_agent_container._account.usage_page.accounts import collect

from .conftest import ACCOUNT_ID, CLAUDE_TOKEN, CODEX_PLAN, CODEX_TOKEN


@pytest.fixture
def ask(home, state, now, vendors):
    def run(later=0, env=None, max_age_days=40):
        return collect(
            home=home,
            state=state,
            now=now + later,
            max_age_days=max_age_days,
            env=env or {},
            opener=vendors.opener,
        )

    return run


def _forget_cached_usage(home):
    for path in home.rglob("usage.json"):
        path.unlink()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "work-example"),
        ("plan", "Max 20x"),
        ("used_pct", 40.4),
        ("used_pct_5h", 12.0),
        ("credit", False),
        ("gift", False),
        ("models", ["claude-a", "claude-b"]),
        ("model_limits", [{"model": "Big", "used_pct": 9.4, "reset_at": None}]),
        ("error", None),
    ],
)
def test_a_claude_answer_becomes_a_row(ask, field, value):
    # Arrange
    rows, _, _ = ask()
    # Act
    row = next(row for row in rows if row["vendor"] == "Claude")
    # Assert
    assert row[field] == value


@pytest.mark.parametrize(
    ("field", "value"),
    [("name", "lab-example"), ("plan", "Pro"), ("used_pct", 3.0), ("credit", True), ("gift", False)],
)
def test_a_codex_answer_becomes_a_row(ask, field, value):
    # Arrange
    rows, _, _ = ask()
    # Act
    row = next(row for row in rows if row["vendor"] == "Codex")
    # Assert
    assert row[field] == value


@pytest.mark.parametrize("field", ["credit", "gift", "model_limits"])
def test_a_field_claude_does_not_send_is_unknown(ask, vendors, field):
    # Arrange
    vendors.replies["/api/oauth/usage"] = (200, {"seven_day": {"utilization": 5}})
    # Act
    rows, _, _ = ask()
    # Assert
    assert rows[0][field] is None


def test_extra_credit_that_is_switched_on_counts(ask, vendors):
    # Arrange
    answer = {"seven_day": {"utilization": 5}, "extra_usage": {"is_enabled": True}}
    vendors.replies["/api/oauth/usage"] = (200, answer)
    # Act
    rows, _, _ = ask()
    # Assert
    assert rows[0]["credit"] is True


def test_a_silent_vendor_without_history_has_no_value(ask, vendors):
    # Arrange
    vendors.replies["/api/oauth/usage"] = (500, {})
    # Act
    rows, _, _ = ask()
    # Assert
    assert (rows[0]["used_pct"], rows[0]["error"]) == (None, "no-answer")


@pytest.mark.parametrize(
    ("number", "path", "error"),
    [
        (0, "/api/oauth/usage", "http-401"),
        (1, "/backend-api/wham/usage", "authentication-refused"),
    ],
)
def test_a_silent_vendor_keeps_its_last_answer_and_time(ask, home, vendors, number, path, error):
    # Arrange
    first = ask()[0][number]
    _forget_cached_usage(home)
    vendors.replies[path] = (401, {})
    # Act
    second = ask(later=7200)[0][number]
    # Assert
    assert second == {
        **first,
        "error": error,
        "plan_asked_at": second["plan_asked_at"],
    }


def test_the_last_model_list_outlives_a_silent_vendor(ask, vendors):
    # Arrange
    ask()
    vendors.replies["/v1/models"] = (500, {})
    # Act
    rows, _, _ = ask()
    # Assert
    assert rows[0]["models"] == ["claude-a", "claude-b"]


def test_an_old_login_is_left_out(ask, home):
    # Arrange
    path = next(home.rglob(".credentials.json"))
    login = json.loads(path.read_text())
    login["claudeAiOauth"]["expiresAt"] = 1000
    path.write_text(json.dumps(login))
    # Act
    rows, _, _ = ask()
    # Assert
    assert [row["vendor"] for row in rows] == ["Codex"]


def test_no_login_is_changed_when_the_vendor_refuses_it(ask, home, vendors):
    # Arrange
    paths = [*home.rglob(".credentials.json"), *home.rglob("auth.json")]
    before = [path.read_bytes() for path in paths]
    vendors.replies["/api/oauth/usage"] = (401, {})
    # Act
    ask()
    # Assert
    assert [path.read_bytes() for path in paths] == before


def test_the_logins_are_named_to_the_guard(ask):
    # Arrange
    env = {"OPENCODE_GO_API_KEY_1": "paid-key-value"}
    # Act
    _, _, logins = ask(env=env)
    # Assert
    assert {CLAUDE_TOKEN, CODEX_TOKEN, "paid-key-value"} <= logins


def test_no_login_reaches_the_state_folder(ask, state):
    # Arrange
    _, _, logins = ask()
    # Act
    text = "".join(path.read_text() for path in state.iterdir())
    # Assert
    assert [login for login in logins if login in text] == []


@pytest.mark.parametrize(
    ("status", "usable"), [(200, True), (401, False), (403, False), (429, None), (500, None)]
)
def test_only_a_refusal_makes_a_key_useless(ask, vendors, status, usable):
    # Arrange
    month = {"percent": 25, "resetsAt": "2099-01-01T00:00:00Z"}
    vendors.replies["/zen/go/v1/usage"] = (status, {"usage": {"monthly": month}})
    # Act
    _, keys, _ = ask(env={"OPENCODE_GO_API_KEY_1": "paid-key-value"})
    # Assert
    assert keys[0]["usable"] is usable


def test_a_key_keeps_its_last_known_state(ask, vendors):
    # Arrange
    env = {"OPENCODE_GO_API_KEY_1": "paid-key-value"}
    month = {"percent": 25, "resetsAt": "2099-01-01T00:00:00Z"}
    vendors.replies["/zen/go/v1/usage"] = (200, {"usage": {"monthly": month}})
    ask(env=env)
    vendors.replies["/zen/go/v1/usage"] = (500, {})
    # Act
    _, keys, _ = ask(env=env)
    # Assert
    assert (keys[0]["usable"], keys[0]["month_left_pct"]) == (True, 75)


@pytest.mark.parametrize(
    ("number", "expected"),
    [(0, ("active", None)), (1, ("ends", "2026-03-20T00:00:00+00:00"))],
)
def test_the_plan_is_part_of_the_row(ask, number, expected):
    # Arrange
    rows, _, _ = ask()
    # Act
    row = rows[number]
    # Assert
    assert (row["plan_state"], row["plan_ends_at"]) == expected


@pytest.fixture
def no_plans(vendors):
    def run():
        vendors.replies["/api/oauth/profile"] = (500, {})
        vendors.replies["/backend-api/accounts/check/v4-2023-04-27"] = (500, {})

    return run


def test_a_failed_plan_call_does_not_hide_the_usage(ask, no_plans):
    # Arrange
    no_plans()
    # Act
    rows, _, _ = ask()
    # Assert
    assert [(r["used_pct"], r["plan_state"], r["error"]) for r in rows] == [
        (40.4, None, None),
        (3.0, None, None),
    ]


def test_the_last_known_plan_is_kept(ask, no_plans):
    # Arrange
    first = ask()[0][1]
    no_plans()
    # Act
    second = ask(later=60)[0][1]
    # Assert
    assert [second[f] for f in ("plan_ends_at", "plan_asked_at")] == [
        first[f] for f in ("plan_ends_at", "plan_asked_at")
    ]


def test_a_new_plan_is_shown_while_the_usage_is_silent(ask, vendors):
    # Arrange
    ask()
    vendors.replies["/backend-api/wham/usage"] = (500, {})
    plan = deepcopy(CODEX_PLAN)
    plan["accounts"][ACCOUNT_ID]["last_active_subscription"]["will_renew"] = True
    vendors.replies["/backend-api/accounts/check/v4-2023-04-27"] = (200, plan)
    # Act
    row = ask()[0][1]
    # Assert
    assert (row["used_pct"], row["plan_state"]) == (3.0, "renews")


@pytest.mark.parametrize("private", ["person@example.com", "some-organization"])
def test_names_and_ids_of_the_plan_answer_stay_out_of_the_state(ask, state, private):
    # Arrange
    ask()
    # Act
    text = (state / "last.json").read_text()
    # Assert
    assert private not in text


@pytest.fixture
def older_cache(home):
    """The usage cache as an older sac writes it: no credit, no gift."""

    def run():
        path = next(home.rglob(".credentials.json")).with_name("usage.json")
        fetched = datetime.now(timezone.utc).isoformat()
        path.write_text(json.dumps({"used_pct_7d": 41, "fetched_at": fetched}))

    return run


@pytest.mark.parametrize(
    ("field", "value"),
    [("credit", True), ("gift", False), ("used_pct", 41), ("model_limits", None)],
)
def test_an_answer_without_credit_keeps_only_the_last_credit_and_gift(
    ask, vendors, older_cache, field, value
):
    # Arrange
    answer = {
        "seven_day": {"utilization": 5},
        "extra_usage": {"is_enabled": True},
        "promo_credits": None,
    }
    vendors.replies["/api/oauth/usage"] = (200, answer)
    ask()
    older_cache()
    # Act
    rows, _, _ = ask()
    # Assert
    assert rows[0][field] == value


@pytest.mark.parametrize("field", ["credit", "gift"])
def test_credit_that_was_never_known_stays_unknown(ask, older_cache, field):
    # Arrange
    older_cache()
    # Act
    rows, _, _ = ask()
    # Assert
    assert rows[0][field] is None
