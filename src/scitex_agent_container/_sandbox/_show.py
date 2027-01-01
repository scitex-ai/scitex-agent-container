"""Show a ``run.in_memory`` agent without writing one file.

A dry run of any other agent prepares its home and puts the secrets back; this
one has no folder on a disk that may be prepared. So ``--dry-run`` and ``sac
agents explain`` compute the command, mask its secret values and print it.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

__all__ = ["in_memory_argv", "no_log_files", "runs_in_memory", "show_in_memory_run"]


def runs_in_memory(config: Any) -> bool:
    sandbox = getattr(config, "sandbox", None)
    return sandbox is not None and bool(sandbox.run_in_memory)


@contextmanager
def no_log_files() -> Iterator[None]:
    """Keep the log lines of this thread on the screen and out of the log files."""
    here = threading.get_ident()

    def _other_thread(record: logging.LogRecord) -> bool:
        return record.thread != here

    files = [
        handler
        for handler in logging.getLogger().handlers
        if isinstance(handler, logging.FileHandler)
    ]
    for handler in files:
        handler.addFilter(_other_thread)
    try:
        yield
    finally:
        for handler in files:
            handler.removeFilter(_other_thread)


def _image(config: Any) -> Path:
    """The image a start would use. One that must be built first is only named."""
    from ..runtimes._apptainer_build import resolve_sif
    from ..runtimes._apptainer_image_ref import managed_image_path

    spec = config.apptainer
    if spec.def_file:
        return Path(spec.def_file)
    image = (spec.image or config.image or "").strip()
    local = (
        managed_image_path(image) is not None
        or image.endswith(".sif")
        or Path(image).expanduser().is_dir()
    )
    # Only the branches for a local image: none of them uses the cache folder.
    found = resolve_sif(config, Path("/nonexistent")) if image and local else None
    return found or Path(image or "<unresolved>.sif")


def in_memory_argv(config: Any) -> list[str]:
    """The command of a start. Nothing is written, and no secret is in it that
    the definition does not hold itself: mask it before it is shown."""
    from ..runtimes._apptainer_build_argv import build_run_argv
    from ..runtimes._tui_session_support import state_dir_for_config

    with no_log_files():
        return build_run_argv(
            config,
            state_dir=state_dir_for_config(config),
            sif_path=_image(config),
            tui=True,
            write_secrets=False,
        )


def show_in_memory_run(config: Any) -> bool:
    """Print the command on stderr; ``True``, as a dry run that succeeded."""
    from .._logging import write_stream
    from .._state._meta.secrets import _redact_env_entry

    lines = [_redact_env_entry(part) for part in in_memory_argv(config)]
    head = (
        f"{config.name} runs in memory: this dry run only shows the command and "
        "writes no file. Not checked: whether the source is committed, the "
        "permission to start, whether the folders are in memory."
    )
    write_stream("\n".join([head, *lines]), sys.stderr)
    return True
