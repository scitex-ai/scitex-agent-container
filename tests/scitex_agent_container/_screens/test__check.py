"""Real sessions with drawn menus: what is pressed, and who is told."""

from __future__ import annotations

import pytest

from scitex_agent_container._account.claude_tokens import TokenState
from scitex_agent_container._screens import (
    Login,
    Screens,
)

from .._helpers.drawn_sessions import (
    IDLE,
    INPUT_BOX,
    LIMIT_MENU,
    OTHER_QUESTION,
    PERMISSION,
    RESUME,
    WORKING,
)
from .._helpers.screen_watch import FREE, OneCloses, login

ESC = r"$'\E'"
FULL = TokenState(False, used_7d=1.0, detail="HTTP 429")
UNKNOWN = TokenState(None, detail="no answer")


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


def test_the_alarm_names_the_account_and_its_quota(watch):
    # Arrange
    watch.states = {"main": FULL}
    watch.drawn.add("cc-a", LIMIT_MENU)
    # Act
    watch.look(0)
    watch.look(10)
    # Assert
    assert watch.heard == [
        "cc-a: stands at the usage-limit menu (10 min), account main: not usable "
        "now (HTTP 429), 100% used\n"
    ]


def test_a_look_without_apply_asks_no_account(watch):
    # Arrange
    watch.drawn.add("cc-a", LIMIT_MENU)
    # Act
    outcome = watch.look(apply=False)
    # Assert
    assert (watch.asked, outcome.sessions[0].detail) == (
        [],
        "account main: quota not asked; would close the menu with Esc if it has quota",
    )


def test_only_the_account_of_the_session_is_asked_and_only_once(watch):
    # Arrange
    watch.states = {"main": FULL, "spare": FREE}
    watch.drawn.add("cc-a", LIMIT_MENU)
    watch.drawn.add("cc-b", LIMIT_MENU)
    # Act
    watch.look()
    # Assert
    assert watch.asked == ["main"]


@pytest.mark.parametrize(
    ("own", "keys"),
    [
        pytest.param(login("used"), [], id="its own is used up"),
        pytest.param(Login("browser"), [], id="its own cannot be asked"),
        pytest.param(Login(), [], id="its own is not known"),
        pytest.param(login("spare"), [ESC], id="its own has quota"),
    ],
)
def test_a_session_of_sac_is_judged_by_its_own_account(watch, own, keys):
    # Arrange
    watch.states = {"main": FREE, "used": FULL, "spare": FREE}
    watch.logins = {"cc-a": own}
    watch.drawn.add("cc-a", LIMIT_MENU, after=WORKING)
    # Act
    watch.look()
    # Assert
    assert watch.keys("cc-a") == keys


def test_a_used_up_account_is_told_after_ten_minutes(watch):
    # Arrange
    watch.states = {"main": FULL}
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
    watch.drawn.add("cc-a", OTHER_QUESTION)
    watch.drawn.add("cc-b", OTHER_QUESTION)
    # Act
    watch.look(0)
    watch.look(10)
    named = [[row.split(":")[0] for row in alarm.splitlines()] for alarm in watch.heard]
    # Assert
    assert named == [["cc-a", "cc-b"]]


def test_an_alarm_is_repeated_only_after_an_hour(watch):
    # Arrange
    watch.states = {"main": FULL}
    watch.drawn.add("cc-a", LIMIT_MENU)
    heard = []
    # Act
    for minutes in (0, 10, 65, 70, 75):
        watch.look(minutes)
        heard.append(len(watch.heard))
    # Assert
    assert heard == [0, 1, 1, 2, 2]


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
    assert watch.keys("cc-a") == ["2"]


def test_a_permission_question_that_no_ends_is_no_alarm(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION, after=WORKING)
    # Act
    for minutes in (0, 5, 10, 15, 20, 25):
        watch.look(minutes)
    # Assert
    assert watch.heard == []


def test_the_output_still_names_an_open_permission_question(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION)
    # Act
    outcome = watch.look()
    # Assert
    assert outcome.sessions[0].to_dict()["state"] == "permission-question"


def test_a_permission_question_that_stays_after_no_is_told(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION)
    heard = []
    # Act
    for minutes in (0, 5, 10, 15, 20, 25):
        watch.look(minutes)
        heard.append("".join(watch.heard))
    # Assert
    assert (
        heard
        == [""] * 4
        + [
            "cc-a: asks for a permission, nothing was granted (20 min), "
            "the key that sac sent did not help\n"
        ]
        * 2
    )


def test_a_new_permission_question_right_after_no_is_told(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION, after=PERMISSION.replace("build", "dist"))
    heard = []
    # Act
    for minutes in (0, 10, 15, 20):
        watch.look(minutes)
        heard.append(len(watch.heard))
    # Assert
    assert heard == [0, 0, 0, 1]


