"""Rendering helpers of ``sac agents status`` (split from ``status_cmds``).

``status_cmds`` re-exports every name here, so existing imports keep working.
"""

from __future__ import annotations

import sys

from ._timefmt import format_jst


def _status_via_host_listen(name: str, detail_level: int = 0) -> None:
    """In-SIF per-agent status proxy — GET /agents/<name>/status.

    PR-3 Checkpoint 3 — the path the ``sac agents status <name>``
    CLI takes when running inside an apptainer SIF. Emits one
    :func:`_in_sif_outcome.outcome_to_stdout_json` line to stdout
    (the wire-stable shape pinned in Checkpoint 2) and exits with
    the table-mapped code.

    Never raises — every failure mode (transport, ACL deny, etc.)
    is mapped into an outcome with the structured ``kind`` tag the
    consumer branches on. The host's lineage-scoped ACL gate is
    the authority; an unauthorised caller gets ``kind=acl_deny``
    + exit 5.
    """
    from .._lifecycle._in_sif_http_client import (
        HostListenTransportError,
        host_listen_call,
    )
    from .._lifecycle._in_sif_outcome import (
        build_outcome,
        outcome_to_stdout_json,
        transport_outcome,
    )

    try:
        suffix = f"?detail={min(3, detail_level)}" if detail_level else ""
        status, body = host_listen_call("GET", f"/agents/{name}/status{suffix}")
        outcome = build_outcome(http_status=status, body=body)
    except HostListenTransportError as exc:
        outcome = transport_outcome(str(exc), url=exc.url)
    sys.stdout.write(outcome_to_stdout_json(outcome))
    sys.exit(outcome.exit_code)


def _encode_safe_cell(value: object, encoding: str) -> str:
    """Stringify ``value`` for a rich table cell, coerced to round-trip
    through ``encoding``.

    ``agent_status()`` surfaces free-form runtime content verbatim
    (``extensions``, tmux ``pane_text``, ``CLAUDE.md`` snippets, tool-input
    previews, ...) that can carry non-ASCII characters -- including the
    Claude Code TUI's own prompt glyph, which shows up in almost every
    live agent's captured pane text. When the process's stdout encoding
    is not UTF-8 (locale-stripped containers, cron, some SSH sessions --
    exactly this project's own apptainer SIF deployments), rendering that
    text raises ``UnicodeEncodeError`` partway through ``console.print``.
    Replacing unencodable characters here -- before the cell is ever
    added to the table -- prevents the crash instead of masking it with
    a broad try/except around the print call.
    """
    text = str(value)
    try:
        text.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return text.encode(encoding, errors="replace").decode(encoding)
    return text


def _format_claude_account_block(meta: dict) -> list[str]:
    """Render the ``Claude Code account`` section as a list of text lines.

    Missing values render as ``-``. Returns ``[]`` if no fields are set
    (i.e. every value is ``None``) so the section is omitted entirely.
    """
    if not any(v is not None for v in meta.values()):
        return []

    def _fmt(value):
        return "-" if value is None else str(value)

    email = _fmt(meta.get("email_address"))
    org = _fmt(meta.get("organization_name"))
    display = _fmt(meta.get("display_name"))
    billing = _fmt(meta.get("billing_type"))
    sub_type = meta.get("subscription_type")
    tier = meta.get("rate_limit_tier")
    if sub_type is None and tier is None:
        sub_line = "-"
    else:
        sub_line = f"{_fmt(sub_type)}  (tier: {_fmt(tier)})"
    avail = meta.get("has_available_subscription")
    if avail is None:
        avail_line = "-"
    else:
        avail_line = "yes" if avail else "no"
    extra_enabled = meta.get("has_extra_usage_enabled")
    extra_reason = meta.get("cached_extra_usage_disabled_reason")
    if extra_enabled is None and extra_reason is None:
        extra_line = "-"
    elif extra_enabled:
        extra_line = "enabled"
    else:
        extra_line = "disabled"
        if extra_reason:
            extra_line += f" (reason: {extra_reason})"
    # Operator 2026-07-13: the raw ``...T...Z`` ISO stamp is unreadable;
    # render it as a JST wall clock (``YYYY-MM-DD HH:MM (JST)``) via the
    # shared _timefmt SSOT. ``format_jst`` already returns ``-`` for a
    # missing/unparseable value, matching the ``_fmt`` fallback above.
    since = format_jst(meta.get("subscription_created_at"))

    return [
        "Claude Code account",
        f"  Email:          {email}",
        f"  Organization:   {org}",
        f"  Display name:   {display}",
        f"  Billing type:   {billing}",
        f"  Subscription:   {sub_line}",
        f"  Available:      {avail_line}",
        f"  Extra usage:    {extra_line}",
        f"  Since:          {since}",
    ]
