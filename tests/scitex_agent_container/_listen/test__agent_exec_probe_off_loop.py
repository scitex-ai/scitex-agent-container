"""The check after a start waits in a thread, so the listener goes on answering."""

from __future__ import annotations

import asyncio
import threading
import types

from scitex_agent_container._listen._agent_exec import agents_start


def _start(listener_env, probe):
    """Start agent ``new`` with the host key; return the answer."""

    async def body():
        return {"name": "new"}

    request = types.SimpleNamespace(json=body, state=types.SimpleNamespace())
    return asyncio.run(agents_start(request, liveness_probe=probe))


def test_probe_does_not_run_on_the_event_loop_thread(listener_env):
    # Arrange
    ran_in = []

    def probe(runtime_dir, *, name, timeout_s):
        ran_in.append(threading.current_thread())
        return None

    # Act
    _start(listener_env, probe)
    # Assert
    assert ran_in[0] is not threading.main_thread()


def test_failure_seen_by_the_probe_is_still_reported(listener_env):
    # Arrange
    def probe(runtime_dir, *, name, timeout_s):
        return ("post_ack_session_absent", "gone")

    # Act
    got = _start(listener_env, probe)
    # Assert
    assert got.status_code == 502


def test_live_agent_is_still_answered_with_200(listener_env):
    # Arrange
    def probe(runtime_dir, *, name, timeout_s):
        return None

    # Act
    got = _start(listener_env, probe)
    # Assert
    assert got.status_code == 200
