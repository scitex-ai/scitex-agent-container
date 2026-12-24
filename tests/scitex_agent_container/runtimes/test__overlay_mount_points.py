"""A mount below a folder the agent created gets its place in the overlay."""

from __future__ import annotations

from pathlib import Path

import pytest

from scitex_agent_container.runtimes._overlay_mount_points import prepare_mount_points


@pytest.fixture
def overlay(tmp_path: Path) -> Path:
    """An overlay in which the agent once created ``/home/me``."""
    home = tmp_path / "overlay/upper/home/me"
    home.mkdir(parents=True)
    (home / ".wh..wh..opq").touch()
    return tmp_path / "overlay"


@pytest.fixture
def login(tmp_path: Path) -> Path:
    folder = tmp_path / "login"
    folder.mkdir()
    (folder / "auth.json").write_text("{}")
    return folder


def _argv(overlay: Path, bind: str) -> list[str]:
    return ["apptainer", "exec", "--overlay", str(overlay), "--bind", bind, "x.sif"]


def test_a_folder_gets_a_folder(overlay: Path, login: Path):
    # Arrange
    argv = _argv(overlay, f"{login}:/home/me/accounts/one")
    # Act
    prepare_mount_points(argv)
    # Assert
    assert (overlay / "upper/home/me/accounts/one").is_dir()


def test_a_file_gets_an_empty_file(overlay: Path, login: Path):
    # Arrange
    argv = _argv(overlay, f"{login}/auth.json:/home/me/x/auth.json:ro")
    # Act
    prepare_mount_points(argv)
    # Assert
    assert (overlay / "upper/home/me/x/auth.json").read_bytes() == b""


def test_a_bind_without_a_target_is_mounted_at_its_own_path(overlay: Path, login: Path):
    # Arrange
    parent = overlay / "upper" / login.parent.relative_to("/")
    parent.mkdir(parents=True)
    (parent / ".wh..wh..opq").touch()
    # Act
    created = prepare_mount_points(_argv(overlay, str(login)))
    # Assert
    assert created == [parent / "login"]


def test_the_joined_spelling_is_read_too(overlay: Path, login: Path):
    # Arrange
    argv = ["apptainer", f"--overlay={overlay}", f"--bind={login}:/home/me/one"]
    # Act
    prepare_mount_points(argv)
    # Assert
    assert (overlay / "upper/home/me/one").is_dir()


@pytest.mark.parametrize(
    "target",
    [
        pytest.param("/srv/one", id="nothing-of-it-in-the-overlay"),
        pytest.param("/home/other/one", id="next-to-the-opaque-folder"),
        pytest.param("/home/me", id="the-folder-itself"),
        pytest.param("/home/me/../../etc/one", id="a-path-with-dots"),
    ],
)
def test_other_mounts_are_left_to_apptainer(overlay: Path, login: Path, target: str):
    # Arrange
    argv = _argv(overlay, f"{login}:{target}")
    # Act
    created = prepare_mount_points(argv)
    # Assert
    assert created == []


def test_a_second_start_creates_nothing_more(overlay: Path, login: Path):
    # Arrange
    argv = _argv(overlay, f"{login}:/home/me/accounts/one")
    prepare_mount_points(argv)
    # Act
    created = prepare_mount_points(argv)
    # Assert
    assert created == []
