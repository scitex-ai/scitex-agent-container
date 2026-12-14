"""The model-reachability verdict, read from real Hermes ``agent.log`` files.

Every test writes a real log file in Hermes' own line format (copied from
a run whose endpoint tunnel went down) and reads it back through the public
functions; nothing is mocked.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from scitex_agent_container._lifecycle._model_reachability import (
    HERMES_AGENT_LOG,
    assess_hermes_log,
    model_reachability,
)

SESSION = "20261214_170955_ab12cd"
OK = (
    "{t} INFO [" + SESSION + "] agent.conversation_loop: API call #{n}: "
    "model=qwen4-35b-a3b-fp8 provider=custom in=5120 out=240 total=5360 "
    "latency=2.1s id=chatcmpl-{n}abc"
)
ATTEMPT = (
    "{t} WARNING [" + SESSION + "] agent.conversation_loop: API call failed "
    "(attempt {a}/3) error_type={etype} provider=custom model=qwen4-35b-a3b-fp8"
)
FAILED = (
    "{t} ERROR [" + SESSION + "] agent.conversation_loop: API call failed after "
    "3 retries. {text} | provider=custom model=qwen4-35b-a3b-fp8 msgs=2 "
    "tokens=~5,360"
)
NOISE = "{t} INFO [" + SESSION + "] tools.terminal: ran command (exit 0)"
T0 = time.time() - 3600  # an hour ago: every event is past any grace


def _t(epoch: float) -> str:
    """Hermes' timestamp form: local wall clock with milliseconds."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(epoch)) + ",981"


def _iso(epoch: float) -> str:
    return _t(epoch).replace(" ", "T").replace(",", ".")


def _connection_failure(epoch: float) -> list[str]:
    return [
        ATTEMPT.format(t=_t(epoch - 6), a=a, etype="APIConnectionError")
        for a in (1, 2, 3)
    ] + [FAILED.format(t=_t(epoch), text="Connection error.")]


def _write_log(
    home: Path, lines: list[str], *, written_ago: float | None = None
) -> Path:
    """Write ``lines`` and date the file as Hermes would have.

    The file's mtime is when its last line was logged (``written_ago``
    seconds ago; by default the last line's own stamp on this host's clock).
    """
    log = home / HERMES_AGENT_LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if written_ago is None:
        last = time.mktime(time.strptime(lines[-1][:19], "%Y-%m-%d %H:%M:%S"))
        written_ago = time.time() - last
    stamp = time.time() - written_ago
    os.utime(log, (stamp, stamp))
    return log


def _pick(verdict: dict, *keys: str) -> dict:
    return {k: verdict.get(k) for k in keys}


def test_unreachable_at_end_reports_state_counts_and_times(tmp_path):
    # Arrange
    lines = [OK.format(t=_t(T0 + i), n=i + 1) for i in range(3)]
    lines += [NOISE.format(t=_t(T0 + 10))] + _connection_failure(T0 + 20)
    log = _write_log(tmp_path, lines)
    # Act
    verdict = assess_hermes_log(log)
    # Assert
    assert _pick(
        verdict,
        "state",
        "successful_calls",
        "failures",
        "connection_failures",
        "error_type",
        "first_event_at",
        "last_success_at",
        "last_error_at",
        "harness",
    ) == {
        "state": "unreachable",
        "successful_calls": 3,
        "failures": 1,
        "connection_failures": 1,
        "error_type": "APIConnectionError",
        "first_event_at": _iso(T0),
        "last_success_at": _iso(T0 + 2),
        "last_error_at": _iso(T0 + 20),
        "harness": "hermes",
    }


def test_unreachable_then_recovered_is_ok(tmp_path):
    # Arrange
    lines = [OK.format(t=_t(T0), n=1)] + _connection_failure(T0 + 20)
    lines += [OK.format(t=_t(T0 + 200), n=2)]
    log = _write_log(tmp_path, lines)
    # Act
    verdict = assess_hermes_log(log)
    # Assert
    assert _pick(verdict, "state", "successful_calls", "failures") == {
        "state": "ok",
        "successful_calls": 2,
        "failures": 1,
    }


def test_zero_successful_calls_is_unreachable(tmp_path):
    # Arrange
    log = _write_log(tmp_path, _connection_failure(T0))
    # Act
    verdict = assess_hermes_log(log)
    # Assert
    assert _pick(verdict, "state", "successful_calls", "last_success_at") == {
        "state": "unreachable",
        "successful_calls": 0,
        "last_success_at": None,
    }


