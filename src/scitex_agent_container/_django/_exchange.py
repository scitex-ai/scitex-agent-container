"""What became of one accepted message, for the fleet page.

The listener answers a message with an exchange id before the agent has done
anything. This route reads that exchange once; the page asks again until the
answer is final.

``status_code`` of an exchange is DELIVERY. Only headless agents also report
the run, under ``turn``. A terminal agent reports delivery and nothing after
it, so its last state is ``received``, never ``finished``.

The answer carries a fixed text per state and nothing from the agent itself:
error texts of the listener can name hosts or credentials.
"""

from __future__ import annotations

from typing import Any

try:
    from django.http import HttpRequest, HttpResponseForbidden, JsonResponse
    from django.views.decorators.cache import never_cache
    from django.views.decorators.http import require_GET
except ImportError as exc:
    raise ImportError(
        "SAC GUI dependencies are unavailable; install scitex-agent-container[gui]."
    ) from exc

from scitex_dev.status import is_exchange_id

from .._network._peer_exchange import _exchange_status
from .._network.peer import PeerError
from ._authorization import can_control, resolve_identity
from ._remote import FleetUnavailableError, RemoteFleet, RemoteOperationError

#: state -> (final, HTTP status, text)
STATES: dict[str, tuple[bool, int, str]] = {
    "pending": (False, 200, "Accepted. The agent has not taken the message yet."),
    "running": (False, 200, "The agent is working on the message."),
    "finished": (
        True,
        200,
        "The agent has finished. Select it again to see the answer.",
    ),
    "received": (
        True,
        200,
        "The agent has received the message. "
        "This agent does not report when it has finished.",
    ),
    "refused": (
        True,
        200,
        "Failed: the agent did not take the message. "
        "Look at the agent before you send it again.",
    ),
    "failed": (
        True,
        200,
        "Failed: the agent stopped with an error while it worked on the message.",
    ),
    "lost": (
        True,
        404,
        "No result: there is no record of this message any more. "
        "Look at the agent before you send it again.",
    ),
    "unavailable": (
        False,
        502,
        "No result yet: the agent cannot be asked at the moment.",
    ),
}

_RUN_STATES = {"running": "running", "completed": "finished", "failed": "failed"}


def exchange_state(payload: dict[str, Any], exchange_id: str) -> str:
    """The key of :data:`STATES` for one exchange body; raises if malformed."""
    status = _exchange_status(payload, exchange_id=exchange_id)
    if not status.final:
        # A terminal agent keeps a failed delivery non-final (http/102) with
        # the reason in ``receipt.error``. Nobody retries it.
        failed = (payload.get("receipt") or {}).get("error")
        return "refused" if failed else "pending"
    if status.kind != "http" or status.code != 200:
        return "refused"
    turn = payload.get("turn")
    if turn is None:
        return "received"
    return _RUN_STATES[turn["state"]]


@never_cache
@require_GET
def exchange_status(request: HttpRequest, name: str, exchange_id: str):
    """Read one exchange. Allowed for whoever may send to a local agent.

    The listener asks only the agent of that name on its own host, and the
    message box is for local agents only, so the slow agent list (several
    seconds on a real fleet) is not read for every poll.
    """
    if not can_control(
        resolve_identity(request), cross_host=False, request=request, agent=name
    ):
        return HttpResponseForbidden("You are not authorized for this action.")
    state = "lost"
    if is_exchange_id(exchange_id):
        try:
            payload = RemoteFleet.from_environment().read_exchange(name, exchange_id)
            state = exchange_state(payload, exchange_id)
        except RemoteOperationError as exc:
            state = "lost" if exc.status_code == 404 else "unavailable"
        except (FleetUnavailableError, PeerError, KeyError, TypeError):
            state = "unavailable"
    final, http_status, message = STATES[state]
    return JsonResponse(
        {"state": state, "final": final, "message": message}, status=http_status
    )


__all__ = ["STATES", "exchange_state", "exchange_status"]
