"""What one resume pass reports: one verdict per agent, and an exit status."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ._rule import Verdict

__all__ = ["AgentReport", "PassOutcome"]


@dataclass(frozen=True)
class AgentReport:
    """One agent, one verdict, and WHY — in machine and human form."""

    name: str
    verdict: Verdict
    reason: str
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "verdict": self.verdict.value,
            "reason": self.reason,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class PassOutcome:
    """Everything one pass concluded and did."""

    reports: tuple[AgentReport, ...] = ()
    alarm: Any = None
    heartbeat_ok: bool = False
    applied: bool = False

    def of(self, *verdicts: Verdict) -> tuple[AgentReport, ...]:
        return tuple(r for r in self.reports if r.verdict in verdicts)

    def counts(self) -> dict[str, int]:
        out = {v.value: 0 for v in Verdict}
        for report in self.reports:
            out[report.verdict.value] += 1
        return {k: v for k, v in out.items() if v}

    def exit_code(self) -> int:
        """0 clean · 1 we owed a resume and did not deliver it · 2 we were blind.

        WAITING IS ZERO, and that is the load-bearing line. A wall that has
        not lifted yet is the NORMAL state during a rate limit, not a fault:
        exiting non-zero there would put this unit into a permanent failed
        state for hours at a time, and an alarm that is always on is an alarm
        nobody reads. The pass is doing exactly its job when it holds.

        RESET_UNKNOWN is TWO, with UNREADABLE and BUDGET_UNKNOWN, because all
        three are unresolved readings rather than known-bad outcomes: we saw a
        wall and cannot say when it lifts, or we could not look at all, or we
        cannot read our own memory of what we already did. Each needs a human,
        and none may be logged as a healthy tick.

        The code is not shouted into a void: the ecosystem supervisor's
        ``PeriodicRunner`` persists it per run as ``exit_code`` / ``ok`` in
        ``~/.scitex/dev/runtime/periodic-executions.jsonl``, alongside a
        record for a run it could not START at all. See :mod:`._alarm` for
        why that log, and not this package's own event log, is the reader of
        record.

        SWITCH_UNVERIFIED joins the TWOs for the same reason RESET_UNKNOWN is
        there: we typed three steps into an agent's pane and the pane will not
        say whether the model changed. That is an unresolved reading, not a
        known-bad outcome, and it is the one state of this remedy a human must
        actually look at.

        An agent that keeps its account, or would move before its limit, is a
        ZERO: it works.
        """
        if self.of(
            Verdict.UNREADABLE,
            Verdict.RESET_UNKNOWN,
            Verdict.BUDGET_UNKNOWN,
            Verdict.SWITCH_UNVERIFIED,
        ):
            return 2
        if self.of(
            Verdict.FAILED,
            Verdict.OVER_BUDGET,
            Verdict.COOLING_DOWN,
            Verdict.CAPPED,
            Verdict.WOULD_RESUME,
            Verdict.SWITCH_FAILED,
            Verdict.WOULD_SWITCH,
        ):
            return 1
        return 0
