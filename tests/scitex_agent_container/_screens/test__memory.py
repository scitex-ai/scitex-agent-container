"""The small file that remembers what the last looks saw."""

from __future__ import annotations

import pytest

from scitex_agent_container._screens._memory import (
    Record,
    load,
    memory_path,
    only_one,
    save,
)


def test_a_record_comes_back_as_it_was(tmp_path):
    # Arrange
    records = {"alpha": Record(kind="limit-menu", since=5.0, open="limit-menu")}
    # Act
    save(tmp_path / "deep" / "memory.json", records, {})
    # Assert
    assert load(tmp_path / "deep" / "memory.json") == records


@pytest.mark.parametrize(
    "damaged",
    [
        b"",
        b"{",
        b"[]",
        b"\xff\xfe",
        b'{"alpha": {}}',
        b'{"sessions": {"alpha": 5}}',
        b'{"sessions": {"alpha": {"since": "yesterday"}}}',
        b'{"sessions": {"alpha": {"since": NaN}}}',
        b'{"sessions": {"alpha": {"asked_at": ["noon"]}}}',
    ],
)
def test_a_damaged_file_means_a_new_start(tmp_path, damaged):
    # Arrange
    path = tmp_path / "memory.json"
    path.write_bytes(damaged)
    # Act
    records = load(path)
    # Assert
    assert records == {}


def test_a_field_of_another_version_does_not_cost_the_memory(tmp_path):
    # Arrange
    path = tmp_path / "memory.json"
    alpha = '{"told_at": 5.0, "from_the_future": [1]}'
    path.write_text(f'{{"sessions": {{"alpha": {alpha}, "beta": {{"nudges": 2}}}}}}')
    # Act
    records = load(path)
    # Assert
    assert records == {"alpha": Record(told_at=5.0), "beta": Record(nudges=2)}


def test_a_second_run_at_the_same_time_is_told_so(tmp_path):
    # Arrange
    path = tmp_path / "memory.json"
    # Act
    with only_one(path), only_one(path) as second:
        pass
    # Assert
    assert second is False


def test_every_tmux_server_has_its_own_file():
    # Arrange
    names = (None, "other")
    # Act
    paths = {memory_path(name) for name in names}
    # Assert
    assert len(paths) == 2
