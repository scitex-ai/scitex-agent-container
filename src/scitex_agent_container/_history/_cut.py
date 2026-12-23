"""Shorten a session file before it is converted for another harness.

A long conversation holds far more than its model still sees: every compaction
starts a new window, but the file keeps all earlier turns. Converters copy the
whole file, so the new harness would start far over its context limit.

* Claude Code writes its compaction summary as plain text. The part from the
  last compaction on is what the model sees, and it is enough.
* Codex writes its summary encrypted; only OpenAI can read it. What is readable
  are the messages themselves, so those are kept from the whole conversation.
  Texts the harness injected, repeats of the same user message (scheduled
  nudges) and all but the newest tool calls are left out.
"""

from __future__ import annotations

import json
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass

CODEX_TOOL_CALLS = 30
CODEX_TOOL_OUTPUT_CHARS = 2000
CODEX_MESSAGE_CHARS = 400_000

# User-role texts that Codex adds itself; the new harness has its own.
_CODEX_INJECTED = (
    "# AGENTS.md instructions",
    "<environment_context>",
    "<user_instructions>",
    "<turn_aborted>",
)


@dataclass(frozen=True)
class CutReport:
    """What was kept and what was left out, for the note and the log."""

    messages: int
    repeats_dropped: int
    old_messages_dropped: int
    tool_calls: int
    tool_calls_dropped: int
    outputs_shortened: int


def cut_claude(lines: Iterable[str]) -> list[str]:
    """Return the records from the last compaction on, or all of them."""
    kept = [line for line in lines if line.strip()]
    start = 0
    for index, line in enumerate(kept):
        if '"compact_boundary"' not in line:
            continue
        record = json.loads(line)
        if (record.get("type"), record.get("subtype")) == (
            "system",
            "compact_boundary",
        ):
            start = index
    return kept[start:]


def _message_text(payload: dict) -> str:
    return "".join(
        str(part.get("text", ""))
        for part in payload.get("content") or []
        if isinstance(part, dict)
    )


def _shorten(value: object, limit: int) -> tuple[object, bool]:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if len(text) <= limit:
        return value, False
    return f"{text[:limit]}\n[{len(text) - limit} more characters left out]", True


def _codex_note(report: CutReport, stamp: str) -> str:
    text = (
        "[Note from sac] This conversation was held in Codex and continues here. "
        f"Kept: {report.messages} messages and the last {report.tool_calls} tool "
        f"calls. Left out: {report.tool_calls_dropped} older tool calls, "
        f"{report.repeats_dropped} repeats of the same user message, "
        f"{report.old_messages_dropped} oldest messages; {report.outputs_shortened} "
        "tool outputs are shortened. Codex's own summaries are encrypted and could "
        "not be carried over. Check files, cards and git before you rely on a "
        "detail from here."
    )
    payload = {
        "type": "message",
        "role": "user",
        "content": [{"type": "input_text", "text": text}],
    }
    return json.dumps(
        {"timestamp": stamp, "type": "response_item", "payload": payload},
        ensure_ascii=False,
    )


def cut_codex(
    lines: Iterable[str],
    *,
    tool_calls: int = CODEX_TOOL_CALLS,
    output_chars: int = CODEX_TOOL_OUTPUT_CHARS,
    message_chars: int = CODEX_MESSAGE_CHARS,
) -> tuple[list[str], CutReport]:
    """Return a short, readable rollout and a report of what is missing."""
    meta: str | None = None
    messages: OrderedDict[int, tuple[dict, int]] = OrderedDict()
    calls: OrderedDict[str, dict[int, dict]] = OrderedDict()
    seen: set[str] = set()
    repeats = 0
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("type") == "session_meta" and meta is None:
            meta = line.rstrip("\n")
        if record.get("type") != "response_item":
            continue
        payload = record.get("payload") or {}
        kind = str(payload.get("type") or "")
        if kind == "message":
            role = payload.get("role")
            text = _message_text(payload)
            if role not in ("user", "assistant") or not text.strip():
                continue
            if role == "user":
                if text.lstrip().startswith(_CODEX_INJECTED):
                    continue
                if text in seen:
                    repeats += 1
                    continue
                seen.add(text)
            messages[index] = (record, len(text))
        elif kind.endswith(("_call", "_call_output")) and payload.get("call_id"):
            calls.setdefault(str(payload["call_id"]), {})[index] = record
    if meta is None:
        raise ValueError("not a Codex session file: it has no session_meta record")

    # Newest messages first, until the size limit.
    size = 0
    old = 0
    kept: dict[int, dict] = {}
    for index, (record, length) in reversed(messages.items()):
        if size + length > message_chars:
            old = len(messages) - len(kept)
            break
        size += length
        kept[index] = record

    # A call without its output (or the reverse) is refused by the converters.
    pairs = [pair for pair in calls.values() if len(pair) == 2]
    recent = pairs[-tool_calls:] if tool_calls > 0 else []
    shortened = 0
    for pair in recent:
        for index, record in pair.items():
            payload = dict(record["payload"])
            for key in ("output", "input", "arguments"):
                if key in payload:
                    payload[key], cut = _shorten(payload[key], output_chars)
                    shortened += cut
            kept[index] = {**record, "payload": payload}

    report = CutReport(
        messages=len(messages) - old,
        repeats_dropped=repeats,
        old_messages_dropped=old,
        tool_calls=len(recent),
        tool_calls_dropped=len(calls) - len(recent),
        outputs_shortened=shortened,
    )
    ordered = [kept[index] for index in sorted(kept)]
    stamp = str(ordered[0].get("timestamp", "")) if ordered else ""
    body = [json.dumps(record, ensure_ascii=False) for record in ordered]
    return [meta, _codex_note(report, stamp), *body], report
