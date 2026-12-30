"""The suite runs without the keys of the person who starts it."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from scitex_agent_container.runtimes._operator_secret_env import operator_secret_env

ROOT = Path(__file__).resolve().parents[2]
INVENTED = ("INVENTED_API_KEY", "INVENTED_TOKEN", "invented_password")


def test_no_key_is_reachable_from_a_test():
    # Arrange
    reachable = operator_secret_env(full=True)
    # Act: names only, pytest prints what it compares
    names = sorted(reachable)
    # Assert
    assert names == []


def test_no_invented_key_is_in_the_environment():
    """Proves something only in the child run below, whose caller exports them."""
    # Arrange
    names = INVENTED
    # Act: the environment itself, because the pool ignores what is only exported
    left = [name for name in names if name in os.environ]
    # Assert
    assert left == []


def test_a_key_exported_by_the_caller_is_dropped_before_the_tests():
    # Arrange
    env = {**os.environ, **dict.fromkeys(INVENTED, "fake-key-of-the-caller")}
    env["PYTHONPATH"] = str(ROOT / "src")
    one = f"{__file__}::test_no_invented_key_is_in_the_environment"
    # Act
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", one],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
    )
    # Assert
    assert (done.returncode, "1 passed" in done.stdout) == (0, True)
