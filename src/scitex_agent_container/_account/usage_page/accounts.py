"""Ask each vendor what is left on each account. Logins are read, never changed.

Every answer becomes a plain row. ``None`` in a row means "the vendor did not
say"; it is never turned into zero or "none". A vendor that does not answer now
keeps its last answer, with the time of that answer.
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import scitex_logging as slogging

from .files import epoch, iso, write_file
from .plans import FIELDS as PLAN_FIELDS
from .plans import claude_plan, codex_plan

logger = slogging.getLogger(__name__)

WEEK = 7 * 86400
TIMEOUT = 15
MODELS_URL = "https://api.anthropic.com/v1/models?limit=100"
#: Errors that say something about the key itself, not about the connection.
_REFUSED = re.compile(r"authentication-refused|http-4(?!08|29)\d\d")


def collect(
    *, home: Path, state: Path, now: float, max_age_days: float, env=None, opener=None
):
    """Return ``(accounts, api_keys, logins)``.

    ``logins`` holds the secret values that were read, only so that the caller
    can refuse a page that contains one of them.
    """
    from ..provider_usage_inventory import discover

    oldest = now - max_age_days * 86400
    logins: set[str] = set()
    keys = discover([], env=env)
    logins.update(key.secret for key in keys)
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [
            pool.submit(_claude_row, name, path, now, opener)
            for name, path in _claude_logins(home, oldest, logins)
        ]
        jobs += [
            pool.submit(_codex_row, name, path, now, opener)
            for name, path in _codex_logins(home, oldest, logins)
        ]
        key_jobs = [pool.submit(_key_row, key, now, opener) for key in keys]
        rows = [job.result() for job in jobs]
        key_rows = [job.result() for job in key_jobs]
    last = _Last(state / "last.json")
    rows = [last.account(row) for row in rows]
    key_rows = [last.key(row) for row in key_rows]
    last.save()
    return rows, key_rows, logins


# --- Claude ----------------------------------------------------------------------


def _claude_logins(home, oldest, logins):
    from ..._state.account_store import _store_path, list_accounts
    from ..token_refresh import _read_tokens_at

    store = _store_path(None, home)
    for account in list_accounts(home=home):
        path = store / account["name"] / ".credentials.json"
        access, refresh, _client, expires = _read_tokens_at(path)
        logins.update(value for value in (access, refresh) if value)
        if expires is not None and expires / 1000 < oldest:
            continue
        yield account["name"], path


def _claude_row(name, path, now, opener):
    from ..._state.account_store import read_account_plan
    from ..claude_usage import fetch_usage_for_credentials

    got = fetch_usage_for_credentials(path, opener=opener, allow_refresh=False)
    plan = read_account_plan(name, store_dir=path.parent.parent)
    row = _row("Claude", name, plan["plan_label"] or plan["rate_limit_tier"])
    row.update(claude_plan(path, now=now, timeout=TIMEOUT, opener=opener))
    row["error"] = _claude_error(got.get("error"))
    if row["error"]:
        return row
    used = got.get("used_pct_7d_precise")
    row["used_pct"] = got.get("used_pct_7d") if used is None else used
    row["resets_at"] = got.get("reset_at_7d")
    row["used_pct_5h"] = got.get("used_pct_5h")
    row["model_limits"] = got.get("model_limits")
    row["credit"] = _claude_credit(got.get("extra_usage"))
    row["gift"] = got.get("promo_credits")
    row["asked_at"] = got.get("fetched_at") or iso(now)
    row["models"] = _claude_models(path, opener)
    if row["used_pct"] is None:
        row["error"] = "no-weekly-limit"
    return row


def _claude_error(message):
    if not message:
        return None
    status = re.search(r"HTTP (\d{3})", message)
    if status:
        return f"http-{status[1]}"
    if "expired" in message:
        return "login-expired"
    return "no-login" if message.startswith("No access token") else "no-answer"


def _claude_credit(extra):
    """Is there extra credit that can be used now?"""
    if not isinstance(extra, dict):
        return None
    return extra.get("is_enabled") is True and extra.get("disabled_reason") is None


def _claude_models(path, opener):
    from ..token_refresh import _USAGE_BETA_HEADER, _read_tokens_at

    request = urllib.request.Request(
        MODELS_URL,
        headers={
            "Authorization": f"Bearer {_read_tokens_at(path)[0]}",
            "anthropic-beta": _USAGE_BETA_HEADER,
            "anthropic-version": "2023-06-01",
        },
    )
    # stx-allow: fallback (reason: without the list of models the last known list is shown)
    try:
        with (opener or urllib.request.urlopen)(request, timeout=TIMEOUT) as answer:
            return [item["id"] for item in json.loads(answer.read())["data"]]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("Claude did not list its models: %s", type(exc).__name__)
        return None


# --- Codex and paid API keys -------------------------------------------------------


def _codex_logins(home, oldest, logins):
    from ..codex_account import (
        CodexAccountSyncError,
        _gateway_auth_paths,
        _read_metadata_at,
    )

    try:
        paths = _gateway_auth_paths(home)
    except (OSError, CodexAccountSyncError) as exc:
        logger.warning("Codex accounts cannot be read: %s", type(exc).__name__)
        return
    for path in paths:
        if not path.is_file():
            continue
        logins.update(_secrets(path))
        refreshed = epoch(_read_metadata_at(path).get("last_refresh"))
        if refreshed is not None and refreshed < oldest:
            continue
        yield "active" if path.parent.name == ".codex" else path.parent.name, path


def _secrets(path):
    """Every text in a Codex login file that must not leave it."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if not isinstance(data, dict):
        return set()
    tokens = data.get("tokens")
    held = tokens.values() if isinstance(tokens, dict) else ()
    return {v for v in (data.get("OPENAI_API_KEY"), *held) if isinstance(v, str) and v}


