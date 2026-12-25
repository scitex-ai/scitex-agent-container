"""A move whose lease has moved can be finished by the next run."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from scitex_agent_container._lifecycle._relocate_execute import (
    PhaseEffects,
    StepResult,
    execute,
)
from scitex_agent_container._lifecycle._relocate_phases import (
    HANDOVER,
    PHASES,
    advance,
    begin,
)
from scitex_agent_container._state.relocation_pg import (
    current_residency,
    load_journal,
    save_journal,
)
from scitex_agent_container.cli_pkg._relocate_cmd import relocate
from scitex_agent_container.cli_pkg._relocate_run import handed_over, run_relocation

AGENT = "relocate-run-test-no-such-session"


def _stored(phase: str) -> None:
    """The journal of a run that ended after ``phase``."""
    move = begin(agent=AGENT, from_host="src", to_host="dst", now=1.0)
    for at, step in enumerate(PHASES[1 : PHASES.index(phase) + 1], start=2):
        move, _verdict = advance(move, to_phase=step, now=float(at), detail="ok")
    save_journal(move)


def _exec(argv, timeout_s=None):
    """The agent runs on dst only; every other question is asked on this disk."""
    if "has-session" in " ".join(argv):
        answer = "no" if argv[0] == "sh" else "yes"
        return {"exit_code": 0, "stdout": f"TX-RUN={answer}\n", "stderr": ""}
    done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout_s)
    return {
        "exit_code": done.returncode,
        "stdout": done.stdout,
        "stderr": done.stderr,
    }


def _folder(tmp_path: Path) -> Path:
    name = str(tmp_path / "repo").replace("/", "-")
    return tmp_path / "home" / ".claude" / "projects" / name


@pytest.fixture
def spec(tmp_path, env_save_restore) -> dict:
    """An agent with one conversation on this machine, which is called src."""
    env_save_restore.set("SAC_HOST", "src")
    env_save_restore.set("SCITEX_AGENT_CONTAINER_RUNTIME_DIR", str(tmp_path / "run"))
    work = tmp_path / "repo"
    work.mkdir()
    _folder(tmp_path).mkdir(parents=True)
    return {
        "spec": {
            "workdir": str(work),
            "apptainer": {"binds": [f"{tmp_path}/home:/home/agent"]},
        }
    }


def _run(spec: dict):
    return run_relocation(
        name=AGENT, spec=spec, from_host="src", to_host="dst", exec_fn=_exec
    )


def test_the_next_run_finishes_a_move_after_the_handover(pg_schema, spec):
    # Arrange
    _stored(HANDOVER)
    # Act
    outcome = _run(spec)
    # Assert
    assert outcome.completed is True, outcome.reason


def test_the_next_run_records_where_the_agent_lives(pg_schema, spec):
    # Arrange
    _stored(HANDOVER)
    # Act
    _run(spec)
    # Assert
    assert current_residency(AGENT) == "dst"


def test_the_next_run_moves_the_old_conversation_aside(pg_schema, spec, tmp_path):
    # Arrange
    _stored(HANDOVER)
    # Act
    _run(spec)
    # Assert
    assert not _folder(tmp_path).exists()


def test_a_finished_move_is_not_open_any_more(pg_schema, spec):
    # Arrange
    _stored(HANDOVER)
    # Act
    _run(spec)
    # Assert
    assert load_journal(AGENT).is_terminal


@pytest.mark.parametrize("phase", [p for p in PHASES if p != HANDOVER])
def test_only_a_move_after_the_handover_skips_the_checks(pg_schema, phase):
    # Arrange
    _stored(phase)
    # Act
    begun = handed_over(AGENT, "dst")
    # Assert
    assert begun is None


def test_the_command_says_that_only_the_end_is_missing(
    pg_schema, tmp_path, env_save_restore
):
    # Arrange
    folder = tmp_path / "agents" / AGENT
    folder.mkdir(parents=True)
    (folder / "spec.yaml").write_text("spec:\n  runtime: tui\n")
    env_save_restore.set("SCITEX_AGENT_CONTAINER_YAML_DIRS", str(tmp_path / "agents"))
    _stored(HANDOVER)
    # Act
    result = CliRunner().invoke(relocate, [AGENT, "--to", "dst"])
    # Assert
    assert (result.exit_code, "handed over to dst" in result.output) == (0, True)


def test_the_journal_is_saved_as_soon_as_the_lease_has_moved():
    # Arrange -- what a coordinator that ends during the last phase leaves behind.
    saved: list[str] = []
    seen: list[str] = []

    def done() -> StepResult:
        return StepResult(ok=True, detail="ok")

    def finish() -> StepResult:
        seen.extend(saved)
        return done()

    # Act
    execute(
        begin(agent=AGENT, from_host="src", to_host="dst", now=1.0),
        effects=PhaseEffects(
            drain_source=done,
            stop_source=done,
            transport_transcript=done,
            start_target_standby=done,
            handshake=done,
            hand_over_lease=done,
            finish=finish,
        ),
        now=lambda: 2.0,
        save=lambda relocation: saved.append(relocation.phase),
    )
    # Assert
    assert seen == [HANDOVER]
