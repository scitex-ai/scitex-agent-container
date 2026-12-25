"""A turn whose result could not be written down is not typed a second time."""

from __future__ import annotations

import threading
import time

from scitex_agent_container.runtimes import _tui_turn_bridge as bridge
from tests.scitex_agent_container.runtimes._tui_turn_bridge_helpers import _post


def test_a_turn_whose_result_could_not_be_written_is_typed_once() -> None:
    # Arrange -- the database is away exactly when the first result is written.
    typed: list[str] = []
    exchange = {"kind": "http", "code": 202, "message": "", "final": False}
    writes: list[int] = []

    def finish(exchange_id, *, agent, opened_at, status):
        writes.append(status.code)
        if len(writes) == 1:
            raise RuntimeError("the database restarted")
        exchange.update(status.to_dict())

    server = bridge.build_server(
        host="127.0.0.1",
        port=0,
        on_turn=lambda text, **kwargs: typed.append(text),
        agent_name="ag",
        exchange_open=lambda **kwargs: ("xch_1", "t0"),
        exchange_finish=finish,
        exchange_read=lambda exchange_id: dict(exchange),
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    text = "go <!-- delivery:d1 -->"
    # Act
    for attempt in (1, 2):
        _post(
            server.server_address[1],
            "/v1/turn",
            {"text": text, "visible_delivery_id": "d1"},
        )
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and (
            len(writes) < attempt or server.active_delivery is not None
        ):
            time.sleep(0.01)
    server.shutdown()
    server.server_close()
    # Assert
    assert (typed, exchange["code"]) == ([text], 200)
