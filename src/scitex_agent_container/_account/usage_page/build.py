"""Collect the data of the usage page, and refuse to let a login or address out.

State: two JSON files under sac's runtime folder, ``last.json`` (the last answer
of each vendor) and ``answers.json`` (counted answers). Both are caches of facts
that others keep: the vendors, and the conversation files. ADR-0022 sends sac's
own state to PostgreSQL and rules out SQLite; nothing here is sac's own state.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .. import quota_pace
from .accounts import collect
from .conversations import count_models, default_homes
from .files import epoch, iso, write_file

_FORBIDDEN = {
    "an e-mail address": re.compile(r"[\w.+-]+@[\w-]+\.\w"),
    "a login value": re.compile(
        r"\bBearer\s|\bsk-[A-Za-z0-9]|\beyJ[A-Za-z0-9_-]{10,}", re.IGNORECASE
    ),
}


class UnsafeOutput(RuntimeError):
    """The output would hold an address or a login. Says which kind, not the value."""


def default_state_dir() -> Path:
    from ..._runtime_paths import runtime_base_dir

    return runtime_base_dir() / "usage-page"


def collect_data(
    *,
    state: Path,
    host: str,
    home: Path | None = None,
    homes: list[Path] | None = None,
    labels: dict[str, str] | None = None,
    payments: dict | None = None,
    marks: list[dict] | None = None,
    max_age_days: float = 40,
    now: float | None = None,
    env=None,
    opener=None,
) -> tuple[dict, set[str]]:
    """Return ``(data, logins)``: all that the page shows, and what it must not."""
    home, now, labels = home or Path.home(), now or time.time(), labels or {}
    state.mkdir(parents=True, exist_ok=True)
    rows, keys, logins = collect(
        home=home,
        state=state,
        now=now,
        max_age_days=max_age_days,
        env=env,
        opener=opener,
    )
    used, files = count_models(
        homes or default_homes(home), state / "answers.json", now
    )
    claude = [row["models"] for row in rows if row["models"] is not None]
    accounts = [
        {
            **{key: value for key, value in row.items() if key != "models"},
            "label": labels.get(row["name"], row["name"]),
            "forecast": _forecast(row, now),
        }
        for row in rows
    ]
    data = {
        "generated_at": iso(now),
        "host": labels.get(host, host),
        "accounts": accounts,
        "marks": marks or [],
        "api_keys": keys,
        "models_used": used,
        "conversation_files": files,
        "models_usable": {
            "Claude": sorted({m for models in claude for m in models}, reverse=True)
            if claude
            else None,
            "Codex": _codex_models(home),
        },
        "payments": payments,
    }
    return data, logins


def _forecast(row: dict, now: float) -> dict | None:
    if row["used_pct"] is None:
        return None
    reset = epoch(row["resets_at"])
    hours = None if reset is None else (reset - now) / 3600
    state, value = quota_pace.forecast(row["used_pct"] / 100, hours)
    return {
        "state": state,
        "full_at": iso(now + value * 3600) if state == "runs_out" else None,
        "spare_pct": 100 * value if state == "spare" else None,
    }


def _codex_models(home: Path) -> list[str] | None:
    """The models Codex offers, from the list that Codex itself keeps."""
    try:
        text = (home / ".codex" / "models_cache.json").read_text(encoding="utf-8")
        listed = json.loads(text)["models"]
        return [model["slug"] for model in listed if model.get("visibility") == "list"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def check_output(text: str, logins=()) -> str:
    """Return ``text``, or raise :class:`UnsafeOutput`."""
    for kind, pattern in _FORBIDDEN.items():
        if pattern.search(text):
            raise UnsafeOutput(f"the output would hold {kind}")
    if any(login in text for login in logins):
        raise UnsafeOutput("the output would hold a login value")
    return text


def write_page(out: Path, text: str, logins=()) -> None:
    write_file(out, check_output(text, logins))


__all__ = [
    "UnsafeOutput",
    "check_output",
    "collect_data",
    "default_state_dir",
    "write_page",
]
