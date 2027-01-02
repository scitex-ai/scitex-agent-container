"""The pump tells the operator what to do when a history is refused."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from scitex_agent_container._runners._harness_session import NormalizedEvent
from scitex_agent_container._runners._harness_turn_pump import drive_harness_turn


class _RefusedSession:
    """A session whose turn ends with the refusal of 2 Jan 2027."""

    async def send(self, _message):
        yield NormalizedEvent(
            kind="error",
            error="status 400: unsupported_persisted_item_context",
            raw={},
        )


def test_a_refused_history_fails_the_turn_with_the_way_out(tmp_path: Path):
    # Arrange
    async def turn() -> BaseException | None:
        response = asyncio.get_running_loop().create_future()
        await drive_harness_turn(
            _RefusedSession(),
            SimpleNamespace(text="go on", response=response),
            state_dir=tmp_path,
            pid=1,
            stop=asyncio.Event(),
            print_stream=False,
            name="lamp",
            host=None,
            harness="codex-sdk",
        )
        return response.exception()

    # Act
    failure = asyncio.run(turn())
    # Assert
    assert "sac agents restart lamp --fresh" in str(failure)
