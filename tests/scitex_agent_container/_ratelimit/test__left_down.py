"""An agent that a failed move left down is started by the next pass."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from scitex_agent_container._ratelimit._left_down import LeftDown
from scitex_agent_container._ratelimit._limit_age import LimitAge
from scitex_agent_container._ratelimit._pass import resume_pass
from tests.scitex_agent_container._reconcile._fleet import write_spec

WALLED_PANE = "\n".join(
    [
        "  ⎿ You’ve hit your weekly limit · resets 7:10pm (UTC)",
        "────────────────────────────────────────────",
        "❯ ",
    ]
)
CLEAN_PANE = "● Done.\n────────────────────────────────────────────\n❯ "
BEFORE_RESET = datetime(2026, 8, 28, 18, 0, tzinfo=timezone.utc).timestamp()
HOUR = 3600


@pytest.fixture
def run(tmp_path):
    """One pass; ``pane=None`` is an agent without a session."""
    write_spec(tmp_path / "agents", "alpha")

    def _run(pane, *, starts=True, hours=0, **options):
        moved: list[str] = []

        def move(name: str) -> bool:
            moved.append(name)
            return starts

        resume_pass(
            **{"apply": True, "switch_account": True, **options},
            now=BEFORE_RESET + hours * HOUR,
            limit_age=lambda config: LimitAge.CURRENT,
            running=lambda config: None,
            specs_dir=tmp_path / "agents",
            history_file=tmp_path / "history.json",
            events_path=tmp_path / "events.jsonl",
            capture_fn=lambda: {} if pane is None else {"alpha": (pane, pane)},
            find_account=lambda config: "private",
            move_fn=move,
            resume_fn=lambda name: True,
        )
        return moved

    _run.open = lambda: LeftDown(tmp_path / "account-moves-open.json").names()
    return _run


def test_the_next_pass_starts_an_agent_that_a_failed_move_left_down(run):
    # Arrange
    run(WALLED_PANE, starts=False)
    # Act
    moved = run(None, hours=6)
    # Assert
    assert moved == ["alpha"]


def test_an_agent_that_somebody_else_stopped_stays_down(run):
    # Arrange
    run(CLEAN_PANE)
    # Act
    moved = run(None, hours=6)
    # Assert
    assert moved == []


def test_a_move_that_worked_leaves_no_open_name(run):
    # Arrange
    expected: list[str] = []
    # Act
    run(WALLED_PANE)
    # Assert
    assert run.open() == expected


def test_an_agent_seen_running_again_is_no_longer_open(run):
    # Arrange
    run(WALLED_PANE, starts=False)
    # Act
    run(CLEAN_PANE, hours=6)
    # Assert
    assert run.open() == []


def test_a_check_starts_nothing(run):
    # Arrange
    run(WALLED_PANE, starts=False)
    # Act
    moved = run(None, hours=6, apply=False)
    # Assert
    assert moved == []


def test_a_start_that_fails_again_stays_open(run):
    # Arrange
    run(WALLED_PANE, starts=False)
    # Act
    run(None, starts=False, hours=6)
    # Assert
    assert run.open() == ["alpha"]
