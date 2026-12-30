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


SEEN_BY_A_CHILD = "cat ~/invented-login; ls -A ~; echo $SSH_AUTH_SOCK$GNUPGHOME$NETRC"


def test_a_child_finds_an_empty_home_and_no_key_agent():
    """Alone it proves little; the run below starts it as a caller who has both."""
    # Arrange
    command = ["sh", "-c", SEEN_BY_A_CHILD]
    # Act
    seen = subprocess.run(command, capture_output=True, text=True).stdout.strip()
    # Assert
    assert seen == ""


def test_the_callers_home_and_key_agent_are_out_of_reach_of_a_child(tmp_path):
    # Arrange
    (tmp_path / "invented-login").write_text("fake login of the caller")
    env = {**os.environ, "HOME": str(tmp_path), "PYTHONPATH": str(ROOT / "src")}
    env |= dict.fromkeys(("SSH_AUTH_SOCK", "GNUPGHOME", "NETRC"), str(tmp_path / "x"))
    before = subprocess.run(
        ["sh", "-c", SEEN_BY_A_CHILD], capture_output=True, text=True, env=env
    )
    one = f"{__file__}::test_a_child_finds_an_empty_home_and_no_key_agent"
    # Act
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", one],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
    )
    # Assert: the caller's own child sees the login, the suite's child does not
    assert ("fake login" in before.stdout, done.returncode) == (True, 0), done.stdout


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
