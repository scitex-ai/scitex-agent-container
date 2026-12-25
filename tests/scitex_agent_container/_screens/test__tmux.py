"""Reading a real tmux server and pressing keys there."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from scitex_agent_container._screens._tmux import Screens, ScreenUnreadable

from .._helpers.drawn_sessions import IDLE, LIMIT_MENU


def test_a_key_reaches_the_program_of_the_session(drawn):
    # Arrange
    drawn.add("alpha", LIMIT_MENU, after=IDLE)
    screens = Screens(drawn.socket)
    # Act
    screens.press(screens.read("alpha"), "Escape")
    drawn.settle()
    # Assert
    assert drawn.keys("alpha") == [r"$'\E'"]


def test_a_session_somebody_scrolls_in_is_marked(drawn):
    # Arrange
    drawn.add("alpha", LIMIT_MENU)
    drawn.tmux("copy-mode", "-t", "=alpha:")
    # Act
    screen = Screens(drawn.socket).read("alpha")
    # Assert
    assert screen.scrolled


def test_a_name_that_only_begins_like_a_session_is_unreadable(drawn):
    # Arrange
    drawn.add("alpha-two", IDLE)
    # Act
    screens = Screens(drawn.socket)
    # Assert
    with pytest.raises(ScreenUnreadable):
        screens.read("alpha")


def test_no_server_means_no_sessions(drawn):
    # Arrange
    screens = Screens(drawn.socket)
    # Act
    names = screens.names()
    # Assert
    assert names == []


def test_signs_survive_an_environment_without_a_locale(drawn):
    # Arrange
    drawn.add("alpha", LIMIT_MENU)
    code = (
        "import sys; from scitex_agent_container._screens import Screens;"
        "sys.exit('\\u276f' not in Screens(sys.argv[1]).read('alpha').text)"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LC_", "LANG"))}
    env |= {"LC_ALL": "C", "PYTHONPATH": ":".join(p for p in sys.path if p)}
    # Act
    done = subprocess.run([sys.executable, "-c", code, drawn.socket], env=env)
    # Assert
    assert done.returncode == 0


def test_every_pane_is_listed_once_also_behind_others(drawn):
    # Arrange
    drawn.add("alpha", IDLE)
    drawn.tmux("new-window", "-t", "=alpha:", "sleep 600")
    drawn.tmux("new-session", "-d", "-t", "=alpha", "-s", "beta")
    # Act
    panes = Screens(drawn.socket).panes()
    # Assert
    assert [(pane.session, pane.place) for pane in panes] == [
        ("alpha", "0.0"),
        ("alpha", "1.0"),
    ]


def test_without_a_server_there_are_no_panes(drawn):
    # Arrange
    screens = Screens(drawn.socket)
    # Act
    panes = screens.panes()
    # Assert
    assert panes == []
