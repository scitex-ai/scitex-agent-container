"""``sac sandbox`` noun group — sealed runs that end by themselves.

``sac sandbox exec`` runs ONE plain command (no harness, no model key) with
the guarantees of a sealed agent (``spec.sandbox``): ``--network none`` +
the allowlisting egress proxy, the env seal, a fresh writable layer per run
on durable disk, and ``<run_dir>/out/outcome.json``. See
:mod:`scitex_agent_container._sandbox._exec` and ``docs/sandbox.md``.

``sac sandbox exec-agent`` gives ONE task to a sealed agent and hands over the
result folder (:mod:`scitex_agent_container._sandbox._agent_run`).
"""

from __future__ import annotations

import json
import os
import shutil

import click

__all__ = ["sandbox_group"]


@click.group(
    "sandbox",
    context_settings={"help_option_names": ["-h", "--help"]},
)
def sandbox_group() -> None:
    """Sealed runs of one command, or of one task for a sealed agent.

    \b
    Examples:
      $ sac sandbox exec --image ./img.sif --run-root /scratch/$USER/runs \\
            --timeout 60 -- python3 -c 'print(1+1)'
      $ sac sandbox exec-agent reviewer --input ./paper --prompt-file task.md \\
            --expect report.md --out ./review-1 --timeout 1800
    """


@sandbox_group.command(
    "exec",
    context_settings={
        "ignore_unknown_options": True,
        "allow_interspersed_args": False,
        "help_option_names": ["-h", "--help"],
    },
)
@click.option("--image", required=True, help="SIF image the command runs in.")
@click.option(
    "--run-root",
    required=True,
    help="Durable dir for run layers (/tmp, /var/tmp, /dev/shm, /run refused).",
)
@click.option(
    "--timeout",
    "timeout_s",
    type=float,
    required=True,
    help="Wall-clock limit in seconds; on expiry the run is stopped (exit 124).",
)
@click.option(
    "--egress-allow",
    multiple=True,
    metavar="HOST:PORT",
    help="Reachable host:port (repeatable); a name, not an IP address. "
    "Default: no egress at all.",
)
@click.option(
    "--egress-forward",
    multiple=True,
    metavar="127.0.0.1:LPORT=IP:PORT",
    help="Plain-TCP forward (repeatable): the command reaches 127.0.0.1:LPORT, "
    "carried to exactly IP:PORT through the logging host proxy (e.g. a "
    "plain-HTTP model server on a host-loopback tunnel).",
)
@click.option(
    "--bind",
    "binds",
    multiple=True,
    metavar="SRC:DST[:ro|rw]",
    help="Host path to mount (repeatable); read-only unless ':rw'.",
)
@click.option(
    "--env-allow",
    multiple=True,
    metavar="NAME",
    help="Caller env var passed through by name (repeatable).",
)
@click.option(
    "--size-mb",
    type=int,
    default=4_096,
    show_default=True,
    help="Cap on the run's writable layers (overlay + $HOME + /tmp).",
)
@click.option(
    "--after",
    type=click.Choice(["archive", "remove"]),
    default="archive",
    show_default=True,
    help="Keep (archive) or delete (remove) the run's layers; out/ is always kept.",
)
@click.option(
    "--name",
    default="exec",
    show_default=True,
    help="Run group: <run-root>/<name>/<run_id>.",
)
@click.option("--pwd", default=None, help="Working directory inside the container.")
@click.option("--dry-run", is_flag=True, help="Print the plan as JSON; run nothing.")
@click.argument("argv", nargs=-1, type=click.UNPROCESSED, required=True)
def sandbox_exec(
    image, run_root, timeout_s, egress_allow, egress_forward, binds, env_allow,
    size_mb, after,
    name, pwd, dry_run, argv,
) -> None:  # fmt: skip
    """Run ARGV sealed: no network but --egress-allow, no host env but --env-allow.

    The command's stdout/stderr stream to this terminal AND to
    <run_dir>/out/stdout.log / stderr.log; sac exits with the command's
    status (124 on --timeout, 96 when the run could not start).
    <run_dir>/out/outcome.json records timestamps, exit, image sha256, SAC
    version, env NAMES, egress allowed/blocked logs and files written.

    \b
    Examples:
      $ sac sandbox exec --image ./img.sif --run-root /scratch/$USER/runs \\
            --timeout 600 --bind $PWD/bundle:/bundle --pwd /bundle \\
            --egress-allow pypi.org:443 \\
            --egress-allow files.pythonhosted.org:443 -- clew bundle rerun .
    """
    from .._sandbox._exec import build_request, caller_env, plan, run_exec
    from .._sandbox._run import SandboxRunError

    try:
        req = build_request(
            # A plan needs no runtime; a run refuses without one.
            apptainer=shutil.which("apptainer") or ("apptainer" if dry_run else None),
            image=image,
            argv=list(argv),
            run_root=run_root,
            timeout_s=timeout_s,
            egress_allow=egress_allow,
            egress_forward=egress_forward,
            binds=binds,
            env_allow=env_allow,
            size_mb=size_mb,
            after=after,
            name=name,
            pwd=pwd,
        )
        caller_env(req, os.environ)  # a value apptainer would rewrite is refused here
    except ValueError as exc:
        raise click.UsageError(str(exc)) from exc
    if dry_run:
        click.echo(json.dumps(plan(req), indent=2))
        return
    try:
        result = run_exec(req, os.environ)
    except (SandboxRunError, ValueError, OSError) as exc:
        click.echo(f"[sac-sandbox] {exc}", err=True)
        raise SystemExit(96) from exc
    click.echo(
        f"[sac-sandbox] exit {result.status}; outcome: "
        f"{result.run_dir / 'out' / 'outcome.json'}",
        err=True,
    )
    raise SystemExit(result.status)


