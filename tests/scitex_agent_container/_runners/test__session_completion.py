"""End-to-end tests for the Stop-hook requester-completion push.

NO MOCKS. The completion push is exercised against a REAL local HTTP
receiver shaped like ``sac listen``'s ``/agents/<name>/message:send``
route: a Starlette app on a real socket that records the bodies it
receives and answers with a real ``delivered_subscriber_count``. The
Stop hook closure built by ``build_event_log_hooks`` is the real one and
is fired directly; the conversation→push path runs the real
``run_conversation`` against a hand-rolled fake SDK module passed via the
injection seam (``sdk_module=``) — a fake collaborator, not a patched
module attribute.

TQ: every test carries ``# Arrange`` / ``# Act`` / ``# Assert`` markers,
a ≥3-word descriptive name, and exactly one assertion.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import pytest

from scitex_agent_container._runners._session_completion import (
    STATUS_FAILURE,
    STATUS_SUCCESS,
    STATUS_UNKNOWN,
    CompletionPushError,
    build_completion_report,
    push_completion,
)
from scitex_agent_container._runners._session_hooks import (
    TurnContext,
    build_event_log_hooks,
    emit_completion_push,
)

# ---------------------------------------------------------------------------
# Real collaborators — a message:send-shaped receiver on a real socket
# ---------------------------------------------------------------------------


def _free_port() -> int:
    """Ask the kernel for an unused TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _wait_bound(port: int) -> None:
    """Poll until the TCP port accepts connections."""
    for _ in range(50):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            await asyncio.sleep(0.05)
    pytest.fail(f"receiver never bound on port {port}")


class _Receiver:
    """Records the message:send bodies it is POSTed; configurable delivered count."""

    def __init__(self, *, delivered: int = 1) -> None:
        self.delivered = delivered
        self.received: list[dict[str, Any]] = []
        self.paths: list[str] = []


async def _run_receiver(
    *,
    port: int,
    receiver: _Receiver,
    client_coro,
) -> Any:
    """Spin up the real Starlette receiver, run ``client_coro(port)``, tear down."""
    import uvicorn
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    async def message_send(request: Request) -> JSONResponse:
        body = await request.json()
        receiver.received.append(body)
        receiver.paths.append(request.url.path)
        return JSONResponse(
            {
                "msg_id": "m-1",
                "to_agent": request.path_params.get("name", ""),
                "delivered_subscriber_count": receiver.delivered,
            }
        )

    app = Starlette(
        routes=[Route("/agents/{name}/message:send", message_send, methods=["POST"])]
    )
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", ws="none", lifespan="off"
    )
    server = uvicorn.Server(config)
    stop = asyncio.Event()

    async def _serve() -> None:
        serve_task = asyncio.create_task(server.serve())
        await stop.wait()
        server.should_exit = True
        await asyncio.wait_for(serve_task, timeout=5.0)

    server_task = asyncio.create_task(_serve())
    try:
        await _wait_bound(port)
        return await client_coro(port)
    finally:
        stop.set()
        await asyncio.wait_for(server_task, timeout=5.0)


@pytest.fixture
def listen_env() -> Iterator[None]:
    """Real save/restore of the listen env the runner's push_fn reads."""
    saved_base = os.environ.get("SAC_LISTEN_BASE_URL")
    saved_bearer = os.environ.get("SAC_LISTEN_BEARER")
    try:
        yield
    finally:
        for key, val in (
            ("SAC_LISTEN_BASE_URL", saved_base),
            ("SAC_LISTEN_BEARER", saved_bearer),
        ):
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val


# ---------------------------------------------------------------------------
# build_completion_report — honest status, bounded summary
# ---------------------------------------------------------------------------


