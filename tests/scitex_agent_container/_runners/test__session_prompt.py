"""The reply to a message is the result that names it, not the first result.

Regression, 2026-12-22: a session moved while a background command ran was
resumed. Claude first closed a turn about the lost command, and the sender got
that turn's empty text as the answer.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from scitex_agent_container._runners._session_prompt import answers
from scitex_agent_container._runners._session_turn import _drive_turn

_TASK = {"kind": "task-notification"}


class _Text:
    def __init__(self, text: str) -> None:
        self.text = text


class _Assistant:
    def __init__(self, text: str) -> None:
        self.content = [_Text(text)]


class _Result:
    def __init__(self, origin=None, uuids=None) -> None:
        self.session_id = "s1"
        self.usage = {}
        self.origin = origin
        self.user_message_uuids = uuids
        self.user_message_uuid = uuids[-1] if uuids else None


class _Client:
    """Like the SDK: each ``receive_response`` ends at the next result."""

    def __init__(self, script) -> None:
        self._script = script
        self._stream = None

    async def query(self, prompt) -> None:
        async for message in prompt:
            self._stream = iter(self._script(message["uuid"]))

    async def receive_response(self):
        for msg in self._stream:
            yield msg
            if isinstance(msg, _Result):
                return


def _reply(state_dir: Path, script) -> str:
    async def go() -> str:
        env = SimpleNamespace(
            text="hi", response=asyncio.get_running_loop().create_future()
        )
        await _drive_turn(
            _Client(script),
            env,
            state_dir=state_dir,
            pid=1,
            stop=asyncio.Event(),
            print_stream=False,
            sdk_types={
                "AssistantMessage": _Assistant,
                "TextBlock": _Text,
                "UserMessage": type("_User", (), {}),
                "ResultMessage": _Result,
            },
        )
        return env.response.result()

    return asyncio.run(asyncio.wait_for(go(), 10))


def test_the_result_of_an_injected_turn_is_not_the_reply(tmp_path: Path) -> None:
    # Arrange
    def script(prompt_id: str) -> list:
        return [
            _Assistant("about the lost command"),
            _Result(origin=_TASK),
            _Assistant("the answer"),
            _Result(uuids=[prompt_id]),
        ]

    # Act
    reply = _reply(tmp_path, script)
    # Assert
    assert reply == "the answer"


def test_a_prompt_answered_inside_an_injected_turn_is_the_reply(
    tmp_path: Path,
) -> None:
    # Arrange
    def script(prompt_id: str) -> list:
        return [_Assistant("both"), _Result(origin=_TASK, uuids=[prompt_id])]

    # Act
    reply = _reply(tmp_path, script)
    # Assert
    assert reply == "both"


def test_a_stream_that_ends_after_an_injected_turn_does_not_hang(
    tmp_path: Path,
) -> None:
    # Arrange
    def script(prompt_id: str) -> list:
        return [_Assistant("about the lost command"), _Result(origin=_TASK)]

    # Act
    reply = _reply(tmp_path, script)
    # Assert
    assert reply == ""


@pytest.mark.parametrize("origin", [None, {"kind": "human"}])
def test_a_result_without_uuids_from_an_older_cli_is_accepted(origin) -> None:
    # Arrange
    result = _Result(origin=origin)
    # Act
    accepted = answers(result, "ours")
    # Assert
    assert accepted is True
