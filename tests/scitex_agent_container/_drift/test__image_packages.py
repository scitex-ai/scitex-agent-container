"""Tests for finding images with old packages; plain functions stand in for
the image reader and PyPI."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scitex_agent_container._drift._image_packages import (
    ImageUnreadable,
    ImageUse,
    check_images,
    compare_package,
    family_names,
    images_by_name,
    images_of_agents,
    read_image_packages,
)
from scitex_agent_container._drift._pypi_latest import NoAnswer, Release


def _definition(image: str, def_file: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        apptainer=SimpleNamespace(image=image, def_file=def_file), image=""
    )


def _here(config) -> str:
    return ""


@pytest.fixture
def image(tmp_path: Path) -> Path:
    path = tmp_path / "my-image-2026-1224.sif"
    path.write_text("")
    return path


@pytest.mark.parametrize(
    ("installed", "answer", "state"),
    [
        ("0.9.0", Release("0.10.0"), "old"),
        ("0.10.0", Release("0.10.0"), "current"),
        ("0.11.0", Release("0.10.0"), "ahead"),
        ("0.10.0", NoAnswer("not on PyPI"), "unknown"),
        ("not-a-version", Release("0.10.0"), "unknown"),
    ],
)
def test_compared_package_gets_its_state(installed, answer, state) -> None:
    # Arrange
    name = "scitex-io"
    # Act
    row = compare_package(name, installed, answer)
    # Assert
    assert row.state == state


def test_two_agents_share_one_image(image: Path) -> None:
    # Arrange
    link = image.with_name("link.sif")
    link.symlink_to(image)
    definitions = [("a", _definition(str(image))), ("b", _definition(str(link)))]
    # Act
    uses = images_of_agents(definitions, pinned_elsewhere=_here)
    # Assert
    assert [(use.path, use.agents) for use in uses] == [(image, ["a", "b"])]


def test_image_of_another_host_is_not_taken_for_the_local_one(image: Path) -> None:
    # Arrange
    definitions = [("a", _definition(str(image)))]
    # Act
    uses = images_of_agents(definitions, pinned_elsewhere=lambda config: "host-b")
    # Assert
    assert (uses[0].path, "host-b" in uses[0].problem) == (None, True)


@pytest.mark.parametrize(
    "definition",
    [
        _definition("/nowhere/x.sif"),
        _definition("someone/image:latest"),
        _definition("", def_file="/recipes/x.def"),
        _definition(""),
    ],
)
def test_image_without_a_local_file_has_a_problem(definition) -> None:
    # Arrange
    definitions = [("a", definition)]
    # Act
    uses = images_of_agents(definitions, pinned_elsewhere=_here)
    # Assert
    assert uses[0].path is None and uses[0].problem


def test_named_image_keeps_its_agents(image: Path) -> None:
    # Arrange
    known = [ImageUse(str(image), image, agents=["a", "b"])]
    # Act
    uses = images_by_name([str(image)], known)
    # Assert
    assert uses[0].agents == ["a", "b"]


def test_word_that_is_no_image_is_refused() -> None:
    # Arrange
    word = "bogus-layer"
    # Act
    refused = pytest.raises(ValueError, match="neither an image file nor a layer")
    # Assert
    with refused:
        images_by_name([word], [])


def test_only_family_packages_are_compared(image: Path) -> None:
    # Arrange
    installed = {"numpy": "1.0", "scitex-io": "1.0", "figrecipe": "1.0"}
    asked: list[str] = []

    def latest_of(names):
        asked.extend(names)
        return {name: Release("1.0") for name in names}

    # Act
    check_images(
        [ImageUse(str(image), image)],
        read_packages=lambda path: installed,
        latest_of=latest_of,
        family={"figrecipe"},
    )
    # Assert
    assert sorted(asked) == ["figrecipe", "scitex-io"]


def test_package_of_two_images_is_asked_once(image: Path) -> None:
    # Arrange
    calls: list[list[str]] = []

    def latest_of(names):
        calls.append(sorted(names))
        return {name: Release("1.0") for name in names}

    uses = [ImageUse("one", image), ImageUse("two", image)]
    # Act
    check_images(
        uses,
        read_packages=lambda path: {"scitex-io": "1.0"},
        latest_of=latest_of,
        family=(),
    )
    # Assert
    assert calls == [["scitex-io"]]


def test_unreadable_image_says_why(image: Path) -> None:
    # Arrange
    def read_packages(path):
        raise ImageUnreadable("no fuse here")

    # Act
    reports = check_images(
        [ImageUse(str(image), image)], read_packages=read_packages, family=()
    )
    # Assert
    assert (reports[0].state, reports[0].reason) == ("unreadable", "no fuse here")


def test_image_without_family_packages_is_not_current(image: Path) -> None:
    # Arrange
    uses = [ImageUse(str(image), image)]
    # Act
    reports = check_images(uses, read_packages=lambda path: {"numpy": "1"}, family=())
    # Assert
    assert reports[0].state == "unreadable"


def test_registry_names_figrecipe_as_family() -> None:
    # Arrange
    name = "figrecipe"
    # Act
    names = family_names()
    # Assert
    assert name in names


def _install_apptainer(tmp_path: Path, env, body: str) -> None:
    """A real program named ``apptainer`` at the front of PATH."""
    program = tmp_path / "bin" / "apptainer"
    program.parent.mkdir()
    program.write_text(f"#!{sys.executable}\nimport os, sys\n{body}\n")
    program.chmod(0o755)
    env.set("PATH", f"{program.parent}{os.pathsep}{os.environ.get('PATH', '')}")


def test_reader_runs_the_question_in_the_image(
    tmp_path: Path, image: Path, env_save_restore
) -> None:
    # Arrange — run what follows "exec IMAGE PYTHON" with this Python.
    body = f"os.execv({sys.executable!r}, [{sys.executable!r}, *sys.argv[4:]])"
    _install_apptainer(tmp_path, env_save_restore, body)
    # Act
    packages = read_image_packages(image)
    # Assert
    assert packages["pytest"] == pytest.__version__


def test_reader_reports_the_message_of_apptainer(
    tmp_path: Path, image: Path, env_save_restore
) -> None:
    # Arrange
    body = "sys.stderr.write('FATAL: fuse: device not found\\n'); sys.exit(255)"
    _install_apptainer(tmp_path, env_save_restore, body)
    # Act
    refused = pytest.raises(ImageUnreadable, match="255: FATAL: fuse")
    # Assert
    with refused:
        read_image_packages(image)