class TestBuildCompletionReport:
    def test_report_carries_dispatch_id_for_task_correlation(self) -> None:
        # Arrange
        did = "dispatch-abc"
        # Act
        report = build_completion_report(
            agent="a", dispatch_id=did, status=STATUS_SUCCESS, summary_text="ok"
        )
        # Assert
        assert report["dispatch_id"] == did

    def test_report_preserves_honest_success_status(self) -> None:
        # Arrange
        # Act
        report = build_completion_report(
            agent="a", dispatch_id=None, status=STATUS_SUCCESS, summary_text="ok"
        )
        # Assert
        assert report["status"] == STATUS_SUCCESS

    def test_report_preserves_honest_failure_status(self) -> None:
        # Arrange
        # Act
        report = build_completion_report(
            agent="a", dispatch_id=None, status=STATUS_FAILURE, summary_text="boom"
        )
        # Assert
        assert report["status"] == STATUS_FAILURE

    def test_report_coerces_unknown_status_never_fabricates_success(self) -> None:
        # Arrange
        bogus = "totally-made-up"
        # Act
        report = build_completion_report(
            agent="a", dispatch_id=None, status=bogus, summary_text=""
        )
        # Assert
        assert report["status"] == STATUS_UNKNOWN

    def test_report_bounds_runaway_summary_length(self) -> None:
        # Arrange
        huge = "x" * 9_000
        # Act
        report = build_completion_report(
            agent="a", dispatch_id=None, status=STATUS_SUCCESS, summary_text=huge
        )
        # Assert
        assert len(report["summary"]) < len(huge)

    def test_report_names_reporting_agent(self) -> None:
        # Arrange
        # Act
        report = build_completion_report(
            agent="worker-7", dispatch_id=None, status=STATUS_SUCCESS, summary_text=""
        )
        # Assert
        assert report["agent"] == "worker-7"


# ---------------------------------------------------------------------------
# push_completion — real receiver, loud on no-subscriber / transport
# ---------------------------------------------------------------------------


class TestPushCompletion:
    def test_push_delivers_report_to_requester_inbox(self) -> None:
        # Arrange
        port = _free_port()
        receiver = _Receiver(delivered=1)
        report = build_completion_report(
            agent="worker", dispatch_id="d1", status=STATUS_SUCCESS, summary_text="done"
        )

        async def _client(p: int):
            await push_completion(
                agent="worker",
                requester="lead",
                report=report,
                listen_url=f"http://127.0.0.1:{p}",
                bearer=None,
                dispatch_id="d1",
            )
            return receiver.received

        # Act
        received = asyncio.run(
            _run_receiver(port=port, receiver=receiver, client_coro=_client)
        )
        # Assert
        assert len(received) == 1

    def test_push_addresses_the_requester_path(self) -> None:
        # Arrange
        port = _free_port()
        receiver = _Receiver(delivered=1)
        report = build_completion_report(
            agent="worker", dispatch_id=None, status=STATUS_SUCCESS, summary_text=""
        )

        async def _client(p: int):
            await push_completion(
                agent="worker",
                requester="lead",
                report=report,
                listen_url=f"http://127.0.0.1:{p}",
                bearer=None,
            )
            return receiver.paths

        # Act
        paths = asyncio.run(
            _run_receiver(port=port, receiver=receiver, client_coro=_client)
        )
        # Assert
        assert paths == ["/agents/lead/message:send"]

    def test_push_body_carries_reporting_agent_as_from_agent(self) -> None:
        # Arrange
        port = _free_port()
        receiver = _Receiver(delivered=1)
        report = build_completion_report(
            agent="worker", dispatch_id=None, status=STATUS_SUCCESS, summary_text=""
        )

        async def _client(p: int):
            await push_completion(
                agent="worker",
                requester="lead",
                report=report,
                listen_url=f"http://127.0.0.1:{p}",
                bearer=None,
            )
            return receiver.received[0]

        # Act
        body = asyncio.run(
            _run_receiver(port=port, receiver=receiver, client_coro=_client)
        )
        # Assert
        assert body["params"]["metadata"]["from_agent"] == "worker"

    def test_push_body_carries_dispatch_id_in_metadata(self) -> None:
        # Arrange
        port = _free_port()
        receiver = _Receiver(delivered=1)
        report = build_completion_report(
            agent="worker", dispatch_id="d-77", status=STATUS_SUCCESS, summary_text=""
        )

        async def _client(p: int):
            await push_completion(
                agent="worker",
                requester="lead",
                report=report,
                listen_url=f"http://127.0.0.1:{p}",
                bearer=None,
                dispatch_id="d-77",
            )
            return receiver.received[0]

        # Act
        body = asyncio.run(
            _run_receiver(port=port, receiver=receiver, client_coro=_client)
        )
        # Assert
        assert body["params"]["metadata"]["dispatch_id"] == "d-77"

    def test_push_message_text_is_the_completion_report_json(self) -> None:
        # Arrange
        port = _free_port()
        receiver = _Receiver(delivered=1)
        report = build_completion_report(
            agent="worker", dispatch_id="d-9", status=STATUS_SUCCESS, summary_text="hi"
        )

        async def _client(p: int):
            await push_completion(
                agent="worker",
                requester="lead",
                report=report,
                listen_url=f"http://127.0.0.1:{p}",
                bearer=None,
                dispatch_id="d-9",
            )
            text = receiver.received[0]["params"]["message"]["parts"][0]["text"]
            return json.loads(text)

        # Act
        decoded = asyncio.run(
            _run_receiver(port=port, receiver=receiver, client_coro=_client)
        )
        # Assert
        assert decoded["status"] == STATUS_SUCCESS

    def test_push_raises_loud_when_no_live_subscriber(self) -> None:
        # Arrange
        port = _free_port()
        receiver = _Receiver(delivered=0)  # no subscriber → woke nobody
        report = build_completion_report(
            agent="worker", dispatch_id=None, status=STATUS_SUCCESS, summary_text=""
        )

        async def _client(p: int):
            await push_completion(
                agent="worker",
                requester="lead",
                report=report,
                listen_url=f"http://127.0.0.1:{p}",
                bearer=None,
            )

        async def _scenario():
            await _run_receiver(port=port, receiver=receiver, client_coro=_client)

        # Act
        ctx = pytest.raises(CompletionPushError)
        # Assert
        with ctx:
            asyncio.run(_scenario())

    def test_push_raises_loud_when_requester_unreachable(self) -> None:
        # Arrange
        dead_port = _free_port()  # nothing listening here
        report = build_completion_report(
            agent="worker", dispatch_id=None, status=STATUS_FAILURE, summary_text="x"
        )

        async def _scenario():
            await push_completion(
                agent="worker",
                requester="lead",
                report=report,
                listen_url=f"http://127.0.0.1:{dead_port}",
                bearer=None,
            )

        # Act
        ctx = pytest.raises(CompletionPushError)
        # Assert
        with ctx:
            asyncio.run(_scenario())


