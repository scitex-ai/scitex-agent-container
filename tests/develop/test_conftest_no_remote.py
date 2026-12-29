"""No test of this suite can open a session on another machine."""

import shutil
import subprocess

import pytest


@pytest.mark.parametrize("program", ["ssh", "scp", "sftp", "sbatch", "srun"])
def test_remote_program_is_refused(program, no_test_reaches_another_machine):
    # Arrange
    calls = no_test_reaches_another_machine
    # Act
    done = subprocess.run([program, "nowhere.invalid"], capture_output=True)
    calls.unlink(missing_ok=True)
    # Assert
    assert done.returncode == 255


def test_the_refused_call_is_noted(no_test_reaches_another_machine):
    # Arrange
    calls = no_test_reaches_another_machine
    # Act
    subprocess.run(["ssh", "nowhere.invalid", "true"], capture_output=True)
    noted = calls.read_text()
    calls.unlink()
    # Assert
    assert noted == "ssh nowhere.invalid true\n"


@pytest.mark.skipif(shutil.which("rsync") is None, reason="no rsync here")
def test_rsync_to_another_machine_meets_the_stand_in(
    no_test_reaches_another_machine, tmp_path
):
    # Arrange
    calls = no_test_reaches_another_machine
    # Act
    subprocess.run(["rsync", str(tmp_path), "nowhere.invalid:x"], capture_output=True)
    noted = calls.read_text() if calls.exists() else ""
    calls.unlink(missing_ok=True)
    # Assert
    assert noted.startswith("ssh ")
