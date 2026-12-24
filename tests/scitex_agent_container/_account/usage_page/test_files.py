"""Vendor times, and files replaced in one step."""

import pytest

from scitex_agent_container._account.usage_page.files import epoch, iso, write_file


@pytest.mark.parametrize("value", [0, "1970-01-01T00:00:00Z", "1970-01-01T09:00:00+09:00"])
def test_every_spelling_of_a_time_gives_seconds(value):
    # Arrange
    spelled = value
    # Act
    seconds = epoch(spelled)
    # Assert
    assert seconds == 0


@pytest.mark.parametrize("value", [None, "", "soon", True, "2026-01-01"])
def test_a_time_that_cannot_be_read_is_unknown(value):
    # Arrange
    spelled = value
    # Act
    seconds = epoch(spelled)
    # Assert
    assert seconds is None


def test_seconds_survive_the_way_through_text():
    # Arrange
    seconds = 1772625600.0
    # Act
    back = epoch(iso(seconds))
    # Assert
    assert back == seconds


def test_writing_leaves_no_second_file(tmp_path):
    # Arrange
    path = tmp_path / "page.html"
    path.write_text("old")
    # Act
    write_file(path, "new")
    # Assert
    assert {p.name: p.read_text() for p in tmp_path.iterdir()} == {"page.html": "new"}
