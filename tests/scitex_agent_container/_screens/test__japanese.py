"""Every line of the alarm has Japanese words."""

from __future__ import annotations

import re

import pytest

from scitex_agent_container._account.claude_tokens import TokenState, describe
from scitex_agent_container._screens._check import _STANDS, SILENT
from scitex_agent_container._screens._japanese import in_japanese

_NAMES = re.compile(r"Claude Code|sac|Esc|main")
_LINES = [
    # The line about silence always names the minutes, see below.
    *(text for kind, text in _STANDS.items() if kind != SILENT),
    "no sign of life for 95 min, transcript 95 min ago, status file 99 min ago",
    "shows signs of life again; works again",
    "the question is gone, it is not busy now",
    "its session is gone",
    "asked for a permission 3 times within an hour, nothing was granted",
    "sac closed the usage-limit menu, but it does not work yet",
    "asks for a permission, nothing was granted (3 min), no key was sent, "
    "somebody scrolls there; the key that sac sent did not help",
    "idle again after 3 messages, it needs new work",
    "idle for 12 min, the message to go on was not taken",
    "idle for 12 min, sac told it to go on",
    "idle for 12 min, it needs new work",
    "idle for 12 min, nothing could be typed now",
    "could not be told to go on: ",
    "Claude Code is not the running program there, nothing was typed",
    "shows the same pane as another session",
    "at its prompt, how long is not known, transcript unknown",
    "its account is not known",
    "account main: its quota is not known, no stored login",
    f"account main: {describe(TokenState(True, used_7d=0.36))}",
]


@pytest.mark.parametrize("line", _LINES)
def test_no_english_is_left(line):
    # Arrange
    alarm = f"works again: {line}"
    # Act
    japanese = in_japanese(alarm).removeprefix("works again: ")
    # Assert
    assert re.findall("[A-Za-z]+", _NAMES.sub("", japanese)) == []


def test_the_name_of_the_session_stays():
    # Arrange
    line = "works again: works again"
    # Act
    japanese = in_japanese(line)
    # Assert
    assert japanese == "works again: 作業を再開しました"
