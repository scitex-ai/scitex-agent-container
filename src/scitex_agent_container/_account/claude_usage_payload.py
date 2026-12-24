"""What the Claude usage answer says, and the guard that keeps logins out of it.

Split from :mod:`.claude_usage`, which sends the request and keeps the cache.
"""

from __future__ import annotations

from typing import Any

# Substrings that must never appear in KEYS of the returned dict.
# These are chosen to catch accidental token field leaks (e.g. "accessToken")
# without false-positiving on legitimate quota metric keys like "used_tokens_5h".
_FORBIDDEN_KEY_SUBSTRINGS: tuple[str, ...] = (
    "sk-ant-",
    "bearer",
    "accesstoken",
    "refreshtoken",
    "clientid",
    "client_id",
    "password",
    "credential",
    "secret",
)

# Substrings that must never appear in VALUES of the returned dict.
_FORBIDDEN_VALUE_SUBSTRINGS: tuple[str, ...] = (
    "sk-ant-",
    "bearer ",
)


def _coerce_utilization_pct(value: Any) -> float | None:
    """Clamp a utilization value to [0, 100]; return None for non-numeric input."""
    if isinstance(value, bool):
        # bools are ints in Python — explicitly reject so True doesn't become 1.0%.
        return None
    if not isinstance(value, (int, float)):
        return None
    pct = float(value)
    if pct < 0:
        pct = 0.0
    elif pct > 100:
        pct = 100.0
    return round(pct, 2)


def _parse_windows(payload: dict[str, Any]) -> dict[str, Any]:
    """Extract 5h and 7d utilization + reset timestamps from the API payload.

    Expected payload shape (new in 2026-Q2)::

        {"five_hour": {"utilization": 23, "resets_at": "<iso>"},
         "seven_day": {"utilization": 7,  "resets_at": "<iso>"}}

    The endpoint reports a 0-100 percentage directly, so the legacy
    token-count math (``used / limit * 100``) is gone — we surface the
    server-provided percentage as ``used_pct_5h`` / ``used_pct_7d`` and
    leave the legacy ``used_tokens_*`` / ``limit_tokens_*`` keys as
    ``None`` for back-compat with consumers that destructure them.
    """
    out: dict[str, Any] = {}
    if not isinstance(payload, dict):
        return out

    mapping = (("five_hour", "5h"), ("seven_day", "7d"))
    for src_key, suffix in mapping:
        window = payload.get(src_key)
        if not isinstance(window, dict):
            continue
        out[f"used_pct_{suffix}"] = _coerce_utilization_pct(window.get("utilization"))
        resets_at = window.get("resets_at")
        out[f"reset_at_{suffix}"] = resets_at if isinstance(resets_at, str) else None
    return out


def _parse_details(payload: dict[str, Any]) -> dict[str, Any]:
    """Extract extra credit, gift credit and per-model weekly limits.

    ``None`` means the vendor did not send the field, so a reader can tell
    "unknown" from "none". ``used_pct_7d`` stays the rounded number other
    readers know; the finer one has its own key.
    """
    week = payload.get("seven_day")
    extra = payload.get("extra_usage")
    limits = payload.get("limits")
    return {
        "used_pct_7d_precise": _coerce_utilization_pct(
            week.get("utilization_precise") if isinstance(week, dict) else None
        ),
        "extra_usage": {
            "is_enabled": extra.get("is_enabled") is True,
            "disabled_reason": _text(extra.get("disabled_reason")),
        }
        if isinstance(extra, dict)
        else None,
        "promo_credits": bool(payload["promo_credits"])
        if "promo_credits" in payload
        else None,
        "model_limits": _model_limits(limits) if isinstance(limits, list) else None,
    }


def _model_limits(limits: list[Any]) -> list[dict[str, Any]]:
    """The weekly limits that hold for one model only."""
    out = []
    for item in limits:
        scope = item.get("scope") if isinstance(item, dict) else None
        model = scope.get("model") if isinstance(scope, dict) else None
        name = _text(model.get("display_name")) if isinstance(model, dict) else None
        if name is None:
            continue
        used = _coerce_utilization_pct(item.get("percent_precise"))
        if used is None:
            used = _coerce_utilization_pct(item.get("percent"))
        out.append(
            {"model": name, "used_pct": used, "reset_at": _text(item.get("resets_at"))}
        )
    return out


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _check_no_token_leak(result: dict[str, Any]) -> None:
    """Raise RuntimeError if any key/value looks like a token or secret."""
    for key, value in result.items():
        key_l = key.lower()
        for needle in _FORBIDDEN_KEY_SUBSTRINGS:
            if needle in key_l:
                raise RuntimeError(f"claude_usage: forbidden key detected: {key!r}")
        if value is None or isinstance(value, bool):
            continue
        val_l = str(value).lower()
        for needle in _FORBIDDEN_VALUE_SUBSTRINGS:
            if needle in val_l:
                raise RuntimeError(f"claude_usage: forbidden value under key {key!r}")
