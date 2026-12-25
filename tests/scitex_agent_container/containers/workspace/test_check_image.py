"""The check that stops a Workspace image which is not what was promised."""

from __future__ import annotations

import importlib.util
from email.message import Message
from pathlib import Path

import pytest

import scitex_agent_container

FOLDER = Path(scitex_agent_container.__file__).parent / "containers" / "workspace"
SPEC = importlib.util.spec_from_file_location("check_image", FOLDER / "check_image.py")
check_image = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_image)


class Installed:
    """An installed package as importlib.metadata shows it."""

    def __init__(self, name: str, version: str, *requires: str) -> None:
        self.metadata = Message()
        self.metadata["Name"] = name
        self.version = version
        self.requires = list(requires)


def _names(file: str) -> list[str]:
    return check_image.entries((FOLDER / file).read_text(encoding="utf-8"))


def test_comments_are_not_entries():
    # Arrange
    text = "# title\n\nnewb  # a reason\nscipy>=1\n"
    # Act
    entries = check_image.entries(text)
    # Assert
    assert entries == ["newb", "scipy>=1"]


@pytest.mark.parametrize(
    ("version", "problems"),
    [
        ("1.5.0", []),
        ("1.4.2", ["scitex-stats>=1.5.0: installed is 1.4.2"]),
    ],
)
def test_statistics_with_wrong_numbers_are_refused(version, problems):
    # Arrange
    needed = [line for line in _names("requirements.txt") if "stats>" in line]
    # Act
    found = check_image.too_old(needed, {"scitex-stats": version})
    # Assert
    assert found == problems


def test_a_package_that_is_missing_is_a_problem():
    # Arrange
    needed = ["figrecipe[mcp]>=0.57.0"]
    # Act
    found = check_image.too_old(needed, {})
    # Assert
    assert found == ["figrecipe[mcp]>=0.57.0: installed is nothing"]


@pytest.mark.parametrize(
    "name", ["scitex-agent-container", "claude-agent-sdk", "openai-codex", "newb"]
)
def test_an_agent_package_is_refused(name):
    # Arrange
    left_out = _names("left-out.txt")
    # Act
    found = check_image.not_left_out(left_out, {name: "1.0"})
    # Assert
    assert found == [f"{name} 1.0 must not be in this image"]


def test_an_agent_program_is_refused():
    # Arrange
    there = {"codex": "/usr/local/bin/codex"}
    # Act
    found = check_image.agent_commands(there.get)
    # Assert
    assert found == ["agent program codex at /usr/local/bin/codex"]


@pytest.mark.parametrize(
    ("requirement", "problems"),
    [
        ("newb>=1", []),
        ("tomli; python_version < '3'", []),
        ("scipy>=2", ["mine needs scipy>=2: installed is 1.14"]),
        ("absent", ["mine needs absent: installed is nothing"]),
    ],
)
def test_only_dependencies_left_out_on_purpose_may_be_missing(requirement, problems):
    # Arrange
    there = [Installed("mine", "1", requirement), Installed("SciPy", "1.14")]
    installed = check_image.installed_versions(lambda: there)
    # Act
    found = check_image.unmet_dependencies(["newb"], installed, lambda: there)
    # Assert
    assert found == problems


def test_no_requirement_is_also_left_out():
    # Arrange
    needed = {line.split("[")[0].split(">")[0] for line in _names("requirements.txt")}
    # Act
    both = needed & set(_names("left-out.txt"))
    # Assert
    assert both == set()
