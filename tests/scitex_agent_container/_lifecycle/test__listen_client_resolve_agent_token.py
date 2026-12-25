"""Every in-container client of ``sac listen`` presents the agent's own token.

Each client takes an ``opener`` seam (``urllib.request.urlopen``-shaped); a
hand-rolled opener keeps the real ``urllib.request.Request`` it was handed.
"""

from __future__ import annotations

import io
import json
import logging
import os
from urllib.error import HTTPError, URLError

import pytest

from scitex_agent_container._lifecycle import (
    _host_exec_client,
    _in_sif_http_client,
    _restart_client,
    _spawn_client,
)
from scitex_agent_container._listen.agent_tokens import AGENT_TOKEN_ENV

# urllib normalises header names with str.capitalize().
_HEADER_KEY = "X-sac-agent-token"
_VALUE = "own-value-of-worker"
_AT = {"base_url": "http://127.0.0.1:1", "bearer": "host-key"}

_CLIENTS = {
    "start": lambda **kw: _spawn_client.request_spawn("worker", **_AT, **kw),
    "restart": lambda **kw: _restart_client.request_restart("worker", **_AT, **kw),
    "delete": lambda **kw: _in_sif_http_client.host_listen_call(
        "DELETE", "/agents/worker", **_AT, **kw
    ),
    "tail": lambda **kw: _in_sif_http_client.host_listen_call(
        "GET", "/agents/worker/tail", **_AT, **kw
    ),
    "host_exec": lambda **kw: _host_exec_client.request_host_exec(["true"], **_AT, **kw),
}
_MODULES = (_host_exec_client, _in_sif_http_client, _restart_client, _spawn_client)


class _Response:
    status = 200

    def read(self) -> bytes:
        return json.dumps({"returncode": 0}).encode("utf-8")

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *_a) -> None:  # noqa: ANN002
        return None


@pytest.fixture
def own_token():
    """``own_token(value)`` sets the container's token; ``None`` removes it."""
    before = os.environ.get(AGENT_TOKEN_ENV)

    def put(value):
        os.environ.pop(AGENT_TOKEN_ENV, None)
        if value is not None:
            os.environ[AGENT_TOKEN_ENV] = value

    yield put
    put(before)


@pytest.fixture
def log_text():
    """Everything the clients log, as one text."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    loggers = [logging.getLogger(module.__name__) for module in _MODULES]
    for logger in loggers:
        logger.addHandler(handler)
    yield stream.getvalue
    for logger in loggers:
        logger.removeHandler(handler)


def _sent_header(client):
    requests = []

    def opener(req, timeout=None):
        requests.append(req)
        return _Response()

    _CLIENTS[client](opener=opener)
    return requests[0].get_header(_HEADER_KEY)


@pytest.mark.parametrize("client", _CLIENTS)
def test_request_carries_the_token_of_the_container(own_token, client) -> None:
    # Arrange
    own_token(_VALUE)
    # Act
    sent = _sent_header(client)
    # Assert
    assert sent == _VALUE


@pytest.mark.parametrize("client", _CLIENTS)
def test_request_of_an_agent_without_a_token_has_no_such_header(
    own_token, client
) -> None:
    # Arrange
    own_token(None)
    # Act
    sent = _sent_header(client)
    # Assert
    assert sent is None


def _refused(req, timeout=None):
    raise HTTPError(req.full_url, 403, "sorry", {}, io.BytesIO(b'{"error": "sorry"}'))


def _unreachable(req, timeout=None):
    raise URLError("sorry")


def _all_text_of(client, opener, log_text):
    """The answer or the error with its causes, plus the log."""
    try:
        text = repr(_CLIENTS[client](opener=opener))
    except Exception as exc:
        text = f"{exc!s} {exc!r} {exc.__cause__!r} {vars(exc)!r}"
    return text + log_text()


@pytest.mark.parametrize("opener", [_refused, _unreachable])
@pytest.mark.parametrize("client", _CLIENTS)
def test_failed_request_names_the_token_neither_in_error_nor_log(
    own_token, log_text, client, opener
) -> None:
    # Arrange
    own_token(_VALUE)
    # Act
    text = _all_text_of(client, opener, log_text)
    # Assert
    assert ("sorry" in text, _VALUE in text) == (True, False)


@pytest.mark.parametrize("client", _CLIENTS)
def test_unusable_token_value_is_refused_without_quoting_it(
    own_token, log_text, client
) -> None:
    # Arrange
    own_token(f"{_VALUE}\nmore")
    # Act
    text = _all_text_of(client, None, log_text)
    # Assert
    assert (AGENT_TOKEN_ENV in text, _VALUE in text) == (True, False)
