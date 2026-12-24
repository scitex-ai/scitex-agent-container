"""Fetch the pinned converter release.

The archive is checked before it is opened, and the program before it is
written, so a changed release never reaches the disk as something to run.
"""

from __future__ import annotations

import hashlib
import io
import os
import platform
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from ._convert import (
    CONVERTER_SHA256,
    CONVERTER_VERSION,
    HistoryError,
    check_converter,
    default_converter,
)

__all__ = ["install_converter"]

ARCHIVE_URL = (
    "https://github.com/skillsynchq/txcript/releases/download/"
    f"v{CONVERTER_VERSION}/txcript-x86_64-unknown-linux-gnu.tar.gz"
)
ARCHIVE_SHA256 = "b6183c80a3ef113b46d719c6b61c34d625d8b5d94345a2b62da2a440755cd7fd"
_PROGRAM = "txcript"


def _program(archive: bytes) -> bytes:
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as files:
        for member in files:
            if member.isfile() and Path(member.name).name == _PROGRAM:
                stream = files.extractfile(member)
                if stream is not None:
                    return stream.read()
    raise HistoryError(f"the archive holds no {_PROGRAM}")


def install_converter(
    path: Path | None = None,
    *,
    url: str = ARCHIVE_URL,
    archive_sha256: str = ARCHIVE_SHA256,
    sha256: str = CONVERTER_SHA256,
) -> Path:
    """Put the pinned converter at ``path`` and return it.

    A file that is already the pinned release is kept.
    """
    path = path or default_converter()
    try:
        return check_converter(path, sha256)
    except HistoryError:  # stx-allow: fallback (reason: missing or another release, which is what this function repairs)
        pass
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise HistoryError(
            f"the pinned {_PROGRAM} {CONVERTER_VERSION} is for Linux on x86_64 only"
        )
    with urllib.request.urlopen(url, timeout=60) as response:
        archive = response.read()
    found = hashlib.sha256(archive).hexdigest()
    if found != archive_sha256:
        raise HistoryError(
            f"{url} is not the pinned release: its sha256 is {found}, "
            f"expected {archive_sha256}"
        )
    program = _program(archive)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{_PROGRAM}-")
    draft = Path(name)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(program)
        draft.chmod(0o755)
        check_converter(draft, sha256)
        draft.replace(path)
    finally:
        draft.unlink(missing_ok=True)
    return path
