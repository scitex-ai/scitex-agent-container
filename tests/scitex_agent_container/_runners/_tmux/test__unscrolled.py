"""Nothing is typed into a pane while somebody scrolls there."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time

import pytest

from scitex_agent_container._runners._tmux._unscrolled import NotTyped
from scitex_agent_container._runners._tmux.tmux import TmuxManager

NAME = "an agent's pane"

pytestmark = pytest.mark.skipif(
    shutil.which("tmux") is None, reason="tmux is not installed on this host"
)


def tmux(*args: str) -> str:
    return subprocess.run(
        ["tmux", "-u", *args], capture_output=True, text=True, check=True, timeout=30
    ).stdout


@pytest.fixture
def got(tmp_path):
    """The file with what the program in the pane got, on a server of its own."""
    kept = {key: os.environ.pop(key, None) for key in ("TMUX", "TMUX_TMPDIR")}
    # Short: the path of a socket has at most about 108 signs.
    folder = tempfile.mkdtemp(prefix="sac-tmux-", dir="/tmp")
    os.environ["TMUX_TMPDIR"] = folder
    file = tmp_path / "got"
    tmux("-f", "/dev/null", "new-session", "-d", "-s", NAME, f"cat > '{file}'")
    yield file
    subprocess.run(["tmux", "kill-server"], capture_output=True, timeout=30)
    shutil.rmtree(folder)
    os.environ.pop("TMUX_TMPDIR")
    os.environ.update({key: value for key, value in kept.items() if value})


def text_in(file) -> str:
    end = time.monotonic() + 3
    while not (file.exists() and file.read_text()) and time.monotonic() < end:
        time.sleep(0.05)
    return file.read_text()


def test_text_and_enter_reach_the_program(got):
    # Arrange
    text = 'it\'s a "test"; #{pane_id} $HOME'
    # Act
    TmuxManager.paste_unless_scrolled(NAME, text)
    TmuxManager.press_unless_scrolled(NAME, "Enter")
    # Assert
    assert text_in(got) == text + "\n"


def test_a_paste_is_refused_while_somebody_scrolls(got):
    # Arrange
    tmux("copy-mode", "-t", f"={NAME}:")
    # Act
    refusal = pytest.raises(NotTyped, match="scrolls")
    # Assert
    with refusal:
        TmuxManager.paste_unless_scrolled(NAME, "text")


def test_a_key_is_refused_while_somebody_scrolls(got):
    # Arrange
    tmux("copy-mode", "-t", f"={NAME}:")
    # Act
    refusal = pytest.raises(NotTyped, match="scrolls")
    # Assert
    with refusal:
        TmuxManager.press_unless_scrolled(NAME, "Enter")


def test_no_buffer_is_left_behind(got):
    # Arrange
    TmuxManager.paste_unless_scrolled(NAME, "text")
    # Act
    buffers = tmux("list-buffers")
    # Assert
    assert buffers == ""


def test_a_pane_that_is_gone_is_an_error(got):
    # Arrange
    gone = "nobody"
    # Act
    refusal = pytest.raises(NotTyped, match="tmux refused")
    # Assert
    with refusal:
        TmuxManager.paste_unless_scrolled(gone, "text")
