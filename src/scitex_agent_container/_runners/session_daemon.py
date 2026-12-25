"""Shared residency daemon for long-lived agent runners.

Extracted verbatim from :mod:`.claude_session` (v4 migration step 3 —
"sac owns the process; a harness owns only the turn"). This module owns
the RESIDENCY machinery: PID file write, SIGTERM/SIGINT handling, the
heartbeat side-task, the inbox that feeds turns to the harness, the
optional A2A inbound sidecar, the autonomous drive-until-done loop
(:mod:`._session_autonomous`), and clean shutdown. It knows nothing
about any vendor SDK — the actual conversation is delegated to the
``turn_driver`` callable that the harness-specific runner supplies
(:mod:`.claude_session` passes its
``_session_conversation.run_conversation``).

Turn-driver contract (the seam a future harness runner implements)::

    await turn_driver(
        name, state_dir,
        pid=..., inbox=..., resume_session_id=..., stop=...,
        print_stream=..., max_restarts=..., restart_backoff_s=...,
        host=..., channels=..., a2a_port=...,
    )

The driver drains :class:`._session_inbox.TurnEnvelope` items from
``inbox`` until it sees a :class:`._session_inbox.ShutdownEnvelope`,
resolving each envelope's ``response`` future with the assistant reply.

v4 step 5 — the liveness artifact + the residency contract
----------------------------------------------------------
The daemon's beats carry ``{incarnation_id, pid, seq, state,
turns_completed, ts, writer}`` with the resident state split into
``starting | busy | ready | stopping`` — READY meaning "the inbox has a
live consumer", which is precisely what a bare process-alive signal
could not say. On EVERY exit path the daemon writes a terminal
ExitRecord (``exit.json`` — see :mod:`._incarnation`) naming WHY it
ended: ``stopped-by-signal`` / ``oneshot-complete`` /
``harness-returned`` / ``crashed``.

THE RESIDENCY CONTRACT (the zombie fix, card
sac-sdk-runner-stop-never-set-zombie-resident-20260814): the
conversation task's completion is TIED to ``stop`` via a done-callback
(:func:`._daemon_contract.make_convo_done_callback`). Before this,
nothing set ``stop`` when the turn driver returned or died on its own —
the daemon stayed parked on ``stop.wait()`` forever, a RESIDENT ZOMBIE
with green heartbeats, a bound a2a port, and no inbox consumer. Now the
daemon exits instead, with ``reason=harness-returned`` (clean return)
or ``crashed`` (exception) in the ExitRecord and a non-zero exit code.

v4 step 6 — the residency AXIS (``spec.residency``)
---------------------------------------------------
Whether the daemon OUTLIVES its work is now a declared spec axis
(``config._residency_types``), threaded here as the explicit
``residency`` parameter — never re-read from global config inside the
daemon. Under ``resident`` (the default) the behaviour above is
unchanged: park on ``stop.wait()``, and a driver that returns on its
own is a violation. Under ``one-shot`` the conversation completing
normally IS the plan: the mission envelope carries ``exit_after`` so
the driver ends the run when the work is done, and a clean driver
return records ``reason=oneshot-complete`` with exit code 0 instead of
``harness-returned``. A crash stays ``crashed`` either way — one-shot
declares a planned END, never an excuse.
"""

from __future__ import annotations

import asyncio
import os
import signal
from pathlib import Path
from typing import Any

import scitex_logging as slogging

from ..config._residency_types import (
    AGENT_RESIDENCIES,
    ONE_SHOT,
    RESIDENT,
)
from ._daemon_contract import (
    make_convo_done_callback,
    make_daemon_state_fn,
    resolve_exit,
)
from ._incarnation import (
    EXIT_CRASHED,
    EXIT_ONESHOT_COMPLETE,
    EXIT_STOPPED_BY_SIGNAL,
    WRITER_SESSION_DAEMON,
    ExitReasonHolder,
    clear_exit_record,
    clear_incarnation_binding,
    try_bind_incarnation,
    write_exit_record,
)
from ._session_autonomous import _autonomous_loop
from ._session_state import (
    DEFAULT_TICK_SECONDS,
    STATE_STARTING,
    STATE_STOPPING,
    read_started_at,
    state_dir_for,
    write_heartbeat,
    write_pid,
    write_started_at,
)
from ._session_state import (
    heartbeat_loop as _heartbeat_loop,
)

logger = slogging.getLogger(__name__)

__all__ = ["_autonomous_loop", "run_session_daemon"]


