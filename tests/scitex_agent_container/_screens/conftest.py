"""A tmux server of its own for every test."""

from __future__ import annotations

import shutil

import pytest

from .._helpers.drawn_sessions import DrawnSessions


@pytest.fixture
def drawn(tmp_path):
    if shutil.which("tmux") is None:
        pytest.skip("tmux is not installed on this host")
    folder = tmp_path / "sessions"
    folder.mkdir()
    sessions = DrawnSessions(folder)
    yield sessions
    sessions.close()
