"""The stand-in hides a paste where the real programs hide it."""

from __future__ import annotations

import pytest

from scitex_agent_container._wake._stand_in import in_the_box


@pytest.mark.parametrize(
    "kind, pasted, shown",
    [
        ("claude", "one row", "one row"),
        ("claude", "two\nrows", "[Pasted text #1 +1 lines]"),
        ("codex", "two\nrows", "two\nrows"),
        ("codex", "x" * 1001, "[Pasted Content 1001 chars]"),
    ],
)
def test_what_the_box_shows_for_a_paste(kind, pasted, shown):
    # Arrange
    # Act
    box = in_the_box(kind, pasted, 1)
    # Assert
    assert box == shown
