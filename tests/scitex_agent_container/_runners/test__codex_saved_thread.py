"""A Codex agent continues its conversation after a restart.

Regression, 2026-12-22: a restarted agent opened a new conversation and no
longer knew what it had been told, although Codex still had the old one.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from scitex_agent_container._runners._codex_saved_thread import thread_to_resume
from scitex_agent_container._runners._codex_turn_driver import run_codex_conversation
from scitex_agent_container._runners._harness_session import (
    NormalizedEvent,
    RunResult,
)
from scitex_agent_container._runners._session_inbox import TurnEnvelope, make_inbox
from scitex_agent_container._runners._session_state import (
    read_session_id,
    write_session_id,
)

_THREAD = "01a29d05-6fc1-79d0-8f63-4ac8a4fcb40c"


@pytest.fixture
def codex_home(tmp_path: Path, env_save_restore) -> Path:
    home = tmp_path / "codex-home"
    env_save_restore.set("CODEX_HOME", str(home))
    return home


def _save_conversation(home: Path) -> None:
    folder = home / "sessions/2026/12/22"
    folder.mkdir(parents=True)
    (folder / f"rollout-2026-12-22T09-11-49-{_THREAD}.jsonl").write_text("{}\n")


class _Session:
    """Answers one turn, in the given conversation or in a new one."""

    opened: list[str | None] = []

    def __init__(self, agent_name: str, thread_id: str | None = None) -> None:
        self.opened.append(thread_id)
        self.thread_id = thread_id or _THREAD

    async def start(self) -> None:
        return None

    async def send(self, message: Any):
        yield NormalizedEvent(
            kind="result",
            result=RunResult(text="ok", session_id=self.thread_id, usage={}),
        )

    async def close(self) -> None:
        return None


def _one_turn(state_dir: Path) -> str | None:
    """Run the driver for one turn; return the conversation it opened."""

    async def run() -> None:
        inbox = make_inbox()
        turn = TurnEnvelope(
            text="hi", response=asyncio.get_running_loop().create_future()
        )
        turn.exit_after = True
        await inbox.put(turn)
        await run_codex_conversation(
            "demo",
            state_dir,
            pid=1,
            inbox=inbox,
            resume_session_id=None,
            stop=asyncio.Event(),
            session_factory=_Session,
        )

    asyncio.run(asyncio.wait_for(run(), 10))
    return _Session.opened[-1]


def test_a_finished_turn_is_remembered(tmp_path: Path, codex_home: Path) -> None:
    # Arrange
    state = tmp_path / "state"
    # Act
    _one_turn(state)
    # Assert
    assert read_session_id(state) == _THREAD


def test_a_restarted_agent_continues_its_conversation(
    tmp_path: Path, codex_home: Path
) -> None:
    # Arrange
    state = tmp_path / "state"
    _one_turn(state)
    _save_conversation(codex_home)
    # Act
    opened = _one_turn(state)
    # Assert
    assert opened == _THREAD


def test_an_agent_without_a_marker_starts_a_conversation(
    tmp_path: Path, codex_home: Path
) -> None:
    # Arrange
    _save_conversation(codex_home)
    # Act
    thread_id = thread_to_resume(tmp_path / "state")
    # Assert
    assert thread_id is None


def test_an_id_that_codex_does_not_know_is_not_resumed(
    tmp_path: Path, codex_home: Path
) -> None:
    # Arrange -- the marker a Claude session left behind.
    _save_conversation(codex_home)
    write_session_id(tmp_path, "541917ed-e355-48e3-9a26-dfed6231e971")
    # Act
    thread_id = thread_to_resume(tmp_path)
    # Assert
    assert thread_id is None
