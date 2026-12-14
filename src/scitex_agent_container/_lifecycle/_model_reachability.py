"""Is the agent's model endpoint reachable? Read from the harness's own log.

A harness that loses its model endpoint (tunnel down, provider host gone)
typically retries, logs the failure, ends its turn and sits idle. Nothing
crashes, so a runner that waits for a done-marker or its budget holds the
slot for the whole budget. This module turns the harness log into one
machine-readable verdict a runner can act on::

    {"state": "ok" | "unreachable" | "unknown", "reason": ...,
     "successful_calls": N, "failures": N, "connection_failures": N,
     "first_event_at": ..., "last_event_at": ..., "last_success_at": ...,
     "last_error_at": ..., "error_type": ..., "grace_seconds": G, ...}

Only Hermes is understood today (``$HERMES_HOME/logs/agent.log``). Its
main-loop lines look like::

    2026-12-14 17:11:05,120 INFO [<session>] agent.conversation_loop: API call #3: model=...
    2026-12-14 17:11:09,500 WARNING [<session>] ...: API call failed (attempt 3/3) error_type=APIConnectionError ...
    2026-12-14 17:11:11,981 ERROR [<session>] agent.conversation_loop: API call failed after 3 retries. Connection error. | ...

A ``Non-retryable client error`` line (a 401/403 the endpoint returned) is
also a terminal failure of that call.

``unreachable`` means: the LATEST main-loop model event is a
failed-after-retries with a connection-type error (connection error,
timeout, connection refused), and no successful call followed it for
``grace_seconds``. A failure the endpoint itself answered (401, 429, a 500)
is not unreachability: the state stays ``ok`` and ``error_type`` names it.
Any other engine, a missing log, or no model event yet is ``unknown`` with
the reason stated. Only counts, timestamps and the exception class name are
reported: never the log message, prompt text, URLs or keys.

Timestamps are the log's own wall-clock strings (local time of whoever
wrote them, ISO form, no zone). Ages are measured on that same clock: the
writer's "now" is the last stamped line plus the time since the file was
last written, so a container/host time-zone difference cannot skew them.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Iterable

__all__ = [
    "DEFAULT_GRACE_SECONDS",
    "HERMES_AGENT_LOG",
    "assess_hermes_log",
    "assess_lines",
    "model_reachability",
    "unknown",
]

DEFAULT_GRACE_SECONDS = 120.0
#: Relative to the harness HOME (``$HOME``), not ``$HERMES_HOME``.
HERMES_AGENT_LOG = Path(".hermes") / "logs" / "agent.log"
_MAX_LOG_BYTES = 64 << 20  # read at most the last 64 MiB

_LINE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})(?:,(?P<ms>\d{1,6}))?\s+"
    r"(?P<level>[A-Z]+)\s+(?:\[[^\]]*\]\s+)?(?P<logger>[\w.\-]+):\s?(?P<msg>.*)$"
)
_SUCCESS = re.compile(r"API call #\d+: model=")
#: Terminal failures of one model call: retries exhausted, or not retryable.
_FAILED_AFTER = re.compile(
    r"API call failed after \d+ retries|Non-retryable client error"
)
_ATTEMPT = re.compile(r"API call failed \(attempt \d+/\d+[^)]*\)")
_ERROR_TYPE = re.compile(r"error_type=([A-Za-z_][\w.]*)")
#: Exception class names that mean "the endpoint did not answer".
_CONNECTION_TYPES = re.compile(
    r"(Connection|Connect|Timeout|TimedOut|Unreachable|NetworkError|"
    r"RemoteProtocolError|ProtocolError)",
    re.IGNORECASE,
)
#: Message phrases (when no class name was logged) meaning the same.
_CONNECTION_TEXT = re.compile(
    r"connection (error|refused|reset|aborted)|timed out|timeout|"
    r"name or service not known|no route to host|network is unreachable",
    re.IGNORECASE,
)


def unknown(reason: str, **extra: Any) -> dict[str, Any]:
    """The ``unknown`` verdict with its reason (no counts claimed)."""
    return {"state": "unknown", "reason": reason, **extra}


def _iso(ts: str, ms: str | None) -> str:
    return ts.replace(" ", "T") + (f".{ms[:3].ljust(3, '0')}" if ms else "")


def _epoch(ts: str) -> float | None:
    try:
        return time.mktime(time.strptime(ts, "%Y-%m-%d %H:%M:%S"))
    except (ValueError, OverflowError):
        return None


def _is_main_loop(logger: str) -> bool:
    return logger.endswith("conversation_loop")


def assess_lines(
    lines: Iterable[str],
    *,
    grace_seconds: float = DEFAULT_GRACE_SECONDS,
    now: float | None = None,
) -> dict[str, Any]:
    """The verdict for Hermes log ``lines`` (oldest first).

    ``now`` (epoch seconds, default the current time) is what the grace is
    measured against; pass ``grace_seconds=0`` when the run is over and no
    later call can arrive.
    """
    now = time.time() if now is None else now
    successes = failures = conn_failures = 0
    first_at = last_at = last_ok_at = last_err_at = None
    last_kind: str | None = None  # "ok" | "connection" | "other"
    last_err_epoch: float | None = None
    error_type: str | None = None
    pending_type: str | None = None  # class name from the latest attempt line
    for raw in lines:
        m = _LINE.match(raw.rstrip("\n"))
        if m is None:
            continue
        msg, logger = m.group("msg"), m.group("logger")
        if _ATTEMPT.search(msg):
            t = _ERROR_TYPE.search(msg)
            pending_type = t.group(1) if t else pending_type
            continue
        if not _is_main_loop(logger):
            continue
        stamp = _iso(m.group("ts"), m.group("ms"))
        if _SUCCESS.search(msg):
            successes += 1
            last_ok_at = stamp
            last_kind = "ok"
            pending_type = None
        elif _FAILED_AFTER.search(msg):
            failures += 1
            etype = pending_type
            if etype is None:
                t = _ERROR_TYPE.search(msg)
                etype = t.group(1) if t else None
            # The class name decides when logged; the message text (which can
            # quote a provider's error body) only when it is not.
            connection = bool(
                _CONNECTION_TYPES.search(etype)
                if etype
                else _CONNECTION_TEXT.search(msg)
            )
            if etype is None and connection:
                etype = "connection_error"
            conn_failures += connection
            last_kind = "connection" if connection else "other"
            last_err_at, last_err_epoch = stamp, _epoch(m.group("ts"))
            error_type = etype
            pending_type = None
        else:
            continue
        first_at = first_at or stamp
        last_at = stamp
    counts = {
        "successful_calls": successes,
        "failures": failures,
        "connection_failures": conn_failures,
        "first_event_at": first_at,
        "last_event_at": last_at,
        "last_success_at": last_ok_at,
        "last_error_at": last_err_at,
        "error_type": error_type,
        "grace_seconds": grace_seconds,
    }
    if last_kind is None:
        return unknown("no model call logged yet", **counts)
    if last_kind == "ok":
        return {"state": "ok", "reason": "latest model call succeeded", **counts}
    if last_kind == "other":
        return {
            "state": "ok",
            "reason": "latest model call failed, but the endpoint answered",
            **counts,
        }
    age = None if last_err_epoch is None else max(0.0, now - last_err_epoch)
    counts["seconds_since_last_error"] = None if age is None else round(age, 1)
    if age is not None and age < grace_seconds:
        return unknown(
            "connection failure is within the grace period; a retry may still succeed",
            **counts,
        )
    return {
        "state": "unreachable",
        "reason": "latest model call failed after retries with a connection-type "
        "error and no call has succeeded since",
        **counts,
    }


def _tail_lines(path: Path) -> list[str]:
    with open(path, "rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - _MAX_LOG_BYTES))
        data = fh.read()
    lines = data.decode("utf-8", errors="replace").splitlines()
    return lines[1:] if size > _MAX_LOG_BYTES else lines


def _log_clock_now(lines: list[str], written_ago: float) -> float | None:
    """ "Now" on the clock of whoever wrote the log, not of this reader.

    The log's timestamps are the writer's local wall clock (its time zone
    may differ from this host's). The last stamped line was written when the
    file was last modified, so writer-now = last stamp + time since that
    write. Grace ages are then differences on one clock.
    """
    for raw in reversed(lines):
        m = _LINE.match(raw)
        if m is not None:
            last = _epoch(m.group("ts"))
            if last is not None:
                return last + written_ago
    return None


def assess_hermes_log(
    log_path: Path,
    *,
    grace_seconds: float = DEFAULT_GRACE_SECONDS,
    now: float | None = None,
) -> dict[str, Any]:
    """The verdict for one Hermes ``agent.log``; ``unknown`` when unreadable."""
    log_path = Path(log_path)
    if not log_path.is_file():
        return unknown("no Hermes agent.log to read", harness="hermes")
    try:
        lines = _tail_lines(log_path)
        written_ago = max(0.0, time.time() - log_path.stat().st_mtime)
    except OSError as exc:
        return unknown(
            f"Hermes agent.log unreadable ({type(exc).__name__})", harness="hermes"
        )
    if now is None:
        now = _log_clock_now(lines, written_ago)
    verdict = assess_lines(lines, grace_seconds=grace_seconds, now=now)
    verdict.update(harness="hermes", source="hermes logs/agent.log")
    return verdict


def model_reachability(
    harness: str | None,
    homes: Iterable[Path],
    *,
    grace_seconds: float = DEFAULT_GRACE_SECONDS,
    now: float | None = None,
) -> dict[str, Any]:
    """The verdict for an agent running ``harness`` with candidate ``homes``.

    ``homes`` are host paths of the harness ``$HOME`` (the state-dir home,
    an overlay's upper home); the most recently written log wins.
    """
    name = str(harness or "").strip().lower()
    if name != "hermes":
        return unknown(
            f"no reachability detector for harness {name or 'unset'!r}",
            harness=name or None,
        )
    logs = [Path(h) / HERMES_AGENT_LOG for h in homes if h is not None]
    found = [p for p in logs if p.is_file()]
    if not found:
        return unknown("no Hermes agent.log to read", harness="hermes")
    newest = max(found, key=lambda p: p.stat().st_mtime)
    return assess_hermes_log(newest, grace_seconds=grace_seconds, now=now)