@sandbox_group.command("exec-agent")
@click.argument("name")
@click.option(
    "--input",
    "input_dir",
    required=True,
    type=click.Path(),
    help="Folder the agent reads, as /task/inputs (read-only).",
)
@click.option(
    "--prompt-file",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="The task, as text.",
)
@click.option(
    "--expect",
    multiple=True,
    required=True,
    metavar="FILE",
    help="File the agent must write to /task/outputs (repeatable).",
)
@click.option(
    "--out",
    required=True,
    type=click.Path(),
    help="New folder for the results; refused when it exists.",
)
@click.option(
    "--timeout",
    "timeout_s",
    type=float,
    required=True,
    help="Wall-clock limit in seconds.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the result as JSON.")
def sandbox_exec_agent(
    name, input_dir, prompt_file, expect, out, timeout_s, as_json
) -> None:
    """Give ONE task to the sealed agent NAME and wait for the result.

    \b
    OUT appears when the run is over:
      outputs/      what the agent wrote
      evidence/     conversation, network log, outcome.json, input sha256
      result.json   status, reason, working time, token counts

    \b
    Exit status: 0 finished; 3 an expected file is missing; 4 the agent
    failed; 96 could not start; 124 time over; 2 wrong use. sac does not look
    into the files.

    \b
    Example:
      $ sac sandbox exec-agent reviewer --input ./paper --prompt-file task.md \\
            --expect report.md --expect report.json --out ./review-1 \\
            --timeout 1800 --json
    """
    from pathlib import Path

    from .._sandbox import admit_sealed_run
    from .._sandbox._agent_run import (
        EXIT_CODES,
        admit_start,
        build_task,
        run_agent_task,
    )
    from ..config import load_config
    from ..config._resolve import resolve_config

    status = "could-not-start"
    try:
        path = resolve_config(name)
        config = load_config(path)
    except (ValueError, FileNotFoundError) as exc:
        raise click.UsageError(str(exc)) from exc
    try:
        admit_sealed_run(config)
        try:
            task = build_task(
                config,
                input_dir=input_dir,
                prompt=Path(prompt_file).read_text(encoding="utf-8"),
                expect=expect,
                out=out,
                timeout_s=timeout_s,
            )
        except (ValueError, FileNotFoundError) as exc:
            raise click.UsageError(str(exc)) from exc
        admit_start(config, path)
        result = run_agent_task(task)
        status, reason, record = result.status, result.reason, result.record
    except click.UsageError:
        raise
    except Exception as exc:  # every refusal reaches the caller as a record
        reason = str(exc)
        record = {
            "status": status,
            "exit_code": EXIT_CODES[status],
            "reason": reason,
            "agent": config.name,
        }
    if as_json:
        click.echo(json.dumps(record, indent=2))
    click.echo(f"[sac-sandbox] {status}: {reason}", err=True)
    raise SystemExit(EXIT_CODES[status])
