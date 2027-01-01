#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Per-target single-start loop for ``sac agents start``.

Extracted from ``_start.py`` (which would otherwise exceed the 512-line
per-file cap) — the click entry point stays a thin orchestrator and
delegates the per-target loop here. Mirrors the existing sibling
``_start_bulk.py::run_bulk_path``.
"""

from __future__ import annotations

import json as _json
import os
import sys
import time
import traceback
from contextlib import nullcontext
from pathlib import Path
from typing import Callable

from ..._creds import NoHealthyAccountError
from ..._lifecycle._start_decline import DECLINE_SENTINEL
from ..._lifecycle._start_outcome import KIND_ALREADY_RUNNING, outcome_kind
from ..._lifecycle.lifecycle import agent_start
from ..._lifecycle._worktree_policy import WorktreePolicyError
from ..._logging import get_logger, render_content, render_rich, write_stream
from ..._state._store_not_ready import not_ready_message
from ...config import load_config
from ...config._host import resolve_hostname
from ...config._resolve import AmbiguousAgent, resolve_with_prefix
from ...runtimes._apptainer_bind_guard import BindCapabilityError
from .._helpers import system_msg
from .._helpers._no_log_files import no_log_files_for
from ._common import _multiplex_foreground_tails, _resolve_singleton_skip
from ._dispatch import try_dispatch
from ._resume_preflight import ResumePreflightError
from ._start_progress import starting_progress


def should_preflight_claude_resume(config, resume_id: str | None) -> bool:
    """Use the Claude transcript preflight only for Claude-family IDs."""
    harness = str(getattr(config, "harness", "") or "anthropic").strip().lower()
    return bool(resume_id) and harness in {"anthropic", "claude-code", "claude"}


def should_preview_and_require_yes(
    *,
    yes: bool,
    dry_run: bool,
    as_json: bool,
    foreground: bool,
    one_shot: bool,
    broker_self: bool,
    is_tty: bool,
) -> bool:
    """True ONLY for an interactive operator launch that should preview + refuse.

    When True the caller renders the effective plan and REFUSES without --yes
    (the codebase convention — no interactive prompt; --yes is the
    confirmation). Pure (no I/O) so the "never block automation" contract is
    unit-tested directly. Returns False for every programmatic path: ``--yes``
    (operator pre-approved), ``--dry-run`` (already prints the plan), ``--json``
    (machine output), ``foreground`` / ``one_shot`` / ``broker_self`` (the spawn
    broker + supervisor), and any non-tty caller (cron, scripts, in-SIF runner).
    """
    if yes or dry_run or as_json or foreground or one_shot or broker_self:
        return False
    return is_tty


def run_single_targets(
    single_targets: list[str],
    *,
    no_preflight: bool,
    force: bool,
    resume_id: str | None,
    session_mode: str | None,
    engine: str | None = None,
    probe_engine: bool | None = None,
    dry_run: bool,
    as_json: bool,
    foreground: bool,
    one_shot: bool,
    strict_drift: bool | None,
    no_redispatch: bool,
    multi_foreground: bool,
    preflight_runner: Callable[[], None],
    broker_self: bool = False,
    yes: bool = False,
    verbose: bool = False,
    tail_lines: int | None = None,
) -> None:
    """Start each name/path in ``single_targets`` (directory bulk handled upstream).

    Exits non-zero (``sys.exit(1)``) when any target fails. Honours the
    cross-host dispatch branch, the singleton-skip guard, the JSON
    report shape, and the launch-time ``strict_drift`` escalation —
    behaviour is byte-identical to the inline loop it replaced.

    ``broker_self`` (sac-from-sac L2, lead dispatch eb953ce0): when
    True AND not ``dry_run``, wraps the per-target loop in a
    per-invocation ``sac listen`` bootstrap. The context manager
    injects ``SAC_LISTEN_BASE_URL`` + ``SAC_LISTEN_BEARER`` so the
    in-SIF broker has somewhere to POST, then tears the listen down
    on exit. ``--dry-run`` short-circuits this — the listen isn't
    needed to inspect the planned argv.

    ``verbose`` (``-v``/``--verbose``): when the interactive
    refuse-without-``--yes`` preview fires, show the FULL effective
    launch plan (``render_plan`` — same detail as ``sac agents
    explain``) instead of the default short summary
    (``render_plan_summary``: identity, spec path, runtime/image,
    workdir + backed-by-bind check, model). Either way the refusal
    without ``--yes``/``-y`` is unchanged.

    ``SAC_ASSUME_YES=1`` env-var fallback (bug fix 2026-07-05,
    paper-scitex-clew report): OR'd into ``yes`` here — the ONE place
    in this module where ``yes`` is finally resolved before the
    refuse-without-``--yes`` gate fires and before the value is
    forwarded into ``agent_start``. This is the escape valve for
    callers that cannot easily thread ``assume_yes`` through every
    layer (e.g. an operator wiring up a bespoke launcher): the host's
    ``/agents`` handler (``_listen/_agent_exec.py``) sets this env var
    on the brokered subprocess's environment when the original in-SIF
    caller's ``assume_yes`` body field was true, so a brokered
    ``sac agents start <name> -y`` no longer refuses itself on the
    host side. Does NOT weaken the human-at-a-TTY default-refuse
    safety net — a real interactive operator invocation never has
    this env var set.

    ``engine`` / ``probe_engine`` (``--engine`` / ``--probe-engine``):
    forwarded to ``agent_start`` as ``engine_override`` /
    ``probe_engine``. ``engine`` selects one entry of the spec's
    ``engines:`` block for THIS start; an unknown key or an engine that
    cannot be honoured RAISES out of ``agent_start`` and lands in the
    per-target error branch below — it never degrades to the default.
    ``probe_engine`` is the opt-in live reachability probe (``None``
    defers to ``SAC_ENGINE_PROBE``, default off).

    ``tail_lines`` (``-n``/``--tail-lines``): forwarded to the
    ``--resume`` preflight's candidate listing — how many trailing
    transcript messages to preview per resumable conversation
    (sac-session-candidates-tail-preview). ``None`` defers to the
    module default.
    """
    effective_yes = yes or os.environ.get("SAC_ASSUME_YES") == "1"

    def _emit_json(payload: dict) -> None:
        render_content(_json.dumps(payload, ensure_ascii=False))

    if single_targets:
        preflight_runner()

    # --broker-self wraps the loop with a per-invocation listen so the
    # in-SIF spawn broker has somewhere to POST. The context manager
    # owns env-var injection + subprocess teardown; nullcontext keeps
    # the indentation cost to one level for the default (off) path.
    if broker_self and not dry_run:
        from ..._lifecycle._broker_self import self_broker_listen_context

        broker_ctx = self_broker_listen_context()
    else:
        broker_ctx = nullcontext()

    any_error = False
    refused = False
    with broker_ctx:
        for target_idx, raw_target in enumerate(single_targets):
            if target_idx > 0 and not as_json:
                render_rich("", __name__)  # blank line between agents

            # stx-allow: fallback (reason: config resolution, YAML parse, or agent_start can raise on misconfiguration or launch failure; catching here gives a clean error message and continues to the next target)
            try:
                config_path = resolve_with_prefix(raw_target)
                config = load_config(config_path)
                if dry_run:
                    no_log_files_for(config)
                if engine:
                    from ..._lifecycle._engine_select import select_engine_at_start

                    select_engine_at_start(config, engine, probe=False, log=False)
                try:
                    current_host = resolve_hostname()
                except RuntimeError:  # stx-allow: fallback (reason: runtime state error — handled gracefully)
                    current_host = ""
                # Liveness-gated singleton skip FIRST: an agent VERIFIED
                # LIVE on its pinned host needs no action (idempotent
                # start) and no ssh — the calm answer whether or not the
                # pin is a registered peer. Routing below engages only
                # when nothing live backs the pin. Bug 1 root cause
                # (PR #252): the skip is a dead-end when
                # no_redispatch=True (operator explicitly disabled the
                # redispatch chain, e.g. via ``sac --on <peer>``) —
                # _resolve_singleton_skip honours that and returns None.
                skip = _resolve_singleton_skip(
                    config, current_host, no_redispatch=no_redispatch
                )
                # Cross-host dispatch branch (spec.host routing): a
                # registered-peer pin dispatches remotely; an UNKNOWN pin
                # fails loud with the registered-peer list (operator
                # directive 2026-07-10 — see _dispatch.try_dispatch).
                # Skipped when --no-redispatch is passed (peer-side
                # invocation uses this to prevent recursion) and when the
                # liveness skip above already answered.
                if not skip and not no_redispatch:
                    from ..._state.host_config import load as _load_host_config

                    peers = _load_host_config().peers
                    if try_dispatch(
                        config,
                        current_host,
                        peers,
                        dry_run=dry_run,
                        force=force,
                        engine=engine,
                        session_mode=session_mode,
                        resume_id=resume_id,
                    ):
                        continue
                if skip:
                    if as_json:
                        _emit_json(
                            {
                                "name": config.name,
                                "status": "skipped",
                                "reason": skip,
                                "dry_run": dry_run,
                            }
                        )
                    else:
                        # level="warning": the default info level hides
                        # this skip when SCITEX_LOGGING_LEVEL > INFO.
                        render_rich(f"[yellow]Skipping '{config.name}': {skip}[/yellow]", __name__, level="warning")
                    continue
                # Location reads as `host@<host-workdir>:<container-workdir>`.
                host = resolve_hostname() or "local"
                host_workdir = config.expanded_workdir
                container_workdir = config.apptainer.container_workdir
                location = f"{host}@{host_workdir}:{container_workdir}"
                # `--foreground --json` redirect: keep the JSON summary off
                # the runner's trailing-newline-less stdout line.
                json_stream_err = as_json and foreground and not dry_run

                def _emit(obj, _err=json_stream_err):
                    line = _json.dumps(obj, ensure_ascii=False)
                    if _err:
                        line = "\n" + line
                    if _err:
                        write_stream(line, sys.stderr)
                    else:
                        render_content(line)

                if not as_json:
                    verb_now = "dry-run" if dry_run else "starting"
                    system_msg(
                        f"[dim]{verb_now}[/dim] [bold]{config.name}[/bold] "
                        f"[dim]→ {location}[/dim]"
                    )
                    if no_preflight:
                        system_msg("preflight skipped (--no-preflight)", style="dim")
                    if force:
                        system_msg(
                            "force mode — stopping any existing instance first",
                            style="dim",
                        )
                    if session_mode:
                        msg = f"session override: claude.session = {session_mode}"
                        if resume_id:
                            msg += f", resume_id = {resume_id}"
                        system_msg(msg, style="dim")
                # No-Surprise: an INTERACTIVE operator launch first renders the
                # FULL effective plan (mounts, --pwd, env, skills, hooks,
                # prompts), then REFUSES without --yes — the codebase convention
                # for a significant action (no interactive click.confirm; the
                # plan is the preview, --yes is the confirmation). The gate is a
                # pure function that excludes every programmatic path, so the
                # supervisor / spawn-broker / scripts (non-tty, or --yes/
                # foreground/one-shot/broker-self) launch without refusal.
                if should_preview_and_require_yes(
                    yes=effective_yes,
                    dry_run=dry_run,
                    as_json=as_json,
                    foreground=foreground,
                    one_shot=one_shot,
                    broker_self=broker_self,
                    is_tty=sys.stdin.isatty(),
                ):
                    from .._explain import render_plan, render_plan_summary

                    no_log_files_for(config)
                    plan = (
                        render_plan(config, spec_path=Path(config_path))
                        if verbose
                        else render_plan_summary(config, spec_path=Path(config_path))
                    )
                    get_logger(__name__).info(plan)
                    system_msg(
                        f"refusing to start {config.name} without --yes/-y — the "
                        "plan above shows exactly what will mount and run; re-run "
                        "with --yes to launch.",
                        style="yellow",
                    )
                    # STARTUP_FAILED must never be minted for a decline (the
                    # host listen's only signal on this subprocess is its
                    # exit code, and this branch's sys.exit(1) below is
                    # indistinguishable from a real launch failure without
                    # this sentinel — see write_marker's guard).
                    system_msg(DECLINE_SENTINEL, style="warning")
                    refused = True
                    continue

                # Operator-facing --resume preflight (#192, Part B #3): when the
                # operator explicitly names a resume id, validate it against the
                # agent's projects store BEFORE launch. On a miss it fails loud
                # + informative (lists resumable conversations) so the choice is
                # explicit — never a silent fresh start. Skipped on --no-preflight
                # and dry-run.
                if (
                    resume_id
                    and (
                        should_preflight_claude_resume(config, resume_id)
                        or str(getattr(config, "harness", "")).lower() == "codex"
                    )
                    and not no_preflight
                    and not dry_run
                ):
                    from ._resume_preflight import preflight_resume_id

                    try:
                        current_host = resolve_hostname()
                    except RuntimeError:  # stx-allow: fallback (reason: hostname resolution failure — treat as local for the preflight)
                        current_host = ""
                    from ._host_chain import is_remote_placement

                    # A CHAIN that names this machine anywhere can degrade to
                    # a local start, so pre-flighting it as remote would
                    # validate the resume id against the wrong machine.
                    is_remote = is_remote_placement(
                        config.hosts_spec.host, current_host
                    )
                    if str(getattr(config, "harness", "")).lower() == "codex":
                        from ._native_resume_preflight import preflight_native_resume_id

                        preflight_native_resume_id(
                            config, resume_id, is_remote=is_remote
                        )
                    else:
                        preflight_resume_id(
                            config,
                            resume_id,
                            is_remote=is_remote,
                            tail_lines=tail_lines,
                        )
                # Wall-clock stamp taken BEFORE the launch — heartbeat
                # freshness in the launch verdict is judged against it.
                _launched_at = time.time()
                # Long silent launch (boot drain / image / hooks can take
                # minutes): heartbeat progress lines while agent_start
                # blocks, human console only — never in --json, where
                # stdout must stay a pure envelope.
                with starting_progress(config.name, enabled=not as_json):
                    _outcome = agent_start(
                        config_path,
                        no_preflight=no_preflight,
                        force=force,
                        dry_run=dry_run,
                        session_override=session_mode,
                        resume_id_override=resume_id,
                        engine_override=engine,
                        probe_engine=probe_engine,
                        foreground=foreground,
                        one_shot=one_shot,
                        assume_yes=effective_yes,
                        strict_drift=strict_drift,
                    )
                _noop = outcome_kind(_outcome) == KIND_ALREADY_RUNNING
                # v4 step 1 — the launch VERDICT: the launch only counts
                # as STARTED once evidence shows the agent actually came
                # up; never SUCC on an unverified launch. Reporting
                # (human + --json) and the three-valued verdict live in
                # ``_start_verify_report``; a failed / unverifiable
                # launch flips the exit code below.
                from ._start_verify_report import report_start_result

                if not report_start_result(
                    config,
                    noop=_noop,
                    dry_run=dry_run,
                    foreground=foreground,
                    one_shot=one_shot,
                    as_json=as_json,
                    emit=_emit,
                    launched_at=_launched_at,
                    host=host,
                    host_workdir=host_workdir,
                    container_workdir=container_workdir,
                    location=location,
                ):
                    any_error = True
            except ResumePreflightError as exc:
                # Informative, operator-facing --resume miss (#192, Part B #3).
                # The message body IS the candidate listing + next-step hint;
                # print it cleanly without a traceback (it is not a crash, it
                # is a refusal to silently fresh-start).
                any_error = True
                if as_json:
                    _emit_json(
                        {
                            "name": raw_target,
                            "status": "resume-not-found",
                            "error": str(exc),
                            "dry_run": dry_run,
                        }
                    )
                else:
                    system_msg(str(exc), style="red")
            except NoHealthyAccountError as exc:
                # An EXPECTED, deliberately-raised refusal — not a crash. One
                # line naming the agent, the fault, and the fixing command;
                # the full per-account diagnosis stays one -v away.
                any_error = True
                if as_json:
                    _emit_json(
                        {
                            "name": raw_target,
                            "status": "no-healthy-account",
                            "error": str(exc),
                            "dry_run": dry_run,
                        }
                    )
                else:
                    system_msg(f"{raw_target}: {exc.brief}", style="red")
                    system_msg(str(exc), style="dim")
            except BindCapabilityError as exc:
                # A declared credential bind that cannot deliver (2026-08-09
                # gh hosts.yml incident). Deliberately raised, not a crash —
                # and the message body already names the agent, the spec file,
                # the host path, the lost capability and the fix. A traceback
                # would bury exactly the words the operator needs to read.
                any_error = True
                if as_json:
                    _emit_json(
                        {
                            "name": raw_target,
                            "status": "bind-cannot-deliver",
                            "error": str(exc),
                            "dry_run": dry_run,
                        }
                    )
                else:
                    system_msg(str(exc), style="red")
            except Exception as exc:
                any_error = True
                store_message = not_ready_message(exc)
                message = store_message or str(exc)
                if isinstance(exc, (FileNotFoundError, AmbiguousAgent)):
                    # Operator order (card
                    # sac-attach-agent-name-hints-20260919): a miss
                    # suggests, never auto-starts. The same helper as
                    # attach/stop/restart so the verbs cannot disagree.
                    try:
                        from ...config._name_hints import suggest_agent_names
                        from ...config._resolve import enumerate_agent_names

                        message += suggest_agent_names(
                            raw_target, enumerate_agent_names(), verb="start"
                        )
                    except Exception:  # stx-allow: fallback (reason: hint enrichment must never break the fail-loud refusal)
                        pass
                if as_json:
                    _emit_json(
                        {
                            "name": raw_target,
                            "status": "error",
                            "error": message,
                            "dry_run": dry_run,
                        }
                    )
                elif store_message:
                    # Verbatim: the logger could wrap or drop the command.
                    write_stream(f"{raw_target}: {message}", sys.stderr, flush=True)
                else:
                    system_msg(f"{raw_target}: {message}", style="red")
                    # A refused workdir is an answer, not a crash.
                    if not isinstance(exc, WorktreePolicyError):
                        traceback.print_exc()
    # Non-zero on a real failure OR on a shown-and-refused interactive launch
    # (nothing started without --yes) — so scripts/operators see it clearly.
    if any_error or refused:
        sys.exit(1)

    if multi_foreground and not dry_run:
        _multiplex_foreground_tails(single_targets)


__all__ = ["run_single_targets"]
