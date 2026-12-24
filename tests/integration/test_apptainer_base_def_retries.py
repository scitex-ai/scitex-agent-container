"""A dropped connection must not throw away a whole image build."""

import re
import subprocess
from pathlib import Path

import pytest

CONTAINERS = (
    Path(__file__).resolve().parents[2] / "src/scitex_agent_container/containers"
)
RECIPE = CONTAINERS / "apptainer-base.def"
DOWNLOADS = CONTAINERS / "parts" / "downloads.sh"


def _run_with_recipe_function(tmp_path: Path, failures: int) -> tuple[int, int]:
    """Run a command that fails ``failures`` times; return (exit code, calls)."""
    function = re.search(
        r"^try_again\(\) \{\n.*?^\}\n", DOWNLOADS.read_text(), re.M | re.S
    ).group(0)
    calls = tmp_path / "calls"
    command = tmp_path / "download"
    command.write_text(
        f"#!/bin/sh\necho x >> {calls}\n[ $(wc -l < {calls}) -gt {failures} ]\n"
    )
    command.chmod(0o755)
    done = subprocess.run(
        ["/bin/sh", "-c", f"set -e\nSAC_RETRY_WAIT=0\n{function}\ntry_again {command}"],
        capture_output=True,
        timeout=30,
    )
    return done.returncode, len(calls.read_text().splitlines())


def test_a_download_that_fails_twice_is_tried_until_it_works(tmp_path):
    # Arrange
    failures = 2
    # Act
    outcome = _run_with_recipe_function(tmp_path, failures)
    # Assert
    assert outcome == (0, 3)


def test_a_download_that_never_works_still_stops_the_build(tmp_path):
    # Arrange
    failures = 99
    # Act
    outcome = _run_with_recipe_function(tmp_path, failures)
    # Assert
    assert outcome == (1, 5)


@pytest.mark.parametrize("name", ["apptainer-base.def", "apptainer-workspace.def"])
def test_the_recipe_uses_the_shared_function(name):
    # Arrange
    lines = (CONTAINERS / name).read_text().splitlines()
    # Act
    sourced = [line for line in lines if line.strip().startswith(". ")]
    # Assert
    assert [line.rstrip('"').rsplit("/", 1)[-1] for line in sourced] == ["downloads.sh"]


def test_every_cargo_download_is_tried_again():
    # Arrange
    lines = [line.strip() for line in RECIPE.read_text().splitlines()]
    # Act
    bare = [
        line for line in lines if re.match(r"cargo (install|binstall)\b", line)
    ]
    # Assert
    assert bare == []
