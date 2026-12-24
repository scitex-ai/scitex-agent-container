"""Counting answers: each one once, only new lines, nothing guessed."""

import json

import pytest

from scitex_agent_container._account.usage_page.conversations import count_models
from scitex_agent_container._account.usage_page.files import iso


def _claude(key, when, output, model="claude-a"):
    said = {"id": key, "model": model, "usage": {"output_tokens": output}}
    return {"type": "assistant", "timestamp": iso(when), "message": said}


def _tokens(when, output, total):
    info = {
        "last_token_usage": {"output_tokens": output},
        "total_token_usage": {"output_tokens": total},
    }
    return {
        "type": "event_msg",
        "timestamp": iso(when),
        "payload": {"type": "token_count", "info": info},
    }


def _model(name):
    return {"type": "turn_context", "payload": {"model": name}}


def _append(path, *records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        stream.writelines(json.dumps(record) + "\n" for record in records)


@pytest.fixture
def talk(tmp_path):
    return tmp_path / ".claude" / "projects" / "one" / "talk.jsonl"


@pytest.fixture
def session(tmp_path):
    return tmp_path / ".codex" / "sessions" / "2026" / "03" / "04" / "rollout.jsonl"


@pytest.fixture
def count(tmp_path):
    """Run at the time of the files, so that they count as recent."""

    def run(now):
        return count_models([tmp_path], tmp_path / "answers.json", now)

    return run


@pytest.fixture
def now():
    import time

    return time.time()


def test_an_answer_in_several_lines_counts_once(talk, count, now):
    # Arrange
    _append(talk, _claude("m1", now - 60, 5), _claude("m1", now - 50, 30))
    # Act
    models, _ = count(now)
    # Assert
    assert models == [
        {"model": "claude-a", "output_tokens": 30, "answers": 1, "answers_24h": 1}
    ]


def test_a_copied_conversation_counts_once(talk, count, now):
    # Arrange
    _append(talk, _claude("m1", now - 60, 5))
    _append(talk.with_name("copy.jsonl"), _claude("m1", now - 60, 5))
    # Act
    models, _ = count(now)
    # Assert
    assert models[0]["answers"] == 1


def test_a_second_run_adds_only_new_lines(talk, count, now):
    # Arrange
    _append(talk, _claude("m1", now - 60, 5))
    count(now)
    _append(talk, _claude("m2", now - 30, 7))
    # Act
    models, _ = count(now)
    # Assert
    assert (models[0]["answers"], models[0]["output_tokens"]) == (2, 12)


def test_a_half_written_line_waits_for_the_next_run(talk, count, now):
    # Arrange
    line = json.dumps(_claude("m1", now - 60, 5))
    _append(talk)
    talk.write_text(line[:40])
    count(now)
    talk.write_text(line + "\n")
    # Act
    models, _ = count(now)
    # Assert
    assert models[0]["answers"] == 1


def test_a_replaced_shorter_file_is_read_again(talk, count, now):
    # Arrange
    _append(talk, _claude("m1", now - 60, 5), _claude("m2", now - 60, 5))
    count(now)
    talk.unlink()
    _append(talk, _claude("m3", now - 60, 5))
    # Act
    models, _ = count(now)
    # Assert
    assert models[0]["answers"] == 3


def test_a_broken_cache_is_built_again(talk, count, now, tmp_path):
    # Arrange
    _append(talk, _claude("m1", now - 60, 5))
    (tmp_path / "answers.json").write_text("{broken")
    # Act
    models, _ = count(now)
    # Assert
    assert models[0]["answers"] == 1


def test_an_answer_older_than_a_week_is_left_out(talk, count, now):
    # Arrange
    _append(talk, _claude("m1", now - 7.5 * 86400, 5), _claude("m2", now - 2 * 86400, 5))
    # Act
    models, _ = count(now)
    # Assert
    assert (models[0]["answers"], models[0]["answers_24h"]) == (1, 0)


def test_messages_of_the_program_are_not_answers(talk, count, now):
    # Arrange
    _append(talk, _claude("m1", now - 60, 0, model="<synthetic>"))
    # Act
    models, _ = count(now)
    # Assert
    assert models == []


def test_subagents_count_too(talk, count, now):
    # Arrange
    _append(talk.parent / "talk" / "subagents" / "agent-1.jsonl", _claude("m1", now - 60, 5))
    # Act
    models, _ = count(now)
    # Assert
    assert models[0]["answers"] == 1


def test_codex_answers_belong_to_the_model_of_their_turn(session, count, now):
    # Arrange
    _append(
        session,
        _model("gpt-a"),
        _tokens(now - 60, 4, 4),
        _model("gpt-b"),
        _tokens(now - 50, 6, 10),
    )
    # Act
    models, _ = count(now)
    # Assert
    assert {m["model"]: m["output_tokens"] for m in models} == {"gpt-a": 4, "gpt-b": 6}


def test_a_repeated_codex_count_is_one_answer(session, count, now):
    # Arrange
    _append(session, _model("gpt-a"), _tokens(now - 60, 4, 4), _tokens(now - 50, 4, 4))
    # Act
    models, _ = count(now)
    # Assert
    assert models[0]["answers"] == 1


def test_the_codex_model_is_kept_between_runs(session, count, now):
    # Arrange
    _append(session, _model("gpt-a"))
    count(now)
    _append(session, _tokens(now - 60, 4, 4))
    # Act
    models, _ = count(now)
    # Assert
    assert models[0]["model"] == "gpt-a"


def test_a_file_that_cannot_be_read_is_reported(talk, count, now):
    # Arrange
    talk.mkdir(parents=True)
    # Act
    _, files = count(now)
    # Assert
    assert files == {"read": 0, "unread": 1}
