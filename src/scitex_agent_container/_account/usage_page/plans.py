"""Is the plan of an account running, cancelled, and when does it end?

``plan_state`` is one of

``renews``  the vendor says that the plan goes on; ``plan_renews_at`` is the
            next payment
``ends``    the plan is cancelled; ``plan_ends_at`` is its last moment
``active``  the plan runs, and the vendor does not say whether it is cancelled
``None``    not known

The answers also hold names, addresses and ids. Only the fields above are taken.
"""

from __future__ import annotations

import time
import urllib.request

import scitex_logging as slogging

from ..provider_usage_projection import timestamp
from .files import iso

logger = slogging.getLogger(__name__)

CLAUDE_URL = "https://api.anthropic.com/api/oauth/profile"
CODEX_URL = "https://chatgpt.com/backend-api/accounts/check/v4-2023-04-27"
FIELDS = ("plan_state", "plan_ends_at", "plan_renews_at", "plan_asked_at")


def claude_plan(path, *, now: float, timeout: float, opener=None) -> dict:
    from ..token_refresh import _USAGE_BETA_HEADER, _read_tokens_at

    token = _read_tokens_at(path)[0]
    if not token:
        return _plan(None, now)
    headers = {"Authorization": f"Bearer {token}", "anthropic-beta": _USAGE_BETA_HEADER}
    return _plan(parse_claude(_ask(CLAUDE_URL, headers, timeout, opener)), now)


def codex_plan(path, *, now: float, timeout: float, opener=None) -> dict:
    from ..provider_usage_http import _codex_headers

    headers, _error = _codex_headers(path)
    if headers is None:
        return _plan(None, now)
    answer = _ask(CODEX_URL, headers, timeout, opener)
    return _plan(parse_codex(answer, headers["ChatGPT-Account-Id"]), now)


def parse_claude(answer) -> dict | None:
    """Claude says that a plan is active, never whether it was cancelled."""
    active = _part(answer, "organization").get("subscription_status") == "active"
    return {"plan_state": "active"} if active else None


def parse_codex(answer, account_id: str) -> dict | None:
    accounts = _part(answer, "accounts")
    account = _part(accounts, account_id) or _part(accounts, "default")
    plan = _part(account, "entitlement")
    renews = _part(account, "last_active_subscription").get("will_renew")
    if renews is False:
        ends = timestamp(plan.get("cancels_at")) or timestamp(plan.get("expires_at"))
        return {"plan_state": "ends", "plan_ends_at": ends}
    if renews is True and plan.get("has_active_subscription") is True:
        return {
            "plan_state": "renews",
            "plan_renews_at": timestamp(plan.get("renews_at")),
        }
    return None


def _part(data, key: str) -> dict:
    part = data.get(key) if isinstance(data, dict) else None
    return part if isinstance(part, dict) else {}


def _plan(known: dict | None, now: float) -> dict:
    asked = {"plan_asked_at": iso(now)} if known else {}
    return {**dict.fromkeys(FIELDS), **asked, **(known or {})}


def _ask(url: str, headers: dict, timeout: float, opener):
    from ..provider_usage_http import _NoRedirect, _read_json

    request = urllib.request.Request(
        url,
        headers={
            **headers,
            "Accept": "application/json",
            "User-Agent": "SciTeX-account-usage",
        },
    )
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    # stx-allow: fallback (reason: without an answer the last known plan is shown)
    try:
        with (opener or direct.open)(request, timeout=timeout) as answer:
            return _read_json(answer, time.monotonic() + timeout)
    except (OSError, ValueError) as exc:
        logger.warning("No answer about the plan: %s", type(exc).__name__)
        return None


__all__ = ["FIELDS", "claude_plan", "codex_plan", "parse_claude", "parse_codex"]
