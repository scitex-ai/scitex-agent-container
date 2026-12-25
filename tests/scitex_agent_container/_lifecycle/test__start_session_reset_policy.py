import pytest

from scitex_agent_container._lifecycle._start import _should_clear_persisted_session


@pytest.mark.parametrize(
    ("session", "dry_run", "expected"),
    [
        ("fresh", False, True),
        ("new-session", False, True),
        ("fresh", True, False),
        ("continue", False, False),
        ("resume", False, False),
        (None, False, False),
    ],
)
def test_only_a_real_fresh_start_clears_the_conversation(session, dry_run, expected):
    # Arrange
    mode = session
    # Act
    clear = _should_clear_persisted_session(session=mode, dry_run=dry_run)
    # Assert
    assert clear is expected
