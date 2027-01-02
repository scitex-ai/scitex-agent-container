"""The release workflow treats the typed tag as data, never as shell text.

GitHub pastes ``${{ ... }}`` into a ``run`` script before bash reads it. So no
script may hold one, and the step that checks the form of the tag gets it from
the environment. The test runs that step with bash.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOW = (
    Path(__file__).resolve().parents[2]
    / ".github/workflows/pypi-publish-and-github-release-on-tag.yml"
)
JOBS = yaml.safe_load(WORKFLOW.read_text())["jobs"]


def _check_form(tmp_path: Path, tag: str) -> tuple[int, list[str]]:
    """Run the first step of ``prove``: its exit code, files it left behind."""
    result = subprocess.run(
        ["bash", "-e", "-c", JOBS["prove"]["steps"][0]["run"]],
        cwd=tmp_path,
        env={"PATH": os.environ["PATH"], "TAG": tag},
        capture_output=True,
        timeout=30,
    )
    return result.returncode, os.listdir(tmp_path)


def test_no_script_has_a_value_pasted_into_it():
    # Arrange
    steps = [(name, step) for name, job in JOBS.items() for step in job["steps"]]
    # Act
    pasted = [name for name, step in steps if "${{" in step.get("run", "")]
    # Assert
    assert pasted == []


def test_typed_shell_text_is_not_run(tmp_path):
    # Arrange
    typed = 'v1.2.3"; touch injected; "'
    # Act
    _code, files = _check_form(tmp_path, typed)
    # Assert
    assert files == []


@pytest.mark.parametrize(
    "typed", ["", "1.2.3", "v1.2", "v1.2.3-x", "v1.2.3\nversion=v9.9.9"]
)
def test_typed_text_that_is_no_release_tag_is_refused(tmp_path, typed):
    # Arrange
    folder = tmp_path
    # Act
    code, _files = _check_form(folder, typed)
    # Assert
    assert code != 0


@pytest.mark.parametrize("tag", ["v0.49.0", "v0.49.0rc1"])
def test_release_tag_is_accepted(tmp_path, tag):
    # Arrange
    folder = tmp_path
    # Act
    code, _files = _check_form(folder, tag)
    # Assert
    assert code == 0
