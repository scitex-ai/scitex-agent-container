"""Move an idle agent before its Claude account is used up.

:mod:`._account_move` helps an agent that has hit its limit, often in the
middle of a turn. This module moves it shortly before that, while it is idle.
The next start picks the account (:func:`.._account.claude_tokens.best_first`),
so the choice here is made by the same function.

What keeps agents from going back and forth:

* An agent leaves an account with less than :data:`RESERVE` left, and only for
  one that has at least :data:`CLEARLY_MORE` more.
* It moves early at most once in :data:`COOLDOWN_S`.
* One pass sends at most one agent to the same account. The next pass sees what
  that agent uses there.

Only Claude Code agents: the screen of Codex does not show whether somebody has
typed text that is not sent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from .._account.quota_pace import RESERVE
from .._reconcile._budget import Budget, read_history, save_history
from ._account_move import NotQuiet, real_move
from ._outcome import AgentReport
from ._rule import Verdict

#: The other account must have this much more of its quota left.
CLEARLY_MORE = 0.2

COOLDOWN_S = 3 * 3600.0

EARLY_MESSAGE = (
    "Your account was nearly used up, so sac restarted you on another account "
    "while you were idle. Your conversation is the same. Timers, monitors and "
    "other helpers of the old process are gone: start again what you still "
    "need. If nothing is outstanding, say so and stop."
)

#: "⏵⏵ bypass permissions on · 1 shell · ← for agents": the footer counts what
#: still runs in the background, and a restart would end it.
_FOOTER = "bypass permissions"
_COUNTED = re.compile(r"·\s*\d+ [a-z]")
_WAITS_FOR = re.compile(
    r"\b(?:waiting for \d+|\d+ local agents?(?: still)? running)", re.I
)
_LAST_ROWS = 15


@dataclass(frozen=True)
class Running:
    """What the running process was started with."""

    token_file: str
    engine: str


def running_from_birth(snapshot: Mapping[str, Any] | None) -> Running | None:
    """The account in a birth record; ``None`` when it is no Claude account."""
    from .._lifecycle._runtime_identity import _is_claude_harness

    if not snapshot or not _is_claude_harness(snapshot):
        return None
    claude = snapshot.get("claude") or {}
    token_file = str(claude.get("token_file") or "")
    if claude.get("provider") or not token_file:
        return None
    return Running(token_file, str(snapshot.get("engine_key") or ""))


def real_running(config: Any) -> Running | None:
    """Read the birth record of the running process of ``config``."""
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


def why_not_quiet(pane: str | None) -> str | None:
    """Why a restart would disturb the agent on this screen, or ``None``."""
    from ..runtimes._pane_acceptance import refusal_reason
    from ..runtimes._tui_queue import why_not_queueable

    if pane is None:
        return "its screen could not be read"
    reason = refusal_reason(pane) or why_not_queueable(pane)
    if reason:
        return reason
    rows = pane.rstrip().splitlines()[-_LAST_ROWS:]
    footer = [row for row in rows if _FOOTER in row]
    if any(_COUNTED.search(row) for row in footer) or any(map(_WAITS_FOR.search, rows)):
        return "it has background work running"
    return None


def _capture(name: str) -> str | None:
    from ..cli_pkg._auth_status import _agent_of, _capture, _list_tui_sessions

    sessions = [s for s in _list_tui_sessions() if _agent_of(s) == name]
    return _capture(sessions[0]) if sessions else None


def real_early_move(name: str) -> bool | None:
    """Move ``name``; ``None`` when it began to work first and was left alone.

    The checks of a restart take some seconds, so the screen is read once more
    directly before the agent is stopped.
    """

    def still_quiet() -> None:
        why = why_not_quiet(_capture(name))
        if why:
            raise NotQuiet(why)

    try:
        return real_move(name, EARLY_MESSAGE, still_quiet)
    except NotQuiet:
        return None


def _read_states(pattern: Path) -> dict[Path, Any]:
    from .._account.claude_tokens import read_states

    return read_states(pattern)


@dataclass(frozen=True)
class _Plan:
    """The move to make (``target`` is set), or why there is none."""

    reason: str
    detail: str
    target: Path | None = None


class EarlyMoves:
    """The early moves of one pass."""

    def __init__(
        self,
        ledger: Path,
        *,
        now: float,
        budget: Budget | None,
        running: Callable[[Any], Running | None] = real_running,
        states: Callable[[Path], dict[Path, Any]] = _read_states,
        move: Callable[[str], bool | None] = real_early_move,
    ) -> None:
        self._ledger = ledger
        self._now = now
        self._budget = budget
        self._running = running
        self._ask = states
        self._move = move
        self._asked: dict[Path, dict[Path, Any]] = {}
        self._taken: set[Path] = set()

    def handle(
        self,
        config: Any,
        panes: tuple[str | None, str | None],
        *,
        apply: bool,
        noting: Callable[
            [Callable[[str], bool | None]], Callable[[str], bool | None]
        ] = lambda move: move,
    ) -> AgentReport:
        """Move the agent when that is right, and report it either way."""
        name = config.name
        # stx-allow: fallback (reason: an agent that works must keep working when a record or the provider cannot be read. The cause is this agent's report in the output and the JSON of `sac agents resume-rate-limited`.)
        try:
            plan = self._plan(config, panes)
        except Exception as exc:
            plan = _Plan("not-known", f"{type(exc).__name__}: {exc}")
        if plan.target is None:
            return self._keeps(name, plan.reason, plan.detail)
        self._taken.add(plan.target)
        if not apply:
            return AgentReport(name, Verdict.WOULD_MOVE, plan.reason, plan.detail)
        try:
            self._note(name)
        except OSError as exc:
            return self._keeps(name, "not-recorded", f"cannot write its record: {exc}")
        moved = noting(self._move)(name)
        if moved is None:
            self._note(name, undo=True)
            return self._keeps(name, "not-idle", "it began to work before the restart")
        if moved:
            return AgentReport(name, Verdict.MOVED_EARLY, plan.reason, plan.detail)
        return AgentReport(
            name,
            Verdict.FAILED,
            plan.reason,
            f"{plan.detail} — but the restart failed, or the message after it was "
            "not provably submitted",
        )

    @staticmethod
    def _keeps(name: str, reason: str, detail: str) -> AgentReport:
        return AgentReport(
            name, Verdict.KEEPS_ACCOUNT, reason, f"{name} keeps its account: {detail}"
        )

    def _note(self, name: str, *, undo: bool = False) -> None:
        history = read_history(self._ledger).history
        history[name] = [t for t in history.get(name, []) if t != self._now]
        if not undo:
            history[name].append(self._now)
        save_history(self._ledger, history, now=self._now, keep_s=COOLDOWN_S)

    def _plan(self, config: Any, panes: tuple[str | None, str | None]) -> _Plan:
        from .._account.claude_tokens import best_first
        from .._state._claude_token_file import declared_token_file, is_pattern

        name = config.name
        pattern = declared_token_file(config.claude)
        if pattern is None or not is_pattern(pattern):
            return _Plan(
                "one-account", "its spec does not name several Claude accounts"
            )
        refused = self._too_soon(name)
        if refused:
            return refused
        if panes[0] != panes[1]:
            return _Plan("not-idle", "its screen is changing")
        busy = why_not_quiet(panes[1])
        if busy:
            return _Plan("not-idle", busy)

        running = self._running(config)
        if running is None:
            return _Plan("account-not-known", "no record of a Claude account it uses")
        if running.engine != str(getattr(config, "engine_key", "") or ""):
            return _Plan(
                "other-engine",
                f"it runs on engine {running.engine!r}, and a restart would take "
                "the one of its spec",
            )
        if pattern not in self._asked:
            self._asked[pattern] = self._ask(pattern)
        states = self._asked[pattern]
        own = Path(running.token_file).expanduser()
        used = states[own].used if own in states else None
        if used is None:
            return _Plan("quota-not-known", f"no quota known for {own.parent.name}")
        left = 1 - used
        here = f"account {own.parent.name} has {left:.0%} left"
        if left >= RESERVE:
            return _Plan("enough-left", here)
        best = best_first(states)
        if best is None or best == own or states[best].used is None:
            return _Plan("no-better-account", f"{here}, and no other has more")
        there = f"{best.parent.name} has {1 - states[best].used:.0%}"
        if used - states[best].used < CLEARLY_MORE:
            return _Plan(
                "no-better-account", f"{here}; a start would take the best, {there}"
            )
        if best in self._taken:
            return _Plan(
                "one-per-account",
                f"{here}; {there}, but this pass already sends an agent there",
            )
        return _Plan("nearly-used-up", f"{name} is idle; {here}, {there}", best)

    def _too_soon(self, name: str) -> _Plan | None:
        read = read_history(self._ledger)
        if self._budget is None or not read.enforceable:
            return _Plan(
                "record-unreadable",
                read.detail or "the record of restarts cannot be read",
            )
        last = max(read.history.get(name, []), default=None)
        if last is not None and self._now - last < COOLDOWN_S:
            return _Plan(
                "moved-lately",
                f"it moved {(self._now - last) / 60:.0f} min ago; early moves are "
                f"{COOLDOWN_S / 3600:.0f} h apart",
            )
        check = self._budget.check(name, self._now)
        return None if check.allowed else _Plan(check.reason, check.detail)


__all__ = [
    "CLEARLY_MORE",
    "COOLDOWN_S",
    "EARLY_MESSAGE",
    "EarlyMoves",
    "Running",
    "real_early_move",
    "real_running",
    "running_from_birth",
    "why_not_quiet",
]
