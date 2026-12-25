"""URL contract for the SAC Agents dashboard.

Mounted hosts prefix these under the app's route (e.g. ``/apps/agent-container/``); the
standalone server serves them at the root. Relative navigation in the templates
uses ``../`` so both layouts work.
"""

from __future__ import annotations

try:
    from django.urls import path
except ImportError as exc:
    raise ImportError(
        "SAC GUI dependencies are unavailable; install "
        "scitex-agent-container[gui]."
    ) from exc

from . import views
from ._access import operators_only
from ._exchange import exchange_status

app_name = "scitex_agent_container"

urlpatterns = [
    path("", operators_only(views.index), name="index"),
    path("api/fleet", operators_only(views.fleet_api), name="fleet_api"),
    path("api/timeline", operators_only(views.timeline_api), name="timeline_api"),
    path("timeline/", operators_only(views.timeline), name="timeline"),
    # Static routes BEFORE <str:name>/: otherwise "launch"/"a2a" resolve as an
    # agent name and those surfaces are unreachable (a wiring bug).
    path("launch/", operators_only(views.launch), name="launch"),
    path("create/", operators_only(views.create_agent), name="create_agent"),
    path("a2a/", operators_only(views.a2a_panel), name="a2a_panel"),
    path("a2a/action", operators_only(views.a2a_action), name="a2a_action"),
    path("<str:name>/", operators_only(views.detail), name="detail"),
    path("<str:name>/action", operators_only(views.lifecycle_action), name="lifecycle_action"),
    path("<str:name>/message", operators_only(views.message_action), name="message_action"),
    path(
        "<str:name>/exchanges/<str:exchange_id>",
        operators_only(exchange_status),
        name="exchange_status",
    ),
    path("<str:name>/forget", operators_only(views.forget_action), name="forget_action"),
    path("<str:name>/delete", operators_only(views.delete_action), name="delete_action"),
]

__all__ = ["urlpatterns"]
