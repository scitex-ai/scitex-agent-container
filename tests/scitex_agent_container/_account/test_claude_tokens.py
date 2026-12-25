"""Tests for the store of long-lived Claude tokens and the choice among them."""

from __future__ import annotations

import stat
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from scitex_agent_container._account.claude_tokens import (
    TokenState,
    ask_state,
    describe,
    pick_token_file,
    save_token,
    token_path,
)

TOKEN = "sk-ant-oat01-example"


@pytest.fixture
def anthropic():
    """A local server; set ``status`` and ``headers`` of its next answers."""

    class Handler(BaseHTTPRequestHandler):
        status = 200
        headers_out: dict[str, str] = {}

        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            self.send_response(self.status)
            for key, value in self.headers_out.items():
                self.send_header(key, value)
            self.send_header("content-length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Handler.url = f"http://127.0.0.1:{server.server_port}/"
    yield Handler
    server.shutdown()
    server.server_close()


@pytest.fixture
def three_accounts(tmp_path: Path) -> Path:
    for name in ("full", "half", "low"):
        save_token(name, f"{TOKEN}-{name}", tmp_path)
    return tmp_path / "*" / "token"


def test_a_saved_token_is_private(tmp_path: Path):
    # Arrange
    # Act
    path = save_token("work", TOKEN, tmp_path)
    # Assert
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_something_else_than_a_token_is_refused(tmp_path: Path):
    # Arrange
    text = "sk-ant-api03-key"
    # Act
    # Assert
    with pytest.raises(ValueError, match="setup-token"):
        save_token("work", text, tmp_path)


def test_an_account_name_cannot_leave_the_store(tmp_path: Path):
    # Arrange
    name = "../other"
    # Act
    # Assert
    with pytest.raises(ValueError, match="account name"):
        token_path(name, tmp_path)


def test_the_quota_comes_from_the_headers(anthropic):
    # Arrange
    anthropic.headers_out = {
        "anthropic-ratelimit-unified-5h-utilization": "0.7",
        "anthropic-ratelimit-unified-7d-utilization": "0.36",
    }
    # Act
    state = ask_state(TOKEN, url=anthropic.url)
    # Assert
    assert (state.usable, state.used) == (True, 0.7)


def test_the_weekly_reset_has_its_own_header(anthropic):
    # Arrange
    anthropic.headers_out = {
        "anthropic-ratelimit-unified-reset": "1000",
        "anthropic-ratelimit-unified-7d-reset": "9000",
    }
    # Act
    state = ask_state(TOKEN, url=anthropic.url)
    # Assert
    assert (state.resets_at, state.resets_7d_at) == (1000.0, 9000.0)


def test_a_header_that_is_no_number_is_not_known(anthropic):
    # Arrange
    anthropic.headers_out = {"anthropic-ratelimit-unified-7d-utilization": "nan"}
    # Act
    state = ask_state(TOKEN, url=anthropic.url)
    # Assert
    assert state.used_7d is None


@pytest.mark.parametrize(
    ("status", "quota", "usable"),
    [
        (401, "", False),
        (403, "", False),
        (429, "rejected", False),
        (429, "", None),
        (529, "", None),
    ],
)
def test_only_a_clear_refusal_makes_an_account_unusable(
    anthropic, status, quota, usable
):
    # Arrange
    anthropic.status = status
    anthropic.headers_out = {"anthropic-ratelimit-unified-status": quota}
    # Act
    state = ask_state(TOKEN, url=anthropic.url)
    # Assert
    assert state.usable is usable


def test_no_connection_is_not_a_refusal():
    # Arrange
    closed = "http://127.0.0.1:9/"
    # Act
    state = ask_state(TOKEN, url=closed)
    # Assert
    assert state.usable is None


def test_the_line_for_people_names_use_and_reset():
    # Arrange
    state = TokenState(True, used_7d=0.36, resets_at=7200.0)
    # Act
    line = describe(state, now=3600.0)
    # Assert
    assert line == "ok, 36% used, resets in 1 h"


def _answers(**states: TokenState):
    return lambda token: states[token.rsplit("-", 1)[1]]


def test_the_account_with_the_most_quota_left_is_taken(three_accounts: Path):
    # Arrange
    ask = _answers(
        full=TokenState(False, used_7d=1.0),
        half=TokenState(True, used_7d=0.5),
        low=TokenState(True, used_7d=0.1),
    )
    # Act
    picked, _ = pick_token_file(three_accounts, ask=ask)
    # Assert
    assert picked.parent.name == "low"


def test_an_account_that_answered_comes_before_a_silent_one(three_accounts: Path):
    # Arrange
    ask = _answers(
        full=TokenState(False),
        half=TokenState(True, used_7d=0.9),
        low=TokenState(None),
    )
    # Act
    picked, _ = pick_token_file(three_accounts, ask=ask)
    # Assert
    assert picked.parent.name == "half"


def test_a_start_is_refused_when_every_account_is_used_up(three_accounts: Path):
    # Arrange
    used_up = TokenState(False, used_7d=1.0)
    # Act
    # Assert
    with pytest.raises(RuntimeError, match="no Claude account can run now"):
        pick_token_file(three_accounts, ask=lambda token: used_up)


def test_a_pattern_without_tokens_names_the_command(tmp_path: Path):
    # Arrange
    pattern = tmp_path / "*" / "token"
    # Act
    # Assert
    with pytest.raises(FileNotFoundError, match="accounts add-token"):
        pick_token_file(pattern)


def test_a_spent_account_without_an_answer_is_not_taken_again(three_accounts: Path):
    # Arrange
    used_up = TokenState(False, used_7d=1.0)
    ask = _answers(full=used_up, half=used_up, low=TokenState(None))
    # Act
    # Assert
    with pytest.raises(RuntimeError, match="only low is left"):
        pick_token_file(three_accounts, ask=ask, spent="low")
