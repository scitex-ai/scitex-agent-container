"""A tmux server of its own, with programs that are called claude and codex."""

from __future__ import annotations

import shutil

import pytest

from .._helpers.agent_session import AgentSessions


@pytest.fixture
def sessions(tmp_path):
    if shutil.which("tmux") is None:
        pytest.skip("tmux is not installed on this host")
    started = AgentSessions(tmp_path)
    yield started
    started.close()
