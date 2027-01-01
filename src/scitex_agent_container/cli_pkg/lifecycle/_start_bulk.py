#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bulk-directory branch of ``sac agents start``.

Extracted from :mod:`._start` to keep the click entry point inside
the per-file 512-line cap. The behaviour is unchanged: walk every
``<name>/<name>.yaml`` in the discovered directory targets, skip
singletons that don't run on this host, and call ``agent_start`` on
each — printing per-agent OK / SKIP / FAILED rows. Errors inside the
loop do NOT abort the bulk run (a single bad spec must not block the
remaining 49 agents).
"""

from __future__ import annotations

import sys
from typing import Callable

from ..._lifecycle.lifecycle import agent_start
from ..._logging import get_logger, render_rich, write_stream
from ..._state._store_not_ready import not_ready_message
from ...config import load_config
from ...config._host import resolve_hostname
from .._helpers._no_log_files import no_log_files_for
from ._common import _local_host_names, _singleton_skip_reason


def run_bulk_path(
    yamls: list[str],
    *,
    yes: bool,
    no_preflight: bool,
    force: bool,
    dry_run: bool,
    preflight_runner: Callable[[], None],
) -> None:
    """Drive the bulk-directory branch of ``sac agents start``.

    Args:
        yamls: Discovered ``<name>/<name>.yaml`` paths.
        yes: ``--yes/-y`` flag (required for bulk).
        no_preflight: Pass-through to ``agent_start``.
        force: Pass-through to ``agent_start``.
        dry_run: Pass-through to ``agent_start``.
        preflight_runner: Idempotent OAuth preflight runner from the
            click entry; injected so the bulk and single paths share
            the "once per invocation" gating.

    Raises:
        SystemExit: When ``yes`` is False (exit code 2 — bulk requires
            explicit confirmation).
    """
    if not yes:
        get_logger(__name__).warning(f"Refusing to start {len(yamls)} agents without --yes/-y.")
        raise SystemExit(2)
    preflight_runner()
    # stx-allow: fallback (reason: runtime state error — handled gracefully)
    try:
        current_host = resolve_hostname()
    except RuntimeError:
        current_host = ""
    # Resolved ONCE for the whole bulk run: this machine's identity cannot
    # change mid-loop, and each call reads the fleet host registry off disk.
    local_names = _local_host_names(current_host)
    render_rich(f"=== [blue]Starting {len(yamls)} agents...[/blue] ===", __name__)
    for yaml_path in yamls:
        # stx-allow: fallback (reason: one agent's config parse or
        # launch failure must not abort the remaining agents in a bulk
        # start; printing FAILED and continuing is the correct
        # bulk-safe behavior)
        try:
            config = load_config(yaml_path)
            if dry_run:
                no_log_files_for(config)
            skip = _singleton_skip_reason(
                config, current_host, local_names=local_names
            )
            if skip:
                # level="warning": skips must survive
                # SCITEX_LOGGING_LEVEL > INFO (colour is not severity).
                render_rich(f"  [yellow]SKIP[/yellow] {config.name}: {skip}", __name__, level="warning")
                continue
            # ``config.remote`` was deleted in WI-6. Host pinning under
            # v3 lives in ``spec.host`` / ``spec.hosts`` and is shown
            # via ``sac host`` / ``sac agent status``, not in the
            # bulk-start one-liner.
            render_rich(f"  [blue]{config.name}[/blue]...", __name__)
            agent_start(
                yaml_path,
                no_preflight=no_preflight,
                force=force,
                dry_run=dry_run,
            )
            render_rich("[green]DRY-RUN OK[/green]" if dry_run else "[green]OK[/green]", __name__)
        except Exception as exc:  # stx-allow: fallback (reason: catch-all safety net — see inline comment for context)
            # level="error": a FAILED line at the default info level is
            # filtered when SCITEX_LOGGING_LEVEL > INFO — a silent
            # non-zero bulk exit.
            store_message = not_ready_message(exc)
            if store_message:
                # Verbatim: Rich would wrap the command.
                write_stream(f"FAILED: {store_message}", sys.stderr, flush=True)
            else:
                render_rich(f"[red]FAILED: {exc}[/red]", __name__, level="error")


__all__ = ["run_bulk_path"]
