"""The headless runner answers a turn with a receipt sac's own senders accept.

Regression, 2026-12-22: the agent answered, but ``sac agents send`` reported an
error, because the runner still replied 200 + text while every sender requires
HTTP 202 and an ``xch_`` exchange. These tests use the real endpoint and the
real sender.
"""

from __future__ import annotations

import asyncio
import json
import socket
import urllib.error
import urllib.request

import pytest
from starlette.testclient import TestClient

from scitex_agent_container._mcp._channel_wake import _wake_turn
from scitex_agent_container._network.peer import post_turn_to_url
from scitex_agent_container._runners._session_http import serve_inbound
from scitex_agent_container._runners._session_inbox import (
    ShutdownEnvelope,
    TurnEnvelope,
    make_inbox,
)
from scitex_agent_container._runners._turn_exchanges import TurnExchanges
from scitex_agent_container._runners.a2a_proxy import build_app


def _call(url: str, body: dict | None = None) -> tuple[int, dict]:
    request = urllib.request.Request(
        url,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=5.0) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def _with_agent(client, *, reply="4", busy: bool = False):
    """Run ``client(base_url)`` in a thread against a live endpoint.

    The agent answers each turn with ``reply`` (an exception fails the turn);
    a ``busy`` agent never gets to it. Returns ``(result, turns received)``.
    """

    async def _main():
        inbox = make_inbox()
        stop = asyncio.Event()
        seen: list[str] = []

        async def _agent() -> None:
            while True:
                env = await inbox.get()
                if isinstance(env, ShutdownEnvelope):
                    return
                seen.append(env.text)
                if busy:
                    continue
                if isinstance(reply, Exception):
                    env.response.set_exception(reply)
                else:
                    env.response.set_result(reply)

        listener = socket.create_server(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        agent = asyncio.create_task(_agent())
        server = asyncio.create_task(
            serve_inbound(
                inbox, host="127.0.0.1", port=port, stop=stop, listener=listener
            )
        )
        try:
            result = await asyncio.to_thread(client, f"http://127.0.0.1:{port}")
        finally:
            await inbox.put(ShutdownEnvelope())
            await asyncio.wait_for(agent, timeout=5.0)
            stop.set()
            await asyncio.wait_for(server, timeout=10.0)
        return result, seen

    return asyncio.run(_main())


def _send_then_poll(base: str) -> dict:
    _, receipt = _call(f"{base}/v1/turn", {"text": "2+2?"})
    url = f"{base}/v1/exchanges/{receipt['exchange_id']}"
    for _ in range(100):
        _, body = _call(url)
        if body["turn"]["state"] != "running":
            break
    return body


def test_turn_is_answered_with_http_202() -> None:
    # Arrange
    def client(base: str) -> int:
        return _call(f"{base}/v1/turn", {"text": "2+2?"})[0]

    # Act
    status, _ = _with_agent(client)
    # Assert
    assert status == 202


@pytest.mark.parametrize("wait_for_final", [True, False])
def test_the_real_sac_sender_accepts_the_receipt(wait_for_final: bool) -> None:
    # Arrange
    def client(base: str) -> str:
        return post_turn_to_url(
            f"{base}/v1/turn", "2+2?", timeout_s=5.0, wait_for_final=wait_for_final
        )

    # Act
    reply, _ = _with_agent(client)
    # Assert
    assert "Turn accepted (exchange xch_" in reply


def test_a_busy_agent_does_not_make_a_send_look_undelivered() -> None:
    # Arrange
    def client(base: str) -> str:
        return post_turn_to_url(f"{base}/v1/turn", "2+2?", timeout_s=5.0)

    # Act
    reply, _ = _with_agent(client, busy=True)
    # Assert
    assert "confirms delivery" in reply


def test_the_in_container_wake_client_accepts_a_retried_exchange() -> None:
    # Arrange
    event = {
        "text": "ping",
        "msg_id": "m-1",
        "exchange_id": "xch_20261222T000000Z_host_abcdef",
    }

    def client(base: str) -> None:
        for _ in range(2):
            asyncio.run(
                _wake_turn(
                    event, turn_url=f"{base}/v1/turn", bearer=None, timeout=5.0
                )
            )

    # Act
    _, seen = _with_agent(client)
    # Assert
    assert len(seen) == 1


def test_the_reply_is_read_from_the_exchange() -> None:
    # Arrange
    expected = {"state": "completed", "session_id": None, "text": "4"}
    # Act
    body, _ = _with_agent(_send_then_poll)
    # Assert
    assert body["turn"] == expected


def test_a_failed_turn_reports_its_error() -> None:
    # Arrange
    failure = RuntimeError("usage limit reached")
    # Act
    body, _ = _with_agent(_send_then_poll, reply=failure)
    # Assert
    assert body["turn"]["error"] == "usage limit reached"


def test_an_exchange_id_cannot_be_reused_for_another_text() -> None:
    # Arrange
    def client(base: str) -> int:
        _, receipt = _call(f"{base}/v1/turn", {"text": "first"})
        retry = {"text": "second", "exchange_id": receipt["exchange_id"]}
        return _call(f"{base}/v1/turn", retry)[0]

    # Act
    status, _ = _with_agent(client)
    # Assert
    assert status == 409


def test_an_unknown_exchange_is_404() -> None:
    # Arrange
    def client(base: str) -> int:
        return _call(f"{base}/v1/exchanges/xch_20261222T000000Z_host_abcdef")[0]

    # Act
    status, _ = _with_agent(client)
    # Assert
    assert status == 404


def _kept(finish_first: bool) -> bool:
    """Whether the first exchange survives two later finished ones."""

    async def _main() -> bool:
        exchanges = TurnExchanges(max_finished=1)
        loop = asyncio.get_running_loop()
        envs = [TurnEnvelope(text=str(n), response=loop.create_future()) for n in "012"]
        first = exchanges.add(envs[0])
        if finish_first:
            envs[0].response.set_result("done")
        for env in envs[1:]:
            env.response.set_result("done")
            exchanges.add(env)
        return exchanges.find(first) is not None

    return asyncio.run(_main())


def test_old_finished_exchanges_are_dropped() -> None:
    # Arrange
    finish_first = True
    # Act
    kept = _kept(finish_first)
    # Assert
    assert not kept


def test_a_running_exchange_is_never_dropped() -> None:
    # Arrange
    finish_first = False
    # Act
    kept = _kept(finish_first)
    # Assert
    assert kept


def test_a_message_sent_with_queue_reaches_the_agent() -> None:
    # Arrange
    def client(base: str) -> str:
        return post_turn_to_url(
            f"{base}/v1/turn", "2+2?", timeout_s=5.0, delivery_mode="queue"
        )

    # Act
    _, seen = _with_agent(client)
    # Assert
    assert [text.splitlines()[0] for text in seen] == ["2+2?"]


def _proxy(base: str) -> TestClient:
    app = build_app(
        name="front",
        upstream=base,
        trust="untrusted",
        redact=[],
        timeout_s=5.0,
        upstream_card=None,
    )
    return TestClient(app)


def test_the_reply_can_be_collected_through_the_proxy() -> None:
    # Arrange
    def client(base: str) -> dict:
        proxy = _proxy(base)
        receipt = proxy.post("/v1/turn", json={"text": "2+2?"}).json()
        for _ in range(100):
            body = proxy.get(f"/v1/exchanges/{receipt['exchange_id']}").json()
            if body.get("turn", {}).get("state") != "running":
                break
        return body

    # Act
    body, _ = _with_agent(client)
    # Assert
    assert body.get("turn", {}).get("text") == "4"


def test_the_proxy_asks_for_no_other_path_of_the_agent() -> None:
    # Arrange
    proxy = _proxy("http://127.0.0.1:1")
    # Act
    response = proxy.get("/v1/exchanges/%2e%2e%2f%2e%2e%2fhealth")
    # Assert
    assert response.status_code == 404
