"""Several Codex accounts: take the one whose quota should be used first.

``subscription.account: openai:*`` stands for every account in sac's store
(``accounts/openai/<name>/auth.json``). The numbers come from the read-only
usage reader of :mod:`.provider_usage_http`, which renews no login.
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, NamedTuple

from .codex_account import _openai_store_root
from .provider_usage_http import fetch
from .provider_usage_inventory import UsageTarget
from .quota_pace import rank

ANY_ACCOUNT = "openai:*"
_BUDGET_S = 15


def stored_logins(home: Path | None = None) -> list[Path]:
    return sorted(_openai_store_root(home).glob("*/auth.json"))


class Quota(NamedTuple):
    """The fuller quota window of one account, or why it is not known."""

    percent: float | None
    why: str = ""
    hours: float | None = None


def read_quota(auth_file: Path) -> Quota:
    """Ask OpenAI how full the fuller quota window is and when it resets."""
    target = UsageTarget(
        "openai", auth_file.parent.name, [], auth_path=auth_file.resolve()
    )
    answer: dict[str, Any] = fetch(target, time.monotonic() + _BUDGET_S)
    known = [
        w
        for w in answer.get("windows", [])
        if w["state"] == "known" and w["used"] is not None
    ]
    if not known:
        return Quota(None, str(answer.get("error") or "no quota in the answer"))
    fullest = max(known, key=lambda w: w["used"])
    return Quota(fullest["used"], "", _hours_until(fullest.get("resetAt")))


def _hours_until(moment: str | None) -> float | None:
    if not moment:
        return None
    seconds = datetime.fromisoformat(moment).timestamp() - time.time()
    return max(0.0, seconds) / 3600


def pick_codex_account(
    home: Path | None = None,
    *,
    ask: Callable[[Path], Quota] = read_quota,
    spent: str = "",
) -> tuple[str, str]:
    """``openai:<name>`` of the account to use, and a summary of all.

    The order is that of :mod:`.quota_pace`. An account without an answer stays
    in it: its login may only need renewing, which Codex does by itself. When all are
    used up, starting would only fail later, so this raises.

    ``spent`` (``openai:<name>``) is the account of an agent that stands at its
    limit. When that one would be taken again and gives no answer, nothing says
    that it has quota, so this raises too.
    """
    logins = stored_logins(home)
    if not logins:
        raise RuntimeError(
            f"no Codex account under {_openai_store_root(home)}; add one with "
            "`sac accounts add-codex NAME`"
        )
    states = {path.parent.name: ask(path) for path in logins}
    summary = "; ".join(
        f"{name}: not known ({quota.why})"
        if quota.percent is None
        else f"{name}: {quota.percent:g}% used"
        for name, quota in states.items()
    )
    free = {n: q for n, q in states.items() if q.percent is None or q.percent < 100}
    if not free:
        raise RuntimeError(f"no Codex account can run now. {summary}")

    def order(name: str) -> tuple[int, float]:
        quota = free[name]
        used = None if quota.percent is None else quota.percent / 100
        return rank(used, quota.hours)

    name = min(free, key=order)
    if f"openai:{name}" == spent and free[name].percent is None:
        raise RuntimeError(
            f"only {spent} is left, which reached its limit. {summary}"
        )
    return f"openai:{name}", summary


__all__ = ["ANY_ACCOUNT", "pick_codex_account", "read_quota", "stored_logins"]
