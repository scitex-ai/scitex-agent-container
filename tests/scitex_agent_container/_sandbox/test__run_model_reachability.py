"""``finalize_run`` writes ``model_reachability`` into the real outcome.json.

A run dir is laid out on disk exactly as a sealed run leaves it (an
``exited`` record plus the harness home); ``finalize_run`` reads the
Hermes log there. ``finalize_run`` itself never refuses a tmp root, so
these tests need no scratch-root opt-in.
"""

from __future__ import annotations

import time
from pathlib import Path

from scitex_agent_container._lifecycle._model_reachability import HERMES_AGENT_LOG
from scitex_agent_container._sandbox._layout import RunPaths
from scitex_agent_container._sandbox._outcome import atomic_write_json, read_json
from scitex_agent_container._sandbox._run import finalize_run

T = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 30))
FAILED_LINE = (
    f"{T},981 ERROR [s1] agent.conversation_loop: API call failed after 3 "
    "retries. Connection error. | provider=custom model=m msgs=2 tokens=~5,360"
)
ATTEMPT_LINE = (
    f"{T},100 WARNING [s1] agent.conversation_loop: API call failed "
    "(attempt 3/3) error_type=APIConnectionError provider=custom model=m"
)


def _run_dir(tmp_path: Path, harness: str | None, log_lines: list[str]) -> RunPaths:
    rp = RunPaths(tmp_path / "run")
    rec = {"status": "exited", "kind": "agent", "exit": {"code": 0}}
    if harness is not None:
        rec["harness"] = harness
    rec["policy"] = {"after": "archive"}
    atomic_write_json(rp.outcome, rec)
    if log_lines:
        log = rp.home / HERMES_AGENT_LOG
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    return rp


def test_finalize_records_unreachable_without_grace(tmp_path):
    # Arrange: the failure is 30 s old, well inside the live-status grace
    rp = _run_dir(tmp_path, "hermes", [ATTEMPT_LINE, FAILED_LINE])
    # Act
    finalize_run(rp)
    # Assert
    block = read_json(rp.outcome)["model_reachability"]
    assert {k: block[k] for k in ("state", "failures", "error_type")} == {
        "state": "unreachable",
        "failures": 1,
        "error_type": "APIConnectionError",
    }


def test_finalize_infers_hermes_for_records_without_harness(tmp_path):
    # Arrange: a record prepared before the harness field existed
    rp = _run_dir(tmp_path, None, [FAILED_LINE])
    # Act
    finalize_run(rp)
    # Assert
    assert read_json(rp.outcome)["model_reachability"]["state"] == "unreachable"


def test_finalize_reports_unknown_for_other_harness(tmp_path):
    # Arrange
    rp = _run_dir(tmp_path, "codex", [])
    # Act
    finalize_run(rp)
    # Assert
    assert read_json(rp.outcome)["model_reachability"]["state"] == "unknown"


def test_finalize_command_run_has_no_reachability(tmp_path):
    # Arrange
    rp = _run_dir(tmp_path, None, [FAILED_LINE])
    rec = read_json(rp.outcome)
    rec["kind"] = "command"
    atomic_write_json(rp.outcome, rec)
    # Act
    finalize_run(rp)
    # Assert
    assert "model_reachability" not in read_json(rp.outcome)
