"""What sac says when the service refuses to continue a conversation."""

from __future__ import annotations

import pytest

from scitex_agent_container._history import explain_refusal

MESSAGE = (
    "Persisted response contains hosted-tool, compaction, or unverifiable hidden "
    "reasoning state that Rustponses cannot replay."
)


@pytest.mark.parametrize("detail", [MESSAGE, "400 unsupported_persisted_item_context"])
def test_a_refused_conversation_names_the_way_out(detail: str):
    # Arrange
    way_out = "sac agents restart lamp --fresh"
    # Act
    told = explain_refusal(detail, "lamp")
    # Assert
    assert way_out in told


def test_the_words_of_the_service_are_kept():
    # Arrange
    detail = MESSAGE
    # Act
    told = explain_refusal(detail, "lamp")
    # Assert
    assert told.endswith(detail)


def test_another_error_is_left_as_it_is():
    # Arrange
    detail = "stream disconnected"
    # Act
    told = explain_refusal(detail, "lamp")
    # Assert
    assert told == detail
