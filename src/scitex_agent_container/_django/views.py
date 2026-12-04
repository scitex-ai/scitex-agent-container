"""Browser + JSON views for the scoped Agents dashboard.

Read-only by default. A view never invents state: it asks the listener, scopes
the result to the caller, and projects it. Control is a separate, gated path.

ONE TEMPLATE PER PAGE. Every page template extends the documented SDK adapter
``scitex_sdk/app/app_shell.html`` and fills its ``scitex_app_content`` block
(the adapter delegates to the SDK-owned UI shell). This package names no host
shell: a host maps the content block into its own chrome by shadowing
``scitex_sdk/app/app_shell.html`` with a project-DIRS template (project DIRS
win); standalone serving (``sac gui serve``) uses the SDK-owned shell through
the same adapter. The mount prefix (via the SDK's ``mount_prefix`` SSOT) is
LOCATION for content links and the lifecycle redirect, never a platform signal.

Per-row links and the lifecycle redirect use ``url_base`` so they are correct
at any mount.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

try:
    from django.http import (
        HttpRequest,
        HttpResponseForbidden,
        HttpResponseRedirect,
        JsonResponse,
    )
    from django.shortcuts import render
    from django.views.decorators.http import (
        require_GET,
        require_http_methods,
        require_POST,
    )
except ImportError as exc:
    raise ImportError(
        "SAC GUI dependencies are unavailable; install "
        "scitex-agent-container[gui]."
    ) from exc

from ._authorization import can_control, fleet_visibility, resolve_identity, scope_rows
from ._constants import API_URL_ENV
from ._projection import project_detail, project_row
from ._remote import NOT_CONFIGURED_MESSAGE, FleetNotConfiguredError, RemoteFleet, safe_error_message
from ._timeline import (
    KINDS,
    NATIVE_LABELS,
    REFRESH_SECONDS,
    STALE_AFTER_SECONDS,
    build_timeline,
    timeline_rows,
)


def _mount_base(request: HttpRequest, view_path: str) -> str:
    """The app's mount prefix for the route currently rendering, via the SDK's
    SSOT. ``view_path`` must be the route this view is registered under (relative
    to the app root) — ``mount_prefix`` subtracts it from ``request.path`` to
    recover the prefix, and raises on a mismatch (a wiring bug), so this is
    correct per-route and never guesses. "" at a root mount.

    Content links and the lifecycle redirect are built from this value, so they
    are correct whether the app is standalone (base "") or mounted (base
    "/apps/agent-container")."""
    try:
        from scitex_sdk.ui.mount import mount_prefix
    except ImportError as exc:
        raise ImportError(
            "SAC GUI dependencies are unavailable; install "
            "scitex-agent-container[gui]."
        ) from exc

    try:
        return mount_prefix(request, view_path=view_path)
    except Exception:  # stx-allow: fallback (reason: a mount-detection failure renders standalone)
        return ""


def _shell_context(request: HttpRequest, title: str, view_path: str) -> dict:
    """Context for the SDK app-shell adapter (both standalone and host-shadowed).

    Supplies the shell vars the adapter's UI shell needs (title, panes, mount
    marker). All three side panes are unused: this is a server-rendered fleet
    table, not a file workspace. Declaring them unused is the SDK branding API."""
    try:
        from scitex_sdk.ui.branding import shell_context
        from scitex_sdk.ui.mount import mount_context
    except ImportError as exc:
        raise ImportError(
            "SAC GUI dependencies are unavailable; install "
            "scitex-agent-container[gui]."
        ) from exc

    # All three side panes are unused: this is a server-rendered fleet table,
    # not a file workspace. Declaring them unused is the SDK branding API.
    panes = {"ai": "unused", "files": "unused", "viewer": "unused"}
    ctx = dict(shell_context(title, accent="agents", panes=panes))
    try:
        ctx.update(mount_context(request, view_path=view_path))
    except Exception:  # stx-allow: fallback (reason: a root mount emits no marker)
        pass
    return ctx


def _leaf_version() -> str:
    """The installed leaf package version serving this page, never raised.

    Read from the manifest's ``pip_package`` (Writer pattern) so the header
    states which installed distribution renders the page, not a source-tree
    constant. ``"unknown"`` when the distribution metadata is absent (e.g. an
    uninstalled source checkout serving tests) — a header must degrade, not 500.
    """
    try:
        from importlib.metadata import PackageNotFoundError, version
    except ImportError:
        return "unknown"
    try:
        manifest = json.loads((Path(__file__).parent / "manifest.json").read_text(encoding="utf-8"))
        return version(manifest["pip_package"])
    except (OSError, ValueError, KeyError, PackageNotFoundError):
        return "unknown"


def _app_context(request: HttpRequest, title: str, view_path: str, **data) -> dict:
    """Build the render context for the documented SDK app-shell adapter.

    Every page renders the SAME leaf template, which extends
    ``scitex_sdk/app/app_shell.html`` and fills ``scitex_app_content``. There
    is no Hub-vs-standalone branch in this package: a host maps the content
    block into its own chrome by shadowing ``scitex_sdk/app/app_shell.html``
    with a project-DIRS template (project DIRS win); standalone serving uses
    the SDK-owned shell through the same adapter. ``url_base`` is the app's
    mount prefix (no trailing slash — the templates add it), derived for the
    route currently rendering; it is LOCATION for content links, never a
    platform signal.
    """
    base = _mount_base(request, view_path)
    ctx = dict(data)
    ctx["url_base"] = base
    ctx["app_version"] = _leaf_version()
    ctx["project_picker_available"] = _project_picker_available()
    ctx.update(_shell_context(request, title, view_path))
    return ctx


def _project_picker_available() -> bool:
    """True when the host registered the `scitex_project_picker` tag library.

    Writer/Storage precedent: `{% load %}` of a missing library is a hard
    TemplateSyntaxError, so the guard lives here, not in the template.
    Provider presence is deliberately NOT part of this guard: since
    scitex-sdk 0.3.14 a signed-in render with no provider URL fail-fasts
    (ImproperlyConfigured) by design — house rule is fail loud, never a
    silent empty slot. Tests wire the provider URL in _test_settings,
    mirroring what a mounted host provides.
    """
    try:
        from django.template import engines
    except Exception:
        return False
    try:
        return "scitex_project_picker" in engines["django"].engine.template_libraries
    except Exception:
        return False


def _fleet_rows(fleet: RemoteFleet, identity: str) -> tuple[list[dict], str]:
    # GET /agents is the batched fleet observation: listener-side enrichment
    # attaches liveness + launch-bound runtime identity in one active-instance
    # snapshot and one birth query.  Calling /status once per visible row was an
    # HTTP N+1 and repeated those same store scans N times.
    rows = scope_rows(fleet.list_all(), identity)
    agents = [project_row(row, row) for row in rows]
    # Operator 2026-10-23: roster ordered by state — online (good) first,
    # then needs-attention (warn/bad), then idle (muted), alphabetical
    # within each band.
    agents.sort(key=lambda a: (_TONE_RANK.get(str(a.get("state_tone") or ""), 99), str(a.get("name") or "")))
    return agents, ""


# Roster band order: online first, attention second, idle last.
_TONE_RANK = {"good": 0, "warn": 1, "bad": 1, "muted": 2}


def _is_configured() -> bool:
    """Whether this deployment has *chosen* a listener."""
    return bool(os.environ.get(API_URL_ENV, "").strip())


def _fleet_context(request: HttpRequest) -> dict:
    """Render the fleet SHELL immediately; never block on the control plane.

    P0 (operator-reproduced): this view used to run the whole control-plane read
    inline, so the browser waited for SAC before it could paint anything - ~10s
    for the operator, 60.06s in my measurement - and then dumped an internal
    endpoint and setup prose when the read failed.

    Now: the shell renders from the identity's last-known snapshot if one exists,
    else in a `loading` state, and a READ-ONLY background refresh is kicked. The
    page never waits, and it never invents rows. A COMPLETED read failure is
    stored on the snapshot, so the next render / `/api/fleet` poll shows
    `unavailable` + Retry instead of a perpetual "loading". The browser-side
    poll (see _fleet_content.html) drives loading -> inventory / unavailable.
    """
    from ._control import new_dispatch_id
    from ._inventory_cache import CACHE

    identity = resolve_identity(request)
    snapshot = CACHE.get(identity)
    if snapshot is None:
        # Cold cache: not asked yet. A loading page must NOT also claim "no
        # agents" (that is the false-empty defect) - it says it is reading.
        agents, comm_error, fleet_state, observed_age = [], "", "loading", None
    elif snapshot.error == NOT_CONFIGURED_MESSAGE:
        # No listener is wired for this deployment: say so, with no Retry.
        agents, comm_error, fleet_state, observed_age = [], snapshot.error, "not_configured", None
    elif snapshot.error:
        # A completed failure is the last thing observed for this identity:
        # show unavailable + Retry, not a pending spinner, and not an empty fleet.
        agents, comm_error, fleet_state, observed_age = (
            [],
            snapshot.error,
            "unavailable",
            snapshot.age(),
        )
    else:
        agents = [dict(row) for row in snapshot.agents]
        comm_error = ""
        observed_age = snapshot.age()
        if agents:
            fleet_state = "ok" if snapshot.is_fresh(ttl=CACHE.ttl) else "cached"
        else:
            # An answered read with nothing in scope: empty, not loading.
            fleet_state = "empty"

    # Refresh in the background, read-only, at most one at a time per identity.
    # A completed failure is recorded (redacted) so the next render / poll can
    # surface unavailable + Retry; a success warms the snapshot. The
    # authorization scope is read HERE, before the read starts (B3): a grant
    # revoked while the refresh is on the wire must not file its rows under the
    # scope the identity resolves afterwards.
    fleet = RemoteFleet.from_environment()
    scope = fleet_visibility(identity)

    def _record_failure(exc: Exception) -> None:
        """Store the COMPLETED failure (redacted) under the dispatch-time scope."""
        CACHE.record_error(identity, error=safe_error_message(exc), scope=scope)

    CACHE.refresh_async(
        identity,
        lambda: _fleet_rows(fleet, identity)[0],
        on_error=_record_failure,
    )

    return dict(
        agents=agents,
        summary=_summary(agents),
        identity=identity,
        crosshost_authorized=identity in _crosshost_allowlist(),
        can_launch=can_control(identity, cross_host=False, request=request),
        # One decided cross-host grant for the whole fleet render (audited, like
        # the detail gate): the per-row quick actions reuse it instead of
        # re-deciding per row, which would file one audit line per agent.
        can_control_crosshost=can_control(identity, cross_host=True, request=request),
        comm_error=comm_error,
        observed_age=observed_age,
        cache_ttl=CACHE.ttl,
        dispatch_id=new_dispatch_id(),
        page="fleet",
        fleet_state=fleet_state,
        diagnostic_reason="the control plane did not answer"
        if fleet_state == "unavailable"
        else "",
    )


@require_GET
def index(request: HttpRequest):
    """Render the standalone or mounted leaf shell from the same fleet context."""
    context = _app_context(request, "Agent Container", view_path="", **_fleet_context(request))
    return render(request, "scitex_agent_container/fleet.html", context)


@require_GET
def timeline(request: HttpRequest):
    """The rendered activity timeline (its JSON twin is ``timeline_api``).

    Server-rendered so the surface works with JS disabled and is complete on
    first paint; ``timeline.js`` then refreshes it in place, bounded and
    deduped. Filters come from the query string and are applied by the SAME
    server-side code the poll uses, so the two paths cannot diverge.
    """
    fleet = RemoteFleet.from_environment()
    identity = resolve_identity(request)
    try:
        rows = scope_rows(fleet.list_all(), identity)
        comm_error = ""
    except Exception as exc:  # stx-allow: fallback (reason: unreachable listener is a STATE to show)
        rows, comm_error = [], str(exc)
    names = [str(r["name"]) for r in rows if isinstance(r.get("name"), str)]
    statuses = fleet.read_statuses(names)
    agent_filter = request.GET.get("agent") or ""
    kind_filter = request.GET.get("kind") or ""
    entries = build_timeline(
        statuses,
        agent=agent_filter if isinstance(agent_filter, str) and agent_filter else None,
        kind=kind_filter if isinstance(kind_filter, str) and kind_filter else None,
    )
    context = _app_context(
        request,
        "Agent Container · Activity",
        view_path="timeline/",
        entries=timeline_rows(entries),
        summary=_timeline_summary(entries),
        agent_names=sorted(names),
        kinds=[(name, NATIVE_LABELS.get(name, name)) for name in KINDS],
        selected_agent=agent_filter,
        selected_kind=kind_filter,
        refresh_seconds=REFRESH_SECONDS,
        stale_after_seconds=STALE_AFTER_SECONDS,
        identity=identity,
        listener=fleet.base_url,
        comm_error=comm_error,
        page="timeline",
    )
    template = "scitex_agent_container/timeline.html"
    return render(request, template, context)


def _timeline_summary(entries: list) -> dict:
    summary = {"total": len(entries), "observed": 0, "stale": 0, "unreachable": 0, "unknown": 0}
    for entry in entries:
        if entry.state in summary:
            summary[entry.state] += 1
    return summary


@require_GET
def fleet_api(request: HttpRequest) -> JsonResponse:
    """Browser poll endpoint: a synchronous, scoped read that WARMS the cache.

    On success it stores the projected rows so the next shell render shows the
    inventory (the loading -> inventory transition). On failure it stores the
    redacted error so the shell shows unavailable + Retry. The browser NEVER
    receives internal listener/transport detail (B2) - only a fixed phrase.
    """
    from ._inventory_cache import CACHE

    fleet = RemoteFleet.from_environment()
    identity = resolve_identity(request)
    # Dispatch-time authorization (B3): the scope this read is made under, not
    # the scope the identity resolves once the read has returned.
    scope = fleet_visibility(identity)
    try:
        agents, _ = _fleet_rows(fleet, identity)
        CACHE.put(identity, agents, scope=scope)
        return JsonResponse({"ok": True, "identity": identity, "agents": agents, "summary": _summary(agents)})
    except Exception as exc:  # stx-allow: fallback (reason: surface the failure as JSON, not a 500 page)
        CACHE.record_error(identity, error=safe_error_message(exc), scope=scope)
        return fleet_read_failure_response(exc)


def fleet_read_failure_response(exc: Exception) -> JsonResponse:
    """JSON answer for a failed fleet read.

    "Not configured" is a known deployment state, not a server error: it
    answers 200 so the host neither logs it as a 5xx nor mails its admins.
    Every other failure stays a 502 with a fixed, browser-safe phrase.
    """
    if isinstance(exc, FleetNotConfiguredError):
        return JsonResponse({"ok": False, "state": "not_configured", "error": NOT_CONFIGURED_MESSAGE})
    return JsonResponse({"ok": False, "error": safe_error_message(exc)}, status=502)


@require_GET
def timeline_api(request: HttpRequest) -> JsonResponse:
    """The activity timeline as JSON, for the near-real-time poll.

    Reads the SAME per-agent status the fleet view reads, so this endpoint adds
    no second source of truth and no state of its own. Filters are applied
    server-side (``agent``, ``kind``): the browser must not pull the whole fleet
    to render one agent's history.
    """
    fleet = RemoteFleet.from_environment()
    identity = resolve_identity(request)
    try:
        rows = scope_rows(fleet.list_all(), identity)
    except Exception as exc:  # stx-allow: fallback (reason: an unreachable listener is a STATE the caller sees as the 502 JSON body)
        return JsonResponse({"ok": False, "error": str(exc)}, status=502)
    names = [str(r["name"]) for r in rows if isinstance(r.get("name"), str)]
    statuses = fleet.read_statuses(names)
    agent_filter = request.GET.get("agent") or None
    kind_filter = request.GET.get("kind") or None
    entries = build_timeline(
        statuses,
        agent=agent_filter if isinstance(agent_filter, str) else None,
        kind=kind_filter if isinstance(kind_filter, str) else None,
    )
    return JsonResponse(
        {
            "ok": True,
            "identity": identity,
            "count": len(entries),
            "entries": timeline_rows(entries),
            "stale_after_seconds": STALE_AFTER_SECONDS,
        }
    )


def _detail_extras(fleet: RemoteFleet, name: str, status: Any) -> dict:
    """Session-log tail + process resources for one agent.

    Both degrade to an explicit state (never a crash, never a fabricated value):
    the tail reads the listener's public ``/agents/<name>/tail`` (SSE, bounded,
    redacted); resources read ``/proc`` for the listener's pid and report
    ``namespace``/``unavailable`` when it is not visible from here.
    """
    from ._remote import RemoteOperationError
    from ._resources import read_resources
    from ._session import parse_tail_frames

    pid = None
    if isinstance(status, dict):
        pid = status.get("pid")
    resources = read_resources(pid)

    try:
        session_lines = parse_tail_frames(fleet.read_tail(name))
        session_error = ""
    except RemoteOperationError as exc:
        if exc.status_code == 404:
            # No session.jsonl yet — a legitimate state, not a fault.
            session_lines, session_error = [], ""
        else:
            session_lines, session_error = [], safe_error_message(exc)
    except Exception as exc:  # stx-allow: fallback (reason: a tail failure is a state, not fatal)
        session_lines, session_error = [], safe_error_message(exc)
    return {"session_lines": session_lines, "session_error": session_error, "resources": resources}


@require_GET
def detail(request: HttpRequest, name: str):
    fleet = RemoteFleet.from_environment()
    identity = resolve_identity(request)
    try:
        rows = scope_rows(fleet.list_all(), identity)
        list_error = ""
    except Exception as exc:  # stx-allow: fallback (reason: listener unreachable is a state)
        rows, list_error = [], safe_error_message(exc)
    row = next((r for r in rows if r.get("name") == name), None)
    if row is None:
        # Not own-scope (hidden) or genuinely absent. We do not reveal which —
        # an ordinary caller simply does not see cross-host agents.
        context = _app_context(
            request, f"Agent · {name}", view_path=f"{name}/",
            agent=None, identity=identity, list_error=list_error, not_found=True, page="detail",
        )
        if request.GET.get("partial") == "1":
            template = "scitex_agent_container/_detail_content.html"
            context = dict(context, fragment=True)
        else:
            template = "scitex_agent_container/detail.html"
        return render(request, template, context)
    try:
        status = fleet.read_status(name)
    except Exception as exc:  # stx-allow: fallback (reason: one agent's status failing is per-agent)
        status = exc  # type: ignore[assignment]
    cross_host = row.get("scope") == "cross-host"
    agent = project_detail(row, status)
    agent.update(_detail_extras(fleet, name, status))
    from ._control import CONTROL_KEYS, new_dispatch_id

    context = _app_context(
        request, f"Agent · {name}", view_path=f"{name}/",
        agent=agent,
        identity=identity,
        cross_host=cross_host,
        can_operate=can_control(identity, cross_host=cross_host, request=request, agent=name),
        control_keys=CONTROL_KEYS,
        dispatch_id=new_dispatch_id(),
        notice=_delivery_notice(request),
        list_error=list_error,
        page="detail",
    )
    if request.GET.get("partial") == "1":
        # Fragment for the fleet page's dynamic Details pane (operator
        # 2026-10-23): the same context, the _detail_content partial only —
        # no shell, no <html> wrapper. Same auth/visibility gating as the
        # full page (row resolved above); a hidden agent renders the same
        # not-visible fragment as its page.
        template = "scitex_agent_container/_detail_content.html"
        context = dict(context, fragment=True)
    else:
        template = "scitex_agent_container/detail.html"
    return render(request, template, context)


@require_POST
def lifecycle_action(request: HttpRequest, name: str):
    fleet = RemoteFleet.from_environment()
    identity = resolve_identity(request)
    action = request.POST.get("action", "")
    if action not in {"start", "stop", "restart"}:
        return JsonResponse({"error": "unsupported lifecycle action"}, status=400)
    base = _mount_base(request, f"{name}/action")
    try:
        rows = scope_rows(fleet.list_all(), identity)
    except Exception as exc:  # stx-allow: fallback (reason: cannot authorize what cannot be listed)
        return JsonResponse({"error": safe_error_message(exc)}, status=502)
    row = next((r for r in rows if r.get("name") == name), None)
    cross_host = bool(row) and row.get("scope") == "cross-host"
    if row is None:
        # Not visible to this identity — refuse without revealing why.
        return HttpResponseForbidden("This agent is not within your scope.")
    if not can_control(identity, cross_host=cross_host, request=request, agent=name):
        from ._authorization import record_audit

        record_audit(
            {
                "event": "crosshost_control_denied",
                "identity": identity,
                "agent": name,
                "action": action,
                "path": request.path,
            }
        )
        return HttpResponseForbidden("You are not authorized for this action.")
    try:
        result = fleet.lifecycle(name, action)
        message = result.get("message") or result.get("status") or action
        state = "completed"
    except Exception as exc:  # stx-allow: fallback (reason: the failed delegate is reported to the operator in the gui-audit.log audit trail, not raised)
        raw_message = str(exc)  # kept for the server-side audit only
        message = safe_error_message(exc)  # browser-facing: no internal detail (B2)
        state = "failed"
    from ._authorization import record_audit

    record_audit(
        {
            "event": "lifecycle_action",
            "identity": identity,
            "agent": name,
            "action": action,
            "cross_host": cross_host,
            "state": state,
            "message": str(message)[:240],
            "raw_message": locals().get("raw_message", "")[:240],
            "path": request.path,
        }
    )
    query = urlencode({"operation": action, "state": state, "message": str(message)[:240]})
    return HttpResponseRedirect(f"{base}/{name}/?{query}")


@require_POST
def message_action(request: HttpRequest, name: str):
    """Send a message/steer or a UI-control key to an agent's own bridge.

    Messages delegate to the authenticated listener's canonical prompt proxy,
    which owns local/cross-host routing to the agent's turn bridge. Control
    keys retain their existing bridge path. The GUI never touches tmux and
    holds no message queue; acceptance is pending completion, never delivery.

    Authorization is identical to :func:`lifecycle_action`: the caller must see
    the agent AND be allowed to control it. A refusal is audited.
    """
    from ._authorization import record_audit
    from ._control import (
        exactly_one_of,
        new_dispatch_id,
        send_control_key,
        send_message,
    )

    fleet = RemoteFleet.from_environment()
    identity = resolve_identity(request)
    base = _mount_base(request, f"{name}/message")

    def field(key: str) -> str:
        """A single POST value as text. ``get`` can return a list, and a list
        has no ``.strip()`` — reading it as one value is the honest shape."""
        value = request.POST.get(key, "")
        return value if isinstance(value, str) else (value[0] if value else "")

    message = field("message")
    control_key = field("control_key")
    dispatch_id = field("dispatch_id") or new_dispatch_id()

    # Send-in-place (operator 2026-10-26): the fleet composer POSTs with
    # `Accept: application/json` so Enter-to-send stays on the fleet page
    # instead of following the detail-page redirect below. JSON carries
    # the same outcome the redirect query string would have.
    wants_json = "application/json" in request.headers.get("Accept", "")

    if not exactly_one_of(message.strip(), control_key.strip()):
        refusal = "Provide either a message or a single control key."
        if wants_json:
            return JsonResponse({"ok": False, "error": refusal}, status=400)
        query = urlencode(
            {
                "operation": "message",
                "state": "refused",
                "message": refusal,
            }
        )
        return HttpResponseRedirect(f"{base}/{name}/?{query}")

    try:
        rows = scope_rows(fleet.list_all(), identity)
    except Exception as exc:  # stx-allow: fallback (reason: cannot authorize what cannot be listed)
        return JsonResponse({"error": f"cannot reach listener: {exc}"}, status=502)
    row = next((r for r in rows if r.get("name") == name), None)
    if row is None:
        return HttpResponseForbidden("This agent is not within your scope.")
    cross_host = row.get("scope") == "cross-host"
    if cross_host:
        # Operator 2026-11-01: cross-host messaging is not supported in
        # this console — use scitex-cards to reach the agent. Refuse
        # loudly (409) rather than offering a path that cannot complete;
        # lifecycle control below is unaffected (separate allowlist).
        refusal = (
            f"Cross-host messaging isn't supported here — reach {name} "
            "through scitex-cards."
        )
        record_audit(
            {
                "event": "message_cross_host_refused",
                "identity": identity,
                "agent": name,
                "path": request.path,
            }
        )
        if wants_json:
            return JsonResponse({"ok": False, "error": refusal}, status=409)
        query = urlencode(
            {
                "operation": "message",
                "state": "refused",
                "message": refusal,
            }
        )
        return HttpResponseRedirect(f"{base}/{name}/?{query}")
    if not can_control(identity, cross_host=cross_host, request=request, agent=name):
        record_audit(
            {
                "event": "message_denied",
                "identity": identity,
                "agent": name,
                "path": request.path,
            }
        )
        return HttpResponseForbidden("You are not authorized for this action.")

    turn_url = row.get("turn_url")
    if control_key.strip():
        result = send_control_key(turn_url, key=control_key.strip(), dispatch_id=dispatch_id)
    else:
        result = send_message(turn_url, text=message, dispatch_id=dispatch_id, fleet=fleet, agent_name=name)

    record_audit(
        {
            "event": "message_action",
            "identity": identity,
            "agent": name,
            "mode": result.mode,
            "cross_host": cross_host,
            "state": result.state,
            "dispatch_id": result.dispatch_id,
            "message": result.message[:240],
            "path": request.path,
        }
    )
    query = urlencode(
        {
            "operation": "control" if result.mode == "control" else "message",
            "state": result.state,
            "message": result.message[:240],
            "dispatch_id": result.dispatch_id,
        }
    )
    if wants_json:
        return JsonResponse(
            {
                "ok": result.state in ("accepted", "delivered", "replay"),
                "state": result.state,
                "message": result.message[:240],
                "dispatch_id": result.dispatch_id,
                **({"exchange_id": result.exchange_id} if result.exchange_id else {}),
            }
        )
    return HttpResponseRedirect(f"{base}/{name}/?{query}")


#: What a launch target may be. Deliberately strict and name-only: the GUI
#: forwards the name to the listener's pre-registered-spec start
#: (``POST /agents {"name", "assume_yes"}``) and never carries an inline
#: spec, so a hostile value must not reach a path, an option shape, or a
#: control character. Mirrors the MCP template tool's slug rule.
_LAUNCH_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _is_launch_name(name: Any) -> bool:
    """True iff ``name`` is safe to forward as a launch target."""
    return isinstance(name, str) and bool(_LAUNCH_NAME_RE.match(name))


@require_http_methods(["GET", "POST"])
def launch(request: HttpRequest):
    """Launch a pre-registered agent spec by name — the CREATE half of CRUD.

    Agents are scheduler-run processes, not user records: there is no agent
    DEFINITION store with create/update/delete HTTP in the listener. The one
    genuinely missing GUI operation is CREATE in the lifecycle sense —
    starting a registered spec that is not in the current fleet list, which
    :func:`lifecycle_action` cannot address (it only acts on visible rows).
    This view fills exactly that gap by delegating to the listener's
    register-and-start shape-1 (name only, ``assume_yes`` consented here).

    What is deliberately NOT here, and why:

    * no inline/ad-hoc spec (``POST /agents`` shape-2) — a spec written from
      a web form is arbitrary code execution behind one POST;
    * no reconfigure/update — the listener has no spec-update endpoint, and
      writing spec files from the web process would be the same hole;
      recycle-with-same-spec is :func:`lifecycle_action` ``restart``;
    * no unregister/remove — listener ``DELETE`` stops the process (SIGTERM)
      and the registry row outlives it; that stop IS :func:`lifecycle_action`
      ``stop``. Deleting spec files from the web is out of scope by design.

    Authorization mirrors :func:`lifecycle_action` at its strictest: the
    caller must be in the lifecycle-operator allowlist. A launch always lands
    on THIS node's listener, so it is own-scope by construction — the
    cross-host allowlist alone does not grant it. Grants and denials are
    recorded in the audit trail.
    """
    from ._authorization import record_audit

    fleet = RemoteFleet.from_environment()
    identity = resolve_identity(request)
    allowed = can_control(identity, cross_host=False, request=request)
    if request.method == "GET":
        context = _app_context(
            request,
            "Agent Container · Launch",
            view_path="launch/",
            identity=identity,
            can_launch=allowed,
            page="launch",
        )
        template = "scitex_agent_container/launch.html"
        return render(request, template, context)

    value = request.POST.get("name", "")
    name = value if isinstance(value, str) else ""
    base = _mount_base(request, "launch/")
    if not _is_launch_name(name):
        return JsonResponse({"error": "provide a valid registered agent name"}, status=400)
    if not allowed:
        record_audit(
            {
                "event": "launch_denied",
                "identity": identity,
                "agent": name,
                "path": request.path,
            }
        )
        return HttpResponseForbidden("You are not authorized for this action.")
    try:
        result = fleet.lifecycle(name, "start")
        message = result.get("message") or result.get("status") or "start"
        state = "completed"
    except Exception as exc:  # stx-allow: fallback (reason: the failed delegate is reported to the operator in the gui-audit.log audit trail, not raised)
        raw_message = str(exc)  # kept for the server-side audit only
        message = safe_error_message(exc)  # browser-facing: no internal detail (B2)
        state = "failed"
    record_audit(
        {
            "event": "launch_action",
            "identity": identity,
            "agent": name,
            "cross_host": False,
            "state": state,
            "message": str(message)[:240],
            "raw_message": locals().get("raw_message", "")[:240],
            "path": request.path,
        }
    )
    query = urlencode({"operation": "launch", "state": state, "message": str(message)[:240]})
    return HttpResponseRedirect(f"{base}/{name}/?{query}")


def _forget_delete_gate(
    request: HttpRequest, identity: str, name: str
) -> tuple[bool, bool]:
    """Operator gate shared by the forget/delete POSTs.

    Returns ``(allowed, cross_host)``. A row the listener still lists
    is gated exactly like :func:`lifecycle_action` (own-scope rows need
    the lifecycle-operator list, cross-host rows the cross-host list).
    A name the listener no longer lists — the stale/gone case forget
    exists for — cannot be scope-resolved, so it takes the strictest
    gate: the lifecycle-operator list alone.
    """
    fleet = RemoteFleet.from_environment()
    try:
        rows = scope_rows(fleet.list_all(), identity)
    except Exception:  # stx-allow: fallback (reason: an unreachable listener must not bypass the gate — it falls through to the strictest list)
        rows = []
    row = next((r for r in rows if r.get("name") == name), None)
    cross_host = bool(row) and row.get("scope") == "cross-host"
    if row is not None:
        allowed = can_control(identity, cross_host=cross_host, request=request, agent=name)
    else:
        allowed = can_control(identity, cross_host=False, request=request, agent=name)
    return allowed, cross_host


@require_POST
def forget_action(request: HttpRequest, name: str):
    """Tombstone one agent's stale registry rows — the GUI half of CRUD's D.

    Delegates to the SAME backend as ``sac agents forget``
    (:func:`cli_pkg.lifecycle._forget._forget_one`): tombstones the
    local ``instances`` row with ``exit_reason='operator-forget'`` and
    unregisters the ``comms_nodes`` pin. No ssh, no signal — purely
    local state mutations, so this is also the verb for entries the
    listener no longer lists (the gate then requires the
    lifecycle-operator list). A refusal (live rows) and
    any backend failure FAIL LOUD as 409/502 with the reason in the
    body — never a silent redirect. Grants, denials and outcomes are
    audited.
    """
    from ._authorization import record_audit

    fleet_identity = resolve_identity(request)
    base = _mount_base(request, f"{name}/forget")
    allowed, cross_host = _forget_delete_gate(request, fleet_identity, name)
    if not allowed:
        record_audit(
            {
                "event": "forget_denied",
                "identity": fleet_identity,
                "agent": name,
                "path": request.path,
            }
        )
        return HttpResponseForbidden("You are not authorized for this action.")
    if "force" in request.POST:
        record_audit(
            {
                "event": "forget_action",
                "identity": fleet_identity,
                "agent": name,
                "cross_host": cross_host,
                "state": "refused",
                "message": "force is unsupported; stop the agent before forgetting it",
                "path": request.path,
            }
        )
        return JsonResponse(
            {"error": "force is unsupported; stop the agent before forgetting it"},
            status=400,
        )
    try:
        from click import ClickException

        from ..cli_pkg.lifecycle._forget import _forget_one

        envelope = _forget_one(name, force=False, dry_run=False)
        message = (
            f"forgot {name!r}: tombstoned "
            f"{len(envelope['forgotten_instance_ids'])} instance row(s)"
            if envelope["had_live_rows"]
            else f"forgot {name!r}: nothing to do"
        )
        state = "completed"
    except Exception as exc:  # stx-allow: fallback (reason: a refusal or store failure is an operator-visible outcome, not a 500 page)
        from click import ClickException

        raw_message = str(exc)  # kept for the server-side audit only
        if isinstance(exc, ClickException):
            # The live-row refusal names the remedy (stop first), so it is
            # a 409 with the reason, not a redirect the
            # fleet page would swallow.
            record_audit(
                {
                    "event": "forget_action",
                    "identity": fleet_identity,
                    "agent": name,
                    "cross_host": cross_host,
                    "state": "refused",
                    "message": exc.format_message()[:240],
                    "path": request.path,
                }
            )
            return JsonResponse({"error": exc.format_message()}, status=409)
        message = safe_error_message(exc)  # browser-facing: no internal detail (B2)
        state = "failed"
    record_audit(
        {
            "event": "forget_action",
            "identity": fleet_identity,
            "agent": name,
            "cross_host": cross_host,
            "state": state,
            "message": str(message)[:240],
            "raw_message": locals().get("raw_message", "")[:240],
            "path": request.path,
        }
    )
    if state == "failed":
        return JsonResponse({"error": str(message)}, status=502)
    query = urlencode({"operation": "forget", "state": state, "message": str(message)[:240]})
    return HttpResponseRedirect(f"{base}/?{query}")


@require_POST
def delete_action(request: HttpRequest, name: str):
    """Delete one agent fully — the GUI half of ``sac agents delete``.

    Delegates to the SAME backend (:func:`cli_pkg.lifecycle._delete._delete_one`):
    best-effort stop, spec-dir + runtime-dir removal, registry drop,
    cross-host ssh dispatch when the row lives on a peer. Unknown
    names fail loud as 404, remote-dispatch failures as 502 — never a
    silent redirect. Gated and audited exactly like :func:`forget_action`.
    """
    from ._authorization import record_audit

    fleet_identity = resolve_identity(request)
    base = _mount_base(request, f"{name}/delete")
    allowed, cross_host = _forget_delete_gate(request, fleet_identity, name)
    if not allowed:
        record_audit(
            {
                "event": "delete_denied",
                "identity": fleet_identity,
                "agent": name,
                "path": request.path,
            }
        )
        return HttpResponseForbidden("You are not authorized for this action.")
    try:
        from ..cli_pkg.lifecycle._delete import _delete_one

        envelope = _delete_one(name)
        warnings = envelope.get("warnings") or []
        message = f"deleted {name}"
        if warnings:
            message += f" ({len(warnings)} warning(s): " + "; ".join(warnings)[:180] + ")"
        state = "completed"
    except LookupError as exc:
        record_audit(
            {
                "event": "delete_action",
                "identity": fleet_identity,
                "agent": name,
                "cross_host": cross_host,
                "state": "refused",
                "message": str(exc)[:240],
                "path": request.path,
            }
        )
        return JsonResponse({"error": str(exc)}, status=404)
    except Exception as exc:  # stx-allow: fallback (reason: a half-deleted remote is an operator-visible outcome, not a 500 page)
        raw_message = str(exc)  # kept for the server-side audit only
        message = safe_error_message(exc)  # browser-facing: no internal detail (B2)
        state = "failed"
    record_audit(
        {
            "event": "delete_action",
            "identity": fleet_identity,
            "agent": name,
            "cross_host": cross_host,
            "state": state,
            "message": str(message)[:240],
            "raw_message": locals().get("raw_message", "")[:240],
            "path": request.path,
        }
    )
    if state == "failed":
        return JsonResponse({"error": str(message)}, status=502)
    query = urlencode({"operation": "delete", "state": state, "message": str(message)[:240]})
    return HttpResponseRedirect(f"{base}/?{query}")


def _create_template_choices() -> tuple[list[str], list[str], str]:
    """Live template names for the create form — the CLI's own sources.

    Returns ``(inline, dir_templates, error)``. ``inline`` is the
    built-in ``minimal``/``full`` set; ``dir_templates`` is scanned
    from the live agents root exactly as ``sac agents create --help``
    does, so the GUI can never offer a stale list. ``error`` is ""
    unless the scan itself failed (the form still renders inline-only).
    """
    from ..cli_pkg._create import _default_base_dir
    from ..cli_pkg._create_templates import _TEMPLATES
    from ..cli_pkg._new_dir_template import discover_dir_templates

    inline = sorted(_TEMPLATES)
    try:
        base = _default_base_dir()
        dir_templates = sorted(discover_dir_templates(base))
        return inline, dir_templates, ""
    except Exception as exc:  # stx-allow: fallback (reason: an unscannable agents root must not take the whole form down — inline templates still scaffold)
        return inline, [], f"could not scan the agents root for dir-templates: {exc}"


@require_http_methods(["GET", "POST"])
def create_agent(request: HttpRequest):
    """Scaffold a fresh agent spec by name + template — the CREATE half of CRUD.

    The GUI half of ``sac agents create``: renders a name + template
    form (GET) and scaffolds ``<agents-root>/<name>/spec.yaml`` plus
    the ``to_home/`` sibling (POST) through the SAME backend
    (:func:`cli_pkg._create.scaffold_agent`). The template list is
    live-scanned from the agents root on every GET, so it cannot go
    stale. Unknown templates, invalid names and existing specs fail
    loud as 400/409 with the CLI's own reason — never a silent
    redirect, never an overwrite. Edit an existing spec directly.

    Authorization mirrors :func:`launch` at its strictest: the caller
    must be in the lifecycle-operator allowlist. Grants, denials and
    outcomes are recorded in the audit trail.
    """
    from ._authorization import record_audit

    fleet_identity = resolve_identity(request)
    allowed = can_control(fleet_identity, cross_host=False, request=request)
    if request.method == "GET":
        inline, dir_templates, templates_error = _create_template_choices()
        context = _app_context(
            request,
            "Agent Container · Create",
            view_path="create/",
            identity=fleet_identity,
            can_create=allowed,
            inline_templates=inline,
            dir_templates=dir_templates,
            templates_error=templates_error,
            page="create",
        )
        template = "scitex_agent_container/create.html"
        return render(request, template, context)

    # POST — scaffold through the CLI's own backend.
    base = _mount_base(request, "create/")
    if not allowed:
        record_audit(
            {
                "event": "create_denied",
                "identity": fleet_identity,
                "path": request.path,
            }
        )
        return HttpResponseForbidden("You are not authorized for this action.")

    def field(key: str) -> str:
        value = request.POST.get(key, "")
        return value.strip() if isinstance(value, str) else ""

    name, template_name = field("name"), field("template") or "minimal"
    from ..cli_pkg._create import _is_valid_agent_name
    from ..config._reserved_names import reserved_agent_name_error

    if not _is_valid_agent_name(name):
        return JsonResponse(
            {
                "error": (
                    f"Invalid agent name {name!r}. Use lowercase letters, "
                    "digits, '-', and '_' only (dir-as-SSoT convention)."
                )
            },
            status=400,
        )
    reserved_msg = reserved_agent_name_error(name)
    if reserved_msg is not None:
        return JsonResponse({"error": reserved_msg}, status=400)
    try:
        from click import ClickException, UsageError

        from ..cli_pkg._create import scaffold_agent

        spec_path = scaffold_agent(name, template_name=template_name)
        message = f"created {name} ({spec_path})"
        state = "completed"
    except Exception as exc:  # stx-allow: fallback (reason: an unknown template or existing spec is an operator-visible outcome, not a 500 page)
        from click import ClickException, UsageError

        raw_message = str(exc)  # kept for the server-side audit only
        if isinstance(exc, UsageError):
            status, state = 400, "refused"
            message = exc.format_message()
        elif isinstance(exc, ClickException):
            status, state = 409, "refused"
            message = exc.format_message()
        else:
            status, state = 502, "failed"
            message = safe_error_message(exc)  # browser-facing: no internal detail (B2)
        record_audit(
            {
                "event": "create_action",
                "identity": fleet_identity,
                "agent": name,
                "cross_host": False,
                "state": state,
                "message": str(message)[:240],
                "raw_message": locals().get("raw_message", "")[:240],
                "path": request.path,
            }
        )
        return JsonResponse({"error": str(message)}, status=status)
    record_audit(
        {
            "event": "create_action",
            "identity": fleet_identity,
            "agent": name,
            "cross_host": False,
            "state": state,
            "message": str(message)[:240],
            "path": request.path,
        }
    )
    query = urlencode({"operation": "create", "state": state, "message": str(message)[:240]})
    return HttpResponseRedirect(f"{base}/{name}/?{query}")


def _a2a_peers(rows: list[dict], statuses: dict) -> list[dict]:
    """Project scoped rows into the peer-reachability table.

    Ports and turn URLs come from the SAME batched fleet read the dashboard
    already makes (``sac a2a list`` reads the same ``GET /agents`` source);
    liveness of the inbox channel (``inbox_reachable``) rides on the status
    rows the timeline already projects. Nothing new is probed from the web
    process — this is a projection, not a scanner.
    """
    from ._projection import project_row

    peers = []
    for row in rows:
        name = row.get("name")
        status = statuses.get(name) if isinstance(name, str) else None
        if isinstance(status, Exception) or not isinstance(status, dict):
            status = {}
        projected = project_row(row, status)
        inbox = status.get("inbox_reachable", row.get("inbox_reachable", "unknown"))
        inbox = str(inbox).strip().lower() if inbox not in (None, "") else "unknown"
        if inbox not in ("true", "false"):
            inbox = "unknown"
        peers.append(
            {
                "name": projected["name"],
                "a2a_port": projected["a2a_port"],
                "turn_url": projected["turn_url"],
                "host": projected["host"],
                "cross_host": projected["cross_host"],
                "state_label": projected["state_label"],
                "state_tone": projected["state_tone"],
                "inbox_reachable": inbox,
            }
        )
    return peers


def _read_grants() -> tuple[list[dict] | None, str]:
    """Read the peer allowlist with the CLI's own primitive.

    ``sac a2a grants`` lists ``_state.state_store_nodes.list_comms_grants``;
    this is the same call, so the web table and the CLI cannot disagree about
    what is granted. The store may live somewhere this web process cannot see
    (or need a PostgreSQL cluster it has no route to) — that is an explicit
    unavailable state, never an empty table masquerading as "no grants".
    """
    try:
        from .._state.state_store_nodes import list_comms_grants

        return list_comms_grants(), ""
    except Exception as exc:  # stx-allow: fallback (reason: an unreadable grant store is a STATE to show)
        return None, safe_error_message(exc)


@require_GET
def a2a_panel(request: HttpRequest):
    """The A2A panel: peer reachability + the peer allowlist.

    Read-only by default. The reachability half is projected from the existing
    fleet read; the allowlist half is the CLI's ``a2a grants`` listing. The
    mutation forms (grant/unblock/block/revoke) render only for lifecycle
    operators and POST to :func:`a2a_action`, which gates and audits them.
    """
    fleet = RemoteFleet.from_environment()
    identity = resolve_identity(request)
    try:
        rows = scope_rows(fleet.list_all(), identity)
        comm_error = ""
    except Exception as exc:  # stx-allow: fallback (reason: listener unreachable is a state)
        rows, comm_error = [], safe_error_message(exc)
    names = [str(r["name"]) for r in rows if isinstance(r.get("name"), str)]
    try:
        statuses = fleet.read_statuses(names)
    except Exception:  # stx-allow: fallback (reason: per-agent reachability degrades to unknown)
        statuses = {}
    grants, grants_error = _read_grants()
    context = _app_context(
        request,
        "Agent Container · A2A",
        view_path="a2a/",
        peers=_a2a_peers(rows, statuses if isinstance(statuses, dict) else {}),
        grants=grants,
        grants_error=grants_error,
        identity=identity,
        crosshost_authorized=identity in _crosshost_allowlist(),
        can_operate=can_control(identity, cross_host=False, request=request),
        notice=_delivery_notice(request),
        comm_error=comm_error,
        page="a2a",
    )
    template = "scitex_agent_container/a2a.html"
    return render(request, template, context)


#: The peer-allowlist mutations the panel offers. The same four verbs the CLI
#: offers (``sac a2a {grant,unblock,block,revoke}``); ``grant`` is the CLI's
#: legacy alias of ``unblock`` and behaves the same here.
_A2A_DECISIONS = frozenset({"grant", "unblock", "block", "revoke"})


@require_POST
def a2a_action(request: HttpRequest):
    """Decide one peer-allowlist mutation, gated and audited.

    Authorization mirrors :func:`lifecycle_action` at its strictest: the
    caller must be in the lifecycle-operator allowlist. The write itself goes
    through the CLI's own path — ``dispatch_acl_decision`` for
    grant/unblock/block (which routes in-SIF to the host listener, bare-host
    to the local store) and ``revoke_send`` for revoke — so the web console
    cannot grant something the CLI would refuse. Grants and denials are
    recorded in the audit trail; a backend failure redirects with
    ``state=failed`` rather than 500ing.
    """
    from ._authorization import record_audit

    identity = resolve_identity(request)
    base = _mount_base(request, "a2a/action")

    def field(key: str) -> str:
        value = request.POST.get(key, "")
        return value.strip() if isinstance(value, str) else ""

    decision, sender, target, note = (
        field("decision"),
        field("sender"),
        field("target"),
        field("note"),
    )
    if decision not in _A2A_DECISIONS:
        return JsonResponse({"error": "unknown allowlist decision"}, status=400)
    if not (_is_launch_name(sender) and _is_launch_name(target)):
        query = urlencode(
            {
                "operation": f"a2a-{decision}",
                "state": "refused",
                "message": "Provide valid sender and target agent names.",
            }
        )
        return HttpResponseRedirect(f"{base}/a2a/?{query}")
    if not can_control(identity, cross_host=False, request=request):
        record_audit(
            {
                "event": "a2a_acl_denied",
                "identity": identity,
                "decision": decision,
                "sender": sender,
                "target": target,
                "path": request.path,
            }
        )
        return HttpResponseForbidden("You are not authorized for this action.")
    try:
        if decision == "revoke":
            from .._state.state_store_nodes import revoke_send

            removed = revoke_send(sender=sender, target=target)
            message = f"revoked {sender} -> {target}" if removed else f"no grant {sender} -> {target}"
        else:
            from ..cli_pkg._a2a_acl_dispatch import dispatch_acl_decision

            dispatch_acl_decision(
                "unblock" if decision == "grant" else decision,
                sender=sender,
                target=target,
                note=note or None,
            )
            message = f"{decision} {sender} -> {target}"
        state = "completed"
    except Exception as exc:  # stx-allow: fallback (reason: the failed delegate is reported in the gui-audit.log audit trail, not raised)
        raw_message = str(exc)  # kept for the server-side audit only
        message = safe_error_message(exc)  # browser-facing: no internal detail (B2)
        state = "failed"
    record_audit(
        {
            "event": "a2a_acl_action",
            "identity": identity,
            "decision": decision,
            "sender": sender,
            "target": target,
            "state": state,
            "message": str(message)[:240],
            "raw_message": locals().get("raw_message", "")[:240],
            "path": request.path,
        }
    )
    query = urlencode(
        {"operation": f"a2a-{decision}", "state": state, "message": str(message)[:240]}
    )
    return HttpResponseRedirect(f"{base}/a2a/?{query}")


def _summary(agents: list[dict]) -> dict:
    total = len(agents)
    alive = sum(1 for a in agents if a["state_tone"] == "good")
    attention = sum(1 for a in agents if a["state_tone"] in {"warn", "bad"})
    cross = sum(1 for a in agents if a["cross_host"])
    return {"total": total, "alive": alive, "attention": attention, "cross_host": cross}


#: Operations the detail/a2a notice banner will render. Lifecycle and message
#: POSTs redirect back with ``?operation=&state=&message=``; only these
#: server-minted operation names get a banner, so an arbitrary query string
#: cannot inject banner copy. ``a2a-*`` covers the peer-allowlist mutations.
_NOTICE_OPERATIONS = frozenset(
    {"start", "stop", "restart", "launch", "message", "control", "create", "forget", "delete"}
)

#: Delivery states the bridge and the lifecycle delegate report.
_NOTICE_STATES = frozenset(
    {"completed", "failed", "refused", "delivered", "replay"}
)


def _delivery_notice(request: HttpRequest) -> dict | None:
    """The last delivery outcome, from the POST-redirect query string.

    ``lifecycle_action`` / ``message_action`` / ``launch`` / ``a2a_action`` /
    ``forget_action`` / ``delete_action`` / ``create_agent``
    never render directly: they redirect to a GET carrying
    ``operation``/``state``/``message`` (and ``dispatch_id`` for message
    deliveries). This reads that triple back so the next paint can show the
    delivery status next to the form that caused it. Returns None when there
    is no (valid) outcome to report — the normal first visit.
    """
    operation = request.GET.get("operation") or ""
    if not isinstance(operation, str):
        return None
    operation = operation.strip()
    if not (operation in _NOTICE_OPERATIONS or operation.startswith("a2a-")):
        return None
    state = request.GET.get("state") or ""
    state = state.strip() if isinstance(state, str) else ""
    if state not in _NOTICE_STATES:
        return None
    message = request.GET.get("message") or ""
    message = message.strip()[:240] if isinstance(message, str) else ""
    dispatch_id = request.GET.get("dispatch_id") or ""
    dispatch_id = dispatch_id.strip()[:64] if isinstance(dispatch_id, str) else ""
    return {
        "operation": operation,
        "state": state,
        "message": message,
        "dispatch_id": dispatch_id,
    }


def _crosshost_allowlist() -> frozenset[str]:
    import os

    from ._constants import CROSSHOST_OPERATORS_ENV

    return frozenset(p.strip() for p in os.environ.get(CROSSHOST_OPERATORS_ENV, "").split(",") if p.strip())


__all__ = ["a2a_action", "a2a_panel", "create_agent", "delete_action", "detail", "fleet_api", "forget_action", "index", "launch", "lifecycle_action"]
