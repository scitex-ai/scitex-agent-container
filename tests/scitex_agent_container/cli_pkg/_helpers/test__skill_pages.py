"""Skill pages are found by name, also after they got another number."""

from __future__ import annotations

from pathlib import Path

import pytest

from scitex_agent_container.cli_pkg._helpers._skill_pages import find_page

PAGES = [
    Path("01_installation.md"),
    Path("60_config-v3.md"),
    Path("20_notes.md"),
    Path("30_notes.md"),
    Path("SKILL.md"),
]


@pytest.mark.parametrize(
    "name, expected",
    [
        ("01_installation", "01_installation"),
        ("SKILL", "SKILL"),
        ("01_config-v3", "60_config-v3"),
        ("30_notes", "30_notes"),
    ],
)
def test_page_is_found(name, expected):
    # Arrange
    pages = PAGES
    # Act
    found = find_page(name, pages)
    # Assert
    assert found is not None and found.stem == expected


@pytest.mark.parametrize("name", ["config-v3", "10_notes", "01_", "../60_config-v3", ""])
def test_unclear_name_finds_nothing(name):
    # Arrange
    pages = PAGES
    # Act
    found = find_page(name, pages)
    # Assert
    assert found is None