def _fetch(target, now, opener):
    from ..provider_usage_http import fetch

    asked = datetime.fromtimestamp(now, timezone.utc)
    return fetch(target, time.monotonic() + TIMEOUT, opener=opener, now=asked)


def _codex_row(name, path, now, opener):
    from ..provider_usage_inventory import UsageTarget

    got = _fetch(UsageTarget("openai", name, [name], auth_path=path), now, opener)
    row = _row("Codex", name, (got.get("plan") or "").capitalize() or None)
    row.update(codex_plan(path, now=now, timeout=TIMEOUT, opener=opener))
    row["error"] = got.get("error")
    if row["error"]:
        return row
    for window in got["windows"]:
        if (window["duration_seconds"] or 0) >= WEEK:
            row["used_pct"], row["resets_at"] = window["used"], window["resetAt"]
        else:
            row["used_pct_5h"] = window["used"]
    row["credit"], row["gift"] = got.get("has_credits"), got.get("has_promo")
    row["asked_at"] = got["fetchedAt"]
    if row["used_pct"] is None:
        row["error"] = "no-weekly-limit"
    return row


def _key_row(target, now, opener):
    got = _fetch(target, now, opener)
    error = got.get("error")
    usable = got.get("usage_state") == "known" or None
    if usable is None and _REFUSED.fullmatch(error or ""):
        usable = False
    month = next((w for w in got.get("windows", []) if w["name"] == "monthly"), {})
    return {
        "vendor": target.provider,
        "name": target.name,
        "usable": usable,
        "month_left_pct": month.get("remaining"),
        "month_resets_at": month.get("resetAt"),
        "asked_at": None if usable is None else iso(now),
        "error": error,
    }


_USAGE_FIELDS = (
    *("used_pct", "resets_at", "used_pct_5h", "model_limits"),
    *("credit", "gift", "asked_at"),
)


def _row(vendor, name, plan):
    return {
        "vendor": vendor,
        "name": name,
        "plan": plan,
        **dict.fromkeys((*_USAGE_FIELDS, "models", "error")),
        **dict.fromkeys(PLAN_FIELDS),
    }


# --- the last answer -----------------------------------------------------------------


class _Last:
    """The last answer of each account and key."""

    def __init__(self, path: Path):
        self.path = path
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self.rows = data if isinstance(data, dict) else {}

    def account(self, row):
        """Fill each part that got no answer now with the last one."""
        key = f"{row['vendor']}:{row['name']}"
        old = self.rows.get(key) or {}
        # Credit and gift also stand alone: an older sac that shares the usage cache
        # writes answers without them.
        alone = (("plan",), ("models",), ("credit",), ("gift",))
        for part in (_USAGE_FIELDS, PLAN_FIELDS, *alone):
            if row[part[0]] is None:
                row = {**row, **{field: old.get(field) for field in part}}
        self.rows[key] = row
        return row

    def key(self, row):
        key = f"key:{row['vendor']}:{row['name']}"
        old = self.rows.get(key)
        if row["usable"] is None:
            return {**row, **old, "error": row["error"]} if old else row
        self.rows[key] = row
        return row

    def save(self):
        write_file(self.path, json.dumps(self.rows, ensure_ascii=False, indent=1))


__all__ = ["collect"]
