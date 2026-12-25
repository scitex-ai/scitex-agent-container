"""The ``sac`` command on the host proves that the operator asks.

Each client takes an ``opener`` seam (``urllib.request.urlopen``-shaped); a
hand-rolled opener keeps the real ``urllib.request.Request`` it was handed.
"""

from __future__ import annotations

import pytest

from scitex_agent_container._lifecycle._listen_client_resolve import _listen_headers
from scitex_agent_container._listen._config import REQUIRE_AGENT_TOKEN_ENV
from scitex_agent_container._listen.agent_tokens import AGENT_TOKEN_ENV
from scitex_agent_container._listen.operator_token import (
    OPERATOR_TOKEN_HEADER,
    ensure_operator_token,
    operator_token_path,
    read_operator_token,
)

from .test__listen_client_resolve_agent_token import (
    _CLIENTS,
    _all_text_of,
    _refused,
    _Response,
    _unreachable,
)

# urllib normalises header names with str.capitalize().
_HEADER_KEY = "X-sac-operator-token"


@pytest.fixture
def host(tmp_path, env_save_restore):
    """A host shell with its own runtime folder and the switch on."""
    env_save_restore.set("SCITEX_AGENT_CONTAINER_RUNTIME_DIR", str(tmp_path))
    env_save_restore.set("SCITEX_AGENT_CONTAINER_CONFIG", str(tmp_path / "none.yaml"))
    env_save_restore.set(REQUIRE_AGENT_TOKEN_ENV, "1")
    for key in (AGENT_TOKEN_ENV, "APPTAINER_CONTAINER", "SINGULARITY_CONTAINER"):
        env_save_restore.delete(key)
    return env_save_restore


@pytest.fixture
def log_text(caplog):
    return lambda: caplog.text


def _sent(client):
    requests = []

    def opener(req, timeout=None):
        requests.append(req)
        return _Response()

    _CLIENTS[client](opener=opener)
    return requests[0].get_header(_HEADER_KEY)


@pytest.mark.parametrize("client", _CLIENTS)
def test_request_from_the_host_carries_the_operator_token(host, client) -> None:
    # Arrange
    value = read_operator_token(ensure_operator_token())
    # Act
    sent = _sent(client)
    # Assert
    assert sent == value


@pytest.mark.parametrize("client", _CLIENTS)
def test_request_without_the_switch_has_no_such_header(host, client) -> None:
    # Arrange
    ensure_operator_token()
    host.set(REQUIRE_AGENT_TOKEN_ENV, "")
    # Act
    sent = _sent(client)
    # Assert
    assert sent is None


@pytest.mark.parametrize("key", [AGENT_TOKEN_ENV, "APPTAINER_CONTAINER"])
def test_request_of_an_agent_never_carries_it(host, key) -> None:
    # Arrange
    ensure_operator_token()
    host.set(key, "something")
    # Act
    sent = _sent("restart")
    # Assert
    assert sent is None


@pytest.mark.parametrize("client", _CLIENTS)
def test_unreadable_token_is_said_and_nothing_is_sent(host, log_text, client) -> None:
    # Arrange
    requests = []
    # Act
    text = _all_text_of(client, lambda *a, **k: requests.append(a), log_text)
    # Assert
    assert (str(operator_token_path()) in text, requests) == (True, [])


@pytest.mark.parametrize("opener", [_refused, _unreachable])
@pytest.mark.parametrize("client", _CLIENTS)
def test_failed_request_names_the_token_neither_in_error_nor_log(
    host, log_text, client, opener
) -> None:
    # Arrange
    value = read_operator_token(ensure_operator_token())
    # Act
    text = _all_text_of(client, opener, log_text)
    # Assert
    assert ("sorry" in text, value in text) == (True, False)


def test_token_is_not_sent_to_another_host(host) -> None:
    # Arrange
    ensure_operator_token()
    # Act
    headers = _listen_headers("key", base_url="http://peer.example:7878")
    # Assert
    assert OPERATOR_TOKEN_HEADER not in headers


def test_unusable_host_key_is_refused_without_quoting_it(host) -> None:
    # Arrange
    ensure_operator_token()
    whole_text = "^the host-wide key of sac listen holds no usable value$"
    # Act
    # Assert
    with pytest.raises(ValueError, match=whole_text):
        _listen_headers("secret\nmore")
