"""Who sends a request to ``sac listen``.

One answer for the routes that act on an agent (start, restart, delete, tail,
send, and ``host_exec`` through :mod:`._host_exec_identity`):

* The request carries an agent's own token (:mod:`.agent_tokens`): the caller IS
  that agent. A ``caller`` field may repeat the name; another name is refused.
* A token was sent but belongs to no agent: refused. The sender said it is an
  agent, so it is never treated as the operator.
* Only the host-wide key: names are taken as sent unless
  ``listen.require_agent_tokens`` is on. No ``caller`` field means the operator's
  command line.
* The same with ``listen.require_agent_tokens`` on: refused. The operator's
  command line then sends the operator token (:mod:`.operator_token`).
"""

from __future__ import annotations

from dataclasses import dataclass

from ._config import agent_token_is_required

__all__ = [
    "NO_PROOF",
    "RequestCaller",
    "WRONG_OPERATOR_TOKEN",
    "operator_verdict",
    "resolve_request_caller",
]

NO_PROOF = (
    "listen.require_agent_tokens is on, and this request does not prove who asks. "
    "An agent gets its own token at its next start: have it restarted. On the host "
    "use the sac command as the user of the listener and with the same config.yaml; "
    "it sends the operator token."
)
WRONG_OPERATOR_TOKEN = (
    "the operator token of this request is not the one of this listener, or an "
    "agent token was sent with it. Run the sac command as the user of the listener."
)


@dataclass(frozen=True)
class RequestCaller:
    """Who asks. ``refusal`` says why not to go on.

    ``caller`` is the agent to judge by, ``None`` for the operator. ``operator``:
    the request counts as the operator's, by the operator token or, while names
    are taken as sent, because it names nobody.
    """

    caller: str | None
    refusal: str | None = None
    operator: bool = False


def operator_verdict(state: object) -> bool | None:
    """``True``/``False``: a right/wrong operator token was sent; ``None``: none."""
    if not getattr(state, "operator_token_presented", False):
        return None
    return bool(getattr(state, "authenticated_operator", False)) and not getattr(
        state, "agent_token_presented", False
    )


def resolve_request_caller(state: object, claimed: str | None) -> RequestCaller:
    """Decide the caller from the request state and its ``caller`` field."""
    required = agent_token_is_required()
    operator = operator_verdict(state) if required else None
    if operator is not None:
        if operator:
            return RequestCaller(claimed, operator=True)
        return RequestCaller(None, WRONG_OPERATOR_TOKEN)
    agent = getattr(state, "authenticated_agent", None)
    if agent:
        if claimed is not None and claimed != agent:
            return RequestCaller(
                agent,
                f"'caller' {claimed!r} does not match the agent {agent!r} whose "
                "token this request carries. Leave the field out or send "
                f"{agent!r}.",
            )
        return RequestCaller(agent)
    if getattr(state, "agent_token_presented", False):
        return RequestCaller(
            None,
            "the agent token of this request is not recognised. A token is valid "
            "until the next start of its agent: restart the agent so that it "
            "gets a new one.",
        )
    if required:
        return RequestCaller(None, NO_PROOF)
    return RequestCaller(claimed, operator=not claimed)
