"""``DELETE /agents/<name>`` handler for ``sac listen`` (extracted from server.py).

Hosts the agent-lifecycle DELETE responsibility — stop a running agent
(SIGTERM), or surface the stillborn / not-found / ACL-deny cases with
the right status code. Split out of
:mod:`scitex_agent_container._listen.server` (which grew past the
per-file line cap). ``server.py`` re-imports :func:`agent_delete` so
route registration (:func:`_v1_agent_routes`) and the historical
``from ..._listen.server import agent_delete`` import path keep working
unchanged. No behaviour change — this is a pure extraction of one
cohesive responsibility (agent-lifecycle delete), mirroring the existing
``_node_channel`` / ``_agent_exec`` extractions.
"""

from __future__ import annotations

import asyncio
import os
import signal
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from .._runners._session_state import state_dir_for
from .._state._lineage import descendants_of
from ._acl import deny_response
from ._agent_exec_liveness import _pid_alive
from ._agent_name import checks_agent_name
from ._request_caller import resolve_request_caller

__all__ = ["agent_delete"]


#: How long a request waits for the process to end before it says that it runs on.
_EXIT_WAIT_S = 15.0
_EXIT_POLL_S = 0.1


def _is_running(pid: int) -> bool:
    """Does ``pid`` still run? A process that only waits to be reaped does not."""
    if not _pid_alive(pid):
        return False
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    except OSError:  # no /proc, or it ended right now: the next look decides
        return True
    return stat.rpartition(")")[2].split()[0] not in ("Z", "X")


@checks_agent_name
async def agent_delete(
    request: Request,
    *,
    descendants: Callable[..., set[str]] = descendants_of,
    send_signal: Callable[[int, int], None] = os.kill,
    exit_wait_s: float = _EXIT_WAIT_S,
) -> JSONResponse:
    """DELETE /agents/<name> — stop the agent.

    Five cases distinguished by the response code:

      * **200 OK** — SIGTERM sent and the process has ended.
      * **504** — SIGTERM sent, the process still runs after the wait;
        the body says ``"stopped": false``.
      * **410 Gone** (PR-1) — agent is *stillborn*: a ``STARTUP_FAILED``
        marker is on disk (set by the POST /agents handler on a
        non-zero ``sac agents start`` exit). The body carries the
        failure details so the caller doesn't need to also
        ``GET .../status``.
      * **404 Not Found** — agent never existed or was already deleted.
      * **403 Forbidden** — the request carries the token of an agent
        that is neither the target nor above it in the lineage, or a
        token nobody was given. Body shape:
        ``{"error": "ACL deny", "kind": "acl_deny", "reason": "..."}``
        — the 5th kind in the wire taxonomy pinned with clew. This is
        narrower than :func:`._acl.check_lineage_acl`: a group gives no
        right to end an agent. The host-wide key alone is the operator.

    Splitting 410 from 404 is the operator-actionable difference:
    "never existed" vs. "existed, has been removed". Splitting 403
    from both is identity-actionable: the agent exists (or doesn't,
    irrelevant) but the caller can't touch it.
    """
    name = request.path_params["name"]
    # Runs BEFORE we touch the state dir / pid file, so a refused caller learns
    # nothing about whether the target exists.
    who = resolve_request_caller(request.state, None)
    if who.refusal:
        return deny_response(who.refusal)
    caller = who.caller
    if caller and caller != name and name not in descendants(name=caller):
        return deny_response(
            f"{caller!r} may not end {name!r}: an agent is ended by itself, by an "
            "agent above it in the lineage, or by the operator on the host"
        )
    sd = state_dir_for(name)
    pid_file = sd / "pid"
    if not pid_file.is_file():
        # PR-1 — distinguish stillborn (have STARTUP_FAILED marker) from
        # genuinely not-found. Stillborn → 410 Gone + the structured
        # failure body the operator/orchestrator can branch on without
        # also hitting GET /agents/<name>/status.
        #
        # Wire shape per clew review (#287):
        #
        # The "headline" failure fields (status, phase, kind, failed_at,
        # runtime_dir, remediation_hint) are LIFTED to the top level so a
        # clew-launcher error renderer can branch / display without
        # walking into ``details``. ``see_also`` is the host-absolute
        # path to the on-disk marker so a human / sysadmin can ``cat``
        # the marker (and the peer ``stdout.log`` / ``stderr.log`` in
        # the same directory) without recomputing it. The full marker
        # remains under ``details`` for parity with the marker file
        # contents (and so an orchestrator can hash it for dedupe).
        from .._lifecycle._startup_failed import MARKER_FILENAME, read_marker

        marker = read_marker(sd)
        if marker is not None:
            from .._lifecycle._startup_failed_supersede import liveness_since_failure

            runtime_dir = marker.get("runtime_dir", str(sd.resolve()))
            body: dict[str, Any] = {
                "name": name,
                "status": "startup_failed",
                "kind": marker.get("kind"),
                "phase": marker.get("phase"),
                "failed_at": marker.get("failed_at"),
                "runtime_dir": runtime_dir,
                "remediation_hint": marker.get("remediation_hint", ""),
                "see_also": f"{runtime_dir}/{MARKER_FILENAME}",
                "details": marker,
            }
            refuted_by = liveness_since_failure(sd, marker, name=name)
            if refuted_by:
                body["startup_failed_superseded_by"] = refuted_by
            return JSONResponse(body, status_code=410)
        return JSONResponse({"error": "no pid file"}, status_code=404)
    try:
        pid = int(pid_file.read_text().strip())
        if pid <= 1:
            raise ValueError(f"pid file of {name!r} names no agent process: {pid}")
        send_signal(pid, signal.SIGTERM)
    except (OSError, ValueError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)
    deadline = time.monotonic() + exit_wait_s
    while _is_running(pid):
        if time.monotonic() >= deadline:
            return JSONResponse(
                {
                    "name": name,
                    "stopped": False,
                    "pid": pid,
                    "error": (
                        f"process {pid} got SIGTERM and still runs after "
                        f"{exit_wait_s:g} s; ask again, or end it on the host"
                    ),
                },
                status_code=504,
            )
        await asyncio.sleep(_EXIT_POLL_S)
    return JSONResponse({"name": name, "stopped": True, "pid": pid})
