"""503 with the reason when the database is older than this sac.

Send, spawn and host_exec open the policy table for their access check. When it
lacks a column the store refuses, and Starlette turned that into a bare "500
Internal Server Error". The refusal is registered here once, for every route.

The answer goes to agents on other hosts, so it carries no database address.
"""

from __future__ import annotations

from typing import Any

import scitex_logging as slogging
from scitex_dev.store import StoreProvisionError
from starlette.requests import Request
from starlette.responses import JSONResponse

from .._state._store_not_ready import not_ready_report

__all__ = ["STORE_EXCEPTION_HANDLERS", "answer_store_not_ready"]

log = slogging.getLogger(__name__)


def answer_store_not_ready(request: Request, exc: Exception) -> JSONResponse:
    """Not ``async``: Starlette then runs it off the loop, and it reads the database."""
    report = not_ready_report(exc)
    log.error("%s %s refused: %s", request.method, request.url.path, report or exc)
    if report is None:
        body: dict[str, Any] = {
            "error": "the database refused to open a table of sac; "
            "the log of sac listen on that host has the reason"
        }
    else:
        body = {"error": report.problem, "hint": report.remedy}
    return JSONResponse({**body, "kind": "store_not_ready"}, status_code=503)


#: For ``Starlette(exception_handlers=...)``.
STORE_EXCEPTION_HANDLERS: dict[Any, Any] = {StoreProvisionError: answer_store_not_ready}


# EOF
