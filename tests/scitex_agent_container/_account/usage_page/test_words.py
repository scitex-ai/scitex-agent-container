"""Both languages say the same things."""

import re

import pytest

from scitex_agent_container._account.usage_page.words import WORDS


def _fields(words):
    return {
        key: set(re.findall(r"{(\w+)", value)) if isinstance(value, str) else len(value)
        for key, value in words.items()
        if key != "token_unit"
    }


def test_both_languages_have_the_same_words_and_fields():
    # Arrange
    english, japanese = WORDS["en"], WORDS["ja"]
    # Act
    fields = [_fields(english), _fields(japanese)]
    # Assert
    assert fields[0] == fields[1]


@pytest.mark.parametrize("group", ["errors", "legend", "plans"])
def test_both_languages_have_the_same_groups_of_words(group):
    # Arrange
    english, japanese = WORDS["en"], WORDS["ja"]
    # Act
    fields = [_fields(english[group]), _fields(japanese[group])]
    # Assert
    assert fields[0] == fields[1]