def test_a_permission_question_that_sac_cannot_answer_is_told(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION)
    watch.drawn.tmux("copy-mode", "-t", "=cc-a:")
    heard = []
    # Act
    for minutes in (0, 10, 15, 20):
        watch.look(minutes)
        heard.append(len(watch.heard))
    # Assert
    assert (heard, watch.keys("cc-a")) == ([0, 0, 0, 1], [])


def test_a_question_long_after_an_answered_one_is_no_alarm(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION, after=WORKING)
    for minutes in (0, 10, 15):
        watch.look(minutes)
    watch.drawn.redraw("cc-a", PERMISSION)
    # Act
    watch.look(30)
    # Assert
    assert watch.heard == []


def ask_again_and_again(watch, times) -> None:
    """A new question at each time, gone five minutes later."""
    for minutes in times:
        text = PERMISSION.replace("build", f"build-{minutes}")
        watch.drawn.redraw("cc-a", text)
        watch.look(minutes)
        watch.drawn.redraw("cc-a", WORKING)
        watch.look(minutes + 5)


def test_three_permission_questions_within_an_hour_are_one_alarm(watch):
    # Arrange
    watch.drawn.add("cc-a", WORKING)
    # Act
    ask_again_and_again(watch, (0, 20, 40, 50))
    # Assert
    assert watch.heard == [
        "cc-a: asked for a permission 3 times within an hour, nothing was granted\n"
    ]


def test_three_permission_questions_in_a_longer_time_are_no_alarm(watch):
    # Arrange
    watch.drawn.add("cc-a", WORKING)
    # Act
    ask_again_and_again(watch, (0, 40, 80, 120))
    # Assert
    assert watch.heard == []


def test_another_permission_question_starts_its_own_ten_minutes(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION, after=WORKING)
    watch.look(0)
    watch.drawn.redraw("cc-a", PERMISSION.replace("build", "dist"))
    # Act
    watch.look(10)
    # Assert
    assert watch.keys("cc-a") == []


def second_pane(watch, name: str, screen: str) -> None:
    """Another program with its own screen, in the pane that is active now."""
    watch.drawn.add("other", screen, after=WORKING)
    watch.drawn.tmux("join-pane", "-d", "-s", "=other:", "-t", f"={name}:")
    watch.drawn.tmux("resize-pane", "-Z", "-t", f"={name}:.+")


def test_the_same_question_in_another_pane_starts_its_own_ten_minutes(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION, after=WORKING)
    watch.look(0)
    second_pane(watch, "cc-a", PERMISSION)
    # Act
    outcome = watch.look(10)
    # Assert
    assert (outcome.sessions[0].minutes, watch.drawn.keys("other")) == (0, [])


class PaneChanges(Screens):
    """The real server, on which the active pane changes before the key."""

    looks = 0
    watch = None

    def read(self, session: str):
        type(self).looks += 1
        if self.looks == 2:
            second_pane(self.watch, session, PERMISSION)
        return super().read(session)


def test_no_key_when_another_pane_shows_the_same_question(watch):
    # Arrange
    watch.drawn.add("cc-a", PERMISSION, after=WORKING)
    watch.look(0)
    PaneChanges.looks, PaneChanges.watch = 0, watch
    # Act
    watch.look(10, screens=PaneChanges(watch.drawn.socket))
    # Assert
    assert watch.drawn.keys("other") == []


def test_the_end_is_told_once(watch):
    # Arrange
    watch.drawn.add("cc-a", OTHER_QUESTION)
    watch.look(0)
    watch.look(10)
    watch.drawn.redraw("cc-a", WORKING)
    # Act
    watch.look(15)
    watch.look(20)
    # Assert
    assert watch.heard[1:] == ["cc-a: works again\n"]


def test_a_session_that_is_gone_is_told_once(watch):
    # Arrange
    watch.drawn.add("cc-a", OTHER_QUESTION)
    watch.drawn.add("cc-b", WORKING)
    watch.look(0)
    watch.look(10)
    watch.drawn.tmux("kill-session", "-t", "=cc-a")
    # Act
    watch.look(15)
    watch.look(20)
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
    watch.drawn.add("cc-a", OTHER_QUESTION)
    watch.look(0)
    # Act
    failed = watch.look(10, alarm_command="false")
    watch.look(15)
    # Assert
    assert (failed.exit_code(), len(watch.heard)) == (1, 1)


@pytest.mark.parametrize("command", ["/nonexistent/alarm", "'unbalanced"])
def test_an_alarm_command_that_cannot_run_is_a_failure(watch, command):
    # Arrange
    watch.drawn.add("cc-a", OTHER_QUESTION)
    watch.look(0)
    # Act
    outcome = watch.look(10, alarm_command=command)
    # Assert
    assert outcome.exit_code() == 1


def test_a_damaged_memory_starts_again(watch):
    # Arrange
    watch.drawn.add("cc-a", OTHER_QUESTION)
    (watch.tmp_path / "memory.json").write_text('{"cc-a": ')
    # Act
    watch.look(0)
    watch.look(10)
    # Assert
    assert len(watch.heard) == 1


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
