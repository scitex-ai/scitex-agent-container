"""Tests for the SSE consumer's replay cursor (``Last-Event-ID``).

THE DEFECT THESE GUARD. ``a2a/_inbox_stream.py`` has always supported
replay: it stamps the ``channel_events`` row id on every frame's ``id:``
line and, given a ``Last-Event-ID`` header, replays every row with
``id > cursor``. The consumer never used it — it parsed only ``data:``
lines, discarded ``id:`` entirely, and built its header dict once before
the reconnect loop. So a reconnect resumed at "now" and every event that
arrived while it was re-dialing was never handed to the session.

Measured 2026-08-09 across one ``sac listen`` restart: two agents' inboxes
went 10→2 and 2→0, and we filed it as a DURABILITY defect. It was not —
``channel_events`` held 355 rows, 350 stamped delivered, spanning the
restart in both directions. The storing was fine; the asking was missing.

Same harness as ``test_channel_reconnect.py`` (a real asyncio TCP server
speaking SSE) with one addition: this server RECORDS the request headers
of every connection, which is the only way to assert what the client
actually sent on re-dial.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
import pytest_asyncio

from scitex_agent_container._mcp.channel import _consume_sse

#: Longest wait for something that should end by itself. The test servers hold a
#: connection open for 5 s, and closing a server waits for its connections.
_LIMIT_S = 15.0


async def _stop(task: asyncio.Task) -> bool:
    """Cancel ``task`` and wait for its end; return whether it was cancelled.

    ``asyncio.wait`` and not ``wait_for``: that one keeps waiting for a task
    which ignores the cancellation, and that is the stall to catch here.
    """
    task.cancel()
    done, _pending = await asyncio.wait({task}, timeout=_LIMIT_S)
    if not done:
        pytest.fail(f"the consumer did not stop within {_LIMIT_S} s")
    return task.cancelled()


async def _close(server: asyncio.base_events.Server) -> None:
    server.close()
    await asyncio.wait_for(server.wait_closed(), timeout=_LIMIT_S)


class _HeaderRecordingServer:
    """SSE server that records each connection's request headers.

    First connection emits ``first_batch`` (each entry an ``(id, event)``
    pair, ``id`` may be ``None`` to omit the ``id:`` line) then EOF, so the
    client is forced to reconnect. Later connections just hold open.
    """

    def __init__(self) -> None:
        self.first_batch: list[tuple[str | None, dict[str, Any]]] = []
        self.headers_seen: list[dict[str, str]] = []
        self._server: asyncio.base_events.Server | None = None
        self.host: str = "127.0.0.1"
        self.port: int = 0

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, host=self.host, port=0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._server is not None:
            await _close(self._server)
            self._server = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    async def _handle(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        which = len(self.headers_seen) + 1
        try:
            await reader.readline()  # request line
            headers: dict[str, str] = {}
            while True:
                line = await reader.readline()
                if line in (b"\r\n", b"\n", b""):
                    break
                raw = line.decode("latin-1").strip()
                if ":" in raw:
                    key, _, value = raw.partition(":")
                    # Header names are case-insensitive on the wire; normalise
                    # so a test asserting "Last-Event-ID" cannot pass or fail
                    # on the client's choice of capitalisation.
                    headers[key.strip().lower()] = value.strip()
            self.headers_seen.append(headers)
            writer.write(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: text/event-stream\r\n"
                b"Cache-Control: no-cache\r\n"
                b"Connection: keep-alive\r\n"
                b"\r\n"
                b": keep-alive\n\n"
            )
            await writer.drain()
            if which == 1:
                for event_id, ev in self.first_batch:
                    frame = ""
                    if event_id is not None:
                        frame += f"id: {event_id}\n"
                    frame += f"data: {json.dumps(ev)}\n\n"
                    writer.write(frame.encode())
                    await writer.drain()
                await asyncio.sleep(0.05)
            else:
                # Hold the second connection open; the test cancels the
                # consumer once it has the header it came for.
                await asyncio.sleep(5.0)
        except asyncio.CancelledError:
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:  # stx-allow: defensive on writer close
                pass


@pytest_asyncio.fixture
async def header_server():
    server = _HeaderRecordingServer()
    await server.start()
    try:
        yield server
    finally:
        await server.stop()


async def _run_until_reconnect(server: _HeaderRecordingServer) -> None:
    """Drive ``_consume_sse`` until the server has seen two connections."""
    received: list[dict[str, Any]] = []

    async def on_event(ev: dict[str, Any]) -> None:
        received.append(ev)

    url = f"{server.base_url}/agents/alice/inbox/stream"
    task = asyncio.create_task(_consume_sse(url, None, on_event))
    try:
        for _ in range(200):
            if len(server.headers_seen) >= 2:
                break
            await asyncio.sleep(0.05)
    finally:
        await _stop(task)


@pytest.mark.asyncio
async def test_first_connection_sends_no_last_event_id(header_server):
    # Arrange
    header_server.first_batch = [("42", {"msg_id": "m1", "content": "one"})]
    # Act
    await _run_until_reconnect(header_server)
    # Assert
    assert "last-event-id" not in header_server.headers_seen[0]


@pytest.mark.asyncio
async def test_reconnect_sends_last_event_id_from_the_id_line(header_server):
    # Arrange
    header_server.first_batch = [("42", {"msg_id": "m1", "content": "one"})]
    # Act
    await _run_until_reconnect(header_server)
    # Assert
    assert header_server.headers_seen[1].get("last-event-id") == "42"


@pytest.mark.asyncio
async def test_reconnect_cursor_is_the_latest_id_not_the_first(header_server):
    # Arrange
    header_server.first_batch = [
        ("42", {"msg_id": "m1", "content": "one"}),
        ("43", {"msg_id": "m2", "content": "two"}),
    ]
    # Act
    await _run_until_reconnect(header_server)
    # Assert
    assert header_server.headers_seen[1].get("last-event-id") == "43"


@pytest.mark.asyncio
async def test_reconnect_sends_no_cursor_when_server_stamped_no_id(header_server):
    # Arrange — a server that omits ``id:`` gives us nothing to resume from,
    # and inventing a cursor would earn a 400 from the real listen.
    header_server.first_batch = [(None, {"msg_id": "m1", "content": "one"})]
    # Act
    await _run_until_reconnect(header_server)
    # Assert
    assert "last-event-id" not in header_server.headers_seen[1]


@pytest.mark.asyncio
async def test_explicit_ack_is_posted_only_after_event_callback_accepts():
    # Arrange
    requests: list[tuple[str, str]] = []

    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            request_line = (await reader.readline()).decode("latin-1").strip()
            method, path, _version = request_line.split(" ", 2)
            content_length = 0
            while True:
                line = await reader.readline()
                if line in (b"\r\n", b"\n", b""):
                    break
                key, _, value = line.decode("latin-1").partition(":")
                if key.lower() == "content-length":
                    content_length = int(value.strip())
            body = (
                (await reader.readexactly(content_length)).decode()
                if content_length
                else ""
            )
            requests.append((f"{method} {path}", body))
            if method == "GET":
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                    b"Connection: keep-alive\r\n\r\n"
                    b'id: 41\ndata: {"msg_id":"m-41","content":"steer"}\n\n'
                )
                await writer.drain()
                await asyncio.sleep(5)
            else:
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                    b"Content-Length: 2\r\nConnection: close\r\n\r\n{}"
                )
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(handler, host="127.0.0.1", port=0)
    port = server.sockets[0].getsockname()[1]
    accepted = []

    async def on_event(event):
        accepted.append(event["msg_id"])

    task = asyncio.create_task(
        _consume_sse(
            f"http://127.0.0.1:{port}/stream?ack=explicit",
            "bearer",
            on_event,
            ack_url=f"http://127.0.0.1:{port}/ack",
        )
    )
    # Act
    try:
        for _ in range(100):
            if any(request[0] == "POST /ack" for request in requests):
                break
            await asyncio.sleep(0.02)
    finally:
        cancelled = await _stop(task)
        await _close(server)
    # Assert
    assert (cancelled, accepted, ("POST /ack", '{"id":41}') in requests) == (
        True,
        ["m-41"],
        True,
    )


@pytest.mark.asyncio
async def test_failed_ack_does_not_hold_the_cursor():
    """A stale daemon 404s the ack route. The event was ALREADY delivered to
    on_event, so the cursor MUST still advance — otherwise every reconnect
    re-serves the same row forever. This is the exact live loop that stuck
    msg_id ad7db0e5 (row 9309, delivered, re-served 400+ times because the
    ack 404 threw before the cursor advanced)."""
    # Arrange
    get_headers: list[dict[str, str | None]] = []
    ack_paths: list[str] = []
    reconnected_with_cursor = asyncio.Event()

    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request_line = (await reader.readline()).decode("latin-1").strip()
            method, path, _ = request_line.split(" ", 2)
            last_event_id: str | None = None
            content_length = 0
            while True:
                line = await reader.readline()
                if line in (b"\r\n", b"\n", b""):
                    break
                key, _, value = line.decode("latin-1").partition(":")
                k = key.strip().lower()
                if k == "last-event-id":
                    last_event_id = value.strip()
                elif k == "content-length":
                    content_length = int(value.strip())
            if method == "GET" and path != "/stream":
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
                return
            if method == "GET":
                if last_event_id == "41":
                    reconnected_with_cursor.set()
                get_headers.append({"last-event-id": last_event_id})
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                    b"Connection: keep-alive\r\n\r\n"
                    b'id: 41\ndata: {"msg_id":"m-41","content":"steer"}\n\n'
                )
                await writer.drain()
                return  # close -> force the client to reconnect
            # POST /ack -> the stale daemon 404s it
            if content_length:
                await reader.readexactly(content_length)
            ack_paths.append(path)
            writer.write(
                b"HTTP/1.1 404 Not Found\r\nContent-Length: 9\r\n\r\nNot Found"
            )
            await writer.drain()
            await asyncio.sleep(0.05)
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(handler, host="127.0.0.1", port=0)
    port = server.sockets[0].getsockname()[1]

    # An unrelated client's health request must not satisfy reconnect readiness.
    probe_reader, probe_writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        probe_writer.write(b"GET /global/health HTTP/1.1\r\nHost: localhost\r\n\r\n")
        await probe_writer.drain()
        await asyncio.wait_for(probe_reader.read(), timeout=_LIMIT_S)
    finally:
        probe_writer.close()
        await asyncio.wait_for(probe_writer.wait_closed(), timeout=_LIMIT_S)

    async def on_event(event: dict[str, Any]) -> None:
        pass  # delivery succeeded; the ack outcome is what under test

    task = asyncio.create_task(
        _consume_sse(
            f"http://127.0.0.1:{port}/stream",
            "bearer",
            on_event,
            ack_url=f"http://127.0.0.1:{port}/ack",
        )
    )
    # Act — await the actual replay cursor, never an unrelated GET count.
    try:
        await asyncio.wait_for(reconnected_with_cursor.wait(), timeout=10)
    finally:
        await _stop(task)
        await _close(server)
    # Assert — despite the ack 404ing, the cursor advanced past 41 and was
    # sent on a later reconnect. The core invariant: the cursor reaches "41"
    # even though the ack POST failed (404).
    assert any(h.get("last-event-id") == "41" for h in get_headers)
