"""Tests for shortening a session before it moves to another harness."""

from __future__ import annotations

import json

import pytest

from scitex_agent_container._history import cut_claude, cut_codex

META = {"type": "session_meta", "payload": {"id": "s-1", "cwd": "/w"}}


def _message(role: str, text: str) -> dict:
    return {
        "timestamp": "2026-12-18T00:00:00Z",
        "type": "response_item",
        "payload": {
            "type": "message",
            "role": role,
            "content": [{"type": "input_text", "text": text}],
        },
    }


def _call(call_id: str, output: str = "out") -> list[dict]:
    return [
        {
            "type": "response_item",
            "payload": {
                "type": "custom_tool_call",
                "call_id": call_id,
                "name": "exec",
                "input": "ls",
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "custom_tool_call_output",
                "call_id": call_id,
                "output": output,
            },
        },
    ]


def _lines(*records: dict) -> list[str]:
    return [json.dumps(record) for record in (META, *records)]


def _texts(lines: list[str]) -> list[str]:
    """Message texts after the session record and the note."""
    payloads = [json.loads(line)["payload"] for line in lines[2:]]
    return [p["content"][0]["text"] for p in payloads if p["type"] == "message"]


def test_codex_messages_from_before_a_compaction_are_kept():
    # Arrange
    compacted = {"type": "compacted", "payload": {"replacement_history": []}}
    lines = _lines(_message("user", "old"), compacted, _message("assistant", "new"))
    # Act
    kept, _ = cut_codex(lines)
    # Assert
    assert _texts(kept) == ["old", "new"]


def test_codex_session_record_stays_first():
    # Arrange
    lines = _lines(_message("user", "hello"))
    # Act
    kept, _ = cut_codex(lines)
    # Assert
    assert json.loads(kept[0]) == META


def test_codex_note_names_what_is_missing():
    # Arrange
    lines = _lines(_message("user", "nudge"), _message("user", "nudge"))
    # Act
    kept, _ = cut_codex(lines)
    # Assert
    assert "1 repeats of the same user message" in kept[1]


def test_codex_repeated_user_message_is_kept_once():
    # Arrange
    lines = _lines(*[_message("user", "nudge")] * 3)
    # Act
    kept, _ = cut_codex(lines)
    # Assert
    assert _texts(kept) == ["nudge"]


def test_codex_repeated_answer_is_not_a_repeat():
    # Arrange
    lines = _lines(*[_message("assistant", "done")] * 2)
    # Act
    kept, _ = cut_codex(lines)
    # Assert
    assert _texts(kept) == ["done", "done"]


@pytest.mark.parametrize(
    "record",
    [
        _message("developer", "You are Codex"),
        _message("user", "# AGENTS.md instructions for /w\n..."),
        _message("user", "<environment_context>...</environment_context>"),
    ],
)
def test_codex_injected_text_is_left_out(record: dict):
    # Arrange
    lines = _lines(record, _message("user", "hello"))
    # Act
    kept, _ = cut_codex(lines)
    # Assert
    assert _texts(kept) == ["hello"]


def test_codex_keeps_the_newest_tool_calls():
    # Arrange
    lines = _lines(*_call("a"), *_call("b"))
    # Act
    kept, _ = cut_codex(lines, tool_calls=1)
    # Assert
    assert [json.loads(k)["payload"]["call_id"] for k in kept[2:]] == ["b", "b"]


def test_codex_call_without_output_is_left_out():
    # Arrange
    lines = _lines(_message("user", "hello"), _call("a")[0])
    # Act
    kept, _ = cut_codex(lines)
    # Assert
    assert len(kept) == 3


def test_codex_long_output_is_shortened():
    # Arrange
    lines = _lines(*_call("a", "x" * 50))
    # Act
    kept, _ = cut_codex(lines, output_chars=10)
    # Assert
    assert json.loads(kept[-1])["payload"]["output"] == (
        "x" * 10 + "\n[40 more characters left out]"
    )


def test_codex_size_limit_drops_the_oldest_messages():
    # Arrange
    lines = _lines(_message("user", "a" * 9), _message("user", "b" * 9))
    # Act
    kept, _ = cut_codex(lines, message_chars=10)
    # Assert
    assert _texts(kept) == ["b" * 9]


def test_codex_refuses_another_file():
    # Arrange
    lines = [json.dumps(_message("user", "hello"))]
    # Act
    refusal = pytest.raises(ValueError, match="session_meta")
    # Assert
    with refusal:
        cut_codex(lines)


def test_claude_starts_at_the_last_compaction():
    # Arrange
    boundary = {"type": "system", "subtype": "compact_boundary"}
    records = [{"n": 1}, boundary, {"n": 2}, boundary, {"n": 3}]
    # Act
    kept = cut_claude([json.dumps(record) for record in records])
    # Assert
    assert [json.loads(line) for line in kept] == [boundary, {"n": 3}]


def test_claude_talk_about_compaction_is_not_a_boundary():
    # Arrange
    talk = {"type": "user", "text": 'see "compact_boundary" here'}
    lines = [json.dumps({"n": 1}), json.dumps(talk)]
    # Act
    kept = cut_claude(lines)
    # Assert
    assert kept == lines
