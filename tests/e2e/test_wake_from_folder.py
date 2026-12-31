"""A program drops a file, the command of the timer runs, the window shows the text.

Everything runs as on a host: ``python -m scitex_agent_container`` with a config.yaml,
in a process of its own. Only the agent is a stand-in, on a tmux server of the test.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
import scitex_agent_container
from scitex_agent_container._wake._selftest import stand_in
from scitex_agent_container._wake._window import why_not_now

SOURCE = Path(scitex_agent_container.__file__).parents[1]
TEXT = "BEGIN " + "".join(f"item-{n:03d} " for n in range(200)) + "END"


def sac(config: Path, *args: str) -> subprocess.CompletedProcess:
    paths = [str(SOURCE), os.environ.get("PYTHONPATH", "")]
    env = {
        **os.environ,
        "SCITEX_AGENT_CONTAINER_CONFIG": str(config),
        "PYTHONPATH": os.pathsep.join(filter(None, paths)),
    }
    command = [sys.executable, "-m", "scitex_agent_container", "agents", *args]
    return subprocess.run(command, env=env, capture_output=True, text=True, timeout=300)


@pytest.fixture
def config(tmp_path) -> Path:
    if shutil.which("tmux") is None:
        pytest.skip("tmux is not installed on this host")
    (tmp_path / "wake").mkdir(mode=0o700)
    file = tmp_path / "config.yaml"
    file.write_text(f"wake:\n  folders: [{tmp_path / 'wake'}]\n  settle_seconds: 0\n")
    return file


@pytest.mark.parametrize("kind", ["claude", "codex"])
def test_a_program_wakes_an_agent(kind, config, tmp_path):
    # Arrange
    new = tmp_path / "wake" / "alpha--report.new"
    with stand_in(kind, tmp_path, "alpha") as screens:
        while why_not_now(screens, "alpha"):
            time.sleep(0.05)
        # Act
        new.write_text(TEXT)
        new.rename(new.with_suffix(".txt"))
        done = sac(config, "send-from-folder", "--apply", "--socket", screens.socket_name)
        shown = "".join(screens.read("alpha").text.split())
    text = re.sub(r"[❯›]?\(wakereport,part\dof2[^)]*\)", "", shown)
    # Assert
    assert (
        done.returncode,
        done.stdout.split(" /")[0],
        [f"part{n}of2" in shown for n in (1, 2)],
        "".join(TEXT.split()) in text,
    ) == (0, "delivered (2 of 2 parts)", [True, True], True)


def test_the_text_is_in_no_output(config, tmp_path):
    # Arrange
    (tmp_path / "wake" / "alpha--1.txt").write_text("very private words")
    # Act
    done = sac(config, "send-from-folder", "--apply", "--socket", f"sac-none-{os.getpid()}")
    # Assert
    assert ("retry" in done.stdout, "private" in done.stdout + done.stderr) == (True, False)


def test_the_self_test_passes_here(config):
    # Arrange
    # Act
    done = sac(config, "validate-wake")
    # Assert
    assert (done.returncode, done.stdout.splitlines()[-1]) == (0, "waking works")
