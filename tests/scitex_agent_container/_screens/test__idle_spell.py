"""How often an agent without work is told to go on, and into which panes.

Real tmux panes and real transcripts; only the clock is chosen.
"""

from __future__ import annotations

import os
import signal
import time

import pytest

from .._helpers.box_session import (
    add_box,
    add_box_below_a_shell,
    screen_of,
    wait_for,
)
from .._helpers.idle_agent import WORDS, IdleAgent, Meanwhile

NEEDS_WORK = "cc-a: idle again after 3 messages, it needs new work\n"


def pid_of(drawn, name: str) -> int:
    return int(drawn.tmux("display-message", "-p", "-t", name, "#{pane_pid}"))


@pytest.fixture
def agent(watch):
    add_box(watch.drawn, "cc-a", works=False)
    return IdleAgent(watch, pid_of(watch.drawn, "cc-a"))


@pytest.mark.parametrize("after", [10, 60, 90, 600])
def test_three_messages_then_one_alarm(agent, after):
    # Arrange
    agent.after = after
    agent.turn(-after - 10, 1)
    # Act
    agent.days_without_work([n * (after + 2) for n in range(4)])
    # Assert
    assert (len(agent.sent), agent.watch.heard) == (3, [NEEDS_WORK])


def test_no_alarm_while_the_third_message_is_not_answered_yet(agent):
    # Arrange
    times = [0, 12, 24]
    # Act
    agent.days_without_work(times)
    # Assert
    assert agent.watch.heard == []


def test_an_agent_without_work_gets_no_fourth_message(agent):
    # Arrange
    five_hours = range(0, 300, 15)
    # Act
    agent.days_without_work(five_hours)
    # Assert
    assert (len(agent.sent), agent.watch.heard) == (3, [NEEDS_WORK])


def test_a_timer_that_wakes_the_agent_for_a_moment_is_no_work(agent):
    # Arrange
    agent.days_without_work([0, 12, 24, 36])
    # Act
    for minutes in (60, 120, 180):
        agent.turn(minutes, 1)
        agent.look(minutes + 15)
    # Assert
    assert len(agent.sent) == 3


def test_after_real_work_it_is_told_again(agent):
    # Arrange
    agent.days_without_work([0, 12, 24, 36])
    agent.turn(40, 20)
    # Act
    agent.look(75)
    # Assert
    assert len(agent.sent) == 4


def test_work_between_the_messages_starts_the_count_anew(agent):
    # Arrange
    times = [0, 30, 60, 90, 120]
    # Act
    agent.days_without_work(times, answer=15)
    # Assert
    assert (len(agent.sent), agent.watch.heard) == (5, [])


@pytest.mark.parametrize(("minutes", "messages"), [(130, 3), (140, 4)])
def test_after_the_quiet_time_it_is_told_again(agent, minutes, messages):
    # Arrange
    agent.more["rest"] = 100
    agent.days_without_work([0, 12, 24, 36])
    # Act
    agent.look(minutes)
    # Assert
    assert len(agent.sent) == messages


def test_a_message_that_was_not_taken_is_not_counted(agent):
    # Arrange
    agent.more["sleep"] = lambda seconds: time.sleep(seconds / 10)
    deaf = agent.watch.drawn.folder / "cc-a" / "deaf"
    deaf.touch()
    agent.look(0)
    deaf.unlink()
    agent.watch.drawn.tmux("send-keys", "-t", "cc-a", "C-c")
    # Act
    agent.days_without_work([12, 50, 70])
    # Assert
    assert (len(agent.sent), "new work" in "".join(agent.watch.heard)) == (3, False)


def test_nothing_is_typed_where_claude_code_was_stopped(watch):
    # Arrange
    drawn = watch.drawn
    add_box_below_a_shell(drawn, "cc-a")
    shell = pid_of(drawn, "cc-a")
    with open(f"/proc/{shell}/task/{shell}/children") as children:
        program = int(children.read().split()[-1])
    agent = IdleAgent(watch, program)
    os.kill(program, signal.SIGSTOP)
    wait_for(drawn, "cc-a", "Stopped")
    # Act
    agent.look(0)
    # Assert
    assert WORDS not in screen_of(drawn, "cc-a")


