"""Reading every file of an image: strange names, closed files, broken images."""

from __future__ import annotations

import shutil
import subprocess

import pytest

from scitex_agent_container.cli_pkg import _image_files as files

FILES = {
    "/plain": b"plain",
    "/a/with space": b"space",
    "/a/new\nline": b"newline",
    '/a/quote"back\\slash': b"quote",
    "/a/日本": b"name",
    "/a/empty": b"",
    "/a/closed": b"only root may read this",
    "/.singularity.d/env/90-environment.sh": b"export LANG=C",
    "/z": b"last",
}
needs_squashfs = pytest.mark.skipif(
    not (shutil.which("mksquashfs") and shutil.which("unsquashfs")),
    reason="squashfs-tools are not installed",
)


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "root"
    for name, content in FILES.items():
        path = root / name.lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    (root / "a" / "link").symlink_to("empty")
    (root / "a" / ".git").mkdir()
    return root


@pytest.fixture
def squashfs(folder, tmp_path):
    image = tmp_path / "image.sif"
    subprocess.run(
        ["mksquashfs", folder, image, "-quiet", "-no-progress", "-all-root"]
        + ["-p", "a/closed m 0000 0 0"],
        check=True,
        capture_output=True,
    )
    return image


def _contents(image) -> dict[str, bytes]:
    return {
        entry.path: b"".join(entry.chunks)
        for entry in files.read_image(image)
        if entry.chunks is not None and entry.path.startswith("/")
    }


def test_a_folder_is_read_completely(folder):
    # Arrange
    image = folder
    # Act
    contents = _contents(image)
    # Assert
    assert contents == FILES


@needs_squashfs
def test_an_image_file_is_read_completely(squashfs):
    # Arrange
    image = squashfs
    # Act
    contents = _contents(image)
    # Assert
    assert contents == FILES


@needs_squashfs
def test_files_that_were_not_looked_at_do_not_shift_the_rest(squashfs):
    # Arrange
    entries = files.read_image(squashfs)
    # Act
    last = [b"".join(entry.chunks) for entry in entries if entry.path == "/z"]
    # Assert
    assert last == [b"last"]


@needs_squashfs
def test_folders_are_reported(squashfs):
    # Arrange
    entries = files.read_image(squashfs)
    # Act
    folders = [entry.path for entry in entries if entry.chunks is None]
    # Assert
    assert folders == [
        "/",
        "/.singularity.d",
        "/.singularity.d/env",
        "/a",
        "/a/.git",
    ]


@needs_squashfs
def test_a_damaged_image_is_an_error(squashfs):
    # Arrange
    squashfs.write_bytes(squashfs.read_bytes()[:200])
    # Act
    call = pytest.raises(files.ImageUnreadable)
    # Assert
    with call:
        _contents(squashfs)


def test_a_file_that_is_no_image_is_an_error(tmp_path):
    # Arrange
    text = tmp_path / "notes.sif"
    text.write_text("no image")
    # Act
    call = pytest.raises(files.ImageUnreadable)
    # Assert
    with call:
        _contents(text)


def test_a_folder_with_a_closed_file_is_an_error(folder):
    # Arrange
    (folder / "plain").chmod(0)
    # Act
    call = pytest.raises(files.ImageUnreadable, match="/plain")
    # Assert
    with call:
        _contents(folder)
