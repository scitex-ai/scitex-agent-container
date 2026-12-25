"""Real sessions with drawn menus: what is pressed, and who is told."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from scitex_agent_container._account.claude_tokens import TokenState
from scitex_agent_container._screens import Quota, Screens, check_screens

from .._helpers.drawn_sessions import (
    IDLE,
    INPUT_BOX,
    LIMIT_MENU,
    PERMISSION,
    RESUME,
    WORKING,
)

ESC = r"$'\E'"
MINUTE = 60.0
T0 = 1_800_000_000.0
FREE = TokenState(True, used_7d=0.1)
FULL = TokenState(False, used_7d=1.0, detail="HTTP 429")
UNKNOWN = TokenState(None, detail="no answer")


class Watch:
    """``look(minutes)`` is one run at that time; ``heard`` are the alarms."""

    def __init__(self, drawn, tmp_path: Path):
        self.drawn = drawn
        self.tmp_path = tmp_path
        self.states = {"main": FREE}
        self.agents: set[str] = set()
        self.before_quota = lambda: None
        script = tmp_path / "alarm.py"
        script.write_text(
            "import sys; open(sys.argv[1], 'a').write(sys.stdin.read() + '--\\n')"
        )
        self.command = f"{sys.executable} {script} {tmp_path / 'heard'}"

    def read(self, pattern):
        self.before_quota()
        return {Path("/logins") / n / "token": s for n, s in self.states.items()}

    def look(self, minutes: float = 0, *patterns: str, **options):
        options = {
            "apply": True,
            "alarm_command": self.command,
            "screens": Screens(self.drawn.socket),
            **options,
        }
        return check_screens(
            patterns or ("cc-*",),
            account="main",
            quota=Quota(read=self.read),
            is_agent=self.agents.__contains__,
            agent_account=lambda name: "",
            memory=self.tmp_path / "memory.json",
            now=T0 + minutes * MINUTE,
            sleep=lambda seconds: self.drawn.settle(),
            **options,
        )

    def keys(self, name: str) -> list[str]:
        self.drawn.settle()
        return self.drawn.keys(name)

    @property
    def heard(self) -> list[str]:
        file = self.tmp_path / "heard"
        return file.read_text().split("--\n")[:-1] if file.exists() else []


@pytest.fixture
def watch(drawn, tmp_path):
    return Watch(drawn, tmp_path)


def test_the_limit_menu_is_closed_with_esc_and_nothing_else(watch):
    # Arrange
    watch.drawn.add("cc-a", LIMIT_MENU, after=WORKING)
    # Act
    watch.look()
    # Assert
    assert (watch.keys("cc-a"), watch.heard) == ([ESC], [])


def test_the_output_says_what_was_done(watch):
    # Arrange
    watch.drawn.add("cc-a", LIMIT_MENU, after=WORKING)
    # Act
    outcome = watch.look()
    # Assert
    assert outcome.sessions[0].detail == "sac answered the limit-menu, it works"


def test_a_plain_session_named_like_a_defined_agent_uses_the_given_account(watch):
    # Arrange
    watch.agents = {"cc-a"}
    watch.drawn.add("cc-a", LIMIT_MENU, after=WORKING)
    # Act
    watch.look()
    # Assert
    assert watch.keys("cc-a") == [ESC]


def test_a_session_that_does_not_go_on_after_esc_is_told(watch):
    # Arrange
    watch.drawn.add("cc-a", LIMIT_MENU, after=IDLE)
    # Act
    watch.look()
    # Assert
    assert watch.heard == [
        "cc-a: sac closed the usage-limit menu, but it does not work yet\n"
    ]


@pytest.mark.parametrize("state", [FULL, UNKNOWN])
def test_the_menu_stays_without_quota(watch, state):
    # Arrange
    watch.states = {"main": state}
    watch.drawn.add("cc-a", LIMIT_MENU, after=WORKING)
    # Act
    watch.look()
    # Assert
    assert watch.keys("cc-a") == []


def test_a_look_without_apply_presses_and_tells_nothing(watch):
    # Arrange
    watch.drawn.add("cc-a", LIMIT_MENU, after=WORKING)
    watch.drawn.add("cc-b", PERMISSION)
    # Act
    watch.look(apply=False)
    written = (watch.tmp_path / "memory.json").exists()
    # Assert
    assert (watch.keys("cc-a"), watch.heard, written) == ([], [], False)


@pytest.mark.parametrize("now_shown", [WORKING, PERMISSION, RESUME])
def test_no_key_when_the_menu_changes_between_look_and_key(watch, now_shown):
    # Arrange
    watch.drawn.add("cc-a", LIMIT_MENU)
    watch.before_quota = lambda: watch.drawn.redraw("cc-a", now_shown)
    # Act
    watch.look()
    # Assert
    assert watch.keys("cc-a") == []


def test_a_menu_inside_a_conversation_gets_no_key(watch):
    # Arrange
    watch.drawn.add("cc-a", LIMIT_MENU + INPUT_BOX)
    watch.drawn.add("cc-b", PERMISSION + INPUT_BOX)
    # Act
    watch.look(0)
    watch.look(11)
    keys = watch.keys("cc-a") + watch.keys("cc-b")
    # Assert
    assert (keys, watch.heard) == ([], [])


def test_no_key_while_somebody_scrolls(watch):
    # Arrange
    watch.drawn.add("cc-a", LIMIT_MENU, after=WORKING)
    watch.drawn.tmux("copy-mode", "-t", "=cc-a:")
    # Act
    outcome = watch.look()
    # Assert
    assert outcome.sessions[0].detail.endswith("somebody scrolls there")


def test_nothing_left_anywhere_is_told_at_once(watch):
    # Arrange
    watch.states = {"main": FULL, "spare": FULL}
    watch.drawn.add("cc-a", LIMIT_MENU)
    # Act
    watch.look()
    # Assert
    assert watch.heard == [
        "cc-a: stands at the usage-limit menu (0 min), account main: not usable "
        "now (HTTP 429), 100% used; no other account is free\n"
    ]


def test_a_used_up_account_is_told_after_ten_minutes_when_another_is_free(watch):
    # Arrange
    watch.states = {"main": FULL, "spare": FREE}
    watch.drawn.add("cc-a", LIMIT_MENU)
    heard = []
    # Act
    for minutes in (0, 5, 10):
        watch.look(minutes)
        heard.append(len(watch.heard))
    # Assert
    assert heard == [0, 0, 1]


def test_a_menu_that_comes_back_after_every_esc_is_told(watch):
    # Arrange
    watch.drawn.add("cc-a", LIMIT_MENU)
    # Act
    for minutes in (0, 5, 10):
        watch.drawn.redraw("cc-a", LIMIT_MENU)
        (watch.drawn.folder / "cc-a" / "after").write_text(WORKING, encoding="utf-8")
        watch.look(minutes)
    watch.drawn.redraw("cc-a", LIMIT_MENU)
    watch.look(15)
    # Assert
    assert "stands at the usage-limit menu (15 min)" in "".join(watch.heard)


def test_one_alarm_for_all_with_one_line_each(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION)
    watch.drawn.add("cc-b", PERMISSION)
    # Act
    watch.look()
    named = [[row.split(":")[0] for row in alarm.splitlines()] for alarm in watch.heard]
    # Assert
    assert named == [["cc-a", "cc-b"]]


def test_an_alarm_is_repeated_only_after_an_hour(watch):
    # Arrange
    watch.states = {"main": FULL}
    watch.drawn.add("cc-a", LIMIT_MENU)
    heard = []
    # Act
    for minutes in (0, 5, 55, 60, 65):
        watch.look(minutes)
        heard.append(len(watch.heard))
    # Assert
    assert heard == [1, 1, 1, 2, 2]


def test_a_permission_question_gets_no_key_before_ten_minutes(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION, after=WORKING)
    # Act
    watch.look(0)
    watch.look(9)
    # Assert
    assert watch.keys("cc-a") == []


def test_a_permission_question_is_answered_no_after_ten_minutes(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION, after=WORKING)
    # Act
    watch.look(0)
    watch.look(10)
    # Assert
    assert (watch.keys("cc-a"), watch.heard[-1]) == (
        ["2"],
        "cc-a: sac answered No to a permission question after 10 min; works again\n",
    )


def test_another_permission_question_starts_its_own_ten_minutes(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION, after=WORKING)
    watch.look(0)
    watch.drawn.redraw("cc-a", PERMISSION.replace("build", "dist"))
    # Act
    watch.look(10)
    # Assert
    assert watch.keys("cc-a") == []


def test_the_end_is_told_once(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION)
    watch.look(0)
    watch.drawn.redraw("cc-a", WORKING)
    # Act
    watch.look(5)
    watch.look(10)
    # Assert
    assert watch.heard[1:] == ["cc-a: works again\n"]


def test_a_session_that_is_gone_is_told_once(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION)
    watch.drawn.add("cc-b", WORKING)
    watch.look(0)
    watch.drawn.tmux("kill-session", "-t", "=cc-a")
    # Act
    watch.look(5)
    watch.look(10)
    # Assert
    assert watch.heard[1:] == ["cc-a: its session is gone\n"]


def test_the_full_session_is_resumed(watch):
    # Arrange
    watch.drawn.add("cc-a", RESUME, after=WORKING)
    # Act
    watch.look()
    # Assert
    assert watch.keys("cc-a") == ["2"]


def test_a_menu_that_needs_enter_after_the_number_gets_it(watch):
    # Arrange
    watch.drawn.add("cc-a", RESUME)
    # Act
    watch.look()
    # Assert
    assert watch.keys("cc-a") == ["2", "''"]


def test_an_agent_of_sac_gets_time_to_answer_the_resume_question_itself(watch):
    # Arrange
    watch.agents = {"cc-a"}
    watch.drawn.add("cc-a", RESUME, after=WORKING)
    # Act
    watch.look(0)
    first = watch.keys("cc-a")
    watch.look(5)
    # Assert
    assert (first, watch.keys("cc-a")) == ([], ["2"])


def test_a_failing_alarm_command_is_tried_again(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION)
    # Act
    failed = watch.look(0, alarm_command="false")
    watch.look(5)
    # Assert
    assert (failed.exit_code(), len(watch.heard)) == (1, 1)


@pytest.mark.parametrize("command", ["/nonexistent/alarm", "'unbalanced"])
def test_an_alarm_command_that_cannot_run_is_a_failure(watch, command):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION)
    # Act
    outcome = watch.look(alarm_command=command)
    # Assert
    assert outcome.exit_code() == 1


def test_a_damaged_memory_starts_again(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION)
    (watch.tmp_path / "memory.json").write_text('{"cc-a": ')
    # Act
    watch.look()
    # Assert
    assert len(watch.heard) == 1


class OneCloses(Screens):
    """The real server, on which cc-a closes between the list and the look."""

    def names(self) -> list[str]:
        found = super().names()
        self._tmux("kill-session", "-t", "=cc-a")
        return found


def test_an_unreadable_session_does_not_stop_the_others(watch):
    # Arrange
    watch.drawn.add("cc-a", IDLE)
    watch.drawn.add("cc-b", LIMIT_MENU, after=WORKING)
    # Act
    outcome = watch.look(screens=OneCloses(watch.drawn.socket))
    # Assert
    assert (outcome.exit_code(), watch.keys("cc-b")) == (2, [ESC])


def test_sessions_with_other_names_are_left_alone(watch):
    # Arrange
    watch.drawn.add("private", LIMIT_MENU, after=WORKING)
    # Act
    watch.look(0, "cc-*", "priv")
    # Assert
    assert watch.keys("private") == []


def test_a_session_with_an_old_status_file_is_silent_until_it_writes(watch):
    # Arrange
    watch.drawn.add("cc-a", WORKING)
    status = watch.tmp_path / "cc-a.md"
    status.write_text("fine")
    os.utime(status, (T0 - 95 * MINUTE,) * 2)
    pattern = str(watch.tmp_path / "{name}.md")
    age = {"report_age_file": pattern, "report_age_max": 90}
    # Act
    watch.look(0, **age)
    watch.look(5, **age)
    os.utime(status, (T0 + 8 * MINUTE,) * 2)
    watch.look(10, **age)
    # Assert
    assert watch.heard == [
        "cc-a: is silent (95 min), its status file is that old\n",
        "cc-a: writes its status again\n",
    ]
