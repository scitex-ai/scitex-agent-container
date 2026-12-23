"""After a restart: can the agent take a message yet?

A new run is proven before it opens its message port, so a message sent right
after ``sac agents restart`` returned could be refused (measured 2026-12-22:
the port answered about 1 s later). ``start`` already waits for the port; this
is the same question for ``restart``.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from ...config import load_config
from ...config._resolve import resolve_with_prefix

__all__ = ["READY_WAIT_S", "messages_accepted"]

#: Longest wait. It ends at the first connection, normally within seconds.
READY_WAIT_S = 30.0

_POLL_S = 0.25


def _load(name: str) -> Any:
    return load_config(resolve_with_prefix(name))


def messages_accepted(
    name: str,
    *,
    wait_s: float = READY_WAIT_S,
    load_fn: Callable[[str], Any] = _load,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool | None:
    """True once the message port answers, False when it never did in time.

    ``None``: the agent has no such port, or its address cannot be determined.
    """
    from ..._lifecycle._launch_port import accepts_connections, message_address

    try:
        address = message_address(load_fn(name))
    except Exception:  # stx-allow: fallback (reason: the restart itself succeeded; an unreadable address only means that readiness is unknown)
        return None
    if address is None:
        return None
    deadline = time.monotonic() + wait_s
    while not accepts_connections(address):
        if time.monotonic() >= deadline:
            return False
        sleep_fn(_POLL_S)
    return True
