"""Stop one tmux session and prove that the processes of its pane are gone.

``tmux new-session`` returns before the new pane has settled. For a moment the
pane's process is still a copy of the tmux server in the server's own process
group, and tmux moves it into its own systemd scope a little later. Processes
listed in that moment must not be signalled, so they are listed again.
"""

from __future__ import annotations

import subprocess
import time
from typing import Callable

import scitex_logging as slogging

from ._process_group import (
    SNAPSHOT_OUTDATED,
    ProcessIdentity,
    capture_owned_process_tree,
    why_process_tree_survives,
)
from ._session_gone import wait_session_gone
from ._target import exact_target

log = slogging.getLogger(__name__)

SETTLE_TIMEOUT_S = 2.0
SETTLE_INTERVAL_S = 0.02

NOT_SETTLED = "its process has not made a session of its own yet"


def _pane_leads_its_session(
    pane_pid: int, snapshot: tuple[ProcessIdentity, ...]
) -> bool:
    """tmux runs every pane as the leader of a new session, which stays so."""
    pane = next(item for item in snapshot if item.pid == pane_pid)
    return pane.session == pane.process_group == pane.pid


def why_pane_survives(
    pane_pid: int,
    snapshot: tuple[ProcessIdentity, ...],
    *,
    capture: Callable[
        [int], tuple[ProcessIdentity, ...]
    ] = capture_owned_process_tree,
    terminate: Callable[
        [tuple[ProcessIdentity, ...]], str
    ] = why_process_tree_survives,
    timeout_s: float = SETTLE_TIMEOUT_S,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> str:
    """End the pane's processes; the reason of a failure, empty on success.

    A snapshot that was taken too early is taken again until ``timeout_s``.
    ``terminate`` has signalled nothing when it says ``SNAPSHOT_OUTDATED``.
    """
    born = next(item for item in snapshot if item.pid == pane_pid).start_time
    deadline = clock() + timeout_s
    while True:
        reason = NOT_SETTLED
        if _pane_leads_its_session(pane_pid, snapshot):
            reason = terminate(snapshot)
            if reason != SNAPSHOT_OUTDATED:
                return reason
        if clock() >= deadline:
            return reason
        sleep_fn(SETTLE_INTERVAL_S)
        snapshot = capture(pane_pid)
        if not any(
            item.pid == pane_pid and item.start_time == born for item in snapshot
        ):
            return "its process ended before it was signalled"


def stop_session(
    session_name: str,
    *,
    exists: Callable[[str], bool],
    pane_pid: Callable[[str], int | None],
) -> bool:
    """True only after the session and its pane's processes are both gone."""
    if not exists(session_name):
        log.info("tmux session %s was not stopped: it does not run", session_name)
        return False
    pid = pane_pid(session_name)
    if pid is None:
        return _not_stopped(session_name, "tmux names no process of its pane")
    snapshot = capture_owned_process_tree(pid)
    if not any(item.pid == pid for item in snapshot):
        return _not_stopped(
            session_name, f"pane process {pid} is gone or not safe to signal"
        )
    reason = why_pane_survives(pid, snapshot)
    subprocess.run(
        ["tmux", "kill-session", "-t", exact_target(session_name)],
        capture_output=True,
        check=False,
    )
    if reason:
        return _not_stopped(session_name, f"pane process {pid}: {reason}")
    if not wait_session_gone(session_name, exists=exists):
        return _not_stopped(session_name, "tmux still lists it after kill-session")
    return True


def _not_stopped(session_name: str, reason: str) -> bool:
    log.warning("tmux session %s is not proven stopped: %s", session_name, reason)
    return False


__all__ = ["stop_session", "why_pane_survives"]
