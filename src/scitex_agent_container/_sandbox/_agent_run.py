"""One task for one sealed agent — ``sac sandbox exec-agent``.

    sac sandbox exec-agent NAME --input DIR --prompt-file FILE \\
        --expect FILE [--expect FILE ...] --out DIR --timeout S [--json]

The agent definition names no paper, no folder and no task, so one committed
definition serves many tasks, also at the same time. Each call derives a
one-time instance of it (:func:`task_config`): its own name, ``/task`` as the
working directory, and the harness in the mode that reads one task on stdin
(:mod:`._one_task`). The program ends by itself when the task is done, so
nobody watches a screen.

The agent sees::

    /task/inputs/    the --input folder, read-only
    /task/outputs/   empty and writable; the --expect files belong here
    /task/task.md    the --prompt-file, read-only

The seal, the size cap, the deadline and ``outcome.json`` are those of every
sealed run (:mod:`._run`, :mod:`._supervisor`). ``--out`` appears as the last
step, complete, and is never written into when it already exists.

sac checks that the expected files exist. What is in them is the caller's
business.
"""

from __future__ import annotations

import copy
import hashlib
import os
import secrets
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from ._layout import RunPaths, run_link
from ._one_task import closing_record, conversation_dir, harness_of, set_one_task
from ._outcome import atomic_write_json, atomic_write_text, read_json

__all__ = [
    "C_TASK",
    "EXIT_CODES",
    "AgentTask",
    "TaskResult",
    "build_task",
    "admit_start",
    "input_hashes",
    "run_agent_task",
    "task_config",
]

C_TASK = "/task"
#: What the exit status of the command means.
EXIT_CODES = {
    "finished": 0,
    "file-missing": 3,
    "agent-failed": 4,
    "could-not-start": 96,
    "timeout": 124,
}
#: The harnesses that can work on one task and end.
_HARNESSES = ("anthropic", "codex")


@dataclass(frozen=True)
class AgentTask:
    """A validated ``sac sandbox exec-agent`` call."""

    config: Any
    input_dir: Path
    prompt: str
    expect: tuple[str, ...]
    out: Path
    timeout_s: float


@dataclass
class TaskResult:
    """What happened; ``record`` is ``result.json`` and the ``--json`` output."""

    status: str
    reason: str
    record: dict = field(default_factory=dict)

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.status]


def _bad(msg: str) -> ValueError:
    return ValueError(f"sac sandbox exec-agent: {msg}")


def _files(root: Path) -> list[Path]:
    """Every regular file below ``root``; links are left out, never followed."""
    found = []
    for folder, dirs, names in os.walk(root, followlinks=False):
        dirs.sort()
        for name in sorted(names):
            path = Path(folder) / name
            if path.is_file() and not path.is_symlink():
                found.append(path)
    return found


def _links(root: Path) -> list[Path]:
    """Every symbolic link below ``root``."""
    return [
        Path(folder) / name
        for folder, dirs, names in os.walk(root, followlinks=False)
        for name in sorted([*dirs, *names])
        if (Path(folder) / name).is_symlink()
    ]


def input_hashes(root: Path) -> str:
    """``sha256sum`` lines for every file below ``root``."""
    lines = []
    for path in _files(root):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.relative_to(root)}\n")
    return "".join(lines)


def _check_expect(name: str) -> str:
    path = PurePosixPath(name)
    if not name or path.is_absolute() or ".." in path.parts or str(path) == ".":
        raise _bad(f"--expect {name!r} must be a file name below outputs/")
    return str(path)


def build_task(
    config: Any,
    *,
    input_dir: str | Path,
    prompt: str,
    expect: tuple[str, ...] | list[str],
    out: str | Path,
    timeout_s: float,
) -> AgentTask:
    """Validate every input; raises ``ValueError`` naming the bad one."""
    name = getattr(config, "name", "?")
    if getattr(config, "sandbox", None) is None:
        raise _bad(f"{name} is not a sealed agent (its spec has no `sandbox:`)")
    if harness_of(config) not in _HARNESSES:
        raise _bad(
            f"{name} uses {harness_of(config)!r}; only Claude Code and Codex agents "
            "can run one task"
        )
    from ..runtimes._memory_scope import stated_limits

    for limit in stated_limits(config):
        raise _bad(
            f"{name} sets spec.apptainer.{limit}, which is applied only by "
            "`sac agents start`; the task would run without it"
        )
    source = Path(input_dir).expanduser().resolve()
    if not source.is_dir():
        raise _bad(f"--input {str(input_dir)!r} is not a folder")
    links = _links(source)
    if links:
        raise _bad(
            f"--input holds a symbolic link ({links[0].relative_to(source)}); the "
            "agent could not follow it. Put the file itself there"
        )
    if not prompt.strip():
        raise _bad("the task (--prompt-file) is empty")
    if not expect:
        raise _bad("name at least one result file (--expect)")
    if float(timeout_s) <= 0:
        raise _bad("--timeout must be > 0 seconds")
    target = Path(out).expanduser().absolute()
    if os.path.lexists(target):
        raise _bad(f"--out {str(target)!r} already exists")
    if not target.parent.is_dir():
        raise _bad(f"--out: the folder {str(target.parent)!r} does not exist")
    return AgentTask(
        config=config,
        input_dir=source,
        prompt=prompt,
        expect=tuple(dict.fromkeys(_check_expect(e) for e in expect)),
        out=target,
        timeout_s=float(timeout_s),
    )


