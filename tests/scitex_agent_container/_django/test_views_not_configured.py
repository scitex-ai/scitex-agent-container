"""A mounted app with no listener URL configured is a STATE, not a server error.

When ``SCITEX_AGENT_CONTAINER_API_URL`` is unset and nothing answers at the
built-in default address, the fleet API answers 200 with
``state="not_configured"`` and the page says so (no Retry, no polling). A
listener that IS configured but down still answers 502. Real sockets only (a
closed port), no mocks. Each test has AAA markers and a single assertion.
"""

from __future__ import annotations

import json
import socket

import pytest

from scitex_agent_container._django._constants import DEFAULT_API_URL
from scitex_agent_container._django._remote import (
    NOT_CONFIGURED_MESSAGE,
    FleetNotConfiguredError,
    FleetUnavailableError,
    RemoteFleet,
    safe_error_message,
)

CLOSED_URL = "http://127.0.0.1:1"


def _default_listener_answers() -> bool:
    host, port = DEFAULT_API_URL.rsplit("//", 1)[1].split(":")
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, int(port))) == 0


@pytest.fixture
def no_listener_configured(env_save_restore):
    """Unset the listener URL and token; refuse to run if a real one answers."""
    if _default_listener_answers():
        pytest.skip("a listener answers at the default address on this host")
    env_save_restore.delete("SCITEX_AGENT_CONTAINER_API_URL")
    env_save_restore.delete("SCITEX_AGENT_CONTAINER_API_TOKEN")
    env_save_restore.delete("SCITEX_AGENT_CONTAINER_API_TOKEN_FILE")
    yield


def test_default_url_fleet_is_marked_unconfigured(env_save_restore):
    # Arrange
    env_save_restore.delete("SCITEX_AGENT_CONTAINER_API_URL")
    # Act
    fleet = RemoteFleet.from_environment()
    # Assert
    assert fleet.configured is False


def test_explicit_url_fleet_is_marked_configured(env_save_restore):
    # Arrange
    env_save_restore.set("SCITEX_AGENT_CONTAINER_API_URL", CLOSED_URL)
    # Act
    fleet = RemoteFleet.from_environment()
    # Assert
    assert fleet.configured is True


def test_refused_unconfigured_listener_raises_not_configured():
    # Arrange
    fleet = RemoteFleet(CLOSED_URL, "", configured=False)
    # Act
    try:
        fleet.list_all()
        raised = None
    except FleetUnavailableError as exc:
        raised = exc
    # Assert
    assert type(raised) is FleetNotConfiguredError


def test_refused_configured_listener_stays_unavailable():
    # Arrange
    fleet = RemoteFleet(CLOSED_URL, "", configured=True)
    # Act
    try:
        fleet.list_all()
        raised = None
    except FleetUnavailableError as exc:
        raised = exc
    # Assert
    assert type(raised) is FleetUnavailableError


def test_not_configured_message_is_browser_safe():
    # Arrange
    exc = FleetNotConfiguredError(CLOSED_URL, "Connection refused")
    # Act
    message = safe_error_message(exc)
    # Assert
    assert message == NOT_CONFIGURED_MESSAGE


def test_fleet_api_answers_200_when_not_configured(client, no_listener_configured):
    # Arrange
    path = "/api/fleet"
    # Act
    response = client.get(path)
    # Assert
    assert response.status_code == 200


def test_fleet_api_reports_not_configured_state(client, no_listener_configured):
    # Arrange
    path = "/api/fleet"
    # Act
    data = json.loads(client.get(path).content)
    # Assert
    assert data == {
        "ok": False,
        "state": "not_configured",
        "error": NOT_CONFIGURED_MESSAGE,
    }


def test_fleet_page_renders_not_configured_state(client, no_listener_configured):
    # Arrange
    client.get("/api/fleet")  # records the not-configured state for this identity
    # Act
    html = client.get("/").content.decode()
    # Assert
    assert 'data-role="fleet-not-configured"' in html


def test_configured_but_down_listener_still_answers_502(client, env_save_restore):
    # Arrange
    env_save_restore.set("SCITEX_AGENT_CONTAINER_API_URL", CLOSED_URL)
    # Act
    response = client.get("/api/fleet")
    # Assert
    assert response.status_code == 502
