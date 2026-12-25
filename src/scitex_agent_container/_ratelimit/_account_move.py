"""Move an agent whose account is used up to another account.

Waiting for the reset is right while there is only one account. A spec that
names several (``token_file: …/*/token`` or ``subscription.account:
"openai:*"``) may have one with quota left. Its next start picks that one, so
the move is a restart that continues the same conversation, then a message.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import scitex_logging as slogging

from ._limit_age import LimitAge, real_limit_age
from ._rule import Decision, Verdict
from ._running import Running, as_running

logger = slogging.getLogger(__name__)

MOVED_MESSAGE = (
    "Your account reached its usage limit, so sac restarted you on an account "
    "that can run. Your conversation is the same. Background shells and subagents "
    "of the old process are gone: start again what you still need. Then "
    "continue the work that was interrupted; if nothing is outstanding, say "
    "so and stop."
)

#: ``Decision.reason`` that asks for a restart, not only for a message.
MOVE = "other-account-free"

_HELD = (Verdict.WAITING, Verdict.RESET_UNKNOWN)


def names_several_accounts(config: Any) -> bool:
    """The spec lets a start choose between accounts."""
    from .._account.codex_pick import ANY_ACCOUNT
    from .._state._claude_token_file import declared_token_file, is_pattern

    path = declared_token_file(getattr(config, "claude", None))
    if path is not None and is_pattern(path):
        return True
    return getattr(config, "subscription_account", "") == ANY_ACCOUNT


def only_login(config: Any) -> Path | None:
    """The one Claude login of an agent that may go on with another engine.

    ``None`` for a login without a one-year token: nobody can ask it for its
    quota, so sac would never know when to bring the agent back.
    """
    from .._account.claude_tokens import login_token_file
    from .._lifecycle._runtime_identity import _is_claude_harness
    from .._state._claude_token_file import is_pattern

    claude = getattr(config, "claude", None)
    if not getattr(config, "engine_when_used_up", ""):
        return None
    if getattr(claude, "provider", None) or not _is_claude_harness(
        {"harness": getattr(config, "harness", "")}
    ):
        return None
    path = login_token_file(claude)
    return None if path is None or is_pattern(path) else path


def find_free_account(
    config: Any, spent: str = "", *, ask: Callable[[str], Any] | None = None
) -> str | None:
    """The account a restart would take now; ``None`` when there is no choice.

    ``spent`` is the account the agent is on. It counts only when the provider
    says that it has quota again. So does the only login of an agent that may go
    on with another engine: when that login is used up, this raises, as it does
    when all of several are.
    """
    from .._account.claude_tokens import ask_state, pick_token_file
    from .._account.codex_pick import ANY_ACCOUNT, pick_codex_account
    from .._state._claude_token_file import declared_token_file, is_pattern

    path = declared_token_file(getattr(config, "claude", None))
    on_codex = getattr(config, "harness", "") == "codex"
    if path is None or not is_pattern(path):
        path = only_login(config)
        spent = path.parent.name if path is not None else spent
    if path is not None and not on_codex:
        return pick_token_file(path, ask=ask or ask_state, spent=spent)[0].parent.name
    if getattr(config, "subscription_account", "") == ANY_ACCOUNT:
        return pick_codex_account(spent=spent)[0]
    return None


def decide_move(
    config: Any,
    held: Decision,
    find: Callable[[Any], str | None] = find_free_account,
    *,
    woken_before: bool = False,
    age: Callable[[Any], LimitAge] = real_limit_age,
    running: Running | None = None,
) -> Decision | None:
    """What to do about a held agent, or ``None``: it stays held.

    A limit message from before the running session began says nothing about
    the account the agent has now, so it never causes another restart.

    The providers are asked only about an agent that is at its limit. A printed
    time such as "resets 11pm" has no date, so a reset that is far ahead can
    look past. An agent that was woken already and is at its limit again shows
    that; it is moved instead of woken in vain a second time.

    ``running`` is what the process was started with. When that is not what the
    spec names, the accounts of the running engine are asked first, then those
    of the spec. Only Claude Code writes a transcript with limits in it, so a
    Codex agent is not judged by the one from its time on Claude.
    """
    in_vain = woken_before and held.verdict is Verdict.RESUME
    if held.verdict not in _HELD and not in_vain:
        return None
    on_codex = running is not None and running.on_codex
    seen = LimitAge.CURRENT if on_codex else age(config)
    if seen is LimitAge.ANSWERED:
        return Decision(
            Verdict.NOT_LIMITED,
            "limit-before-restart",
            f"{config.name} shows a limit from before its restart and has gone on",
        )
    if seen is LimitAge.UNANSWERED:
        return Decision(
            Verdict.RESUME,
            "restarted-after-limit",
            f"{config.name} was restarted after it hit its limit, and nobody "
            "has told it to go on",
        )
    now = as_running(config, running)
    # stx-allow: fallback (reason: no account can run now, or no login is readable. That is a verdict of its own, which this pass reports and records.)
    try:
        account, engine = _account_and_engine(config, now, find)
    except (RuntimeError, OSError, ValueError) as exc:
        return Decision(
            Verdict.NO_FREE_ACCOUNT,
            "no-free-account",
            f"{config.name} is at its limit and has no account to move to: {exc}. "
            f"{held.detail}",
        )
    if account is None:
        return None
    return Decision(
        Verdict.RESUME,
        MOVE,
        f"{config.name} is at the limit of its account, and "
        + (
            f"that account, {account}, has quota again"
            if running is not None and account == running.account
            else f"account {account} can run"
        ),
        engine,
    )


def _account_and_engine(
    config: Any, now: Any, find: Callable[[Any], str | None]
) -> tuple[str | None, str]:
    """The account to move to, and the engine to name in the restart."""
    if now is config:
        return find(config), ""
    # stx-allow: fallback (reason: no account of the running engine is free. Those of the engine in the spec are asked next, and an error of theirs goes up to the caller.)
    none_free: Exception | None = None
    try:
        account = find(now)
        if account is not None:
            return account, now.engine_key
    except (RuntimeError, OSError, ValueError) as exc:
        none_free = exc
    account = find(config)
    if account is None and none_free is not None:
        raise none_free
    return account, ""


def report_one_account(config: Any, held: Decision) -> Decision | None:
    """The verdict on a held agent that has no other account to move to.

    ``None`` when it is not held. Without this line such an agent stands still
    and nothing says why.
    """
    if held.verdict not in _HELD:
        return None
    return Decision(
        Verdict.ONE_ACCOUNT,
        "one-account",
        f"{config.name} is at the limit of its only account ({held.detail}). Name "
        "several in its spec to let sac move it: claude.token_file "
        "\".../claude-login/*/token\" or subscription.account \"openai:*\"",
    )


class NotQuiet(Exception):
    """The agent began to work before it was stopped; nothing was changed."""


def real_move(
    name: str,
    message: str = MOVED_MESSAGE,
    before_stop: Callable[[], None] | None = None,
    engine: str = "",
) -> bool:
    """Restart ``name`` with its conversation and tell it to go on.

    ``True`` only when the message was proven to be submitted. ``before_stop``
    may raise :class:`NotQuiet`, which passes through.
    """
    from .._delivery._assess import assess_delivery
    from .._delivery._deliver import deliver
    from .._lifecycle._stop import agent_restart

    # stx-allow: fallback (reason: one agent that cannot be restarted must not end the pass for the others. The traceback goes to this module's logger on stderr (the systemd journal for a timer run), and the FAILED report of this agent to the `sac agents resume-rate-limited` stdout line and to runtime_root()/sac-events.jsonl via ._alarm.record_reports)
    try:
        restarted = agent_restart(
            name, before_stop=before_stop, engine_override=engine or None
        )
        if restarted is False:
            return False
    except NotQuiet:
        raise
    except Exception:
        logger.exception("could not restart %s on another account", name)
        return False
    return assess_delivery(deliver(name, message)).verdict is True


__all__ = [
    "MOVE",
    "MOVED_MESSAGE",
    "NotQuiet",
    "decide_move",
    "find_free_account",
    "names_several_accounts",
    "only_login",
    "real_move",
    "report_one_account",
]
