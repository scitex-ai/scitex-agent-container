"""Sessions without a sign of life, and the note about each run."""

from __future__ import annotations

import contextlib
import json
import os

import pytest

from scitex_agent_container._screens import Life, Screens, ScreenUnreadable

from .._helpers.drawn_sessions import IDLE, LIMIT_MENU, OTHER_QUESTION, WORKING
from .._helpers.screen_watch import MINUTE, T0, OneCloses


def silence(watch, *left_out):
    """Options for a look that also asks for signs of life in 90 minutes."""
    life = Life([str(watch.tmp_path / "{name}.md")], home=watch.tmp_path)
    return {"silent_after": 90, "life": life, "left_out": left_out}


def write_status(watch, name: str, minutes: float) -> None:
    status = watch.tmp_path / f"{name}.md"
    status.write_text("fine")
    os.utime(status, (T0 + minutes * MINUTE,) * 2)


def test_a_silent_session_is_told_until_it_shows_life_again(watch):
    # Arrange
    watch.drawn.add("cc-a", WORKING)
    write_status(watch, "cc-a", -95)
    # Act
    watch.look(0, **silence(watch))
    watch.look(5, **silence(watch))
    write_status(watch, "cc-a", 8)
    watch.look(10, **silence(watch))
    # Assert
    assert watch.heard == [
        "cc-a: no sign of life for 95 min, transcript unknown, "
        "status file 95 min ago\n",
        "cc-a: shows signs of life again\n",
    ]


def test_a_silent_session_gets_no_key(watch):
    # Arrange
    watch.drawn.add("cc-a", IDLE)
    write_status(watch, "cc-a", -500)
    # Act
    watch.look(0, **silence(watch))
    watch.look(70, **silence(watch))
    # Assert
    assert watch.keys("cc-a") == []


@pytest.mark.parametrize("name", ["cc-a-plain", "cc-b"])
def test_sessions_that_may_be_idle_are_not_told(watch, name):
    # Arrange
    watch.drawn.add(name, IDLE)
    write_status(watch, name, -500)
    # Act
    watch.look(0, **silence(watch, "cc-b"))
    # Assert
    assert watch.heard == []


def test_without_any_trace_nothing_is_claimed(watch):
    # Arrange
    watch.drawn.add("cc-a", IDLE)
    # Act
    outcome = watch.look(0, **silence(watch))
    # Assert
    assert (outcome.alarm, outcome.sessions[0].detail) == ([], "transcript unknown")


def test_a_session_back_from_a_menu_gets_time_to_show_life(watch):
    # Arrange
    watch.drawn.add("cc-a", LIMIT_MENU, after=WORKING)
    write_status(watch, "cc-a", -500)
    # Act
    watch.look(0, **silence(watch))
    # Assert
    assert watch.heard == []


def last_run(watch) -> dict:
    return json.loads((watch.tmp_path / "memory.json").read_text())["last_run"]


def test_every_run_notes_its_time_and_result(watch):
    # Arrange
    watch.drawn.add("cc-a", IDLE)
    # Act
    watch.look(1)
    # Assert
    assert last_run(watch) == {
        "at": T0 + MINUTE,
        "time": "2027-01-15T08:01:00+00:00",
        "exit_code": 0,
        "sessions": 1,
        "unreadable": [],
        "alarm_lines": 0,
    }


def test_a_run_with_an_unreadable_session_is_noted_too(watch):
    # Arrange
    watch.drawn.add("cc-a", IDLE)
    watch.drawn.add("cc-b", IDLE)
    # Act
    watch.look(screens=OneCloses(watch.drawn.socket))
    noted = last_run(watch)
    # Assert
    assert (noted["exit_code"], noted["unreadable"]) == (2, ["cc-a"])


class NoAnswer(Screens):
    """A server that does not list its sessions."""

    def names(self) -> list[str]:
        raise ScreenUnreadable("no answer")


def test_a_run_without_an_answer_of_tmux_is_noted_too(watch):
    # Arrange
    server = NoAnswer(watch.drawn.socket)
    # Act
    with contextlib.suppress(ScreenUnreadable):
        watch.look(3, screens=server)
    # Assert
    assert (last_run(watch)["exit_code"], last_run(watch)["error"]) == (2, "no answer")


def test_a_failed_alarm_is_noted_in_the_last_run(watch):
    # Arrange
    watch.drawn.add("cc-a", OTHER_QUESTION)
    watch.look(0)
    # Act
    watch.look(10, alarm_command="false")
    # Assert
    assert last_run(watch)["exit_code"] == 1
