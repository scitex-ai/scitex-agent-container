"""Caller identity for ``POST /v1/host_exec``.

host_exec authorises by the CALLER's groups, so the caller name must come
from a credential, not from the request. The listen bearer is host-wide and
proves nothing about which agent sent a request; a ``caller`` field in the
body is a self-asserted claim. Resolution, strongest first:

1. ``agent-token`` — ``request.state.authenticated_agent``, set by the auth
   middleware from a per-agent token minted at agent start
   (:mod:`.agent_tokens`). A body ``caller`` that disagrees with it is
   REFUSED: the request is internally inconsistent, and honouring either
   side would be a guess.
2. ``node-bearer`` — ``request.state.authenticated_node`` (no current
   middleware sets it; kept so a future per-node credential slots in).
3. ``claimed`` — the body ``caller`` alone, with the host-wide key and no
   agent token. For agents started before per-agent tokens existed; they get
   theirs at their next normal start. Every such call is logged at WARNING and
   audited with this identity. ``listen.require_agent_tokens: true`` in
   ``config.yaml``, or :data:`REQUIRE_AGENT_TOKEN_ENV` set to ``1`` on the
   ``sac listen`` process, refuses them.

A token that is sent but belongs to no agent is refused in every case.

With the switch on, the operator token (:mod:`.operator_token`) also counts: with
no ``caller`` the operator asks, and no group gate applies.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from .._logging import get_logger
from ._config import (
    REQUIRE_AGENT_TOKEN_ENV,
    agent_token_is_required,
    require_agent_token_from_env,
)
from ._request_caller import WRONG_OPERATOR_TOKEN, operator_verdict

IDENTITY_AGENT_TOKEN = "agent-token"
IDENTITY_NODE_BEARER = "node-bearer"
IDENTITY_NAME_CLAIMED = "claimed"
IDENTITY_OPERATOR_TOKEN = "operator-token"
IDENTITY_UNRECOGNISED_TOKEN = (
    "agent token not recognised"
)

logger = get_logger(__name__)


@dataclass(frozen=True)
class CallerIdentity:
    """Outcome of caller resolution.

    ``caller`` is the name the group gate is applied to (``None`` when
    nothing resolved). ``identity`` says how it was established — it goes
    into the audit line. ``refusal`` is a reason string when the call must
    be refused before the group gate runs.
    """

    caller: str | None
    identity: str
    refusal: str | None = None


def resolve_caller_identity(
    state: object,
    claimed_caller: str | None,
    *,
    require_agent_token: bool,
) -> CallerIdentity:
    """Decide who is calling, from the request state and the body claim."""
    operator = operator_verdict(state) if require_agent_token else None
    if operator is not None:
        return CallerIdentity(
            caller=claimed_caller or None,
            identity=IDENTITY_OPERATOR_TOKEN,
            refusal=None if operator else WRONG_OPERATOR_TOKEN,
        )
    agent = getattr(state, "authenticated_agent", None)
    if agent:
        if claimed_caller and claimed_caller != agent:
            logger.warning(
                f"host_exec refused: body caller {claimed_caller!r} disagrees "
                f"with the agent token's identity {agent!r}"
            )
            return CallerIdentity(
                caller=agent,
                identity=IDENTITY_AGENT_TOKEN,
                refusal=(
                    f"body 'caller' {claimed_caller!r} does not match the "
                    f"authenticated agent {agent!r}"
                ),
            )
        return CallerIdentity(caller=agent, identity=IDENTITY_AGENT_TOKEN)

    node = getattr(state, "authenticated_node", None)
    if node:
        return CallerIdentity(caller=node, identity=IDENTITY_NODE_BEARER)

    if getattr(state, "agent_token_presented", False):
        logger.warning(
            f"host_exec refused: the agent token sent with caller "
            f"{claimed_caller!r} is not recognised"
        )
        return CallerIdentity(
            caller=claimed_caller,
            identity=IDENTITY_UNRECOGNISED_TOKEN,
            refusal=(
                "the agent token of this request is not recognised. A token is "
                "valid until the next start of its agent: restart the agent so "
                "that it gets a new one."
            ),
        )
    identity = IDENTITY_NAME_CLAIMED
    if not claimed_caller:
        return CallerIdentity(
            caller=None,
            identity=identity,
            refusal=(
                "host_exec requires a resolvable caller (an agent token, or "
                "during migration a 'caller' body claim)"
            ),
        )
    if require_agent_token:
        logger.warning(
            f"host_exec refused: caller {claimed_caller!r} sent no agent token "
            "and agent tokens are required"
        )
        return CallerIdentity(
            caller=claimed_caller,
            identity=identity,
            refusal=(
                "host_exec requires an agent token (listen.require_agent_tokens in "
                f"config.yaml or {REQUIRE_AGENT_TOKEN_ENV}); caller "
                f"{claimed_caller!r} sent only a name claim. Restart the agent so it receives its token."
            ),
        )
    logger.warning(
        f"host_exec caller {claimed_caller!r} accepted on an unauthenticated "
        f"name claim ({identity}); it gets an agent token at its next start"
    )
    return CallerIdentity(caller=claimed_caller, identity=identity)


def refusal_audit_entry(
    resolved: CallerIdentity,
    claimed_caller: str | None,
    argv: list[str],
    cwd: str | None,
) -> dict[str, object]:
    """The audit line for a call that was refused (nothing ran)."""
    return {
        "ts": time.time(),
        "caller": resolved.caller,
        "claimed_caller": claimed_caller,
        "identity": resolved.identity,
        "argv": argv,
        "cwd": cwd,
        "refused": resolved.refusal,
    }


__all__ = [
    "IDENTITY_AGENT_TOKEN",
    "IDENTITY_NAME_CLAIMED",
    "IDENTITY_NODE_BEARER",
    "IDENTITY_OPERATOR_TOKEN",
    "IDENTITY_UNRECOGNISED_TOKEN",
    "REQUIRE_AGENT_TOKEN_ENV",
    "CallerIdentity",
    "agent_token_is_required",
    "refusal_audit_entry",
    "require_agent_token_from_env",
    "resolve_caller_identity",
]
