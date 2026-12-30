"""Start an agent with a memory limit that ends only the process at fault.

On 2026-12-23 the leftover test servers of one agent used up the memory of a
host and cut the services of all others. ``spec.apptainer.memory_max`` puts the
agent into a systemd scope of its own, so that it can only use up its own share.

The scope has to be made at the start, with ``OOMPolicy=continue``. Measured on
systemd 255: with the default policy (``stop``) systemd ends the whole scope
after the kernel killed one process in it, the agent included, and the policy of
a running scope cannot be changed.

The kernel picks the largest process. Many small leftovers can therefore still
cost the agent itself; the host is safe in both cases.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable

from ._apptainer_tmpfs import parse_tmpfs_size_bytes


class MemoryLimitError(RuntimeError):
    """The memory limit of the spec cannot be applied on this host."""


def _user_systemd_answers() -> bool:
    try:
        done = subprocess.run(
            ["systemctl", "--user", "show", "--property=Version"],
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def memory_scope_prefix(
    config, *, systemd_answers: Callable[[], bool] = _user_systemd_answers
) -> list[str]:
    """The command words to put before the launch; none without a limit."""
    size = getattr(getattr(config, "apptainer", None), "memory_max", "")
    if not size:
        return []
    try:
        limit = parse_tmpfs_size_bytes(size)
    except ValueError as exc:
        raise MemoryLimitError(
            f"{config.name}: spec.apptainer.memory_max {size!r} is not a size; "
            "use for example '16G' or '512M'"
        ) from exc
    if not systemd_answers():
        raise MemoryLimitError(
            f"{config.name}: spec.apptainer.memory_max needs systemd for the user on "
            "this host, and it does not answer. Remove the key to start without a limit"
        )
    return [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        f"--description=sac agent {config.name}",
        "--property=OOMPolicy=continue",
        f"--property=MemoryMax={limit}",
        "--property=MemorySwapMax=0",
        "--",
    ]


class LaunchGuardError(RuntimeError):
    """The launch guard of the spec cannot be run."""


def launch_guard_prefix(config) -> list[str]:
    """The guard's words, to stand right before the launch; none without one."""
    guard = getattr(getattr(config, "apptainer", None), "launch_guard", "")
    if not guard:
        return []
    if not (os.path.isabs(guard) and os.path.isfile(guard) and os.access(guard, os.X_OK)):
        raise LaunchGuardError(
            f"{config.name}: spec.apptainer.launch_guard {guard!r} is not the "
            "absolute path of a program that can be run; the agent does not start "
            "without it"
        )
    return [guard, "run"]


def stated_limits(config) -> list[str]:
    """Which of the two are set, for a launch that would apply neither."""
    block = getattr(config, "apptainer", None)
    return [n for n in ("launch_guard", "memory_max") if getattr(block, n, "")]


__all__ = [
    "LaunchGuardError",
    "MemoryLimitError",
    "launch_guard_prefix",
    "memory_scope_prefix",
    "stated_limits",
]
