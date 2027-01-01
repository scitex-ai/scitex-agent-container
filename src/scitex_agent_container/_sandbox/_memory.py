"""``run.in_memory``: nothing of the run, above all its sign-in, on a disk.

A path below ``/dev/shm`` proves nothing: a link can be swapped in, a disk can
be mounted there, one mount can hide another with the same path, and the pages
of an ordinary tmpfs go to the swap file. So no path is trusted here:

1. the destination DIRECTORY is opened (the last part may not be a link);
2. the kernel says which mount that open directory is on
   (``/proc/self/fdinfo/<fd>``, ``mnt_id``), and exactly that entry of
   ``/proc/self/mountinfo`` must be a tmpfs mounted with ``noswap``, always,
   also on a machine without swap: swap can be switched on later;
3. the file is created relative to that open directory.

The directory that was checked is therefore the one that is written to.
:func:`write_secret` is the ONE way a sealed run's sign-in gets into a file.
Its callers: the env file for apptainer (``runtimes/_apptainer_secret_env``),
the two files of the supervisor's env seal (``_supervisor``) and the agent's
pending token for ``sac listen`` (``_listen/agent_tokens``).
:func:`validate_in_memory` refuses every definition with another way.
"""

from __future__ import annotations

import os
import re
import secrets
from pathlib import Path
from typing import Any

__all__ = [
    "SandboxRunError",
    "memory_fault",
    "mount_id",
    "validate_in_memory",
    "write_secret",
]

MOUNTINFO = Path("/proc/self/mountinfo")
_OPEN_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_CREATE = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC


class SandboxRunError(RuntimeError):
    """A sealed run cannot be prepared; the start is refused."""


def mount_id(fd: int) -> str:
    """The kernel's number of the mount that the open ``fd`` is on."""
    text = Path(f"/proc/self/fdinfo/{fd}").read_text()
    found = re.search(r"^mnt_id:\s*(\d+)$", text, re.MULTILINE)
    return found.group(1) if found else ""


def _mount_fault(fd: int, mountinfo: str | None) -> str | None:
    """Why the open directory ``fd`` is no noswap tmpfs; ``None`` when it is."""
    number = mount_id(fd)
    text = MOUNTINFO.read_text() if mountinfo is None else mountinfo
    for line in text.splitlines():
        left, _, right = line.partition(" - ")
        fields, tail = left.split(), right.split()
        if len(fields) < 6 or len(tail) < 3 or fields[0] != number:
            continue
        if tail[0] != "tmpfs":
            return f"is on {fields[4]} ({tail[0]}), not in memory"
        if "noswap" not in tail[2].split(","):
            return (
                f"is on {fields[4]}, a tmpfs without noswap: "
                "it can be swapped to a disk"
            )
        return None
    return "is on a mount that the kernel does not list"


def memory_fault(path: str | Path, mountinfo: str | None = None) -> str | None:
    """Why ``path`` may not hold a run in memory; ``None`` when it may.

    Of a path that does not exist yet, the nearest folder above it counts.
    ``mountinfo`` is the text to read instead of the kernel's list.
    """
    path = Path(path)
    real = os.path.realpath(path)
    if real != str(path):
        return f"{path} now leads to {real}; a link was put in its way"
    while True:
        try:
            fd = os.open(path, _OPEN_DIR)
            break
        except FileNotFoundError:
            path = path.parent
        except OSError as exc:
            return f"{path} cannot be opened as a folder ({exc.strerror})"
    try:
        fault = _mount_fault(fd, mountinfo)
    finally:
        os.close(fd)
    return fault and f"{path} {fault}"


def write_secret(path: Path, text: str, *, mountinfo: str | None = None) -> None:
    """Write ``text`` to ``path`` (0600) in a noswap tmpfs, or not at all.

    The file appears complete under its name. A link there is replaced, never
    followed; a file mounted there makes the kernel refuse the last step.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        folder = os.open(path.parent, _OPEN_DIR)
    except OSError as exc:
        raise SandboxRunError(
            f"run.in_memory: {path.parent} is no folder of its own ({exc.strerror}); "
            "the sign-in was not written"
        ) from exc
    try:
        fault = _mount_fault(folder, mountinfo)
        if fault:
            raise SandboxRunError(
                f"run.in_memory: {path.parent} {fault}; the sign-in was not written"
            )
        new = f".{path.name}.{secrets.token_hex(8)}"
        try:
            fd = os.open(new, _CREATE, 0o600, dir_fd=folder)
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(text)
            os.replace(new, path.name, src_dir_fd=folder, dst_dir_fd=folder)
        except OSError as exc:
            try:
                os.unlink(new, dir_fd=folder)
            except FileNotFoundError:
                pass
            raise SandboxRunError(
                f"run.in_memory: {path} cannot be written ({exc.strerror})"
            ) from exc
    finally:
        os.close(folder)


def validate_in_memory(config: Any) -> None:
    """Refuse a definition whose sign-in would reach a disk past us.

    Only Claude Code with ``claude.token_file`` hands its sign-in over in the
    environment alone. A shared login file is renewed where it is stored;
    Hermes, OpenCode and Codex keep the key or login in a profile of their own;
    an ``.env`` / ``.envrc`` of a to_home layer is written to ``$HOME/.env``;
    an MCP entry gets the values of ``spec.env`` in ``$HOME/.mcp.json``.
    """
    if not config.sandbox.run_in_memory:
        return
    claude = config.claude
    wrong = []
    if config.harness != "anthropic":
        wrong.append(f"harness {config.harness} keeps its login in its own files")
    if not claude.token_file:
        wrong.append("claude.token_file is not set")
    for name in ("account", "credentials_file", "credentials_files", "provider"):
        if getattr(claude, name, None):
            wrong.append(f"claude.{name} is set")
    if config.to_home_layers != []:
        wrong.append("to_home_layers is not []")
    if config.mcp_servers:
        wrong.append("mcp_servers is set")
    if wrong:
        raise ValueError(
            f"{config.name}: spec.sandbox.run.in_memory needs Claude Code with "
            "claude.token_file as its only login, to_home_layers: [] and "
            "mcp_servers: {}; " + "; ".join(wrong)
        )
