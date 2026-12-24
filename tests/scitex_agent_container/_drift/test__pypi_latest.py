"""Tests for the PyPI question, against a real local HTTP server."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Iterator

import pytest

from scitex_agent_container._drift._pypi_latest import (
    NoAnswer,
    Release,
    ask_latest,
    fetch_latest,
)

_PAGES = {
    "/scitex-io/json": json.dumps(
        {
            "info": {"version": "1.3.0"},
            "urls": [
                {"upload_time_iso_8601": "2026-12-23T10:00:05.000000Z"},
                {"upload_time_iso_8601": "2026-12-22T23:59:59.000000Z"},
            ],
        }
    ),
    "/scitex-broken/json": "not json",
}


@pytest.fixture
def index() -> Iterator[ThreadingHTTPServer]:
    """A package index on a free local port that records what it was asked."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.server.asked.append(self.path)
            page = _PAGES.get(self.path)
            status = 503 if "busy" in self.path else 200 if page else 404
            self.send_response(status)
            self.end_headers()
            self.wfile.write((page or "").encode())

        def log_message(self, *args) -> None:
            """Keep the test output quiet."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.asked = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def _ask(server: ThreadingHTTPServer, names: list[str]) -> dict:
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    return ask_latest(names, fetch=lambda n: fetch_latest(n, base_url=base_url))


def test_release_carries_version_and_first_upload_date(index) -> None:
    # Arrange
    names = ["scitex-io"]
    # Act
    answers = _ask(index, names)
    # Assert
    assert answers == {"scitex-io": Release("1.3.0", "2026-12-22")}


def test_each_package_is_asked_once(index) -> None:
    # Arrange
    names = ["scitex-io", "scitex-io", "scitex-io"]
    # Act
    _ask(index, names)
    # Assert
    assert index.asked == ["/scitex-io/json"]


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("scitex-private", "not on PyPI"),
        ("scitex-busy", "PyPI answered HTTP 503"),
    ],
)
def test_http_error_becomes_no_answer(index, name: str, reason: str) -> None:
    # Arrange
    names = [name]
    # Act
    answers = _ask(index, names)
    # Assert
    assert answers == {name: NoAnswer(reason)}


def test_unusable_page_becomes_no_answer(index) -> None:
    # Arrange
    names = ["scitex-broken"]
    # Act
    answers = _ask(index, names)
    # Assert
    assert isinstance(answers["scitex-broken"], NoAnswer)


def test_silent_server_ends_at_the_time_limit() -> None:
    # Arrange
    import socket

    with socket.create_server(("127.0.0.1", 0)) as silent:
        url = f"http://127.0.0.1:{silent.getsockname()[1]}"
        # Act
        answers = ask_latest(
            ["scitex-io"],
            fetch=lambda n: fetch_latest(n, base_url=url, timeout_s=0.2),
        )
    # Assert
    assert "timed out" in answers["scitex-io"].reason