def admit_start(config: Any, config_path: str) -> None:
    """The gates of ``sac agents start`` that a single task needs too.

    A committed definition, declared home layers, the engine, an account that
    is not at its limit, and the permission to start an agent. Left out are the
    ones about being reachable (board identity, ports, messaging).
    """
    from .._lifecycle._engine_select import select_engine_at_start
    from .._lifecycle._layers_preflight import check_to_home_layers_at_launch
    from .._lifecycle._spawn_gate import enforce_spawn_gate
    from .._lifecycle._start_preflight import (
        _check_spec_source_drift_at_launch,
        _rotate_to_healthy_account,
    )
    from ._run import admit_sealed_run

    admit_sealed_run(config)
    _check_spec_source_drift_at_launch(config_path, config.name, None)
    check_to_home_layers_at_launch(config)
    # The stay on another engine is one of the long-running agent, not of a task.
    select_engine_at_start(config, None, follow_stay=False)
    admit_sealed_run(config)  # again: the engine can bring a login of its own
    _rotate_to_healthy_account(config)
    enforce_spawn_gate(config.name)


def _named(config: Any, name: str) -> Any:
    one = copy.deepcopy(config)
    one.name = name
    return one


def task_config(config: Any, name: str, task_dir: Path, input_dir: Path) -> Any:
    """The one-time instance of ``config`` that runs a single task."""
    one = _named(config, name)
    one.workdir = C_TASK
    one.apptainer.binds = [
        *(one.apptainer.binds or []),
        # The parent first: apptainer mounts in this order.
        f"{task_dir}:{C_TASK}:ro",
        f"{input_dir}:{C_TASK}/inputs:ro",
        f"{task_dir / 'outputs'}:{C_TASK}/outputs:rw",
    ]
    set_one_task(one, f"{C_TASK}/task.md")
    return one


def _definition(config: Any) -> dict:
    """Which definition ran: its folder and the commit it was started from."""
    folder = Path(getattr(config, "config_path", "") or ".").resolve().parent
    done = subprocess.run(
        ["git", "-C", str(folder), "log", "-1", "--format=%H", "--", "."],
        capture_output=True,
        text=True,
        check=False,
    )
    return {"folder": str(folder), "commit": done.stdout.strip() or None}


def _answer(config: Any, rp: RunPaths) -> dict:
    """The closing record of the harness; ``{}`` when it printed none."""
    log = rp.out / "stdout.log"
    text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
    return closing_record(config, text)


def _judge(status: int, answer: dict, missing: list[str]) -> tuple[str, str]:
    """(status word, reason) of a run that was started."""
    if status == EXIT_CODES["timeout"]:
        return "timeout", "the time was over before the agent had finished"
    if status == EXIT_CODES["could-not-start"]:
        return "could-not-start", "the container did not start; see evidence/"
    if status != 0 or not answer or answer.get("is_error"):
        said = str(answer.get("result") or "no closing record")[:300]
        return "agent-failed", f"the agent ended with status {status}: {said}"
    if missing:
        return "file-missing", "not written: " + ", ".join(missing)
    return "finished", "every expected file is there"


def _usage(answer: dict) -> dict:
    """Working time and token counts, as the harness reported them."""
    return {
        "duration_ms": answer.get("duration_ms"),
        "duration_api_ms": answer.get("duration_api_ms"),
        "turns": answer.get("num_turns"),
        "tokens": answer.get("modelUsage") or answer.get("usage"),
    }


def _missing(outputs: Path, expect: tuple[str, ...]) -> list[str]:
    missing = []
    for name in expect:
        path = outputs / name
        inside = path.resolve().is_relative_to(outputs.resolve())
        if path.is_symlink() or not inside or not path.is_file():
            missing.append(name)
        elif path.stat().st_size == 0:
            missing.append(name)
    return missing


def _collect(rp: RunPaths, outputs: Path, talk: Path, part: Path) -> None:
    """Copy results and evidence into ``part``; links are not followed."""
    for path in _files(outputs):
        target = part / "outputs" / path.relative_to(outputs)
        target.parent.mkdir(parents=True, exist_ok=True)
        path.chmod(0o600)  # ours, whatever mode the agent left
        shutil.copyfile(path, target)
    evidence = part / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    for path in sorted(rp.out.glob("egress_*.jsonl")) + [
        rp.out / "stdout.log",
        rp.out / "stderr.log",
    ]:
        if path.is_file():
            shutil.copyfile(path, evidence / path.name)
    if talk.is_dir() and not talk.is_symlink():
        for path in _files(talk):
            target = evidence / "conversation" / path.relative_to(talk)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)


