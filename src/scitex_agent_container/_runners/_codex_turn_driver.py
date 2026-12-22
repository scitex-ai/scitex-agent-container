"""The codex-family turn driver for the shared session daemon.

Card ``sac-codex-python-sdk-harness-20260814``. Same division of labour
the openai driver got in v4 step 7: the daemon (:mod:`.session_daemon`)
owns the PROCESS — pid file, signals, heartbeat side-task, residency
parking, the a2a sidecar, exit accounting — and this module owns only
the TURN. Its single public callable, :func:`run_codex_conversation`,
satisfies the daemon's turn-driver contract (see the
:mod:`.session_daemon` module docstring for the call shape).

WHAT THE DRIVER MAY TOUCH: the inbox, the per-turn transcript, the quota
totals, the BUSY/READY beats it testifies to as
:data:`~._incarnation.WRITER_TURN_DRIVER`, and the vendor session
(:class:`~.codex_session.CodexSession`). WHAT IT MUST NOT TOUCH: the pid
file, the periodic heartbeat loop, the a2a sidecar, ``exit.json``.

Registry contract (``config._harness_registry``): the ``codex-sdk``
descriptor declares ``hosted="runner"`` (this daemon hosts it),
``beat_writer="in-process"`` (the beats below), and — unlike every other
runner-hosted entry — ``can_resume=True``. So ``resume_session_id`` is
HONOURED here rather than refused: it is passed to the SDK's
``thread_resume`` as the codex thread id. The gate still READS the
descriptor rather than assuming, so flipping the field is the only edit
needed to change the behaviour.

The per-turn event pump is shared with the openai driver
(:func:`._harness_turn_pump.drive_harness_turn`) — the bookkeeping is a
function of :class:`~._harness_session.NormalizedEvent` kinds and owes
nothing to any vendor.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import scitex_logging as slogging

from ..config._harness_registry import CODEX_SDK, HARNESS_DESCRIPTORS
from ._codex_saved_thread import remember_thread, thread_to_resume
from ._harness_session import Message
from ._harness_turn_pump import drive_harness_turn
from ._quota_incident import QuotaBlockedError, quota_admits
from ._session_state import append_session_message, report_sdk_error
from ._session_supervisor_helpers import _drain_failed_inbox

logger = slogging.getLogger(__name__)

__all__ = ["run_codex_conversation"]


def _default_session_factory() -> Any:
    """The production session class, imported call-time.

    Lazy so importing THIS module never pulls the (optional)
    ``openai-codex`` dependency chain — which includes a 285 MB native
    binary wheel — and so the import order between :mod:`.codex_session`
    and :mod:`._codex_session_cli` stays acyclic.
    """
    from .codex_session import CodexSession

    return CodexSession


async def run_codex_conversation(
    name: str,
    state_dir: Path,
    *,
    pid: int,
    inbox: "asyncio.Queue",
    resume_session_id: str | None,
    stop: asyncio.Event,
    print_stream: bool = False,
    max_restarts: int = 0,
    restart_backoff_s: float = 1.0,
    host: str | None = None,
    channels: list[str] | None = None,
    a2a_port: int | None = None,
    session_factory: Any | None = None,
) -> None:
    """Drive an inbox-fed conversation against one :class:`CodexSession`.

    The daemon's turn-driver seam for the ``codex-sdk`` harness: drains
    :class:`~._session_inbox.TurnEnvelope` items until a
    :class:`~._session_inbox.ShutdownEnvelope` (or an ``exit_after``
    turn — the one-shot handshake) ends the run. ONE vendor session is
    held open for the whole conversation, which for this harness means
    one ``codex app-server`` subprocess and one thread; multi-turn
    memory is the thread's, kept by codex under ``$CODEX_HOME``.

    ``resume_session_id`` is the CODEX THREAD ID and is honoured (the
    descriptor declares ``can_resume=True``): the session resumes that
    thread instead of starting a fresh one. A resume the SDK rejects
    fails the session OPEN, loudly — never a silent fresh start under a
    caller-supplied id, which would promise a continuity that does not
    exist. Without one, the agent continues its own last conversation
    (:mod:`._codex_saved_thread`).

    ``max_restarts`` / ``restart_backoff_s`` are accepted per the
    turn-driver contract but unused: the app-server subprocess is owned
    by the SDK, and a mid-session crash surfaces as a turn-ending error
    event rather than something this driver can respawn around.
    ``channels`` is the agent-level ``spec.comms.channels`` declaration.  Its
    source-specific adapters run upstream of the harness and normalize every
    admitted message into this daemon's shared inbox.  The Codex driver must
    therefore neither reinterpret nor reject the declaration: native Codex
    delivery begins at the inbox boundary (``turn/start`` while idle,
    ``turn/steer`` while a turn is active).
    """
    from ._session_inbox import ShutdownEnvelope, TurnEnvelope

    del max_restarts, restart_backoff_s, a2a_port, channels  # see docstring

    descriptor = HARNESS_DESCRIPTORS[CODEX_SDK]
    if resume_session_id and not descriptor.can_resume:
        # Defensive, and deliberately NOT dead code: it reads the
        # descriptor rather than a constant, so flipping can_resume to
        # False in the registry makes the refusal real without touching
        # this module. The openai driver's refusal has the same shape.
        detail = (
            f"harness {CODEX_SDK!r} declares can_resume=False in the "
            f"harness registry; refusing resume_session_id="
            f"{resume_session_id!r} for agent {name!r}."
        )
        logger.error("%s", detail)
        _drain_failed_inbox(inbox, RuntimeError(detail))
        return

    factory = session_factory if session_factory is not None else _default_session_factory()
    try:
        thread_id = resume_session_id or thread_to_resume(state_dir)
        session = factory(name, thread_id=thread_id)
        await session.start()
    except Exception as exc:  # stx-allow: fallback (reason: init failure is terminal — record + drain so producers don't hang, mirroring the openai driver's session-open path; the daemon accounts the early return)
        logger.error("codex session failed to open for %s: %s", name, exc)
        append_session_message(
            state_dir, {"type": "error", "kind": "session_open", "detail": str(exc)}
        )
        if host:
            report_sdk_error(name=name, host=host, cause="session-open", detail=str(exc))
        _drain_failed_inbox(inbox, exc)
        return

    try:
        await _drain_codex_inbox(
            session,
            inbox,
            state_dir=state_dir,
            pid=pid,
            stop=stop,
            print_stream=print_stream,
            name=name,
            host=host,
            shutdown_type=ShutdownEnvelope,
            turn_type=TurnEnvelope,
        )
        # The drain owns turn lifetime, but not vendor-process lifetime.
        # Keeping those scopes separate preserves one app-server process and
        # one Codex thread across every envelope in this resident daemon.
        # It also leaves one unconditional close site for all terminal paths:
        # shutdown envelope, one-shot completion, stop event, or exception.
        # Do not move close into the drain helper; doing so would couple inbox
        # policy to SDK resource ownership and make later source adapters
        # responsible for vendor teardown.  The session object is constructed
        # above this try, so it is always valid when the finally block runs.
        # Conversely, a construction/start failure returns before entering
        # this try and is drained through the explicit open-failure path.
        # These boundaries match the other persistent session drivers and
        # keep teardown from changing the already-observed turn outcome.
    finally:
        try:
            await session.close()
        except Exception as exc:  # stx-allow: fallback (reason: teardown must not mask the conversation's own outcome; a failed close here leaks a codex app-server subprocess, so it is logged loudly (error to stderr via scitex-logging) rather than raised over the real result)
            logger.error("codex session close failed for %s: %s", name, exc)


def _cancel_response(env: Any) -> None:
    """Cancel one envelope's response future if still pending.

    Used for turns abandoned at driver stop: the run ends before the
    turn could be created, so its producer must not hang. Cancellation
    (not an error value) marks stop-abandon distinctly from quota refusal.
    """
    response = getattr(env, "response", None)
    if response is not None and not response.done():
        response.cancel()


async def _abandon_pending_inbox(wait_slot: list, inbox: Any) -> None:
    """Settle every envelope taken from or still in the inbox at stop.

    Harvests a completed persistent getter (else its envelope strands
    consumed-but-unsettled), retires a parked getter, then drains and
    cancels anything still queued. Cancelled waiters are always awaited
    so no owned task leaks. Covers stop/cancel/shutdown exits; the
    drain finally block calls this as the last word.
    """
    getter = wait_slot[0]
    wait_slot[0] = None
    if getter is not None:
        if getter.done() and not getter.cancelled():
            try:
                _cancel_response(getter.result())
            except BaseException:
                pass
        elif not getter.done():
            getter.cancel()
            await asyncio.gather(getter, return_exceptions=True)
    while True:
        try:
            item = inbox.get_nowait()
        except asyncio.QueueEmpty:
            break
        _cancel_response(item)


def _fail_held(held_envs: list[Any]) -> None:
    """Resolve held envelopes with an explicit quota-blocked failure.

    Shutdown ends the run; producers must not hang. An explicit failure is
    honest — never a fabricated completion.
    """
    for env in held_envs:
        response = getattr(env, "response", None)
        if response is not None and not response.done():
            response.set_exception(
                QuotaBlockedError(
                    "codex-sdk route has a live quota incident at shutdown"
                )
            )
    held_envs.clear()


async def _drain_codex_inbox(
    session: Any,
    inbox: Any,
    *,
    state_dir: Path,
    pid: int,
    stop: asyncio.Event,
    print_stream: bool,
    name: str,
    host: str | None,
    shutdown_type: type,
    turn_type: type,
) -> None:
    """Drain neutral envelopes, steering arrivals into an active Codex turn.

    A live quota incident for this route holds fresh turns WITHOUT touching
    the backend: denied envelopes wait in arrival order (never completed,
    never dropped) until the incident clears or a shutdown envelope ends
    the run — held envelopes then fail honestly instead of hanging their
    producers.
    """
    pending_env: Any | None = None
    held_envs: list[Any] = []
    wait_slot: list = [None]
    try:
        while True:
            from_held = False
            if held_envs and quota_admits(state_dir, CODEX_SDK):
                env = held_envs.pop(0)
                from_held = True
            else:
                if pending_env is not None:
                    env = pending_env
                    pending_env = None
                else:
                    env, stopped = await _wait_arrival(inbox, stop, wait_slot)
                    if stopped:
                        # Stop won the race: settle anything already taken
                        # out of the queue (a completed getter, still-queued
                        # arrivals) so no producer hangs, then exit.
                        await _abandon_pending_inbox(wait_slot, inbox)
                        return
                    if env is None:
                        # Recheck tick: an external clear may have opened
                        # admission with no new arrival to wake us.
                        continue
                if isinstance(env, shutdown_type):
                    _fail_held(held_envs)
                    return
                if not isinstance(env, turn_type):
                    continue
                if (held_envs and not from_held) or not quota_admits(
                    state_dir, CODEX_SDK
                ):
                    # Admission refused (or older turns still wait ahead of
                    # this fresh arrival): hold in arrival order. A popped
                    # held envelope is never appended again, so order cannot
                    # rotate. No backend turn is created, so nothing burns
                    # quota and nothing resolves falsely; the wait above
                    # re-checks admission on every arrival, stop signal and
                    # timeout tick.
                    held_envs.append(env)
                    continue
            turn_kwargs = dict(
                session=session,
                env=env,
                state_dir=state_dir,
                pid=pid,
                stop=stop,
                print_stream=print_stream,
                name=name,
                host=host,
                harness=CODEX_SDK,
            )
            steered_envs: list[Any] = []

            # Race the native turn against the non-destructive inbox event. Plain
            # asyncio.Queue fixtures and old sessions retain serial behavior.
            can_wake = callable(getattr(inbox, "wait_for_item", None))
            can_steer = callable(getattr(session, "steer", None))
            if not (can_wake and can_steer):
                # Serial path (offline fixtures, old sessions, quota-held
                # recovery): await the turn inline. No detached task exists,
                # so completion and post-turn settlement stay sequential.
                await drive_harness_turn(**turn_kwargs)
                turn_task = None
            else:
                turn_task = asyncio.create_task(drive_harness_turn(**turn_kwargs))
                while can_wake and can_steer and not turn_task.done():
                    wake_task = asyncio.create_task(inbox.wait_for_item())
                    done, _ = await asyncio.wait(
                        {turn_task, wake_task}, return_when=asyncio.FIRST_COMPLETED
                    )
                    if turn_task in done:
                        wake_task.cancel()
                        await asyncio.gather(wake_task, return_exceptions=True)
                        break

                    incoming = await inbox.get()
                    if isinstance(incoming, shutdown_type):
                        interrupt = getattr(session, "interrupt", None)
                        active_id = getattr(session, "active_turn_id", None)
                        if callable(interrupt) and active_id:
                            await interrupt(expected_turn_id=active_id)
                        await turn_task
                        return
                    if not isinstance(incoming, turn_type):
                        continue

                    active_id = getattr(session, "active_turn_id", None)
                    if not active_id:
                        # The turn completed between wake and precondition read.
                        pending_env = incoming
                        break
                    try:
                        acknowledged_id = await session.steer(
                            Message(role="user", content=incoming.text),
                            expected_turn_id=active_id,
                        )
                    except Exception as exc:
                        # A native RPC attempt is authoritative. Never replay an
                        # ambiguous failure as a fresh turn and risk duplicate input.
                        append_session_message(
                            state_dir,
                            {
                                "type": "error",
                                "kind": "native-steer",
                                "detail": str(exc),
                                "message_id": incoming.dispatch_id,
                            },
                        )
                        if not incoming.response.done():
                            incoming.response.set_exception(exc)
                        continue
                    append_session_message(
                        state_dir,
                        {
                            "type": "user",
                            "text": incoming.text,
                            "delivery": "native-steer",
                            "codex_turn_id": acknowledged_id,
                            "message_id": incoming.dispatch_id,
                        },
                    )
                    steered_envs.append(incoming)

            if turn_task is not None:
                try:
                    await turn_task
                except BaseException as exc:
                    # Resolve every accepted steer with the active turn's real crash.
                    for steered in steered_envs:
                        if not steered.response.done():
                            if isinstance(exc, asyncio.CancelledError):
                                steered.response.cancel()
                            else:
                                steered.response.set_exception(exc)
                    raise
            remember_thread(state_dir, env.session_id)
            # One terminal result includes all accepted steering input.
            for steered in steered_envs:
                steered.session_id = env.session_id
                if not steered.response.done():
                    if env.response.cancelled():
                        steered.response.cancel()
                    else:
                        failure = env.response.exception()
                        if failure is not None:
                            steered.response.set_exception(failure)
                        else:
                            steered.response.set_result(env.response.result())
            if env.exit_after:
                stop.set()
                return
            if stop.is_set():
                return
    finally:
        # Conservation on every exit path — shutdown, stop signal, cancel,
        # crash: held envelopes fail honestly instead of hanging producers.
        # Empty in the common case; _fail_held is idempotent. Abandoned
        # inbox state (pending pre-steer arrival, parked getter, queued
        # arrivals) is cancelled last so no producer hangs on any exit.
        _fail_held(held_envs)
        if pending_env is not None:
            _cancel_response(pending_env)
            pending_env = None
        await _abandon_pending_inbox(wait_slot, inbox)


#: Seconds between admission re-checks while turns are held. Bounds
#: shutdown/stop latency without spinning: arrivals and the stop signal
#: still wake the wait immediately. Kept well under the independent
#: 0.4 s clear-alone release bound so an external clear (no new arrival)
#: releases held turns promptly.
_HELD_RECHECK_S = 0.05


async def _wait_arrival(inbox: Any, stop: asyncio.Event, slot: list) -> tuple:
    """Next inbox item, stop signal, or recheck tick — never loses envelopes.

    ``slot`` is a one-element list owned by the drain holding the
    persistent getter task (or None). The getter calls ``inbox.get()``
    (so subclass instrumentation and instant wakeups keep working) and
    is NEVER cancelled on a tick — only the per-call stop-waiter is.
    A put racing the tick therefore cannot strand an envelope: the
    getter either already completed with it (harvested next call) or is
    still parked and completes normally. The getter is cancelled only
    when the drain itself exits (see the drain finally block).

    Returns ``(item, False)`` on arrival, ``(None, True)`` when the stop
    signal fired, ``(None, False)`` on a quiet tick (caller re-checks
    admission, which an external clear may have opened).
    """
    get_task = slot[0]
    if get_task is None or get_task.done():
        if get_task is not None:
            try:
                harvested = get_task.result()
            except asyncio.CancelledError:
                pass
            else:
                # Consume exactly once: a completed getter is harvested
                # here and the slot cleared, so the same envelope can
                # never be returned twice.
                slot[0] = None
                return harvested, False
        get_task = asyncio.create_task(inbox.get())
        slot[0] = get_task
    stop_task = asyncio.create_task(stop.wait())
    try:
        done, _pending = await asyncio.wait(
            {get_task, stop_task},
            timeout=_HELD_RECHECK_S,
            return_when=asyncio.FIRST_COMPLETED,
        )
    except BaseException:
        stop_task.cancel()
        await asyncio.gather(stop_task, return_exceptions=True)
        raise
    if stop_task in done:
        await asyncio.gather(stop_task, return_exceptions=True)
        return None, True
    if get_task in done:
        slot[0] = None
        # Retire the per-call stop waiter before returning: an unawaited
        # cancelled task would leak (one per message) and trip task audits.
        stop_task.cancel()
        await asyncio.gather(stop_task, return_exceptions=True)
        return get_task.result(), False
    stop_task.cancel()
    await asyncio.gather(stop_task, return_exceptions=True)
    return None, False
