"""Tests for moving an agent at its limit to another account."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from scitex_agent_container._ratelimit._account_move import names_several_accounts
from scitex_agent_container._ratelimit._limit_age import LimitAge
from scitex_agent_container._ratelimit._pass import resume_pass
from scitex_agent_container._ratelimit._rule import Verdict
from scitex_agent_container.config._claude_spec import ClaudeSpec
from scitex_agent_container.config._types import AgentConfig
from tests.scitex_agent_container._reconcile._fleet import Recorder, write_spec

WALLED_PANE = "\n".join(
    [
        "● Working on the migration...",
        "  ⎿ You’ve hit your weekly limit · resets 7:10pm (UTC)",
        "────────────────────────────────────────────",
        "❯ ",
    ]
)
CLEAN_PANE = "● Done.\n────────────────────────────────────────────\n❯ "
BEFORE_RESET = datetime(2026, 8, 28, 18, 0, tzinfo=timezone.utc).timestamp()


def _no_quota(config) -> str:
    raise RuntimeError("no Claude account can run now")


@pytest.fixture
def run(tmp_path):
    """One pass over one agent at its limit; returns (outcome, moved names)."""
    write_spec(tmp_path / "agents", "alpha")

    def _run(pane=WALLED_PANE, find=lambda config: "private", **options):
        moved, resumed = Recorder(), Recorder()
        outcome = resume_pass(
            **{
                "apply": True,
                "switch_account": True,
                "now": BEFORE_RESET,
                "limit_age": lambda config: LimitAge.CURRENT,
                "running": lambda config: None,
                **options,
            },
            specs_dir=tmp_path / "agents",
            history_file=tmp_path / "history.json",
            events_path=tmp_path / "events.jsonl",
            capture_fn=lambda: {"alpha": (pane, pane)},
            find_account=find,
            move_fn=moved,
            resume_fn=resumed,
        )
        _run.resumed = resumed.names
        return outcome, moved.names

    return _run


def test_an_agent_at_its_limit_moves_to_the_free_account(run):
    # Arrange
    expected = ["alpha"]
    # Act
    _, moved = run()
    # Assert
    assert moved == expected


@pytest.mark.parametrize(
    "case",
    [
        pytest.param({"switch_account": False}, id="not asked for"),
        pytest.param({"apply": False}, id="check only"),
        pytest.param({"find": lambda config: None}, id="one account"),
        pytest.param({"find": _no_quota}, id="all used up"),
        pytest.param({"pane": CLEAN_PANE}, id="not at a limit"),
        pytest.param(
            {"limit_age": lambda config: LimitAge.UNANSWERED}, id="old limit"
        ),
        pytest.param(
            {"limit_age": lambda config: LimitAge.ANSWERED}, id="old limit, went on"
        ),
    ],
)
def test_otherwise_the_agent_is_not_restarted(run, case):
    # Arrange
    expected: list[str] = []
    # Act
    _, moved = run(**case)
    # Assert
    assert moved == expected


def test_an_agent_without_a_free_account_is_reported(run):
    # Arrange
    find = _no_quota
    # Act
    outcome, _ = run(find=find)
    # Assert
    assert outcome.reports[0].verdict is Verdict.NO_FREE_ACCOUNT


def test_a_second_move_is_held_back_by_the_shared_budget(run):
    # Arrange
    run()
    # Act
    _, moved = run()
    # Assert
    assert moved == []


def test_an_agent_whose_reset_seems_past_is_woken_first(run):
    # Arrange
    seems_past = BEFORE_RESET + 2 * 3600
    # Act
    _, moved = run(now=seems_past)
    # Assert
    assert moved == []


def test_an_agent_woken_in_vain_is_moved(run):
    # Arrange
    seems_past = BEFORE_RESET + 2 * 3600
    run(now=seems_past)
    # Act
    _, moved = run(now=seems_past + 31 * 60)
    # Assert
    assert moved == ["alpha"]


@pytest.mark.parametrize(
    ("age", "expected"),
    [
        pytest.param(LimitAge.UNANSWERED, ["alpha"], id="nobody spoke to it"),
        pytest.param(LimitAge.ANSWERED, [], id="it has gone on"),
    ],
)
def test_an_agent_restarted_after_its_limit_is_told_to_go_on(run, age, expected):
    # Arrange
    options = {"limit_age": lambda config: age}
    # Act
    run(**options)
    # Assert
    assert run.resumed == expected


@pytest.mark.parametrize(
    ("pane", "expected"),
    [
        pytest.param(WALLED_PANE, [Verdict.ONE_ACCOUNT], id="at its limit"),
        pytest.param(CLEAN_PANE, [], id="working"),
    ],
)
def test_an_agent_with_one_account_is_only_reported(run, pane, expected):
    # Arrange
    options = {"several_accounts_only": True, "pane": pane}
    # Act
    outcome, moved = run(**options)
    # Assert
    assert ([r.verdict for r in outcome.reports], moved) == (expected, [])


@pytest.mark.parametrize(
    ("token_file", "codex", "expected"),
    [
        pytest.param("~/login/*/token", "", True, id="several Claude accounts"),
        pytest.param("~/login/work/token", "", False, id="one Claude account"),
        pytest.param("", "openai:*", True, id="several Codex accounts"),
        pytest.param("", "openai:work", False, id="one Codex account"),
    ],
)
def test_a_spec_names_several_accounts(token_file, codex, expected):
    # Arrange
    config = AgentConfig(
        name="alpha",
        claude=ClaudeSpec(token_file=token_file),
        subscription_account=codex,
    )
    # Act
    several = names_several_accounts(config)
    # Assert
    assert several is expected
