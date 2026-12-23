"""Abstract base class for agent runtimes."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from ..config import AgentConfig


class RuntimeBase(ABC):
    """Interface that all runtime adapters must implement."""

    @abstractmethod
    def start(
        self,
        config: AgentConfig,
        no_preflight: bool = False,
        force: bool = False,
        dry_run: bool = False,
        foreground: bool = False,
    ) -> bool:
        """Start an agent. Returns True on success.

        ``force=True`` instructs the runtime to stop any existing
        instance before starting, and (for dispatchers like SSHRemote)
        to relay ``--force`` to the downstream CLI.

        ``dry_run=True`` instructs the runtime to materialize the
        workspace (CLAUDE.md, .mcp.json, .env, settings.json) but to
        skip launching the multiplexer / agent process. Runtimes that
        cannot meaningfully dry-run should raise ``NotImplementedError``.

        ``foreground=True`` instructs the runtime to keep the agent
        attached to the caller's terminal (no detach, stdio inherited)
        and block until the agent exits. Runtimes that have no
        meaningful foreground mode (e.g. screen / tmux runtimes whose
        whole point is detachment) ignore this flag.
        """
        ...

    @abstractmethod
    def stop(self, config: AgentConfig) -> bool:
        """Stop a running agent. Returns True on success."""
        ...

    @abstractmethod
    def is_running(self, config: AgentConfig) -> bool:
        """Check if the agent is currently running."""
        ...

    @abstractmethod
    def logs(self, config: AgentConfig, lines: int = 50) -> str:
        """Retrieve recent output from the agent."""
        ...

    def agent_pid(self, config: AgentConfig) -> int | None:
        """Return the LONG-LIVED OS pid backing the agent, or ``None``.

        This is the pid ``instances.pid`` records (see
        :func:`_lifecycle._instances.record_local_instance`), and the
        contract is deliberately narrow: return the SAME pid this
        runtime's own :meth:`is_running` keys its liveness verdict on —
        the process that stays alive for the whole session — never the
        launcher.

        The distinction is load-bearing. A launcher pid is WRONG here: a
        TUI agent's launcher spawns a tmux session and exits within
        seconds, so recording it would store a pid that is dead almost
        immediately, and every consumer probing it (``os.kill(pid, 0)``
        in :func:`_state.state_store_gc.gc_dead_instances`,
        :func:`_lifecycle._stale_lease.clear_stale_instance_lease`,
        :func:`cli_pkg._send_diagnosis.diagnose_send_failure`) would
        report a LIVE agent as dead.

        NOT abstract, and the default is ``None`` ON PURPOSE. A runtime
        that cannot name a long-lived local pid (docker / podman /
        SSHRemote — the process lives in another namespace or on another
        host) MUST leave this ``None``. ``None`` is honestly "unknown"
        and every consumer treats it as such; a plausible-but-wrong pid
        is strictly worse, because pids are REUSED — a stale one can be
        recycled by an unrelated process and would then vouch for a dead
        agent as alive.
        """
        del config
        return None

    def wait_for_teardown(self, config: AgentConfig) -> None:
        """Let the container of an agent that has ended finish shutting down.

        Nothing to wait for by default. A runtime that wraps another one must
        pass the call on, or a start reports the ended agent as running.
        """
        del config

    def session_name(self, config: AgentConfig) -> str | None:
        """Return the multiplexer session this runtime launches into, or ``None``.

        This is the string ``instances.screen`` records (see
        :func:`_lifecycle._instances.record_local_instance`), and it must
        be THE SAME value the runtime passes to ``tmux new-session -s``
        rather than a name re-derived from a convention, which is free to
        drift from what was actually launched.

        Why the column has to be filled: ``screen`` is the only column in
        ``instances`` naming a thing the OS can be asked about
        independently of sac's own bookkeeping. Without it every "did this
        agent cycle?" question can only be answered by re-reading the rows
        sac itself just wrote, which is not evidence but an echo. Measured
        2026-08-14 on scitex-compute-04: three ``instances`` rows, every
        one with ``screen`` NULL, while the single real tmux session had
        been alive and untouched since the previous day — and ``sac agents
        restart`` compared the ids it had just minted and printed
        ``verified: ... is a NEW run`` over a process it never touched.

        NOT abstract, and the default is ``None`` ON PURPOSE — the same
        contract as :meth:`agent_pid`. A runtime with no multiplexer
        session (the SDK / apptainer runtimes run a bare container
        process; SSHRemote's session lives on another host) MUST leave
        this ``None``. ``None`` reads downstream as "cannot verify", which
        is honest; a guessed name would read as a verified one.
        """
        del config
        return None

    def control_state(self, config: AgentConfig) -> dict[str, Any] | None:
        """Return an optional, harness-neutral turn-admission observation.

        Most runtimes have no additional control-plane state beyond liveness,
        so absence is the honest default.  Adapters may publish states such as
        ``stale_latched`` without teaching SAC status about harness internals.
        """
        del config
        return None

    def observe_control_state(self, config: AgentConfig) -> dict[str, Any] | None:
        """Return passive status evidence without attaching to a native session.

        Observation-only adapters retain their existing control-state contract.
        An adapter whose control snapshot attaches or mutates must override this
        seam and leave unavailable passive fields explicitly unknown.
        """
        return self.control_state(config)

    def recover_turn_admission(self, config: AgentConfig) -> bool | None:
        """Ask an adapter to recover its current session in place.

        ``None`` means unsupported.  Implementations must not restart the
        process or replace session/incarnation identity.
        """
        del config
        return None

    def disable_periodic_turns(self, config: AgentConfig) -> bool | None:
        """Remove adapter-owned periodic admission; ``None`` if unsupported."""
        del config
        return None
