"""Both languages say the same things."""

from __future__ import annotations

import re

import pytest

from scitex_agent_container._activity._words import WORDS


def _fields(words: dict) -> dict:
    return {k: re.findall(r"{(\w+)", v) if isinstance(v, str) else 0 for k, v in words.items()}


def test_both_languages_have_the_same_words_and_fields():
    # Arrange
    english, japanese = WORDS["en"], WORDS["ja"]
    # Act
    fields = [_fields(english), _fields(japanese)]
    # Assert
    assert fields[0] == fields[1]


@pytest.mark.parametrize("group", ["states", "terms"])
def test_both_languages_have_the_same_groups_of_words(group):
    # Arrange
    english, japanese = WORDS["en"], WORDS["ja"]
    # Act
    keys = [set(english[group]), set(japanese[group])]
    # Assert
    assert keys[0] == keys[1]