def _supervise(config: Any, state_dir: Path, timeout_s: float) -> int:
    """Start the prepared instance in the foreground; the container's status."""
    from ..runtimes._apptainer_build_argv import build_run_argv
    from ..runtimes._apptainer_codex_env import prepare_codex_home
    from ..runtimes._apptainer_runtime import ApptainerContainerRuntime
    from ._env_policy import allowed_env_names
    from ._memory import SandboxRunError
    from ._run import check_in_memory
    from ._supervisor import SuperviseOptions, rewrite_run_paths, supervise

    image = ApptainerContainerRuntime().resolve_sif(config)
    if image is None or shutil.which("apptainer") is None:
        raise SandboxRunError("apptainer or the image is missing on this host")
    # Refuse early; build_run_argv checks again where it writes the sign-in.
    check_in_memory(config.sandbox, Path(os.readlink(run_link(state_dir))), state_dir)
    argv = build_run_argv(config, state_dir=state_dir, sif_path=image, tui=True)
    prepare_codex_home(config, state_dir)
    link = run_link(state_dir)
    run_dir = link.resolve()
    rp = RunPaths(run_dir)
    sb = config.sandbox
    return supervise(
        run_dir,
        rewrite_run_paths(
            argv, {str(link): str(run_dir), str(state_dir / "home"): str(rp.home)}
        ),
        SuperviseOptions(
            image=str(image),
            egress_allow=sb.egress_allow,
            egress_forward=sb.egress_forward_targets,
            allow_env=allowed_env_names(config),
            size_mb=sb.run_size_mb,
            in_memory=sb.run_in_memory,
            scrub_roots=(state_dir.resolve(), rp.home.resolve()),
            timeout_s=timeout_s,
            tee=True,
            echo=False,
            stop_by="caller",
        ),
    )


def run_agent_task(task: AgentTask, *, launch: Any = _supervise) -> TaskResult:
    """Prepare, run and hand over ONE task; ``--out`` appears as the last step."""
    from ..runtimes._tui_session_support import state_dir_for_config
    from ..runtimes._tui_workspace import materialize_workspace
    from ._run import admit_sealed_run, begin_run, end_run

    name = f"{task.config.name}-{secrets.token_hex(4)}"
    state_dir = state_dir_for_config(_named(task.config, name)).expanduser()
    admit_sealed_run(task.config, state_dir=state_dir)
    part = task.out.with_name(f".{task.out.name}.part-{secrets.token_hex(3)}")
    hashes = input_hashes(task.input_dir)
    try:
        run_dir = begin_run(_named(task.config, name), state_dir)
        rp = RunPaths(run_dir)
        # Inside the run folder, so that run.size counts what the agent writes.
        task_dir = rp.root / "task"
        outputs = task_dir / "outputs"
        for folder in (task_dir / "inputs", outputs):
            folder.mkdir(parents=True)
        atomic_write_text(task_dir / "task.md", task.prompt)
        config = task_config(task.config, name, task_dir, task.input_dir)
        materialize_workspace(config, state_dir_for_config=state_dir_for_config)
        status = launch(config, state_dir, task.timeout_s)
        answer = _answer(config, rp)
        verdict, reason = _judge(status, answer, _missing(outputs, task.expect))
        left_out = [str(p.relative_to(outputs)) for p in _links(outputs)]
        part.mkdir(mode=0o700)
        _collect(rp, outputs, conversation_dir(config, rp.home, state_dir), part)
        shutil.rmtree(task_dir)
        outcome = end_run(config, state_dir) or {}
    finally:
        end_run(task.config, state_dir)  # idempotent; also removes the secrets
        shutil.rmtree(state_dir, ignore_errors=True)
    record = {
        "status": verdict,
        "exit_code": EXIT_CODES[verdict],
        "reason": reason,
        "agent": task.config.name,
        "run_id": outcome.get("run_id"),
        "run_dir": str(run_dir),
        "out": str(task.out),
        "expected": list(task.expect),
        "started_at": outcome.get("started_at"),
        "ended_at": outcome.get("ended_at"),
        "usage": _usage(answer),
        "definition": _definition(task.config),
        "image": outcome.get("image"),
        "left_out_links": left_out,
    }
    evidence = part / "evidence"
    atomic_write_json(evidence / "outcome.json", read_json(rp.outcome) or outcome)
    atomic_write_text(evidence / "inputs.sha256", hashes)
    atomic_write_text(evidence / "task.md", task.prompt)
    atomic_write_json(part / "result.json", record)
    os.rename(part, task.out)
    return TaskResult(status=verdict, reason=reason, record=record)
