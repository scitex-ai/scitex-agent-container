"""The converter is installed only when both checksums are the pinned ones."""

from __future__ import annotations

import hashlib
import io
import tarfile
from pathlib import Path

import pytest

from scitex_agent_container._history import HistoryError, install_converter

PROGRAM = b"#!/bin/sh\necho converted\n"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_release(path: Path) -> None:
    with tarfile.open(path, "w:gz") as files:
        member = tarfile.TarInfo("txcript-x86_64/txcript")
        member.size = len(PROGRAM)
        files.addfile(member, io.BytesIO(PROGRAM))


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    path = tmp_path / "release.tar.gz"
    _write_release(path)
    return path


def test_the_program_is_installed(archive: Path, tmp_path: Path):
    # Arrange
    target = tmp_path / "bin/txcript"
    # Act
    install_converter(
        target,
        url=archive.as_uri(),
        archive_sha256=_sha(archive.read_bytes()),
        sha256=_sha(PROGRAM),
    )
    # Assert
    assert target.read_bytes() == PROGRAM


def test_the_program_can_be_run(archive: Path, tmp_path: Path):
    # Arrange
    target = tmp_path / "bin/txcript"
    # Act
    install_converter(
        target,
        url=archive.as_uri(),
        archive_sha256=_sha(archive.read_bytes()),
        sha256=_sha(PROGRAM),
    )
    # Assert
    assert target.stat().st_mode & 0o777 == 0o755


def test_another_archive_is_refused(archive: Path, tmp_path: Path):
    # Arrange
    target = tmp_path / "bin/txcript"
    # Act
    refusal = pytest.raises(HistoryError, match="not the pinned release")
    # Assert
    with refusal:
        install_converter(
            target,
            url=archive.as_uri(),
            archive_sha256="0" * 64,
            sha256=_sha(PROGRAM),
        )


def test_another_program_in_the_archive_is_refused(archive: Path, tmp_path: Path):
    # Arrange
    target = tmp_path / "bin/txcript"
    # Act
    refusal = pytest.raises(HistoryError, match="expected 0000")
    # Assert
    with refusal:
        install_converter(
            target,
            url=archive.as_uri(),
            archive_sha256=_sha(archive.read_bytes()),
            sha256="0" * 64,
        )


def test_the_installed_release_is_not_fetched_again(tmp_path: Path):
    # Arrange
    target = tmp_path / "txcript"
    target.write_bytes(PROGRAM)
    absent = (tmp_path / "absent.tar.gz").as_uri()
    # Act
    path = install_converter(target, url=absent, sha256=_sha(PROGRAM))
    # Assert
    assert path == target
