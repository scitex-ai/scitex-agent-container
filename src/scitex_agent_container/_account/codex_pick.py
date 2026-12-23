"""Several Codex accounts: take the one with the most quota left.

``subscription.account: openai:*`` stands for every account in sac's store
(``accounts/openai/<name>/auth.json``). The numbers come from the read-only
usage reader of :mod:`.provider_usage_http`, which renews no login.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

from .codex_account import _openai_store_root
from .provider_usage_http import fetch
from .provider_usage_inventory import UsageTarget

ANY_ACCOUNT = "openai:*"
_BUDGET_S = 15


def stored_logins(home: Path | None = None) -> list[Path]:
    return sorted(_openai_store_root(home).glob("*/auth.json"))


def used_percent(auth_file: Path) -> tuple[float | None, str]:
    """How full the fuller quota window is, or ``None`` and the reason."""
    target = UsageTarget(
        "openai", auth_file.parent.name, [], auth_path=auth_file.resolve()
    )
    answer: dict[str, Any] = fetch(target, time.monotonic() + _BUDGET_S)
    used = [
        w["used"]
        for w in answer.get("windows", [])
        if w["state"] == "known" and w["used"] is not None
    ]
    if used:
        return max(used), ""
    return None, str(answer.get("error") or "no quota in the answer")


def pick_codex_account(
    home: Path | None = None,
    *,
    ask: Callable[[Path], tuple[float | None, str]] = used_percent,
) -> tuple[str, str]:
    """``openai:<name>`` of the freest account, and a summary of all.

    An account without an answer comes after every account with quota left:
    its login may only need renewing, which Codex does by itself. When all are
    used up, starting would only fail later, so this raises.
    """
    logins = stored_logins(home)
    if not logins:
        raise RuntimeError(
            f"no Codex account under {_openai_store_root(home)}; add one with "
            "`sac accounts add-codex NAME`"
        )
    states = {path.parent.name: ask(path) for path in logins}
    summary = "; ".join(
        f"{name}: not known ({why})" if used is None else f"{name}: {used:g}% used"
        for name, (used, why) in states.items()
    )
    free = {n: u for n, (u, _) in states.items() if u is None or u < 100}
    if not free:
        raise RuntimeError(f"no Codex account can run now. {summary}")
    name = min(free, key=lambda n: (free[n] is None, free[n] or 0.0))
    return f"openai:{name}", summary


__all__ = ["ANY_ACCOUNT", "pick_codex_account", "stored_logins", "used_percent"]
