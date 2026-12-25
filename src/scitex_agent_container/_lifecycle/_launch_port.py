"""Is a just-launched agent's message port accepting connections yet?

The runner writes its first heartbeat BEFORE it opens the ``/v1/turn`` port,
so a heartbeat alone let ``sac agents start`` say "ready" while a message sent
right away was refused (measured 2026-12-22: the port opened about 2 s later).

A connection proves that something listens on the port, not who it is; the
fresh heartbeat next to it is what ties the answer to this launch.
"""

from __future__ import annotations

import socket
from typing import Any

#: A wildcard bind address is not one you can connect to everywhere.
_WILDCARDS = {"0.0.0.0": "127.0.0.1", "::": "::1"}

_CONNECT_TIMEOUT_S = 1.0


def message_address(config: Any) -> tuple[str, int] | None:
    """``(host, port)`` the agent serves turns on, or ``None`` without a port.

    ``spec.a2a.port: auto`` is looked up in the port claims, because the
    caller's config may predate the claim made during the start.
    """
    from ..runtimes._tui_turn_bridge_lifecycle import (
        resolved_a2a_host,
        resolved_a2a_port,
    )

    port = resolved_a2a_port(config)
    if port is None and getattr(getattr(config, "a2a", None), "port", None) == "auto":
        from .._state.port_allocator import get_port

        port = get_port(config.name)
    if port is None:
        return None
    host = resolved_a2a_host(config)
    return _WILDCARDS.get(host, host), port


def accepts_connections(address: tuple[str, int]) -> bool:
    """True when a TCP connection to ``address`` succeeds right now."""
    try:
        with socket.create_connection(address, timeout=_CONNECT_TIMEOUT_S):
            return True
    except OSError:
        return False


__all__ = ["accepts_connections", "message_address"]
