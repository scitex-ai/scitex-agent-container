"""Unit test mirroring ``src/scitex_agent_container/_listen/_agent_delete.py``.

The ``agent_delete`` handler was extracted from ``server.py`` (which hit
the per-file line cap). The exhaustive wire-shape coverage lives in
``test_server_startup_failed.py`` / ``test_server_lineage_acl.py`` (which
drive it through ``create_app``). This file is the PS-204 §2 mirror: it
asserts the extraction's public surface — the handler is importable from
its new home AND still serves the ``404`` not-found path through the real
app over a real ASGI round-trip.

No mocks (STX-NM002): the real Starlette app via the real ``TestClient``
against a real isolated runtime dir.

TQ: AAA markers (TQ002); 3+-word names; the env fixture is FUNCTION
scoped (TQ004) and ``yield``s (TQ005).
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import os
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from scitex_agent_container._listen._acl import check_lineage_acl
from scitex_agent_container._listen._agent_delete import agent_delete
from scitex_agent_container._listen._agent_restart import agent_restart
from scitex_agent_container._listen._tail import agent_tail
from scitex_agent_container._listen.server import create_app

TOKEN = "test-agent-delete-token"


@pytest.fixture
def isolated_runtime(tmp_path: Path):
    """Redirect $HOME + runtime dir into tmp_path so delete touches no real
    state. Function-scoped (TQ004); ``yield``s after reloading the state
    module against the redirected env (TQ005); restores on teardown.
    """
    import scitex_agent_container._runners._session_state as ss

    saved_home = os.environ.get("HOME")
    saved_runtime = os.environ.get("SCITEX_AGENT_CONTAINER_RUNTIME_DIR")
    home = tmp_path / "home"
    home.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    os.environ["HOME"] = str(home)
    os.environ["SCITEX_AGENT_CONTAINER_RUNTIME_DIR"] = str(runtime)
    importlib.reload(ss)
    try:
        yield tmp_path
    finally:
        os.environ.pop("SCITEX_AGENT_CONTAINER_RUNTIME_DIR", None)
        if saved_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = saved_home
        if saved_runtime is not None:
            os.environ["SCITEX_AGENT_CONTAINER_RUNTIME_DIR"] = saved_runtime
        importlib.reload(ss)


def test_agent_delete_is_importable_from_extracted_module() -> None:
    # Arrange — the extraction must keep the handler importable from its
    # new home (the route registration imports it from here).
    handler = agent_delete
    # Act
    is_callable = callable(handler)
    # Assert
    assert is_callable


def test_delete_unknown_agent_returns_404(isolated_runtime) -> None:
    # Arrange — agent never existed: no pid file, no marker.
    app = create_app(token=TOKEN)
    headers = {"authorization": f"Bearer {TOKEN}"}
    # Act
    with TestClient(app) as client:
        response = client.delete("/agents/never-existed-xyz", headers=headers)
    # Assert
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Who may end an agent, and what "stopped" means
# ---------------------------------------------------------------------------


@pytest.fixture
def running_agent(listener_env):
    """Agent ``lead`` with a live process; ``start(ignore_term)`` starts it."""
    started = []

    def start(ignore_term=False):
        code = "import signal,time\n"
        if ignore_term:
            code += "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        code += "print('up', flush=True)\ntime.sleep(60)"
        process = subprocess.Popen(
            [sys.executable, "-c", code], stdout=subprocess.PIPE, text=True
        )
        started.append(process)
        process.stdout.readline()
        folder = listener_env.runtime / "lead"
        folder.mkdir(exist_ok=True)
        (folder / "pid").write_text(str(process.pid))
        return process

    yield start
    for process in started:
        process.kill()
        process.wait()


def _gate(allowed):
    """A manage gate that lets the host and the agents in ``allowed`` through."""

    def gate(*, caller, target):
        if caller is None or caller in allowed:
            return ("allow", None)
        return ("deny", f"{caller} may not manage {target}")

    return gate


def _end_lead(*, caller, allowed=(), exit_wait_s=5.0):
    """Call the handler as ``caller`` (``None`` = host key alone)."""
    request = types.SimpleNamespace(
        path_params={"name": "lead"},
        state=types.SimpleNamespace(
            authenticated_agent=caller, agent_token_presented=caller is not None
        ),
    )
    answer = asyncio.run(
        agent_delete(
            request,
            manage_gate=_gate(allowed),
            exit_wait_s=exit_wait_s,
        )
    )
    return answer.status_code, json.loads(answer.body)


def test_agent_the_gate_denies_may_not_end_another(running_agent) -> None:
    # Arrange
    running_agent()
    # Act
    status, body = _end_lead(caller="limited", allowed={"other"})
    # Assert
    assert (status, body["kind"]) == (403, "acl_deny")


def test_refused_request_leaves_the_process_alone(running_agent) -> None:
    # Arrange
    process = running_agent()
    # Act
    _end_lead(caller="limited")
    time.sleep(0.3)
    # Assert
    assert process.poll() is None


@pytest.mark.parametrize("caller", ["boss", None])
def test_agent_the_gate_allows_and_the_host_end_it(running_agent, caller) -> None:
    # Arrange
    running_agent()
    # Act
    _, body = _end_lead(caller=caller, allowed={"boss"})
    # Assert
    assert body["stopped"] is True


def test_ending_and_restarting_an_agent_share_one_rule() -> None:
    # Arrange
    handlers = (agent_delete, agent_restart)
    # Act
    rules = {inspect.signature(h).parameters["manage_gate"].default for h in handlers}
    # Assert
    assert rules == {check_lineage_acl}


def test_unrecognised_token_may_not_end_an_agent(listener_env) -> None:
    # Arrange
    headers = listener_env.unknown_agent_headers()
    # Act
    with listener_env.client() as client:
        response = client.delete("/agents/lead", headers=headers)
    # Assert
    assert response.status_code == 403


def test_process_that_lives_on_is_not_called_stopped(running_agent) -> None:
    # Arrange
    running_agent(ignore_term=True)
    # Act
    status, body = _end_lead(caller=None, exit_wait_s=0.3)
    # Assert
    assert (status, body["stopped"]) == (504, False)


def test_wait_for_the_exit_leaves_the_event_loop_free(running_agent) -> None:
    # Arrange
    running_agent(ignore_term=True)
    request = types.SimpleNamespace(
        path_params={"name": "lead"}, state=types.SimpleNamespace()
    )

    async def longest_gap():
        task = asyncio.ensure_future(agent_delete(request, exit_wait_s=1.0))
        worst = 0.0
        while not task.done():
            before = time.monotonic()
            await asyncio.sleep(0.01)
            worst = max(worst, time.monotonic() - before)
        return worst

    # Act
    worst = asyncio.run(longest_gap())
    # Assert
    assert worst < 0.7


@pytest.mark.parametrize("pid", ["0", "-1", "1"])
def test_pid_file_that_names_no_agent_process_signals_nobody(
    listener_env, pid
) -> None:
    # Arrange
    folder = listener_env.runtime / "lead"
    folder.mkdir()
    (folder / "pid").write_text(pid)
    # Act
    sent = []
    status, _ = _end_lead_with(sent)
    # Assert
    assert (status, sent) == (500, [])


def _end_lead_with(sent):
    request = types.SimpleNamespace(
        path_params={"name": "lead"}, state=types.SimpleNamespace()
    )
    answer = asyncio.run(
        agent_delete(request, send_signal=lambda pid, sig: sent.append((pid, sig)))
    )
    return answer.status_code, json.loads(answer.body)


def test_tail_asks_for_the_rights_of_the_token_owner() -> None:
    # Arrange
    asked = []

    def gate(*, caller, target):
        asked.append((caller, target))
        return ("deny", "no")

    request = types.SimpleNamespace(
        path_params={"name": "lead"},
        state=types.SimpleNamespace(
            authenticated_agent="limited", agent_token_presented=True
        ),
    )
    # Act
    asyncio.run(agent_tail(request, manage_gate=gate))
    # Assert
    assert asked == [("limited", "lead")]
