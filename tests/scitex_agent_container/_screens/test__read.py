"""Which screens of Claude Code wait for a person."""

from __future__ import annotations

import pytest

from scitex_agent_container._screens._read import (
    LIMIT,
    OTHER,
    PERMISSION,
    RESUME,
    STOPPED,
    read_screen,
)

from .._helpers import drawn_sessions as screens

QUOTED = "● The agents stood at this menu:\n"
PICK_ONE = """\
 Which colour?
 ❯ 1. Blue
   2. Green
 Enter to select · ↑/↓ to navigate · Esc to cancel
"""
WRAPPED = screens.LIMIT_MENU.replace("· Esc to cancel", "· Esc to\n  cancel")
LIMIT_MESSAGE = "  ⎿ You've hit your weekly limit · resets 8am (UTC)\n"
LIST_BELOW = "  ● main\n  ◯ general-purpose  Running tests   4m 6s\n"


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        pytest.param(screens.LIMIT_MENU, LIMIT, id="limit menu"),
        pytest.param(WRAPPED, LIMIT, id="footer in two rows"),
        pytest.param(screens.LIMIT_MENU + "\n\n\n", LIMIT, id="blank rows below"),
        pytest.param(screens.LIMIT_MENU + LIST_BELOW, LIMIT, id="agent list below"),
        pytest.param(screens.PERMISSION, PERMISSION, id="permission"),
        pytest.param(screens.RESUME, RESUME, id="resume"),
        pytest.param(PICK_ONE, OTHER, id="another question"),
        pytest.param(LIMIT_MESSAGE + screens.INPUT_BOX, STOPPED, id="limit, no menu"),
    ],
)
def test_an_open_question_is_recognised(text, kind):
    # Arrange
    screen = text
    # Act
    question = read_screen(screen)
    # Assert
    assert question is not None and question.kind == kind


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="empty"),
        pytest.param(screens.IDLE, id="idle"),
        pytest.param(screens.WORKING, id="working"),
        pytest.param(QUOTED + screens.LIMIT_MENU + screens.INPUT_BOX, id="limit"),
        pytest.param(QUOTED + screens.PERMISSION + screens.INPUT_BOX, id="permission"),
        pytest.param(QUOTED + screens.RESUME + screens.WORKING, id="resume"),
        pytest.param(screens.PERMISSION + "user@host:~$ \n", id="quoted in a shell"),
        pytest.param(LIMIT_MESSAGE + screens.WORKING, id="limit is over, it works"),
    ],
)
def test_words_in_a_conversation_are_no_question(text):
    # Arrange
    screen = text
    # Act
    question = read_screen(screen)
    # Assert
    assert question is None


@pytest.mark.parametrize("quoted", [screens.LIMIT_MENU, screens.PERMISSION])
@pytest.mark.parametrize("dialog", [PICK_ONE, "───\n Settings\n Esc to cancel\n"])
def test_a_menu_quoted_above_another_dialog_is_not_the_question(quoted, dialog):
    # Arrange
    text = quoted + dialog
    # Act
    question = read_screen(text)
    # Assert
    assert question is not None and question.kind == OTHER


def test_no_has_another_number_when_yes_comes_twice():
    # Arrange
    text = screens.PERMISSION.replace(
        "   2. No", "   2. Yes, and don't ask again for rm\n   3. No"
    )
    # Act
    question = read_screen(text)
    # Assert
    assert question is not None and question.no_key == "3"


def test_the_same_question_about_another_command_has_another_mark():
    # Arrange
    other = screens.PERMISSION.replace("rm -r build", "rm -r dist")
    # Act
    marks = [getattr(read_screen(t), "mark", "") for t in (screens.PERMISSION, other)]
    # Assert
    assert marks[0] != marks[1]
