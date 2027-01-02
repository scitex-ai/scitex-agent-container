"""``sac mcp channel --send-only`` without the ``mcp`` library while it is idle.

Every managed agent keeps one of these open. It receives no message (the
agent's daemon owns the inbox subscription): it greets its client, keeps the
agent's ``comms_nodes`` row fresh, sends due nudges, and waits for an ``a2a_*``
tool call that may never come. The ``mcp`` library is needed for that call only,
so :mod:`._stdio_front` greets and the real server starts at the first call.

The two background tasks belong to this process, not to the MCP session: they
run on from the start to the end, across the change to the real server.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from ._channel_nudge_worker import run_nudge_scheduler
from ._channel_self_register import refresh_node
from ._stdio_front import RealServer, serve_stdio

__all__ = ["load_full_stdio", "serve_send_only"]


def load_full_stdio(
    name: str, listen_url: str, bearer: str | None
) -> Callable[[], None]:
    """Import the real channel server; the result runs its tools on stdio."""
    from . import _channel_tools  # noqa: F401  (and with it the ``mcp`` library)
    from .channel import _run

    def run() -> None:
        asyncio.run(_run(name, listen_url, bearer, subscribe=False, background=False))

    return run


async def serve_send_only(name: str, listen_url: str, bearer: str | None) -> None:
    server = RealServer(
        __name__,
        "load_full_stdio",
        (name, listen_url, bearer),
        name=f"sac-channel-{name}",
    )
    tasks = (
        asyncio.create_task(refresh_node(name=name, listen_url=listen_url)),
        asyncio.create_task(
            run_nudge_scheduler(agent=name, listen_url=listen_url, bearer=bearer)
        ),
    )
    try:
        # Off the loop: it blocks on stdin, and the real server has its own loop.
        await asyncio.to_thread(serve_stdio, server)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
