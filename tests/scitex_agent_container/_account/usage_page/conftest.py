"""A local HTTP server that answers as the vendors do, and invented accounts."""

import json
import os
import threading
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

NOW = datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc).timestamp()
CLAUDE_TOKEN = "claude-login-value-for-tests"
CODEX_TOKEN = "codex-login-value-for-tests"

CLAUDE_USAGE = {
    "five_hour": {"utilization": 12, "resets_at": "2026-03-04T15:00:00+00:00"},
    "seven_day": {
        "utilization": 40,
        "utilization_precise": 40.4,
        "resets_at": "2026-03-07T12:00:00+00:00",
    },
    "extra_usage": {"is_enabled": False, "disabled_reason": "out_of_credits"},
    "promo_credits": None,
    "limits": [
        {"percent": 40, "scope": None},
        {"percent": 9, "percent_precise": 9.4, "scope": {"model": {"display_name": "Big"}}},
    ],
}
CODEX_USAGE = {
    "plan_type": "pro",
    "rate_limit": {
        "primary_window": {
            "used_percent": 3,
            "limit_window_seconds": 604800,
            "reset_at": NOW + 86400,
        },
        "secondary_window": None,
    },
    "credits": {"has_credits": True},
    "promo": None,
}
ACCOUNT_ID = "codex-account-value"
CODEX_PLAN = {
    "accounts": {
        key: {
            "account": {"account_id": ACCOUNT_ID, "name": None},
            "entitlement": {
                "has_active_subscription": True,
                "subscription_plan": "chatgptpro",
                "expires_at": "2026-03-20T06:00:00+00:00",
                "renews_at": "2026-03-20T00:00:00+00:00",
                "cancels_at": "2026-03-20T00:00:00+00:00",
            },
            "last_active_subscription": {"will_renew": False},
        }
        for key in (ACCOUNT_ID, "default")
    }
}
CLAUDE_PLAN = {
    "account": {"uuid": "someone", "email": "person@example.com"},
    "organization": {
        "uuid": "some-organization",
        "billing_type": "stripe_subscription",
        "subscription_status": "active",
    },
}


@pytest.fixture
def vendors():
    """``replies`` maps a path to ``(status, body)``; ``opener`` sends all there."""
    replies = {
        "/api/oauth/usage": (200, CLAUDE_USAGE),
        "/v1/models": (200, {"data": [{"id": "claude-a"}, {"id": "claude-b"}]}),
        "/backend-api/wham/usage": (200, CODEX_USAGE),
        "/backend-api/accounts/check/v4-2023-04-27": (200, CODEX_PLAN),
        "/api/oauth/profile": (200, CLAUDE_PLAN),
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status, payload = replies.get(urlsplit(self.path).path, (404, {}))
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def opener(request, timeout=None):
        url = f"http://127.0.0.1:{server.server_port}{urlsplit(request.full_url).path}"
        local = urllib.request.Request(url, headers=dict(request.headers))
        return direct.open(local, timeout=timeout)

    yield SimpleNamespace(replies=replies, opener=opener)
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


@pytest.fixture
def home(tmp_path):
    """A home folder with one invented Claude and one invented Codex account."""
    elsewhere = os.environ.pop("SCITEX_GENAI_CODEX_HOMES", None)
    root = tmp_path / "home"
    store = root / ".scitex" / "agent-container" / "accounts"
    claude, codex = store / "work-example", store / "openai" / "lab-example"
    for folder in (claude, codex):
        folder.mkdir(parents=True)
    login = {
        "accessToken": CLAUDE_TOKEN,
        "refreshToken": "claude-renewal-value",
        "clientId": "client",
        "expiresAt": 4102444800000,
        "rateLimitTier": "default_claude_max_20x",
    }
    (claude / ".credentials.json").write_text(json.dumps({"claudeAiOauth": login}))
    tokens = {"access_token": CODEX_TOKEN, "account_id": ACCOUNT_ID}
    (codex / "auth.json").write_text(
        json.dumps({"tokens": tokens, "last_refresh": "2026-03-01T00:00:00Z"})
    )
    yield root
    if elsewhere is not None:
        os.environ["SCITEX_GENAI_CODEX_HOMES"] = elsewhere


@pytest.fixture
def state(tmp_path):
    folder = tmp_path / "state"
    folder.mkdir()
    return folder


@pytest.fixture
def now():
    return NOW
