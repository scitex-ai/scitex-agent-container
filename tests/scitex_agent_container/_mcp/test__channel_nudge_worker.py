"""The nudge worker must report whether the operator was really told."""

from __future__ import annotations

from scitex_agent_container._mcp._channel_nudge_worker import _try_escalate
from scitex_agent_container._state.dispatch_nudges import NudgeRecord


def _record() -> NudgeRecord:
    return NudgeRecord(
        agent="alice",
        dispatch_id="nonce",
        target="bob",
        created_at=0.0,
        attempts=1,
        consecutive_transport_failures=0,
        last_nudge=None,
        next_nudge_at=10.0,
        deadline=25.0,
        state="escalated",
    )


def test_an_escalation_that_cannot_be_sent_is_reported_as_failed(
    tmp_path, env_save_restore
):
    # Arrange: no scitex-notification command on this PATH.
    env_save_restore.set("PATH", str(tmp_path))
    # Act
    told = _try_escalate(_record())
    # Assert
    assert told is False


def test_an_escalation_that_was_sent_is_reported_as_done(subprocess_shim):
    # Arrange
    subprocess_shim.install("scitex-notification", stdout="sent\n")
    # Act
    told = _try_escalate(_record())
    # Assert
    assert told is True
