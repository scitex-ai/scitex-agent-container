"""What the running process of an agent was started with.

The spec says what the next start takes. ``sac agents restart --engine`` can
have started something else, so an agent whose spec names Claude may run on
Codex. The birth record of the process has the truth.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Mapping

import scitex_logging as slogging

from ._rule import Decision, Verdict

logger = slogging.getLogger(__name__)


@dataclass(frozen=True)
class Running:
    """``token_file`` is set for a Claude account with a one-year token only."""

    harness: str
    engine: str
    token_file: str = ""
    #: Its name as the choice of a start gives it: "work" or "openai:work".
    account: str = ""

    @property
    def on_codex(self) -> bool:
        return self.harness == "codex"


def running_from_birth(snapshot: Mapping[str, Any] | None) -> Running | None:
    """Read a birth record; ``None`` when there is none."""
    from .._account.claude_tokens import login_token_file
    from .._lifecycle._runtime_identity import _is_claude_harness
    from ..config._harness_lookup import canonical_harness

    if not snapshot:
        return None
    claude = snapshot.get("claude") or {}
    own_login = _is_claude_harness(snapshot) and not claude.get("provider")
    harness = canonical_harness(str(snapshot.get("harness") or "")) or ""
    login = login_token_file(SimpleNamespace(**claude)) if own_login else None
    token_file = str(login or "")
    account = Path(token_file).parent.name if token_file else ""
    if harness == "codex":
        account = str(snapshot.get("subscription_account") or "")
    return Running(harness, str(snapshot.get("engine_key") or ""), token_file, account)


def read_running(config: Any) -> Running | None:
    """The running process of the agent ``config.name``; raises when unreadable."""
    from .._lifecycle._runtime_identity import (
        _birth_snapshot,
        resolve_bound_birth_records,
    )
    from .._state.registry import Registry
    from .._state.state_store import _resolve_host, list_active_instances

    births = resolve_bound_birth_records(
        [{**(Registry().get(config.name) or {}), "name": config.name}],
        active_instances=list_active_instances(host=None),
        local_host=_resolve_host(None),
    )
    return running_from_birth(_birth_snapshot(births.get(config.name)))


def real_running(
    config: Any, *, read: Callable[[Any], Running | None] = read_running
) -> Running | None:
    """The running process of ``config``; ``None`` when it is not known."""
    # stx-allow: fallback (reason: without the record the pass judges the spec, as it always did. The warning goes to this module's logger on stderr, the systemd journal for a timer run.)
    try:
        return read(config)
    except Exception as exc:
        logger.warning(
            "%s: cannot read what it was started with (%s: %s); sac goes by its spec",
            config.name,
            type(exc).__name__,
            exc,
        )
        return None


def as_running(config: Any, running: Running | None) -> Any:
    """``config`` with the engine that runs; ``config`` itself when it is that."""
    from ..config._engine_types import apply_engine

    if running is None or running.engine == getattr(config, "engine_key", ""):
        return config
    engine = (getattr(config, "engines", None) or {}).get(running.engine)
    if engine is None:
        return config
    now = deepcopy(config)
    apply_engine(now, engine)
    return now


def own_limit(
    name: str, seen: Decision, running: Running | None, pane: str | None
) -> Decision:
    """``seen``, unless the limit on a Codex screen is one of Claude.

    A conversation that came from Claude Code shows Claude's old limit message
    again. It says nothing about the GPT account.
    """
    from ..runtimes.prompts import codex_blocking_modal

    if running is None or not running.on_codex:
        return seen
    if seen.verdict not in (Verdict.WAITING, Verdict.RESET_UNKNOWN, Verdict.RESUME):
        return seen
    if codex_blocking_modal(pane or "") in ("codex-usage-limit", "codex-rate-limit"):
        return seen
    return Decision(
        Verdict.NOT_LIMITED,
        "limit-of-claude",
        f"{name} runs on Codex and shows a limit from its time on Claude",
    )


__all__ = [
    "Running",
    "as_running",
    "own_limit",
    "read_running",
    "real_running",
    "running_from_birth",
]
