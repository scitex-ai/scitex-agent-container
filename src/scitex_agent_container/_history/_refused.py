"""Say what to do when a service refuses to continue a conversation."""

from __future__ import annotations

#: The code of OpenAI's refusal, and its first words where only those are shown.
_REFUSALS = ("unsupported_persisted_item_context", "Persisted response contains")


def explain_refusal(detail: str, name: str) -> str:
    """Put the way out in front of ``detail``; another error stays as it is."""
    if not any(words in detail for words in _REFUSALS):
        return detail
    return (
        f"{name}: the service refuses to continue this conversation. It holds items "
        "the service cannot read again, which can happen after a change of engine. "
        "Further turns will most likely fail too. Begin a new conversation with `sac "
        f"agents restart {name} --fresh` (and the same --engine, if one was given), "
        "then let the agent read its handoff. The old conversation stays on disk. "
        f"The service said: {detail}"
    )


__all__ = ["explain_refusal"]