def test_recent_failure_within_grace_is_unknown(tmp_path):
    # Arrange
    log = _write_log(tmp_path, _connection_failure(time.time() - 5))
    # Act
    verdict = assess_hermes_log(log, grace_seconds=120)
    # Assert
    assert verdict["state"] == "unknown"


def test_writer_in_another_time_zone_does_not_age_a_fresh_failure(tmp_path):
    # Arrange: the writer's clock is 9 h behind ours; failure is 10 s old there
    lines = _connection_failure(time.time() - 9 * 3600 - 10)
    log = _write_log(tmp_path, lines, written_ago=10)
    # Act
    verdict = assess_hermes_log(log, grace_seconds=120)
    # Assert
    assert verdict["state"] == "unknown"


def test_recent_failure_with_zero_grace_is_unreachable(tmp_path):
    # Arrange
    log = _write_log(tmp_path, _connection_failure(time.time() - 5))
    # Act
    verdict = assess_hermes_log(log, grace_seconds=0)
    # Assert
    assert verdict["state"] == "unreachable"


def test_failure_the_endpoint_answered_is_reachable(tmp_path):
    # Arrange
    lines = [
        ATTEMPT.format(t=_t(T0), a=3, etype="AuthenticationError"),
        FAILED.format(t=_t(T0 + 1), text="Error code: 401"),
    ]
    log = _write_log(tmp_path, lines)
    # Act
    verdict = assess_hermes_log(log)
    # Assert
    assert _pick(verdict, "state", "error_type", "connection_failures") == {
        "state": "ok",
        "error_type": "AuthenticationError",
        "connection_failures": 0,
    }


def test_timeout_text_without_class_name_counts_as_connection(tmp_path):
    # Arrange
    log = _write_log(tmp_path, [FAILED.format(t=_t(T0), text="Request timed out.")])
    # Act
    verdict = assess_hermes_log(log)
    # Assert
    assert _pick(verdict, "state", "error_type") == {
        "state": "unreachable",
        "error_type": "connection_error",
    }


def test_verdict_carries_no_log_text(tmp_path):
    # Arrange
    log = _write_log(tmp_path, _connection_failure(T0))
    # Act
    flat = repr(assess_hermes_log(log))
    # Assert
    assert [s for s in ("provider=custom", "tokens=", SESSION) if s in flat] == []


def test_no_model_event_yet_is_unknown(tmp_path):
    # Arrange
    log = _write_log(tmp_path, [NOISE.format(t=_t(T0))])
    # Act
    verdict = assess_hermes_log(log)
    # Assert
    assert _pick(verdict, "state", "successful_calls") == {
        "state": "unknown",
        "successful_calls": 0,
    }


def test_non_hermes_harness_is_unknown_without_counts(tmp_path):
    # Arrange
    _write_log(tmp_path, _connection_failure(T0))
    # Act
    verdict = model_reachability("anthropic", [tmp_path])
    # Assert
    assert set(verdict) == {"state", "reason", "harness"}


def test_hermes_without_a_log_is_unknown(tmp_path):
    # Arrange
    home = tmp_path / "missing"
    # Act
    verdict = model_reachability("hermes", [home])
    # Assert
    assert verdict["state"] == "unknown"


def test_newest_log_among_homes_wins(tmp_path):
    # Arrange
    stale = _write_log(tmp_path / "a", [OK.format(t=_t(T0), n=1)])
    _write_log(tmp_path / "b", _connection_failure(T0 + 50))
    old = T0 - 1000
    os.utime(stale, (old, old))
    # Act
    verdict = model_reachability("hermes", [tmp_path / "a", tmp_path / "b"])
    # Assert
    assert verdict["state"] == "unreachable"


NOT_RETRYABLE = (
    "{t} WARNING [" + SESSION + "] agent.conversation_loop: API call failed "
    "(attempt 1/3, not retryable) error_type=AuthenticationError provider=custom"
)
CLIENT_ERROR = (
    "{t} ERROR [" + SESSION + "] agent.conversation_loop: Non-retryable client "
    "error: Error code: 401 - {{'error': {{'message': 'request timeout'}}}}"
)


def test_non_retryable_client_error_after_outage_is_reachable(tmp_path):
    # Arrange: the endpoint came back but refused the key (401, not retryable)
    lines = _connection_failure(T0) + [
        NOT_RETRYABLE.format(t=_t(T0 + 60)),
        CLIENT_ERROR.format(t=_t(T0 + 61)),
    ]
    log = _write_log(tmp_path, lines)
    # Act
    verdict = assess_hermes_log(log)
    # Assert
    assert _pick(verdict, "state", "failures", "error_type") == {
        "state": "ok",
        "failures": 2,
        "error_type": "AuthenticationError",
    }
