"""A converted conversation holds only what the new harness can send again.

On 2 Jan 2027 the service refused to continue a conversation taken over from
Claude Code: Claude's thinking had become Codex ``reasoning`` items without
``encrypted_content``. The lines below have the shape txcript 0.14.4 writes, one
of each kind that is in its source. All words in them are invented. The
last tests put an invented conversation through the real program, where it is named.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from scitex_agent_container._history import convert_history

SESSION = "01a28732-0f9d-7bf1-9f5c-c203724e4732"
THOUGHT = "Perhaps the invented lamp is unplugged."

#: Every kind a converted Codex session may hold.
CODEX_ALLOWED = {
    ("session_meta", None),
    ("turn_context", None),
    ("event_msg", "user_message"),
    ("event_msg", "agent_message"),
    ("event_msg", "token_count"),
    ("event_msg", "task_complete"),
    ("response_item", "message"),
    ("response_item", "function_call"),
    ("response_item", "function_call_output"),
}
#: Every kind of block a converted Claude Code session may hold.
CLAUDE_ALLOWED = {"text", "tool_use", "tool_result", "image", "document"}


def _item(kind: str, /, **payload: object) -> dict:
    return {"type": "response_item", "payload": {"type": kind, **payload}}


def _event(kind: str, /, **payload: object) -> dict:
    return {"type": "event_msg", "payload": {"type": kind, **payload}}


def _said(role: str, kind: str, text: str) -> dict:
    return _item("message", role=role, content=[{"type": kind, "text": text}])


def _thought(text: str) -> list[dict]:
    summary = [{"type": "summary_text", "text": text}]
    return [
        _item("reasoning", summary=summary, encrypted_content=None),
        _event("agent_reasoning", text=text),
    ]


WRITTEN_FOR_CODEX = [
    {"type": "session_meta", "payload": {"id": SESSION}},
    _said("user", "input_text", "Why is the lamp dark?"),
    _event("user_message", message="Why is the lamp dark?", kind="plain"),
    {"type": "turn_context", "payload": {"turn_id": "turn-1"}},
    *_thought(THOUGHT),
    *_thought(""),
    _item("function_call", name="Bash", arguments="{}", call_id="toolu_1"),
    _event("token_count", info={}),
    _event("task_complete", turn_id="turn-1"),
    _item("function_call_output", call_id="toolu_1", output="unplugged"),
    _said("assistant", "output_text", "It is unplugged."),
    _event("agent_message", message="It is unplugged."),
]


def _claude(role: str, *blocks: dict) -> dict:
    return {
        "type": role,
        "uuid": f"u-{role}-{len(str(blocks))}",
        "parentUuid": None,
        "isSidechain": False,
        "cwd": "/work/lamp",
        "version": "2.1.0",
        "sessionId": SESSION,
        "timestamp": "2027-01-01T00:00:00.000Z",
        "message": {"role": role, "content": list(blocks)},
    }


INVENTED_CLAUDE = [
    _claude("user", {"type": "text", "text": "Why is the lamp dark?"}),
    _claude("assistant", {"type": "thinking", "thinking": THOUGHT, "signature": "s"}),
    _claude("assistant", {"type": "thinking", "thinking": "", "signature": "s"}),
    _claude("assistant", {"type": "redacted_thinking", "data": "hidden"}),
    _claude(
        "assistant",
        {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"a": "x"}},
    ),
    _claude(
        "user",
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": "unplugged"},
    ),
    _claude(
        "assistant",
        {"type": "server_tool_use", "id": "srv", "name": "web_search", "input": {}},
    ),
    _claude(
        "user",
        {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw0K"},
        },
    ),
    _claude("assistant", {"type": "text", "text": "It is unplugged."}),
]
INVENTED_CODEX = [
    {
        "timestamp": "2027-01-01T00:00:00.000Z",
        "type": "session_meta",
        "payload": {"id": SESSION, "cwd": "/work/lamp"},
    },
    *(
        {"timestamp": "2027-01-01T00:00:01.000Z", **record}
        for record in [
            _said("user", "input_text", "Why is the lamp dark?"),
            _item(
                "reasoning",
                summary=[{"type": "summary_text", "text": THOUGHT}],
                encrypted_content="sealed",
            ),
            _item("function_call", name="shell", arguments="{}", call_id="call_1"),
            _item("function_call_output", call_id="call_1", output="unplugged"),
            _item("web_search_call", status="completed", action={"type": "search"}),
            _item("compaction", encrypted_content="sealed"),
            _said("assistant", "output_text", "It is unplugged."),
        ]
    ),
]


def _write(path: Path, records: list[dict]) -> Path:
    path.write_text("".join(json.dumps(record) + "\n" for record in records))
    return path


def _convert(tmp_path: Path, written: list[dict], source: list[dict], target: str):
    """Convert with a real small program that writes ``written``."""
    answer = _write(tmp_path / "answer", written)
    body = f'#!/bin/sh\nmkdir -p "$8/p"\ncat {answer} > "$8/p/rollout-$2.jsonl"\n'
    program = tmp_path / "converter"
    program.write_text(body)
    program.chmod(0o755)
    done = convert_history(
        _write(tmp_path / f"{SESSION}.jsonl", source),
        target,
        tmp_path / "out",
        converter=program,
        sha256=hashlib.sha256(body.encode()).hexdigest(),
    )
    return [json.loads(line) for line in done.path.read_text().split("\n") if line]


def _codex_kinds(records: list[dict]) -> set[tuple[str, str | None]]:
    return {(record["type"], record["payload"].get("type")) for record in records}


def _texts(records: list[dict]) -> list[str]:
    return [
        part["text"]
        for record in records
        if record["payload"].get("type") == "message"
        for part in record["payload"]["content"]
    ]


@pytest.fixture
def for_codex(tmp_path: Path) -> list[dict]:
    return _convert(tmp_path, WRITTEN_FOR_CODEX, INVENTED_CLAUDE, "codex")


def test_codex_gets_only_kinds_that_can_be_sent_again(for_codex: list[dict]):
    # Arrange
    allowed = CODEX_ALLOWED
    # Act
    kinds = _codex_kinds(for_codex)
    # Assert
    assert kinds == allowed


def test_a_thought_goes_on_as_marked_text_in_its_place(for_codex: list[dict]):
    # Arrange
    mark = "[Thought from before the change of engine, not said to anyone]"
    marked = f"{mark}\n{THOUGHT}"
    # Act
    texts = _texts(for_codex)
    # Assert
    assert texts == ["Why is the lamp dark?", marked, "It is unplugged."]


def test_a_thought_keeps_the_role_of_the_agent(for_codex: list[dict]):
    # Arrange
    said = [r["payload"] for r in for_codex if THOUGHT in json.dumps(r)]
    # Act
    roles = [payload.get("role") for payload in said if payload["type"] == "message"]
    # Assert
    assert roles == ["assistant"]


def test_everything_else_stays_as_it_was(for_codex: list[dict]):
    # Arrange
    untouched = WRITTEN_FOR_CODEX[:4] + WRITTEN_FOR_CODEX[8:]
    # Act
    kept = [record for record in for_codex if THOUGHT not in json.dumps(record)]
    # Assert
    assert kept == untouched


@pytest.mark.parametrize(
    "record",
    [
        _item("compaction", encrypted_content="sealed"),
        _item("web_search_call", status="completed"),
        _event("context_compacted"),
        {"type": "compacted", "payload": {"message": "m"}},
    ],
)
def test_an_unknown_kind_for_codex_is_refused(tmp_path: Path, record: dict):
    # Arrange
    written = [*WRITTEN_FOR_CODEX, record]
    # Act
    refusal = pytest.raises(ValueError, match="cannot be sent again")
    # Assert
    with refusal:
        _convert(tmp_path, written, INVENTED_CLAUDE, "codex")


@pytest.mark.parametrize("kind", ["thinking", "redacted_thinking", "server_tool_use"])
def test_a_sealed_block_for_claude_is_refused(tmp_path: Path, kind: str):
    # Arrange
    written = [_claude("assistant", {"type": kind, "thinking": THOUGHT})]
    # Act
    refusal = pytest.raises(ValueError, match=f"{kind}.*cannot be sent again")
    # Assert
    with refusal:
        _convert(tmp_path, written, INVENTED_CODEX, "claude")


# The suite has an empty HOME, so the program is named: TXCRIPT_FOR_TESTS=/path.
TXCRIPT = Path(os.environ.get("TXCRIPT_FOR_TESTS", "/nonexistent/txcript"))
needs_txcript = pytest.mark.skipif(
    not TXCRIPT.is_file(), reason="TXCRIPT_FOR_TESTS names no txcript"
)


@needs_txcript
def test_the_pinned_converter_gives_codex_only_allowed_kinds(tmp_path: Path):
    # Arrange
    source = _write(tmp_path / f"{SESSION}.jsonl", INVENTED_CLAUDE)
    # Act
    done = convert_history(
        source, "codex", tmp_path / "out", converter=TXCRIPT
    )
    kinds = _codex_kinds([json.loads(line) for line in done.path.open()])
    # Assert
    assert kinds <= CODEX_ALLOWED


@needs_txcript
def test_the_pinned_converter_gives_claude_only_allowed_blocks(tmp_path: Path):
    # Arrange
    source = _write(tmp_path / f"rollout-{SESSION}.jsonl", INVENTED_CODEX)
    # Act
    done = convert_history(
        source, "claude", tmp_path / "out", converter=TXCRIPT
    )
    records = [json.loads(line) for line in done.path.open()]
    blocks = [b for r in records for b in r.get("message", {}).get("content", [])]
    # Assert
    assert {block["type"] for block in blocks} <= CLAUDE_ALLOWED
