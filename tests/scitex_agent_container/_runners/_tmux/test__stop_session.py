"""A pane is stopped also when its processes were listed before it had settled.

Real processes, no tmux: each test decides itself when the "pane" goes on, so
none depends on how fast the machine is.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from typing import Iterator

import pytest

from scitex_agent_container._runners._tmux._process_group import (
    SNAPSHOT_OUTDATED,
    capture_owned_process_tree,
    why_process_tree_survives,
)
from scitex_agent_container._runners._tmux._stop_session import (
    NOT_SETTLED,
    stop_session,
    why_pane_survives,
)

# The "server" starts a "pane" in its own process group. The pane makes its own
# session only when it is told to, as the copy that tmux forks does a bit later.
_PANE = (
    "import os,sys,time; print(os.getpid(),flush=True); sys.stdin.readline(); "
    "os.setsid(); print('settled',flush=True); time.sleep(60)"
)
_SERVER = (
    f"import subprocess,sys; subprocess.run([sys.executable,'-c',{_PANE!r}]); "
    "print('pane ended',flush=True); sys.stdin.readline()"
)
# A pane that has settled and starts another process when it is told to.
_FORKING = (
    "import subprocess,sys,time; print('ready',flush=True); sys.stdin.readline(); "
    "subprocess.Popen(['sleep','60']); print('forked',flush=True); time.sleep(60)"
)


def _start(code: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )


def _tell(process: subprocess.Popen[str]) -> str:
    """Let the process go on and return what it says after the next step."""
    process.stdin.write("go\n")
    process.stdin.flush()
    return process.stdout.readline().strip()


def _end(process: subprocess.Popen[str]) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=5)


@pytest.fixture()
def server() -> Iterator[subprocess.Popen[str]]:
    process = _start(_SERVER)
    try:
        yield process
    finally:
        _end(process)


@pytest.fixture()
def forking_pane() -> Iterator[subprocess.Popen[str]]:
    process = _start(_FORKING)
    process.stdout.readline()
    try:
        yield process
    finally:
        _end(process)


def test_a_pane_that_settles_after_it_was_listed_is_stopped(server) -> None:
    # Arrange: listed while it is still in the process group of the server.
    pane_pid = int(server.stdout.readline())
    early = capture_owned_process_tree(pane_pid)
    said: list[str] = []
    # Act
    reason = why_pane_survives(
        pane_pid, early, sleep_fn=lambda _s: said.append(_tell(server))
    )
    # Assert: the server outlives its pane and says so.
    assert (reason, said, server.stdout.readline()) == (
        "",
        ["settled"],
        "pane ended\n",
    )


def test_a_pane_in_the_group_of_the_server_is_never_signalled(server) -> None:
    # Arrange
    pane_pid = int(server.stdout.readline())
    early = capture_owned_process_tree(pane_pid)
    signalled: list[object] = []
    # Act
    reason = why_pane_survives(
        pane_pid,
        early,
        terminate=lambda snapshot: str(signalled.append(snapshot)),
        timeout_s=0.0,
    )
    # Assert
    assert (reason, signalled) == (NOT_SETTLED, [])


def test_a_process_started_after_the_listing_is_not_signalled(forking_pane) -> None:
    # Arrange
    early = capture_owned_process_tree(forking_pane.pid)
    _tell(forking_pane)
    # Act
    reason = why_process_tree_survives(early)
    # Assert
    assert (reason, forking_pane.poll()) == (SNAPSHOT_OUTDATED, None)


def test_a_pane_that_forked_after_it_was_listed_is_listed_again(forking_pane) -> None:
    # Arrange
    early = capture_owned_process_tree(forking_pane.pid)
    _tell(forking_pane)
    # Act
    reason = why_pane_survives(forking_pane.pid, early)
    # Assert
    assert reason == ""


def test_a_process_id_that_was_given_to_another_process_is_left_alone(
    forking_pane,
) -> None:
    # Arrange: the second listing finds a younger process of the same number.
    early = capture_owned_process_tree(forking_pane.pid)
    answers = iter([SNAPSHOT_OUTDATED])
    # Act
    reason = why_pane_survives(
        forking_pane.pid,
        early,
        terminate=lambda _snapshot: next(answers),
        capture=lambda _pid: (),
    )
    # Assert
    assert reason == "its process ended before it was signalled"


def test_a_failed_stop_names_its_reason_in_the_log(caplog) -> None:
    # Arrange
    name = "tui-without-a-pane"
    # Act
    stop_session(name, exists=lambda _name: True, pane_pid=lambda _name: None)
    # Assert
    assert f"{name} is not proven stopped: tmux names no process" in caplog.text
