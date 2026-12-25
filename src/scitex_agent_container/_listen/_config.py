"""Sac-listen runtime configuration helpers.

Centralises the read of ``listen.port`` / ``listen.host`` from
``~/.scitex/agent-container/config.yaml`` (or
``$SCITEX_AGENT_CONTAINER_CONFIG``) so that every caller that needs to
build "the URL clients use to reach sac listen" agrees on one answer.

Used by:

* :mod:`scitex_agent_container.runtimes._apptainer_runtime` — injects
  the resolved ``SAC_LISTEN_BASE_URL`` env var into every container so
  the per-agent sidecar can advertise the host-stable URL on its
  AgentCard (rather than its own internal port, which churns under
  auto-allocation).
* :mod:`scitex_agent_container._runners._session_http` — when the
  ``SAC_LISTEN_BASE_URL`` env var is set inside the container, the
  ``/.well-known/agent-card.json`` handler uses it as ``base_url``
  instead of the volatile ``request.base_url``.

Everything here is tolerant: a missing / malformed config falls back
to the built-in default (``http://127.0.0.1:7878``). Agent start-up
must never block on a broken operator config.
"""

from __future__ import annotations

import os

from .._logging import get_logger

#: ``sac listen`` env switch: truthy = the same as ``listen.require_agent_tokens``.
REQUIRE_AGENT_TOKEN_ENV = "SAC_HOST_EXEC_REQUIRE_AGENT_TOKEN"

_TRUTHY = frozenset({"1", "true", "yes", "on"})

logger = get_logger(__name__)

DEFAULT_LISTEN_HOST = "127.0.0.1"
DEFAULT_LISTEN_PORT = 7878


def _load_listen_block() -> dict:
    """Read the ``listen:`` block; ``{}`` when absent. Raises on a broken file."""
    from .._state.host_config import _default_config_path

    path = _default_config_path()
    if not path.is_file():
        return {}
    import yaml

    raw = yaml.safe_load(path.read_text()) or {}
    listen_raw = raw.get("listen") if isinstance(raw, dict) else None
    return listen_raw if isinstance(listen_raw, dict) else {}


def _read_listen_block() -> dict:
    """Return the ``listen:`` block from config.yaml, or ``{}`` if absent.

    Tolerant: missing file, unparseable yaml, non-mapping ``listen:``
    all yield ``{}`` (caller then falls back to defaults).
    """
    # stx-allow: fallback (reason: config.yaml is operator-edited and
    # may be malformed; a broken listen block must not block agent
    # start-up — fall back to the built-in default.)
    try:
        return _load_listen_block()
    except Exception:  # stx-allow: fallback (reason: see inline comment)
        return {}


def listen_host() -> str:
    """Resolve the host clients should target to reach ``sac listen``.

    Precedence: ``listen.host`` in config.yaml >
    :data:`DEFAULT_LISTEN_HOST` (``127.0.0.1``). The host is never read
    from env — env-level overrides are the listener's own concern, not
    the URL we advertise to peers.
    """
    block = _read_listen_block()
    host = block.get("host")
    if isinstance(host, str) and host.strip():
        return host.strip()
    return DEFAULT_LISTEN_HOST


def listen_port() -> int:
    """Resolve the port clients should target to reach ``sac listen``.

    Precedence: ``listen.port`` in config.yaml >
    :data:`DEFAULT_LISTEN_PORT` (``7878``). Integer-coerced; non-int
    or non-positive values silently fall back to the default.
    """
    block = _read_listen_block()
    port = block.get("port")
    if isinstance(port, int) and port > 0:
        return port
    if isinstance(port, str) and port.strip().isdigit():
        coerced = int(port.strip())
        if coerced > 0:
            return coerced
    return DEFAULT_LISTEN_PORT


#: The last answer per config file, for the time it cannot be read.
_last_requirement: dict[str, bool] = {}


def listen_requires_agent_tokens() -> bool:
    """Must a request that acts on an agent prove who asks?

    ``listen.require_agent_tokens`` in config.yaml, default ``false``: agents
    started before per-agent tokens existed only claim their name. While the
    file cannot be read, the last answer of this process stays.
    """
    from .._state.host_config import _default_config_path

    path = str(_default_config_path())
    # stx-allow: fallback (reason: a half-saved file must not switch the rule off;
    # the last answer stays)
    try:
        value = _load_listen_block().get("require_agent_tokens")
    except Exception as exc:
        last = _last_requirement.get(path, False)
        logger.warning(
            f"{path} cannot be read ({type(exc).__name__}); "
            f"listen.require_agent_tokens stays {'on' if last else 'off'}"
        )
        return last
    required = value is True or str(value).strip().lower() in _TRUTHY
    _last_requirement[path] = required
    return required


def require_agent_token_from_env() -> bool:
    """Read the switch from the environment of the listen process."""
    return os.environ.get(REQUIRE_AGENT_TOKEN_ENV, "").strip().lower() in _TRUTHY


def agent_token_is_required() -> bool:
    """Must a request prove who asks, by the env switch or by config.yaml?"""
    return require_agent_token_from_env() or listen_requires_agent_tokens()


def caller_rule_line() -> str:
    """Which rule holds, in one line for the start of ``sac listen``."""
    if agent_token_is_required():
        return (
            "listen.require_agent_tokens is on: a request that acts on an agent "
            "needs an agent token or the operator token"
        )
    return (
        "listen.require_agent_tokens is off: the agent names in requests are "
        "taken as sent"
    )


def listen_base_url() -> str:
    """Return the stable URL that reaches ``sac listen`` from outside.

    Shape: ``http://<host>:<port>`` (no trailing slash, no path
    suffix). Combine with ``/agents/<name>`` to build a card's
    ``url`` field that survives per-agent port churn.
    """
    return f"http://{listen_host()}:{listen_port()}"


__all__ = [
    "DEFAULT_LISTEN_HOST",
    "DEFAULT_LISTEN_PORT",
    "listen_host",
    "listen_port",
    "listen_base_url",
    "listen_requires_agent_tokens",
    "REQUIRE_AGENT_TOKEN_ENV",
    "agent_token_is_required",
    "caller_rule_line",
    "require_agent_token_from_env",
]
