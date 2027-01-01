#!/usr/bin/env python3
"""The parsed-spec cache holds whole definitions, secrets included."""

from __future__ import annotations

import os
import pickle
import stat
from pathlib import Path

import pytest

from scitex_agent_container.config import _spec_cache


@pytest.fixture
def cache(tmp_path: Path):
    """The path of a cache of its own; the module's memory is empty before and after."""
    before = os.environ.get("SCITEX_DIR")
    disabled = os.environ.pop("SAC_SPEC_CACHE_DISABLE", None)
    os.environ["SCITEX_DIR"] = str(tmp_path / "scitex")
    _spec_cache._MEM.clear()
    _spec_cache._DIRTY = False
    old_mask = os.umask(0o002)
    yield tmp_path / "scitex" / "agent-container" / "runtime" / "spec-parse-cache.pkl"
    os.umask(old_mask)
    _spec_cache._MEM.clear()
    _spec_cache._DIRTY = False
    os.environ.pop("SCITEX_DIR")
    if before is not None:
        os.environ["SCITEX_DIR"] = before
    if disabled is not None:
        os.environ["SAC_SPEC_CACHE_DISABLE"] = disabled


@pytest.fixture
def spec(tmp_path: Path) -> Path:
    path = tmp_path / "spec.yaml"
    path.write_text("name: invented\n", encoding="utf-8")
    return path


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_a_new_cache_is_readable_by_its_owner_only(cache: Path, spec: Path) -> None:
    # Arrange
    _spec_cache.put(spec, {"name": "invented"})
    # Act
    _spec_cache.flush()
    # Assert
    assert _mode(cache) == 0o600


def test_an_open_cache_of_an_older_version_is_thrown_away_when_read(
    cache: Path, spec: Path
) -> None:
    # Arrange
    _spec_cache.put(spec, {"name": "invented"})
    _spec_cache.flush()
    _spec_cache._MEM.clear()
    cache.chmod(0o664)
    # Act
    found = _spec_cache.get(spec)
    # Assert
    assert (found, cache.exists()) == (None, False)


@pytest.fixture
def left_over(cache: Path) -> Path:
    """What an older version leaves when it is stopped while it writes."""
    cache.parent.mkdir(parents=True)
    path = cache.with_suffix(".pkl.tmp")
    path.write_bytes(b"half of a definition")
    path.chmod(0o644)
    return path


def test_a_half_written_file_of_an_older_version_is_gone_after_a_read(
    left_over: Path, spec: Path
) -> None:
    # Arrange
    reader = _spec_cache.get
    # Act
    reader(spec)
    # Assert
    assert not left_over.exists()


@pytest.fixture
def stranger(tmp_path: Path) -> Path:
    """A file that has nothing to do with the cache."""
    path = tmp_path / "stranger"
    path.write_bytes(
        pickle.dumps({"v": _spec_cache._CACHE_VERSION, "entries": {}}, protocol=4)
    )
    path.chmod(0o644)
    return path


@pytest.mark.parametrize("name", ["spec-parse-cache.pkl", "spec-parse-cache.pkl.tmp"])
@pytest.mark.parametrize("link", [os.symlink, os.link])
def test_a_link_in_the_place_of_the_cache_leaves_its_target_as_it_is(
    cache: Path, spec: Path, stranger: Path, name: str, link
) -> None:
    # Arrange
    cache.parent.mkdir(parents=True)
    link(stranger, cache.parent / name)
    # Act
    _spec_cache.get(spec)
    # Assert
    assert _mode(stranger) == 0o644


@pytest.mark.parametrize("name", ["spec-parse-cache.pkl", "spec-parse-cache.pkl.tmp"])
def test_a_folder_in_the_place_of_the_cache_stays_and_no_file_stays_open(
    cache: Path, spec: Path, name: str
) -> None:
    # Arrange
    folder = cache.parent / name
    folder.mkdir(parents=True)
    folder.chmod(0o755)
    before = len(os.listdir("/proc/self/fd"))
    # Act
    _spec_cache.get(spec)
    # Assert
    assert (_mode(folder), len(os.listdir("/proc/self/fd"))) == (0o755, before)


def test_what_was_stored_is_read_back_by_the_next_process(
    cache: Path, spec: Path
) -> None:
    # Arrange
    _spec_cache.put(spec, {"name": "invented"})
    _spec_cache.flush()
    _spec_cache._MEM.clear()
    # Act
    found = _spec_cache.get(spec)
    # Assert
    assert found == {"name": "invented"}


def test_no_half_written_file_is_left_beside_the_cache(cache: Path, spec: Path) -> None:
    # Arrange
    _spec_cache.put(spec, {"name": "invented"})
    # Act
    _spec_cache.flush()
    # Assert
    assert [p.name for p in cache.parent.iterdir()] == [cache.name]


def test_a_value_that_cannot_be_stored_leaves_no_file(cache: Path, spec: Path) -> None:
    # Arrange
    _spec_cache.put(spec, {"name": lambda: None})
    # Act
    _spec_cache.flush()
    # Assert
    assert list(cache.parent.iterdir()) == []


def test_a_spec_edited_after_it_was_stored_is_a_miss(cache: Path, spec: Path) -> None:
    # Arrange
    _spec_cache.put(spec, {"name": "invented"})
    spec.write_text("name: invented-two\n", encoding="utf-8")
    # Act
    found = _spec_cache.get(spec)
    # Assert
    assert found is None
