"""No test of this suite can open a session on another machine."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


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


def run_file(file, *options):
    """Run one file in a pytest of its own, with this suite's conftest."""
    ours = ["-p", "tests.conftest", "-c", str(ROOT / "pyproject.toml"), *options]
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *ours, file],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": f"{ROOT / 'src'}{os.pathsep}{ROOT}"},
        cwd=ROOT,
    )


CALL = "subprocess.run(['ssh', 'nowhere.invalid'], capture_output=True)"


@pytest.mark.parametrize("options", [(), ("-n", "2")], ids=["alone", "with-workers"])
@pytest.mark.parametrize("scope", ["module", "session"])
def test_a_call_after_the_last_test_fails_the_run(tmp_path, scope, options):
    # Arrange: the only call is in the teardown, every test passes
    file = tmp_path / "test_calls.py"
    file.write_text(
        "import pytest, subprocess\n"
        f"@pytest.fixture(scope='{scope}')\n"
        f"def wide():\n    yield\n    {CALL}\n"
        "def test_one(wide): pass\n"
    )
    # Act
    done = run_file(file, *options)
    told = "after the last test, something reached for another machine: ssh nowhere"
    # Assert
    assert (done.returncode, "1 passed" in done.stdout, told in done.stdout) == (
        1,
        True,
        True,
    ), done.stdout + done.stderr


@pytest.mark.parametrize("options", [(), ("-n", "2")], ids=["alone", "with-workers"])
def test_a_quiet_teardown_leaves_the_run_green(tmp_path, options):
    # Arrange
    file = tmp_path / "test_calls.py"
    file.write_text(
        "import pytest\n@pytest.fixture(scope='session')\ndef wide(): yield\n"
        "def test_one(wide): pass\n"
    )
    # Act
    done = run_file(file, *options)
    # Assert
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize(
    ("module", "status"),
    [
        ("{call}\ndef test_one(): pass\n", 2),
        ("{call}\npytestmark = pytest.mark.skip\ndef test_one(): pass\n", 2),
        (
            "@pytest.fixture(scope='module')\ndef wide(): {call}\n"
            "def test_one(wide): pass\n",
            1,
        ),
    ],
    ids=["import", "import-of-a-skipped-module", "module-fixture"],
)
def test_a_call_before_the_first_test_fails_the_run(tmp_path, module, status):
    # Arrange
    file = tmp_path / "test_calls.py"
    file.write_text(f"import pytest, subprocess\n{module.format(call=CALL)}")
    # Act
    done = run_file(file)
    told = "another machine: ssh nowhere.invalid" in done.stdout
    # Assert
    assert (done.returncode, told) == (status, True), done.stdout + done.stderr