# ---------------------------------------------------------------------------
# Stop hook fires → emits the completion push (the real hook closure)
# ---------------------------------------------------------------------------


class _HookMatcher:
    """Real stand-in for the SDK HookMatcher — records the callbacks it wraps."""

    def __init__(self, hooks: list) -> None:
        self.hooks = hooks


def _stop_callback(hooks_dict: dict):
    """Pull the single Stop callback out of the built hooks dict."""
    return hooks_dict["Stop"][0].hooks[0]


class TestStopHookEmitsCompletion:
    def test_stop_hook_fire_delivers_completion_to_requester(
        self, tmp_path: Path
    ) -> None:
        # Arrange
        port = _free_port()
        receiver = _Receiver(delivered=1)
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id="d-stop")
        ctx.finish(status=STATUS_SUCCESS, summary="all good")

        async def _client(p: int):
            async def _push_fn(report, requester, dispatch_id):
                await push_completion(
                    agent="worker",
                    requester=requester,
                    report=report,
                    listen_url=f"http://127.0.0.1:{p}",
                    bearer=None,
                    dispatch_id=dispatch_id,
                )

            hooks = build_event_log_hooks(
                "worker",
                _HookMatcher,
                event_log_root=tmp_path,
                turn_context=ctx,
                push_fn=_push_fn,
            )
            on_stop = _stop_callback(hooks)
            await on_stop({"stop_hook_active": False}, None, None)
            return receiver.received

        # Act
        received = asyncio.run(
            _run_receiver(port=port, receiver=receiver, client_coro=_client)
        )
        # Assert
        assert len(received) == 1

    def test_stop_hook_completion_reports_honest_success_status(
        self, tmp_path: Path
    ) -> None:
        # Arrange
        port = _free_port()
        receiver = _Receiver(delivered=1)
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id="d-stop2")
        ctx.finish(status=STATUS_SUCCESS, summary="done")

        async def _client(p: int):
            async def _push_fn(report, requester, dispatch_id):
                await push_completion(
                    agent="worker",
                    requester=requester,
                    report=report,
                    listen_url=f"http://127.0.0.1:{p}",
                    bearer=None,
                    dispatch_id=dispatch_id,
                )

            hooks = build_event_log_hooks(
                "worker",
                _HookMatcher,
                event_log_root=tmp_path,
                turn_context=ctx,
                push_fn=_push_fn,
            )
            await _stop_callback(hooks)({"stop_hook_active": False}, None, None)
            text = receiver.received[0]["params"]["message"]["parts"][0]["text"]
            return json.loads(text)

        # Act
        report = asyncio.run(
            _run_receiver(port=port, receiver=receiver, client_coro=_client)
        )
        # Assert
        assert report["status"] == STATUS_SUCCESS

    def test_stop_hook_without_requester_pushes_nothing(self, tmp_path: Path) -> None:
        # Arrange
        ctx = TurnContext()
        ctx.begin(requester=None, dispatch_id=None)  # mission/boot turn
        ctx.finish(status=STATUS_SUCCESS, summary="x")
        pushed: list = []

        async def _push_fn(report, requester, dispatch_id):
            pushed.append(report)

        async def _scenario():
            hooks = build_event_log_hooks(
                "worker",
                _HookMatcher,
                event_log_root=tmp_path,
                turn_context=ctx,
                push_fn=_push_fn,
            )
            await _stop_callback(hooks)({"stop_hook_active": False}, None, None)
            return pushed

        # Act
        observed = asyncio.run(_scenario())
        # Assert
        assert observed == []

    def test_stop_hook_failed_push_does_not_raise(self, tmp_path: Path) -> None:
        # Arrange
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id="d")
        ctx.finish(status=STATUS_SUCCESS, summary="x")

        async def _push_fn(report, requester, dispatch_id):
            raise CompletionPushError("no subscriber")

        async def _scenario():
            hooks = build_event_log_hooks(
                "worker",
                _HookMatcher,
                event_log_root=tmp_path,
                turn_context=ctx,
                push_fn=_push_fn,
            )
            # A loud-but-contained push failure must NOT propagate out of
            # the Stop hook (the turn already completed).
            await _stop_callback(hooks)({"stop_hook_active": False}, None, None)
            return "no-raise"

        # Act
        observed = asyncio.run(_scenario())
        # Assert
        assert observed == "no-raise"


