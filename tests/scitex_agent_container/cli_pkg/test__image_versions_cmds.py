"""``sac image list-versions``, ``set-verdict`` and ``remove-ended-versions``."""

from __future__ import annotations

import json
import os
from datetime import date

import pytest
from click.testing import CliRunner

from scitex_agent_container.cli_pkg import _image_versions as versions
from scitex_agent_container.cli_pkg import image_group as ig

IMAGE = "scitex-workspace"
V1, V2, V3 = (f"2020-010{day}-220000" for day in range(1, 4))
LONG_AGO = date(2020, 1, 1)


@pytest.fixture
def folder(tmp_path):
    """V1 kept until 2020, V2 the last good one, V3 current."""
    saved, ig._CONTAINERS_DIR = ig._CONTAINERS_DIR, tmp_path
    path = tmp_path / IMAGE
    path.mkdir()
    for built, version in enumerate((V1, V2, V3), start=1):
        sif = path / f"{IMAGE}-{version}.sif"
        sif.write_bytes(b"image")
        os.utime(sif, (built, built))
        sif.with_suffix(".packages.json").write_text('{"sha256": "", "size_bytes": 5}')
        versions.add_built(path, IMAGE, version, LONG_AGO)
        versions.set_verdict(tmp_path, IMAGE, version, None, LONG_AGO)
    try:
        yield path
    finally:
        ig._CONTAINERS_DIR = saved


def _run(*arguments: str):
    return CliRunner().invoke(ig.image_group, arguments)


def _state(folder, version: str) -> str:
    listed = versions.load(folder, IMAGE)["versions"]
    return next(e["state"] for e in listed if e["version"] == version)


def test_json_is_the_list_itself(folder):
    # Arrange
    listed = json.loads((folder / "versions.json").read_text())
    # Act
    result = _run("list-versions", "--json")
    # Assert
    assert json.loads(result.output) == listed


def test_the_text_says_until_when_a_version_is_kept(folder):
    # Arrange
    arguments = ("list-versions",)
    # Act
    result = _run(*arguments)
    # Assert
    assert "kept until 2020-01-31" in result.output


def test_a_list_that_cannot_be_read_gives_status_1(folder):
    # Arrange
    (folder / "versions.json").write_text("no")
    # Act
    result = _run("list-versions")
    # Assert
    assert result.exit_code == 1


@pytest.mark.parametrize(
    "arguments",
    [[], ["--passed", "--failed", "no PDF"], ["--failed", " "]],
)
def test_one_clear_verdict_is_needed(folder, arguments):
    # Arrange
    command = ["set-verdict", V3, *arguments]
    # Act
    result = _run(*command)
    # Assert
    assert result.exit_code == 2


@pytest.mark.parametrize(
    ("arguments", "status"), [(["--passed"], 0), (["--failed", "no PDF"], 1)]
)
def test_a_second_verdict_must_be_the_same(folder, arguments, status):
    # Arrange
    command = ["set-verdict", V1, *arguments]
    # Act
    result = _run(*command)
    # Assert
    assert result.exit_code == status


def test_a_replaced_version_is_not_said_to_be_current(folder):
    # Arrange
    command = ["set-verdict", V1, "--passed"]
    # Act
    result = _run(*command)
    # Assert
    assert "already replaced" in result.output


def test_the_way_back_names_the_version_that_is_current_now(folder):
    # Arrange
    command = ["set-verdict", V3, "--failed", "no PDF"]
    # Act
    result = _run(*command)
    # Assert
    assert result.output == f"{V3} is failed\n{V2} is current\n"


@pytest.mark.parametrize(("arguments", "state"), [([], "kept"), (["--apply"], "ended")])
def test_only_apply_removes(folder, arguments, state):
    # Arrange
    command = """sh -c 'echo "{\\"count\\": 0}"'"""
    # Act
    _run("remove-ended-versions", "--in-use-command", command, *arguments)
    # Assert
    assert _state(folder, V1) == state


def test_no_answer_gives_status_1(folder):
    # Arrange
    command = "false"
    # Act
    result = _run("remove-ended-versions", "--in-use-command", command, "--apply")
    # Assert
    assert (result.exit_code, _state(folder, V1)) == (1, "kept")
