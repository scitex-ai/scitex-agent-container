"""Which process a pid file means.

Pid files outlive a reboot, and Linux gives the numbers out again. A number
that is alive is therefore not yet the process that was written down.
:func:`record_pid` notes the start of the process beside the pid file;
:func:`is_recorded_process` compares.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

__all__ = ["is_out_of_sight", "is_recorded_process", "proc_argv", "record_pid"]

# A process is started just before its pid file is written. The rest is room
# for a clock that was set in between.
_CLOCK_ROOM_S = 60.0


def _note(pid_file: Path) -> Path:
    return pid_file.with_name(pid_file.name + ".start")


def _start_ticks(pid: int) -> int | None:
    """When ``pid`` started, in clock ticks since the boot; None if unreadable."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(errors="replace")
        return int(stat.rpartition(")")[2].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def _started_at(ticks: int) -> float:
    """The same moment on the wall clock."""
    rows = Path("/proc/stat").read_text().splitlines()
    boot = next(int(row.split()[1]) for row in rows if row.startswith("btime "))
    return boot + ticks / os.sysconf("SC_CLK_TCK")


def _identity(pid: int, ticks: int) -> str:
    return f"{pid} {ticks} {_boot_id()}"


def _boot_id() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def _pid_namespace() -> str:
    """Names the set of processes that this one can see."""
    return os.readlink("/proc/self/ns/pid")


def proc_argv(pid: int) -> list[str]:
    """The kernel's own record of ``pid``'s argv, or ``[]`` if unreadable."""
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return []
    return [part for part in raw.decode("utf-8", "replace").split("\0") if part]


def record_pid(pid_file: Path, pid: int) -> None:
    """Write ``pid_file``, and beside it when and in which boot ``pid`` started."""
    ticks = _start_ticks(pid)
    if ticks is None:
        _note(pid_file).unlink(missing_ok=True)
    else:
        note = f"{_identity(pid, ticks)} {_pid_namespace()}"
        _note(pid_file).write_text(note, encoding="utf-8")
    pid_file.write_text(str(pid), encoding="utf-8")


def is_out_of_sight(pid_file: Path) -> bool:
    """True if a container cannot tell whether the recorded process runs.

    Its number was given by the host in this boot, and only the host sees it.
    """
    from .._lifecycle._in_sif_broker import is_in_sif

    if not is_in_sif():
        return False
    try:
        _pid, _ticks, boot, namespace = _note(pid_file).read_text("utf-8").split()
        return boot == _boot_id() and namespace != _pid_namespace()
    except (OSError, ValueError):
        return False


def _writes_to(pid: int, log: Path) -> bool:
    try:
        return Path(f"/proc/{pid}/fd/1").samefile(log)
    except OSError:
        return False


def is_recorded_process(
    pid_file: Path,
    pid: int,
    is_our_command: Callable[[list[str]], bool],
    log: Path | None = None,
) -> bool:
    """True if ``pid`` is still the process that ``pid_file`` was written for.

    A pid file without a note comes from an older sac: then the command line
    must be ours and the process must have started before the file was written.
    One that writes to ``log`` is ours in any case: the times mislead when the
    clock was set since.
    Without ``/proc`` (macOS) nothing can be compared and the pid is believed.
    """
    if not Path("/proc/self/stat").exists():
        return True
    ticks = _start_ticks(pid)
    if ticks is None:
        return False
    try:
        noted = _note(pid_file).read_text(encoding="utf-8")
    except OSError:
        noted = ""
    if noted.split(" ")[0] == str(pid):
        return noted.split()[:3] == _identity(pid, ticks).split()
    if not is_our_command(proc_argv(pid)):
        return False
    if log is not None and _writes_to(pid, log):
        return True
    try:
        return _started_at(ticks) <= pid_file.stat().st_mtime + _CLOCK_ROOM_S
    except OSError:
        return False
