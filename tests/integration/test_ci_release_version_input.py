"""The release workflow treats the typed version as data, never as shell text.

GitHub pastes ``${{ ... }}`` into a ``run`` script before bash reads it. The test
does the same paste, then runs the real "Resolve version" step with bash.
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


def _resolve(tmp_path: Path, *, event: str, typed: str = "", ref: str = ""):
    """Run the step; return (exit code, step output, files it left behind)."""
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["build"]["steps"]
    step = next(item for item in steps if item.get("id") == "ver")

    def paste(text: str) -> str:
        return text.replace("${{ github.event_name }}", event).replace(
            "${{ inputs.version }}", typed
        )

    output = tmp_path / "output"
    output.touch()
    work = tmp_path / "work"
    work.mkdir()
    env = {key: paste(value) for key, value in step.get("env", {}).items()}
    result = subprocess.run(
        ["bash", "-e", "-c", paste(step["run"])],
        cwd=work,
        env={
            "PATH": os.environ["PATH"],
            "GITHUB_OUTPUT": str(output),
            "GITHUB_REF": ref,
            **env,
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result.returncode, output.read_text(), os.listdir(work)


def test_typed_shell_text_is_not_run(tmp_path):
    # Arrange
    typed = 'v1.2.3"; touch injected; "'
    # Act
    _code, _output, files = _resolve(tmp_path, event="workflow_dispatch", typed=typed)
    # Assert
    assert files == []


@pytest.mark.parametrize(
    "typed", ["", "1.2.3", "v1.2", "v1.2.3rc1", "v01.2.3", "v1.2.3\nversion=v9.9.9"]
)
def test_typed_text_that_is_no_release_tag_is_refused(tmp_path, typed):
    # Arrange
    event = "workflow_dispatch"
    # Act
    code, output, _files = _resolve(tmp_path, event=event, typed=typed)
    # Assert
    assert (code != 0, output) == (True, "")


def test_typed_release_tag_is_accepted(tmp_path):
    # Arrange
    typed = "v0.48.0"
    # Act
    code, output, _files = _resolve(tmp_path, event="workflow_dispatch", typed=typed)
    # Assert
    assert (code, output) == (0, "version=v0.48.0\n")


def test_pushed_release_tag_is_accepted(tmp_path):
    # Arrange
    ref = "refs/tags/v0.48.0"
    # Act
    code, output, _files = _resolve(tmp_path, event="push", ref=ref)
    # Assert
    assert (code, output) == (0, "version=v0.48.0\n")
