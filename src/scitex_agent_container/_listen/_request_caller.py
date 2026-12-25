"""Who sends a request to ``sac listen``.

One answer for the routes that decide by the caller's rights (start, restart,
delete, tail):

* The request carries an agent's own token (:mod:`.agent_tokens`): the caller IS
  that agent. A ``caller`` field may repeat the name; another name is refused.
* A token was sent but belongs to no agent: refused. The sender said it is an
  agent, so it is never treated as the operator.
* Only the host-wide key: the ``caller`` field as sent. No field means the
  operator's command line. Agents whose client does not send the token yet use
  this path, so the name is a claim, not a proof.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["RequestCaller", "resolve_request_caller"]


@dataclass(frozen=True)
class RequestCaller:
    """``caller`` is ``None`` for the operator; ``refusal`` says why not to go on."""

    caller: str | None
    refusal: str | None = None


def resolve_request_caller(state: object, claimed: str | None) -> RequestCaller:
    """Decide the caller from the request state and its ``caller`` field."""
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
    return RequestCaller(claimed)
