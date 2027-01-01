"""Keep only what the new harness can send to its own service again.

Codex sends the items of a resumed session as they are, ``reasoning`` included.
The service keeps hidden reasoning as ``encrypted_content``, which only it can
write. The converter writes the thinking of Claude Code as ``reasoning`` with an
empty one. Such an item can pass in the first request, which carries the whole
conversation, and is the likely reason why the service then refused every request
that built on it (2 Jan 2027).

So a thought goes on as ordinary text of the agent, marked as a thought: it often
holds the plan and the reasons, which stand nowhere else. An empty one is left
out. Any kind not named here is refused, before the agent is changed over.
"""

from __future__ import annotations

import json

THOUGHT_MARK = "[Thought from before the change of engine, not said to anyone]"

_CODEX_RECORDS = {"session_meta", "turn_context"}
_CODEX_EVENTS = {"user_message", "agent_message", "token_count", "task_complete"}
_CODEX_ITEMS = {"message", "function_call", "function_call_output"}
#: ``thinking`` is not among them: Anthropic's signature would be missing.
_CLAUDE_BLOCKS = {"text", "tool_use", "tool_result", "image", "document"}


def _refuse(kind: str) -> ValueError:
    return ValueError(f"the converter wrote {kind}, which cannot be sent again")


def _thought_as_text(record: dict) -> list[dict]:
    """The message for the model, and the event that shows it on the screen."""
    summary = record["payload"].get("summary") or []
    thought = "\n".join(str(part.get("text", "")) for part in summary).strip()
    if not thought:
        return []
    text = f"{THOUGHT_MARK}\n{thought}"
    content = [{"type": "output_text", "text": text}]
    message = {"type": "message", "role": "assistant", "content": content}
    shown = {"type": "agent_message", "message": text}
    return [
        {**record, "payload": message},
        {**record, "type": "event_msg", "payload": shown},
    ]


def _codex_line(line: str) -> list[str]:
    record = json.loads(line)
    envelope = record.get("type")
    kind = (record.get("payload") or {}).get("type")
    if (envelope, kind) == ("response_item", "reasoning"):
        return [json.dumps(r, ensure_ascii=False) for r in _thought_as_text(record)]
    if (envelope, kind) == ("event_msg", "agent_reasoning"):
        return []  # The screen copy of the thought above.
    if (
        envelope in _CODEX_RECORDS
        or (envelope == "event_msg" and kind in _CODEX_EVENTS)
        or (envelope == "response_item" and kind in _CODEX_ITEMS)
    ):
        return [line]
    raise _refuse(f"{envelope}/{kind}")


def _claude_line(line: str) -> list[str]:
    content = (json.loads(line).get("message") or {}).get("content")
    for block in content if isinstance(content, list) else []:
        if block.get("type") not in _CLAUDE_BLOCKS:
            raise _refuse(f"a block {block.get('type')}")
    return [line]


def keep_replayable(content: bytes, target: str) -> bytes:
    """Return the converted session with only kinds that ``target`` can replay.

    Raises ``ValueError`` for a kind that is not known to be safe.
    """
    translate = _codex_line if target == "codex" else _claude_line
    lines = [line for line in content.decode("utf-8").split("\n") if line.strip()]
    kept = [new for line in lines for new in translate(line)]
    return "".join(f"{line}\n" for line in kept).encode("utf-8")


__all__ = ["THOUGHT_MARK", "keep_replayable"]
