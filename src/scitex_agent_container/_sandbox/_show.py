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
from typing import Any

__all__ = ["in_memory_argv", "no_log_files", "runs_in_memory", "show_in_memory_run"]


def runs_in_memory(config: Any) -> bool:
    sandbox = getattr(config, "sandbox", None)
    return sandbox is not None and bool(sandbox.run_in_memory)


@contextmanager
def no_log_files() -> Iterator[None]:
    """Keep the log lines of this thread on the screen and out of the log files."""
    # Imported here: the import opens a log file, and only a preview needs it.
    import scitex_logging as slogging

    here = threading.get_ident()

    def _other_thread(record: logging.LogRecord) -> bool:
        return record.thread != here

    files = [
        handler
        for handler in slogging.getLogger().handlers
        if isinstance(handler, logging.FileHandler)
    ]
    for handler in files:
        handler.addFilter(_other_thread)
    try:
        yield
    finally:
        for handler in files:
            handler.removeFilter(_other_thread)


def in_memory_argv(config: Any) -> list[str]:
    """The command of a start. Nothing is written, and no secret is in it that
    the definition does not hold itself: mask it before it is shown."""
    from ..runtimes._apptainer_build import not_resolved
    from ..runtimes._apptainer_build_argv import build_run_argv
    from ..runtimes._apptainer_runtime import ApptainerContainerRuntime
    from ..runtimes._tui_session_support import state_dir_for_config

    image = ApptainerContainerRuntime().preview_sif(config) or not_resolved(config)

    with no_log_files():
        return build_run_argv(
            config,
            state_dir=state_dir_for_config(config),
            sif_path=image,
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
