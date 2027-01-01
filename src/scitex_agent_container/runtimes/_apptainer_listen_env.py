"""Bus-listen env injection for the apptainer runtime.

Pulled out of ``_apptainer_runtime.py`` so the listen-env logic lives in
one place and the runtime file stays under sac's 512-line cap. Mirrors
the ``_apptainer_iso_flags.compute_iso_prepend`` extraction pattern.

The in-container ``sac mcp channel`` adapter (registered when
``spec.comms.channels`` contains ``server:sac``) resolves the bus from
two env vars at start:

* ``SAC_LISTEN_BASE_URL`` — the host-stable ``sac listen`` URL the
  adapter subscribes its inbox SSE against, and the per-agent sidecar
  advertises in its agent card so peers survive per-restart port churn.
* ``SAC_LISTEN_BEARER`` — the bearer the adapter must present or
  ``sac listen`` returns 401, the subscription never lands, and every
  lead ``a2a_send`` push reports ``delivered_subscriber_count=0``.
* ``SAC_AGENT_TOKEN`` — this agent's own credential (minted at agent start,
  see ``_listen.agent_tokens``). The bearer is host-wide; this token is what
  lets ``sac listen`` tell WHICH agent is calling (``host_exec``). Its name
  is secret-shaped, so the secret lift moves it into the 0600 env-file.

This module returns the ``--env`` flags ``build_run_argv`` should append.
The injection is UNCONDITIONAL w.r.t. the relaxed escape-hatch: relaxed
specs (``--containall`` + explicit ``raw_args``) bypass the preflight
wrapper but still need bus auth, otherwise their adapter can never
subscribe.

Fail-loud contract: when ``server:sac`` is registered but the bearer
cannot be resolved, this raises ``RuntimeError`` rather than launching an
agent whose adapter can never authenticate (the silent wake-on-push
failure this guard exists to prevent). When ``server:sac`` is absent a
missing token is harmless (nothing subscribes) — we inject only the base
URL and log a loud warning.
"""

from __future__ import annotations

import scitex_logging as slogging

logger = slogging.getLogger(__name__)


def agent_token_env_flags(
    state_dir, *, write_secrets: bool = True, in_memory: bool = False
) -> list[str]:
    """``--env {AGENT_TOKEN_ENV}=<token>`` carrying the agent's STAGED token.

    Staging activates nothing — only the real start path commits the token
    (``_listen.agent_tokens``). ``write_secrets=False`` (``sac agents explain``,
    ``--dry-run``) stages nothing and reads nothing: the flag then carries a
    placeholder, and the secret lift takes it out of the argv as usual.
    ``in_memory`` is ``spec.sandbox.run.in_memory``.
    No ``state_dir`` yields ``[]``: the agent then uses the server's legacy
    name-claim path.
    """
    if state_dir is None:
        return []
    from .._listen.agent_tokens import (
        AGENT_TOKEN_ENV,
        NOT_STAGED,
        stage_agent_token,
    )

    if not write_secrets:
        return ["--env", f"{AGENT_TOKEN_ENV}={NOT_STAGED}"]
    token = stage_agent_token(state_dir, in_memory=in_memory)
    return ["--env", f"{AGENT_TOKEN_ENV}={token}"]


def spec_replaces_listener_key(config) -> bool:
    """True when the spec declares ``SAC_LISTEN_BEARER`` in ``spec.env``.

    The listener key is host-wide: whoever holds it can call every route of
    ``sac listen``. ``spec.env`` wins over what sac injects, so a spec that
    declares the variable (any placeholder) starts its agent without the key.
    Inbound turns do not need it; the turn bridge on the host delivers them.
    Without it the agent cannot send to other agents. This holds with the
    ``server:sac`` channel too, which every Claude agent has by default.
    """
    return "SAC_LISTEN_BEARER" in (getattr(config, "env", None) or {})


