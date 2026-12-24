"""Claude Code and Codex on one task: how they start and what they report."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scitex_agent_container._sandbox._one_task import (
    ONE_TASK_ATTR,
    closing_record,
    conversation_dir,
    set_one_task,
)
from scitex_agent_container.config._claude_spec import ClaudeSpec

SAID = {"type": "item.completed", "item": {"type": "agent_message", "text": "Done."}}
USED = {"type": "turn.completed", "usage": {"input_tokens": 70, "output_tokens": 5}}
FAILED = {"type": "turn.failed", "error": {"message": "limit reached"}}


def _config(harness: str):
    claude = ClaudeSpec(flags=["--effort", "low"], session="continue", model="m-1")
    return SimpleNamespace(harness=harness, claude=claude, startup_commands=[])


def _log(*events: dict) -> str:
    return "a startup line\n" + "".join(json.dumps(e) + "\n" for e in events)


@pytest.mark.parametrize("harness", ["anthropic", "codex"])
def test_a_task_never_continues_an_older_conversation(harness):
    # Arrange
    config = _config(harness)
    # Act
    set_one_task(config, "/task/task.md")
    # Assert
    assert config.claude.session == "fresh"


def test_codex_gets_the_task_file_and_no_claude_options():
    # Arrange
    config = _config("codex")
    # Act
    set_one_task(config, "/task/task.md")
    # Assert
    assert (config.claude.flags, getattr(config, ONE_TASK_ATTR)) == (
        ["--effort", "low"],
        "/task/task.md",
    )


def test_a_finished_codex_turn_reports_its_last_words_and_tokens():
    # Arrange
    text = _log({"type": "thread.started"}, SAID, USED)
    # Act
    record = closing_record(_config("codex"), text)
    # Assert
    assert (record["is_error"], record["result"], record["modelUsage"]) == (
        False,
        "Done.",
        {"m-1": {"input_tokens": 70, "output_tokens": 5}},
    )


def test_a_failed_codex_turn_is_an_error_with_its_message():
    # Arrange
    text = _log(SAID, FAILED)
    # Act
    record = closing_record(_config("codex"), text)
    # Assert
    assert (record["is_error"], record["result"]) == (True, "limit reached")


def test_a_codex_turn_that_never_ended_has_no_record():
    # Arrange
    text = _log({"type": "thread.started"}, {"type": "turn.started"}, SAID)
    # Act
    record = closing_record(_config("codex"), text)
    # Assert
    assert record == {}


def test_the_codex_login_is_outside_the_conversation_folder():
    # Arrange
    state = Path("/state/reader")
    # Act
    folder = conversation_dir(_config("codex"), Path("/run/home"), state)
    # Assert
    assert folder == state / "codex-home/sessions"
