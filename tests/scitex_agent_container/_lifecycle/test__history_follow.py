"""The conversation follows an agent to its other harness and back.

The converter is a small real program with the call shape of the pinned one. It
writes a valid first record of the target format, so a way back can be tested.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

import pytest

from scitex_agent_container._history import Converted, HistoryError
from scitex_agent_container._lifecycle._history_follow import (
    check_history_can_follow,
    follow_history,
)
from scitex_agent_container._runners._session_state import read_session_id
from scitex_agent_container.config import AgentConfig
from scitex_agent_container.config._types import ClaudeSpec

PINNED = "123e4567-e89b-12d3-a456-426614174000"
OTHER = "abcdef01-2345-6789-abcd-ef0123456789"
CONVERTER = """#!/bin/sh
# continue ID --from X --with Y --out DIR
if [ "$6" = codex ]; then
  mkdir -p "$8/2026"
  printf '{"type":"session_meta","payload":{"id":"%s"}}\\n' "$2" \\
    > "$8/2026/rollout-2026-$2.jsonl"
else
  mkdir -p "$8/p"
  printf '{"type":"user","sessionId":"%s","message":{"role":"user","content":"hi"}}\\n' \\
    "$2" > "$8/p/$2.jsonl"
fi
"""


@dataclass
class Agent:
    """One agent on disk: its state folder and the stores of both harnesses."""

    state: Path
    program: Path
    digest: str

    def config(self, harness: str, session: str = "resume") -> AgentConfig:
        return AgentConfig(
            name="switcher",
            runtime="headless",
            harness=harness,
            workdir="/work/my.repo",
            claude=ClaudeSpec(model="", session=session, resume_id=PINNED),
        )

    def claude_file(self, session_id: str = PINNED) -> Path:
        folder = self.state / "home/.claude/projects/-work-my-repo"
        return folder / f"{session_id}.jsonl"

    def say_in_claude(self, when: int, session_id: str = PINNED) -> Path:
        record = {
            "type": "user",
            "sessionId": session_id,
            "message": {"role": "user", "content": "hi"},
        }
        return self._write(self.claude_file(session_id), record, when)

    def say_in_codex(self, when: int, session_id: str = PINNED) -> Path:
        path = self.state / f"codex-home/sessions/2026/rollout-2026-{session_id}.jsonl"
        record = {"type": "session_meta", "payload": {"id": session_id}}
        return self._write(path, record, when)

    def _write(self, path: Path, record: dict, when: int) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record) + "\n")
        os.utime(path, (when, when))
        return path

    def follow(self, config: AgentConfig) -> Converted | None:
        return follow_history(
            config, self.state, converter=self.program, sha256=self.digest
        )


@pytest.fixture
def agent(tmp_path: Path, env_save_restore) -> Agent:
    env_save_restore.delete("CODEX_HOME")
    env_save_restore.delete("SAC_PROVIDER")
    program = tmp_path / "converter"
    program.write_text(CONVERTER)
    program.chmod(0o755)
    state = tmp_path / "state"
    state.mkdir()
    return Agent(state, program, hashlib.sha256(CONVERTER.encode()).hexdigest())


def test_codex_continues_what_was_said_in_claude(agent: Agent):
    # Arrange
    agent.say_in_claude(100)
    # Act
    done = agent.follow(agent.config("codex"))
    # Assert
    assert done.path.parent.parent == agent.state / "codex-home/sessions"


def test_claude_continues_what_was_said_in_codex(agent: Agent):
    # Arrange
    agent.say_in_codex(100, OTHER)
    # Act
    done = agent.follow(agent.config("anthropic"))
    # Assert
    assert done.path == agent.claude_file(OTHER)


def test_the_start_resumes_the_converted_session(agent: Agent):
    # Arrange
    agent.say_in_codex(100, OTHER)
    config = agent.config("anthropic", session="continue")
    # Act
    agent.follow(config)
    # Assert
    assert (config.claude.session, config.claude.resume_id) == ("resume", OTHER)


def test_the_runner_marker_names_the_converted_session(agent: Agent):
    # Arrange
    agent.say_in_claude(100)
    # Act
    done = agent.follow(agent.config("codex"))
    # Assert
    assert read_session_id(agent.state) == done.session_id


def test_the_way_back_does_not_touch_the_first_session(agent: Agent):
    # Arrange
    first = agent.say_in_claude(100)
    before = first.read_bytes()
    agent.say_in_codex(200)
    # Act
    done = agent.follow(agent.config("anthropic"))
    # Assert
    assert done.path != first and first.read_bytes() == before


def test_the_way_back_gets_a_new_id_inside_the_file(agent: Agent):
    # Arrange
    agent.say_in_claude(100)
    agent.say_in_codex(200)
    # Act
    done = agent.follow(agent.config("anthropic"))
    # Assert
    assert json.loads(done.path.read_text())["sessionId"] == done.session_id


def test_the_next_start_still_finds_the_session_of_the_way_back(agent: Agent):
    # Arrange -- the definition names the first session for ever.
    agent.say_in_claude(100)
    agent.say_in_codex(200)
    back = agent.follow(agent.config("anthropic"))
    config = agent.config("anthropic")
    # Act
    agent.follow(config)
    # Assert
    assert config.claude.resume_id == back.session_id


@pytest.mark.parametrize("pinned", [PINNED, ""])
def test_a_repeated_start_goes_on_with_the_converted_session(agent: Agent, pinned: str):
    # Arrange -- the first start converted, and then failed for another reason.
    agent.say_in_claude(100)
    first, second = agent.config("codex"), agent.config("codex")
    first.claude.resume_id = second.claude.resume_id = pinned
    done = agent.follow(first)
    # Act
    agent.follow(second)
    # Assert
    assert second.claude.resume_id == done.session_id


def test_a_second_change_to_codex_takes_the_newest_claude_session(agent: Agent):
    # Arrange
    agent.say_in_claude(100)
    agent.say_in_codex(200)
    back = agent.follow(agent.config("anthropic"))
    # Act
    again = agent.follow(agent.config("codex"))
    # Assert
    assert again.session_id == back.session_id


def test_a_new_id_in_the_definition_wins_over_the_note(agent: Agent):
    # Arrange
    agent.say_in_claude(100)
    agent.say_in_codex(200)
    agent.follow(agent.config("anthropic"))
    agent.say_in_claude(4_000_000_000, OTHER)
    config = agent.config("anthropic")
    config.claude.resume_id = OTHER
    # Act
    agent.follow(config)
    # Assert
    assert config.claude.resume_id == OTHER


def test_an_agent_that_kept_its_harness_converts_nothing(agent: Agent):
    # Arrange
    agent.say_in_claude(200)
    agent.say_in_codex(100)
    # Act
    done = agent.follow(agent.config("anthropic"))
    # Assert
    assert done is None


def test_a_fresh_start_begins_empty(agent: Agent):
    # Arrange
    agent.say_in_claude(100)
    # Act
    done = agent.follow(agent.config("codex", session="fresh"))
    # Assert
    assert done is None


def test_a_codex_folder_named_by_the_operator_is_left_alone(
    agent: Agent, env_save_restore
):
    # Arrange
    agent.say_in_claude(100)
    env_save_restore.set("CODEX_HOME", str(agent.state / "shared"))
    # Act
    done = agent.follow(agent.config("codex"))
    # Assert
    assert done is None


def test_a_failed_conversion_refuses_the_start(agent: Agent):
    # Arrange
    agent.say_in_claude(100)
    agent.digest = "0" * 64
    # Act
    refusal = pytest.raises(HistoryError, match="engine it had before.*--fresh")
    # Assert
    with refusal:
        agent.follow(agent.config("codex"))


def test_a_missing_converter_is_reported_before_the_stop(agent: Agent):
    # Arrange
    agent.say_in_claude(100)
    # Act
    refusal = pytest.raises(HistoryError, match="no converter")
    # Assert
    with refusal:
        check_history_can_follow(
            agent.config("codex"), agent.state, converter=agent.state / "absent"
        )


def test_no_converter_is_needed_without_a_change(agent: Agent):
    # Arrange
    agent.say_in_claude(100)
    # Act
    checked = check_history_can_follow(
        agent.config("anthropic"), agent.state, converter=agent.state / "absent"
    )
    # Assert
    assert checked is None


def _check(agent: Agent, harness: str = "codex") -> None:
    check_history_can_follow(
        agent.config(harness), agent.state, converter=agent.program, sha256=agent.digest
    )


def test_an_empty_conversation_is_reported_before_the_stop(agent: Agent):
    # Arrange
    agent.say_in_claude(100).write_text("")
    # Act
    refusal = pytest.raises(HistoryError, match="is empty.*--fresh")
    # Assert
    with refusal:
        _check(agent)


def test_a_conversation_the_converter_rejects_is_reported_before_the_stop(
    agent: Agent,
):
    # Arrange
    agent.say_in_claude(100)
    agent.program.write_text("#!/bin/sh\necho unknown record >&2\nexit 3\n")
    agent.digest = hashlib.sha256(agent.program.read_bytes()).hexdigest()
    # Act
    refusal = pytest.raises(HistoryError, match="unknown record")
    # Assert
    with refusal:
        _check(agent)


def test_a_store_that_takes_no_files_is_reported_before_the_stop(agent: Agent):
    # Arrange -- a file where the folder of the sessions has to be.
    agent.say_in_claude(100)
    (agent.state / "codex-home").write_text("")
    # Act
    refusal = pytest.raises(HistoryError, match="cannot be written to")
    # Assert
    with refusal:
        _check(agent)


def test_a_closed_folder_inside_the_claude_store_is_reported_before_the_stop(
    agent: Agent,
):
    # Arrange -- the store takes files, the folder of this conversation does not.
    agent.say_in_codex(100)
    closed = agent.claude_file().parent
    closed.parent.mkdir(parents=True)
    closed.write_text("")
    # Act
    refusal = pytest.raises(HistoryError, match=f"{closed} cannot be written to")
    # Assert
    with refusal:
        _check(agent, "anthropic")


def test_a_closed_folder_inside_the_codex_store_is_reported_before_the_stop(
    agent: Agent,
):
    # Arrange -- the store takes files, the folder of this conversation does not.
    agent.say_in_claude(100)
    closed = agent.state / "codex-home/sessions/2026"
    closed.parent.mkdir(parents=True)
    closed.write_text("")
    # Act
    refusal = pytest.raises(HistoryError, match=f"{closed} cannot be written to")
    # Assert
    with refusal:
        _check(agent, "codex")


def test_the_check_before_the_stop_changes_nothing(agent: Agent):
    # Arrange
    agent.say_in_claude(100)
    before = sorted(agent.state.rglob("*"))
    # Act
    _check(agent)
    # Assert
    assert sorted(agent.state.rglob("*")) == before
