"""Wait for a process to exit, whether or not it is our child."""

from __future__ import annotations

import os
import time

__all__ = ["exited_within"]


def exited_within(pid: int, timeout_s: float, poll_s: float = 0.1) -> bool:
    """True once ``pid`` has exited; False if it still runs after the timeout."""
    deadline = time.monotonic() + timeout_s
    while _runs(pid):
        if time.monotonic() >= deadline:
            return False
        time.sleep(poll_s)
    return True


def _runs(pid: int) -> bool:
    try:
        # An exited child stays visible to kill(pid, 0) until it is reaped.
        if os.waitpid(pid, os.WNOHANG)[0] == pid:
            return False
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
