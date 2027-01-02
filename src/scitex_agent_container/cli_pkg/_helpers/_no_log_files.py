"""A command that shows an agent running in memory writes no line into a log file."""

from __future__ import annotations

from typing import Any

import click


def no_log_files_for(config: Any) -> None:
    """From here to the end of this command, if ``config`` runs in memory."""
    from ..._sandbox import no_log_files, runs_in_memory

    context = click.get_current_context(silent=True)
    if context is not None and runs_in_memory(config):
        context.with_resource(no_log_files())
