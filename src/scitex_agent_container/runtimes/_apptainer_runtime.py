"""Apptainer container runtime (F-CS18).

Mirrors :class:`runtimes.container.ContainerRuntime` but emits
``apptainer`` argv and tracks instances by PID rather than
container-ID — apptainer doesn't have a docker-style container daemon.

Lifecycle:

* ``start``       backgrounds ``apptainer exec`` with the SDK runner's
                  ``python -m`` invocation as the inner command;
                  captures the wrapping shell's PID into
                  ``<state_dir>/apptainer_pid``.
* ``stop``        ``kill <pid>`` (SIGTERM); ``kill -0`` to verify.
* ``is_running``  ``kill -0`` against the recorded PID.
* ``logs``        tail ``<state_dir>/stdout.log``.

Image resolution:

* ``spec.image`` ending in ``.sif``  → used directly.
* ``spec.image`` starting with ``docker://``  → first run lazily
  caches via ``apptainer build <cached>.sif docker://...`` (requires
  network egress, but no docker daemon).
* ``spec.apptainer.def_file``  → ``apptainer build <cached>.sif <def>``;
  takes precedence over ``spec.image`` when set.

The bind-mount + env shape mirrors ContainerRuntime: ``/work`` and
``/state`` come from the operator's host paths; HOME=/tmp avoids the
no-passwd-entry trap with non-1000 UIDs.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
from pathlib import Path

import scitex_logging as slogging

from ..config import AgentConfig
from ._apptainer_argv_record import write_redacted_argv as _write_redacted_argv

# Re-exported for back-compat — extracted to _apptainer_build, still
# imported here so existing `mod._build_sif_* / mod._safe_image_tag`
# references keep resolving.
from ._apptainer_build import (  # noqa: F401
    _build_sif_from_def,
    _build_sif_from_uri,
    _create_overlay_image,
    _listen_token_path,
    _read_listen_bearer,
    _safe_image_tag,
)
from ._apptainer_build import resolve_sif as _resolve_sif

# Task #21 split — argv assembly + module-level constants extracted to
# _apptainer_build_argv.py. Re-exported here so existing imports like
# ``from runtimes._apptainer_runtime import RUNNER_MODULE`` keep
# resolving (see _apptainer_build_argv module docstring for the
# motivation — pre-task-#21 this file was 47 lines over the 512-line
# cap; the bind/argv method was the dominant block, ~290 LoC).
from ._apptainer_build_argv import (  # noqa: F401
    QUOTA_CACHE_CONTAINER_PATH,
    QUOTA_CACHE_HOST_PATH_DEFAULT,
    QUOTA_CACHE_HOST_PATH_ENV,
    RUNNER_MODULE,
    _resolve_quota_cache_host_path,
)
from ._apptainer_build_argv import (
    build_run_argv as _build_run_argv_impl,
)
from ._pid_record import is_out_of_sight, is_recorded_process, record_pid
from ._process_exit import exited_within
from ._shutting_down import TEARDOWN_WAIT_S, wait_for_teardown
from .base import RuntimeBase

logger = slogging.getLogger(__name__)

DEFAULT_SIF_NAME = "scitex-agent-container.sif"

# State-dir sidecars. Mirrors the docker-runtime container_id pattern
# but tracks the wrapping shell's PID since apptainer doesn't have a
# container-daemon ID concept.
APPTAINER_PID_FILE = "apptainer_pid"
APPTAINER_LOG_FILE = "stdout.log"

# How long stop() waits after SIGTERM (about 2 s measured 2026-12-22).
_STOP_GRACE_S = 10.0


class ApptainerContainerRuntime(RuntimeBase):
    """Apptainer (Singularity) runtime — backgrounded ``apptainer exec``.

    Built for HPC compute nodes where docker isn't available. The
    operator declares ``spec.runtime: apptainer`` plus either a
    pre-built ``.sif`` path or a ``docker://`` URL apptainer can pull
    natively.
    """

    engine = "apptainer"
    stop_grace_s = _STOP_GRACE_S

    # ------------------------------------------------------------------
    # argv construction
    # ------------------------------------------------------------------

    def build_run_argv(
        self,
        config: AgentConfig,
        *,
        state_dir: Path,
        sif_path: Path,
        runner_argv: list[str] | None = None,
        write_secrets: bool = True,
    ) -> list[str]:
        """Render the ``apptainer exec`` argv.

        Pure function — no subprocess work. Caller backgrounds the
        result and writes its PID file. Implementation extracted to
        :func:`_apptainer_build_argv.build_run_argv` so this runtime
        module stays under the 512-line per-file cap (task #21 — the
        method's argv-assembly body was ~290 LoC).
        """
        return _build_run_argv_impl(
            config,
            state_dir=state_dir,
            sif_path=sif_path,
            runner_argv=runner_argv,
            one_shot=getattr(self, "_one_shot", False),
            write_secrets=write_secrets,
        )

    # ------------------------------------------------------------------
    # SIF resolution
    # ------------------------------------------------------------------

    def resolve_sif(self, config: AgentConfig) -> Path | None:
        """Return the local SIF path for ``config``, building if needed.

        Resolution order:
          1. ``spec.apptainer.def_file`` — build from this .def.
          2. ``spec.image`` is a local ``.sif`` path — use directly.
          3. ``spec.image`` starts with ``docker://`` — cache + build.

        Returns ``None`` on any unrecoverable error (build failed,
        unparseable image reference) so the caller can short-circuit
        ``start`` with a clear message.

        Thin delegate over :func:`_apptainer_build.resolve_sif` — this
        method only supplies the per-agent image cache dir.
        """
        if shutil.which("apptainer") is None:
            return None
        cache_dir = self._image_cache_dir(config)
        cache_dir.mkdir(parents=True, exist_ok=True)
        resolved = _resolve_sif(config, cache_dir)
        self._resolved_sif_path = resolved
        return resolved

    def resolved_image_identity(self) -> dict[str, str] | None:
        """Exact immutable artifact selected for this runtime's last launch."""
        path = getattr(self, "_resolved_sif_path", None)
        if path is None:
            return None
        from ._apptainer_image_ref import image_artifact_identity

        return image_artifact_identity(path)

    def resolved_storage_identity(self) -> dict[str, str] | None:
        """Exact write-heavy paths selected for this runtime's last launch."""
        value = getattr(self, "_resolved_launch_storage", None)
        return dict(value) if value is not None else None

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    def start(
        self,
        config: AgentConfig,
        no_preflight: bool = False,
        force: bool = False,
        dry_run: bool = False,
        foreground: bool = False,
        one_shot: bool = False,
    ) -> bool:
        del no_preflight
        from .._sandbox import (
            admit_sealed_run,
            runs_in_memory,
            show_in_memory_run,
        )

        admit_sealed_run(config, state_dir=None if dry_run else self._state_dir(config))
        if dry_run and runs_in_memory(config):
            return show_in_memory_run(config)
        from ._memory_scope import stated_limits

        # The definition is refused when it is loaded; this holds for a harness
        # that was chosen after that.
        for limit in stated_limits(config):
            raise RuntimeError(
                f"{config.name}: spec.apptainer.{limit} is applied only by the "
                "interactive runtime (runtime: tui); this agent would start "
                "without it"
            )
        self._one_shot = one_shot
        if shutil.which("apptainer") is None and not dry_run:
            # Fail loud (clew handoff 2026-05-31 P1): the silent
            # ``return False`` used to bubble up as a generic
            # ``Failed to start agent`` with no diagnostic. Name both
            # real causes — host install missing, or nested-SIF
            # without ``spec.apptainer.nested_mode: "escape"`` (P2).
            # ``dry_run`` bypasses the guard: dry-run only emits argv,
            # so a dev box / CI runner without apptainer can still
            # validate the argv path; the real run still raises.
            raise RuntimeError(
                "apptainer binary not found on $PATH — cannot start "
                f"agent '{config.name}'. Causes: (1) apptainer is not "
                "installed on this host (install via `apt-get install "
                "apptainer` or the apptainer/ppa); (2) running INSIDE "
                "a SIF that does not bundle apptainer on PATH, i.e. a "
                "nested-apptainer self-spawn without "
                '`spec.apptainer.nested_mode: "escape"` set in the '
                "agent's spec.yaml (escape forwards the inner "
                "`apptainer exec` to the bare host)."
            )

        state_dir = self._state_dir(config)
        state_dir.mkdir(parents=True, exist_ok=True)

        # Dry-run on a host without apptainer must still resolve a
        # local ``.sif`` path so the argv-emit completes — the class
        # wrapper short-circuits on missing apptainer, so bypass it.
        if dry_run and shutil.which("apptainer") is None:
            cache_dir = self._image_cache_dir(config)
            cache_dir.mkdir(parents=True, exist_ok=True)
            sif_path = _resolve_sif(config, cache_dir)
        else:
            sif_path = self.resolve_sif(config)
        if sif_path is None:
            return False

        if self.is_running(config):
            if not force:
                return False
            if not self.stop(config):
                logger.error(
                    "%s: nothing was started, because the previous container is "
                    "still running and a second one would use the same conversation",
                    config.name,
                )
                return False

        argv = self.build_run_argv(
            config,
            state_dir=state_dir,
            sif_path=sif_path,
            write_secrets=not dry_run,
        )
        if dry_run:
            _write_redacted_argv(state_dir / "apptainer_run.argv.txt", argv)
            return True

        # FREE-SPACE GUARANTEE — fail loud before starting a container onto a
        # host that cannot hold its scratch, rather than letting the agent
        # discover the shortfall mid-run as an opaque ENOSPC.
        #
        # HERE, past the dry_run return, for the same reason the overlay
        # reconcile below is here: `build_run_argv` is also called by
        # `sac agents explain` and by the dry-run path, and a read-only
        # command must not fail on a launch-time resource condition. It used
        # to live inside `tmpfs_workdir_flags`, which made `explain` unusable
        # on exactly the full host it would have helped diagnose, and wired
        # ~21 argv-building test files to ambient free disk.
        from ._apptainer_tmpfs import verify_tmpfs_headroom

        verify_tmpfs_headroom(config, state_dir)

        from ._launch_storage import launch_storage_identity, verify_launch_storage

        verify_launch_storage(argv)
        self._resolved_launch_storage = launch_storage_identity(argv)

        # /uvwork LIVES ON SCRATCH (ADR-0024) — create the bind source, and
        # REFUSE when this host has nowhere to put it.
        #
        # HERE for the same reason as the two neighbours: `build_run_argv`
        # emitted the bind read-only (it is reached by `sac agents explain`
        # and by the dry-run path above), so the mkdir and the refusal both
        # belong past the dry_run return. The directory created is the one
        # THIS argv mounts — the source is read back out of `argv` — so a
        # spec that declared its own /uvwork bind is left to its owner.
        from ._apptainer_scratch import ensure_uvwork_for_launch

        ensure_uvwork_for_launch(config, argv)

        # OVERLAY VENV INVALIDATION CONTRACT — an image rebuild must invalidate
        # the `venv-sac` slice of this agent's overlay, or the overlay's stale
        # site-packages shadow the new image forever. Contract, measurement and
        # refusal logic: `_maintenance/_overlay_venv_model.py`.
        #
        # HERE rather than inside `build_run_argv` for three reasons:
        #   1. `build_run_argv` is also called by `sac agents explain` and by
        #      the dry-run path above — a read-only command must not move files.
        #   2. This point is PAST the `is_running` guard, so sac has just
        #      established with its own instrument that no container of this
        #      agent has the overlay mounted. Doing this against a live mount is
        #      the one thing the rail must never do: from inside a container the
        #      rename becomes an overlayfs WHITEOUT that masks the SIF's clean
        #      files too, turning a recoverable shadow into a broken tree.
        #   3. `sif_path` is resolved here, and the RESOLVED target — not the
        #      stable `sac-base.sif` symlink name — is the identity key.
        # Never raises; the in-container boot assertion is the backstop.
        from .._maintenance._overlay_venv_invalidate import (
            reconcile_overlay_venv_for_launch,
        )

        reconcile_overlay_venv_for_launch(config, sif_path, state_dir)

        from ._overlay_mount_points import prepare_mount_points

        prepare_mount_points(argv)

        # Append the host ``~/.cargo/bin`` to the CONTAINER PATH via
        # apptainer's ``APPTAINERENV_APPEND_PATH`` directive, set on the
        # apptainer HOST process env (NOT a ``--env`` flag — that sets a
        # container var and ``--env PATH=...`` would clobber PATH). Lets
        # host-only cargo CLIs (e.g. rtk) resolve inside the container.
        # Skip-if-missing + append-not-clobber live in the pure helper.
        from ._apptainer_host_env import host_cargo_bin_append_env

        launch_env = {**os.environ, **host_cargo_bin_append_env(os.environ)}
        from ._cct_env_contract import scrub_retired_cct_env

        scrub_retired_cct_env(launch_env)

        # Jailed-capsule guardrail: strip the apptainer/singularity bind
        # env vars from the launch environment so NO env-injected bind
        # survives (--containall drops apptainer's DEFAULT auto-binds but
        # not an APPTAINER_BIND-injected one). build_run_argv already
        # fail-loud-rejects a forbidden env bind before we get here; this
        # scrub is the belt-and-suspenders removal for a jailed capsule.
        from ._apptainer_jail import is_jailed, scrub_bind_env

        if is_jailed(config):
            scrub_bind_env(launch_env)

        from ._private_python_gate import assert_private_python_runs

        assert_private_python_runs(config, argv, env=launch_env)

        # Per-agent caller credential (_listen.agent_tokens): the argv build
        # only STAGED a token; activate it here, on the real start only — past
        # the dry-run return, the already-running guard and every refusal
        # above — so `explain` / `--dry-run` never rotate a live agent's token.
        # The Codex login of the agent's home changes here for the same reason.
        from .._listen.agent_tokens import commit_agent_token
        from ._apptainer_codex_env import prepare_codex_home

        prepare_codex_home(config, state_dir)
        commit_agent_token(config.name, state_dir=state_dir)

        if foreground:
            return subprocess.run(argv, env=launch_env).returncode == 0

        # Background as a detached child process; capture stdout/stderr
        # to a single tail-able log file. The wrapping shell's PID is
        # what we kill on stop.
        log_path = state_dir / APPTAINER_LOG_FILE
        from .._lifecycle._launch_fatal import LAUNCH_MARKER

        with open(log_path, "ab") as logfh:
            logfh.write(f"{LAUNCH_MARKER}\n".encode())
            logfh.flush()
            proc = subprocess.Popen(
                argv,
                stdout=logfh,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                env=launch_env,
            )
        record_pid(state_dir / APPTAINER_PID_FILE, proc.pid)
        return True

    def _is_out_of_sight(self, config: AgentConfig) -> bool:
        return is_out_of_sight(self._state_dir(config) / APPTAINER_PID_FILE)

    def stop(self, config: AgentConfig) -> bool:
        if self._is_out_of_sight(config):
            logger.error(
                "%s: this container cannot see the processes of the host, so "
                "nothing was stopped. Run the command on the host.",
                config.name,
            )
            return False
        pid = self._read_pid(config)
        if pid is None:
            return True
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        # The pid file goes only once the process has gone: is_running() reads
        # it, and a restart that finds it missing starts a second container on
        # the overlay the first one still has mounted.
        if exited_within(pid, self.stop_grace_s):
            (self._state_dir(config) / APPTAINER_PID_FILE).unlink(missing_ok=True)
            return True
        logger.warning(
            "%s: pid %s is still running %.0f s after SIGTERM",
            config.name,
            pid,
            self.stop_grace_s,
        )
        return False

    def wait_for_teardown(
        self, config: AgentConfig, timeout_s: float = TEARDOWN_WAIT_S
    ) -> None:
        """Let the container of an agent that has ended finish shutting down."""
        pid = self._read_pid(config)
        if pid is not None:
            state_dir = self._state_dir(config)
            wait_for_teardown(
                config.name, pid, state_dir, state_dir / APPTAINER_PID_FILE, timeout_s
            )

    def is_running(self, config: AgentConfig) -> bool:
        if self._is_out_of_sight(config):
            return True  # unknown; "no" would start a second one
        pid = self._read_pid(config)
        if pid is None:
            return False
        try:
            os.kill(pid, 0)
            return True
        except (OSError, ProcessLookupError):
            return False

    def agent_pid(self, config: AgentConfig) -> int | None:
        """The long-lived ``apptainer`` process pid (``RuntimeBase`` seam).

        This is EXACTLY the pid :meth:`is_running` above probes with
        ``os.kill(pid, 0)``: the ``apptainer`` process ``start`` launched
        with ``start_new_session=True`` and persisted to
        ``<state_dir>/apptainer_pid``. It is the container process
        itself — it lives for the whole session, so it is the correct
        value for ``instances.pid``, and reusing ``_read_pid`` here means
        the registry and ``is_running`` can never disagree about which
        pid represents this agent.
        """
        return self._read_pid(config)

    def logs(self, config: AgentConfig, lines: int = 50) -> str:
        log_path = self._state_dir(config) / APPTAINER_LOG_FILE
        if not log_path.is_file():
            return ""
        try:
            text = log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        all_lines = text.splitlines()
        return "\n".join(all_lines[-lines:])

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------

    @staticmethod
    def _state_dir(config: AgentConfig) -> Path:
        from .._runners import claude_session as _runner
        from ._sdk_common import project_runtime_root

        return _runner.state_dir_for(config.name, root=project_runtime_root(config))

    def _read_pid(self, config: AgentConfig) -> int | None:
        path = self._state_dir(config) / APPTAINER_PID_FILE
        if not path.is_file() or is_out_of_sight(path):
            return None
        try:
            pid = int(path.read_text(encoding="utf-8").strip())
            os.kill(pid, 0)
        except ProcessLookupError:
            return pid
        except (ValueError, OSError):
            return None
        # The number is in use, but after a reboot by some other process.
        # Apptainer renames itself "Apptainer runtime parent".
        ours = is_recorded_process(
            path,
            pid,
            lambda argv: "apptainer" in " ".join(argv).lower(),
            log=path.with_name(APPTAINER_LOG_FILE),
        )
        return pid if ours else None

    def _image_cache_dir(self, config: AgentConfig) -> Path:
        """Per-host SIF cache. Lives under the per-agent state dir so
        cleanup follows the agent's lifecycle."""
        return self._state_dir(config) / "images"


__all__ = [
    "ApptainerContainerRuntime",
    "APPTAINER_PID_FILE",
    "APPTAINER_LOG_FILE",
]
