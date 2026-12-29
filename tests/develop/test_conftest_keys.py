"""The suite runs without the keys of the person who starts it."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from scitex_agent_container.runtimes._operator_secret_env import operator_secret_env

ROOT = Path(__file__).resolve().parents[2]


def test_no_key_is_reachable_from_a_test():
    # Arrange
    reachable = operator_secret_env(full=True)
    # Act: names only, pytest prints what it compares
    names = sorted(reachable)
    # Assert
    assert names == []


def test_a_key_exported_by_the_caller_is_dropped_before_the_tests():
    # Arrange
    env = {**os.environ, "BRAVE_API_KEY": "fake-key-of-the-caller"}
    env["PYTHONPATH"] = str(ROOT / "src")
    env.pop("SAC_SECRETS_ENVRC", None)
    one = f"{__file__}::test_no_key_is_reachable_from_a_test"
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
