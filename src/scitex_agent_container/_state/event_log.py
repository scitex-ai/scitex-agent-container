"""Ring-buffer event log for Claude Code hook events.

Claude Code invokes configured commands on ``PreToolUse``,
``PostToolUse``, ``UserPromptSubmit``, and ``Stop``. We capture the
JSON payloads into a per-agent ring-buffer at
``<scitex-root>/agent-container/runtime/events/<agent>.jsonl`` so downstream
consumers (``agent_meta.collect_rich``) can surface recent tool calls
/ prompts / stops without the agent itself having to act.

Design rules
------------
- **Non-agentic.** Pure file I/O plus a tiny regex on the payload.
- **Written directly.** The hook waits for the write (about a
  millisecond), so an event is on file before the tool runs. Nothing can be
  lost between a queue and the file, and events keep their order.
- **One writer at a time.** Appending and trimming to the cap happen under one
  lock; parallel tool calls lose no event.
- **Cheap to import.** ``event ingest`` runs on every tool call of every agent
  and loads this module without the CLI (``_scitex_agent_container_bootstrap``).
  Only the standard library and ``local_state`` belong at the top.
- **Fail-closed.** Any exception inside the hook handler is swallowed
  so hooks can never break the agent session.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from scitex_config._ecosystem import local_state as _local_state

TYPE_CHECKING = False
if TYPE_CHECKING:  # loading ``typing`` is slow, and this runs as a hook
    from typing import Any

DEFAULT_CAP_LINES = 500
PREVIEW_MAX_CHARS = 300


def _redacted_preview(text: Any) -> str:
    """Redact secret-shaped values, THEN truncate to the preview cap.

    Every preview this module writes lands in a DURABLE per-agent JSONL under
    the events root. Tool inputs and tool responses are arbitrary text an agent
    happened to handle, so anything the agent read — a credential file, an
    environment dump, a command that echoed a token — was being written to disk
    in cleartext and kept.

    Redaction runs BEFORE truncation so the matcher always sees the whole
    string. Stated honestly: against the CURRENT patterns that ordering is
    defence in depth rather than a demonstrated fix — a truncated ``sk-ant-``
    fragment still matches its own pattern, so truncate-first would usually
    redact too. The order is chosen because it cannot be worse and because the
    pattern set is expected to grow: any future pattern anchored on a suffix,
    a length, or a checksum WOULD be defeated by seeing 300 characters instead
    of the text. Do not reorder these two steps to save a slice.

    ``_redact_secrets`` is imported, never modified — it already has three
    other consumers (interactive_login, agent_meta, config_files) and widening
    it for this caller would change their output too.
    """
    from ._meta.secrets import _redact_secrets

    s = text if isinstance(text, str) else str(text)
    if not s:
        return ""
    return _redact_secrets(s)[:PREVIEW_MAX_CHARS]


def _default_root() -> Path:
    """Resolve the per-agent events ring-buffer root.

    Walks the SciTeX local-state cascade — project-scope
    ``<repo>/.scitex/agent-container/runtime/events/`` wins when inside
    a git repo, else falls back to
    ``$SCITEX_DIR/agent-container/runtime/events/`` (default
    ``~/.scitex/...``). See `01_ecosystem_06_local-state-directories.md`
    §4b (regenerable per-host state lives under `runtime/`).
    """
    return _local_state.runtime_path("agent-container", "events")


def _agent_log_path(agent: str, root: Path | None = None) -> Path:
    base = Path(root) if root else _default_root()
    base.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^a-zA-Z0-9_.\-]", "-", agent or "anonymous-agent")
    return base / f"{safe}.jsonl"


def _preview_tool_input(tool_name: str, tool_input: dict | None) -> str:
    """Return a short human-readable preview for the tool input."""
    if not tool_input:
        return ""
    # stx-allow: fallback (reason: unexpected tool_input shape must not crash
    # the hook handler — empty string preview is acceptable)
    try:
        if tool_name == "Bash":
            s = tool_input.get("description") or tool_input.get("command") or ""
        elif tool_name in ("Edit", "Write", "Read"):
            s = tool_input.get("file_path") or ""
        elif tool_name in ("Grep", "Glob"):
            s = tool_input.get("pattern") or ""
        elif tool_name == "Agent":
            s = (
                tool_input.get("description")
                or tool_input.get("prompt", "")[:200]
                or tool_input.get("subagent_type", "")
            )
        elif isinstance(tool_name, str) and tool_name.startswith("mcp__"):
            s = (
                tool_input.get("text")
                or tool_input.get("chat_id")
                or tool_input.get("query")
                or ""
            )
        else:
            s = json.dumps(tool_input)[:PREVIEW_MAX_CHARS]
    except Exception:  # stx-allow: fallback (reason: tool input preview best-effort — malformed payloads must not break hook events)
        s = ""
    if not isinstance(s, str):
        s = str(s)
    return _redacted_preview(s)


def append_event(
    agent: str, kind: str, payload: dict[str, Any], *, root: Path | None = None
) -> None:
    """Append a single hook event. Never raises."""
    try:
        path = _agent_log_path(agent, root)
        record: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "kind": kind,
        }
        tool_name = payload.get("tool_name", "")
        if tool_name:
            record["tool"] = tool_name
            record["input_preview"] = _preview_tool_input(
                tool_name, payload.get("tool_input") or {}
            )
            # For Bash run_in_background=True we want the input intact so the
            # consumer can count background tasks. Cheaper than re-parsing.
            if tool_name == "Bash":
                record["run_in_background"] = bool(
                    (payload.get("tool_input") or {}).get("run_in_background")
                )
            if kind == "posttool":
                resp = payload.get("tool_response") or {}
                if isinstance(resp, dict):
                    content = resp.get("content") or resp.get("output") or ""
                    if isinstance(content, list):
                        content = " ".join(
                            c.get("text", "") for c in content if isinstance(c, dict)
                        )
                    record["result_preview"] = _redacted_preview(content)
        if kind == "prompt":
            prompt = payload.get("prompt") or payload.get("user_prompt") or ""
            record["prompt_preview"] = _redacted_preview(prompt)
        if kind == "stop":
            record["stop_hook_active"] = bool(payload.get("stop_hook_active"))

        line = json.dumps(record, separators=(",", ":")) + "\n"
        while not _append_line(path, line):
            pass
    # stx-allow: fallback (reason: fail-closed event append — hook invocations must never raise)
    except Exception:
        # Fail-closed: never break the agent session.
        pass


def _append_line(path: Path, line: str) -> bool:
    """Append under the lock; False if another writer has replaced the file.

    A writer that waited for the lock may hold the file from before a rotation.
    A line written there would be gone, so the caller opens the file again.
    """
    with open(path, "a", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        if not path.exists() or not os.path.samestat(os.fstat(f.fileno()), path.stat()):
            return False
        f.write(line)
        f.flush()
        _rotate_if_large(path)
    return True


def resolve_agent(flag: str = "") -> str:
    """The agent an event belongs to: flag, environment, name of the folder."""
    if flag:
        return flag
    for key in ("SCITEX_AGENT_CONTAINER_AGENT", "CLAUDE_AGENT_ID"):
        val = os.environ.get(key)
        if val:
            return val
    # stx-allow: fallback (reason: cwd may be inaccessible in sandboxed environments; the event is then stored under this name)
    try:
        return Path.cwd().name or "anonymous-agent"
    except Exception:  # stx-allow: fallback (reason: an event must never stop the tool call it describes)
        return "anonymous-agent"


def ingest_stdin(kind: str, agent: str = "") -> None:
    """Store the hook payload on stdin as one event. Never raises."""
    # stx-allow: fallback (reason: hook handler must never crash the host agent; any error in stdin read, JSON parse, or event append is swallowed so the tool call is not aborted)
    try:
        raw = sys.stdin.read() or "{}"
        # stx-allow: fallback (reason: Claude Code may send malformed JSON in some hook payloads; preserving raw text up to 500 chars is better than dropping the event entirely)
        try:
            payload = json.loads(raw)
        except Exception:  # stx-allow: fallback (reason: an event must never stop the tool call it describes)
            payload = {"raw": raw[:500]}
        append_event(resolve_agent(agent), kind.lower(), payload)
    except Exception:  # stx-allow: fallback (reason: an event must never stop the tool call it describes)
        pass


def _rotate_if_large(path: Path, cap: int = DEFAULT_CAP_LINES) -> None:
    # stx-allow: fallback (reason: rotation is best-effort — disk full or
    # permission error keeps the old file intact without crashing the hook)
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        if len(lines) <= cap:
            return
        keep = lines[-cap:]
        tmp = path.with_suffix(".jsonl.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.writelines(keep)
        os.replace(tmp, path)
    except Exception:  # stx-allow: fallback (reason: log rotation is best-effort — rotation failures must not break event appends)
        pass


def read_recent(
    agent: str,
    limit: int = 50,
    *,
    root: Path | None = None,
) -> list[dict[str, Any]]:
    """Return the last ``limit`` event records (oldest-first)."""
    # stx-allow: fallback (reason: log file may not exist yet for new agents;
    # empty list is the correct initial state)
    try:
        path = _agent_log_path(agent, root)
        if not path.is_file():
            return []
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        out: list[dict[str, Any]] = []
        for ln in lines[-limit:]:
            # stx-allow: fallback (reason: truncated line during concurrent
            # write — skip and continue collecting valid records)
            try:
                out.append(json.loads(ln))
            except Exception:  # stx-allow: fallback (reason: skip corrupt log lines — partial log damage must not block reads)
                continue
        return out
    except Exception:  # stx-allow: fallback (reason: log read failure returns empty list — missing log file is normal on first boot)
        return []


def _compute_open_agent_calls(
    recent_tools: list[dict[str, Any]],
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return Agent pretool events with no matching posttool (LIFO matching).

    Walks ``recent_tools`` in chronological order, maintaining a stack of
    open Agent pretool events. Each Agent posttool pops the most-recent
    unmatched pretool (LIFO — subagents can be nested). Entries still on
    the stack at the end have no posttool in the observed window.

    Each returned record adds ``age_seconds`` (wall-clock seconds since
    ``ts``) so callers can threshold on stuck duration without re-parsing
    ISO timestamps.

    Caveats
    -------
    - The event log is a ring-buffer. A pretool that fired before the
      window started would look "open" even if it already completed.
      Consumers should cross-check ``subagent_count`` from the pane text
      before declaring an open call "stuck".
    - Nested Agent calls are matched LIFO, which is the correct order
      when the outer agent waits for the inner one to complete.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    stack: list[dict[str, Any]] = []
    for ev in recent_tools:
        tool = ev.get("tool", "")
        if tool != "Agent":
            continue
        if ev.get("kind") == "pretool":
            stack.append(ev)
        elif ev.get("kind") == "posttool" and stack:
            stack.pop()

    result: list[dict[str, Any]] = []
    for ev in stack:
        ts_str = ev.get("ts", "")
        age: float | None = None
        try:
            started = datetime.fromisoformat(ts_str)
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            age = (now - started).total_seconds()
        except Exception:
            pass
        result.append(
            {
                "ts": ts_str,
                "input_preview": ev.get("input_preview", ""),
                "age_seconds": age,
            }
        )
    return result


def summarize(
    agent: str,
    limit: int = 50,
    *,
    root: Path | None = None,
) -> dict[str, Any]:
    """Return a pre-aggregated view for the status payload.

    Keys returned::

        {
          "recent_tools":       [{ts, tool, input_preview, ...}, ...] last ``limit``
          "recent_prompts":     [{ts, prompt_preview}, ...]            last 5
          "agent_calls":        [{ts, input_preview}, ...]             last 20 Agent invocations
          "open_agent_calls":   [{ts, input_preview, age_seconds}, ...]
                                  Agent pretool events with no matching posttool in the
                                  observation window. Non-empty = subagent(s) may be stuck.
                                  Cross-check with ``subagent_count`` before alerting.
          "background_tasks":   [{ts, input_preview}, ...]             unresolved Bash run_in_background starts
          "counts":             {tool_name: count_in_window}
          "last_tool_at":       ISO ts of newest tool (pretool kind) — "functional" heartbeat
          "last_tool_name":     tool name for last_tool_at
          "last_mcp_tool_at":   ISO ts of newest mcp__* tool — confirms MCP sidecar route
          "last_mcp_tool_name": tool name for last_mcp_tool_at
        }
    """
    events = read_recent(agent, limit=limit, root=root)
    recent_tools: list[dict[str, Any]] = []
    recent_prompts: list[dict[str, Any]] = []
    agent_calls: list[dict[str, Any]] = []
    background_tasks: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    last_tool_at: str = ""
    last_tool_name: str = ""
    last_mcp_tool_at: str = ""
    last_mcp_tool_name: str = ""
    for ev in events:
        kind = ev.get("kind")
        if kind in ("pretool", "posttool"):
            recent_tools.append(
                {
                    "ts": ev.get("ts", ""),
                    "kind": kind,
                    "tool": ev.get("tool", ""),
                    "input_preview": ev.get("input_preview", ""),
                    "result_preview": ev.get("result_preview", ""),
                    "run_in_background": ev.get("run_in_background"),
                }
            )
            if kind == "pretool":
                t = ev.get("tool", "")
                ts = ev.get("ts", "")
                if t:
                    counts[t] = counts.get(t, 0) + 1
                    # Track newest tool-use timestamp (events are
                    # oldest-first, so plain assignment wins the last).
                    last_tool_at = ts
                    last_tool_name = t
                    if t.startswith("mcp__"):
                        last_mcp_tool_at = ts
                        last_mcp_tool_name = t
                if t == "Agent":
                    agent_calls.append(
                        {
                            "ts": ts,
                            "input_preview": ev.get("input_preview", ""),
                        }
                    )
                if t == "Bash" and ev.get("run_in_background"):
                    background_tasks.append(
                        {
                            "ts": ts,
                            "input_preview": ev.get("input_preview", ""),
                        }
                    )
        elif kind == "prompt":
            recent_prompts.append(
                {
                    "ts": ev.get("ts", ""),
                    "prompt_preview": ev.get("prompt_preview", ""),
                }
            )
    return {
        "recent_tools": recent_tools[-limit:],
        "recent_prompts": recent_prompts[-5:],
        "agent_calls": agent_calls[-20:],
        "open_agent_calls": _compute_open_agent_calls(recent_tools),
        "background_tasks": background_tasks[-20:],
        "counts": counts,
        "last_tool_at": last_tool_at,
        "last_tool_name": last_tool_name,
        "last_mcp_tool_at": last_mcp_tool_at,
        "last_mcp_tool_name": last_mcp_tool_name,
    }
