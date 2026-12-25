"""Model, effort and last activity of real processes."""

from __future__ import annotations

from scitex_agent_container._activity._conversation import read_facts
from scitex_agent_container._activity._processes import CLAUDE, CODEX, Process

from .._helpers.agent_session import MODEL, T0, answer, rollout
from .._helpers.drawn_sessions import IDLE


def test_model_and_effort_are_those_of_the_last_answer(sessions):
    # Arrange
    pid = sessions.start("a", IDLE)
    old = answer(T0, "claude-older-4", effort="low")
    error = answer(T0 + 60, "<synthetic>")
    sessions.converse("a", pid, old, answer(T0 + 30, effort="high"), error)
    # Act
    facts = read_facts(Process(pid, CLAUDE), [])
    # Assert
    assert (facts.model, facts.effort, facts.last) == (MODEL, "high", T0 + 60)


def test_an_answer_without_an_effort_leaves_it_unknown(sessions):
    # Arrange
    pid = sessions.start("a", IDLE)
    sessions.converse("a", pid, answer(T0))
    # Act
    facts = read_facts(Process(pid, CLAUDE), [])
    # Assert
    assert (facts.model, facts.effort) == (MODEL, None)


def test_without_a_note_of_claude_code_nothing_is_guessed(sessions):
    # Arrange
    pid = sessions.start("a", IDLE)
    # Act
    facts = read_facts(Process(pid, CLAUDE), [])
    # Assert
    assert (facts.model, facts.effort, facts.last) == (None, None, None)


def test_codex_is_read_from_the_conversation_it_holds_open(sessions, tmp_path):
    # Arrange
    file = tmp_path / "rollout-example.jsonl"
    file.write_text(rollout(T0))
    pid = sessions.start("a", "ready\n", program="codex", opened=(file,))
    # Act
    facts = read_facts(Process(pid, CODEX), [])
    # Assert
    assert (facts.model, facts.effort, facts.last) == ("gpt-example", "high", T0)


def test_two_open_conversations_of_codex_are_not_guessed_between(sessions, tmp_path):
    # Arrange
    files = tuple(tmp_path / f"rollout-{n}.jsonl" for n in (1, 2))
    for file in files:
        file.write_text(rollout(T0))
    pid = sessions.start("a", "ready\n", program="codex", opened=files)
    # Act
    facts = read_facts(Process(pid, CODEX), [])
    # Assert
    assert facts.model is None
