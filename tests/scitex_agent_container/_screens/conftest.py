"""A tmux server of its own for every test."""

from __future__ import annotations

import shutil

import pytest

from .._helpers.drawn_sessions import DrawnSessions
from .._helpers.screen_watch import Watch


@pytest.fixture
def drawn(tmp_path):
    if shutil.which("tmux") is None:
        pytest.skip("tmux is not installed on this host")
    folder = tmp_path / "sessions"
    folder.mkdir()
    sessions = DrawnSessions(folder)
    yield sessions
    sessions.close()


@pytest.fixture
def watch(drawn, tmp_path):
    return Watch(drawn, tmp_path)