# ---------------------------------------------------------------------------
# emit_completion_push — the once-per-turn guard
# ---------------------------------------------------------------------------


class TestEmitOnceGuard:
    def test_second_emit_for_same_turn_is_suppressed(self) -> None:
        # Arrange
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id="d")
        ctx.finish(status=STATUS_SUCCESS, summary="x")
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return calls

        # Act
        observed = asyncio.run(_scenario())
        # Assert
        assert len(observed) == 1


# ---------------------------------------------------------------------------
# emit_completion_push — fleet-noise guard (PR3, 2026-06-05)
#
# Wire signature the fleet was spamming:
#   {"agent": <name>, "dispatch_id": null, "status": "unknown", "summary": ""}
#
# That payload is what an idle/wake turn emits when it had no incoming
# dispatch_id AND produced no assistant text. The guard suppresses it
# so the requester's inbox cycle isn't burned on a zero-signal report.
# Real receivers / real push_fn closures — no MagicMock.
# ---------------------------------------------------------------------------


class TestSuppressEmptyCompletions:
    def test_suppress_when_dispatch_id_none_and_summary_empty(self) -> None:
        # Arrange — exact reproduction of the noise payload's TurnContext
        # state (begin() set a requester, no dispatch_id; finish() ran
        # with status=unknown and empty summary).
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id=None)
        ctx.finish(status=STATUS_UNKNOWN, summary="")
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return calls

        # Act
        observed = asyncio.run(_scenario())
        # Assert — push_fn was NEVER invoked (the noise payload was suppressed).
        assert observed == []

    def test_suppress_when_summary_is_whitespace_only(self) -> None:
        # Arrange — a whitespace-only summary counts as "no content"; the
        # original empty-string check was naïve and a model that emits
        # "\n" or "   " would slip past it. The guard strips first.
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id=None)
        ctx.finish(status=STATUS_UNKNOWN, summary="   \n\t  ")
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return calls

        # Act
        observed = asyncio.run(_scenario())
        # Assert
        assert observed == []

    def test_suppress_success_with_dispatch_id_when_summary_empty(self) -> None:
        # Arrange — #326-part-2 categorical-guard flip: a SUCCESS turn
        # with a real dispatch_id but EMPTY summary is now suppressed.
        # The previous guard let it through (dispatch_id-as-rescue), but
        # the wild leak under #326 proved the union form was unsafe; the
        # categorical form predicates on (real-status AND real-summary)
        # — empty summary alone fails the AND regardless of dispatch_id.
        # An empty-summary success is acceptable to drop: it carries no
        # information beyond the dispatch_id itself (which the sender
        # already minted and the requester already has).
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id="d-no-summary")
        ctx.finish(status=STATUS_SUCCESS, summary="")
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return calls

        # Act
        observed = asyncio.run(_scenario())
        # Assert — push_fn was NEVER invoked: the SUCCESS status alone
        # cannot rescue an empty-summary payload under the categorical
        # guard.
        assert observed == []

    def test_emit_when_summary_present_even_without_dispatch_id(self) -> None:
        # Arrange — symmetric: a non-dispatched turn with REAL content
        # is signal (the lead may forward / surface it). Don't suppress
        # just because dispatch_id is absent.
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id=None)
        ctx.finish(status=STATUS_SUCCESS, summary="real reply text")
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return calls

        # Act
        observed = asyncio.run(_scenario())
        # Assert
        assert len(observed) == 1

    def test_suppressed_turn_still_marks_pushed_to_prevent_reentry(self) -> None:
        # Arrange — pin that a suppressed turn flips ``pushed`` so a
        # double-fire of the Stop hook for the same turn re-evaluates
        # and skips identically (no double-evaluation cost). Mirrors
        # the once-per-turn guard's contract.
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id=None)
        ctx.finish(status=STATUS_UNKNOWN, summary="")
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return ctx.pushed

        # Act
        pushed = asyncio.run(_scenario())
        # Assert
        assert pushed is True

    def test_suppress_when_status_unknown_even_with_dispatch_id(self) -> None:
        # Arrange — closes the remaining gap that PR #309 left: a beacon
        # carrying a real ledger ``dispatch_id`` but ``status=="unknown"``
        # and empty summary is still information-free for the requester
        # ("we tried this dispatch and have nothing to say about it"), so
        # the lead's 2026-06-07 spec requires suppression. Observed in
        # the wild as ~1-in-6 of a stuck sibling's empty-beacon burst.
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id="d-leaked-unk")
        ctx.finish(status=STATUS_UNKNOWN, summary="")
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return calls

        # Act
        observed = asyncio.run(_scenario())
        # Assert — push_fn was NEVER invoked: the dispatch_id by itself
        # cannot rescue a status==unknown + empty summary payload.
        assert observed == []

    def test_suppress_when_status_unknown_whitespace_summary_with_dispatch_id(
        self,
    ) -> None:
        # Arrange — whitespace summary still counts as empty for the
        # status-based guard, so the strip-first contract holds even
        # when a dispatch_id is set. Guards against a future regression
        # that special-cases "any non-empty char" without stripping.
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id="d-ws-unk")
        ctx.finish(status=STATUS_UNKNOWN, summary="\n  \t  ")
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return calls

        # Act
        observed = asyncio.run(_scenario())
        # Assert
        assert observed == []

    def test_suppress_failure_with_dispatch_id_when_summary_empty(self) -> None:
        # Arrange — #326-part-2 categorical-guard flip: a FAILURE turn
        # with a real dispatch_id but EMPTY summary is now suppressed.
        # The previous guard kept it ("failure is signal even without
        # summary text"), but the wild leak under #326 proved the union
        # form was unsafe; the categorical form predicates on
        # (real-status AND real-summary) — empty summary alone fails
        # the AND regardless of status. A bare ``status=failure`` with
        # no detail is unactionable for the requester anyway; the
        # _drive_turn except-branch always sets ``summary=str(exc)``
        # which is never empty in practice, so this drop loses no real
        # signal.
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id="d-honest-fail")
        ctx.finish(status=STATUS_FAILURE, summary="")
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return calls

        # Act
        observed = asyncio.run(_scenario())
        # Assert — push_fn was NEVER invoked: empty summary fails the
        # AND-condition even with a real failure status.
        assert observed == []

    def test_suppress_status_unknown_even_with_real_summary(self) -> None:
        # Arrange — #326-part-2 categorical-guard flip: a status=unknown
        # turn with a REAL summary is now suppressed. The previous
        # behaviour kept it (status=unknown + content was treated as
        # signal), but the leak data showed turn_context.summary can
        # become non-empty while .status stays None on at least one
        # path — that's exactly how the 60 wild leaks escaped. The
        # categorical form drops the entire ``status not in
        # {SUCCESS, FAILURE}`` cone, so no future repopulate-summary-
        # without-flipping-status race can produce a leak again.
        # Real-status+real-summary remains the ONLY emit branch.
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id="d-partial")
        ctx.finish(status=STATUS_UNKNOWN, summary="partial output then interrupt")
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return calls

        # Act
        observed = asyncio.run(_scenario())
        # Assert — push_fn was NEVER invoked: status=unknown alone
        # fails the AND-condition regardless of summary content.
        assert observed == []


