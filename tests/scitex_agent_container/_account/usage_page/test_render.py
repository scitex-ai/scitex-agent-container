"""What a reader sees for given data."""

import re
from copy import deepcopy
from zoneinfo import ZoneInfo

import pytest

from scitex_agent_container._account.usage_page.files import iso
from scitex_agent_container._account.usage_page.render import render_page

from .conftest import NOW

ROW = {
    "vendor": "Claude",
    "name": "work-example",
    "label": "work",
    "plan": "Max 20x",
    "used_pct": 48.2,
    "resets_at": iso(NOW + 3 * 86400),
    "model_limits": [{"model": "Big", "used_pct": 10}],
    "credit": False,
    "gift": None,
    "asked_at": iso(NOW),
    "error": None,
    "plan_state": "ends",
    "plan_ends_at": iso(NOW + 10 * 86400),
    "plan_renews_at": None,
    "plan_asked_at": iso(NOW),
    "forecast": {"state": "spare", "full_at": None, "spare_pct": 15.6},
}
DATA = {
    "generated_at": iso(NOW),
    "host": "host-1",
    "accounts": [ROW],
    "marks": [],
    "api_keys": [],
    "models_used": [
        {"model": "claude-a", "output_tokens": 5_000_000, "answers": 1200, "answers_24h": 3},
        {"model": "tiny", "output_tokens": 10, "answers": 1, "answers_24h": 0},
    ],
    "conversation_files": {"read": 2, "unread": 0},
    "models_usable": {"Claude": ["claude-a", "claude-b"], "Codex": None},
    "payments": None,
}


@pytest.fixture
def show():
    def run(lang="en", row=None, **changes):
        data = {**deepcopy(DATA), **changes}
        if row:
            data["accounts"] = [{**ROW, **row}]
        page = render_page(data, lang=lang, tz=ZoneInfo("Asia/Tokyo"))
        return re.sub(r"<[^>]+>", "|", page.split("</style>")[1])

    return run


@pytest.mark.parametrize(
    ("lang", "text"),
    [
        ("en", "Accounts|weekly limit"),
        ("en", "Big limit: 90% left"),
        ("en", "|52% left|"),
        ("en", "|14 Mar|"),
        ("en", "plan runs|"),
        ("ja", "|残り 52%|"),
        ("ja", "|3/14|"),
        ("ja", "契約終了|"),
        ("en", "Extra credit |none|"),
        ("en", "Gift credit |unknown|"),
        ("en", "|5,000|"),
        ("ja", "アカウント|週の枠"),
        ("ja", "Big 枠 残り 90%"),
        ("ja", "追加クレジット |なし|"),
        ("ja", "ギフト残高 |不明|"),
        ("ja", "|500|"),
        ("ja", "ほか 1 種"),
    ],
)
def test_the_page_says_it_in_the_chosen_language(show, lang, text):
    # Arrange
    chosen = lang
    # Act
    page = show(chosen)
    # Assert
    assert text in page


@pytest.mark.parametrize(
    ("forecast", "text"),
    [
        ({"state": "reached"}, "Limit reached, wait"),
        ({"state": "early"}, "Too early to say"),
        ({"state": "unknown"}, "No forecast"),
        ({"state": "spare", "spare_pct": 15.6}, "16% stays unused"),
        (
            {"state": "runs_out", "full_at": iso(NOW + 86400)},
            "Limit on Thu 5 Mar 21:00",
        ),
    ],
)
def test_the_forecast_is_in_the_tooltip_of_the_battery(forecast, text):
    # Arrange
    data = {**deepcopy(DATA), "accounts": [{**ROW, "forecast": forecast}]}
    # Act
    page = render_page(data, tz=ZoneInfo("Asia/Tokyo"))
    # Assert
    assert f'title="52% left. {text}"' in page


def test_an_account_without_any_value_shows_why(show):
    # Arrange
    row = {"used_pct": None, "error": "login-expired", "forecast": None}
    # Act
    page = show(row=row)
    # Assert
    assert "unknown|login expired" in page


def test_an_old_value_carries_its_time(show):
    # Arrange
    row = {"asked_at": iso(NOW - 7200)}
    # Act
    page = show(row=row)
    # Assert
    assert "value of Wed 4 Mar 19:00" in page


@pytest.mark.parametrize("used", [None, 0, 0.3])
def test_a_model_limit_that_is_not_used_is_not_shown(show, used):
    # Arrange
    row = {"model_limits": [{"model": "Big", "used_pct": used}]}
    # Act
    page = show(row=row)
    # Assert
    assert "Big" not in page


def test_names_from_outside_cannot_add_markup():
    # Arrange
    data = {**deepcopy(DATA), "accounts": [{**ROW, "label": "<script>x</script>"}]}
    # Act
    page = render_page(data)
    # Assert
    assert "<script" not in page


def test_api_keys_are_summed_per_vendor(show):
    # Arrange
    key = {
        "vendor": "opencode-go",
        "month_left_pct": None,
        "month_resets_at": None,
        "asked_at": iso(NOW),
    }
    month = {"month_left_pct": 67, "month_resets_at": iso(NOW)}
    keys = [{**key, "usable": True, **month}, {**key, "usable": False}, {**key, "usable": None}]
    # Act
    page = show(api_keys=keys)
    # Assert
    assert (
        "OpenCode: |1| of 3 keys work (unknown: 1) (monthly limit: 67% left, resets Wed 4 Mar)"
        in page
    )


def test_unread_conversations_are_admitted(show):
    # Arrange
    files = {"read": 2, "unread": 4}
    # Act
    page = show(conversation_files=files)
    # Assert
    assert "4 conversation files could not be read" in page


def test_a_missing_model_list_is_unknown(show):
    # Arrange
    usable = {"Claude": ["claude-a"], "Codex": None}
    # Act
    page = show(models_usable=usable)
    # Assert
    assert "Codex: unknown" in page


@pytest.mark.parametrize(
    ("lang", "text"), [("en", "Jan (EUR)||Feb (EUR)"), ("ja", "1 月（EUR）||2 月（EUR）")]
)
def test_payments_have_one_column_per_month(show, lang, text):
    # Arrange
    paid = {
        "note": "shop",
        "currency": "EUR",
        "months": ["2026-01", "2026-02"],
        "payees": [{"payee": "Alpha", "amounts": [1, 2.5]}],
        "total": [1, 2.5],
    }
    # Act
    page = show(lang, payments=paid)
    # Assert
    assert text in page


@pytest.mark.parametrize(
    "rule",
    [
        ".who,.left{background:#fff;padding-top:7px}",
        ".unit{display:block;white-space:nowrap}",
    ],
)
def test_the_phone_rules_come_after_the_wide_ones(rule):
    # Arrange
    page = render_page(deepcopy(DATA), lang="ja")
    # Act
    before = page.split(rule)[0]
    # Assert
    assert before.count("@media") >= 1 and rule in page


@pytest.mark.parametrize(
    ("lang", "text"),
    [
        ("en", "Extra credit |none (unknown: 3)|"),
        ("ja", "追加クレジット |なし（不明 3）|"),
    ],
)
def test_unknown_accounts_are_counted_not_named(show, lang, text):
    # Arrange
    accounts = [ROW, *[{**ROW, "credit": None}] * 3]
    # Act
    page = show(lang, accounts=accounts)
    # Assert
    assert text in page