async def run_session_daemon(
    name: str,
    *,
    turn_driver: Any,
    residency: str = RESIDENT,
    state_root: Path | None = None,
    tick_seconds: float = DEFAULT_TICK_SECONDS,
    mission: str | None = None,
    resume_session_id: str | None = None,
    print_stream: bool = False,
    a2a_host: str = "127.0.0.1",
    a2a_port: int | None = None,
    a2a_card_yaml: str = "",
    channels: list[str] | None = None,
    autonomous_enabled: bool = False,
    autonomous_drive_until: str = "DONE",
    autonomous_max_turns: int = 50,
    autonomous_kick_text: str = "Continue. Print DONE when finished.",
    max_restarts: int = 0,
    restart_backoff_s: float = 1.0,
    serve_inbound_fn: Any | None = None,
    shutdown_timeout_s: float = 5.0,
) -> int:
    """Run the daemon loop until SIGTERM / SIGINT — or until the
    conversation task ends on its own (the residency contract; see the
    module docstring).

    Returns the exit code: 0 for a planned end (signal stop, one-shot
    completion), non-zero when the harness violated residency
    (``harness-returned`` / ``crashed``). Idempotent re-entry is *not*
    attempted — the adapter is responsible for ensuring at most one
    runner per name.

    ``turn_driver`` is the harness seam: the async callable that owns
    the conversation (see the module docstring for its call shape). The
    daemon spawns it as the conversation task whenever the inbox has a
    producer, and never touches the vendor SDK itself.

    If ``mission`` is given, the daemon drives one conversation turn
    against it; afterward it idles awaiting SIGTERM. With no mission,
    the daemon just heartbeats — useful for lifecycle correctness
    checks and for hand-driven manual sessions.

    ``residency`` is the spec-declared axis (v4 step 6; see the module
    docstring), threaded EXPLICITLY from the compiled spec by the
    caller: ``resident`` (default) keeps today's park-until-signal
    behaviour; ``one-shot`` makes a normal conversation completion the
    planned end — the daemon exits 0 with ExitRecord reason
    ``oneshot-complete`` instead of parking. Unknown values are refused
    loudly, naming the closed set.
    """
    if residency not in AGENT_RESIDENCIES:
        raise ValueError(
            f"unknown residency {residency!r} for agent {name!r}: "
            f"spec.residency must be one of {sorted(AGENT_RESIDENCIES)} "
            "(v4 residency axis — see config._residency_types)"
        )
    state_dir = state_dir_for(name, state_root)
    state_dir.mkdir(parents=True, exist_ok=True)

    pid = os.getpid()
    # Resolve canonical host once so every diary write (heartbeat /
    # turn / error) tags the same hostname. _resolve_host falls back
    # to hostname -s when config.yaml is malformed, so this never
    # raises.
    from .._state.state_store import _resolve_host

    host = _resolve_host(None)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    # v4 step 5 — incarnation + exit bookkeeping. A NEW daemon must not
    # inherit its predecessor's incarnation bind (in-process test
    # harnesses run several daemons per interpreter) nor its farewell
    # ExitRecord; the bind is then re-attempted per beat until the start
    # path publishes the fresh ``instance_id`` marker.
    clear_incarnation_binding(state_dir)
    clear_exit_record(state_dir)
    try_bind_incarnation(state_dir)
    exit_cause = ExitReasonHolder()
    # ``convo_task`` is created further down; the beat state machine and
    # the exit resolution see it through this mutable ref.
    convo_ref: dict[str, asyncio.Task | None] = {"task": None}
    # A ``--print-stream`` mission is a PLANNED one-shot: the driver
    # returning is its success, not a residency violation. Kept separate
    # from the DECLARED axis below because this flag also routes the
    # foreground await-the-turn block, which the headless declared
    # one-shot must NOT take (its shutdown runs the full stop-path
    # cleanup — a2a sidecar included).
    oneshot_mode = bool(mission and print_stream and not autonomous_enabled)
    # The DECLARED plan (spec.residency: one-shot — v4 step 6): a clean
    # driver return is ``oneshot-complete``, never ``harness-returned``.
    declared_oneshot = residency == ONE_SHOT

    def _on_signal(signum: int) -> None:
        logger.info("runner %s received signal %d, stopping", name, signum)
        exit_cause.set_once(EXIT_STOPPED_BY_SIGNAL, 0)
        write_heartbeat(
            state_dir,
            pid=pid,
            state=STATE_STOPPING,
            name=name,
            host=host,
            writer=WRITER_SESSION_DAEMON,
        )
        stop.set()

    # Register signal handlers BEFORE the first heartbeat write. The
    # initial write_heartbeat now also runs init_schema on state.db
    # (diary tables); on a fresh DB this can take long enough that a
    # racing SIGTERM from a fast test fixture would kill the process
    # before handlers were installed, producing exit -15 instead of 0.
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _on_signal, sig)
        except (
            NotImplementedError
        ):  # stx-allow: fallback (reason: Windows / no asyncio signal support)
            signal.signal(sig, lambda s, _f: _on_signal(s))

    write_pid(state_dir, pid)
    # Record the session start time so every heartbeat can report
    # ``elapsed_s``. Preserve an existing value across a respawn that
    # resumes the same SDK session (resume_session_id present) — the
    # elapsed clock should track the conversation, not the process.
    if resume_session_id and read_started_at(state_dir) is not None:
        pass
    else:
        write_started_at(state_dir)
    write_heartbeat(
        state_dir,
        pid=pid,
        state=STATE_STARTING,
        name=name,
        host=host,
        writer=WRITER_SESSION_DAEMON,
    )

    hb_task = asyncio.create_task(
        _heartbeat_loop(
            state_dir,
            pid=pid,
            tick_seconds=tick_seconds,
            stop=stop,
            name=name,
            host=host,
            state_fn=make_daemon_state_fn(state_dir, stop=stop, convo_ref=convo_ref),
            writer=WRITER_SESSION_DAEMON,
        ),
    )

    from ._session_inbox import ShutdownEnvelope, TurnEnvelope, make_inbox, unattended

    inbox: asyncio.Queue = make_inbox()
    convo_task: asyncio.Task | None = None
    http_task: asyncio.Task | None = None
    channel_task: asyncio.Task | None = None

    def _write_exit() -> int:
        """Write the terminal ExitRecord; returns the exit code."""
        reason, code = resolve_exit(exit_cause, convo_ref)
        write_exit_record(
            state_dir,
            reason=reason,
            code=code,
            incarnation_id=try_bind_incarnation(state_dir),
            pid=pid,
        )
        return code

    if a2a_port is not None:
        if serve_inbound_fn is None:
            from ._session_http import (
                serve_inbound as serve_inbound_fn,  # type: ignore[no-redef]
            )

        http_task = asyncio.create_task(
            serve_inbound_fn(
                inbox,
                host=a2a_host,
                port=a2a_port,
                stop=stop,
                agent_name=name,
                spec_yaml_path=a2a_card_yaml,
                state_dir=state_dir,
            ),
        )

    # The runner owns one consumer; harness-native MCPs keep tools only.
    durable_channels = tuple(
        channel
        for channel in dict.fromkeys(channels or [])
        if channel in {"server:sac", "server:scitex-cards"}
    )
    if durable_channels:
        from functools import partial

        from .._listen._config import listen_base_url
        from ..runtimes._channel_inbox_dispatcher import consume as consume_channels
        from ._session_channel_dispatcher import dispatch_to_session

        channel_task = asyncio.create_task(
            consume_channels(
                name=name,
                listen_url=listen_base_url(),
                turn_url="direct://resident-session",
                channels=durable_channels,
                dispatch_event=partial(dispatch_to_session, inbox=inbox),
            )
        )

        def _channel_done(task: asyncio.Task) -> None:
            if task.cancelled() or stop.is_set():
                return
            failure = task.exception()
            if failure is None:
                failure = RuntimeError("durable channel dispatcher exited unexpectedly")
            logger.error("channel dispatcher failed for %s: %s", name, failure)
            exit_cause.set_once(EXIT_CRASHED, 1)
            stop.set()

        channel_task.add_done_callback(_channel_done)

    # Spawn the conversation (turn-driver) task whenever the inbox has a
    # producer: mission seeds it with the boot prompt, or a2a_port lets
    # HTTP feed turns. Without a producer, no harness client is needed.
    autonomous_task: asyncio.Task | None = None
    if mission or a2a_port is not None or durable_channels:
        if mission and not autonomous_enabled:
            # Seed the inbox with the mission turn. exit_after=True for
            # foreground (--print-stream) mode AND for a declared
            # one-shot (spec.residency) — in both, the mission
            # completing means the run is over, so the driver must end
            # the conversation instead of parking for more turns.
            mission_env = TurnEnvelope(
                text=mission,
                response=loop.create_future(),
                exit_after=print_stream or declared_oneshot,
            )
            await inbox.put(unattended(mission_env))
        convo_task = asyncio.create_task(
            turn_driver(
                name,
                state_dir,
                pid=pid,
                inbox=inbox,
                resume_session_id=resume_session_id,
                stop=stop,
                print_stream=print_stream,
                max_restarts=max_restarts,
                restart_backoff_s=restart_backoff_s,
                host=host,
                channels=channels,
                a2a_port=a2a_port,
            )
        )
        convo_ref["task"] = convo_task
        # THE ZOMBIE FIX (see module docstring + _daemon_contract): the
        # conversation ending — clean return, crash, or stray cancel —
        # folds into ``stop`` with its honest cause instead of leaving a
        # resident zombie parked on ``stop.wait()``. Under a PLANNED
        # one-shot — foreground --print-stream OR the spec-declared
        # residency axis — a clean return is ``oneshot-complete``, not a
        # violation; a crash stays ``crashed`` in both residencies.
        convo_task.add_done_callback(
            make_convo_done_callback(
                name=name,
                stop=stop,
                exit_cause=exit_cause,
                oneshot_mode=oneshot_mode or declared_oneshot,
            )
        )
        if mission and autonomous_enabled:
            # F-CS3 phase 2: drive turns until drive_until matches or
            # max_turns is reached. The loop sets ``stop`` itself, so
            # the surrounding shutdown path handles cleanup uniformly.
            # The wrapper records the one-shot cause — UNLESS the driver
            # died mid-loop, in which case the done-callback's CRASHED
            # (first cause wins) must not be papered over.
            async def _drive_autonomous() -> int:
                rc = await _autonomous_loop(
                    inbox,
                    mission=mission,
                    drive_until=autonomous_drive_until,
                    max_turns=autonomous_max_turns,
                    kick_text=autonomous_kick_text,
                    stop=stop,
                    loop=loop,
                )
                task = convo_ref["task"]
                driver_died = (
                    task is not None
                    and task.done()
                    and (task.cancelled() or task.exception() is not None)
                )
                if not driver_died:
                    exit_cause.set_once(EXIT_ONESHOT_COMPLETE, rc)
                return rc

            autonomous_task = asyncio.create_task(_drive_autonomous())
        if oneshot_mode:
            # Foreground mode: wait for mission turn to complete, then exit.
            try:
                await convo_task
            finally:
                if channel_task is not None and not channel_task.done():
                    channel_task.cancel()
                    try:
                        await channel_task
                    except (
                        asyncio.CancelledError,
                        Exception,
                    ):  # stx-allow: fallback (reason: one-shot teardown still must write its exit record)
                        pass
                hb_task.cancel()
                try:
                    await hb_task
                except asyncio.CancelledError:
                    pass
                write_heartbeat(
                    state_dir,
                    pid=pid,
                    state=STATE_STOPPING,
                    name=name,
                    host=host,
                    writer=WRITER_SESSION_DAEMON,
                )
                rc = _write_exit()
            return rc

    try:
        await stop.wait()
    finally:
        if channel_task is not None and not channel_task.done():
            channel_task.cancel()
            try:
                await channel_task
            except (
                asyncio.CancelledError,
                Exception,
            ):  # stx-allow: fallback (reason: dispatcher teardown cannot prevent the daemon from recording its terminal state)
                pass
        if autonomous_task is not None and not autonomous_task.done():
            autonomous_task.cancel()
            try:
                await autonomous_task
            except (
                asyncio.CancelledError,
                Exception,
            ):  # stx-allow: fallback (reason: autonomous loop is best-effort; cancellation must not block shutdown)
                pass
        if convo_task is not None and not convo_task.done():
            await inbox.put(ShutdownEnvelope())
            try:
                await asyncio.wait_for(convo_task, timeout=shutdown_timeout_s)
            except (
                asyncio.TimeoutError,
                asyncio.CancelledError,
            ):  # stx-allow: fallback (reason: runner must always reach STOPPING phase even if SDK hangs)
                convo_task.cancel()
                try:
                    await convo_task
                except (
                    asyncio.CancelledError,
                    Exception,
                ):  # stx-allow: fallback (reason: SDK surface is broad)
                    pass
        if http_task is not None and not http_task.done():
            try:
                await asyncio.wait_for(http_task, timeout=shutdown_timeout_s)
            except (
                asyncio.TimeoutError,
                asyncio.CancelledError,
            ):  # stx-allow: fallback (reason: must stop cleanly even if uvicorn hangs)
                http_task.cancel()
                try:
                    await http_task
                except (
                    asyncio.CancelledError,
                    Exception,
                ):  # stx-allow: fallback (reason: defensive cleanup)
                    pass
        hb_task.cancel()
        try:
            await hb_task
        except asyncio.CancelledError:
            pass
        # Final heartbeat so consumers see the clean stop, then the
        # terminal ExitRecord so they see WHY the run ended.
        write_heartbeat(
            state_dir,
            pid=pid,
            state=STATE_STOPPING,
            name=name,
            host=host,
            writer=WRITER_SESSION_DAEMON,
        )
        rc = _write_exit()
    return rc
