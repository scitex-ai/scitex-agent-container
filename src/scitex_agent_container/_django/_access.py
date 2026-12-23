"""One gate in front of every page and action of the Agents app."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable

try:
    from django.http import HttpResponseForbidden
except ImportError as exc:
    raise ImportError(
        "SAC GUI dependencies are unavailable; install "
        "scitex-agent-container[gui]."
    ) from exc

from ._authorization import may_open, record_audit, resolve_identity

REFUSAL = "This page is only for the operators of the agents on this server."


def operators_only(view: Callable[..., Any]) -> Callable[..., Any]:
    """Refuse a caller :func:`may_open` does not admit, before any work."""

    @wraps(view)
    def gated(request: Any, *args: Any, **kwargs: Any) -> Any:
        if may_open(request):
            return view(request, *args, **kwargs)
        if request.method not in ("GET", "HEAD"):
            record_audit(
                {
                    "event": "access_denied",
                    "identity": resolve_identity(request),
                    "path": request.path,
                    "method": request.method,
                }
            )
        return HttpResponseForbidden(REFUSAL)

    gated.operators_only = True  # type: ignore[attr-defined]
    return gated


__all__ = ["REFUSAL", "operators_only"]