def test_nothing_is_typed_where_claude_code_was_killed(watch):
    # Arrange
    drawn = watch.drawn
    add_box_below_a_shell(drawn, "cc-a")
    shell = pid_of(drawn, "cc-a")
    with open(f"/proc/{shell}/task/{shell}/children") as children:
        program = int(children.read().split()[-1])
    agent = IdleAgent(watch, program)
    os.kill(program, signal.SIGKILL)
    wait_for(drawn, "cc-a", "Killed")
    # Act
    agent.look(0)
    # Assert
    assert WORDS not in screen_of(drawn, "cc-a")


def test_text_typed_just_before_the_paste_is_not_sent(agent):
    # Arrange
    drawn = agent.watch.drawn
    agent.more["sleep"] = lambda seconds: time.sleep(seconds / 10)
    screens = Meanwhile(
        drawn.socket,
        "paste-buffer",
        lambda: drawn.tmux("send-keys", "-t", "cc-a", "-l", "do not "),
    )
    # Act
    agent.look(0, screens)
    # Assert
    assert agent.sent == []


def test_text_typed_just_after_enter_is_not_sent(agent):
    # Arrange
    drawn = agent.watch.drawn
    screens = Meanwhile(
        drawn.socket,
        "Enter",
        lambda: drawn.tmux("send-keys", "-t", "cc-a", "-l", "half a line"),
        before=False,
    )
    # Act
    outcome = agent.look(0, screens)
    # Assert
    assert (agent.sent, outcome.sessions[0].detail) == (
        [WORDS],
        "idle for 20 min, sac told it to go on",
    )


def test_nothing_is_pasted_when_somebody_starts_to_scroll(agent):
    # Arrange
    drawn = agent.watch.drawn
    agent.more["sleep"] = lambda seconds: time.sleep(seconds / 10)
    screens = Meanwhile(
        drawn.socket, "paste-buffer", lambda: drawn.tmux("copy-mode", "-t", "cc-a")
    )
    # Act
    agent.look(0, screens)
    # Assert
    assert WORDS not in screen_of(drawn, "cc-a")


def test_no_enter_ends_the_copy_mode_of_a_person(agent):
    # Arrange
    drawn = agent.watch.drawn
    agent.more["sleep"] = lambda seconds: time.sleep(seconds / 10)
    drawn.tmux("set-option", "-g", "mode-keys", "vi")
    drawn.tmux("set-window-option", "-g", "mode-keys", "vi")
    screens = Meanwhile(
        drawn.socket, "Enter", lambda: drawn.tmux("copy-mode", "-t", "cc-a")
    )
    # Act
    agent.look(0, screens)
    # Assert
    assert drawn.tmux("display", "-p", "-t", "cc-a", "#{pane_in_mode}") == "1\n"


def test_two_sessions_with_one_pane_get_one_message(agent):
    # Arrange
    agent.watch.drawn.tmux("new-session", "-d", "-t", "cc-a", "-s", "cc-b")
    # Act
    agent.look(0)
    # Assert
    assert agent.sent == [WORDS]


def test_two_sessions_with_one_pane_share_the_count(agent):
    # Arrange
    agent.watch.drawn.tmux("new-session", "-d", "-t", "cc-a", "-s", "cc-b")
    # Act
    agent.days_without_work([0, 12, 24, 36, 48])
    # Assert
    assert (len(agent.sent), agent.watch.heard) == (3, [NEEDS_WORK])


def test_the_alarm_can_be_japanese(agent):
    # Arrange
    agent.days_without_work([0, 12, 24])
    idle = agent.watch.look
    agent.watch.look = lambda *a, **o: idle(*a, alarm_language="ja", **o)
    # Act
    agent.look(36)
    # Assert
    assert agent.watch.heard == [
        "cc-a: 3回声をかけましたが、また手が空いています。新しい仕事が必要です\n"
    ]