# ---------------------------------------------------------------------------
# emit_completion_push — #326-part-2 categorical guard (load-bearing
# regression test). The headline fix is: suppress ANY beacon that isn't
# (real-status AND real-summary). The three legs below cover the entire
# truth table at the guard:
#
#   leg A — status ∉ {SUCCESS, FAILURE}: drop (regardless of summary)
#   leg B — summary empty/whitespace:    drop (regardless of status)
#   leg C — real-status AND real-summary: push
#
# Real TurnContext, real push_fn closure (in-process recorder), no mocks.
# ---------------------------------------------------------------------------


class TestCategoricalGuard:
    @pytest.mark.parametrize(
        ("status", "summary"),
        [
            # leg A (typed-status variant) — explicit non-real statuses
            # set via finish(). Each row drops regardless of summary
            # content. Covers STATUS_UNKNOWN (the dominant wild leak
            # signature) plus a non-canonical string the guard must
            # also catch (defensive cone: anything-not-real → drop).
            (STATUS_UNKNOWN, ""),
            (STATUS_UNKNOWN, "    "),
            (STATUS_UNKNOWN, "looks like real content but status says otherwise"),
            ("garbage-not-in-set", "anything"),
        ],
    )
    def test_leg_a_status_not_real_drops_explicit(
        self, status: str, summary: str
    ) -> None:
        # Arrange — guard leg A (explicit non-real status): any status
        # outside {SUCCESS, FAILURE} means the conversation never
        # recorded a real outcome; the push is information-free
        # regardless of summary contents. This row mirrors the wild
        # leak shape (status=unknown + dispatch_id set + summary
        # populated by some unaccounted path).
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id="d-leg-a")
        ctx.finish(status=status, summary=summary)
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return calls

        # Act
        observed = asyncio.run(_scenario())
        # Assert
        assert observed == []

    @pytest.mark.parametrize(
        "summary",
        [
            # leg A (None-status variant) — the mid-stream-emit shape:
            # begin() set status=None, finish() never ran. summary may
            # have been repopulated by some unaccounted path (mirrors
            # the residual leak hypothesis). The guard must still drop.
            "",
            "stream interrupted mid-turn",
        ],
    )
    def test_leg_a_status_none_drops(self, summary: str) -> None:
        # Arrange — guard leg A (raw-None status): begin() set
        # status=None; assignment-bypass on .summary mimics the
        # observed wild leak — where some path repopulated the summary
        # without flipping .status. The status==UNKNOWN coercion in
        # emit_completion_push fires (None → "unknown"); the
        # categorical guard then drops the push as leg A intends.
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id="d-leg-a-none")
        ctx.summary = summary  # direct assignment; finish() not called
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return calls

        # Act
        observed = asyncio.run(_scenario())
        # Assert
        assert observed == []

    @pytest.mark.parametrize(
        ("status", "summary"),
        [
            # leg B — summary is empty/whitespace; status varies. Every
            # row MUST drop regardless of status, including the honest
            # SUCCESS/FAILURE cases the previous union-guard let through
            # under dispatch_id rescue.
            (STATUS_SUCCESS, ""),
            (STATUS_SUCCESS, "  \n\t  "),
            (STATUS_FAILURE, ""),
            (STATUS_FAILURE, "\n"),
        ],
    )
    def test_leg_b_summary_empty_drops(self, status: str, summary: str) -> None:
        # Arrange — guard leg B: an empty/whitespace summary carries no
        # information for the requester even when status is real. The
        # categorical drop replaces the previous "rescue via dispatch_id"
        # branch that proved unsafe in production (#326-part-2).
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id="d-leg-b")
        ctx.finish(status=status, summary=summary)
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return calls

        # Act
        observed = asyncio.run(_scenario())
        # Assert
        assert observed == []

    @pytest.mark.parametrize(
        ("status", "summary"),
        [
            # leg C — real-status AND real-summary; the only emit branch.
            # Both dispatch_id-present and dispatch_id-absent flows must
            # push: the requester correlates by dispatch_id when set, by
            # content otherwise; either way the payload is signal.
            (STATUS_SUCCESS, "real assistant reply"),
            (STATUS_SUCCESS, "x"),  # minimal but non-empty
            (STATUS_FAILURE, "ProcessError: claude exited 1"),
        ],
    )
    def test_leg_c_real_status_and_real_summary_pushes(
        self, status: str, summary: str
    ) -> None:
        # Arrange — guard leg C: the ONLY honest emit branch. Confirms
        # the categorical drop doesn't over-reach and silence legitimate
        # completions. Mirrors the clean ResultMessage path
        # (status=SUCCESS, summary=chunks) and the caught-exception path
        # (status=FAILURE, summary=str(exc)) in _drive_turn verbatim.
        ctx = TurnContext()
        ctx.begin(requester="lead", dispatch_id="d-leg-c")
        ctx.finish(status=status, summary=summary)
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx, _push_fn, agent_name="worker")
            return calls

        # Act
        observed = asyncio.run(_scenario())
        # Assert — exactly one push fired, carrying the honest payload
        # the requester needs.
        assert len(observed) == 1


