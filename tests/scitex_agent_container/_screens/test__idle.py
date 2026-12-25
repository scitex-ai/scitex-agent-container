"""Agents that finished get told to go on; nobody else gets a key."""

from __future__ import annotations

import time
from dataclasses import dataclass

import pytest

from scitex_agent_container._screens import Idle
from scitex_agent_container._screens._idle import without_grey
from scitex_agent_container._screens._life import Signs

from .._helpers.box_session import GREY, add_box, sent
from .._helpers.screen_watch import MINUTE, T0

WORDS = "Go on with the next item."


@dataclass
class KnownLife:
    """Signs of life at chosen minutes; ``None`` is an unknown transcript."""

    transcript: float | None = -20
    status_file: float | None = None

    def signs(self, session: str, pid: int | None) -> Signs:
        at = [None if m is None else T0 + m * MINUTE for m in self._both()]
        return Signs(*at)

    def _both(self):
        return self.transcript, self.status_file


def look(watch, minutes=0, life=None, left_out=(), **options):
    idle = Idle(10, WORDS, life or KnownLife(), left_out, sleep=time.sleep)
    return watch.look(minutes, idle=idle, **options)


@pytest.mark.parametrize("hint", ["", GREY])
def test_a_finished_agent_gets_the_words_once(watch, hint):
    # Arrange
    add_box(watch.drawn, "cc-a", hint)
    # Act
    look(watch)
    look(watch, 1)
    # Assert
    assert sent(watch.drawn, "cc-a") == [WORDS]


def test_the_output_says_that_it_was_told(watch):
    # Arrange
    add_box(watch.drawn, "cc-a")
    # Act
    outcome = look(watch)
    # Assert
    assert outcome.sessions[0].detail == "idle for 20 min, sac told it to go on"


@pytest.mark.parametrize(
    "life",
    [KnownLife(-9), KnownLife(None), KnownLife(None, -500)],
)
def test_no_words_without_a_known_long_pause(watch, life):
    # Arrange
    add_box(watch.drawn, "cc-a")
    # Act
    look(watch, life=life)
    # Assert
    assert sent(watch.drawn, "cc-a") == []


def test_a_fresh_status_file_does_not_hide_an_idle_agent(watch):
    # Arrange
    add_box(watch.drawn, "cc-a")
    # Act
    look(watch, life=KnownLife(-20, 0))
    # Assert
    assert sent(watch.drawn, "cc-a") == [WORDS]


def test_text_that_somebody_typed_is_left_alone(watch):
    # Arrange
    add_box(watch.drawn, "cc-a", kept="my half sentence")
    # Act
    look(watch)
    # Assert
    assert sent(watch.drawn, "cc-a") == []


@pytest.mark.parametrize("name", ["cc-a-plain", "cc-b"])
def test_agents_that_may_be_idle_get_no_words(watch, name):
    # Arrange
    add_box(watch.drawn, name)
    # Act
    look(watch, left_out=("cc-b",))
    # Assert
    assert sent(watch.drawn, name) == []


def test_a_look_without_apply_sends_nothing(watch):
    # Arrange
    add_box(watch.drawn, "cc-a")
    # Act
    outcome = look(watch, apply=False)
    # Assert
    assert (sent(watch.drawn, "cc-a"), outcome.sessions[0].detail) == (
        [],
        "idle for 20 min, would tell it to go on",
    )


def test_an_agent_that_is_idle_again_and_again_is_told_to_a_person(watch):
    # Arrange
    add_box(watch.drawn, "cc-a", works=False)
    # Act
    for minutes in (0, 11, 22):
        look(watch, minutes)
    # Assert
    assert watch.heard == ["cc-a: idle again after 3 messages, it needs new work\n"]


def test_an_agent_that_worked_for_long_in_between_is_not_reported(watch):
    # Arrange
    add_box(watch.drawn, "cc-a", works=False)
    # Act
    for minutes in (0, 70, 140):
        look(watch, minutes)
    # Assert
    assert watch.heard == []


@pytest.mark.parametrize(
    ("styled", "plain"),
    [
        ("\x1b[39m❯ \x1b[2mTry this\x1b[0m\nend", "❯ \nend"),
        ("\x1b[38;5;2mgreen\x1b[39m", "green"),
        ("\x1b[38;2;1;2;3mcolour\x1b[0m", "colour"),
        ("\x1b[2mone\ntwo\x1b[22m three", "\n three"),
        ("\x1b[1;2mfaint\x1b[m kept", " kept"),
    ],
)
def test_only_grey_text_is_left_out(styled, plain):
    # Arrange
    text = styled
    # Act
    result = without_grey(text)
    # Assert
    assert result == plain
