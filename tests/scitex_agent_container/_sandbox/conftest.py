"""Fixtures that several tests of ``run.in_memory`` share."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

from scitex_agent_container._listen.tokens import default_token_path
from scitex_agent_container._sandbox import _memory
from scitex_agent_container.runtimes._tui_session_support import state_dir_for_config
from tests.scitex_agent_container._helpers.in_memory_run import in_memory_config


@pytest.fixture
def shm():
    folder = Path(tempfile.mkdtemp(prefix="sac-unit-", dir="/dev/shm"))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def mounts(tmp_path):
    """An invented list of mounts in the place of the kernel's."""
    kernel, _memory.MOUNTINFO = _memory.MOUNTINFO, tmp_path / "mountinfo"
    _memory.MOUNTINFO.write_text("")
    yield _memory.MOUNTINFO
    _memory.MOUNTINFO = kernel


@pytest.fixture
def listener(tmp_path, env_save_restore):
    """This host runs ``sac listen``: a start makes a token for the agent."""
    env_save_restore.set("HOME", str(tmp_path / "home"))
    key = default_token_path()
    key.parent.mkdir(parents=True)
    key.write_text("invented-listener-key")
    return key


@pytest.fixture
def dry(tmp_path, shm):
    """A definition with an image, whose state folder is not there yet."""
    config = in_memory_config(tmp_path, shm / "runs")
    config.name = f"unit-in-memory-{os.getpid()}"
    image = tmp_path / "ready.sif"
    image.write_bytes(b"\0")
    config.image = str(image)
    config.apptainer.image = str(image)
    shutil.rmtree(state_dir_for_config(config), ignore_errors=True)
    yield config
    shutil.rmtree(state_dir_for_config(config), ignore_errors=True)
