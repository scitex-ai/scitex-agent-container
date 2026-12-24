"""The route that tells the fleet page what became of an accepted message."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from django.test import RequestFactory
from django.urls import resolve
from scitex_dev.status import StatusCode

from scitex_agent_container._django import urls
from scitex_agent_container._django._constants import IDENTITY_ENV, OPERATORS_ENV

EXCHANGE = "xch_20261224T000000Z_gui_fixture_abcdef"
ADDRESS = f"/alpha/exchanges/{EXCHANGE}"
POLL = f"poll `/v1/exchanges/{EXCHANGE}`"


def _body(code, receipt=None, turn=None):
    body = {
        "exchange_id": EXCHANGE,
        "status_code": StatusCode(kind="http", code=code, message=POLL).to_dict(),
    }
    if receipt is not None:
        body["receipt"] = receipt
    if turn is not None:
        body["turn"] = turn
    return body


@pytest.fixture
def operator(env_save_restore):
    env_save_restore.set(IDENTITY_ENV, "alice")
    env_save_restore.set(OPERATORS_ENV, "alice")


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (_body(202), ("pending", False)),
        (_body(102), ("pending", False)),
        (
            _body(102, {"state": "retryable", "final": False, "error": "busy"}),
            ("refused", True),
        ),
        (_body(502), ("refused", True)),
        (_body(200), ("received", True)),
        (_body(200, turn={"state": "running"}), ("running", False)),
        (_body(200, turn={"state": "completed", "text": "x"}), ("finished", True)),
        (_body(200, turn={"state": "failed", "error": "x"}), ("failed", True)),
    ],
)
def test_an_operator_reads_the_state(
    client, listener_exchanges, operator, body, expected
):
    # Arrange
    listener_exchanges[EXCHANGE] = body
    # Act
    answer = client.get(ADDRESS).json()
    # Assert
    assert (answer["state"], answer["final"]) == expected


@pytest.mark.parametrize(
    "body",
    [
        {"exchange_id": EXCHANGE},
        {**_body(200), "exchange_id": "xch_20261224T000000Z_other_fixture_abcdef"},
        _body(200, {"state": "pending", "final": False}),
        _body(200, turn={"state": "something new"}),
    ],
)
def test_a_malformed_answer_is_never_a_result(
    client, listener_exchanges, operator, body
):
    # Arrange
    listener_exchanges[EXCHANGE] = body
    # Act
    response = client.get(ADDRESS)
    # Assert
    assert (response.status_code, response.json()["final"]) == (502, False)


def test_the_text_of_the_agent_is_not_passed_on(client, listener_exchanges, operator):
    # Arrange
    listener_exchanges[EXCHANGE] = _body(
        200, turn={"state": "failed", "error": "refused by db.internal"}
    )
    # Act
    response = client.get(ADDRESS)
    # Assert
    assert b"db.internal" not in response.content


def test_the_answer_is_not_cached(client, listener_exchanges, operator):
    # Arrange
    listener_exchanges[EXCHANGE] = _body(202)
    # Act
    response = client.get(ADDRESS)
    # Assert
    assert "no-store" in response.headers["Cache-Control"]


def test_someone_without_control_is_refused_before_the_listener_is_asked(
    client, listener_requests, env_save_restore
):
    # Arrange
    env_save_restore.set(IDENTITY_ENV, "visitor")
    env_save_restore.set(OPERATORS_ENV, "alice")
    # Act
    response = client.get(ADDRESS)
    # Assert
    assert (response.status_code, listener_requests) == (403, [])


def test_another_signed_in_user_is_refused_by_the_gate(
    listener_requests, env_save_restore
):
    # Arrange
    env_save_restore.set(OPERATORS_ENV, "alice")
    request = RequestFactory().get(ADDRESS)
    request.user = SimpleNamespace(
        username="newcomer", is_authenticated=True, is_active=True
    )
    match = resolve(ADDRESS, urlconf=urls)
    # Act
    response = match.func(request, *match.args, **match.kwargs)
    # Assert
    assert (response.status_code, listener_requests) == (403, [])


def test_an_unknown_exchange_ends_without_a_result(
    client, listener_exchanges, operator
):
    # Arrange
    listener_exchanges.clear()
    # Act
    response = client.get(ADDRESS)
    # Assert
    assert (
        response.status_code,
        response.json()["state"],
        response.json()["final"],
    ) == (404, "lost", True)


def test_something_else_than_an_exchange_id_is_not_sent_to_the_listener(
    client, listener_requests, operator
):
    # Arrange
    address = "/alpha/exchanges/not-an-exchange"
    # Act
    response = client.get(address)
    # Assert
    assert (response.status_code, listener_requests) == (404, [])


def test_an_unreachable_listener_is_not_a_result(
    client, unreachable_listener, operator
):
    # Arrange
    address = ADDRESS
    # Act
    response = client.get(address)
    # Assert
    assert (
        response.status_code,
        response.json()["state"],
        response.json()["final"],
    ) == (502, "unavailable", False)
