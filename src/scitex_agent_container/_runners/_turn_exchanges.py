"""Turn exchanges of one headless runner, held in memory.

``POST /v1/turn`` answers with a receipt as soon as the turn is in the
conversation's inbox, like the TUI bridge does. ``GET /v1/exchanges/<id>``
then reports two separate things:

* ``status_code``: DELIVERY. Final ``http/200`` once the turn is queued in the
  process that runs the conversation.
* ``turn``: the RUN. ``running``, then ``completed`` with the reply text, or
  ``failed`` with the error.

Senders wait for delivery only. If delivery were final only when the agent had
finished, every turn longer than a sender's wait would look undelivered and be
sent again.
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Any

from scitex_dev.status import StatusCode, new_exchange_id

from ._session_inbox import TurnEnvelope

#: Finished exchanges kept for late polls. Running ones are never dropped.
MAX_FINISHED = 1000


class TurnExchanges:
    """The accepted turns of this runner process, by exchange id."""

    def __init__(self, *, max_finished: int = MAX_FINISHED) -> None:
        self._turns: OrderedDict[str, TurnEnvelope] = OrderedDict()
        self._max_finished = max_finished

    def find(self, exchange_id: str | None) -> TurnEnvelope | None:
        return self._turns.get(exchange_id) if exchange_id else None

    def add(self, env: TurnEnvelope, *, exchange_id: str | None = None) -> str:
        """Record an accepted turn and return its exchange id."""
        key = exchange_id or new_exchange_id()
        self._turns[key] = env
        # Nobody has to poll. Reading the exception here stops asyncio from
        # logging "exception was never retrieved" for a failed turn.
        env.response.add_done_callback(
            lambda done: None if done.cancelled() else done.exception()
        )
        finished = [k for k, e in self._turns.items() if e.response.done()]
        for old in finished[: max(0, len(finished) - self._max_finished)]:
            del self._turns[old]
        return key

    def result(self, exchange_id: str) -> dict[str, Any] | None:
        """The body of ``GET /v1/exchanges/<id>``; ``None`` when unknown."""
        env = self.find(exchange_id)
        if env is None:
            return None
        return {
            "exchange_id": exchange_id,
            "receipt": {"state": "delivered", "final": True},
            "status_code": StatusCode(
                kind="http", code=200, message="turn delivered to the agent"
            ).to_dict(),
            "turn": _run_state(env),
        }


def receipt_body(exchange_id: str) -> dict[str, Any]:
    """The HTTP 202 body that answers ``POST /v1/turn``."""
    return {
        "exchange_id": exchange_id,
        "receipt": {"state": "pending", "final": False},
        "status_code": StatusCode(
            kind="http",
            code=202,
            message=f"turn accepted; poll `/v1/exchanges/{exchange_id}` for the result",
        ).to_dict(),
    }


def _run_state(env: TurnEnvelope) -> dict[str, Any]:
    if not env.response.done():
        return {"state": "running", "session_id": env.session_id}
    if env.response.cancelled():
        return {
            "state": "failed",
            "session_id": env.session_id,
            "error": "the turn was cancelled",
        }
    error = env.response.exception()
    if error is not None:
        return {
            "state": "failed",
            "session_id": env.session_id,
            "error": str(error) or type(error).__name__,
        }
    return {
        "state": "completed",
        "session_id": env.session_id,
        "text": env.response.result(),
    }


__all__ = ["MAX_FINISHED", "TurnExchanges", "receipt_body"]
