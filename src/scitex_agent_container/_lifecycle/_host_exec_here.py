"""Run a command on the bare host, from wherever sac itself is running.

Inside a container only the host's ``sac listen`` can do that. On the host
there is nobody to ask: the command runs directly. Before this, a command such
as ``sac agents relocate`` could measure nothing when started on a host.
"""

from __future__ import annotations

import subprocess
from typing import Any

from ._host_exec_client import request_host_exec

_DEFAULT_TIMEOUT_S = 300.0


def host_exec(argv: list[str], *, timeout_s: float | None = None) -> dict[str, Any]:
    """Same answer as :func:`._host_exec_client.request_host_exec`."""
    from ..cli_pkg._send_host import host_authority_declared

    if host_authority_declared():
        return request_host_exec(argv, timeout_s=timeout_s)
    try:
        done = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout_s or _DEFAULT_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return {"exit_code": -1, "stdout": "", "stderr": "", "timed_out": True}
    return {
        "exit_code": done.returncode,
        "stdout": done.stdout,
        "stderr": done.stderr,
        "timed_out": False,
    }


__all__ = ["host_exec"]
