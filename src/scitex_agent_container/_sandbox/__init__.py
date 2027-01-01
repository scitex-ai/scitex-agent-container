"""Sealed runs (``spec.sandbox``): egress allowlist, env seal, per-run reset, outcome.

See :mod:`._spec` for the contract, :mod:`._layout` for the on-disk layout,
:mod:`.netgw` + :mod:`._proxy` for the egress mechanism (container
``--network none`` + an in-container user/net namespace whose only way out is
a CONNECT relay to a host-side allowlisting proxy — no iptables, netns or
sudo on the host), :mod:`._run` for the per-run lifecycle and
:mod:`._supervisor` for the host-side process that owns one run and
:mod:`._exec` for the plain-command run (``sac sandbox exec``).
"""

from __future__ import annotations

from ._argv import (
    drop_writable_tmpfs,
    is_sandboxed,
    netgw_wrap,
    run_flags,
    sandbox_flags,
    supervised_argv,
)
from ._env_policy import (
    allowed_env_names,
    filter_env,
    seal_profile_env,
    validate_sandbox_config,
)
from ._run import (
    SandboxRunError,
    admit_sealed_run,
    begin_run,
    current_run,
    end_run,
    finalize_run,
    prepare_run_dir,
)
from ._show import (
    in_memory_argv,
    no_log_files,
    runs_in_memory,
    show_in_memory_run,
)
from ._spec import SandboxSpec, parse_sandbox

__all__ = [
    "SandboxRunError",
    "SandboxSpec",
    "admit_sealed_run",
    "allowed_env_names",
    "begin_run",
    "current_run",
    "drop_writable_tmpfs",
    "end_run",
    "filter_env",
    "finalize_run",
    "in_memory_argv",
    "is_sandboxed",
    "netgw_wrap",
    "parse_sandbox",
    "prepare_run_dir",
    "no_log_files",
    "run_flags",
    "runs_in_memory",
    "sandbox_flags",
    "seal_profile_env",
    "show_in_memory_run",
    "supervised_argv",
    "validate_sandbox_config",
]
