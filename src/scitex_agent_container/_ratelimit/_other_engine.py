"""Go on with Codex while no Claude account can run, and come back.

This needs two permissions: the spec names the engine in
``engine_when_used_up``, and the pass is called with ``--engine-when-used-up``.

There: an agent at its limit, when no account of its own engine can run and one
of the other engine can. sac writes the stay down
(:mod:`.._lifecycle._engine_used_up`) and restarts the agent; the start converts
its conversation.

Back: at the limit of the other engine as soon as an own account is free, or
while the agent is idle, after :data:`STAY_S`, when the Claude account a start
takes has :data:`ENOUGH_LEFT` of its quota. Each change shortens the
conversation a little, so changes must be rare. Where the conversation cannot
come along, nothing changes and the report says why.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import scitex_logging as slogging

from .._lifecycle._engine_used_up import Stay, begin_stay, end_stay, read_stay
from .._lifecycle._history_follow import why_history_stays
from .._reconcile._budget import Budget
from ._account_move import MOVE, NotQuiet, real_move
from ._codex_screen import styled_screen, why_codex_not_quiet
from ._outcome import AgentReport
from ._rule import Decision, Verdict
from ._running import Running, as_running, real_running

logger = slogging.getLogger(__name__)

#: ``Decision.reason`` that asks for a restart on the other engine.
OTHER_ENGINE = "other-engine-free"

STAY_S = 5 * 3600
ENOUGH_LEFT = 0.3

THERE_MESSAGE = (
    "No account of your engine can run now, so sac continues you on another "
    "engine. Your conversation came with you; long tool output may be "
    "shortened. Background shells and subagents of the old process are gone, "
    "and some tools have other names here. Continue the work that was "
    "interrupted; if nothing is outstanding, say so and stop."
)
BACK_MESSAGE = (
    "An account of your own engine can run again, so sac brought you back to "
    "it while you were idle. Your conversation came with you; long tool output "
    "may be shortened. Timers, monitors and other helpers of the old process "
    "are gone: start again what you still need. If nothing is outstanding, say "
    "so and stop."
)

Move = Callable[[str], "bool | None"]


def _runs_on(config: Any, engine: str, running: Callable[[Any], Any]) -> bool:
    now = running(config)
    return now is not None and now.engine == engine


def keeping_stay(
    config: Any,
    engine: str,
    move: Callable[..., bool | None],
    running: Callable[[Any], Running | None] = real_running,
) -> Move:
    """``move`` for the change to a free account of ``engine``.

    An empty ``engine`` is the one of the spec. A restart that names none takes
    the engine of a stay, so the stay ends first when the account belongs to the
    spec, and it needs no name when the account belongs to the stay.
    """
    stay = read_stay(config)
    if stay is not None and engine == stay.engine:
        return move
    if engine:
        return lambda name: move(name, engine=engine)
    if stay is None:
        return move
    return lambda name: _leaving(config, stay, running, lambda: move(name))


def _leaving(
    config: Any,
    stay: Stay,
    running: Callable[[Any], Running | None],
    move: Callable[[], bool | None],
) -> bool | None:
    """End the stay and ``move``; undo when the old process still runs."""
    if not end_stay(config.name):
        return False
    moved = move()
    if not moved and _runs_on(config, stay.engine, running):
        begin_stay(config.name, stay.engine, now=stay.since)
    return moved


def with_conversation(
    config: Any, decision: Decision, running: Running | None
) -> Decision:
    """``decision``, unless that move would leave the conversation behind.

    A move without an engine takes the one of the spec, which can belong to the
    other harness.
    """
    if decision.reason != MOVE or decision.engine or running is None:
        return decision
    if running.on_codex == (config.harness == "codex") or not why_history_stays():
        return decision
    return Decision(
        Verdict.NO_FREE_ACCOUNT,
        "conversation-stays",
        f"{decision.detail}, but its conversation cannot come along: "
        f"{why_history_stays()}",
    )


def _find(other: Any, spent: str = "") -> str:
    """The account the other engine would take; raises when none is free.

    ``spent`` is the account the agent stands at its limit on. It counts only
    when the provider says that it has quota again.
    """
    from .._account.codex_pick import read_quota, stored_logins
    from ._account_move import find_free_account

    account = find_free_account(other, spent) or other.subscription_account
    for login in stored_logins():
        if account == f"openai:{login.parent.name}":
            used = read_quota(login).percent
            if used is not None and used >= 100:
                raise RuntimeError(f"{account} is used up")
            if used is None and account == spent:
                raise RuntimeError(f"{account} reached its limit")
    return account or "of its own login"


def _read_states(pattern: Path) -> dict[Path, Any]:
    from .._account.claude_tokens import read_states

    return read_states(pattern)


class OtherEngine:
    """The engine changes of one pass."""

    def __init__(
        self,
        *,
        now: float,
        budget: Budget | None,
        running: Callable[[Any], Running | None] = real_running,
        find: Callable[[Any, str], str] = _find,
        states: Callable[[Path], dict[Path, Any]] = _read_states,
        screen: Callable[[str], str | None] = styled_screen,
        move: Callable[..., bool | None] = real_move,
    ) -> None:
        self._now = now
        self._budget = budget
        self._running = running
        self._find = find
        self._ask = states
        self._screen = screen
        self._move = move
        self._asked: dict[Path, dict[Path, Any]] = {}
        self._taken: set[Path] = set()

    def when_down(
        self, config: Any, decision: Decision, find: Callable[[Any], Any]
    ) -> Decision:
        """For an agent that a failed move left down: can its own engine run?"""
        # stx-allow: fallback (reason: no own account can run now. The other engine is asked next, and the cause stands in the report of this agent.)
        try:
            find(config)
        except (RuntimeError, OSError, ValueError) as exc:
            none = Decision(
                Verdict.NO_FREE_ACCOUNT,
                "no-account-can-run",
                f"{decision.detail}, and no account of its engine can run: {exc}",
            )
            instead = self.instead(config, none)
            return decision if instead.verdict is Verdict.NO_FREE_ACCOUNT else instead
        return decision

    def instead(
        self, config: Any, decision: Decision, running: Running | None = None
    ) -> Decision:
        """``decision``, or the change to the other engine when that helps.

        ``running`` is what the agent runs on now, at its limit.
        """
        key = getattr(config, "engine_when_used_up", "")
        if not key or decision.verdict is not Verdict.NO_FREE_ACCOUNT:
            return decision
        stays = "" if running and running.on_codex else why_history_stays()
        if stays:
            return Decision(
                decision.verdict,
                decision.reason,
                f"{decision.detail}; engine {key!r} cannot help, because the "
                f"conversation cannot come along: {stays}",
            )
        # stx-allow: fallback (reason: the other engine has no free account either. That is the NO-FREE-ACCOUNT verdict, which this pass reports with both causes.)
        try:
            account = self._find(
                as_running(config, Running("codex", key)),
                running.account if running else "",
            )
        except (RuntimeError, OSError, ValueError) as exc:
            return Decision(
                decision.verdict,
                decision.reason,
                f"{decision.detail}; engine {key!r} cannot help: {exc}",
            )
        return Decision(
            Verdict.RESUME,
            OTHER_ENGINE,
            f"{decision.detail}; engine {key!r} can run on account {account}",
        )

    def go(self, config: Any) -> Move:
        """The restart on the other engine; a failed one leaves no stay."""
        key = config.engine_when_used_up

        def _go(name: str) -> bool | None:
            # stx-allow: fallback (reason: without the note the next start would take the used-up engine, so the agent is not touched. The error goes to this module's logger on stderr, the FAILED report to the output of the pass.)
            try:
                begin_stay(name, key, now=self._now)
            except OSError as exc:
                logger.error("%s: cannot note its engine: %s", name, exc)
                return False
            moved = self._move(name, THERE_MESSAGE)
            # False also means: it runs there, but the message is not proven.
            if not moved and not _runs_on(config, key, self._running):
                end_stay(name)
            return moved

        return _go

    def back(
        self,
        config: Any,
        panes: tuple[str | None, str | None],
        *,
        apply: bool,
        noting: Callable[[Move], Move] = lambda move: move,
    ) -> AgentReport | None:
        """Bring an agent back when that is right; ``None`` = it is not away."""
        stay = read_stay(config)
        if stay is None:
            return None
        name = config.name
        # stx-allow: fallback (reason: an agent that works must keep working when a record or the provider cannot be read. The cause is this agent's report in the output and the JSON of `sac agents resume-rate-limited`.)
        try:
            why, best, detail = self._may_return(config, stay, panes)
        except Exception as exc:
            why, best, detail = "not-known", None, f"{type(exc).__name__}: {exc}"
        if best is None:
            return self._stays(name, stay, why, detail)
        self._taken.add(best)
        if not apply:
            return AgentReport(name, Verdict.WOULD_MOVE, why, detail)
        moved = noting(lambda _: self._bring_back(config, stay))(name)
        if moved is None:
            return self._stays(
                name, stay, "not-idle", "it began to work before the restart"
            )
        if moved:
            return AgentReport(name, Verdict.MOVED_EARLY, why, detail)
        return AgentReport(
            name,
            Verdict.FAILED,
            why,
            f"{detail} — but the restart failed, or the message after it was not "
            "provably submitted",
        )

    def forget_if_down(self, config: Any) -> None:
        """Let an agent without a session start on its own engine again.

        Nothing is stopped here. Whatever starts the agent next would otherwise
        ask the other engine, also when only the own one has quota left.
        """
        stay = read_stay(config)
        if stay is None or self._now - stay.since < STAY_S:
            return
        # stx-allow: fallback (reason: without an answer the stay simply goes on; the next pass asks again.)
        try:
            best, _ = self._own_account(config)
        except (RuntimeError, OSError, ValueError):
            return
        if best is not None:
            end_stay(config.name)

    @staticmethod
    def _stays(name: str, stay: Stay, why: str, detail: str) -> AgentReport:
        return AgentReport(
            name,
            Verdict.KEEPS_ACCOUNT,
            why,
            f"{name} stays on engine {stay.engine!r}: {detail}",
        )

    def _bring_back(self, config: Any, stay: Stay) -> bool | None:
        def still_quiet() -> None:
            why = why_codex_not_quiet(self._screen(config.name))
            if why:
                raise NotQuiet(why)

        def move() -> bool | None:
            try:
                return self._move(config.name, BACK_MESSAGE, still_quiet)
            except NotQuiet:
                return None

        return _leaving(config, stay, self._running, move)

    def _own_account(self, config: Any) -> tuple[Path | None, str]:
        """The Claude account a start takes, when it has enough left."""
        from .._account.claude_tokens import best_first
        from .._state._claude_token_file import declared_token_file

        pattern = declared_token_file(config.claude)
        if pattern is None:
            return None, "its spec names no claude.token_file, so sac cannot ask"
        if pattern not in self._asked:
            self._asked[pattern] = self._ask(pattern)
        states = self._asked[pattern]
        best = best_first(states)
        if best is None or states[best].used is None:
            return None, "no Claude account is known to have quota left"
        left = 1 - states[best].used
        detail = f"account {best.parent.name} has {left:.0%} left"
        return (best if left >= ENOUGH_LEFT else None), detail

    def _may_return(
        self, config: Any, stay: Stay, panes: tuple[str | None, str | None]
    ) -> tuple[str, Path | None, str]:
        """(reason, the account to go to or None, detail)."""
        away = self._now - stay.since
        if away < STAY_S:
            return (
                "went-lately",
                None,
                f"it went there {away / 60:.0f} min ago and stays at least "
                f"{STAY_S / 3600:.0f} h",
            )
        if self._budget is None:
            return "record-unreadable", None, "the record of restarts cannot be read"
        check = self._budget.check(config.name, self._now)
        if not check.allowed:
            return check.reason, None, check.detail
        if not _runs_on(config, stay.engine, self._running):
            return "other-engine", None, "no record says that it runs there"
        stays = why_history_stays()
        if stays:
            return "conversation-stays", None, stays
        if panes[0] != panes[1]:
            return "not-idle", None, "its screen is changing"
        busy = why_codex_not_quiet(self._screen(config.name))
        if busy:
            return "not-idle", None, busy
        best, detail = self._own_account(config)
        if best is None:
            return "not-enough-left", None, detail
        if best in self._taken:
            return (
                "one-per-account",
                None,
                f"{detail}, but this pass already sends an agent there",
            )
        return "own-engine-free", best, f"{config.name} is idle; {detail}"


__all__ = [
    "BACK_MESSAGE",
    "ENOUGH_LEFT",
    "OTHER_ENGINE",
    "STAY_S",
    "THERE_MESSAGE",
    "OtherEngine",
    "keeping_stay",
    "with_conversation",
]
