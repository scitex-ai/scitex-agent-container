"""The one check of an agent name that arrives in a request.

The routes build folders from the name (definition, runtime folder, token
record) and hand it to the ``sac`` command line. So it has to be a plain folder
name: letters, digits, ``.``, ``_`` and ``-``, a letter or digit first, no ``..``.

Names of external nodes (inbox routes) are not agent folders and are not checked.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # the token module needs the check without the web framework
    from starlette.responses import JSONResponse, Response

__all__ = ["checks_agent_name", "is_agent_name", "refuse_agent_name"]

_PLAIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def is_agent_name(name: object) -> bool:
    """Is ``name`` usable as an agent name?"""
    return (
        isinstance(name, str) and _PLAIN.fullmatch(name) is not None and ".." not in name
    )


def refuse_agent_name(name: object) -> JSONResponse | None:
    """The 400 answer for an unusable name, ``None`` for a usable one."""
    if is_agent_name(name):
        return None
    from starlette.responses import JSONResponse

    return JSONResponse(
        {
            "error": (
                f"agent name {name!r} is not allowed: use letters, digits, '.', '_' "
                "and '-', begin with a letter or digit, and leave out '..'"
            ),
            "kind": "spec_invalid",
        },
        status_code=400,
    )


def checks_agent_name(
    handler: Callable[..., Awaitable[Response]],
) -> Callable[..., Awaitable[Response]]:
    """Let ``handler`` run only when the ``{name}`` of its route is usable."""

    @functools.wraps(handler)
    async def checked(request: Any, *args: Any, **kwargs: Any) -> Response:
        refusal = refuse_agent_name(request.path_params["name"])
        if refusal is not None:
            return refusal
        return await handler(request, *args, **kwargs)

    return checked
