"""A container whose agent has ended but whose Apptainer process has not.

Apptainer unmounts the agent's overlay after the agent exits, and on a busy
disk that takes minutes. The process is alive for that long, so ``start`` used
to report "already running, nothing launched" for an agent that had ended.
"""

from __future__ import annotations

import json
from pathlib import Path

import scitex_logging as slogging

from .._runners._incarnation import EXIT_RECORD_FILENAME
from ._process_exit import exited_within

logger = slogging.getLogger(__name__)

#: How long a start waits for the previous container to go away.
TEARDOWN_WAIT_S = 180.0


class PreviousContainerShuttingDown(RuntimeError):
    """The previous container did not finish shutting down in time."""


def agent_has_ended(state_dir: Path, pid_file: Path) -> bool:
    """True if the agent of the launch recorded in ``pid_file`` wrote its exit.

    An exit record older than the pid file belongs to an earlier launch.
    """
    try:
        record = json.loads((state_dir / EXIT_RECORD_FILENAME).read_text("utf-8"))
        return float(record["ts"]) > pid_file.stat().st_mtime
    except (OSError, ValueError, KeyError, TypeError):
        return False


def wait_for_teardown(
    name: str, pid: int, state_dir: Path, pid_file: Path, timeout_s: float
) -> None:
    """Wait until an ended agent's container is gone; then drop its pid file.

    Returns at once if the agent has not ended. Raises instead of letting a
    second container start on an overlay that is still mounted.
    """
    if not agent_has_ended(state_dir, pid_file):
        return
    if not exited_within(pid, 0):
        logger.info(
            "%s: the previous container (pid %s) is still shutting down; "
            "waiting up to %.0f s",
            name,
            pid,
            timeout_s,
        )
        if not exited_within(pid, timeout_s):
            raise PreviousContainerShuttingDown(
                f"{name}: the agent has ended, but its container (pid {pid}) is "
                f"still shutting down after {timeout_s:.0f} s, usually because "
                f"the disk is busy. Nothing was started. Try again once pid "
                f"{pid} is gone."
            )
    pid_file.unlink(missing_ok=True)


__all__ = [
    "PreviousContainerShuttingDown",
    "TEARDOWN_WAIT_S",
    "agent_has_ended",
    "wait_for_teardown",
]