class TestDiagnosticEmitState:
    def test_diagnostic_log_fires_on_every_reachable_emit_call(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        # Arrange — the diagnostic ``log.warning("completion-push
        # emit-state ...")`` is load-bearing for root-causing the
        # residual leak path AND bug #2 (legitimate success pushes
        # silently suppressed by the Stop-hook / finally race). It MUST
        # fire on every call that reaches the guard, regardless of
        # whether the guard drops or the push fires. Two scenarios:
        # a guard-drop (status=unknown) and a clean push (SUCCESS +
        # real summary).
        caplog.set_level(
            logging.WARNING, logger="scitex_agent_container._runners._session_hooks"
        )
        ctx_drop = TurnContext()
        ctx_drop.begin(requester="lead", dispatch_id="d-drop")
        ctx_drop.finish(status=STATUS_UNKNOWN, summary="")
        ctx_push = TurnContext()
        ctx_push.begin(requester="lead", dispatch_id="d-push")
        ctx_push.finish(status=STATUS_SUCCESS, summary="real reply")
        calls: list = []

        async def _push_fn(report, requester, dispatch_id):
            calls.append(report)

        async def _scenario():
            await emit_completion_push(ctx_drop, _push_fn, agent_name="worker")
            await emit_completion_push(ctx_push, _push_fn, agent_name="worker")

        # Act
        asyncio.run(_scenario())
        # Assert — both reachable calls emitted the emit-state diagnostic;
        # caller= stamp lets us distinguish Stop-hook vs finally vs other
        # next SIF cycle without rebuilding for diagnostic logging.
        diag_lines = [
            rec
            for rec in caplog.records
            if rec.getMessage().startswith("completion-push emit-state")
        ]
        assert len(diag_lines) == 2


# ---------------------------------------------------------------------------
# Full conversation → requester push (real run_conversation, fake SDK module)
# ---------------------------------------------------------------------------


class _FakeAssistantMsg:
    def __init__(self, *texts: str) -> None:
        self.content = [_FakeTextBlock(t) for t in texts]


class _FakeTextBlock:
    def __init__(self, text: str) -> None:
        self.text = text


class _FakeResultMsg:
    def __init__(self, session_id: str, usage: dict | None = None) -> None:
        self.session_id = session_id
        self.usage = usage


class _FakeUserMsg:
    pass


class _FakeSDKClient:
    """Real fake SDK client: one canned assistant turn + a ResultMessage."""

    def __init__(self, options=None) -> None:
        self.queries: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def query(self, text: str) -> None:
        async for message in text:
            self.queries.append(message["message"]["content"])

    async def interrupt(self) -> None:
        pass

    async def receive_response(self):
        for m in (
            _FakeAssistantMsg("the ", "answer"),
            _FakeResultMsg("sess-c", {"input_tokens": 1, "output_tokens": 1}),
        ):
            yield m


def _fake_sdk_module(client: _FakeSDKClient) -> SimpleNamespace:
    """Hand-rolled fake of the claude_agent_sdk module — passed via injection."""
    return SimpleNamespace(
        ClaudeSDKClient=lambda options=None: client,
        AssistantMessage=_FakeAssistantMsg,
        TextBlock=_FakeTextBlock,
        ResultMessage=_FakeResultMsg,
        UserMessage=_FakeUserMsg,
        HookMatcher=_HookMatcher,
    )


class TestConversationPushesCompletion:
    def test_completed_turn_pushes_report_to_requester(
        self, tmp_path: Path, listen_env
    ) -> None:
        # Arrange
        from scitex_agent_container._runners import _session_conversation as conv
        from scitex_agent_container._runners._session_inbox import (
            ShutdownEnvelope,
            TurnEnvelope,
            make_inbox,
        )

        port = _free_port()
        receiver = _Receiver(delivered=1)
        os.environ["SAC_LISTEN_BASE_URL"] = f"http://127.0.0.1:{port}"
        os.environ.pop("SAC_LISTEN_BEARER", None)

        async def _client(p: int):
            inbox = make_inbox()
            stop = asyncio.Event()
            loop = asyncio.get_running_loop()
            env = TurnEnvelope(
                text="hi",
                response=loop.create_future(),
                from_agent="lead",
                dispatch_id="d-conv",
            )
            await inbox.put(env)
            await inbox.put(ShutdownEnvelope())
            await conv.run_conversation(
                "worker",
                tmp_path / "worker",
                pid=4_321,
                inbox=inbox,
                resume_session_id=None,
                stop=stop,
                sdk_module=_fake_sdk_module(_FakeSDKClient()),
                build_sdk_options_fn=lambda name, **kw: SimpleNamespace(name=name),
            )
            return receiver.received

        # Act
        received = asyncio.run(
            _run_receiver(port=port, receiver=receiver, client_coro=_client)
        )
        # Assert
        assert len(received) == 1

    def test_completed_turn_completion_carries_dispatch_id(
        self, tmp_path: Path, listen_env
    ) -> None:
        # Arrange
        from scitex_agent_container._runners import _session_conversation as conv
        from scitex_agent_container._runners._session_inbox import (
            ShutdownEnvelope,
            TurnEnvelope,
            make_inbox,
        )

        port = _free_port()
        receiver = _Receiver(delivered=1)
        os.environ["SAC_LISTEN_BASE_URL"] = f"http://127.0.0.1:{port}"
        os.environ.pop("SAC_LISTEN_BEARER", None)

        async def _client(p: int):
            inbox = make_inbox()
            stop = asyncio.Event()
            loop = asyncio.get_running_loop()
            env = TurnEnvelope(
                text="hi",
                response=loop.create_future(),
                from_agent="lead",
                dispatch_id="d-corr",
            )
            await inbox.put(env)
            await inbox.put(ShutdownEnvelope())
            await conv.run_conversation(
                "worker",
                tmp_path / "worker",
                pid=4_322,
                inbox=inbox,
                resume_session_id=None,
                stop=stop,
                sdk_module=_fake_sdk_module(_FakeSDKClient()),
                build_sdk_options_fn=lambda name, **kw: SimpleNamespace(name=name),
            )
            return receiver.received[0]

        # Act
        body = asyncio.run(
            _run_receiver(port=port, receiver=receiver, client_coro=_client)
        )
        # Assert
        assert body["params"]["metadata"]["dispatch_id"] == "d-corr"

    def test_mission_turn_without_requester_pushes_nothing(
        self, tmp_path: Path, listen_env
    ) -> None:
        # Arrange
        from scitex_agent_container._runners import _session_conversation as conv
        from scitex_agent_container._runners._session_inbox import (
            ShutdownEnvelope,
            TurnEnvelope,
            make_inbox,
        )

        port = _free_port()
        receiver = _Receiver(delivered=1)
        os.environ["SAC_LISTEN_BASE_URL"] = f"http://127.0.0.1:{port}"
        os.environ.pop("SAC_LISTEN_BEARER", None)

        async def _client(p: int):
            inbox = make_inbox()
            stop = asyncio.Event()
            loop = asyncio.get_running_loop()
            # No from_agent → a mission/boot turn that answers to no peer.
            env = TurnEnvelope(text="boot", response=loop.create_future())
            await inbox.put(env)
            await inbox.put(ShutdownEnvelope())
            await conv.run_conversation(
                "worker",
                tmp_path / "worker",
                pid=4_323,
                inbox=inbox,
                resume_session_id=None,
                stop=stop,
                sdk_module=_fake_sdk_module(_FakeSDKClient()),
                build_sdk_options_fn=lambda name, **kw: SimpleNamespace(name=name),
            )
            return receiver.received

        # Act
        received = asyncio.run(
            _run_receiver(port=port, receiver=receiver, client_coro=_client)
        )
        # Assert
        assert received == []