def listen_env_flags(
    config,
    *,
    include_listener: bool = True,
    state_dir=None,
    write_secrets: bool = True,
) -> list[str]:
    """Return the ``--env`` flags ``apptainer exec`` needs for the bus.

    When ``include_listener`` is true, forwards the bus-listen URL + bearer
    (``SAC_LISTEN_*``); false is the explicit boundary for harnesses that do
    not own the Claude channel adapter. ALWAYS injects the agent-spec search path
    (``SCITEX_AGENT_CONTAINER_YAML_DIRS``) so an in-container ``sac agents
    start <peer>`` resolves specs at the SAME path the operator uses on
    the host. The injected value is the union of any host-set
    ``SCITEX_AGENT_CONTAINER_YAML_DIRS`` (pass-through, order preserved)
    and the host's canonical user-scope agents dir
    (``~/.scitex/agent-container/agents`` expanded against the HOST home
    at launch time). That host dir is bind-visible in-container because
    apptainer binds the invoking host's ``$HOME`` at the same path, yet
    the in-container ``$HOME`` is a DIFFERENT, empty home — so the
    in-container sac's default user-scope search finds zero specs unless
    we point it back at the host home explicitly. Without this the
    spec-bearing spawn path fails with ``Agent '<name>' not found ... (env
    $SCITEX_AGENT_CONTAINER_YAML_DIRS: <unset>)`` even though the specs
    are visible in-container via the host-home bind.

    Pure except for reading the host token file, config, host env, and
    host home; raises ``RuntimeError`` when a ``server:sac`` spec has no
    resolvable bearer.
    """
    # Local imports keep these resolvable even if a formatter strips
    # module-level unused imports during a refactor, and avoid a circular
    # import with the runtime module that calls this helper.
    import os
    from pathlib import Path

    from .._listen._config import listen_base_url
    from ._apptainer_build import _listen_token_path, _read_listen_bearer
    from ._mcp_reliability import mcp_timeout_env_flags

    flags: list[str] = []
    if include_listener:
        flags += ["--env", f"SAC_LISTEN_BASE_URL={listen_base_url()}"]

    # AGENT SELF-NAME — without ``SAC_NAME`` an in-container agent cannot
    # introspect its own registry row: ``agent_list``/``agent_logs`` return
    # "not found" and ``agent_spawn`` can't resolve the caller, so parent->child
    # lineage links go unrecorded (the spawn caller defaults to ``SAC_NAME``,
    # read via ``_env.getenv("NAME")`` which honours SAC_NAME/SCITEX_AGENT_
    # CONTAINER_NAME). ``SAC_LISTEN_*`` were injected but this was missed. Skip
    # an EMPTY name so it can never shadow a value supplied elsewhere.
    agent_name = getattr(config, "name", "") or ""
    if agent_name:
        flags += ["--env", f"SAC_NAME={agent_name}"]

    # DIRENV CONFIG LOCATION — direnv reads its config from
    # ``$DIRENV_CONFIG/direnv.toml`` (default ``$HOME/.config/direnv``). The sac
    # base image writes a permissive whitelist to ``/etc/direnv/direnv.toml``
    # (``prefix = [ "/" ]``) so per-project ``.envrc`` files load without a
    # manual ``direnv allow`` — but without pointing ``$DIRENV_CONFIG`` at that
    # path, direnv reads an unwritten ``~/.config/direnv/direnv.toml``, its
    # loaded ``whitelist.prefix`` stays empty, and EVERY ``.envrc`` is blocked
    # ("direnv: error .envrc is blocked. Run `direnv allow`"). Empirically
    # verified 2026-07-01. UNCONDITIONAL — every agent needs the whitelist to
    # apply. Note: this is a generic, language-agnostic direnv-tooling knob (NOT
    # coupled to any scitex-* package), so it does not violate the
    # sac/other-package standalone boundary.
    flags += ["--env", "DIRENV_CONFIG=/etc/direnv"]

    # UV DEFAULT VENV — force ``uv``'s project venv to the container-only
    # boot-built path ``/uvwork/venv-agent`` so any ad-hoc ``uv run`` /
    # ``uv pip install`` / ``uv sync`` an agent runs WITHOUT an explicit
    # ``--python`` resolves there instead of defaulting to ``./.venv`` inside
    # the shared ``~/proj/<agent>`` host<->container bind. A container-created
    # ``./.venv`` uses the container python (``/opt/python3.12``) whose
    # ``pyvenv.cfg home=`` then DANGLES on the host (no ``/opt/python3.12``
    # host-side), breaking host ``uv``/``sac`` — INCIDENT 2026-07-02:
    # ``~/proj/neurovista/.venv`` broke host tooling exactly this way. The
    # shared ``~/proj/<agent>/.venv`` stays reserved for the host's own
    # python. UNCONDITIONAL — every agent's uv must default to the
    # container-only venv. Generic uv-tooling knob, not coupled to any
    # scitex-* package.
    flags += ["--env", "UV_PROJECT_ENVIRONMENT=/uvwork/venv-agent"]

    # (``SCITEX_TESTMON_CACHE_ROOT`` was injected here, unconditionally, to
    # point testmon's data file at a host bind. Both are REMOVED — see
    # ``_p3a_default_binds._FLEET_DEFAULT_BINDS`` for the full reasoning. In
    # short: they served a scitex-dev pre-commit hook that scitex-dev's own
    # policy now calls broken and forbids by audit rule PS-HOOK-001, that zero
    # repos reference, and that sac never used. Pre-commit does not run the
    # test suite; there was nothing to accelerate.)

    # HOST-TUNNELED QWEN FALLBACK — point the scitex-genai client at the
    # host-side ssh tunnel to Spartan-hosted qwen. ``127.0.0.1:4000`` is
    # reachable from EVERY agent container because apptainer shares the
    # host network namespace, so no per-container port forward is needed.
    # ``SCITEX_GENAI_BASE_URL`` is a namespaced FALLBACK that scitex-genai
    # consults ONLY on its self-hosted / unknown-model path — it is
    # deliberately NOT ``OPENAI_BASE_URL`` (which the openai SDK auto-reads
    # and would misroute real ``gpt-*`` traffic to this local qwen tunnel).
    # Only the base URL is injected here; the qwen API key is gated on a
    # separate operator security decision and is intentionally NOT set.
    # UNCONDITIONAL (same as the base URL above): a base
    # URL with no key is harmless to agents that never hit the fallback.
    flags += [
        "--env",
        "SCITEX_GENAI_BASE_URL=http://127.0.0.1:4000/v1",
    ]

    # MCP STARTUP CONNECT TIMEOUT — raise Claude Code's per-server MCP startup
    # timeout (fleet incident 2026-07-06). The ``sac`` + ``scitex-todo`` stdio
    # MCP servers pull in ``fastmcp``, whose import alone is multiple seconds on
    # a cold / slow container FS; Claude Code's default startup cap intermittently
    # loses that race, and it does NOT auto-reconnect a failed *stdio* MCP — so
    # the agent then runs its ENTIRE session missing host_exec / agent_spawn /
    # db_* / the todo tools. ``MCP_TIMEOUT`` is the CLIENT startup-timeout env var
    # (ms), DISTINCT from the per-server ``timeout`` field (per-tool-call). Paired
    # with ``alwaysLoad:true`` on those servers (see ``_mcp_reliability``), the
    # session deterministically WAITS for the (slow) connect. UNCONDITIONAL —
    # every agent needs it; a generic Claude-Code tooling knob, not coupled to any
    # scitex-* package.
    flags += mcp_timeout_env_flags()

    # SPEC-ENV KEY MANIFEST (P1, card sac-env-injection-lost-on-mcp-
    # reconnect-20260721): name the spec/fleet env keys the launch injects
    # as ``--env`` value flags (build_run_argv's ``effective_env`` loop) so
    # the IN-CONTAINER SDK options builder can bake their VALUES into every
    # stdio MCP server entry's env block. Process inheritance delivers those
    # vars only to the FIRST spawn of an MCP server; a mid-session reconnect
    # RESPAWN through the sanitized stdio transport env (allowlist
    # HOME/LOGNAME/PATH/SHELL/TERM/USER + the entry's own env block) loses
    # them — the entry env block is the only channel that survives every
    # spawn path. See runtimes/_mcp_spec_env for the full mechanism.
    from ._fleet_env import effective_env
    from ._mcp_spec_env import spec_env_keys_flag

    flags += spec_env_keys_flag(effective_env(config))

    # ALWAYS inject the agent-spec search path so the in-container sac
    # resolves peer specs even when the launching env has nothing set.
    # The in-container ``$HOME`` is a different, empty home than the
    # host's, so its default user-scope search
    # (``~/.scitex/agent-container/agents`` under the CONTAINER home)
    # finds zero specs. apptainer binds the host ``$HOME`` at the same
    # path, so the HOST-side expansion below is bind-visible in-container.
    # Union: any host-set value (pass-through, order preserved) followed
    # by the host user-scope agents dir if not already present. The suffix
    # ``.scitex/agent-container/agents`` matches ``config/_resolve.py``'s
    # ``_search_dirs`` ``primary`` so the two stay in sync. Do NOT hardcode
    # a username — ``expanduser`` resolves the invoking host's home.
    host_default = str(Path("~/.scitex/agent-container/agents").expanduser())
    spec_dirs_raw = os.environ.get("SCITEX_AGENT_CONTAINER_YAML_DIRS", "")
    spec_dirs: list[str] = [p for p in spec_dirs_raw.split(":") if p.strip()]
    if host_default not in spec_dirs:
        spec_dirs.append(host_default)
    flags += [
        "--env",
        f"SCITEX_AGENT_CONTAINER_YAML_DIRS={':'.join(spec_dirs)}",
    ]

    claude_spec = getattr(config, "claude", None)
    channels = list(getattr(claude_spec, "channels", None) or [])
    wants_bus = any(str(c).strip() == "server:sac" for c in channels)

    if include_listener and spec_replaces_listener_key(config):
        return flags
    if include_listener:
        bearer = _read_listen_bearer()
        if bearer:
            flags += ["--env", f"SAC_LISTEN_BEARER={bearer}"]
            sandbox = getattr(config, "sandbox", None)
            flags += agent_token_env_flags(
                state_dir,
                write_secrets=write_secrets,
                in_memory=sandbox is not None and sandbox.run_in_memory,
            )
        elif wants_bus:
            raise RuntimeError(
                "spec.comms.channels includes 'server:sac' but the bus bearer "
                f"token file {_listen_token_path()} is absent or empty, so the "
                "in-container channel adapter could never authenticate to "
                "`sac listen` (401). Subscriptions would never land and every "
                "pushed turn would report delivered_subscriber_count=0 — "
                "refusing to launch an agent whose adapter can never subscribe. "
                "Start `sac listen` to generate the token, then restart this "
                "agent."
            )
        else:
            logger.warning(
                "SAC_LISTEN_BEARER not injected: bus token file %s is absent. "
                "The in-container channel adapter cannot authenticate to "
                "`sac listen` (401), so inbox subscription and pushed turns "
                "will fail. Start `sac listen` to generate the token, then "
                "restart this agent.",
                _listen_token_path(),
            )
    return flags


__all__ = [
    "agent_token_env_flags",
    "listen_env_flags",
    "spec_replaces_listener_key",
]
